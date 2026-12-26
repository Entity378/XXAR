# Old data is brought to today's layout where it comes in, so the rest of the app never meets it; with nothing old, each part stops at its first check.

import copy
import json
from collections import defaultdict
from pathlib import Path

from src.games.game_registry import get_audio_settings_keys, get_game, get_supported_games
from src.mods import patch_backup
from src.mods.applied_changes import BROWSER, MOD_MANAGER, PAGES, applied_mods_file, load_applied_changes, save_applied_changes, save_applied_mod_uuids
from src.mods.game_audio_lists import xxh64_tag
from src.mods.hirc_mod_apply import bnk_pcks
from src.mods.original_id_index import get_original_id_index
from src.mods.persistent_originals import (
    load_manifest_md5s,
    locate_pck_paths,
    parse_hash_sidecar,
    record_written_overlays,
    reunite_sidecars,
)
from src.settings.config_manager import get_game_browser_changes_file, get_game_mod_tracker_file, load_settings, resolve_mod_library_dir
from src.system.atomic_files import copy_file_atomically, replaced_when_written
from src.system.logger import get_logger
from src.wwise.hirc_legacy_music_patches import legacy_object_patches
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)


def upgrade_legacy_state_of_every_game():
    # At the start, before any page reads a game's state; each game looks only in its own Persistent folder.
    settings = load_settings()
    for game in get_supported_games():
        _, persistent_key = get_audio_settings_keys(game.id)
        try:
            migrate_legacy_mod_tracker(game.id)
            record_mods_already_applied(game.id)
            if settings.get(persistent_key):
                move_legacy_patch_backups(Path(settings[persistent_key]), game)
        except Exception as e:
            logger.error(f"Upgrading the old data of {game.id} failed: {e}")


def upgrade_legacy_game_state(game_id, streaming_root, persistent_root):
    # Before every Apply reads what the pages applied, for a game folder set after the start.
    # The first editor's patches stored with the applied mods are converted only here, on the Apply's worker, since converting reads the banks.
    migrate_legacy_mod_tracker(game_id)
    if persistent_root:
        move_legacy_patch_backups(Path(persistent_root), get_game(game_id))
        try:
            adopt_old_root_copies(Path(persistent_root), get_game(game_id))
        except Exception as e:
            logger.error(f"Sorting out the copies an older audio root left failed: {e}")
        # A failed sweep of what older builds left must not stop the Apply.
        try:
            remove_misplaced_copies(game_id, Path(streaming_root), Path(persistent_root))
        except Exception as e:
            logger.error(f"Misplaced-copy sweep failed: {e}")
        try:
            relocate_orphan_sidecars(get_game(game_id), Path(streaming_root), Path(persistent_root))
        except Exception as e:
            logger.error(f"Sidecar relocation failed: {e}")
        try:
            record_old_overlays(game_id, Path(streaming_root), Path(persistent_root))
        except Exception as e:
            logger.error(f"Recording the overlays of an older XXAR failed: {e}")
    applied = load_applied_changes(game_id)
    if _convert_first_editor_patches(applied[MOD_MANAGER], "hirc_track_patches", "hirc_playlist_patches", Path(streaming_root), get_game(game_id)):
        save_applied_changes(game_id, applied)


def remove_misplaced_copies(game_id, streaming_root: Path, persistent_root: Path, manifest=None):
    # Old builds wrote resolver targets at the audio-root level and promotion then adopted them.
    # Deletes a root-level pck only when the manifest skips it there, lists its name under a subfolder, and that original exists on disk.
    if manifest is None:
        manifest = load_manifest_md5s(streaming_root)
    if not manifest:
        return 0
    game = get_game(game_id)
    subfolder_rels = {}
    for rel_key in manifest:
        if "/" in rel_key:
            subfolder_rels.setdefault(Path(rel_key).name, []).append(rel_key)
    removed = 0
    for root in (streaming_root, persistent_root):
        if not root.is_dir():
            continue
        for pck in root.glob("*.pck"):
            if game.is_protected_pck(pck.name) or pck.name in manifest:
                continue
            true_rels = subfolder_rels.get(pck.name, [])
            if not any((streaming_root / r).is_file() for r in true_rels):
                continue
            try:
                pck.chmod(0o644)
                pck.unlink()
                removed += 1
                logger.info(f"Removed misplaced {pck} (original lives at {true_rels[0]})")
            except Exception as e:
                logger.error(f"Failed to remove misplaced {pck.name}: {e}")
    return removed


def relocate_orphan_sidecars(game, streaming_root, persistent_root):
    # Earlier promotions moved the pck but stranded its .hash in Persistent; reunite them.
    moved = 0
    for h in persistent_root.rglob("*.hash"):
        parsed = parse_hash_sidecar(h.name)
        if not parsed:
            continue
        pck_name = parsed[0]
        if game.is_protected_pck(pck_name) or (h.parent / pck_name).exists():
            continue
        try:
            rel_folder = h.parent.relative_to(persistent_root)
        except ValueError:
            continue
        s_folder = streaming_root / rel_folder
        if not (s_folder / pck_name).is_file():
            continue
        moved += reunite_sidecars(s_folder, h.parent, pck_name)
    return moved


def record_old_overlays(game_id, streaming_root: Path, persistent_root: Path):
    # Up to 1.1.6 XXAR recorded only the pcks of its loop and HIRC steps, and none of those it rebuilt for replacements.
    # Recording the ones the pages still have in the game lets the cleanup take them out like any other overlay.
    applied = load_applied_changes(game_id)
    overlays = []
    for page in PAGES:
        for pck_name, entries in applied[page]["replacements"].items():
            _, overlay = locate_pck_paths(streaming_root, persistent_root, pck_name, entries=entries)
            if overlay is not None and overlay.is_file():
                overlays.append(overlay)
    record_written_overlays(game_id, persistent_root, overlays)


def _tracker_entries(tracker_file: Path, keep_entry) -> dict:
    # A tracker that is not valid JSON counts as empty, while one the disk will not read raises, so the migration waits for a later start.
    try:
        tracker = json.loads(tracker_file.read_text(encoding="utf-8"))
    except ValueError as e:
        logger.error(f"{tracker_file} is not valid JSON, so it migrates empty: {e}")
        return {}
    entries_by_pck = {}
    for pck_name, entries in (tracker or {}).items():
        for replacement_key, replacement in (entries or {}).items():
            if isinstance(replacement, dict) and keep_entry(replacement):
                entries_by_pck.setdefault(pck_name, {})[replacement_key] = replacement
    return entries_by_pck


def migrate_legacy_mod_tracker(game_id):
    # Up to 1.1.6 mod_tracker.json held both the mods the Mod Manager applied and the Browser's staged replacements.
    mod_manager_tracker = resolve_mod_library_dir(game_id) / "mod_tracker.json"
    browser_tracker = get_game_mod_tracker_file(game_id)
    if not mod_manager_tracker.exists() and not browser_tracker.exists():
        return
    try:
        mod_manager_entries = None
        if mod_manager_tracker.exists():
            mod_manager_entries = _tracker_entries(mod_manager_tracker, lambda replacement: replacement.get("source") == "mod_manager")
        browser_entries = None
        if browser_tracker.exists():
            browser_entries = _tracker_entries(browser_tracker, lambda replacement: replacement.get("source") != "mod_manager")
    except OSError as e:
        logger.error(f"mod_tracker.json of {game_id} could not be read, so it stays for a later start: {e}")
        return
    applied = load_applied_changes(game_id)
    if mod_manager_entries is not None:
        applied[MOD_MANAGER]["replacements"] = mod_manager_entries
    if browser_entries is not None:
        applied[BROWSER]["replacements"] = copy.deepcopy(browser_entries)
        draft_file = get_game_browser_changes_file(game_id)
        if not draft_file.exists():
            with replaced_when_written(draft_file) as partial_draft:
                partial_draft.write_text(json.dumps(browser_entries, indent=2), encoding="utf-8")
    save_applied_changes(game_id, applied)
    for tracker_file in {mod_manager_tracker, browser_tracker}:
        tracker_file.unlink(missing_ok=True)
    logger.info(f"Split mod_tracker.json of {game_id} into the Mod Manager's and the Browser's applied changes")


def record_mods_already_applied(game_id):
    # Older builds applied mods without noting which, but each WEM they put in the game sits in the folder of its mod.
    if applied_mods_file(game_id).exists():
        return
    mods_dir = resolve_mod_library_dir(game_id) / "mods"
    mod_uuids = set()
    for replacements in load_applied_changes(game_id)[MOD_MANAGER]["replacements"].values():
        for replacement in replacements.values():
            wem_path = Path(replacement.get("wem_path") or "")
            if wem_path.is_relative_to(mods_dir):
                mod_uuids.add(wem_path.relative_to(mods_dir).parts[0])
    for metadata_file in mods_dir.glob("*/metadata.json"):
        metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
        if metadata.get("hirc_patches") or metadata.get("hirc_playlist_patches"):
            mod_uuids.discard(metadata_file.parent.name)
    if mod_uuids:
        save_applied_mod_uuids(game_id, mod_uuids)


def move_legacy_patch_backups(persistent_root: Path, game) -> int:
    # Older versions kept the pristine Patch.pck and Hotfix.pck next to the live files, where the game's wipes of Persistent took them.
    # A copy that does not match the game's tag of the current original goes, since restoring it would make the game download its files again.
    current_tag_by_override = patch_backup.listed_override_tags(persistent_root, game)
    moved = 0
    for old_backup in persistent_root.rglob(f"*{patch_backup.BACKUP_SUFFIX}"):
        live_pck = old_backup.with_suffix("")
        if not game.is_protected_pck(live_pck.name):
            continue
        try:
            live_rel = live_pck.relative_to(persistent_root).as_posix()
            current_tag = current_tag_by_override.get(live_rel)
            if current_tag is not None and xxh64_tag(old_backup) != current_tag:
                old_backup.chmod(0o644)
                old_backup.unlink()
                logger.info(f"Removed the legacy backup {old_backup.name}, which is not the current original")
                continue
            if not patch_backup.store_backup_copy(old_backup, live_pck, persistent_root, game):
                continue
            old_backup.chmod(0o644)
            old_backup.unlink()
            moved += 1
            logger.info(f"Migrated legacy backup {old_backup.name} into the state dir")
        except Exception as e:
            logger.error(f"Failed to migrate legacy backup {old_backup.name}: {e}")
    return moved


def adopt_old_root_copies(persistent_root: Path, game) -> int:
    # Backups taken and copies restored under an older audio root fill the slot of the override they match, or are removed.
    listed = patch_backup.listed_override_tags(persistent_root, game)
    if not listed:
        return 0
    root = patch_backup.backup_root(game.id)
    ledger = patch_backup.load_ledger(game.id)
    loaded_ledger = dict(ledger)
    strays = []
    for bfile in list(root.rglob(f"*{patch_backup.BACKUP_SUFFIX}")) if root.exists() else []:
        relative_path = bfile.relative_to(root)
        rel_key = relative_path.with_name(relative_path.name[:-len(patch_backup.BACKUP_SUFFIX)]).as_posix()
        if rel_key not in listed:
            ledger.pop(rel_key, None)
            strays.append(bfile)
    for pck in persistent_root.rglob("*.pck"):
        if game.is_protected_pck(pck.name) and pck.relative_to(persistent_root).as_posix() not in listed:
            strays.append(pck)
    adopted = 0
    for stray in strays:
        try:
            owner_rel = _adopt_pristine_copy(stray, listed, persistent_root, game, ledger)
            if owner_rel:
                adopted += 1
                logger.info(f"Kept the stray copy {stray} as the original of {owner_rel}")
                continue
            stray.chmod(0o644)
            stray.unlink()
            logger.info(f"Removed the stray copy {stray}")
        except OSError as e:
            logger.error(f"Failed to sort out the stray copy {stray}: {e}")
    if ledger != loaded_ledger:
        patch_backup.save_ledger(game.id, ledger)
    return adopted


def _adopt_pristine_copy(copy_path, listed, persistent_root, game, ledger):
    # Moves a copy into the backup slot of the override whose current tag its content hashes to.
    # A slot whose backup is not the current original counts as empty, since the check of the backups comes later in the Apply and drops it.
    tag = xxh64_tag(copy_path)
    for rel_key, current_tag in listed.items():
        slot = patch_backup.backup_path(persistent_root / rel_key, persistent_root, game.id)
        if current_tag != tag or (slot.exists() and ledger.get(rel_key) == current_tag):
            continue
        # The stray copy goes only once the slot holds all of it, like a legacy backup.
        slot.parent.mkdir(parents=True, exist_ok=True)
        copy_path.chmod(0o644)
        copy_file_atomically(copy_path, slot)
        copy_path.unlink()
        ledger[rel_key] = tag
        return rel_key
    return None


def convert_first_editor_mod(metadata: dict, streaming_root, game) -> int:
    # The mod's added WEMs are marked first, while its patches still name them.
    marked = mark_first_editor_adds(metadata, streaming_root)
    return marked + _convert_first_editor_patches(metadata, "hirc_patches", "hirc_playlist_patches", streaming_root, game)


def mark_first_editor_adds(metadata: dict, streaming_root) -> int:
    # The WEMs a first-editor mod remaps its tracks to are its own, yet some made with XXAR 1.1.4 carry them without is_add.
    # One the game does not hold becomes an add, so "Import for Editing" brings it in and the apply moves it if the game ever takes its id.
    remapped_ids = {remap["new_source_id"] for patch in metadata.get("hirc_patches") or [] for remap in patch.get("source_remaps") or []
                    if isinstance(remap.get("new_source_id"), int)}
    if not remapped_ids or metadata.get("format_version") not in ("2.0", "3.0") or not streaming_root:
        return 0
    new_ids = remapped_ids - get_original_id_index(Path(streaming_root))
    marked = 0
    for bnk_entries in (metadata.get("replacements") or {}).values():
        for files in bnk_entries.values():
            for file_id, replacement in files.items():
                if str(file_id).isdigit() and int(file_id) in new_ids and not replacement.get("is_add"):
                    replacement["is_add"] = True
                    marked += 1
    return marked


def _convert_first_editor_patches(holder: dict, track_key: str, playlist_key: str, streaming_root, game) -> int:
    # The converted groups follow the holder's own object patches, as the first editor's patches applied on top of them.
    track_patches, playlist_patches = holder.get(track_key) or [], holder.get(playlist_key) or []
    if not (track_patches or playlist_patches) or not streaming_root or not Path(streaming_root).exists():
        return 0
    try:
        groups, left_track_patches, left_playlist_patches = first_editor_object_patches(track_patches, playlist_patches, Path(streaming_root), game)
    except Exception:
        logger.exception("The first editor's patches could not be converted, so they stay for a later try")
        return 0
    converted = len(track_patches) + len(playlist_patches) - len(left_track_patches) - len(left_playlist_patches)
    if not converted:
        return 0
    holder["hirc_object_patches"] = (holder.get("hirc_object_patches") or []) + groups
    for key, left in ((track_key, left_track_patches), (playlist_key, left_playlist_patches)):
        if left:
            holder[key] = left
        else:
            holder.pop(key, None)
    return converted


def first_editor_object_patches(track_patches: list, playlist_patches: list, streaming_root: Path, game) -> tuple:
    patches_by_bnk_id = defaultdict(lambda: ([], []))
    for patch in track_patches:
        patches_by_bnk_id[int(patch["bnk_id"])][0].append(patch)
    for patch in playlist_patches:
        patches_by_bnk_id[int(patch["bnk_id"])][1].append(patch)
    groups, left_track_patches, left_playlist_patches = [], [], []
    for bnk_id, (bnk_track_patches, bnk_playlist_patches) in patches_by_bnk_id.items():
        found = _original_bnk(streaming_root, [patch.get("pck_name") for patch in bnk_track_patches + bnk_playlist_patches], bnk_id, game)
        if found is None:
            logger.warning(f"Bank {bnk_id} of the first editor's patches is in no pck of the game now, so they wait")
            left_track_patches += bnk_track_patches
            left_playlist_patches += bnk_playlist_patches
            continue
        pck_name, bnk_bytes = found
        objects = legacy_object_patches(bnk_bytes, bnk_track_patches, bnk_playlist_patches)
        if objects:
            groups.append({"pck_name": pck_name, "bnk_id": bnk_id, "objects": objects})
    return groups, left_track_patches, left_playlist_patches


def _original_bnk(streaming_root: Path, named_pcks: list, bnk_id: int, game):
    for pck_path in bnk_pcks(streaming_root, named_pcks, game):
        try:
            indexer = PCKIndexer(str(pck_path))
            bnk = next((entry for entry in indexer.build_index().get("bnks") or [] if entry["id"] == bnk_id), None)
            if bnk is not None:
                return pck_path.relative_to(streaming_root).as_posix(), indexer.extract_single_file(bnk_id, "bnk", bnk["lang_id"])
        except Exception:
            logger.exception(f"{pck_path.name} could not be read while looking for bank {bnk_id}")
    return None
