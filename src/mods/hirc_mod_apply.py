import copy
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
from src.wwise.hirc_music_bnk import PATCH_FIELDS, apply_object_patches, chained_clips, parse_music_bnk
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
# The patches that write whole objects of the music: segments, tracks, playlists and new pieces.
_OBJECT_KINDS = list(PATCH_FIELDS) + [PIECE_KIND]


def _patchable_pck(pck_path, streaming_root, game) -> bool:
    return pck_path is not None and pck_path.is_file() and pck_path.is_relative_to(streaming_root) and not game.is_protected_pck(pck_path.name)


def _source_pck(pck_path, streaming_root, persistent_root):
    # The pck a patch starts from: what the rebuild already wrote, else the game's.
    overlay_pck = persistent_root / pck_path.relative_to(streaming_root)
    return overlay_pck if overlay_pck.exists() else pck_path


def named_patch_bnks(patches, streaming_root, game) -> set:
    # The (pck name, bnk id) of every bank the patches go to in a pck the game has, which apply_hirc_patches changes in that pck.
    named_bnks = set()
    for patch in patches:
        for pck_name, bnk_id in patch["bnks"]:
            named_bnks.add((pck_name, bnk_id))
    bnks = set()
    for pck_name, bnk_id in named_bnks:
        pck_path = locate_source_pck(streaming_root, pck_name)
        if _patchable_pck(pck_path, streaming_root, game):
            pck_name = pck_path.relative_to(streaming_root).as_posix()
            bnks.add((pck_name, bnk_id))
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


def _own_time_patches(game_bytes, patched_bytes, bnk, replaced_wem_ids) -> list:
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
            time_patches.append({"kind": "segment", "id": segment_id, "bnks": [bnk], "fields": times})
    return time_patches


def _leave_out_fields(patches, fields_by_object_id, wem_ids_by_object_id) -> list:
    # What is left out comes back as patches of its own, so the rebuild can put in what the editor's page sets after the loop step.
    left_out_patches = []
    for patch in patches:
        left_out_fields = {}
        for field in fields_by_object_id[patch["id"]]:
            if field in patch["fields"]:
                left_out_fields[field] = patch["fields"].pop(field)
        if left_out_fields:
            left_out_patches.append(dict(patch, fields=left_out_fields, left_out_for=wem_ids_by_object_id[patch["id"]]))
    return left_out_patches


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


def apply_hirc_patches(streaming_root, persistent_root, patches, status_callback=None, replaced_wem_paths=None):
    # Object patches rewrite whole objects and run first, so switch edits, property patches and bank edits stack on them.
    apply_summary = {"patched_files": 0, "patched_bnks": 0, "written_paths": [], "failed_pcks": [], "missing_bnk_ids": [],
                     "own_time_patches": [], "left_out_patches": []}
    if not patches:
        return apply_summary
    streaming_root = Path(streaming_root) if streaming_root else None
    persistent_root = Path(persistent_root) if persistent_root else None
    if not streaming_root or not streaming_root.exists() or not persistent_root:
        logger.warning("Missing streaming/persistent root; skipping HIRC patches")
        return apply_summary
    game = get_game(detect_game_id_from_path(streaming_root, default=DEFAULT_GAME_ID))
    replaced_wem_ids = set(replaced_wem_paths or {})
    wem_heads = _WemHeads(streaming_root, game, replaced_wem_paths or {})

    # A patch goes to the pcks it names, as the editor patches each copy of a bank on its own.
    # An object patch whose pck is gone, as in a mod made before a game update, goes by bnk id to the first pck that holds the bank.
    pck_path_by_name, lost_bnk_ids = {}, set()
    for patch in patches:
        for pck_name, bnk_id in patch["bnks"]:
            if pck_name not in pck_path_by_name:
                pck_path = locate_source_pck(streaming_root, pck_name)
                if not _patchable_pck(pck_path, streaming_root, game):
                    pck_path = None
                pck_path_by_name[pck_name] = pck_path
            if pck_path_by_name[pck_name] is None and patch["kind"] in _OBJECT_KINDS:
                lost_bnk_ids.add(bnk_id)
    pck_path_by_lost_bnk_id = {}
    if lost_bnk_ids:
        for pck_path in bnk_pcks(streaming_root, pck_path_by_name, game):
            source_pck = _source_pck(pck_path, streaming_root, persistent_root)
            try:
                source_bnks = PCKIndexer(str(source_pck)).build_index()["bnks"]
            except Exception:
                continue
            for bnk in source_bnks:
                if bnk["id"] in lost_bnk_ids:
                    pck_path_by_lost_bnk_id.setdefault(bnk["id"], pck_path)
            if len(pck_path_by_lost_bnk_id) == len(lost_bnk_ids):
                break
    # The other patches stay in the pck they name, since a voice bank has the same id in every language pck and Init has copies in several pcks.
    patches_by_pck_path = defaultdict(lambda: defaultdict(list))
    missing_bnk_ids = set()
    for patch in patches:
        for pck_name, bnk_id in patch["bnks"]:
            pck_path = pck_path_by_name[pck_name]
            if pck_path is None and patch["kind"] in _OBJECT_KINDS:
                pck_path = pck_path_by_lost_bnk_id.get(bnk_id)
            if pck_path is None:
                missing_bnk_ids.add(bnk_id)
                continue
            bnk_patch = copy.deepcopy(patch)
            bnk_patch["bnks"] = [[pck_path.relative_to(streaming_root).as_posix(), bnk_id]]
            patches_by_pck_path[pck_path][bnk_id].append(bnk_patch)
    if missing_bnk_ids:
        logger.warning(f"Bank(s) whose pck is not in the game, skipped: {sorted(missing_bnk_ids)}")

    for pck_path, patches_by_bnk_id in patches_by_pck_path.items():
        # The patches are worked out on the pck the overlay starts from, so a pck they leave as it is is never copied or written.
        # Its banks come from there too, since a rebuilt overlay can hold a bank only an override had, or have other offsets than StreamingAssets.
        source_pck = _source_pck(pck_path, streaming_root, persistent_root)
        pck_name = pck_path.relative_to(streaming_root).as_posix()
        overlay_pck = persistent_root / pck_name
        try:
            source_bnks = PCKIndexer(str(source_pck)).build_index()["bnks"]
            bnk_info_by_id = {bnk["id"]: bnk for bnk in source_bnks}
            # Patch each bank in memory, since an object rewrite or an inserted property can change its size.
            modified = {}
            own_time_patches = []
            resized = False
            with open(source_pck, "rb") as source_file:
                for bnk_id, bnk_patches in patches_by_bnk_id.items():
                    bnk_info = bnk_info_by_id.get(bnk_id)
                    if bnk_info is None:
                        logger.warning(f"Bank {bnk_id} is not in {pck_name}, the patches that name that pck are skipped")
                        missing_bnk_ids.add(bnk_id)
                        continue
                    source_file.seek(bnk_info["offset"])
                    source_bytes = source_file.read(bnk_info["size"])
                    # New pieces of music go in first, so the patches that set their fields find them.
                    pieces = [patch for patch in bnk_patches if patch["kind"] == PIECE_KIND]
                    object_patches = [patch for patch in bnk_patches if patch["kind"] in PATCH_FIELDS]
                    switch_patches = [patch for patch in bnk_patches if patch["kind"] == "switch"]
                    prop_patches = [patch for patch in bnk_patches if patch["kind"] == "props"]
                    if replaced_wem_ids and object_patches:
                        fields_by_object_id, wem_ids_by_object_id = _fields_of_replaced_wems(source_bytes, object_patches, replaced_wem_ids)
                        apply_summary["left_out_patches"] += _leave_out_fields(object_patches, fields_by_object_id, wem_ids_by_object_id)
                    new_bytes, piece_count = with_music_pieces(source_bytes, pieces, wem_heads.plugin_id, wem_heads.media_size)
                    new_bytes, object_count = apply_object_patches(new_bytes, object_patches, wem_heads.plugin_id)
                    new_bytes, switch_count = apply_switch_edits(new_bytes, switch_patches)
                    new_bytes, node_count = apply_node_prop_patches(new_bytes, prop_patches)
                    new_bytes, edit_count = apply_bnk_edits(new_bytes, bnk_patches)
                    changed_count = piece_count + object_count + switch_count + node_count + edit_count
                    if not changed_count or new_bytes == source_bytes:
                        continue
                    modified[bnk_id] = (bnk_info["lang_id"], bytes(new_bytes))
                    if replaced_wem_ids and object_patches:
                        own_time_patches += _own_time_patches(source_bytes, new_bytes, [pck_name, bnk_id], replaced_wem_ids)
                    if len(new_bytes) != bnk_info["size"]:
                        resized = True
                    logger.info(f"{pck_name}:{bnk_id} -> {changed_count} object(s)")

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

    apply_summary["missing_bnk_ids"] = sorted(missing_bnk_ids)
    patched_files = apply_summary["patched_files"]
    if status_callback and patched_files == 1:
        status_callback(localized("HIRC patches applied in 1 bank file."))
    elif status_callback and patched_files:
        status_callback(localized("HIRC patches applied in %1 bank files.", patched_files))
    return apply_summary
