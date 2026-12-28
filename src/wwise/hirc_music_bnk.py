# Patches carry only the fields that changed, by object id, so they apply to the bank of any game version.

import copy
import struct

from src.system.logger import get_logger
from src.wwise.hirc_objects import (
    ENTRY_CUE_ID,
    EXIT_CUE_ID,
    HIRC_TYPE_MUSIC_RANSEQ,
    HIRC_TYPE_MUSIC_SEGMENT,
    HIRC_TYPE_MUSIC_SWITCH,
    HIRC_TYPE_MUSIC_TRACK,
    TRACK_TYPE_SWITCH,
    VOLUME_PROP_ID,
    bnk_version,
    read_hirc_object,
)
from src.wwise.wem_format import VORBIS_PLUGIN_ID
from src.wwise.wem_vorbis import fnv1_32

logger = get_logger(__name__)

MUSIC_OBJECT_TYPES = (HIRC_TYPE_MUSIC_SEGMENT, HIRC_TYPE_MUSIC_TRACK, HIRC_TYPE_MUSIC_SWITCH, HIRC_TYPE_MUSIC_RANSEQ)
ANY_OBJECT_ID = -1
VOLUME_AUTOMATION = 0
FADE_IN_AUTOMATION = 3
FADE_OUT_AUTOMATION = 4
CURVE_LINEAR = 4
JUMP_TO_ITEM = 1
CURVE_CONSTANT = 9
RS_TYPE_CONTINUOUS_SEQUENCE = 0
RS_TYPE_STEP_SEQUENCE = 1
RS_TYPE_CONTINUOUS_RANDOM = 2
RS_TYPE_STEP_RANDOM = 3
RS_TYPE_LEAF = -1
MAX_LOOP_COUNT = 0x7FFF
METER_FLAG_OVERRIDE = 0xFF
STREAM_TYPE_STREAMING = 2
METER_KEYS = ("grid_period", "grid_offset", "tempo", "sig_n", "sig_d")
PATCH_FIELDS = {
    "segment": ("entry", "exit", "dur", "cues", "meter_override") + METER_KEYS,
    "track": ("clips", "src_list", "sub_count", "type", "vol"),
    "playlist": ("tree", "rules"),
}

_MODEL_KEY_BY_KIND = {"segment": "segments", "track": "tracks", "playlist": "playlists"}
_KIND_BY_TYPE = {HIRC_TYPE_MUSIC_SEGMENT: "segment", HIRC_TYPE_MUSIC_TRACK: "track", HIRC_TYPE_MUSIC_RANSEQ: "playlist"}
_SOURCE_ENTRY_FORMAT = "<IBIIB"
_CLIP_FORMAT = "<IIIdddd"
_RULE_SOURCE_FORMAT = "<iIiIIB"
_RULE_DESTINATION_FORMAT = "<iIiIIHHBB"
_RULE_TRANSITION_FORMAT = "<IiIiiIiBB"
_PLAYLIST_ITEM_FORMAT = "<IIIihhhIHBB"
_FX_ENTRY_SIZE = 7
_STINGER_SIZE = 24
_SWITCH_TREE_NODE_SIZE = 12
_TRACK_TRANS_PARAMS_SIZE = 32
_MAX_CHILDREN = 65536


class _Reader:
    def __init__(self, bnk_bytes: bytes, offset: int, end: int):
        self.bnk_bytes = bnk_bytes
        self.offset = offset
        self.end = end

    def take(self, fmt: str):
        size = struct.calcsize("<" + fmt)
        if self.offset + size > self.end:
            raise ValueError("object ends early")
        values = struct.unpack_from("<" + fmt, self.bnk_bytes, self.offset)
        self.offset += size
        return values

    def one(self, fmt: str):
        return self.take(fmt)[0]

    def raw(self, size: int) -> bytes:
        if size < 0 or self.offset + size > self.end:
            raise ValueError("object ends early")
        data = self.bnk_bytes[self.offset:self.offset + size]
        self.offset += size
        return data


def fnv1_hash(name: str) -> int:
    # Wwise short ids: FNV-1 32 of the lowercase name.
    return fnv1_32(name.lower().encode("utf-8"))


def chunk_span(bnk_bytes: bytes, tag: bytes):
    position = 0
    while position + 8 <= len(bnk_bytes):
        size = struct.unpack_from("<I", bnk_bytes, position + 4)[0]
        if bnk_bytes[position:position + 4] == tag:
            return position + 8, min(position + 8 + size, len(bnk_bytes))
        position += 8 + size
    return None


def iter_hirc_objects(bnk_bytes: bytes):
    payload = chunk_span(bnk_bytes, b"HIRC")
    if payload is None or payload[0] + 4 > payload[1]:
        return
    start, end = payload
    position = start + 4
    for _ in range(struct.unpack_from("<I", bnk_bytes, start)[0]):
        if position + 9 > end:
            return
        object_type, size = struct.unpack_from("<BI", bnk_bytes, position)
        data_start, data_end = position + 5, position + 5 + size
        if data_end > end:
            return
        yield object_type, struct.unpack_from("<I", bnk_bytes, data_start)[0], data_start, data_end
        position = data_end


def has_music_objects(bnk_bytes: bytes) -> bool:
    return any(object_type in MUSIC_OBJECT_TYPES for object_type, _, _, _ in iter_hirc_objects(bnk_bytes))


def _child_list_candidates(bnk_bytes: bytes, data_start: int, data_end: int, candidate_ids: set):
    # A node lists its children as a u32 count and the ids in ascending order.
    # Runs of known ids come first, then empty lists, and the caller keeps the first one the rest of the layout accepts.
    empty_lists = []
    for offset in range(data_start + 5, data_end - 3):
        count = struct.unpack_from("<I", bnk_bytes, offset)[0]
        if count == 0:
            empty_lists.append(offset)
            continue
        if count > _MAX_CHILDREN or offset + 4 + 4 * count > data_end:
            continue
        child_ids = struct.unpack_from(f"<{count}I", bnk_bytes, offset + 4)
        if all(child_id in candidate_ids for child_id in child_ids) and list(child_ids) == sorted(child_ids):
            yield offset, list(child_ids), offset + 4 + 4 * count
    for offset in empty_lists:
        yield offset, [], offset + 4


def _read_meter(reader: _Reader) -> dict:
    grid_period, grid_offset, tempo, beats_per_bar, beat_value, meter_flag = reader.take("ddfBBB")
    if not 0 <= tempo < 2000 or not 0 <= grid_period < 1e7 or not -1e7 < grid_offset < 1e7:
        raise ValueError("not a meter")
    return {"grid_period": grid_period, "grid_offset": grid_offset, "tempo": tempo, "sig_n": beats_per_bar, "sig_d": beat_value,
            "meter_flag": meter_flag}


def _read_stingers(reader: _Reader) -> bytes:
    start = reader.offset
    count = reader.one("I")
    if count > 1024:
        raise ValueError("not a stinger list")
    reader.raw(count * _STINGER_SIZE)
    return reader.bnk_bytes[start:reader.offset]


def _read_rules(reader: _Reader):
    # GI writes a true flag as 255 and the other games as 1, so the byte this list uses comes back with the rules.
    count = reader.one("I")
    if count > 4096:
        raise ValueError("not a rule list")
    rules = []
    true_flag = 0
    for index in range(count):
        source_count = reader.one("I")
        if source_count > _MAX_CHILDREN:
            raise ValueError("not a rule")
        source_ids = list(reader.take(f"{source_count}i"))
        destination_count = reader.one("I")
        if destination_count > _MAX_CHILDREN:
            raise ValueError("not a rule")
        destination_ids = list(reader.take(f"{destination_count}i"))
        fade_out, curve_out, fade_out_offset, exit_at, cue_filter, post_exit = reader.take(_RULE_SOURCE_FORMAT[1:])
        fade_in, curve_in, fade_in_offset, destination_cue_filter, jump_to, jump_type, sync_to, pre_entry, match_cue = reader.take(_RULE_DESTINATION_FORMAT[1:])
        has_transition = reader.one("B")
        if has_transition > 1:
            raise ValueError("not a rule")
        rule = {
            "id": index + 1, "from_ids": source_ids, "to_ids": destination_ids,
            "exit_at": exit_at, "cue_filter": cue_filter, "fade_out": fade_out, "curve_out": curve_out, "fade_out_offset": fade_out_offset,
            "post_exit": bool(post_exit), "sync_to": sync_to, "fade_in": fade_in, "curve_in": curve_in, "fade_in_offset": fade_in_offset,
            "pre_entry": bool(pre_entry), "jump_to": jump_to, "jump_type": jump_type, "destination_cue_filter": destination_cue_filter,
            "match_cue": bool(match_cue), "has_transition": bool(has_transition),
            "trans_seg": 0, "trans_fade_in": 0, "trans_curve_in": CURVE_LINEAR, "trans_fade_in_offset": 0,
            "trans_fade_out": 0, "trans_curve_out": CURVE_LINEAR, "trans_fade_out_offset": 0, "trans_pre_entry": False, "trans_post_exit": False,
        }
        flags = [post_exit, pre_entry, match_cue]
        if has_transition:
            (rule["trans_seg"], rule["trans_fade_in"], rule["trans_curve_in"], rule["trans_fade_in_offset"], rule["trans_fade_out"],
             rule["trans_curve_out"], rule["trans_fade_out_offset"], trans_pre_entry, trans_post_exit) = reader.take(_RULE_TRANSITION_FORMAT[1:])
            rule["trans_pre_entry"] = bool(trans_pre_entry)
            rule["trans_post_exit"] = bool(trans_post_exit)
            flags += [trans_pre_entry, trans_post_exit]
        true_flag = true_flag or next((flag for flag in flags if flag), 0)
        rules.append(rule)
    return rules, true_flag


def bnk_true_flag(layouts: dict) -> int:
    # The byte the bank's rules write for true, as every music object of a bank writes it the same way.
    return next((layout["true_flag"] for layout in layouts.values() if layout.get("true_flag")), 1)


def _read_markers(reader: _Reader) -> list:
    count = reader.one("I")
    if count > 1024:
        raise ValueError("not a marker list")
    markers = []
    for _ in range(count):
        marker_id, position, name_size = reader.take("IdI")
        if name_size > 1024:
            raise ValueError("not a marker")
        name = reader.raw(name_size).split(b"\x00", 1)[0].decode("utf-8", "replace")
        markers.append({"id": marker_id, "ms": position, "name": name})
    return markers


def _read_segment(bnk_bytes: bytes, data_start: int, data_end: int, track_ids: set):
    for children_offset, child_ids, children_end in _child_list_candidates(bnk_bytes, data_start, data_end, track_ids):
        try:
            reader = _Reader(bnk_bytes, children_end, data_end)
            meter = _read_meter(reader)
            stingers = _read_stingers(reader)
            duration = reader.one("d")
            markers = _read_markers(reader)
            if reader.offset != data_end or not duration >= 0:
                continue
        except ValueError:
            continue
        meter_flag = meter.pop("meter_flag")
        segment = {
            "tracks": child_ids,
            "entry": next((m["ms"] for m in markers if m["id"] == ENTRY_CUE_ID), 0.0),
            "exit": next((m["ms"] for m in markers if m["id"] == EXIT_CUE_ID), duration),
            "dur": duration,
            "cues": [m for m in markers if m["id"] not in (ENTRY_CUE_ID, EXIT_CUE_ID)],
            "meter_override": meter_flag != 0,
            "own_meter": dict(meter),
        }
        segment.update(meter)
        layout = {"head": bnk_bytes[data_start:children_offset], "stingers": stingers, "meter_flag": meter_flag}
        return segment, layout
    raise ValueError("segment layout not recognized")


def _read_container(bnk_bytes: bytes, data_start: int, data_end: int, candidate_ids: set, read_tail):
    for children_offset, child_ids, children_end in _child_list_candidates(bnk_bytes, data_start, data_end, candidate_ids):
        try:
            reader = _Reader(bnk_bytes, children_end, data_end)
            meter = _read_meter(reader)
            meter_end = reader.offset
            stingers = _read_stingers(reader)
            rules, true_flag = _read_rules(reader)
            tail = read_tail(reader)
            if reader.offset != data_end:
                continue
        except ValueError:
            continue
        layout = {"head": bnk_bytes[data_start:children_offset], "children": child_ids, "meter": bnk_bytes[children_end:meter_end],
                  "stingers": stingers, "true_flag": true_flag}
        return meter, rules, tail, layout
    raise ValueError("container layout not recognized")


def _read_playlist_items(reader: _Reader) -> list:
    count = reader.one("I")
    if count > 65536:
        raise ValueError("not a playlist")
    return [reader.take(_PLAYLIST_ITEM_FORMAT[1:]) for _ in range(count)]


def _build_playlist_tree(items: list) -> dict:
    # Items are stored depth-first, and a group owns the next num_children subtrees.
    position = 0

    def visit():
        nonlocal position
        if position >= len(items):
            raise ValueError("playlist tree ends early")
        segment_id, item_id, child_count, rs_type, loop, loop_min, loop_max, weight, avoid, use_weight, shuffle = items[position]
        position += 1
        node = {"id": item_id, "loop": loop, "loop_min": loop_min, "loop_max": loop_max, "weight": weight / 1000,
                "use_weight": bool(use_weight), "avoid": avoid, "shuffle": bool(shuffle)}
        if child_count == 0 and segment_id != 0:
            node.update(kind="s", seg=segment_id)
            return node
        node.update(kind="g", rs=rs_type if 0 <= rs_type <= 3 else 0)
        node["kids"] = [visit() for _ in range(child_count)]
        return node

    if not items:
        raise ValueError("empty playlist")
    root = visit()
    if position != len(items):
        raise ValueError("playlist has items outside its tree")
    if root["kind"] != "g":
        raise ValueError("playlist root is not a group")
    return root


def _read_switch_tail(reader: _Reader):
    reader.one("B")
    depth = reader.one("I")
    if depth > 64:
        raise ValueError("not a switch")
    reader.take(f"{depth}I")
    reader.take(f"{depth}B")
    tree_size = reader.one("I")
    reader.one("B")
    if tree_size % _SWITCH_TREE_NODE_SIZE:
        raise ValueError("not a switch tree")
    reader.raw(tree_size)


def _prop_bundle_offset(node_params: bytes) -> int:
    # NodeBaseParams opens with the effects, an attachment flag, the bus and parent ids and a bit vector.
    # The property bundle follows: a count, the ids, then one 4-byte value per id.
    fx_count = node_params[1]
    return 2 + (1 + fx_count * _FX_ENTRY_SIZE if fx_count else 0) + 1 + 4 + 4 + 1


def track_prop_bundle_offset(bnk_bytes: bytes, data_start: int, data_end: int) -> int:
    # Where the property bundle of a music track starts in the bank, read the way every music track of the three games round-trips.
    # Its NodeBaseParams end where the track type, the switch parameters and the 4-byte look-ahead begin.
    _, layout = _read_track(bnk_bytes, data_start, data_end)
    node_params = layout["node_params"]
    node_start = data_end - 4 - len(layout["switch_params"]) - 1 - len(node_params)
    return node_start + _prop_bundle_offset(node_params)


def _node_volume(node_params: bytes):
    offset = _prop_bundle_offset(node_params)
    prop_ids = node_params[offset + 1:offset + 1 + node_params[offset]]
    if VOLUME_PROP_ID not in prop_ids:
        return None
    return struct.unpack_from("<f", node_params, offset + 1 + len(prop_ids) + 4 * prop_ids.index(VOLUME_PROP_ID))[0]


def _node_params_with_volume(node_params: bytes, volume_db) -> bytes:
    offset = _prop_bundle_offset(node_params)
    count = node_params[offset]
    prop_ids = list(node_params[offset + 1:offset + 1 + count])
    values_start = offset + 1 + count
    values = [node_params[values_start + 4 * index:values_start + 4 * index + 4] for index in range(count)]
    if VOLUME_PROP_ID in prop_ids:
        index = prop_ids.index(VOLUME_PROP_ID)
        if volume_db is None:
            del prop_ids[index]
            del values[index]
        else:
            values[index] = struct.pack("<f", volume_db)
    elif volume_db is not None:
        # Property ids are stored in ascending order, and Volume has the lowest one.
        prop_ids.insert(0, VOLUME_PROP_ID)
        values.insert(0, struct.pack("<f", volume_db))
    return node_params[:offset] + bytes([len(prop_ids)]) + bytes(prop_ids) + b"".join(values) + node_params[values_start + 4 * count:]


def clip_span(clip: dict):
    return clip["play_at"] + clip["begin_trim"], clip["play_at"] + clip["src_dur"] + clip["end_trim"]


def chained_clips(tracks: list) -> list:
    # The clips of a segment's tracks in order when they play one after another, as an intro and its loop, and none otherwise.
    # The loop step re-times these as one chain: distinct WEMs, rising starts, overlaps up to half the shorter clip, no subtracks.
    clips = []
    for track in tracks:
        if track["sub_count"] > 1 or any(clip["sub"] for clip in track["clips"]):
            return []
        for clip in track["clips"]:
            start, end = clip_span(clip)
            if clip["src"] and start < end:
                clips.append(clip)
    clips.sort(key=clip_span)
    wem_ids = {clip["src"] for clip in clips}
    if len(clips) < 2 or len(wem_ids) < len(clips):
        return []
    for previous, following in zip(clips, clips[1:]):
        previous_start, previous_end = clip_span(previous)
        start, end = clip_span(following)
        shorter_ms = min(previous_end - previous_start, end - start)
        if start <= previous_start or previous_end - start > shorter_ms / 2:
            return []
    return clips


def _read_track_tail(bnk_bytes: bytes, data_start: int, body_start: int, data_end: int) -> int:
    # The track type byte sits before the 4-byte look-ahead time, unless a Switch track keeps its switch and transition parameters in between.
    # Bytes that fit both are read field by field, since a Switch transition often ends with a 0 that passes for a Normal track's type.
    switch_offset = None
    for type_offset in range(data_end - 4 - _TRACK_TRANS_PARAMS_SIZE - 14, body_start - 1, -1):
        if bnk_bytes[type_offset] != TRACK_TYPE_SWITCH:
            continue
        group_type = bnk_bytes[type_offset + 1]
        switch_count = struct.unpack_from("<I", bnk_bytes, type_offset + 10)[0]
        if group_type <= 1 and switch_count <= 1024 and type_offset + 14 + 4 * switch_count + _TRACK_TRANS_PARAMS_SIZE + 4 == data_end:
            switch_offset = type_offset
            break
    normal_offset = data_end - 5 if data_end - 5 >= body_start and bnk_bytes[data_end - 5] in (0, 1, 2) else None
    if switch_offset is not None and normal_offset is not None:
        fields = read_hirc_object(HIRC_TYPE_MUSIC_TRACK, bnk_version(bnk_bytes), bnk_bytes, data_start, data_end)
        if fields["track_type"] != TRACK_TYPE_SWITCH:
            return normal_offset
        return data_end - 4 - _TRACK_TRANS_PARAMS_SIZE - 14 - 4 * len(fields["switch_params"]["switch_associations"])
    if switch_offset is not None:
        return switch_offset
    if normal_offset is not None:
        return normal_offset
    raise ValueError("track type not found")


def default_switch_subtrack(layout: dict) -> int:
    default_value, count = struct.unpack_from("<II", layout["switch_params"], 5)
    values = struct.unpack_from(f"<{count}I", layout["switch_params"], 13)
    return values.index(default_value) if default_value in values else -1


def _read_track(bnk_bytes: bytes, data_start: int, data_end: int):
    reader = _Reader(bnk_bytes, data_start + 5, data_end)
    source_entries = [dict(zip(("plugin_id", "stream_type", "source_id", "media_size", "source_bits"), reader.take(_SOURCE_ENTRY_FORMAT[1:])))
                      for _ in range(reader.one("I"))]
    clips = []
    for _ in range(reader.one("I")):
        sub, source_id, event_id, play_at, begin_trim, end_trim, src_dur = reader.take(_CLIP_FORMAT[1:])
        clips.append({"sub": sub, "src": source_id, "event_id": event_id, "play_at": play_at, "begin_trim": begin_trim, "end_trim": end_trim,
                      "src_dur": src_dur, "fade_in": 0.0, "curve_in": CURVE_LINEAR, "fade_out": 0.0, "curve_out": CURVE_LINEAR,
                      "fade_out_end": None, "automations": []})
    # A track without clips stores no subtrack count.
    sub_count = reader.one("I") if clips else 0
    for _ in range(reader.one("I")):
        clip_index, automation_type, point_count = reader.take("III")
        points = [list(reader.take("ffI")) for _ in range(point_count)]
        if clip_index >= len(clips) or point_count < 2:
            raise ValueError("clip automation without its clip")
        clip = clips[clip_index]
        if automation_type == FADE_IN_AUTOMATION:
            # A fade-in rises from 0 to 1 over its first span, shaped by the curve of its first point.
            clip["fade_in"], clip["curve_in"] = (points[1][0] - points[0][0]) * 1000, points[0][2]
        elif automation_type == FADE_OUT_AUTOMATION:
            # A fade-out holds 1 and falls to 0 over its last span, shaped by the curve of the point where the fall starts.
            # It ends at the clip length Wwise rounded on its own, which the clip's trims don't give back exactly, so the end is kept.
            clip["fade_out"], clip["curve_out"], clip["fade_out_end"] = (points[-1][0] - points[-2][0]) * 1000, points[-2][2], points[-1][0] * 1000
        else:
            clip["automations"].append({"type": automation_type, "points": points})
    type_offset = _read_track_tail(bnk_bytes, data_start, reader.offset, data_end)
    node_params = bnk_bytes[reader.offset:type_offset]
    track = {"clips": clips, "type": bnk_bytes[type_offset], "sub_count": sub_count,
             "src_list": [entry["source_id"] for entry in source_entries], "vol": _node_volume(node_params)}
    layout = {"head": bnk_bytes[data_start:data_start + 5], "source_entries": source_entries, "node_params": node_params,
              "switch_params": bnk_bytes[type_offset + 1:data_end - 4], "look_ahead": bnk_bytes[data_end - 4:data_end]}
    return track, layout


def parse_music_bnk(bnk_bytes: bytes):
    objects = list(iter_hirc_objects(bnk_bytes))
    all_ids = {object_id for _, object_id, _, _ in objects}
    track_ids = {object_id for object_type, object_id, _, _ in objects if object_type == HIRC_TYPE_MUSIC_TRACK}
    model = {"tracks": {}, "segments": {}, "playlists": {}, "switches": {}, "unreadable": []}
    layouts = {}
    container_meters = {}
    container_children = {}
    for object_type, object_id, data_start, data_end in objects:
        try:
            if object_type == HIRC_TYPE_MUSIC_TRACK:
                model["tracks"][object_id], layouts[object_id] = _read_track(bnk_bytes, data_start, data_end)
            elif object_type == HIRC_TYPE_MUSIC_SEGMENT:
                model["segments"][object_id], layouts[object_id] = _read_segment(bnk_bytes, data_start, data_end, track_ids)
            elif object_type == HIRC_TYPE_MUSIC_RANSEQ:
                meter, rules, items, layout = _read_container(bnk_bytes, data_start, data_end, all_ids, _read_playlist_items)
                model["playlists"][object_id] = {"rules": rules, "tree": _build_playlist_tree(items)}
                layouts[object_id] = layout
            elif object_type == HIRC_TYPE_MUSIC_SWITCH:
                meter, _, _, layout = _read_container(bnk_bytes, data_start, data_end, all_ids, _read_switch_tail)
                model["switches"][object_id] = {}
            else:
                continue
        except ValueError as e:
            model["unreadable"].append({"id": object_id, "type": object_type, "reason": str(e)})
            continue
        if object_type in (HIRC_TYPE_MUSIC_RANSEQ, HIRC_TYPE_MUSIC_SWITCH):
            container_meters[object_id] = meter
            container_children[object_id] = layout["children"]
    for kind_key in ("tracks", "segments", "playlists", "switches"):
        for object_id, music_object in model[kind_key].items():
            music_object["id"] = object_id

    parent_by_child = {child_id: container_id for container_id, child_ids in container_children.items() for child_id in child_ids}
    for segment_id, segment in model["segments"].items():
        if segment["meter_override"]:
            continue
        # Without its own meter a segment takes the tempo of the nearest container above it that sets one.
        container_id = parent_by_child.get(segment_id)
        while container_id is not None:
            meter = container_meters.get(container_id)
            if meter is not None and meter["meter_flag"]:
                segment.update({key: meter[key] for key in METER_KEYS})
                break
            container_id = parent_by_child.get(container_id)
    for switch_id, switch in model["switches"].items():
        child_ids = container_children[switch_id]
        switch["total"] = len(child_ids)
        switch["kids"] = [child_id for child_id in child_ids if child_id in model["playlists"]]
        switch["segments"] = [child_id for child_id in child_ids if child_id in model["segments"]]
        switch["path"] = []
        ancestor_id = parent_by_child.get(switch_id)
        while ancestor_id is not None and ancestor_id in model["switches"]:
            switch["path"].append(ancestor_id)
            ancestor_id = parent_by_child.get(ancestor_id)
    for playlist_id, playlist in model["playlists"].items():
        parent_id = parent_by_child.get(playlist_id)
        playlist["sw"] = parent_id if parent_id in model["switches"] else None
    # A playlist whose rules set no flag writes them like the rest of the bank.
    true_flag = bnk_true_flag(layouts)
    for layout in layouts.values():
        if "true_flag" in layout and not layout["true_flag"]:
            layout["true_flag"] = true_flag
    if model["unreadable"]:
        logger.info(f"{len(model['unreadable'])} music objects not readable")
    return model, layouts


def _pack_id_list(ids: list, fmt: str) -> bytes:
    return struct.pack("<I", len(ids)) + struct.pack(f"<{len(ids)}{fmt}", *ids)


def _write_marker(marker_id: int, position: float, name: str) -> bytes:
    name_bytes = name.encode("utf-8") + b"\x00" if name else b""
    return struct.pack("<IdI", marker_id, position, len(name_bytes)) + name_bytes


def _write_segment(segment: dict, layout: dict) -> bytes:
    # The games keep the Entry cue first and the Exit cue last, with the custom cues between them by time.
    # A named cue's id is the hash of its name, which the cue filters of the rules refer to.
    cues = sorted(segment["cues"], key=lambda cue: cue["ms"])
    markers = [_write_marker(ENTRY_CUE_ID, segment["entry"], "")]
    markers += [_write_marker(fnv1_hash(cue["name"]) if cue["name"] else cue.get("id", 0), cue["ms"], cue["name"]) for cue in cues]
    markers.append(_write_marker(EXIT_CUE_ID, segment["exit"], ""))
    # A segment that follows its parent writes back its own stored meter, which the game ignores.
    values = segment if segment["meter_override"] else segment["own_meter"]
    meter_flag = layout["meter_flag"]
    if bool(meter_flag) != segment["meter_override"]:
        meter_flag = METER_FLAG_OVERRIDE if segment["meter_override"] else 0
    return (layout["head"] + _pack_id_list(segment["tracks"], "I")
            + struct.pack("<ddfBBB", values["grid_period"], values["grid_offset"], values["tempo"], values["sig_n"], values["sig_d"], meter_flag)
            + layout["stingers"] + struct.pack("<dI", segment["dur"], len(markers)) + b"".join(markers))


def _source_entries(src_list: list, original_entries: list, bnk_entries_by_id: dict, plugin_id_of_wem) -> list:
    # A WEM some track of the bank already loads keeps that entry, and a new one takes the shape of the entry it replaces.
    # A new WEM lives in a media pck, never in this bank, so it is always streamed, and it names the codec plugin_id_of_wem reads in its file.
    entries_by_id = dict(bnk_entries_by_id)
    for entry in original_entries:
        entries_by_id[entry["source_id"]] = entry
    entries = []
    for index, source_id in enumerate(src_list):
        if source_id in entries_by_id:
            entries.append(entries_by_id[source_id])
            continue
        if original_entries:
            template = original_entries[min(index, len(original_entries) - 1)]
        else:
            template = {"plugin_id": VORBIS_PLUGIN_ID, "media_size": 0, "source_bits": 0}
        entry = dict(template, source_id=source_id, stream_type=STREAM_TYPE_STREAMING)
        plugin_id = plugin_id_of_wem(source_id) if plugin_id_of_wem else None
        entries.append(entry if plugin_id is None else dict(entry, plugin_id=plugin_id))
    return entries


def _clip_automations(clips: list) -> list:
    # The games store the automations sorted by clip and type, and the fade points use seconds of audible time.
    automations = []
    for clip_index, clip in enumerate(clips):
        entries = [(entry["type"], entry["points"]) for entry in clip.get("automations", [])]
        if clip["fade_in"] > 0:
            entries.append((FADE_IN_AUTOMATION, [[0.0, 0.0, clip["curve_in"]], [clip["fade_in"] / 1000, 1.0, CURVE_CONSTANT]]))
        # Some clips carry a fade-out of zero length, which stays so the track writes back as it was.
        if clip["fade_out"] > 0 or clip.get("fade_out_end") is not None:
            # The stored end holds while the clip keeps its length, and a clip whose trims changed fades out at its new end.
            start, end = clip_span(clip)
            length = end - start
            stored_end = clip.get("fade_out_end")
            if stored_end is not None and abs(stored_end - length) <= 0.5:
                length = stored_end
            end = struct.unpack("<f", struct.pack("<f", length / 1000))[0]
            entries.append((FADE_OUT_AUTOMATION, [[0.0, 1.0, CURVE_CONSTANT], [end - clip["fade_out"] / 1000, 1.0, clip["curve_out"]],
                                                  [end, 0.0, CURVE_CONSTANT]]))
        automations.extend((clip_index, automation_type, points) for automation_type, points in sorted(entries, key=lambda entry: entry[0]))
    return automations


def _write_track(track: dict, layout: dict, bnk_entries_by_id: dict, plugin_id_of_wem) -> bytes:
    if track["type"] == TRACK_TYPE_SWITCH and not layout["switch_params"]:
        raise ValueError("a track can't become a Switch track")
    entries = _source_entries(track["src_list"], layout["source_entries"], bnk_entries_by_id, plugin_id_of_wem)
    parts = [layout["head"], struct.pack("<I", len(entries))]
    parts += [struct.pack(_SOURCE_ENTRY_FORMAT, entry["plugin_id"], entry["stream_type"], entry["source_id"], entry["media_size"],
                          entry["source_bits"]) for entry in entries]
    parts.append(struct.pack("<I", len(track["clips"])))
    parts += [struct.pack(_CLIP_FORMAT, clip["sub"], clip["src"], clip["event_id"], clip["play_at"], clip["begin_trim"], clip["end_trim"],
                          clip["src_dur"]) for clip in track["clips"]]
    automations = _clip_automations(track["clips"])
    if track["clips"]:
        parts.append(struct.pack("<I", track["sub_count"]))
    parts.append(struct.pack("<I", len(automations)))
    for clip_index, automation_type, points in automations:
        parts.append(struct.pack("<III", clip_index, automation_type, len(points)))
        parts += [struct.pack("<ffI", *point) for point in points]
    parts.append(_node_params_with_volume(layout["node_params"], track["vol"]))
    parts.append(bytes([track["type"]]))
    if track["type"] == TRACK_TYPE_SWITCH:
        parts.append(layout["switch_params"])
    parts.append(layout["look_ahead"])
    return b"".join(parts)


def _write_rules(rules: list, true_flag: int) -> bytes:
    parts = [struct.pack("<I", len(rules))]
    for rule in rules:
        flag = {key: true_flag if rule[key] else 0 for key in ("post_exit", "pre_entry", "match_cue", "trans_pre_entry", "trans_post_exit")}
        parts.append(_pack_id_list(rule["from_ids"], "i") + _pack_id_list(rule["to_ids"], "i"))
        parts.append(struct.pack(_RULE_SOURCE_FORMAT, rule["fade_out"], rule["curve_out"], rule["fade_out_offset"], rule["exit_at"],
                                 rule["cue_filter"], flag["post_exit"]))
        parts.append(struct.pack(_RULE_DESTINATION_FORMAT, rule["fade_in"], rule["curve_in"], rule["fade_in_offset"],
                                 rule["destination_cue_filter"], rule["jump_to"], rule["jump_type"], rule["sync_to"], flag["pre_entry"],
                                 flag["match_cue"]))
        parts.append(bytes([1 if rule["has_transition"] else 0]))
        if rule["has_transition"]:
            parts.append(struct.pack(_RULE_TRANSITION_FORMAT, rule["trans_seg"], rule["trans_fade_in"], rule["trans_curve_in"],
                                     rule["trans_fade_in_offset"], rule["trans_fade_out"], rule["trans_curve_out"],
                                     rule["trans_fade_out_offset"], flag["trans_pre_entry"], flag["trans_post_exit"]))
    return b"".join(parts)


def tree_leaves(node: dict) -> list:
    if node["kind"] == "s":
        return [node]
    return [leaf for child in node["kids"] for leaf in tree_leaves(child)]


def _write_playlist_items(node: dict) -> list:
    is_group = node["kind"] == "g"
    item = struct.pack(_PLAYLIST_ITEM_FORMAT, 0 if is_group else node["seg"], node["id"], len(node["kids"]) if is_group else 0,
                       node["rs"] if is_group else RS_TYPE_LEAF, node["loop"], node["loop_min"], node["loop_max"],
                       round(node["weight"] * 1000), node["avoid"], node["use_weight"], node["shuffle"])
    return [item] + ([part for child in node["kids"] for part in _write_playlist_items(child)] if is_group else [])


def _write_playlist(playlist: dict, layout: dict) -> bytes:
    # The tree finds its segments by id, and HSR has playlists playing segments that are not their children, so the child list stays.
    items = _write_playlist_items(playlist["tree"])
    return (layout["head"] + _pack_id_list(layout["children"], "I") + layout["meter"] + layout["stingers"]
            + _write_rules(playlist["rules"], layout["true_flag"]) + struct.pack("<I", len(items)) + b"".join(items))


def write_music_object(model: dict, layouts: dict, object_type: int, object_id: int, plugin_id_of_wem=None) -> bytes:
    if object_type == HIRC_TYPE_MUSIC_SEGMENT:
        return _write_segment(model["segments"][object_id], layouts[object_id])
    if object_type == HIRC_TYPE_MUSIC_TRACK:
        bnk_entries_by_id = {entry["source_id"]: entry for layout in layouts.values() for entry in layout.get("source_entries", ())}
        return _write_track(model["tracks"][object_id], layouts[object_id], bnk_entries_by_id, plugin_id_of_wem)
    if object_type == HIRC_TYPE_MUSIC_RANSEQ:
        return _write_playlist(model["playlists"][object_id], layouts[object_id])
    raise ValueError(f"music object type {object_type:#x} is not writable")


def rebuild_hirc(bnk_bytes: bytes, replaced: dict, inserted_before: dict, appended: list) -> bytes:
    # Objects keep their order; a new object goes right before the one it serves, as Wwise writes an event's actions before it.
    span = chunk_span(bnk_bytes, b"HIRC")
    parts = []
    for object_type, object_id, data_start, data_end in iter_hirc_objects(bnk_bytes):
        for new_type, new_body in inserted_before.get((object_type, object_id), []):
            parts.append(struct.pack("<BI", new_type, len(new_body)) + new_body)
        body = replaced.get((object_type, object_id))
        parts.append(bnk_bytes[data_start - 5:data_end] if body is None else struct.pack("<BI", object_type, len(body)) + body)
    parts += [struct.pack("<BI", new_type, len(new_body)) + new_body for new_type, new_body in appended]
    hirc = struct.pack("<I", len(parts)) + b"".join(parts)
    return bnk_bytes[:span[0] - 8] + b"HIRC" + struct.pack("<I", len(hirc)) + hirc + bnk_bytes[span[1]:]


def write_music_bnk(bnk_bytes: bytes, model: dict, layouts: dict, object_ids: set, plugin_id_of_wem=None) -> bytes:
    payload = chunk_span(bnk_bytes, b"HIRC")
    if payload is None:
        raise ValueError("the bank has no HIRC chunk")
    start, end = payload
    parts = [bnk_bytes[start:start + 4]]
    for object_type, object_id, data_start, data_end in iter_hirc_objects(bnk_bytes):
        if object_id in object_ids and object_type in _KIND_BY_TYPE:
            body = write_music_object(model, layouts, object_type, object_id, plugin_id_of_wem)
            parts.append(struct.pack("<BI", object_type, len(body)) + body)
        else:
            parts.append(bnk_bytes[data_start - 5:data_end])
    hirc = b"".join(parts)
    return bnk_bytes[:start - 8] + b"HIRC" + struct.pack("<I", len(hirc)) + hirc + bnk_bytes[end:]


def model_object(model: dict, kind: str, object_id: int):
    return model[_MODEL_KEY_BY_KIND[kind]].get(object_id)


def object_patches(original_model: dict, edited_model: dict) -> list:
    patches = []
    for kind, fields in PATCH_FIELDS.items():
        for object_id, edited in edited_model[_MODEL_KEY_BY_KIND[kind]].items():
            original = model_object(original_model, kind, object_id)
            if original is None:
                continue
            changed = {field: copy.deepcopy(edited[field]) for field in fields if edited[field] != original[field]}
            if changed:
                patches.append({"kind": kind, "id": object_id, "fields": changed})
    return patches


def apply_patches_to_model(model: dict, patches: list) -> set:
    patched_ids = set()
    for patch in patches:
        kind, object_id = patch.get("kind"), patch.get("id")
        music_object = model_object(model, kind, object_id) if kind in PATCH_FIELDS else None
        if music_object is None:
            logger.warning(f"No readable {kind} {object_id} in this bank, its patch is skipped")
            continue
        fields = patch.get("fields") or {}
        for field, value in fields.items():
            if field in PATCH_FIELDS[kind]:
                music_object[field] = copy.deepcopy(value)
        if "dur" in fields:
            music_object["exit"] = min(music_object["exit"], music_object["dur"])
        elif "exit" in fields:
            music_object["dur"] = max(music_object["dur"], music_object["exit"])
        patched_ids.add(object_id)
    return patched_ids


def patch_source_ids(patches: list) -> set:
    source_ids = set()
    for patch in patches:
        fields = patch.get("fields") or {}
        source_ids.update(fields.get("src_list") or [])
        source_ids.update(clip["src"] for clip in fields.get("clips") or [] if clip["src"])
        if "wem" in fields:
            source_ids.add(fields["wem"])
    return source_ids


def rename_patch_sources(patches: list, new_id_by_old_id: dict):
    for patch in patches:
        fields = patch.get("fields") or {}
        if "src_list" in fields:
            fields["src_list"] = [new_id_by_old_id.get(source_id, source_id) for source_id in fields["src_list"]]
        for clip in fields.get("clips") or []:
            clip["src"] = new_id_by_old_id.get(clip["src"], clip["src"])
        if "wem" in fields:
            fields["wem"] = new_id_by_old_id.get(fields["wem"], fields["wem"])


def apply_object_patches(bnk_bytes: bytes, patches: list, plugin_id_of_wem=None):
    # The result is parsed again, so a patch that would leave an object unreadable fails before anything is written.
    if not patches:
        return bnk_bytes, 0
    model, layouts = parse_music_bnk(bnk_bytes)
    patched_ids = apply_patches_to_model(model, patches)
    if not patched_ids:
        return bnk_bytes, 0
    new_content = write_music_bnk(bnk_bytes, model, layouts, patched_ids, plugin_id_of_wem)
    check_model, _ = parse_music_bnk(new_content)
    broken = sorted(item["id"] for item in check_model["unreadable"] if item["id"] in patched_ids)
    if broken:
        raise ValueError(f"patched music objects would not read back: {broken}")
    return new_content, len(patched_ids)
