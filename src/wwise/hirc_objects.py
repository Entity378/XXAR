# wwiser's bank parser was the reference for the field order.

import struct

from src.wwise.hirc_fields import HircLayoutError, read_layout, write_layout
from src.wwise.hirc_plugins import plugin_params

SUPPORTED_BANK_VERSIONS = (134, 135)
SOURCE_PLUGIN_TYPE = 2
SWITCH_TRACK_TYPE = 3
ATTENUATION_CURVE_COUNT = 7
AUX_SEND_COUNT = 4
DECISION_TREE_NODE_SIZE = 12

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


def _prop_value(c, name: str, prop_id: int, int_props: set, id_props: set):
    if prop_id in id_props:
        return c.u32(name)
    if prop_id in int_props:
        return c.s32(name)
    return c.f32(name)


def _prop_bundle(c, name: str, int_props: set = NODE_INT_PROPS, id_props: set = NODE_ID_PROPS):
    def prop_id(c):
        c.u8("id")

    def prop_value(c):
        _prop_value(c, "value", c.node["id"], int_props, id_props)

    count = c.count(name, "u8")
    c.columns(name, count, prop_id, prop_value)


def _ranged_props(c, name: str, int_props: set = NODE_INT_PROPS, id_props: set = NODE_ID_PROPS):
    def prop_id(c):
        c.u8("id")

    def prop_range(c):
        _prop_value(c, "min", c.node["id"], int_props, id_props)
        _prop_value(c, "max", c.node["id"], int_props, id_props)

    count = c.count(name, "u8")
    c.columns(name, count, prop_id, prop_range)


def _graph_point(c):
    c.f32("from")
    c.f32("to")
    c.u32("interpolation")


def _graph(c, size_kind: str):
    count = c.count("points", size_kind)
    c.list("points", count, _graph_point)


def _rtpc_curve(c):
    c.u32("rtpc_id")
    c.u8("rtpc_type")
    c.u8("rtpc_accumulation")
    c.var("param_id")
    c.u32("curve_id")
    c.u8("scaling")
    _graph(c, "u16")


def _rtpcs(c):
    count = c.count("rtpcs", "u16")
    c.list("rtpcs", count, _rtpc_curve)


def _state_prop(c):
    c.var("property_id")
    c.u8("accumulation")
    c.u8("in_db")


def _state_entry(c):
    c.u32("state_id")
    c.u32("state_instance_id")


def _state_group(c):
    c.u32("state_group_id")
    c.u8("sync_type")
    count = c.count("states", "var")
    c.list("states", count, _state_entry)


def _state_chunk(c):
    count = c.count("state_props", "var")
    c.list("state_props", count, _state_prop)
    count = c.count("state_groups", "var")
    c.list("state_groups", count, _state_group)


def _fx_slot(c):
    c.u8("fx_index")
    c.u32("fx_id")
    c.u8("is_share_set")
    c.u8("is_rendered")


def _node_fx(c):
    c.u8("override_parent")
    count = c.count("slots", "u8")
    if count:
        c.u8("bypass_bits")
    c.list("slots", count, _fx_slot)


def _path_vertex(c):
    c.f32("x")
    c.f32("y")
    c.f32("z")
    c.s32("duration")


def _path_item(c):
    c.u32("vertices_offset")
    c.u32("vertex_count")


def _automation_range(c):
    c.f32("x_range")
    c.f32("y_range")
    c.f32("z_range")


def _positioning(c):
    bits = c.flags("bits", "u8", {"override_parent": (0, 1), "has_listener_relative_routing": (1, 1), "panner_type": (2, 2),
                                  "position_type_3d": (5, 2)})
    if not (bits["override_parent"] and bits["has_listener_relative_routing"]):
        return
    bits_3d = {"spatialization_mode": (0, 2), "enable_attenuation": (3, 1), "hold_emitter_position_and_orientation": (4, 1),
               "hold_listener_orientation": (5, 1), "is_looping": (6, 1)}
    if c.version >= 135:
        bits_3d["enable_diffraction"] = (7, 1)
    c.flags("bits_3d", "u8", bits_3d)
    if bits["position_type_3d"] == 0:
        return
    c.u8("path_mode")
    c.s32("transition_time")
    count = c.count("vertices", "u32")
    c.list("vertices", count, _path_vertex)
    count = c.count("path_items", "u32")
    c.list("path_items", count, _path_item)
    c.list("automation_ranges", count, _automation_range)


def _aux(c):
    bits = c.flags("bits", "u8", {"override_game_aux_sends": (0, 1), "use_game_aux_sends": (1, 1), "override_user_aux_sends": (2, 1),
                                  "has_aux": (3, 1), "override_reflections_aux_bus": (4, 1)})
    if bits["has_aux"]:
        c.values("aux_ids", AUX_SEND_COUNT, "u32")
    if c.version >= 135:
        c.u32("reflections_aux_bus_id")


def _advanced_settings(c):
    c.flags("bits", "u8", {"kill_newest": (0, 1), "use_virtual_behavior": (1, 1), "ignore_parent_max_instances": (3, 1),
                           "virtual_voices_override_parent": (4, 1)})
    c.u8("virtual_queue_behavior")
    c.u16("max_instances")
    c.u8("below_threshold_behavior")
    c.flags("hdr_bits", "u8", {"override_hdr_envelope": (0, 1), "override_analysis": (1, 1), "normalize_loudness": (2, 1),
                               "enable_envelope": (3, 1)})


def _node_base_params(c):
    c.group("fx", _node_fx)
    c.u8("override_attachment_params")
    c.u32("override_bus_id")
    c.u32("direct_parent_id")
    c.flags("priority_bits", "u8", {"priority_override_parent": (0, 1), "priority_apply_distance_factor": (1, 1),
                                    "override_midi_events_behavior": (2, 1), "override_midi_note_tracking": (3, 1),
                                    "enable_midi_note_tracking": (4, 1), "midi_break_loop_on_note_off": (5, 1)})
    _prop_bundle(c, "props")
    _ranged_props(c, "ranged_props")
    c.group("positioning", _positioning)
    c.group("aux", _aux)
    c.group("advanced", _advanced_settings)
    c.group("states", _state_chunk)
    _rtpcs(c)


def _children(c):
    count = c.count("children", "u32")
    c.values("children", count, "u32")


def _bank_source(c):
    plugin_id = c.u32("plugin_id")
    c.u8("stream_type")
    c.u32("source_id")
    c.u32("in_memory_media_size")
    c.flags("source_bits", "u8", {"is_language_specific": (0, 1), "prefetch": (1, 1), "non_cachable": (3, 1), "has_source": (7, 1)})
    if plugin_id & 0x0F == SOURCE_PLUGIN_TYPE:
        plugin_params(c, plugin_id)


def _state(c):
    def prop_id(c):
        c.u16("id")

    def prop_value(c):
        c.f32("value")

    c.u32("id")
    count = c.count("props", "u16")
    c.columns("props", count, prop_id, prop_value)


def _sound(c):
    c.u32("id")
    c.group("source", _bank_source)
    c.group("node_base", _node_base_params)


def _fade_bits(c):
    c.flags("fade_bits", "u8", {"fade_curve": (0, 5)})


def _exception(c):
    c.u32("id")
    c.u8("is_bus")


def _exceptions(c):
    count = c.count("exceptions", "var")
    c.list("exceptions", count, _exception)


def _stop_params(c):
    _fade_bits(c)
    c.flags("stop_bits", "u8", {"apply_to_state_transitions": (1, 1), "apply_to_dynamic_sequence": (2, 1)})
    _exceptions(c)


def _pause_params(c):
    _fade_bits(c)
    c.flags("pause_bits", "u8", {"include_pending_resume": (0, 1), "apply_to_state_transitions": (1, 1), "apply_to_dynamic_sequence": (2, 1)})
    _exceptions(c)


def _resume_params(c):
    _fade_bits(c)
    c.flags("resume_bits", "u8", {"is_master_resume": (0, 1), "apply_to_state_transitions": (1, 1), "apply_to_dynamic_sequence": (2, 1)})
    _exceptions(c)


def _faded_params(c):
    _fade_bits(c)
    _exceptions(c)


def _play_params(c):
    _fade_bits(c)
    c.u32("bank_id")


def _set_prop_params(c):
    _fade_bits(c)
    c.u8("value_meaning")
    c.f32("base")
    c.f32("min")
    c.f32("max")
    _exceptions(c)


def _set_game_parameter_params(c):
    _fade_bits(c)
    c.u8("bypass_transition")
    c.u8("value_meaning")
    c.f32("base")
    c.f32("min")
    c.f32("max")
    _exceptions(c)


def _set_state_params(c):
    c.u32("state_group_id")
    c.u32("target_state_id")


def _set_switch_params(c):
    c.u32("switch_group_id")
    c.u32("switch_state_id")


def _bypass_fx_params(c):
    c.u8("is_bypass")
    c.u8("target_mask")
    _exceptions(c)


def _seek_params(c):
    c.u8("seek_relative_to_duration")
    c.f32("seek_value")
    c.f32("seek_min")
    c.f32("seek_max")
    c.u8("snap_to_nearest_marker")
    _exceptions(c)


def _set_fx_params(c):
    c.u8("is_audio_device_element")
    c.u8("slot_index")
    c.u32("fx_id")
    c.u8("is_shared")
    _exceptions(c)


def _no_params(c):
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


def _action(c):
    c.u32("id")
    action_type = c.u16("action_type")
    c.u32("target_id")
    c.flags("target_bits", "u8", {"is_bus": (0, 1)})
    _prop_bundle(c, "props")
    _ranged_props(c, "ranged_props")
    params = _ACTION_PARAMS.get(action_type & 0xFF00)
    if params is None:
        raise HircLayoutError(f"unknown action type {action_type:#06x}")
    params(c)


def _event(c):
    c.u32("id")
    count = c.count("action_ids", "var")
    c.values("action_ids", count, "u32")


def _playlist_entry(c):
    c.u32("play_id")
    c.s32("weight")


def _random_sequence_container(c):
    c.u32("id")
    c.group("node_base", _node_base_params)
    c.u16("loop_count")
    c.u16("loop_mod_min")
    c.u16("loop_mod_max")
    c.f32("transition_time")
    c.f32("transition_time_mod_min")
    c.f32("transition_time_mod_max")
    c.u16("avoid_repeat_count")
    c.u8("transition_mode")
    c.u8("random_mode")
    c.u8("mode")
    c.flags("bits", "u8", {"is_using_weight": (0, 1), "reset_playlist_at_each_play": (1, 1), "is_restart_backward": (2, 1),
                           "is_continuous": (3, 1), "is_global": (4, 1)})
    _children(c)
    count = c.count("playlist", "u16")
    c.list("playlist", count, _playlist_entry)


def _switch_package(c):
    c.u32("switch_id")
    count = c.count("node_ids", "u32")
    c.values("node_ids", count, "u32")


def _switch_node_params(c):
    c.u32("node_id")
    c.flags("bits", "u8", {"is_first_only": (0, 1), "continue_playback": (1, 1)})
    c.flags("mode_bits", "u8", {"on_switch_mode": (0, 3)})
    c.s32("fade_out_time")
    c.s32("fade_in_time")


def _switch_container(c):
    c.u32("id")
    c.group("node_base", _node_base_params)
    c.u8("group_type")
    c.u32("group_id")
    c.u32("default_switch")
    c.u8("is_continuous_validation")
    _children(c)
    count = c.count("switch_packages", "u32")
    c.list("switch_packages", count, _switch_package)
    count = c.count("node_params", "u32")
    c.list("node_params", count, _switch_node_params)


def _actor_mixer(c):
    c.u32("id")
    c.group("node_base", _node_base_params)
    _children(c)


def _duck(c):
    c.u32("bus_id")
    c.f32("duck_volume")
    c.s32("fade_out_time")
    c.s32("fade_in_time")
    c.u8("fade_curve")
    c.u8("target_prop")


def _bus_fx(c):
    count = c.count("slots", "u8")
    if count:
        c.u8("bypass_bits")
    c.list("slots", count, _fx_slot)
    c.u32("fx_id_0")
    c.u8("is_share_set_0")


def _bus(c):
    c.u32("id")
    if c.u32("override_bus_id") == 0:
        c.u32("device_share_set_id")
    _prop_bundle(c, "props")
    c.group("positioning", _positioning)
    c.group("aux", _aux)
    c.flags("bits", "u8", {"kill_newest": (0, 1), "use_virtual_behavior": (1, 1), "max_instances_ignore_parent": (2, 1),
                           "is_background_music": (3, 1)})
    c.u16("max_instances")
    c.flags("channel_config", "u32", {"channel_count": (0, 8), "config_type": (8, 4), "channel_mask": (12, 20)})
    c.flags("hdr_bits", "u8", {"is_hdr_bus": (0, 1), "hdr_release_mode_exponential": (1, 1)})
    c.s32("recovery_time")
    c.f32("max_duck_volume")
    count = c.count("ducks", "u32")
    c.list("ducks", count, _duck)
    c.group("fx", _bus_fx)
    c.u8("override_attachment_params")
    _rtpcs(c)
    c.group("states", _state_chunk)


def _layer_association(c):
    c.u32("child_id")
    _graph(c, "u32")


def _layer(c):
    c.u32("layer_id")
    _rtpcs(c)
    c.u32("rtpc_id")
    c.u8("rtpc_type")
    count = c.count("associations", "u32")
    c.list("associations", count, _layer_association)


def _layer_container(c):
    c.u32("id")
    c.group("node_base", _node_base_params)
    _children(c)
    count = c.count("layers", "u32")
    c.list("layers", count, _layer)
    c.u8("is_continuous_validation")


def _midi_bits(c):
    c.flags("midi_bits", "u8", {"override_parent_midi_tempo": (1, 1), "override_parent_midi_target": (2, 1), "midi_target_type_bus": (3, 1)})


def _meter(c):
    c.f64("grid_period")
    c.f64("grid_offset")
    c.f32("tempo")
    c.u8("time_signature_beat_count")
    c.u8("time_signature_beat_value")


def _stinger(c):
    c.u32("trigger_id")
    c.u32("segment_id")
    c.u32("sync_play_at")
    c.u32("cue_filter_hash")
    c.s32("dont_repeat_time")
    c.u32("segment_look_ahead_count")


def _music_node(c):
    _midi_bits(c)
    c.group("node_base", _node_base_params)
    _children(c)
    c.group("meter", _meter)
    c.u8("meter_override")
    count = c.count("stingers", "u32")
    c.list("stingers", count, _stinger)


def _marker(c):
    c.u32("id")
    c.f64("position")
    c.sized_text("name", "u32")


def _music_segment(c):
    c.u32("id")
    c.group("music_node", _music_node)
    c.f64("duration")
    count = c.count("markers", "u32")
    c.list("markers", count, _marker)


def _clip(c):
    c.u32("subtrack")
    c.u32("source_id")
    c.u32("event_id")
    c.f64("play_at")
    c.f64("begin_trim_offset")
    c.f64("end_trim_offset")
    c.f64("source_duration")


def _clip_automation(c):
    c.u32("clip_index")
    c.u32("automation_type")
    _graph(c, "u32")


def _music_fade(c):
    c.s32("time")
    c.u32("curve")
    c.s32("offset")


def _track_switch_params(c):
    c.u8("group_type")
    c.u32("group_id")
    c.u32("default_switch")
    count = c.count("switch_associations", "u32")
    c.values("switch_associations", count, "u32")


def _track_transition_params(c):
    c.group("source_fade", _music_fade)
    c.u32("sync_type")
    c.u32("cue_filter_hash")
    c.group("destination_fade", _music_fade)


def _music_track(c):
    c.u32("id")
    _midi_bits(c)
    count = c.count("sources", "u32")
    c.list("sources", count, _bank_source)
    count = c.count("clips", "u32")
    c.list("clips", count, _clip)
    if count:
        # A track without clips stores no subtrack count.
        c.u32("subtrack_count")
    count = c.count("clip_automations", "u32")
    c.list("clip_automations", count, _clip_automation)
    c.group("node_base", _node_base_params)
    if c.u8("track_type") == SWITCH_TRACK_TYPE:
        c.group("switch_params", _track_switch_params)
        c.group("transition_params", _track_transition_params)
    c.s32("look_ahead_time")


def _rule_source(c):
    c.s32("transition_time")
    c.u32("fade_curve")
    c.s32("fade_offset")
    c.u32("sync_type")
    c.u32("cue_filter_hash")
    c.u8("play_post_exit")


def _rule_destination(c):
    c.s32("transition_time")
    c.u32("fade_curve")
    c.s32("fade_offset")
    c.u32("cue_filter_hash")
    c.u32("jump_to_id")
    c.u16("jump_to_type")
    c.u16("entry_type")
    c.u8("play_pre_entry")
    c.u8("match_source_cue_name")


def _transition_object(c):
    c.u32("segment_id")
    c.group("fade_in", _music_fade)
    c.group("fade_out", _music_fade)
    c.u8("play_pre_entry")
    c.u8("play_post_exit")


def _transition_rule(c):
    count = c.count("source_ids", "u32")
    c.values("source_ids", count, "s32")
    count = c.count("destination_ids", "u32")
    c.values("destination_ids", count, "s32")
    c.group("source", _rule_source)
    c.group("destination", _rule_destination)
    if c.u8("has_transition_object"):
        c.group("transition_object", _transition_object)


def _music_transition_node(c):
    c.group("music_node", _music_node)
    count = c.count("rules", "u32")
    c.list("rules", count, _transition_rule)


def _argument_group(c):
    c.u32("group_id")


def _argument_type(c):
    c.u8("group_type")


def _music_switch_container(c):
    c.u32("id")
    c.group("transition_node", _music_transition_node)
    c.u8("is_continue_playback")
    depth = c.count("arguments", "u32")
    c.columns("arguments", depth, _argument_group, _argument_type)
    node_count = c.count_bytes("decision_tree", "u32", DECISION_TREE_NODE_SIZE)
    c.u8("mode")
    # Nodes are stored flat: a node above the last level points to its children by index, a node on the last level names the object it plays.
    if not c.reading:
        for node in c.node["decision_tree"]:
            c.write_value("u32", node["key"])
            c.write_value("u32", node["audio_node_id"] if "audio_node_id" in node else node["children_index"] | node["children_count"] << 16)
            c.write_value("u16", node["weight"])
            c.write_value("u16", node["probability"])
        return
    raw_nodes = [(c.read_value("u32"), c.read_value("u32"), c.read_value("u16"), c.read_value("u16")) for _ in range(node_count)]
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
    c.node["decision_tree"] = nodes


def _playlist_item(c):
    c.u32("segment_id")
    c.u32("playlist_item_id")
    count = c.count("children", "u32")
    c.s32("rs_type")
    c.s16("loop")
    c.s16("loop_min")
    c.s16("loop_max")
    c.u32("weight")
    c.u16("avoid_repeat_count")
    c.u8("is_using_weight")
    c.u8("is_shuffle")
    c.list("children", count, _playlist_item)


def _playlist_item_count(node: dict) -> int:
    pending = [node["playlist"]]
    total = 0
    while pending:
        item = pending.pop()
        total += 1
        pending.extend(item.get("children", []))
    return total


def _music_random_sequence_container(c):
    c.u32("id")
    c.group("transition_node", _music_transition_node)
    c.total("playlist_item_count", "u32", _playlist_item_count)
    c.group("playlist", _playlist_item)


def _cone(c):
    c.f32("inside_degrees")
    c.f32("outside_degrees")
    c.f32("outside_volume")
    c.f32("low_pass")
    c.f32("high_pass")


def _attenuation_curve(c):
    c.u8("scaling")
    _graph(c, "u16")


def _attenuation(c):
    c.u32("id")
    if c.u8("cone_enabled") & 1:
        c.group("cone", _cone)
    c.values("curve_to_use", ATTENUATION_CURVE_COUNT, "s8")
    count = c.count("curves", "u8")
    c.list("curves", count, _attenuation_curve)
    _rtpcs(c)


def _media_entry(c):
    c.u8("index")
    c.u32("source_id")


def _plugin_property(c):
    c.var("property_id")
    c.u8("rtpc_accumulation")
    c.f32("value")


def _fx_base(c):
    c.u32("id")
    plugin_params(c, c.u32("plugin_id"))
    count = c.count("media", "u8")
    c.list("media", count, _media_entry)
    _rtpcs(c)
    c.group("states", _state_chunk)
    count = c.count("property_values", "u16")
    c.list("property_values", count, _plugin_property)


def _modulator(c):
    c.u32("id")
    _prop_bundle(c, "props", MODULATOR_INT_PROPS, set())
    _ranged_props(c, "ranged_props", MODULATOR_INT_PROPS, set())
    _rtpcs(c)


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


def hirc_object_kind(obj_type: int) -> str:
    return HIRC_OBJECT_LAYOUTS[obj_type][0] if obj_type in HIRC_OBJECT_LAYOUTS else f"type_{obj_type:#04x}"


def _layout_for(obj_type: int, version: int):
    if version not in SUPPORTED_BANK_VERSIONS:
        raise HircLayoutError(f"bank version {version} is not supported")
    if obj_type not in HIRC_OBJECT_LAYOUTS:
        raise HircLayoutError(f"object type {obj_type:#04x} is not supported")
    return HIRC_OBJECT_LAYOUTS[obj_type][1]


def read_hirc_object(obj_type: int, version: int, data: bytes, start: int = 0, end: int = None) -> dict:
    return read_layout(_layout_for(obj_type, version), version, data, start, end)


def write_hirc_object(obj_type: int, version: int, fields: dict) -> bytes:
    return write_layout(_layout_for(obj_type, version), version, fields)


def bank_version(bnk_bytes: bytes) -> int:
    if bnk_bytes[:4] != b"BKHD" or len(bnk_bytes) < 12:
        raise HircLayoutError("not a bank")
    return struct.unpack_from("<I", bnk_bytes, 8)[0]

