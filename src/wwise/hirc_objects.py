# wwiser's bank parser was the reference for the field order.

import struct

from src.wwise.hirc_codec import HircLayoutError, read_layout, write_layout
from src.wwise.hirc_plugins import plugin_params

SUPPORTED_BNK_VERSIONS = (134, 135)
SOURCE_PLUGIN_TYPE = 2
ATTENUATION_CURVE_COUNT = 7
AUX_SEND_COUNT = 4
DECISION_TREE_NODE_SIZE = 12

HIRC_TYPE_STATE = 0x01
HIRC_TYPE_ACTION = 0x03
HIRC_TYPE_EVENT = 0x04
HIRC_TYPE_MUSIC_SEGMENT = 0x0A
HIRC_TYPE_MUSIC_TRACK = 0x0B
HIRC_TYPE_MUSIC_SWITCH = 0x0C
HIRC_TYPE_MUSIC_RANSEQ = 0x0D
HIRC_TYPE_FX_SHARE_SET = 0x10
HIRC_TYPE_EFFECT = 0x11
TRACK_TYPE_NORMAL = 0
TRACK_TYPE_RANDOM_STEP = 1
TRACK_TYPE_SEQUENCE_STEP = 2
TRACK_TYPE_SWITCH = 3
# The ids Wwise gives every segment's entry and exit cues.
ENTRY_CUE_ID = 0x0298DF12
EXIT_CUE_ID = 0x5BBBD648
VOLUME_PROP_ID = 0x00
CURVE_SCALING_DB = 2

# Property values are a float or an int depending on the property: ids, enums and times in ms are ints, the rest floats.
NODE_ID_PROPS = {0x1E, 0x38, 0x39, 0x46}
NODE_INT_PROPS = {0x0F, 0x10, 0x12, 0x28, 0x29, 0x2B, 0x2C, 0x2D, 0x2E, 0x2F, 0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x37, 0x3A}
MODULATOR_INT_PROPS = {0x00, 0x01, 0x05, 0x0F, 0x11}
NODE_PROP_NAMES = {
    0x00: "Volume", 0x01: "LFE", 0x02: "Pitch", 0x03: "LPF", 0x04: "HPF", 0x05: "BusVolume", 0x06: "MakeUpGain", 0x07: "Priority",
    0x08: "PriorityDistanceOffset", 0x0B: "MuteRatio", 0x0C: "PAN_LR", 0x0D: "PAN_FR", 0x0E: "CenterPCT", 0x0F: "DelayTime",
    0x10: "TransitionTime", 0x11: "Probability", 0x12: "DialogueMode", 0x13: "UserAuxSendVolume0", 0x14: "UserAuxSendVolume1",
    0x15: "UserAuxSendVolume2", 0x16: "UserAuxSendVolume3", 0x17: "GameAuxSendVolume", 0x18: "OutputBusVolume", 0x19: "OutputBusHPF",
    0x1A: "OutputBusLPF", 0x1B: "HDRBusThreshold", 0x1C: "HDRBusRatio", 0x1D: "HDRBusReleaseTime", 0x1E: "HDRBusGameParam",
    0x1F: "HDRBusGameParamMin", 0x20: "HDRBusGameParamMax", 0x21: "HDRActiveRange", 0x22: "LoopStart", 0x23: "LoopEnd",
    0x24: "TrimInTime", 0x25: "TrimOutTime", 0x26: "FadeInTime", 0x27: "FadeOutTime", 0x28: "FadeInCurve", 0x29: "FadeOutCurve",
    0x2A: "LoopCrossfadeDuration", 0x2B: "CrossfadeUpCurve", 0x2C: "CrossfadeDownCurve", 0x2D: "MidiTrackingRootNote",
    0x2E: "MidiPlayOnNoteType", 0x2F: "MidiTransposition", 0x30: "MidiVelocityOffset", 0x31: "MidiKeyRangeMin", 0x32: "MidiKeyRangeMax",
    0x33: "MidiVelocityRangeMin", 0x34: "MidiVelocityRangeMax", 0x35: "MidiChannelMask", 0x36: "PlaybackSpeed", 0x37: "MidiTempoSource",
    0x38: "MidiTargetNode", 0x39: "AttachedPluginFXID", 0x3A: "Loop", 0x3B: "InitialDelay", 0x3C: "UserAuxSendLPF0",
    0x3D: "UserAuxSendLPF1", 0x3E: "UserAuxSendLPF2", 0x3F: "UserAuxSendLPF3", 0x40: "UserAuxSendHPF0", 0x41: "UserAuxSendHPF1",
    0x42: "UserAuxSendHPF2", 0x43: "UserAuxSendHPF3", 0x44: "GameAuxSendLPF", 0x45: "GameAuxSendHPF", 0x46: "AttenuationID",
    0x47: "PositioningTypeBlend", 0x48: "ReflectionBusVolume",
}
MODULATOR_PROP_NAMES = {
    0x00: "Scope", 0x01: "Envelope_StopPlayback", 0x02: "Lfo_Depth", 0x03: "Lfo_Attack", 0x04: "Lfo_Frequency", 0x05: "Lfo_Waveform",
    0x06: "Lfo_Smoothing", 0x07: "Lfo_PWM", 0x08: "Lfo_InitialPhase", 0x09: "Envelope_AttackTime", 0x0A: "Envelope_AttackCurve",
    0x0B: "Envelope_DecayTime", 0x0C: "Envelope_SustainLevel", 0x0D: "Envelope_SustainTime", 0x0E: "Envelope_ReleaseTime",
    0x0F: "Envelope_TriggerOn", 0x10: "Time_Duration", 0x11: "Time_Loops", 0x12: "Time_PlaybackRate", 0x13: "Time_InitialDelay",
}


def _prop_value(codec, name: str, prop_id: int, int_props: set, id_props: set):
    if prop_id in id_props:
        return codec.u32(name)
    if prop_id in int_props:
        return codec.s32(name)
    return codec.f32(name)


def _prop_bundle(codec, name: str, int_props: set = NODE_INT_PROPS, id_props: set = NODE_ID_PROPS):
    def prop_id(codec):
        codec.u8("id")

    def prop_value(codec):
        _prop_value(codec, "value", codec.node["id"], int_props, id_props)

    count = codec.count(name, "u8")
    codec.columns(name, count, prop_id, prop_value)


def _ranged_props(codec, name: str, int_props: set = NODE_INT_PROPS, id_props: set = NODE_ID_PROPS):
    def prop_id(codec):
        codec.u8("id")

    def prop_range(codec):
        _prop_value(codec, "min", codec.node["id"], int_props, id_props)
        _prop_value(codec, "max", codec.node["id"], int_props, id_props)

    count = codec.count(name, "u8")
    codec.columns(name, count, prop_id, prop_range)


def _graph_point(codec):
    codec.f32("from")
    codec.f32("to")
    codec.u32("interpolation")


def _graph(codec, size_kind: str):
    count = codec.count("points", size_kind)
    codec.list("points", count, _graph_point)


def _rtpc_curve(codec):
    codec.u32("rtpc_id")
    codec.u8("rtpc_type")
    codec.u8("rtpc_accumulation")
    codec.var("param_id")
    codec.u32("curve_id")
    codec.u8("scaling")
    _graph(codec, "u16")


def _rtpcs(codec):
    count = codec.count("rtpcs", "u16")
    codec.list("rtpcs", count, _rtpc_curve)


def _state_prop(codec):
    codec.var("property_id")
    codec.u8("accumulation")
    codec.u8("in_db")


def _state_entry(codec):
    codec.u32("state_id")
    codec.u32("state_instance_id")


def _state_group(codec):
    codec.u32("state_group_id")
    codec.u8("sync_type")
    count = codec.count("states", "var")
    codec.list("states", count, _state_entry)


def _state_chunk(codec):
    count = codec.count("state_props", "var")
    codec.list("state_props", count, _state_prop)
    count = codec.count("state_groups", "var")
    codec.list("state_groups", count, _state_group)


def _fx_slot(codec):
    codec.u8("fx_index")
    codec.u32("fx_id")
    codec.u8("is_share_set")
    codec.u8("is_rendered")


def _node_fx(codec):
    codec.u8("override_parent")
    count = codec.count("slots", "u8")
    if count:
        codec.u8("bypass_bits")
    codec.list("slots", count, _fx_slot)


def _path_vertex(codec):
    codec.f32("x")
    codec.f32("y")
    codec.f32("z")
    codec.s32("duration")


def _path_item(codec):
    codec.u32("vertices_offset")
    codec.u32("vertex_count")


def _automation_range(codec):
    codec.f32("x_range")
    codec.f32("y_range")
    codec.f32("z_range")


def _positioning(codec):
    bits = codec.flags("bits", "u8", {"override_parent": (0, 1), "has_listener_relative_routing": (1, 1), "panner_type": (2, 2),
                                  "position_type_3d": (5, 2)})
    if not (bits["override_parent"] and bits["has_listener_relative_routing"]):
        return
    bits_3d = {"spatialization_mode": (0, 2), "enable_attenuation": (3, 1), "hold_emitter_position_and_orientation": (4, 1),
               "hold_listener_orientation": (5, 1), "is_looping": (6, 1)}
    if codec.version >= 135:
        bits_3d["enable_diffraction"] = (7, 1)
    codec.flags("bits_3d", "u8", bits_3d)
    if bits["position_type_3d"] == 0:
        return
    codec.u8("path_mode")
    codec.s32("transition_time")
    count = codec.count("vertices", "u32")
    codec.list("vertices", count, _path_vertex)
    count = codec.count("path_items", "u32")
    codec.list("path_items", count, _path_item)
    codec.list("automation_ranges", count, _automation_range)


def _aux(codec):
    bits = codec.flags("bits", "u8", {"override_game_aux_sends": (0, 1), "use_game_aux_sends": (1, 1), "override_user_aux_sends": (2, 1),
                                  "has_aux": (3, 1), "override_reflections_aux_bus": (4, 1)})
    if bits["has_aux"]:
        codec.values("aux_ids", AUX_SEND_COUNT, "u32")
    if codec.version >= 135:
        codec.u32("reflections_aux_bus_id")


def _advanced_settings(codec):
    codec.flags("bits", "u8", {"kill_newest": (0, 1), "use_virtual_behavior": (1, 1), "ignore_parent_max_instances": (3, 1),
                           "virtual_voices_override_parent": (4, 1)})
    codec.u8("virtual_queue_behavior")
    codec.u16("max_instances")
    codec.u8("below_threshold_behavior")
    codec.flags("hdr_bits", "u8", {"override_hdr_envelope": (0, 1), "override_analysis": (1, 1), "normalize_loudness": (2, 1),
                               "enable_envelope": (3, 1)})


def _node_base_params(codec):
    codec.group("fx", _node_fx)
    codec.u8("override_attachment_params")
    codec.u32("override_bus_id")
    codec.u32("direct_parent_id")
    codec.flags("priority_bits", "u8", {"priority_override_parent": (0, 1), "priority_apply_distance_factor": (1, 1),
                                    "override_midi_events_behavior": (2, 1), "override_midi_note_tracking": (3, 1),
                                    "enable_midi_note_tracking": (4, 1), "midi_break_loop_on_note_off": (5, 1)})
    _prop_bundle(codec, "props")
    _ranged_props(codec, "ranged_props")
    codec.group("positioning", _positioning)
    codec.group("aux", _aux)
    codec.group("advanced", _advanced_settings)
    codec.group("states", _state_chunk)
    _rtpcs(codec)


def _children(codec):
    count = codec.count("children", "u32")
    codec.values("children", count, "u32")


def _bnk_source(codec):
    plugin_id = codec.u32("plugin_id")
    codec.u8("stream_type")
    codec.u32("source_id")
    codec.u32("in_memory_media_size")
    codec.flags("source_bits", "u8", {"is_language_specific": (0, 1), "prefetch": (1, 1), "non_cachable": (3, 1), "has_source": (7, 1)})
    if plugin_id & 0x0F == SOURCE_PLUGIN_TYPE:
        plugin_params(codec, plugin_id)


def _state(codec):
    def prop_id(codec):
        codec.u16("id")

    def prop_value(codec):
        codec.f32("value")

    codec.u32("id")
    count = codec.count("props", "u16")
    codec.columns("props", count, prop_id, prop_value)


def _sound(codec):
    codec.u32("id")
    codec.group("source", _bnk_source)
    codec.group("node_base", _node_base_params)


def _fade_bits(codec):
    codec.flags("fade_bits", "u8", {"fade_curve": (0, 5)})


def _exception(codec):
    codec.u32("id")
    codec.u8("is_bus")


def _exceptions(codec):
    count = codec.count("exceptions", "var")
    codec.list("exceptions", count, _exception)


def _stop_params(codec):
    _fade_bits(codec)
    codec.flags("stop_bits", "u8", {"apply_to_state_transitions": (1, 1), "apply_to_dynamic_sequence": (2, 1)})
    _exceptions(codec)


def _pause_params(codec):
    _fade_bits(codec)
    codec.flags("pause_bits", "u8", {"include_pending_resume": (0, 1), "apply_to_state_transitions": (1, 1), "apply_to_dynamic_sequence": (2, 1)})
    _exceptions(codec)


def _resume_params(codec):
    _fade_bits(codec)
    codec.flags("resume_bits", "u8", {"is_master_resume": (0, 1), "apply_to_state_transitions": (1, 1), "apply_to_dynamic_sequence": (2, 1)})
    _exceptions(codec)


def _faded_params(codec):
    _fade_bits(codec)
    _exceptions(codec)


def _play_params(codec):
    _fade_bits(codec)
    codec.u32("bank_id")


def _set_prop_params(codec):
    _fade_bits(codec)
    codec.u8("value_meaning")
    codec.f32("base")
    codec.f32("min")
    codec.f32("max")
    _exceptions(codec)


def _set_game_parameter_params(codec):
    _fade_bits(codec)
    codec.u8("bypass_transition")
    codec.u8("value_meaning")
    codec.f32("base")
    codec.f32("min")
    codec.f32("max")
    _exceptions(codec)


def _set_state_params(codec):
    codec.u32("state_group_id")
    codec.u32("target_state_id")


def _set_switch_params(codec):
    codec.u32("switch_group_id")
    codec.u32("switch_state_id")


def _bypass_fx_params(codec):
    codec.u8("is_bypass")
    codec.u8("target_mask")
    _exceptions(codec)


def _seek_params(codec):
    codec.u8("seek_relative_to_duration")
    codec.f32("seek_value")
    codec.f32("seek_min")
    codec.f32("seek_max")
    codec.u8("snap_to_nearest_marker")
    _exceptions(codec)


def _set_fx_params(codec):
    codec.u8("is_audio_device_element")
    codec.u8("slot_index")
    codec.u32("fx_id")
    codec.u8("is_shared")
    _exceptions(codec)


def _no_params(codec):
    pass


_ACTION_PARAMS = {
    0x0100: _stop_params, 0x0200: _pause_params, 0x0300: _resume_params, 0x0400: _play_params, 0x0500: _play_params,
    0x0600: _faded_params, 0x0700: _faded_params, 0x0800: _set_prop_params, 0x0900: _set_prop_params, 0x0A00: _set_prop_params,
    0x0B00: _set_prop_params, 0x0C00: _set_prop_params, 0x0D00: _set_prop_params, 0x0E00: _set_prop_params, 0x0F00: _set_prop_params,
    0x1000: _no_params, 0x1100: _no_params, 0x1200: _set_state_params, 0x1300: _set_game_parameter_params,
    0x1400: _set_game_parameter_params, 0x1500: _no_params, 0x1600: _no_params, 0x1700: _no_params, 0x1900: _set_switch_params,
    0x1A00: _bypass_fx_params, 0x1B00: _bypass_fx_params, 0x1C00: _no_params, 0x1D00: _no_params, 0x1E00: _seek_params,
    0x1F00: _no_params, 0x2000: _set_prop_params, 0x2100: _no_params, 0x2200: _faded_params, 0x2300: _play_params,
    0x3000: _set_prop_params, 0x3100: _set_fx_params, 0x3200: _set_fx_params, 0x3300: _bypass_fx_params, 0x3400: _bypass_fx_params,
    0x3500: _bypass_fx_params, 0x3600: _bypass_fx_params, 0x3700: _bypass_fx_params,
}


def _action(codec):
    codec.u32("id")
    action_type = codec.u16("action_type")
    codec.u32("target_id")
    codec.flags("target_bits", "u8", {"is_bus": (0, 1)})
    _prop_bundle(codec, "props")
    _ranged_props(codec, "ranged_props")
    params = _ACTION_PARAMS.get(action_type & 0xFF00)
    if params is None:
        raise HircLayoutError(f"unknown action type {action_type:#06x}")
    params(codec)


def _event(codec):
    codec.u32("id")
    count = codec.count("action_ids", "var")
    codec.values("action_ids", count, "u32")


def _playlist_entry(codec):
    codec.u32("play_id")
    codec.s32("weight")


def _random_sequence_container(codec):
    codec.u32("id")
    codec.group("node_base", _node_base_params)
    codec.u16("loop_count")
    codec.u16("loop_mod_min")
    codec.u16("loop_mod_max")
    codec.f32("transition_time")
    codec.f32("transition_time_mod_min")
    codec.f32("transition_time_mod_max")
    codec.u16("avoid_repeat_count")
    codec.u8("transition_mode")
    codec.u8("random_mode")
    codec.u8("mode")
    codec.flags("bits", "u8", {"is_using_weight": (0, 1), "reset_playlist_at_each_play": (1, 1), "is_restart_backward": (2, 1),
                           "is_continuous": (3, 1), "is_global": (4, 1)})
    _children(codec)
    count = codec.count("playlist", "u16")
    codec.list("playlist", count, _playlist_entry)


def _switch_package(codec):
    codec.u32("switch_id")
    count = codec.count("node_ids", "u32")
    codec.values("node_ids", count, "u32")


def _switch_node_params(codec):
    codec.u32("node_id")
    codec.flags("bits", "u8", {"is_first_only": (0, 1), "continue_playback": (1, 1)})
    codec.flags("mode_bits", "u8", {"on_switch_mode": (0, 3)})
    codec.s32("fade_out_time")
    codec.s32("fade_in_time")


def _switch_container(codec):
    codec.u32("id")
    codec.group("node_base", _node_base_params)
    codec.u8("group_type")
    codec.u32("group_id")
    codec.u32("default_switch")
    codec.u8("is_continuous_validation")
    _children(codec)
    count = codec.count("switch_packages", "u32")
    codec.list("switch_packages", count, _switch_package)
    count = codec.count("node_params", "u32")
    codec.list("node_params", count, _switch_node_params)


def _actor_mixer(codec):
    codec.u32("id")
    codec.group("node_base", _node_base_params)
    _children(codec)


def _duck(codec):
    codec.u32("bus_id")
    codec.f32("duck_volume")
    codec.s32("fade_out_time")
    codec.s32("fade_in_time")
    codec.u8("fade_curve")
    codec.u8("target_prop")


def _bus_fx(codec):
    count = codec.count("slots", "u8")
    if count:
        codec.u8("bypass_bits")
    codec.list("slots", count, _fx_slot)
    codec.u32("fx_id_0")
    codec.u8("is_share_set_0")


def _bus(codec):
    codec.u32("id")
    if codec.u32("override_bus_id") == 0:
        codec.u32("device_share_set_id")
    _prop_bundle(codec, "props")
    codec.group("positioning", _positioning)
    codec.group("aux", _aux)
    codec.flags("bits", "u8", {"kill_newest": (0, 1), "use_virtual_behavior": (1, 1), "max_instances_ignore_parent": (2, 1),
                           "is_background_music": (3, 1)})
    codec.u16("max_instances")
    codec.flags("channel_config", "u32", {"channel_count": (0, 8), "config_type": (8, 4), "channel_mask": (12, 20)})
    codec.flags("hdr_bits", "u8", {"is_hdr_bus": (0, 1), "hdr_release_mode_exponential": (1, 1)})
    codec.s32("recovery_time")
    codec.f32("max_duck_volume")
    count = codec.count("ducks", "u32")
    codec.list("ducks", count, _duck)
    codec.group("fx", _bus_fx)
    codec.u8("override_attachment_params")
    _rtpcs(codec)
    codec.group("states", _state_chunk)


def _layer_association(codec):
    codec.u32("child_id")
    _graph(codec, "u32")


def _layer(codec):
    codec.u32("layer_id")
    _rtpcs(codec)
    codec.u32("rtpc_id")
    codec.u8("rtpc_type")
    count = codec.count("associations", "u32")
    codec.list("associations", count, _layer_association)


def _layer_container(codec):
    codec.u32("id")
    codec.group("node_base", _node_base_params)
    _children(codec)
    count = codec.count("layers", "u32")
    codec.list("layers", count, _layer)
    codec.u8("is_continuous_validation")


def _midi_bits(codec):
    codec.flags("midi_bits", "u8", {"override_parent_midi_tempo": (1, 1), "override_parent_midi_target": (2, 1), "midi_target_type_bus": (3, 1)})


def _meter(codec):
    codec.f64("grid_period")
    codec.f64("grid_offset")
    codec.f32("tempo")
    codec.u8("time_signature_beat_count")
    codec.u8("time_signature_beat_value")


def _stinger(codec):
    codec.u32("trigger_id")
    codec.u32("segment_id")
    codec.u32("sync_play_at")
    codec.u32("cue_filter_hash")
    codec.s32("dont_repeat_time")
    codec.u32("segment_look_ahead_count")


def _music_node(codec):
    _midi_bits(codec)
    codec.group("node_base", _node_base_params)
    _children(codec)
    codec.group("meter", _meter)
    codec.u8("meter_override")
    count = codec.count("stingers", "u32")
    codec.list("stingers", count, _stinger)


def _marker(codec):
    codec.u32("id")
    codec.f64("position")
    codec.sized_text("name", "u32")


def _music_segment(codec):
    codec.u32("id")
    codec.group("music_node", _music_node)
    codec.f64("duration")
    count = codec.count("markers", "u32")
    codec.list("markers", count, _marker)


def _clip(codec):
    codec.u32("subtrack")
    codec.u32("source_id")
    codec.u32("event_id")
    codec.f64("play_at")
    codec.f64("begin_trim_offset")
    codec.f64("end_trim_offset")
    codec.f64("source_duration")


def _clip_automation(codec):
    codec.u32("clip_index")
    codec.u32("automation_type")
    _graph(codec, "u32")


def _music_fade(codec):
    codec.s32("time")
    codec.u32("curve")
    codec.s32("offset")


def _track_switch_params(codec):
    codec.u8("group_type")
    codec.u32("group_id")
    codec.u32("default_switch")
    count = codec.count("switch_associations", "u32")
    codec.values("switch_associations", count, "u32")


def _track_transition_params(codec):
    codec.group("source_fade", _music_fade)
    codec.u32("sync_type")
    codec.u32("cue_filter_hash")
    codec.group("destination_fade", _music_fade)


def _music_track(codec):
    codec.u32("id")
    _midi_bits(codec)
    count = codec.count("sources", "u32")
    codec.list("sources", count, _bnk_source)
    count = codec.count("clips", "u32")
    codec.list("clips", count, _clip)
    if count:
        # A track without clips stores no subtrack count.
        codec.u32("subtrack_count")
    count = codec.count("clip_automations", "u32")
    codec.list("clip_automations", count, _clip_automation)
    codec.group("node_base", _node_base_params)
    if codec.u8("track_type") == TRACK_TYPE_SWITCH:
        codec.group("switch_params", _track_switch_params)
        codec.group("transition_params", _track_transition_params)
    codec.s32("look_ahead_time")


def _rule_source(codec):
    codec.s32("transition_time")
    codec.u32("fade_curve")
    codec.s32("fade_offset")
    codec.u32("sync_type")
    codec.u32("cue_filter_hash")
    codec.u8("play_post_exit")


def _rule_destination(codec):
    codec.s32("transition_time")
    codec.u32("fade_curve")
    codec.s32("fade_offset")
    codec.u32("cue_filter_hash")
    codec.u32("jump_to_id")
    codec.u16("jump_to_type")
    codec.u16("entry_type")
    codec.u8("play_pre_entry")
    codec.u8("match_source_cue_name")


def _transition_object(codec):
    codec.u32("segment_id")
    codec.group("fade_in", _music_fade)
    codec.group("fade_out", _music_fade)
    codec.u8("play_pre_entry")
    codec.u8("play_post_exit")


def _transition_rule(codec):
    count = codec.count("source_ids", "u32")
    codec.values("source_ids", count, "s32")
    count = codec.count("destination_ids", "u32")
    codec.values("destination_ids", count, "s32")
    codec.group("source", _rule_source)
    codec.group("destination", _rule_destination)
    if codec.u8("has_transition_object"):
        codec.group("transition_object", _transition_object)


def _music_transition_node(codec):
    codec.group("music_node", _music_node)
    count = codec.count("rules", "u32")
    codec.list("rules", count, _transition_rule)


def _argument_group(codec):
    codec.u32("group_id")


def _argument_type(codec):
    codec.u8("group_type")


def _music_switch_container(codec):
    codec.u32("id")
    codec.group("transition_node", _music_transition_node)
    codec.u8("is_continue_playback")
    depth = codec.count("arguments", "u32")
    codec.columns("arguments", depth, _argument_group, _argument_type)
    node_count = codec.count_bytes("decision_tree", "u32", DECISION_TREE_NODE_SIZE)
    codec.u8("mode")
    # Nodes are stored flat: a node above the last level points to its children by index, a node on the last level names the object it plays.
    if not codec.reading:
        for node in codec.node["decision_tree"]:
            codec.write_value("u32", node["key"])
            if "audio_node_id" in node:
                codec.write_value("u32", node["audio_node_id"])
            else:
                codec.write_value("u32", node["children_index"] | node["children_count"] << 16)
            codec.write_value("u16", node["weight"])
            codec.write_value("u16", node["probability"])
        return
    raw_nodes = [(codec.read_value("u32"), codec.read_value("u32"), codec.read_value("u16"), codec.read_value("u16")) for _ in range(node_count)]
    level_by_index = {0: 0} if raw_nodes else {}
    pending = [0] if raw_nodes else []
    while pending:
        index = pending.pop()
        level = level_by_index[index]
        if level >= depth:
            continue
        middle = raw_nodes[index][1]
        first, count = middle & 0xFFFF, middle >> 16
        for child_index in range(first, min(first + count, node_count)):
            if child_index not in level_by_index:
                level_by_index[child_index] = level + 1
                pending.append(child_index)
    nodes = []
    for index, (key, middle, weight, probability) in enumerate(raw_nodes):
        node = {"key": key}
        if level_by_index.get(index, depth) < depth:
            node["children_index"], node["children_count"] = middle & 0xFFFF, middle >> 16
        else:
            node["audio_node_id"] = middle
        node["weight"], node["probability"] = weight, probability
        nodes.append(node)
    codec.node["decision_tree"] = nodes


def _playlist_item(codec):
    codec.u32("segment_id")
    codec.u32("playlist_item_id")
    count = codec.count("children", "u32")
    codec.s32("rs_type")
    codec.s16("loop")
    codec.s16("loop_min")
    codec.s16("loop_max")
    codec.u32("weight")
    codec.u16("avoid_repeat_count")
    codec.u8("is_using_weight")
    codec.u8("is_shuffle")
    codec.list("children", count, _playlist_item)


def _playlist_item_count(node: dict) -> int:
    pending = [node["playlist"]]
    total = 0
    while pending:
        item = pending.pop()
        total += 1
        pending.extend(item.get("children", []))
    return total


def _music_random_sequence_container(codec):
    codec.u32("id")
    codec.group("transition_node", _music_transition_node)
    codec.total("playlist_item_count", "u32", _playlist_item_count)
    codec.group("playlist", _playlist_item)


def _cone(codec):
    codec.f32("inside_degrees")
    codec.f32("outside_degrees")
    codec.f32("outside_volume")
    codec.f32("low_pass")
    codec.f32("high_pass")


def _attenuation_curve(codec):
    codec.u8("scaling")
    _graph(codec, "u16")


def _attenuation(codec):
    codec.u32("id")
    if codec.u8("cone_enabled") & 1:
        codec.group("cone", _cone)
    codec.values("curve_to_use", ATTENUATION_CURVE_COUNT, "s8")
    count = codec.count("curves", "u8")
    codec.list("curves", count, _attenuation_curve)
    _rtpcs(codec)


def _media_entry(codec):
    codec.u8("index")
    codec.u32("source_id")


def _plugin_property(codec):
    codec.var("property_id")
    codec.u8("rtpc_accumulation")
    codec.f32("value")


def _fx_base(codec):
    codec.u32("id")
    plugin_params(codec, codec.u32("plugin_id"))
    count = codec.count("media", "u8")
    codec.list("media", count, _media_entry)
    _rtpcs(codec)
    codec.group("states", _state_chunk)
    count = codec.count("property_values", "u16")
    codec.list("property_values", count, _plugin_property)


def _modulator(codec):
    codec.u32("id")
    _prop_bundle(codec, "props", MODULATOR_INT_PROPS, set())
    _ranged_props(codec, "ranged_props", MODULATOR_INT_PROPS, set())
    _rtpcs(codec)


HIRC_OBJECT_LAYOUTS = {
    0x01: ("state", _state),
    0x02: ("sound", _sound),
    0x03: ("action", _action),
    0x04: ("event", _event),
    0x05: ("random_sequence_container", _random_sequence_container),
    0x06: ("switch_container", _switch_container),
    0x07: ("actor_mixer", _actor_mixer),
    0x08: ("bus", _bus),
    0x09: ("layer_container", _layer_container),
    0x0A: ("music_segment", _music_segment),
    0x0B: ("music_track", _music_track),
    0x0C: ("music_switch_container", _music_switch_container),
    0x0D: ("music_random_sequence_container", _music_random_sequence_container),
    0x0E: ("attenuation", _attenuation),
    0x10: ("fx_share_set", _fx_base),
    0x11: ("fx_custom", _fx_base),
    0x12: ("aux_bus", _bus),
    0x13: ("lfo_modulator", _modulator),
    0x14: ("envelope_modulator", _modulator),
    0x15: ("audio_device", _fx_base),
    0x16: ("time_modulator", _modulator),
}


def hirc_object_kind(object_type: int) -> str:
    return HIRC_OBJECT_LAYOUTS[object_type][0] if object_type in HIRC_OBJECT_LAYOUTS else f"type_{object_type:#04x}"


def _layout_for(object_type: int, version: int):
    if version not in SUPPORTED_BNK_VERSIONS:
        raise HircLayoutError(f"bank version {version} is not supported")
    if object_type not in HIRC_OBJECT_LAYOUTS:
        raise HircLayoutError(f"object type {object_type:#04x} is not supported")
    return HIRC_OBJECT_LAYOUTS[object_type][1]


def read_hirc_object(object_type: int, version: int, data: bytes, start: int = 0, end: int = None) -> dict:
    return read_layout(_layout_for(object_type, version), version, data, start, end)


def write_hirc_object(object_type: int, version: int, fields: dict) -> bytes:
    return write_layout(_layout_for(object_type, version), version, fields)


def bnk_version(bnk_bytes: bytes) -> int:
    if bnk_bytes[:4] != b"BKHD" or len(bnk_bytes) < 12:
        raise HircLayoutError("not a bank")
    return struct.unpack_from("<I", bnk_bytes, 8)[0]

