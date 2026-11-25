from src.wwise.hirc_fields import HircLayoutError, read_layout, write_layout

NO_PLUGIN_IDS = (0, 0xFFFFFFFF)


def _sine(c):
    c.f32("frequency")
    c.f32("gain")
    c.f32("duration")
    c.u32("channel_mask")


def _silence(c):
    c.f32("duration")
    c.f32("randomized_length_minus")
    c.f32("randomized_length_plus")


def _tone_generator(c):
    c.f32("gain")
    c.f32("start_frequency")
    c.f32("stop_frequency")
    c.f32("start_frequency_random_min")
    c.f32("start_frequency_random_max")
    c.u8("frequency_sweep")
    c.u32("sweep")
    c.f32("stop_frequency_random_min")
    c.f32("stop_frequency_random_max")
    c.u32("generator_type")
    c.u32("generator_mode")
    c.f32("fixed_duration")
    c.f32("attack_duration")
    c.f32("decay_duration")
    c.f32("sustain_duration")
    c.f32("sustain_value")
    c.f32("release_duration")
    c.u32("channel_mask")


def _eq_band(c):
    c.u32("filter_type")
    c.f32("gain")
    c.f32("frequency")
    c.f32("q_factor")
    c.u8("on")


def _parametric_eq(c):
    c.list("bands", 3, _eq_band)
    c.f32("output_level")
    c.u8("process_lfe")


def _delay(c):
    c.f32("delay_time")
    c.f32("feedback")
    c.f32("wet_dry_mix")
    c.f32("output_level")
    c.u8("feedback_enabled")
    c.u8("process_lfe")


def _peak_limiter(c):
    c.f32("threshold")
    c.f32("ratio")
    c.f32("look_ahead")
    c.f32("release")
    c.f32("output_level")
    c.u8("process_lfe")
    c.u8("channel_link")


def _compressor(c):
    # Compressor and Expander share the layout of the SDK's sample effect.
    c.f32("threshold")
    c.f32("ratio")
    c.f32("attack")
    c.f32("release")
    c.f32("output_level")
    c.u8("process_lfe")
    c.u8("channel_link")


def _matrix_reverb(c):
    c.f32("reverb_time")
    c.f32("hf_ratio")
    delay_count = c.u32("delay_count")
    c.f32("dry_level")
    c.f32("wet_level")
    c.f32("pre_delay")
    c.u8("process_lfe")
    if c.u32("delay_lengths_mode") == 1:
        c.values("delay_times", delay_count, "f32")


def _room_verb_rtpc(c):
    for name in ("decay_time", "hf_damping", "diffusion", "stereo_width", "filter1_gain", "filter1_frequency", "filter1_q",
                 "filter2_gain", "filter2_frequency", "filter2_q", "filter3_gain", "filter3_frequency", "filter3_q", "front_level",
                 "rear_level", "center_level", "lfe_level", "dry_level", "er_level", "reverb_level"):
        c.f32(name)


def _room_verb_invariant(c):
    c.u8("enable_early_reflections")
    c.u32("er_pattern")
    c.f32("reverb_delay")
    c.f32("room_size")
    c.f32("er_front_back_delay")
    c.f32("density")
    c.f32("room_shape")
    c.u32("reverb_unit_count")
    c.u8("enable_tone_controls")
    for name in ("filter1_position", "filter1_curve", "filter2_position", "filter2_curve", "filter3_position", "filter3_curve"):
        c.u32(name)
    c.f32("input_center_level")
    c.f32("input_lfe_level")


def _room_verb_tunings(c):
    for name in ("density_delay_min", "density_delay_max", "density_delay_random_percent", "room_shape_min", "room_shape_max",
                 "diffusion_delay_scale_percent", "diffusion_delay_max", "diffusion_delay_random_percent", "dc_filter_cut_frequency",
                 "reverb_unit_input_delay", "reverb_unit_input_delay_random_percent"):
        c.f32(name)


def _room_verb(c):
    c.group("rtpc", _room_verb_rtpc)
    c.group("invariant", _room_verb_invariant)
    c.group("tunings", _room_verb_tunings)


def _lfo_and_phase(c):
    c.f32("lfo_frequency")
    c.u32("lfo_waveform")
    c.f32("lfo_smooth")
    c.f32("lfo_pwm")
    c.f32("phase_offset")
    c.u32("phase_mode")
    c.f32("phase_spread")


def _flanger(c):
    c.f32("delay_time")
    c.f32("dry_level")
    c.f32("feedforward_level")
    c.f32("feedback_level")
    c.f32("modulation_depth")
    _lfo_and_phase(c)
    c.f32("output_level")
    c.f32("wet_dry_mix")
    c.u8("enable_lfo")
    c.u8("process_center")
    c.u8("process_lfe")


def _tremolo(c):
    # The layout of the SDK's sample tremolo.
    c.f32("modulation_depth")
    _lfo_and_phase(c)
    c.f32("output_gain")
    c.u8("process_center")
    c.u8("process_lfe")


def _guitar_distortion_settings(c):
    c.u32("distortion_type")
    c.f32("drive")
    c.f32("tone")
    c.f32("rectification")
    c.f32("output_level")
    c.f32("wet_dry_mix")


def _guitar_distortion(c):
    c.list("pre_eq", 3, _eq_band)
    c.list("post_eq", 3, _eq_band)
    c.group("distortion", _guitar_distortion_settings)


def _convolution_reverb(c):
    c.f32("pre_delay")
    c.f32("front_rear_delay")
    c.f32("stereo_width")
    c.f32("input_center_level")
    c.f32("input_lfe_level")
    c.f32("input_stereo_width")
    c.f32("front_level")
    c.f32("rear_level")
    c.f32("center_level")
    c.f32("lfe_level")
    c.f32("dry_level")
    c.f32("wet_level")
    c.u32("algorithm_type")


def _meter(c):
    c.f32("attack")
    c.f32("release")
    c.f32("min")
    c.f32("max")
    c.f32("hold")
    c.u8("mode")
    c.u8("scope")
    c.u8("apply_downstream_volume")
    c.u32("game_parameter_id")


def _stereo_delay_channel(c):
    c.u32("input_type")
    c.f32("delay_time")
    c.f32("feedback")
    c.f32("cross_feed")


def _filter_settings(c):
    c.f32("gain")
    c.f32("frequency")
    c.f32("q_factor")


def _stereo_delay(c):
    c.list("channels", 2, _stereo_delay_channel)
    c.u32("filter_type")
    c.group("filter", _filter_settings)
    c.f32("dry_level")
    c.f32("wet_level")
    c.f32("front_rear_balance")
    c.u8("enable_feedback")
    c.u8("enable_cross_feed")


def _gain(c):
    c.f32("fullband_gain")
    c.f32("lfe_gain")


def _harmonizer_voice(c):
    c.u8("enable")
    c.f32("pitch_factor")
    c.f32("gain")
    c.u32("filter_type")
    c.group("filter", _filter_settings)


def _harmonizer(c):
    c.list("voices", 2, _harmonizer_voice)
    c.u32("input_type")
    c.f32("dry_level")
    c.f32("wet_level")
    c.u32("window_size")
    c.u8("process_lfe")
    c.u8("sync_dry")


def _synth_one(c):
    c.u8("frequency_mode")
    c.f32("base_frequency")
    c.u8("operation_mode")
    c.f32("output_level")
    c.u8("noise_type")
    c.f32("noise_level")
    c.f32("fm_amount")
    c.u8("over_sampling")
    for oscillator in ("oscillator1", "oscillator2"):
        c.u8(f"{oscillator}_waveform")
        c.u8(f"{oscillator}_invert")
        c.s32(f"{oscillator}_transpose")
        c.f32(f"{oscillator}_level")
        c.f32(f"{oscillator}_pwm")


def _audio_input(c):
    c.f32("gain")


def _time_stretch(c):
    # Random and output gain follow the plugin's parameter order: both are 0 in every bank of the three games, so the data does not tell them apart.
    c.u32("window_size")
    c.f32("time_stretch")
    c.f32("time_stretch_random")
    c.f32("output_gain")


def _pitch_shifter(c):
    c.u32("input_type")
    c.f32("dry_level")
    c.f32("wet_level")
    c.f32("delay_time")
    c.u8("process_lfe")
    c.u8("sync_dry")
    c.f32("pitch")
    c.u32("filter_type")
    c.group("filter", _filter_settings)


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


def plugin_params(c, plugin_id: int):
    if plugin_id in NO_PLUGIN_IDS:
        return
    layout = PLUGIN_LAYOUTS.get(plugin_id, (None, None))[1]
    if c.reading:
        size = c.read_value("u32")
        if layout is None or size == 0:
            c.raw("plugin_params", size)
            return
        if c.offset + size > c.end:
            raise HircLayoutError(f"plugin block of {size} bytes runs past the object")
        # A known layout is read inside its block; a block it does not fill exactly stays hex, so nothing is lost or guessed.
        try:
            c.node["plugin_params"] = read_layout(layout, c.version, c.data, c.offset, c.offset + size)
            c.offset += size
        except HircLayoutError:
            c.raw("plugin_params", size)
        return
    if isinstance(c.node["plugin_params"], str):
        value = c.node["plugin_params"]
        c.write_value("u32", len(value) // 2)
        c.output += bytes.fromhex(value)
        return
    block = write_layout(layout, c.version, c.node["plugin_params"])
    c.write_value("u32", len(block))
    c.output += block
