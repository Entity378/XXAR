# Nulling the file_id of a bank or a streamed WEM in Patch.pck or Hotfix.pck makes Wwise skip it and play the modded SoundBank or Streamed pck in Persistent.
# The rebuild has already patched that pck's copy of the bank with the override's, and patch_backup keeps the originals to restore them.

import struct
from pathlib import Path

from src.mods import patch_backup
from src.mods.replacement_keys import replacement_wem_id
from src.system.atomic_files import copy_file_atomically
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.bnk_file import BNKFile
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)


def _targets_by_bnk_id(replacements, game):
    # bnk_id -> set(wem_id) the mods replace, and bnk_id -> the folders of the pcks they write the bank in.
    # An entry that still names an override was not resolved to a pck of StreamingAssets, so it nulls nothing.
    target_wem_ids_by_bnk_id, target_folders_by_bnk_id = {}, {}
    for pck_name, files in (replacements or {}).items():
        if game.is_protected_pck(Path(pck_name).name):
            continue
        pck_folder = Path(pck_name).parent.as_posix()
        for replacement_key, replacement in files.items():
            bnk_id = replacement.get("bnk_id")
            wem_id = replacement_wem_id(replacement_key, replacement)
            if bnk_id is None or wem_id is None:
                continue
            try:
                bnk_id = int(bnk_id)
            except (TypeError, ValueError):
                continue
            target_wem_ids_by_bnk_id.setdefault(bnk_id, set()).add(wem_id)
            target_folders_by_bnk_id.setdefault(bnk_id, set()).add(pck_folder)
    return target_wem_ids_by_bnk_id, target_folders_by_bnk_id


def _owners_by_bnk_id(override_pcks, target_wem_ids_by_bnk_id, persistent_root, game):
    # bnk_id -> set of override paths whose pristine copy of that bank holds a modded WEM (its language).
    # Read from the pristine backup when valid, so a bank already nulled by a prior apply is still seen.
    owners_by_bnk_id = {}
    for override_pck in override_pcks:
        read_path = patch_backup.pristine_path(override_pck, persistent_root, game)
        try:
            index = PCKIndexer(read_path).build_index()
        except Exception as e:
            logger.error(f"Failed to index {Path(read_path).name} for ownership: {e}")
            continue
        bnk_by_id = {entry["id"]: entry for entry in index.get("bnks", [])}
        with open(read_path, "rb") as handle:
            for bnk_id, target_wem_ids in target_wem_ids_by_bnk_id.items():
                bnk = bnk_by_id.get(bnk_id)
                if not bnk or not target_wem_ids:
                    continue
                try:
                    handle.seek(bnk["offset"])
                    embedded_wem_ids = set(BNKFile(bnk_bytes=handle.read(bnk["size"])).list_wems())
                except Exception:
                    continue
                if embedded_wem_ids & target_wem_ids:
                    owners_by_bnk_id.setdefault(bnk_id, set()).add(override_pck)
    return owners_by_bnk_id


def patch_override_pcks(persistent_root: Path, replacements, game, streaming_root=None, status_callback=None, bnk_ids_by_override=None):
    if not persistent_root or not persistent_root.exists():
        return _empty_result()

    # The WEM id is unique per language, so the modded WEMs tell which language's override owns each targeted bank.
    # A nulled override entry makes Wwise fall back to the modded SoundBank/Streamed PCK.
    target_wem_ids_by_bnk_id, target_folders_by_bnk_id = _targets_by_bnk_id(replacements, game)
    target_bnk_ids = set(target_wem_ids_by_bnk_id)
    # The banks whose pck copy the rebuild patched with the override's, for the HIRC patches or the loop and volume step, are nulled in that override.
    bnk_ids_by_override = bnk_ids_by_override or {}
    # A streamed WEM a replacement writes into a pck is nulled in the override of that folder, which the game would read it from first.
    streamed_wem_ids_by_folder = {}
    for pck_name, entries in (replacements or {}).items():
        if game.is_protected_pck(Path(pck_name).name):
            continue
        pck_folder = Path(pck_name).parent.as_posix()
        for replacement_key, replacement in entries.items():
            wem_id = replacement_wem_id(replacement_key, replacement)
            if replacement.get("bnk_id") is None and wem_id is not None:
                streamed_wem_ids_by_folder.setdefault(pck_folder, set()).add(wem_id)

    if not target_bnk_ids and not bnk_ids_by_override and not streamed_wem_ids_by_folder:
        return _empty_result()

    override_pcks = [
        p for p in persistent_root.rglob("*.pck")
        if game.is_protected_pck(p.name)
    ]
    if not override_pcks:
        return _empty_result()

    # A voice bnk_id lives in both En\Patch.pck and Jp\Patch.pck with different audio.
    # Null it only in the language whose override holds the modded WEM, so an En mod never disturbs the Jp copy.
    owners_by_bnk_id = _owners_by_bnk_id(override_pcks, target_wem_ids_by_bnk_id, persistent_root, game)

    restored_overrides = []
    bnk_ids_to_null_by_folder = {}
    for override_pck in override_pcks:
        # Pristine backup lives in the machine-local state dir so it survives the game wiping Persistent.
        backup_path = patch_backup.ensure_backup(override_pck, persistent_root, game)
        if backup_path is None or not backup_path.exists():
            logger.error(f"No pristine backup for {override_pck.name}, skipping")
            continue

        # Restore from clean backup before patching so repeated applies are idempotent.
        # The nulling that follows writes the ids in place and never changes the size, so only this copy could leave a truncated file.
        try:
            backup_path.chmod(0o644)
            copy_file_atomically(backup_path, override_pck)
            override_pck.chmod(0o644)
        except Exception as e:
            logger.error(f"Failed to restore from backup: {e}")
            continue

        try:
            indexer = PCKIndexer(str(override_pck))
            index = indexer.build_index()
        except Exception as e:
            logger.error(f"Failed to index {override_pck.name}: {e}")
            continue

        pck_bnk_ids = {entry["id"] for entry in index["bnks"]}
        override_folder = override_pck.parent.relative_to(persistent_root).as_posix()
        # Null the bank in the override that owns it by WEM.
        # Without an owner only the overrides of the folders the replacements write it in null it, so another language keeps its copy.
        bnk_ids_to_null = set()
        for bnk_id in pck_bnk_ids & target_bnk_ids:
            bnk_owners = owners_by_bnk_id.get(bnk_id)
            if bnk_owners:
                if override_pck in bnk_owners:
                    bnk_ids_to_null.add(bnk_id)
            elif override_folder in target_folders_by_bnk_id[bnk_id]:
                bnk_ids_to_null.add(bnk_id)
        bnk_ids_to_null |= bnk_ids_by_override.get(str(override_pck), set()) & pck_bnk_ids
        bnk_ids_to_null_by_folder.setdefault(override_folder, set()).update(bnk_ids_to_null)
        override_streamed_ids = {entry["id"] for entry in index["sounds"] + index["externals"]}
        streamed_ids_to_null = streamed_wem_ids_by_folder.get(override_folder, set()) & override_streamed_ids
        restored_overrides.append((override_pck, backup_path, override_folder, pck_bnk_ids, streamed_ids_to_null))

    patched_pcks = 0
    all_nulled_bnk_ids = set()
    for override_pck, backup_path, override_folder, pck_bnk_ids, streamed_ids_to_null in restored_overrides:
        # The game reads every override of a folder before the pck a bank moved to, so the bank is nulled in each one that holds it.
        bnk_ids_to_null = bnk_ids_to_null_by_folder[override_folder] & pck_bnk_ids
        if not bnk_ids_to_null and not streamed_ids_to_null:
            continue

        try:
            nulled_bnk_ids, nulled_streamed_ids = _null_file_ids(override_pck, bnk_ids_to_null, streamed_ids_to_null)
        except Exception as e:
            logger.error(f"Failed to null the ids in {override_pck.name}: {e}")
            try:
                copy_file_atomically(backup_path, override_pck)
            except Exception:
                pass
            continue

        if nulled_bnk_ids or nulled_streamed_ids:
            patched_pcks += 1
        if nulled_bnk_ids:
            all_nulled_bnk_ids.update(nulled_bnk_ids)
            logger.info(f"Nulled {len(nulled_bnk_ids)} bank id(s) in {override_pck.name}: {nulled_bnk_ids}")
            if status_callback:
                nulled_count = len(nulled_bnk_ids)
                if nulled_count == 1:
                    status_callback(localized("Patched %1 (1 BNK conflict)", override_pck.name))
                else:
                    status_callback(localized("Patched %1 (%2 BNK conflicts)", override_pck.name, nulled_count))
        if nulled_streamed_ids:
            logger.info(f"Nulled {len(nulled_streamed_ids)} streamed WEM ID(s) in {override_pck.name}: {nulled_streamed_ids}")

    return {
        "patched_pcks": patched_pcks,
        "patched_bnk_ids": all_nulled_bnk_ids,
    }


def _null_file_ids(pck_path, target_bnk_ids, target_streamed_ids):
    # The bank table, then the tables of streamed WEMs and of external sources, whose entries start with the file id and go on with 16 bytes.
    # The id has 32 bits in the first two and 64 in the externals, where the languages keep their voice lines.
    nulled_bnk_ids, nulled_streamed_ids = set(), set()
    with open(pck_path, "r+b") as f:
        magic = f.read(4)
        if magic != b"AKPK":
            return nulled_bnk_ids, nulled_streamed_ids

        header_size = struct.unpack("<I", f.read(4))[0]
        # Skips the version.
        f.read(4)
        sec1_size = struct.unpack("<I", f.read(4))[0]
        sec2_size = struct.unpack("<I", f.read(4))[0]
        sec3_size = struct.unpack("<I", f.read(4))[0]
        sec_sum = sec1_size + sec2_size + sec3_size + 0x10
        sec4_size = 0
        if sec_sum < header_size:
            sec4_size = struct.unpack("<I", f.read(4))[0]

        bnks_start = f.tell() + sec1_size
        tables = ((bnks_start, sec2_size, 4, target_bnk_ids, nulled_bnk_ids),
                  (bnks_start + sec2_size, sec3_size, 4, target_streamed_ids, nulled_streamed_ids),
                  (bnks_start + sec2_size + sec3_size, sec4_size, 8, target_streamed_ids, nulled_streamed_ids))
        for table_start, table_size, id_size, target_ids, nulled_ids in tables:
            if table_size == 0 or not target_ids:
                continue
            f.seek(table_start)
            file_count = struct.unpack("<I", f.read(4))[0]
            entries = []
            for _ in range(file_count):
                entry = f.read(id_size + 16)
                file_id = int.from_bytes(entry[:id_size], "little")
                if file_id in target_ids:
                    entry = bytes(id_size) + entry[id_size:]
                    nulled_ids.add(file_id)
                entries.append(entry)
            # Wwise finds a file by halving the table on its id and language, so the nulled entries go first and the table stays sorted.
            entries.sort(key=lambda entry: (int.from_bytes(entry[:id_size], "little"), int.from_bytes(entry[-4:], "little")))
            sorted_table = b"".join(entries)
            f.seek(table_start + 4)
            f.write(sorted_table)

    return nulled_bnk_ids, nulled_streamed_ids


def restore_override_pck_backups(persistent_root, game):
    # Restore originals from the state-dir backups, once repair_backups has kept only the ones of the game's current overrides.
    patch_backup.repair_backups(persistent_root, game)
    return patch_backup.restore_backups(persistent_root, game)


def _empty_result():
    return {"patched_pcks": 0, "patched_bnk_ids": set()}
