from src.wwise.hirc_codec import HircLayoutError, read_layout, write_layout

NO_PLUGIN_IDS = (0, 0xFFFFFFFF)


def _sine(codec):
    codec.f32("frequency")
    codec.f32("gain")
    codec.f32("duration")
    codec.u32("channel_mask")


def _silence(codec):
    codec.f32("duration")
    codec.f32("randomized_length_minus")
    codec.f32("randomized_length_plus")


def _tone_generator(codec):
    codec.f32("gain")
    codec.f32("start_frequency")
    codec.f32("stop_frequency")
    codec.f32("start_frequency_random_min")
    codec.f32("start_frequency_random_max")
    codec.u8("frequency_sweep")
    codec.u32("sweep")
    codec.f32("stop_frequency_random_min")
    codec.f32("stop_frequency_random_max")
    codec.u32("generator_type")
    codec.u32("generator_mode")
    codec.f32("fixed_duration")
    codec.f32("attack_duration")
    codec.f32("decay_duration")
    codec.f32("sustain_duration")
    codec.f32("sustain_value")
    codec.f32("release_duration")
    codec.u32("channel_mask")


def _eq_band(codec):
    codec.u32("filter_type")
    codec.f32("gain")
    codec.f32("frequency")
    codec.f32("q_factor")
    codec.u8("on")


def _parametric_eq(codec):
    codec.list("bands", 3, _eq_band)
    codec.f32("output_level")
    codec.u8("process_lfe")


def _delay(codec):
    codec.f32("delay_time")
    codec.f32("feedback")
    codec.f32("wet_dry_mix")
    codec.f32("output_level")
    codec.u8("feedback_enabled")
    codec.u8("process_lfe")


def _peak_limiter(codec):
    codec.f32("threshold")
    codec.f32("ratio")
    codec.f32("look_ahead")
    codec.f32("release")
    codec.f32("output_level")
    codec.u8("process_lfe")
    codec.u8("channel_link")


def _compressor(codec):
    # Compressor and Expander share the layout of the SDK's sample effect.
    codec.f32("threshold")
    codec.f32("ratio")
    codec.f32("attack")
    codec.f32("release")
    codec.f32("output_level")
    codec.u8("process_lfe")
    codec.u8("channel_link")


def _matrix_reverb(codec):
    codec.f32("reverb_time")
    codec.f32("hf_ratio")
    delay_count = codec.u32("delay_count")
    codec.f32("dry_level")
    codec.f32("wet_level")
    codec.f32("pre_delay")
    codec.u8("process_lfe")
    if codec.u32("delay_lengths_mode") == 1:
        codec.values("delay_times", delay_count, "f32")


def _room_verb_rtpc(codec):
    for name in ("decay_time", "hf_damping", "diffusion", "stereo_width", "filter1_gain", "filter1_frequency", "filter1_q",
                 "filter2_gain", "filter2_frequency", "filter2_q", "filter3_gain", "filter3_frequency", "filter3_q", "front_level",
                 "rear_level", "center_level", "lfe_level", "dry_level", "er_level", "reverb_level"):
        codec.f32(name)


def _room_verb_invariant(codec):
    codec.u8("enable_early_reflections")
    codec.u32("er_pattern")
    codec.f32("reverb_delay")
    codec.f32("room_size")
    codec.f32("er_front_back_delay")
    codec.f32("density")
    codec.f32("room_shape")
    codec.u32("reverb_unit_count")
    codec.u8("enable_tone_controls")
    for name in ("filter1_position", "filter1_curve", "filter2_position", "filter2_curve", "filter3_position", "filter3_curve"):
        codec.u32(name)
    codec.f32("input_center_level")
    codec.f32("input_lfe_level")


def _room_verb_tunings(codec):
    for name in ("density_delay_min", "density_delay_max", "density_delay_random_percent", "room_shape_min", "room_shape_max",
                 "diffusion_delay_scale_percent", "diffusion_delay_max", "diffusion_delay_random_percent", "dc_filter_cut_frequency",
                 "reverb_unit_input_delay", "reverb_unit_input_delay_random_percent"):
        codec.f32(name)


def _room_verb(codec):
    codec.group("rtpc", _room_verb_rtpc)
    codec.group("invariant", _room_verb_invariant)
    codec.group("tunings", _room_verb_tunings)


def _lfo_and_phase(codec):
    codec.f32("lfo_frequency")
    codec.u32("lfo_waveform")
    codec.f32("lfo_smooth")
    codec.f32("lfo_pwm")
    codec.f32("phase_offset")
    codec.u32("phase_mode")
    codec.f32("phase_spread")


def _flanger(codec):
    codec.f32("delay_time")
    codec.f32("dry_level")
    codec.f32("feedforward_level")
    codec.f32("feedback_level")
    codec.f32("modulation_depth")
    _lfo_and_phase(codec)
    codec.f32("output_level")
    codec.f32("wet_dry_mix")
    codec.u8("enable_lfo")
    codec.u8("process_center")
    codec.u8("process_lfe")


def _tremolo(codec):
    # The layout of the SDK's sample tremolo.
    codec.f32("modulation_depth")
    _lfo_and_phase(codec)
    codec.f32("output_gain")
    codec.u8("process_center")
    codec.u8("process_lfe")


def _guitar_distortion_settings(codec):
    codec.u32("distortion_type")
    codec.f32("drive")
    codec.f32("tone")
    codec.f32("rectification")
    codec.f32("output_level")
    codec.f32("wet_dry_mix")


def _guitar_distortion(codec):
    codec.list("pre_eq", 3, _eq_band)
    codec.list("post_eq", 3, _eq_band)
    codec.group("distortion", _guitar_distortion_settings)


def _convolution_reverb(codec):
    codec.f32("pre_delay")
    codec.f32("front_rear_delay")
    codec.f32("stereo_width")
    codec.f32("input_center_level")
    codec.f32("input_lfe_level")
    codec.f32("input_stereo_width")
    codec.f32("front_level")
    codec.f32("rear_level")
    codec.f32("center_level")
    codec.f32("lfe_level")
    codec.f32("dry_level")
    codec.f32("wet_level")
    codec.u32("algorithm_type")


def _meter(codec):
    codec.f32("attack")
    codec.f32("release")
    codec.f32("min")
    codec.f32("max")
    codec.f32("hold")
    codec.u8("mode")
    codec.u8("scope")
    codec.u8("apply_downstream_volume")
    codec.u32("game_parameter_id")


def _stereo_delay_channel(codec):
    codec.u32("input_type")
    codec.f32("delay_time")
    codec.f32("feedback")
    codec.f32("cross_feed")


def _filter_settings(codec):
    codec.f32("gain")
    codec.f32("frequency")
    codec.f32("q_factor")


def _stereo_delay(codec):
    codec.list("channels", 2, _stereo_delay_channel)
    codec.u32("filter_type")
    codec.group("filter", _filter_settings)
    codec.f32("dry_level")
    codec.f32("wet_level")
    codec.f32("front_rear_balance")
    codec.u8("enable_feedback")
    codec.u8("enable_cross_feed")


def _gain(codec):
    codec.f32("fullband_gain")
    codec.f32("lfe_gain")


def _harmonizer_voice(codec):
    codec.u8("enable")
    codec.f32("pitch_factor")
    codec.f32("gain")
    codec.u32("filter_type")
    codec.group("filter", _filter_settings)


def _harmonizer(codec):
    codec.list("voices", 2, _harmonizer_voice)
    codec.u32("input_type")
    codec.f32("dry_level")
    codec.f32("wet_level")
    codec.u32("window_size")
    codec.u8("process_lfe")
    codec.u8("sync_dry")


def _synth_one(codec):
    codec.u8("frequency_mode")
    codec.f32("base_frequency")
    codec.u8("operation_mode")
    codec.f32("output_level")
    codec.u8("noise_type")
    codec.f32("noise_level")
    codec.f32("fm_amount")
    codec.u8("over_sampling")
    for oscillator in ("oscillator1", "oscillator2"):
        codec.u8(f"{oscillator}_waveform")
        codec.u8(f"{oscillator}_invert")
        codec.s32(f"{oscillator}_transpose")
        codec.f32(f"{oscillator}_level")
        codec.f32(f"{oscillator}_pwm")


def _audio_input(codec):
    codec.f32("gain")


def _time_stretch(codec):
    # Random and output gain follow the plugin's parameter order: both are 0 in every bank of the three games, so the data does not tell them apart.
    codec.u32("window_size")
    codec.f32("time_stretch")
    codec.f32("time_stretch_random")
    codec.f32("output_gain")


def _pitch_shifter(codec):
    codec.u32("input_type")
    codec.f32("dry_level")
    codec.f32("wet_level")
    codec.f32("delay_time")
    codec.u8("process_lfe")
    codec.u8("sync_dry")
    codec.f32("pitch")
    codec.u32("filter_type")
    codec.group("filter", _filter_settings)


PLUGIN_LAYOUTS = {
    0x00640002: ("Wwise Sine", _sine),
    0x00650002: ("Wwise Silence", _silence),
    0x00660002: ("Wwise Tone Generator", _tone_generator),
    0x00690003: ("Wwise Parametric EQ", _parametric_eq),
    0x006A0003: ("Wwise Delay", _delay),
    0x006C0003: ("Wwise Compressor", _compressor),
    0x006D0003: ("Wwise Expander", _compressor),
    0x006E0003: ("Wwise Peak Limiter", _peak_limiter),
    0x00730003: ("Wwise Matrix Reverb", _matrix_reverb),
    0x00760003: ("Wwise RoomVerb", _room_verb),
    0x007D0003: ("Wwise Flanger", _flanger),
    0x007E0003: ("Wwise Guitar Distortion", _guitar_distortion),
    0x007F0003: ("Wwise Convolution Reverb", _convolution_reverb),
    0x00810003: ("Wwise Meter", _meter),
    0x00820003: ("Wwise Time Stretch", _time_stretch),
    0x00830003: ("Wwise Tremolo", _tremolo),
    0x00870003: ("Wwise Stereo Delay", _stereo_delay),
    0x00880003: ("Wwise Pitch Shifter", _pitch_shifter),
    0x008A0003: ("Wwise Harmonizer", _harmonizer),
    0x008B0003: ("Wwise Gain", _gain),
    0x00940002: ("Wwise Synth One", _synth_one),
    0x00C80002: ("Wwise Audio Input", _audio_input),
}


def plugin_name(plugin_id: int) -> str:
    return PLUGIN_LAYOUTS[plugin_id][0] if plugin_id in PLUGIN_LAYOUTS else f"plugin {plugin_id:#010x}"


def plugin_params(codec, plugin_id: int):
    if plugin_id in NO_PLUGIN_IDS:
        return
    layout = PLUGIN_LAYOUTS.get(plugin_id, (None, None))[1]
    if codec.reading:
        size = codec.read_value("u32")
        if layout is None or size == 0:
            codec.raw("plugin_params", size)
            return
        if codec.offset + size > codec.end:
            raise HircLayoutError(f"plugin block of {size} bytes runs past the object")
        # A known layout is read inside its block; a block it does not fill exactly stays hex, so nothing is lost or guessed.
        try:
            codec.node["plugin_params"] = read_layout(layout, codec.version, codec.data, codec.offset, codec.offset + size)
            codec.offset += size
        except HircLayoutError:
            codec.raw("plugin_params", size)
        return
    if isinstance(codec.node["plugin_params"], str):
        value = codec.node["plugin_params"]
        codec.write_value("u32", len(value) // 2)
        codec.output += bytes.fromhex(value)
        return
    block = write_layout(layout, codec.version, codec.node["plugin_params"])
    codec.write_value("u32", len(block))
    codec.output += block
