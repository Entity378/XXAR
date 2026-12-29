import io
import shutil
from collections import defaultdict
from pathlib import Path

from src.games.game_registry import DEFAULT_GAME_ID, detect_game_id_from_path, get_game
from src.mods.persistent_originals import locate_source_pck
from src.system.atomic_files import replaced_when_written
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.hirc_bnk_edits import apply_bnk_edits
from src.wwise.hirc_node_props import apply_node_prop_patches
from src.wwise.hirc_music_bnk import apply_object_patches, chained_clips, parse_music_bnk
from src.wwise.hirc_music_pieces import PIECE_KIND, with_music_pieces
from src.wwise.hirc_switch_edits import apply_switch_edits
from src.wwise.pck_indexer import PCKIndexer
from src.wwise.pck_packer import PCKPacker
from src.wwise.wem_format import CODEC_PLUGIN_IDS, riff_format, streamed_media_size

logger = get_logger(__name__)

# A WEM's fmt chunk sits in its first bytes, so these are all its codec needs.
_WEM_HEAD_SIZE = 512
# How a track cuts its WEMs, and where its segment starts, loops and ends.
_LOOP_FIELDS = ("clips", "sub_count", "type", "entry", "exit", "dur")


def _patchable_pck(pck_path, streaming_root, game) -> bool:
    return pck_path is not None and pck_path.is_file() and pck_path.is_relative_to(streaming_root) and not game.is_protected_pck(pck_path.name)


def named_patch_bnks(patch_groups, streaming_root, game) -> set:
    # The (pck name, bnk id) of every patch group that names a pck the game has, which apply_hirc_patches changes in that pck.
    bnks = set()
    for group in patch_groups:
        if not group.get("pck_name") or group.get("bnk_id") is None:
            continue
        pck_path = locate_source_pck(streaming_root, group["pck_name"])
        if _patchable_pck(pck_path, streaming_root, game):
            pck_name = pck_path.relative_to(streaming_root).as_posix()
            bnks.add((pck_name, int(group["bnk_id"])))
    return bnks


def bnk_pcks(streaming_root, named_pcks, game):
    # GI keeps many music banks outside the soundbank glob (Minimum, BeyondUGC, MusicGame), and the protected overrides are never written.
    candidates = [locate_source_pck(streaming_root, pck_name) for pck_name in named_pcks if pck_name]
    candidates += sorted(streaming_root.rglob(game.soundbank_pck_glob)) + sorted(streaming_root.rglob("*.pck"))
    seen = set()
    for pck_path in candidates:
        if pck_path not in seen and _patchable_pck(pck_path, streaming_root, game):
            seen.add(pck_path)
            yield pck_path


def _played_wem_ids(tracks) -> set:
    wem_ids = set()
    for track in tracks:
        # A clip can have no WEM and only post an event.
        wem_ids.update(clip["src"] for clip in track["clips"] if clip["src"])
    return wem_ids


def _patched_tracks(game_tracks, patches) -> dict:
    tracks = dict(game_tracks)
    for patch in patches:
        if patch["id"] in tracks:
            fields = patch.get("fields") or {}
            tracks[patch["id"]] = dict(tracks[patch["id"]], **fields)
    return tracks


def _loop_is_replaced(tracks, replaced_wem_ids) -> bool:
    # Of an intro and its loop only the loop counts, while WEMs that play together share one loop, so any of them does.
    chain = chained_clips(tracks)
    if chain:
        return chain[-1]["src"] in replaced_wem_ids
    return True


def _fields_of_replaced_wems(bnk_bytes, patches, replaced_wem_ids) -> tuple:
    # Loop points, cuts and volume are made for one WEM, so where a mod replaces it they go with that mod.
    # These are the fields, by object id, the patches must leave to it; a segment they give a WEM of their own is all theirs.
    model, _ = parse_music_bnk(bnk_bytes)
    patched_tracks = _patched_tracks(model["tracks"], patches)
    fields_by_object_id = defaultdict(set)
    wem_ids_by_object_id = {}
    for segment_id, segment in model["segments"].items():
        track_ids = [track_id for track_id in segment["tracks"] if track_id in model["tracks"]]
        game_tracks = [model["tracks"][track_id] for track_id in track_ids]
        tracks = [patched_tracks[track_id] for track_id in track_ids]
        wem_ids = _played_wem_ids(tracks)
        if wem_ids != _played_wem_ids(game_tracks) or not wem_ids & replaced_wem_ids:
            continue
        for object_id in [segment_id] + track_ids:
            wem_ids_by_object_id[object_id] = wem_ids & replaced_wem_ids
        for track_id in track_ids:
            if _played_wem_ids([patched_tracks[track_id]]) & replaced_wem_ids:
                fields_by_object_id[track_id].add("vol")
        if _loop_is_replaced(tracks, replaced_wem_ids):
            for object_id in [segment_id] + track_ids:
                fields_by_object_id[object_id].update(_LOOP_FIELDS)
    return fields_by_object_id, wem_ids_by_object_id


def _own_time_patches(game_bytes, patched_bytes, replaced_wem_ids) -> list:
    # A segment that plays a WEM of the patches next to a replaced one keeps the length they give it.
    # The loop step takes the length of the replaced WEM, so these patches put the times back after it.
    game_model, _ = parse_music_bnk(game_bytes)
    model, _ = parse_music_bnk(patched_bytes)
    time_patches = []
    for segment_id, segment in model["segments"].items():
        tracks = [model["tracks"][track_id] for track_id in segment["tracks"] if track_id in model["tracks"]]
        game_tracks = [game_model["tracks"][track_id] for track_id in segment["tracks"] if track_id in game_model["tracks"]]
        wem_ids, game_wem_ids = _played_wem_ids(tracks), _played_wem_ids(game_tracks)
        own_wem_ids = wem_ids - game_wem_ids
        kept_wem_ids = wem_ids & game_wem_ids
        kept_replaced_wem_ids = kept_wem_ids & replaced_wem_ids
        # The loop step moves an intro and its loop as one, whoever brings them.
        if own_wem_ids and kept_replaced_wem_ids and not chained_clips(tracks):
            times = {"entry": segment["entry"], "exit": segment["exit"], "dur": segment["dur"]}
            time_patches.append({"kind": "segment", "id": segment_id, "fields": times})
    return time_patches


def _leave_out_fields(patches, fields_by_object_id, wem_ids_by_object_id):
    # What is left out stays on the patch, so the rebuild can put in what the editor's page sets after the loop step.
    for patch in patches:
        fields = patch.get("fields") or {}
        patch["left_out"] = {}
        patch["left_out_for"] = wem_ids_by_object_id.get(patch["id"])
        for field in fields_by_object_id[patch["id"]]:
            if field in fields:
                patch["left_out"][field] = fields.pop(field)


class _WemHeads:
    def __init__(self, streaming_root, game, replaced_wem_paths):
        self.streaming_root = streaming_root
        self.game = game
        self.replaced_wem_paths = replaced_wem_paths
        self.loose_wem_starts = None
        self.plugin_ids = {}

    def plugin_id(self, wem_id):
        if wem_id not in self.plugin_ids:
            head = self._head(wem_id)
            wem_format = riff_format(io.BytesIO(head)) if head else None
            self.plugin_ids[wem_id] = CODEC_PLUGIN_IDS.get(wem_format[0]) if wem_format else None
            if self.plugin_ids[wem_id] is None:
                logger.warning(f"WEM {wem_id} has no codec XXAR knows, so its new source keeps the codec of the entry it replaces")
        return self.plugin_ids[wem_id]

    def media_size(self, wem_id):
        head = self._head(wem_id)
        return streamed_media_size(io.BytesIO(head)) if head else None

    def _head(self, wem_id):
        replaced_path = self.replaced_wem_paths.get(wem_id)
        if replaced_path:
            try:
                with open(replaced_path, "rb") as wem_file:
                    return wem_file.read(_WEM_HEAD_SIZE)
            except OSError as e:
                logger.warning(f"Could not read WEM {wem_id} at {replaced_path}: {e}")
                return None
        if self.loose_wem_starts is None:
            loose_wem_starts = {}
            for pck_path in sorted(self.streaming_root.rglob("*.pck")):
                if self.game.is_protected_pck(pck_path.name):
                    continue
                try:
                    index = PCKIndexer(str(pck_path)).build_index()
                except Exception as e:
                    logger.warning(f"Could not index {pck_path.name}: {e}")
                    continue
                for entry in index.get("sounds", []) + index.get("externals", []):
                    loose_wem_starts.setdefault(entry["id"], (pck_path, entry["offset"]))
            self.loose_wem_starts = loose_wem_starts
        start = self.loose_wem_starts.get(wem_id)
        if start is None:
            return None
        pck_path, offset = start
        with open(pck_path, "rb") as pck_file:
            pck_file.seek(offset)
            return pck_file.read(_WEM_HEAD_SIZE)


def _objects_by_pck(groups) -> dict:
    objects_by_pck = defaultdict(lambda: defaultdict(list))
    for group in groups or []:
        if group.get("bnk_id") is not None and group.get("pck_name"):
            objects_by_pck[group["pck_name"]][int(group["bnk_id"])].extend(group.get("objects") or [])
    return objects_by_pck


def apply_hirc_patches(streaming_root, persistent_root, status_callback=None, object_patches=None, node_prop_patches=None, switch_edits=None,
                       bnk_edits=None, replaced_wem_paths=None):
    # Object patches rewrite whole objects and run first, so switch edits, property patches and bank edits stack on them.
    apply_summary = {"patched_files": 0, "patched_bnks": 0, "written_paths": [], "failed_pcks": [], "missing_bnk_ids": [], "own_time_patches": []}
    missing_bnk_ids = set()
    if not object_patches and not node_prop_patches and not switch_edits and not bnk_edits:
        return apply_summary
    streaming_root = Path(streaming_root) if streaming_root else None
    persistent_root = Path(persistent_root) if persistent_root else None
    if not streaming_root or not streaming_root.exists() or not persistent_root:
        logger.warning("Missing streaming/persistent root; skipping HIRC patches")
        return apply_summary
    game = get_game(detect_game_id_from_path(streaming_root, default=DEFAULT_GAME_ID))
    wem_heads = _WemHeads(streaming_root, game, replaced_wem_paths or {})

    # An object group goes to the pck it names, as the editor patches each copy of a bank on its own.
    # A group whose pck is gone, as in a mod made before a game update, goes by bnk id to the first pck that holds the bank.
    object_groups = [(int(group["bnk_id"]), group.get("pck_name"), group.get("objects") or [])
                     for group in object_patches or [] if group.get("bnk_id") is not None]
    present_object_pcks = {pck_name for _, pck_name, _ in object_groups
                           if pck_name and _patchable_pck(locate_source_pck(streaming_root, pck_name), streaming_root, game)}
    # Property patches and switch edits stay in the pck they name, since a voice bank has the same id in every language pck.
    node_patches_by_pck = _objects_by_pck(node_prop_patches)
    switch_edits_by_pck = _objects_by_pck(switch_edits)
    # The state groups and triggers name their banks the same way, since a copy of Init or of an event bank lives in several pcks.
    bnk_edits_by_pck = defaultdict(lambda: defaultdict(list))
    for edit in bnk_edits or []:
        if edit.get("bnk_id") is not None and edit.get("pck_name"):
            bnk_edits_by_pck[edit["pck_name"]][int(edit["bnk_id"])].append(edit)
    unresolved_bnk_ids = {bnk_id for bnk_id, pck_name, _ in object_groups if pck_name not in present_object_pcks}
    unresolved_named_pcks = set(node_patches_by_pck) | set(switch_edits_by_pck) | set(bnk_edits_by_pck) | present_object_pcks
    named_pcks = [patch.get("pck_name") for patch in [*(node_prop_patches or []), *(switch_edits or []), *(bnk_edits or []), *(object_patches or [])]]

    for bnk_pck in bnk_pcks(streaming_root, named_pcks, game):
        if not unresolved_bnk_ids and not unresolved_named_pcks:
            break
        # The patches are worked out on the pck the overlay starts from, so a pck they leave as it is is never copied or written.
        # Its banks come from there too, since a rebuilt overlay can hold a bank only an override had, or have other offsets than StreamingAssets.
        overlay_pck = persistent_root / bnk_pck.relative_to(streaming_root)
        source_pck = overlay_pck if overlay_pck.exists() else bnk_pck
        try:
            source_bnks = PCKIndexer(str(source_pck)).build_index().get("bnks", [])
        except Exception:
            continue
        bnk_ids_in_pck = {bnk["id"] for bnk in source_bnks}
        pck_name = bnk_pck.relative_to(streaming_root).as_posix()
        named_here = pck_name in unresolved_named_pcks
        node_patches_here = node_patches_by_pck.get(pck_name, {}) if named_here else {}
        switch_edits_here = switch_edits_by_pck.get(pck_name, {}) if named_here else {}
        bnk_edits_here = bnk_edits_by_pck.get(pck_name, {}) if named_here else {}
        object_bnk_ids_here = {bnk_id for bnk_id, group_pck, _ in object_groups if group_pck == pck_name} if named_here else set()
        unresolved_named_pcks.discard(pck_name)
        bnk_ids_named_here = set(node_patches_here) | set(switch_edits_here) | set(bnk_edits_here) | object_bnk_ids_here
        for bnk_id in bnk_ids_named_here - bnk_ids_in_pck:
            logger.warning(f"Bank {bnk_id} is not in {pck_name}, the patches that name that pck are skipped")
            missing_bnk_ids.add(bnk_id)
        matched_bnk_ids = unresolved_bnk_ids & bnk_ids_in_pck
        named_bnk_ids = bnk_ids_named_here & bnk_ids_in_pck
        if not matched_bnk_ids and not named_bnk_ids:
            continue
        unresolved_bnk_ids -= matched_bnk_ids

        try:
            bnk_info_by_id = {bnk["id"]: bnk for bnk in source_bnks}
            # Patch each bank in memory, since an object rewrite or an inserted property can change its size.
            modified = {}
            own_time_patches = []
            resized = False
            with open(source_pck, "rb") as source_file:
                for bnk_id in matched_bnk_ids | named_bnk_ids:
                    bnk_info = bnk_info_by_id.get(bnk_id)
                    if bnk_info is None:
                        continue
                    # A bnk id the patches by id already found in an earlier pck takes here only the patches that name this pck.
                    # The object groups keep the order of their list, so a later page still wins the same field.
                    found_by_id = bnk_id in matched_bnk_ids
                    source_file.seek(bnk_info["offset"])
                    source_bytes = source_file.read(bnk_info["size"])
                    objects = [patch for group_bnk_id, group_pck, group_objects in object_groups if group_bnk_id == bnk_id
                               and (group_pck == pck_name and named_here if group_pck in present_object_pcks else found_by_id) for patch in group_objects]
                    if replaced_wem_paths and objects:
                        fields_by_object_id, wem_ids_by_object_id = _fields_of_replaced_wems(source_bytes, objects, set(replaced_wem_paths))
                        _leave_out_fields(objects, fields_by_object_id, wem_ids_by_object_id)
                    # New pieces of music go in first, so the patches that set their fields find them.
                    pieces = [patch for patch in objects if patch.get("kind") == PIECE_KIND]
                    piece_bytes, created_count = with_music_pieces(source_bytes, pieces, wem_heads.plugin_id, wem_heads.media_size)
                    new_bytes, object_count = apply_object_patches(piece_bytes, [patch for patch in objects if patch.get("kind") != PIECE_KIND],
                                                                   wem_heads.plugin_id)
                    object_count += created_count
                    new_bytes, switch_count = apply_switch_edits(new_bytes, switch_edits_here.get(bnk_id, []))
                    new_bytes, node_count = apply_node_prop_patches(new_bytes, node_patches_here.get(bnk_id, []))
                    new_bytes, edit_count = apply_bnk_edits(new_bytes, bnk_edits_here.get(bnk_id, []))
                    object_count += switch_count + node_count + edit_count
                    if object_count <= 0 or new_bytes == source_bytes:
                        continue
                    modified[bnk_id] = (bnk_info["lang_id"], bytes(new_bytes))
                    if replaced_wem_paths and objects:
                        time_patches = _own_time_patches(source_bytes, new_bytes, set(replaced_wem_paths))
                        own_time_patches.append({"pck_name": pck_name, "bnk_id": bnk_id, "objects": time_patches})
                    if len(new_bytes) != bnk_info["size"]:
                        resized = True
                    logger.info(f"{pck_name}:{bnk_id} -> {object_count} object(s)")

            if not modified:
                continue

            overlay_pck.parent.mkdir(parents=True, exist_ok=True)
            with replaced_when_written(overlay_pck) as partial_pck:
                if resized:
                    packer = PCKPacker(str(source_pck), str(partial_pck))
                    try:
                        packer.load_original_pck()
                        for bnk_id, (lang_id, new_bytes) in modified.items():
                            packer.replace_bnk_raw(bnk_id, new_bytes, lang_id)
                        packer.pack()
                    finally:
                        packer.close()
                else:
                    # Some pcks such as Minimum.pck come read-only, and copyfile, unlike copy2, leaves that flag out.
                    shutil.copyfile(source_pck, partial_pck)
                    with open(partial_pck, "r+b") as overlay_file:
                        for bnk_id, (_, new_bytes) in modified.items():
                            overlay_file.seek(bnk_info_by_id[bnk_id]["offset"])
                            overlay_file.write(new_bytes)
            apply_summary["written_paths"].append(overlay_pck)
            apply_summary["own_time_patches"] += own_time_patches
            apply_summary["patched_bnks"] += len(modified)
            apply_summary["patched_files"] += 1
        except Exception:
            logger.exception(f"Failed to patch {pck_name}")
            apply_summary["failed_pcks"].append(pck_name)

    if unresolved_bnk_ids:
        logger.warning(f"Bank(s) not found in any pck, skipped: {sorted(unresolved_bnk_ids)}")
    if unresolved_named_pcks:
        logger.warning(f"pck(s) of property patches, switch edits and state edits not found, skipped: {sorted(unresolved_named_pcks)}")
    missing_bnk_ids |= unresolved_bnk_ids | {bnk_id for patches_by_pck in (node_patches_by_pck, switch_edits_by_pck, bnk_edits_by_pck)
                                             for pck_name in unresolved_named_pcks for bnk_id in patches_by_pck.get(pck_name, {})}
    apply_summary["missing_bnk_ids"] = sorted(missing_bnk_ids)
    patched_files = apply_summary["patched_files"]
    if status_callback and patched_files == 1:
        status_callback(localized("HIRC patches applied in 1 bank file."))
    elif status_callback and patched_files:
        status_callback(localized("HIRC patches applied in %1 bank files.", patched_files))
    return apply_summary
