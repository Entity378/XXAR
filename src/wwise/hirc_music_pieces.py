from src.system.logger import get_logger
from src.wwise.hirc_objects import (
    ENTRY_CUE_ID,
    EXIT_CUE_ID,
    HIRC_TYPE_MUSIC_RANSEQ,
    HIRC_TYPE_MUSIC_SEGMENT,
    HIRC_TYPE_MUSIC_SWITCH,
    HIRC_TYPE_MUSIC_TRACK,
    TRACK_TYPE_NORMAL,
    bank_version,
    read_hirc_object,
    write_hirc_object,
)
from src.wwise.hirc_music_bank import (
    ANY_OBJECT_ID,
    CURVE_LINEAR,
    RS_TYPE_CONTINUOUS_SEQUENCE,
    RS_TYPE_LEAF,
    STREAM_TYPE_STREAMING,
    bank_true_flag,
    fnv1_hash,
    iter_hirc_objects,
    parse_music_bank,
    rebuild_hirc,
)
from src.wwise.wem_format import STREAM_LOOK_AHEAD_MS, VORBIS_PLUGIN_ID

logger = get_logger(__name__)

PIECE_KIND = "music_piece"
# The values below are the ones the music objects of the three games carry wherever Wwise's defaults were left alone.
ITEM_WEIGHT = 50000
LOOP_FOREVER = 0
VIRTUAL_QUEUE_FROM_ELAPSED_TIME = 1
SYNC_AT_EXIT_CUE = 7
ENTER_AT_ENTRY_CUE = 0
# With meter_override off the grid follows the parent's tempo, and these are the values Wwise writes anyway.
DEFAULT_METER = {"grid_period": 1000.0, "grid_offset": 0.0, "tempo": 120.0, "time_signature_beat_count": 4, "time_signature_beat_value": 4}
NO_MIDI_BITS = {"override_parent_midi_tempo": False, "override_parent_midi_target": False, "midi_target_type_bus": False}


def piece_object_ids(piece: dict) -> tuple:
    fields = piece["fields"]
    return int(piece["id"]), int(fields["segment"]), int(fields["track"])


def _node_base(version: int, parent_id: int) -> dict:
    # A node that sets no property and overrides nothing takes the bus, effects, positioning, voice settings and states of its parents.
    aux = {"bits": {"override_game_aux_sends": False, "use_game_aux_sends": False, "override_user_aux_sends": False, "has_aux": False,
                    "override_reflections_aux_bus": False}}
    if version >= 135:
        aux["reflections_aux_bus_id"] = 0
    return {
        "fx": {"override_parent": 0, "slots": []}, "override_attachment_params": 0, "override_bus_id": 0, "direct_parent_id": parent_id,
        "priority_bits": {"priority_override_parent": False, "priority_apply_distance_factor": False, "override_midi_events_behavior": False,
                          "override_midi_note_tracking": False, "enable_midi_note_tracking": False, "midi_break_loop_on_note_off": False},
        "props": [], "ranged_props": [],
        "positioning": {"bits": {"override_parent": False, "has_listener_relative_routing": False, "panner_type": 0, "position_type_3d": 0}},
        "aux": aux,
        "advanced": {"bits": {"kill_newest": False, "use_virtual_behavior": False, "ignore_parent_max_instances": False,
                              "virtual_voices_override_parent": False},
                     "virtual_queue_behavior": VIRTUAL_QUEUE_FROM_ELAPSED_TIME, "max_instances": 0, "below_threshold_behavior": 0,
                     "hdr_bits": {"override_hdr_envelope": False, "override_analysis": False, "normalize_loudness": False, "enable_envelope": False}},
        "states": {"state_props": [], "state_groups": []},
        "rtpcs": [],
    }


def _music_node(version: int, parent_id: int, child_id: int) -> dict:
    return {"midi_bits": dict(NO_MIDI_BITS), "node_base": _node_base(version, parent_id), "children": [child_id], "meter": dict(DEFAULT_METER),
            "meter_override": 0, "stingers": []}


def _piece_objects(version: int, switch_id: int, piece: dict, true_flag: int, plugin_id_of_wem, media_size_of_wem) -> list:
    playlist_id, segment_id, track_id = piece_object_ids(piece)
    wem_id, length_ms = int(piece["fields"]["wem"]), float(piece["fields"]["ms"])
    plugin_id = plugin_id_of_wem(wem_id) if plugin_id_of_wem else None
    media_size = media_size_of_wem(wem_id) if media_size_of_wem else None
    # The WEM lives in a media pck, so its source is streamed.
    source = {"plugin_id": plugin_id or VORBIS_PLUGIN_ID, "stream_type": STREAM_TYPE_STREAMING, "source_id": wem_id, "in_memory_media_size": media_size or 0,
              "source_bits": {"is_language_specific": False, "prefetch": False, "non_cachable": False, "has_source": False}}
    clip = {"subtrack": 0, "source_id": wem_id, "event_id": 0, "play_at": 0.0, "begin_trim_offset": 0.0, "end_trim_offset": 0.0,
            "source_duration": length_ms}
    track = {"id": track_id, "midi_bits": dict(NO_MIDI_BITS), "sources": [source], "clips": [clip], "subtrack_count": 1, "clip_automations": [],
             "node_base": _node_base(version, segment_id), "track_type": TRACK_TYPE_NORMAL, "look_ahead_time": STREAM_LOOK_AHEAD_MS}
    segment = {"id": segment_id, "music_node": _music_node(version, playlist_id, track_id), "duration": length_ms,
               "markers": [{"id": ENTRY_CUE_ID, "position": 0.0, "name": ""}, {"id": EXIT_CUE_ID, "position": length_ms, "name": ""}]}
    # The root is a continuous sequence that plays its one item once, and the item loops the segment forever.
    leaf = {"segment_id": segment_id, "playlist_item_id": fnv1_hash(f"XXAR_PieceItem_{playlist_id}"), "rs_type": RS_TYPE_LEAF,
            "loop": LOOP_FOREVER, "loop_min": 0, "loop_max": 0, "weight": ITEM_WEIGHT, "avoid_repeat_count": 0, "is_using_weight": 0,
            "is_shuffle": 0, "children": []}
    root = dict(leaf, segment_id=0, playlist_item_id=fnv1_hash(f"XXAR_PieceRoot_{playlist_id}"), rs_type=RS_TYPE_CONTINUOUS_SEQUENCE, loop=1,
                avoid_repeat_count=1, is_using_weight=1, children=[leaf])
    # The rule Wwise gives a new playlist: at the exit cue of any segment into the entry cue of the next, with no fade.
    fade = {"transition_time": 0, "fade_curve": CURVE_LINEAR, "fade_offset": 0}
    rule = {"source_ids": [ANY_OBJECT_ID], "destination_ids": [ANY_OBJECT_ID],
            "source": dict(fade, sync_type=SYNC_AT_EXIT_CUE, cue_filter_hash=0, play_post_exit=true_flag),
            "destination": dict(fade, cue_filter_hash=0, jump_to_id=0, jump_to_type=0, entry_type=ENTER_AT_ENTRY_CUE, play_pre_entry=true_flag,
                                match_source_cue_name=0),
            "has_transition_object": 0}
    playlist = {"id": playlist_id, "transition_node": {"music_node": _music_node(version, switch_id, segment_id), "rules": [rule]},
                "playlist": root}
    # Children go before their parents, as Wwise writes them.
    return [(HIRC_TYPE_MUSIC_TRACK, track), (HIRC_TYPE_MUSIC_SEGMENT, segment), (HIRC_TYPE_MUSIC_RANSEQ, playlist)]


def with_music_pieces(bnk_bytes: bytes, pieces: list, plugin_id_of_wem=None, media_size_of_wem=None):
    # A piece whose switch the bank lacks is skipped, so the patches that follow it find nothing to change.
    if not pieces:
        return bnk_bytes, 0
    version = bank_version(bnk_bytes)
    spans = {(object_type, object_id): (start, end) for object_type, object_id, start, end in iter_hirc_objects(bnk_bytes)}
    taken = {object_id for _, object_id in spans}
    true_flag = bank_true_flag(parse_music_bank(bnk_bytes)[1])
    switches, inserted_before, created_ids = {}, {}, []
    for piece in pieces:
        new_ids = piece_object_ids(piece)
        switch_id = int(piece["fields"]["switch"])
        if new_ids[0] in taken:
            continue
        if any(new_id in taken for new_id in new_ids) or len(set(new_ids)) < len(new_ids):
            logger.warning(f"[Music piece] The ids {new_ids} of piece {piece['fields'].get('name', '')!r} are taken in this bank, so it is skipped")
            continue
        if (HIRC_TYPE_MUSIC_SWITCH, switch_id) not in spans:
            logger.warning(f"[Music piece] Switch {switch_id} is not in this bank, so piece {new_ids[0]} is skipped")
            continue
        try:
            switch = switches.get(switch_id) or read_hirc_object(HIRC_TYPE_MUSIC_SWITCH, version, bnk_bytes, *spans[(HIRC_TYPE_MUSIC_SWITCH, switch_id)])
            bodies = [(object_type, write_hirc_object(object_type, version, fields))
                      for object_type, fields in _piece_objects(version, switch_id, piece, true_flag, plugin_id_of_wem, media_size_of_wem)]
        except (ValueError, KeyError) as e:
            logger.warning(f"[Music piece] Piece {new_ids[0]} could not be built: {e}")
            continue
        music_node = switch["transition_node"]["music_node"]
        music_node["children"] = sorted(set(music_node["children"]) | {new_ids[0]})
        switches[switch_id] = switch
        inserted_before.setdefault((HIRC_TYPE_MUSIC_SWITCH, switch_id), []).extend(bodies)
        taken.update(new_ids)
        created_ids += new_ids
    if not created_ids:
        return bnk_bytes, 0
    replaced = {(HIRC_TYPE_MUSIC_SWITCH, switch_id): write_hirc_object(HIRC_TYPE_MUSIC_SWITCH, version, switch) for switch_id, switch in switches.items()}
    new_content = rebuild_hirc(bnk_bytes, replaced, inserted_before, [])
    unreadable = sorted(item["id"] for item in parse_music_bank(new_content)[0]["unreadable"] if item["id"] in set(created_ids) | set(switches))
    if unreadable:
        raise ValueError(f"new music pieces would not read back: {unreadable}")
    return new_content, len(created_ids)
