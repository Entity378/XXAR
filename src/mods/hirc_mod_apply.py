# Apply offset-free HIRC patches (by bnk and object id) carried by add-based mods and by the HIRC editor, with its property edits and bank edits.
# Size-preserving edits are written over a copy of the pck; a bnk that changes size triggers a pck repack.

import io
import shutil
from collections import defaultdict
from pathlib import Path

from src.games.game_registry import DEFAULT_GAME_ID, detect_game_id_from_path, get_game
from src.mods.persistent_originals import locate_source_pck
from src.system.atomic_files import replaced_when_written
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.hirc_bank_edits import apply_bank_edits
from src.wwise.hirc_node_props import apply_node_prop_patches
from src.wwise.music_bank import apply_object_patches
from src.wwise.pck_indexer import PCKIndexer
from src.wwise.pck_packer import PCKPacker
from src.wwise.wem_format import CODEC_PLUGIN_IDS, riff_format

logger = get_logger(__name__)

# A WEM's fmt chunk sits in its first bytes, so these are all its codec needs.
_WEM_HEAD_SIZE = 512


def _rebuild_overlay(source_pck, overlay_pck, stage):
    # stage(packer) feeds a rebuild of source_pck, which replaces the overlay once complete, so a failed rebuild leaves it as it was.
    overlay_pck.parent.mkdir(parents=True, exist_ok=True)
    with replaced_when_written(overlay_pck) as partial_pck:
        packer = PCKPacker(str(source_pck), str(partial_pck))
        try:
            packer.load_original_pck()
            stage(packer)
            packer.pack(use_patching=False)
        finally:
            packer.close()


def _patch_overlay(source_pck, overlay_pck, modified, bank_info_by_id):
    # Bnks that keep their size are written over a copy of source_pck, which replaces the overlay once complete.
    overlay_pck.parent.mkdir(parents=True, exist_ok=True)
    with replaced_when_written(overlay_pck) as partial_pck:
        shutil.copy2(source_pck, partial_pck)
        # Some pcks such as Minimum.pck come read-only, and copy2 keeps that.
        partial_pck.chmod(0o644)
        with open(partial_pck, "r+b") as overlay_file:
            for bnk_id, (_, new_bytes) in modified.items():
                overlay_file.seek(bank_info_by_id[bnk_id]["offset"])
                overlay_file.write(new_bytes)


def _overlay_path(source_pck, streaming_root, persistent_root) -> Path:
    # The Persistent overlay of a pck mirrors its StreamingAssets location.
    return persistent_root / source_pck.relative_to(streaming_root)


def _patchable_pck(pck_path, streaming_root, game) -> bool:
    # A pck of the game's StreamingAssets, which is never a protected override.
    return pck_path is not None and pck_path.is_file() and pck_path.is_relative_to(streaming_root) and not game.is_protected_pck(pck_path.name)


def bank_pcks(streaming_root, named_pcks, game):
    # A bnk is found by id wherever the game keeps it: in the pck its patch names, then in the soundbank pcks, then in any other pck.
    # GI keeps many music banks outside the soundbank glob (Minimum, BeyondUGC, MusicGame), and the protected overrides are never written.
    candidates = [locate_source_pck(streaming_root, pck_name) for pck_name in dict.fromkeys(named_pcks) if pck_name]
    candidates += sorted(streaming_root.rglob(game.soundbank_pck_glob)) + sorted(streaming_root.rglob("*.pck"))
    seen = set()
    for pck_path in candidates:
        if _patchable_pck(pck_path, streaming_root, game) and pck_path not in seen:
            seen.add(pck_path)
            yield pck_path


def _loose_wem_starts(streaming_root, game) -> dict:
    # Where each loose WEM of StreamingAssets starts, in the pcks the game can stream it from.
    starts = {}
    for pck_path in sorted(streaming_root.rglob("*.pck")):
        if game.is_protected_pck(pck_path.name):
            continue
        try:
            index = PCKIndexer(str(pck_path)).build_index()
        except Exception as e:
            logger.warning(f"[HIRC mod] Could not index {pck_path.name}: {e}")
            continue
        for entry in index.get("sounds", []) + index.get("externals", []):
            starts.setdefault(entry["id"], (pck_path, entry["offset"]))
    return starts


class _WemCodecs:
    # The codec plugin of a WEM a patched track starts to play, read in the file the rebuild wrote for it or else in the game's loose copy.
    # The game's pcks are indexed only for a WEM the rebuild did not write.

    def __init__(self, streaming_root, game, replaced_wem_paths):
        self.streaming_root = streaming_root
        self.game = game
        self.replaced_wem_paths = replaced_wem_paths
        self.loose_wem_starts = None
        self.plugin_ids = {}

    def plugin_id(self, wem_id):
        if wem_id not in self.plugin_ids:
            wem_format = self._wem_format(wem_id)
            self.plugin_ids[wem_id] = CODEC_PLUGIN_IDS.get(wem_format[0]) if wem_format else None
            if self.plugin_ids[wem_id] is None:
                logger.warning(f"[HIRC mod] WEM {wem_id} has no codec XXAR knows, so its new source keeps the codec of the entry it replaces")
        return self.plugin_ids[wem_id]

    def _wem_format(self, wem_id):
        replaced_path = self.replaced_wem_paths.get(wem_id)
        if replaced_path:
            try:
                with open(replaced_path, "rb") as wem_file:
                    return riff_format(io.BytesIO(wem_file.read(_WEM_HEAD_SIZE)))
            except OSError as e:
                logger.warning(f"[HIRC mod] Could not read WEM {wem_id} at {replaced_path}: {e}")
                return None
        if self.loose_wem_starts is None:
            self.loose_wem_starts = _loose_wem_starts(self.streaming_root, self.game)
        start = self.loose_wem_starts.get(wem_id)
        if start is None:
            return None
        pck_path, offset = start
        with open(pck_path, "rb") as pck_file:
            pck_file.seek(offset)
            return riff_format(io.BytesIO(pck_file.read(_WEM_HEAD_SIZE)))


def apply_hirc_patches(streaming_root, persistent_root, status_cb=None, object_patches=None, node_prop_patches=None, bank_edits=None,
                       replaced_wem_paths=None):
    # Object patches rewrite whole objects and run first, so property patches and bank edits stack on them.
    # Each bnk is found by id; the summary counts patched files and bnks, lists the overlays written, the pcks that failed and the bnks not found.
    apply_summary = {"patched_files": 0, "patched_bnks": 0, "written_paths": [], "failed_pcks": [], "missing_bnk_ids": []}
    missing_bnk_ids = set()
    if not object_patches and not node_prop_patches and not bank_edits:
        return apply_summary
    streaming_root = Path(streaming_root) if streaming_root else None
    persistent_root = Path(persistent_root) if persistent_root else None
    if not streaming_root or not streaming_root.exists() or not persistent_root:
        logger.warning("[HIRC mod] Missing streaming/persistent root; skipping HIRC patches")
        return apply_summary
    game = get_game(detect_game_id_from_path(streaming_root, default=DEFAULT_GAME_ID))
    wem_codecs = _WemCodecs(streaming_root, game, replaced_wem_paths or {})

    # An object group goes to the pck it names, as the editor patches each copy of a bank on its own.
    # A group whose pck is gone, as in a mod made before a game update, goes by bnk id to the first pck that holds the bnk.
    object_groups = [(int(group["bnk_id"]), group.get("pck_name"), group.get("objects") or [])
                     for group in object_patches or [] if group.get("bnk_id") is not None]
    present_object_pcks = {pck_name for _, pck_name, _ in object_groups
                           if pck_name and _patchable_pck(locate_source_pck(streaming_root, pck_name), streaming_root, game)}
    # Property patches stay in the pck they name, since a voice bnk has the same id in every language pck.
    node_patches_by_pck = defaultdict(lambda: defaultdict(list))
    for group in node_prop_patches or []:
        if group.get("bnk_id") is not None and group.get("pck_name"):
            node_patches_by_pck[group["pck_name"]][int(group["bnk_id"])].extend(group.get("objects") or [])
    # The state groups and triggers name their banks the same way, since a copy of Init or of an event bank lives in several pcks.
    bank_edits_by_pck = defaultdict(lambda: defaultdict(list))
    for edit in bank_edits or []:
        if edit.get("bnk_id") is not None and edit.get("pck_name"):
            bank_edits_by_pck[edit["pck_name"]][int(edit["bnk_id"])].append(edit)
    unresolved_bnk_ids = {bnk_id for bnk_id, pck_name, _ in object_groups if pck_name not in present_object_pcks}
    unresolved_named_pcks = set(node_patches_by_pck) | set(bank_edits_by_pck) | present_object_pcks
    named_pcks = [patch.get("pck_name") for patch in [*(node_prop_patches or []), *(bank_edits or []), *(object_patches or [])]]

    # The scan stops once every requested bnk and every named pck has been found.
    for bank_pck in bank_pcks(streaming_root, named_pcks, game):
        if not unresolved_bnk_ids and not unresolved_named_pcks:
            break
        try:
            bnk_ids_in_pck = {bank["id"] for bank in PCKIndexer(str(bank_pck)).build_index().get("banks", [])}
        except Exception:
            continue
        pck_name = bank_pck.relative_to(streaming_root).as_posix()
        named_here = pck_name in unresolved_named_pcks
        node_patches_here = node_patches_by_pck.get(pck_name, {}) if named_here else {}
        bank_edits_here = bank_edits_by_pck.get(pck_name, {}) if named_here else {}
        object_bnk_ids_here = {bnk_id for bnk_id, group_pck, _ in object_groups if group_pck == pck_name} if named_here else set()
        unresolved_named_pcks.discard(pck_name)
        for bnk_id in (set(node_patches_here) | set(bank_edits_here) | object_bnk_ids_here) - bnk_ids_in_pck:
            logger.warning(f"[HIRC mod] bnk {bnk_id} is not in {pck_name}, the patches that name that pck are skipped")
            missing_bnk_ids.add(bnk_id)
        matched_bnk_ids = unresolved_bnk_ids & bnk_ids_in_pck
        named_bnk_ids = (set(node_patches_here) | set(bank_edits_here) | object_bnk_ids_here) & bnk_ids_in_pck
        if not matched_bnk_ids and not named_bnk_ids:
            continue
        unresolved_bnk_ids -= matched_bnk_ids

        # The patches are worked out on the pck the overlay starts from, so a pck they leave as it is is never copied or written.
        overlay_pck = _overlay_path(bank_pck, streaming_root, persistent_root)
        source_pck = overlay_pck if overlay_pck.exists() else bank_pck
        try:
            # The source is indexed again, since a rebuilt overlay can have other bnk offsets than StreamingAssets.
            bank_info_by_id = {
                bank["id"]: bank for bank in PCKIndexer(str(source_pck)).build_index().get("banks", [])
            }
            # Patch each bnk in memory, since an object rewrite or an inserted property can change its size.
            # Then write size-preserving edits in place, or repack the whole pck if any bnk changed size.
            modified = {}  # bnk_id -> (lang_id, new_bytes)
            resized = False
            with open(source_pck, "rb") as source_file:
                for bnk_id in matched_bnk_ids | named_bnk_ids:
                    bank_info = bank_info_by_id.get(bnk_id)
                    if bank_info is None:
                        continue
                    # A bnk id the patches by id already found in an earlier pck takes here only the patches that name this pck.
                    # The object groups keep the order of their list, so a later page still wins the same field.
                    found_by_id = bnk_id in matched_bnk_ids
                    source_file.seek(bank_info["offset"])
                    source_bytes = source_file.read(bank_info["size"])
                    objects = [patch for group_bnk_id, group_pck, group_objects in object_groups if group_bnk_id == bnk_id
                               and (group_pck == pck_name and named_here if group_pck in present_object_pcks else found_by_id) for patch in group_objects]
                    new_bytes, object_count = apply_object_patches(source_bytes, objects, wem_codecs.plugin_id)
                    new_bytes, node_count = apply_node_prop_patches(new_bytes, node_patches_here.get(bnk_id, []))
                    new_bytes, edit_count = apply_bank_edits(new_bytes, bank_edits_here.get(bnk_id, []))
                    object_count += node_count + edit_count
                    # A bnk the patches write back byte for byte leaves its pck alone.
                    if object_count <= 0 or new_bytes == source_bytes:
                        continue
                    modified[bnk_id] = (bank_info["lang_id"], bytes(new_bytes))
                    if len(new_bytes) != bank_info["size"]:
                        resized = True
                    logger.info(f"[HIRC mod] {pck_name}:{bnk_id} -> {object_count} object(s)")

            if not modified:
                continue

            if resized:
                def stage(packer):
                    for bnk_id, (lang_id, new_bytes) in modified.items():
                        packer.replace_bnk_raw(bnk_id, new_bytes, lang_id)

                _rebuild_overlay(source_pck, overlay_pck, stage)
            else:
                _patch_overlay(source_pck, overlay_pck, modified, bank_info_by_id)
            apply_summary["written_paths"].append(overlay_pck)
            apply_summary["patched_bnks"] += len(modified)
            apply_summary["patched_files"] += 1
        except Exception:
            logger.exception(f"[HIRC mod] Failed to patch {pck_name}")
            apply_summary["failed_pcks"].append(pck_name)

    if unresolved_bnk_ids:
        logger.warning(f"[HIRC mod] bnk(s) not found in any pck, skipped: {sorted(unresolved_bnk_ids)}")
    if unresolved_named_pcks:
        logger.warning(f"[HIRC mod] pck(s) of property patches and state edits not found, skipped: {sorted(unresolved_named_pcks)}")
    missing_bnk_ids |= unresolved_bnk_ids | {bnk_id for patches_by_pck in (node_patches_by_pck, bank_edits_by_pck)
                                             for pck_name in unresolved_named_pcks for bnk_id in patches_by_pck.get(pck_name, {})}
    apply_summary["missing_bnk_ids"] = sorted(missing_bnk_ids)
    if status_cb and apply_summary["patched_files"]:
        status_cb(localized("HIRC patches applied in %1 bank file(s).", apply_summary['patched_files']))
    return apply_summary
