import bisect
import struct
from collections import defaultdict
from io import BytesIO
from typing import List, Optional

from src.system.logger import get_logger
from src.wwise.bnk_file import BNKFile
from src.wwise.hirc_objects import HIRC_TYPE_MUSIC_RANSEQ, HIRC_TYPE_MUSIC_SEGMENT, HIRC_TYPE_MUSIC_SWITCH, HIRC_TYPE_MUSIC_TRACK
from src.wwise.hirc_music_bank import (
    MAX_LOOP_COUNT,
    MUSIC_OBJECT_TYPES,
    RS_TYPE_CONTINUOUS_SEQUENCE,
    RS_TYPE_STEP_RANDOM,
    iter_hirc_objects,
    object_patches,
    parse_music_bank,
)
from src.wwise.hirc_replacement_patcher import (
    apply_duration_patches,
    apply_volume_inserts,
    scan_bank_for_patch_targets,
)

logger = get_logger(__name__)


HIRC_TYPE_NAMES = {
    HIRC_TYPE_MUSIC_SEGMENT: "MusicSegment",
    HIRC_TYPE_MUSIC_TRACK: "MusicTrack",
    HIRC_TYPE_MUSIC_SWITCH: "MusicSwitchCntr",
    HIRC_TYPE_MUSIC_RANSEQ: "MusicRanSeqCntr",
}

# AkBankSourceData layout (14 bytes per source).
# pluginID(4) + streamType(1) + sourceID(4) + mediaSize(4) + sourceBits(1).
_SOURCE_DATA_SIZE = 14
_SOURCE_ID_OFFSET_IN_SOURCE = 5

# TrackSrcInfo (44 bytes per playlist item).
# trackID(4) + sourceID(4) + eventID(4) + fPlayAt(8) + fBeginTrim(8) + fEndTrim(8) + fSrcDuration(8).
_TRACK_SRC_INFO_SIZE = 44

# AkMusicRanSeqPlaylistItem (30 bytes per item), stored depth-first at the end of a MusicRanSeqCntr.
# segmentID(4) + playlistItemID(4) + numChildren(4) + eRSType(4) + Loop(2) + LoopMin(2) + LoopMax(2) + weight(4) + avoidRepeat(2) + useWeight(1) + shuffle(1).
_PLAYLIST_ITEM_SIZE = 30
_PLAYLIST_ITEM_RS_TYPE_OFFSET = 12
_PLAYLIST_ITEM_LOOP_OFFSET = 16


def _find_hirc_sections(bnk_bytes: bytes):
    # Yield (data_start, data_size) for each HIRC chunk in a bnk.
    bnk_length = len(bnk_bytes)
    position = -1
    while True:
        position = bnk_bytes.find(b"HIRC", position + 1)
        if position == -1:
            break
        if position + 12 > bnk_length:
            break
        section_size = struct.unpack_from("<I", bnk_bytes, position + 4)[0]
        if section_size < 4 or position + 8 + section_size > bnk_length:
            continue
        yield (position + 8, section_size)


def _parse_music_track_fields(
    bnk_bytes: bytes, data_start: int, data_end: int, absolute_offset_base: int
) -> Optional[dict]:
    # Extract MusicTrack obj_id + AkBankSourceData/TrackSrcInfo entries with absolute pck offsets.
    # Also returns the current loop_ms (TrackSrcInfo[0].fSrcDuration).
    if data_start + 9 > data_end:
        return None
    object_id = struct.unpack_from("<I", bnk_bytes, data_start)[0]
    num_sources = struct.unpack_from("<I", bnk_bytes, data_start + 5)[0]
    if num_sources < 0 or num_sources > 100:
        return None

    sources: List[dict] = []
    p = data_start + 9
    for k in range(num_sources):
        if p + _SOURCE_DATA_SIZE > data_end:
            break
        source_id_offset = p + _SOURCE_ID_OFFSET_IN_SOURCE
        source_id = struct.unpack_from("<I", bnk_bytes, source_id_offset)[0]
        sources.append({
            "index": k,
            "source_id": source_id,
            "abs_offset_in_pck": absolute_offset_base + source_id_offset,
        })
        p += _SOURCE_DATA_SIZE

    playlist: List[dict] = []
    if p + 4 <= data_end:
        num_playlist = struct.unpack_from("<I", bnk_bytes, p)[0]
        p += 4
        if 0 <= num_playlist <= 200:
            for j in range(num_playlist):
                if p + _TRACK_SRC_INFO_SIZE > data_end:
                    break
                track_source_id_offset = p + 4
                track_source_id = struct.unpack_from("<I", bnk_bytes, track_source_id_offset)[0]
                playlist.append({
                    "index": j,
                    "source_id": track_source_id,
                    "abs_offset_in_pck": absolute_offset_base + track_source_id_offset,
                })
                p += _TRACK_SRC_INFO_SIZE

    loop_ms: Optional[float] = None
    loop_clear_offset_abs: Optional[int] = None
    loop_duration_offset_abs: Optional[int] = None
    if playlist:
        first_track_source_id_offset = playlist[0]["abs_offset_in_pck"] - absolute_offset_base
        track_source_info_start = first_track_source_id_offset - 4  # back up to trackID
        clear_offset = track_source_info_start + 8
        duration_offset = track_source_info_start + 36
        if 0 <= duration_offset + 8 <= len(bnk_bytes):
            try:
                loop_ms = struct.unpack_from("<d", bnk_bytes, duration_offset)[0]
                loop_clear_offset_abs = absolute_offset_base + clear_offset
                loop_duration_offset_abs = absolute_offset_base + duration_offset
            except Exception:
                loop_ms = None

    return {
        "obj_id": object_id,
        "type": "MusicTrack",
        "type_hex": "0x0B",
        "body_size": data_end - data_start,
        "sources": sources,
        "playlist": playlist,
        "loop_ms": loop_ms,
        "loop_clear_offset_abs": loop_clear_offset_abs,
        "loop_duration_offset_abs": loop_duration_offset_abs,
        "volume_db": None,
        "volume_offset_abs": None,
        "has_volume": False,
        "volume_insertable": False,
        # Internal: bnk-relative bounds used to disambiguate per-track volumes.
        # They matter when multiple tracks share the same source_id.
        # Stripped before leaving the parse.
        "_ds_local": data_start,
        "_de_local": data_end,
    }


def _parse_music_object_basic(
    object_type: int, bnk_bytes: bytes, data_start: int, data_end: int
) -> Optional[dict]:
    if data_start + 4 > data_end:
        return None
    object_id = struct.unpack_from("<I", bnk_bytes, data_start)[0]
    music_object: dict = {
        "obj_id": object_id,
        "type": HIRC_TYPE_NAMES.get(object_type, f"0x{object_type:02X}"),
        "type_hex": f"0x{object_type:02X}",
        "body_size": data_end - data_start,
        "sources": [],
        "playlist": [],
        "loop_ms": None,
        "loop_clear_offset_abs": None,
        "loop_duration_offset_abs": None,
        "volume_db": None,
        "volume_offset_abs": None,
        "has_volume": False,
        "volume_insertable": False,
    }
    # NOTE: container-type AkPropBundle parsing is unreliable for Genshin's Wwise variant.
    # Both alignments (with/without bOverrideAttachmentParams) produce garbage prop_ids/values.
    # This affects MusicSegment, MusicRanSeqCntr and MusicSwitchCntr.
    # The Volume offset for these nodes most likely lives elsewhere.
    # Candidates: StateGroup attenuations, RTPC bindings or CAkBus volumes.
    # None of those are reachable from a simple AkPropBundle scan.
    # We deliberately do NOT expose volume editing for these types to avoid corrupting the bnk.
    return music_object


def _scan_bnk_music_objects(
    bnk_bytes: bytes, bnk_abs_offset_in_pck: int
) -> List[dict]:
    music_objects: List[dict] = []
    for hirc_start, hirc_size in _find_hirc_sections(bnk_bytes):
        section_end = hirc_start + hirc_size
        if hirc_start + 4 > section_end:
            continue
        num_objects = struct.unpack_from("<I", bnk_bytes, hirc_start)[0]
        object_offset = hirc_start + 4
        for _ in range(num_objects):
            if object_offset + 5 > section_end:
                break
            object_type = bnk_bytes[object_offset]
            object_size = struct.unpack_from("<I", bnk_bytes, object_offset + 1)[0]
            data_start = object_offset + 5
            data_end = data_start + object_size
            if data_end > len(bnk_bytes):
                break
            if object_type in MUSIC_OBJECT_TYPES:
                if object_type == HIRC_TYPE_MUSIC_TRACK:
                    parsed = _parse_music_track_fields(
                        bnk_bytes, data_start, data_end, bnk_abs_offset_in_pck
                    )
                else:
                    parsed = _parse_music_object_basic(object_type, bnk_bytes, data_start, data_end)
                if parsed is not None:
                    music_objects.append(parsed)
            object_offset = data_end

    # Second pass: lift AkPropBundle Volume offsets via hirc_replacement_patcher.
    # Single call with all source_ids.
    # Then attribute each VolumePatchInfo to its owning MusicTrack.
    # Match is done by checking which track's body range contains volume_value_offset.
    # Multiple tracks can share the same source_id but each carries its own AkPropBundle.
    # Per-source dict-mapping was wrong.
    all_source_ids: set = set()
    for music_object in music_objects:
        if music_object.get("type") == "MusicTrack":
            for source in music_object.get("sources", []):
                all_source_ids.add(source["source_id"])
    if not all_source_ids:
        for music_object in music_objects:
            music_object.pop("_ds_local", None)
            music_object.pop("_de_local", None)
        return music_objects
    try:
        targets = scan_bank_for_patch_targets(bnk_bytes, all_source_ids)
    except Exception:
        for music_object in music_objects:
            music_object.pop("_ds_local", None)
            music_object.pop("_de_local", None)
        return music_objects

    # Build a sorted index of (ds_local, de_local, track_dict) tuples.
    # Used for lookup of the owning track per volume_value_offset.
    track_ranges = []
    for music_object in music_objects:
        if music_object.get("type") != "MusicTrack":
            continue
        local_start = music_object.get("_ds_local")
        local_end = music_object.get("_de_local")
        if local_start is not None and local_end is not None:
            track_ranges.append((local_start, local_end, music_object))
    track_ranges.sort(key=lambda track_range: track_range[0])
    range_starts = [local_start for local_start, _, _ in track_ranges]

    seen_track_ids = set()
    for volume_patch in targets.volume_patches:
        # The ranges never overlap, so only the last one starting at or before the offset can hold it, and bisection finds it.
        position = bisect.bisect_right(range_starts, volume_patch.volume_value_offset) - 1
        if position < 0:
            continue
        _, local_end, owner = track_ranges[position]
        if volume_patch.volume_value_offset >= local_end:
            continue
        # A located AkPropBundle means a Volume can be inserted or overwritten here.
        # Sourceless placeholder tracks never reach this, so they stay non-insertable.
        owner["volume_insertable"] = True
        if not volume_patch.has_existing_volume:
            continue
        if owner["obj_id"] in seen_track_ids:
            continue  # one volume per track
        seen_track_ids.add(owner["obj_id"])
        value_offset = volume_patch.volume_value_offset
        if 0 <= value_offset + 4 <= len(bnk_bytes):
            try:
                owner["volume_db"] = float(
                    struct.unpack_from("<f", bnk_bytes, value_offset)[0]
                )
                owner["volume_offset_abs"] = bnk_abs_offset_in_pck + value_offset
                owner["has_volume"] = True
            except Exception:
                pass

    # Strip internal-only fields from the returned dicts.
    for music_object in music_objects:
        music_object.pop("_ds_local", None)
        music_object.pop("_de_local", None)
    return music_objects


def _link_playlist_tree(items: list, segment_ids: set) -> bool:
    # A group owns the next num_children subtrees and a leaf plays a segment of this bank.
    next_position = 0

    def visit(parent_index, depth):
        nonlocal next_position
        if next_position >= len(items):
            return False
        item = items[next_position]
        next_position += 1
        item["parent_index"] = parent_index
        item["depth"] = depth
        if item["num_children"] == 0:
            return item["segment_id"] in segment_ids
        if item["segment_id"] != 0 or not RS_TYPE_CONTINUOUS_SEQUENCE <= item["rs_type"] <= RS_TYPE_STEP_RANDOM:
            return False
        return all(visit(item["index"], depth + 1) for _ in range(item["num_children"]))

    return bool(items) and items[0]["num_children"] > 0 and visit(None, 0) and next_position == len(items)


def _scan_bnk_playlists(bnk_bytes: bytes):
    objects = list(iter_hirc_objects(bnk_bytes))
    segment_ids = {object_id for object_type, object_id, _, _ in objects if object_type == HIRC_TYPE_MUSIC_SEGMENT}
    playlists = []
    for object_type, object_id, data_start, data_end in objects:
        if object_type != HIRC_TYPE_MUSIC_RANSEQ:
            continue
        # The playlist closes a MusicRanSeqCntr as a u32 count followed by its items.
        # The longest run that forms a valid tree wins, since a shorter one can be a subtree of the real playlist.
        for count in range((data_end - data_start - 8) // _PLAYLIST_ITEM_SIZE, 0, -1):
            items_start = data_end - count * _PLAYLIST_ITEM_SIZE
            if struct.unpack_from("<I", bnk_bytes, items_start - 4)[0] != count:
                continue
            items = []
            for index in range(count):
                item_offset = items_start + index * _PLAYLIST_ITEM_SIZE
                segment_id, item_id, num_children, rs_type, loop_count = struct.unpack_from("<IIIih", bnk_bytes, item_offset)
                items.append({
                    "index": index,
                    "item_id": item_id,
                    "segment_id": segment_id,
                    "num_children": num_children,
                    "rs_type": rs_type,
                    "loop_count": loop_count,
                    "offset": item_offset,
                })
            if _link_playlist_tree(items, segment_ids):
                playlists.append((object_id, items))
                break
    return playlists


def _insert_track_volumes(bnk_bytes: bytearray, volume_db_by_source: dict) -> int:
    # Insert a Volume prop into MusicTracks that lack one, growing bnk_bytes in place.
    # Returns the insert count; BNKFile reframes the chunk so only the object size field changes.
    try:
        bnk = BNKFile(bnk_bytes=bytes(bnk_bytes))
    except Exception:
        return 0
    if "HIRC" not in bnk.data:
        return 0
    hirc_chunk = bytearray(bnk.data["HIRC"].getdata())
    targets = scan_bank_for_patch_targets(hirc_chunk, set(volume_db_by_source.keys()))
    insert_result = apply_volume_inserts(hirc_chunk, targets.volume_patches, volume_db_by_source)
    if insert_result["inserted"] <= 0:
        return 0
    bnk.data["HIRC"].data = BytesIO(bytes(hirc_chunk[12:]))
    bnk_bytes[:] = bnk.get_bytes()
    return insert_result["inserted"]


def apply_track_patches_to_bnk(bnk_bytes: bytearray, patches_for_bnk: list) -> dict:
    # Apply offset-free track patches to one bnk by obj_id: source remaps, loop, volume.
    # Inserting a volume on a track that lacks one grows the bnk, so the caller repacks on size change.
    result = {"remaps": 0, "loops": 0, "volumes": 0}
    if not patches_for_bnk:
        return result
    if not isinstance(bnk_bytes, bytearray):
        raise TypeError("bnk_bytes must be a bytearray (mutated in place)")

    # Pass 1: source-id remaps. Mutates bytes, so we re-parse afterwards for the rest.
    music_objects = _scan_bnk_music_objects(bnk_bytes, 0)
    music_objects_by_id = {music_object["obj_id"]: music_object for music_object in music_objects}
    for patch in patches_for_bnk:
        track = music_objects_by_id.get(int(patch.get("track_obj_id")))
        if track is None:
            logger.warning(
                f"[HIRC patch] track obj_id {patch.get('track_obj_id')} not found in bnk; skipping remaps"
            )
            continue
        for remap in patch.get("source_remaps", []) or []:
            slot = str(remap.get("slot", "src"))
            index = int(remap.get("index", 0))
            try:
                new_id = int(remap.get("new_source_id"))
            except (TypeError, ValueError):
                continue
            slot_entries = track.get("sources") if slot == "src" else track.get("playlist")
            if not slot_entries or index < 0 or index >= len(slot_entries):
                logger.warning(
                    f"[HIRC patch] remap slot {slot}[{index}] out of range for track {track['obj_id']}"
                )
                continue
            offset = slot_entries[index]["abs_offset_in_pck"]  # base 0 -> bnk-relative
            if offset + 4 > len(bnk_bytes):
                continue
            current_id = struct.unpack_from("<I", bnk_bytes, offset)[0]
            old_expected = remap.get("old_source_id")
            if old_expected is not None and current_id != int(old_expected):
                # Already remapped (idempotent re-apply) or stale descriptor: skip safely.
                logger.info(
                    f"[HIRC patch] remap skip {slot}[{index}] track {track['obj_id']}: "
                    f"expected {old_expected}, found {current_id}"
                )
                continue
            struct.pack_into("<I", bnk_bytes, offset, new_id)
            result["remaps"] += 1

    # Pass 2: re-parse so source_ids / volume offsets reflect the remaps just written.
    reparsed_objects = _scan_bnk_music_objects(bnk_bytes, 0)
    reparsed_objects_by_id = {music_object["obj_id"]: music_object for music_object in reparsed_objects}
    loop_map = {}  # source_id -> loop_ms
    volume_insert_map = {}  # source_id -> db, for tracks without an existing Volume prop
    for patch in patches_for_bnk:
        track = reparsed_objects_by_id.get(int(patch.get("track_obj_id")))
        if track is None:
            continue
        volume_db = patch.get("volume_db")
        if volume_db is not None:
            if track.get("has_volume") and track.get("volume_offset_abs") is not None:
                volume_offset = track["volume_offset_abs"]
                if 0 <= volume_offset + 4 <= len(bnk_bytes):
                    struct.pack_into("<f", bnk_bytes, volume_offset, float(volume_db))
                    result["volumes"] += 1
            else:
                # No existing Volume here, so insert one keyed by source_id (mirrors the loop map).
                for source in track.get("sources", []) or []:
                    volume_insert_map[source["source_id"]] = float(volume_db)
        loop_ms = patch.get("loop_ms")
        if loop_ms is not None:
            for source in track.get("sources", []) or []:
                loop_map[source["source_id"]] = float(loop_ms)

    # Loop durations reuse hirc_replacement_patcher, matching by current source_id.
    if loop_map:
        try:
            targets = scan_bank_for_patch_targets(bytes(bnk_bytes), set(loop_map.keys()))
            duration_result = apply_duration_patches(bnk_bytes, targets, loop_map)
            result["loops"] = duration_result.get("patched_offsets", 0)
        except Exception as e:
            logger.warning(f"[HIRC patch] loop duration patch failed: {e}")

    # Volume inserts grow the bnk, so they run last after the size-preserving passes.
    if volume_insert_map:
        try:
            result["volumes"] += _insert_track_volumes(bnk_bytes, volume_insert_map)
        except Exception as e:
            logger.warning(f"[HIRC patch] volume insert failed: {e}")

    return result


def apply_playlist_patches_to_bnk(bnk_bytes: bytearray, playlist_patches_for_bnk: list) -> int:
    if not isinstance(bnk_bytes, bytearray):
        raise TypeError("bnk_bytes must be a bytearray (mutated in place)")
    item_edits_by_playlist_id = defaultdict(list)
    for patch in playlist_patches_for_bnk or []:
        try:
            item_edits_by_playlist_id[int(patch.get("playlist_obj_id"))].extend(patch.get("item_edits") or [])
        except (TypeError, ValueError):
            continue
    if not item_edits_by_playlist_id:
        return 0

    changed_fields = 0
    for playlist_id, items in _scan_bnk_playlists(bnk_bytes):
        item_edits = item_edits_by_playlist_id.pop(playlist_id, None)
        if item_edits is None:
            continue
        items_by_id = {item["item_id"]: item for item in items}
        for item_edit in item_edits:
            try:
                item = items_by_id.get(int(item_edit.get("item_id")))
                rs_type = item_edit.get("rs_type")
                rs_type = None if rs_type is None else int(rs_type)
                loop_count = item_edit.get("loop_count")
                loop_count = None if loop_count is None else int(loop_count)
            except (TypeError, ValueError):
                continue
            if item is None:
                logger.warning(f"[HIRC patch] playlist {playlist_id} has no item {item_edit.get('item_id')}; skipping its edit")
                continue
            if (rs_type is not None and item["num_children"] > 0 and rs_type != item["rs_type"]
                    and RS_TYPE_CONTINUOUS_SEQUENCE <= rs_type <= RS_TYPE_STEP_RANDOM):
                struct.pack_into("<i", bnk_bytes, item["offset"] + _PLAYLIST_ITEM_RS_TYPE_OFFSET, rs_type)
                changed_fields += 1
            if loop_count is not None and loop_count != item["loop_count"] and 0 <= loop_count <= MAX_LOOP_COUNT:
                struct.pack_into("<h", bnk_bytes, item["offset"] + _PLAYLIST_ITEM_LOOP_OFFSET, loop_count)
                changed_fields += 1

    for playlist_id in item_edits_by_playlist_id:
        logger.warning(f"[HIRC patch] playlist {playlist_id} not found or unreadable; skipping its edits")
    return changed_fields


def legacy_object_patches(bnk_bytes: bytes, track_patches: list, playlist_patches: list) -> list:
    # A first-editor patch becomes object patches by applying it to the bank and diffing the result.
    # The edits then mean exactly what the Mod Manager applies for that mod.
    patched = bytearray(bnk_bytes)
    apply_track_patches_to_bnk(patched, track_patches)
    apply_playlist_patches_to_bnk(patched, playlist_patches)
    return object_patches(parse_music_bank(bnk_bytes)[0], parse_music_bank(bytes(patched))[0])
