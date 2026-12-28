# Every field and table names its target, "<kind>|<bank key>|<object id>|<detail>", and the bridge sends it back with the new value.

import re

from src.gui.bridges.hirc_editor_model import clamp, curve_names, curve_volume_db, exit_at_names, round_half_up, number_text
from src.gui.bridges.hirc_switch_model import GROUP_TYPE_STATE
from src.system.localization import localized, translatable
from src.wwise.hirc_music_bnk import VOLUME_AUTOMATION
from src.wwise.hirc_node_props import field_value, props_holder
from src.wwise.hirc_objects import (
    CURVE_SCALING_DB,
    HIRC_TYPE_MUSIC_RANSEQ,
    HIRC_TYPE_MUSIC_SEGMENT,
    HIRC_TYPE_MUSIC_SWITCH,
    HIRC_TYPE_MUSIC_TRACK,
    NODE_ID_PROPS,
    NODE_INT_PROPS,
    NODE_PROP_NAMES,
    TRACK_TYPE_SWITCH,
    VOLUME_PROP_ID,
)
from src.wwise.hirc_plugins import plugin_name

MUSIC_KINDS = {HIRC_TYPE_MUSIC_SEGMENT: "segment", HIRC_TYPE_MUSIC_TRACK: "track", HIRC_TYPE_MUSIC_SWITCH: "switch", HIRC_TYPE_MUSIC_RANSEQ: "playlist"}
NODE_PATHS = {HIRC_TYPE_MUSIC_SEGMENT: "music_node.node_base", HIRC_TYPE_MUSIC_TRACK: "node_base",
              HIRC_TYPE_MUSIC_SWITCH: "transition_node.music_node.node_base", HIRC_TYPE_MUSIC_RANSEQ: "transition_node.music_node.node_base"}
MUSIC_NODE_PATHS = {HIRC_TYPE_MUSIC_SEGMENT: "music_node", HIRC_TYPE_MUSIC_SWITCH: "transition_node.music_node",
                    HIRC_TYPE_MUSIC_RANSEQ: "transition_node.music_node"}
MAIN_PROPS = (0x00, 0x03, 0x04, 0x06, 0x07)
ADDABLE_PROPS = (0x18, 0x1A, 0x19, 0x17, 0x13, 0x14, 0x15, 0x16, 0x05)
# Wwise adds these properties along the hierarchy; the others take the value nearest to the object.
ADDITIVE_PROPS = {0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x41,
                  0x42, 0x43, 0x44, 0x45, 0x48}
DB_PROPS = {0x00, 0x01, 0x05, 0x06, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x48}
PROP_RANGES = {0x00: (-200.0, 200.0), 0x03: (0.0, 100.0), 0x04: (0.0, 100.0), 0x05: (-200.0, 200.0), 0x06: (-96.0, 96.0), 0x07: (0.0, 100.0),
               0x13: (-200.0, 200.0), 0x14: (-200.0, 200.0), 0x15: (-200.0, 200.0), 0x16: (-200.0, 200.0), 0x17: (-200.0, 200.0),
               0x18: (-200.0, 200.0), 0x19: (0.0, 100.0), 0x1A: (0.0, 100.0)}
AUTOMATION_TYPES = (0, 1, 2)
BYPASS_ALL_BIT = 4
MAX_SELECT_OPTIONS = 2000
MAX_STARTED_BY = 30
# What a game parameter or a state drives, by the parameter ids of banks 135; banks 134 number the last ones differently.
RTPC_PARAMETERS = {
    0x00: translatable("Volume"), 0x01: translatable("LFE"), 0x02: translatable("Pitch"), 0x03: translatable("Low-pass filter"),
    0x04: translatable("High-pass filter"), 0x05: translatable("Bus volume"), 0x06: translatable("Initial delay"), 0x07: translatable("Make-up gain"),
    0x0B: translatable("MIDI transposition"), 0x0C: translatable("MIDI velocity offset"), 0x0D: translatable("Playback speed"),
    0x0E: translatable("Mute ratio"), 0x0F: translatable("Play mechanism special transitions"), 0x10: translatable("Playback limit"),
    0x11: translatable("Priority"), 0x12: translatable("2D pan left-right"), 0x13: translatable("2D pan front-back"), 0x14: translatable("3D pan X"),
    0x15: translatable("3D pan Y"), 0x16: translatable("3D pan Z"), 0x17: translatable("3D spatialization blend"), 0x18: translatable("Center %"),
    0x19: translatable("Cone attenuation on"), 0x1A: translatable("Cone attenuation"), 0x1B: translatable("Cone low-pass filter"),
    0x1C: translatable("Cone high-pass filter"), 0x1D: translatable("Bypass effect 1"), 0x1E: translatable("Bypass effect 2"),
    0x1F: translatable("Bypass effect 3"), 0x20: translatable("Bypass effect 4"), 0x21: translatable("Bypass all effects"),
    0x22: translatable("HDR threshold"), 0x23: translatable("HDR release time"), 0x24: translatable("HDR ratio"), 0x25: translatable("HDR active range"),
    0x26: translatable("Game-defined aux send volume"), 0x27: translatable("User aux send 1 volume"), 0x28: translatable("User aux send 2 volume"),
    0x29: translatable("User aux send 3 volume"), 0x2A: translatable("User aux send 4 volume"), 0x2B: translatable("Output bus volume"),
    0x2C: translatable("Output bus high-pass filter"), 0x2D: translatable("Output bus low-pass filter"), 0x2E: translatable("Attenuation on"),
    0x2F: translatable("Reflections volume"), 0x30: translatable("User aux send 1 low-pass filter"),
    0x31: translatable("User aux send 2 low-pass filter"), 0x32: translatable("User aux send 3 low-pass filter"),
    0x33: translatable("User aux send 4 low-pass filter"), 0x34: translatable("User aux send 1 high-pass filter"),
    0x35: translatable("User aux send 2 high-pass filter"), 0x36: translatable("User aux send 3 high-pass filter"),
    0x37: translatable("User aux send 4 high-pass filter"), 0x38: translatable("Game-defined aux send low-pass filter"),
    0x39: translatable("Game-defined aux send high-pass filter"), 0x3A: translatable("2D pan up-down"), 0x3B: translatable("Bypass all metadata"),
}
RTPC_PARAMETERS_134 = dict(RTPC_PARAMETERS)
RTPC_PARAMETERS_134.update({
    0x2F: translatable("User aux send 1 low-pass filter"), 0x30: translatable("User aux send 2 low-pass filter"),
    0x31: translatable("User aux send 3 low-pass filter"), 0x32: translatable("User aux send 4 low-pass filter"),
    0x33: translatable("User aux send 1 high-pass filter"), 0x34: translatable("User aux send 2 high-pass filter"),
    0x35: translatable("User aux send 3 high-pass filter"), 0x36: translatable("User aux send 4 high-pass filter"),
    0x37: translatable("Game-defined aux send low-pass filter"), 0x38: translatable("Game-defined aux send high-pass filter")})
RTPC_VOLUMES = {0x00, 0x01, 0x05, 0x07, 0x26, 0x27, 0x28, 0x29, 0x2A, 0x2B, 0x2F}
RTPC_VOLUMES_134 = RTPC_VOLUMES - {0x2F}
ACTION_KINDS = {0x01: translatable("Stop"), 0x02: translatable("Pause"), 0x03: translatable("Resume"), 0x04: translatable("Play"),
                0x05: translatable("Play and continue"), 0x06: translatable("Mute"), 0x07: translatable("Unmute"), 0x12: translatable("Set state"),
                0x19: translatable("Set switch"), 0x1D: translatable("Trigger"), 0x1E: translatable("Seek"), 0x21: translatable("Play event"),
                0x22: translatable("Reset playlist")}
# Wwise names a bus by the FNV hash of its name, so the default master bus has the same id in every project.
KNOWN_BUS_NAMES = {3803692087: "Master Audio Bus"}


def path_label(path: str) -> str:
    if path.startswith("plugin_params."):
        return localized("Effect parameter %1", path.split(".", 1)[1])
    labels = {
        "meter.tempo": localized("Tempo"), "meter_override": localized("Own tempo"), "meter.time_signature_beat_count": localized("Beats per bar"),
        "meter.time_signature_beat_value": localized("Beat value"), "meter.grid_period": localized("Grid period"), "meter.grid_offset": localized("Grid offset"),
        "stingers": localized("Stingers"), "look_ahead_time": localized("Look-ahead"), "override_bus_id": localized("Output bus"),
        "aux.aux_ids": localized("User aux buses"), "aux.bits.override_game_aux_sends": localized("Own game-defined aux sends"),
        "aux.bits.use_game_aux_sends": localized("Use game-defined aux sends"), "aux.bits.override_user_aux_sends": localized("Own user-defined aux sends"),
        "aux.reflections_aux_bus_id": localized("Reflections aux bus"), "fx.override_parent": localized("Own effects"), "fx.bypass_bits": localized("Effect bypass"),
        "switch_params.group_type": localized("Chosen by"), "switch_params.group_id": localized("Group"), "switch_params.default_switch": localized("Default value"),
        "switch_params.switch_associations": localized("Values of the subtracks"), "transition_params.source_fade.time": localized("Fade-out"),
        "transition_params.source_fade.curve": localized("Fade-out curve"), "transition_params.source_fade.offset": localized("Fade-out offset"),
        "transition_params.sync_type": localized("Change at"), "transition_params.cue_filter_hash": localized("Cue filter"),
        "transition_params.destination_fade.time": localized("Fade-in"), "transition_params.destination_fade.curve": localized("Fade-in curve"),
        "transition_params.destination_fade.offset": localized("Fade-in offset"), "advanced.max_instances": localized("Playback limit"),
        "advanced.bits.kill_newest": localized("Past the limit, stop the"), "advanced.bits.ignore_parent_max_instances": localized("Ignore the parent's limit"),
        "advanced.bits.virtual_voices_override_parent": localized("Own virtual voice setting"), "advanced.below_threshold_behavior": localized("When too quiet"),
        "advanced.virtual_queue_behavior": localized("When it comes back"), "priority_bits.priority_override_parent": localized("Own priority"),
        "points": localized("Curve points"), "param_id": localized("Driven property"),
    }
    suffix = max((suffix for suffix in labels if path == suffix or path.endswith("." + suffix)), key=len, default=None)
    return labels[suffix] if suffix else path.rpartition(".")[2]


def option_list(names: list) -> list:
    return [{"text": name, "value": index} for index, name in enumerate(names)]


def parameter_name(version: int, parameter_id: int) -> str:
    names = RTPC_PARAMETERS_134 if version <= 134 else RTPC_PARAMETERS
    return localized(names[parameter_id]) if parameter_id in names else localized("parameter %1", parameter_id)


def prop_label(prop_id: int) -> str:
    labels = {0x00: localized("Volume"), 0x01: localized("LFE"), 0x02: localized("Pitch"), 0x03: localized("Low-pass filter"),
              0x04: localized("High-pass filter"), 0x05: localized("Bus volume"), 0x06: localized("Make-up gain"), 0x07: localized("Priority"),
              0x08: localized("Priority offset at max distance"), 0x17: localized("Game-defined aux send volume"),
              0x18: localized("Output bus volume"), 0x19: localized("Output bus high-pass filter"), 0x1A: localized("Output bus low-pass filter"),
              0x46: localized("Attenuation")}
    if 0x13 <= prop_id <= 0x16:
        return localized("User aux send %1 volume", prop_id - 0x12)
    return labels.get(prop_id) or NODE_PROP_NAMES.get(prop_id, localized("property %1", prop_id))


def prop_typed(prop_id: int, value: float):
    low, high = PROP_RANGES.get(prop_id, (None, None))
    if low is not None:
        value = clamp(value, low, high)
    return round_half_up(value) if prop_id in NODE_INT_PROPS or prop_id in NODE_ID_PROPS else float(value)


def action_label(action_type: int) -> str:
    kind = ACTION_KINDS.get(action_type >> 8)
    return localized(kind) if kind else localized("Action %1", f"0x{action_type:04X}")


def field(label: str, kind: str, target: str, value, game=None, unit: str = "", note: str = "", options=None, clear: bool = False) -> dict:
    shown = number_text(value) if kind in ("number", "text") else value
    edited = game is not None and value != game
    was = ""
    if edited:
        if kind == "check":
            was = localized("game: %1", localized("on") if game else localized("off"))
        elif kind == "select":
            was = localized("game: %1", next((option["text"] for option in options or [] if option["value"] == game), number_text(game)))
        else:
            was = localized("game: %1", number_text(game))
    return {"label": label, "kind": kind, "target": target, "value": shown, "unit": unit, "note": note, "options": options or [],
            "edited": edited, "was": was, "clear": clear}


def info(label: str, value: str, note: str = "") -> dict:
    return {"label": label, "kind": "value", "target": "", "value": value, "unit": "", "note": note, "options": [], "edited": False, "was": "",
            "clear": False}


def column(key: str, label: str, kind: str, options=None, width: int = 0) -> dict:
    return {"key": key, "label": label, "kind": kind, "options": options or [], "width": width}


def table(title: str, target: str, columns: list, rows: list, add: str = "", remove: bool = True, move: bool = False) -> dict:
    return {"title": title, "target": target, "columns": columns, "rows": rows, "add": add, "remove": remove, "move": move}


def card(key: str, title: str, note: str = "", fields=None, tables=None, charts=None) -> dict:
    return {"key": key, "title": title, "note": note, "fields": fields or [], "tables": tables or [], "charts": charts or []}


def chart(name: str, unit: str, points: list, x_label: str) -> dict:
    return {"name": name, "unit": unit, "points": points, "x_label": x_label}


class CardContext:
    def __init__(self, objects, bnk, object_id: int, labeler):
        self.objects = objects
        self.draft = bnk
        self.key = bnk.key
        self.object_id = object_id
        self.labeler = labeler
        self.object_bnk = objects.object_bnk(bnk.key)
        self.version = self.object_bnk.version
        self.object_type = self.object_bnk.type_of(object_id)
        self.kind = MUSIC_KINDS.get(self.object_type, "")
        self.game = self.object_bnk.fields(object_id)
        self.current = objects.current_fields(bnk, object_id)
        self.chain = [(object_id, self.current)]
        parent_id = props_holder(self.current)["direct_parent_id"] if self.current else 0
        while parent_id and self.object_bnk.type_of(parent_id) in MUSIC_KINDS and parent_id not in [node_id for node_id, _ in self.chain]:
            parent_fields = objects.current_fields(bnk, parent_id)
            if parent_fields is None:
                break
            self.chain.append((parent_id, parent_fields))
            parent_id = props_holder(parent_fields)["direct_parent_id"]

    def node_path(self, object_id: int = None) -> str:
        return NODE_PATHS[self.object_bnk.type_of(self.object_id if object_id is None else object_id)]

    def target(self, kind: str, *parts, object_id: int = None) -> str:
        return "|".join([kind, self.key, str(self.object_id if object_id is None else object_id)] + [str(part) for part in parts])

    def value_at(self, fields, path: str):
        try:
            return field_value(fields, path)
        except (KeyError, IndexError, TypeError, ValueError):
            return None

    def path_field(self, label: str, kind: str, path: str, object_id: int = None, unit: str = "", note: str = "", options=None) -> dict:
        object_id = self.object_id if object_id is None else object_id
        fields = dict(self.chain).get(object_id, self.current)
        value, game = self.value_at(fields, path), self.objects.game_value(self.key, object_id, path)
        if kind == "check":
            value, game = bool(value), None if game is None else bool(game)
        return field(label, kind, self.target("path", path, object_id=object_id), value, game, unit, note, options)

    def origin(self, node_id: int) -> str:
        # A no-break space keeps an object's kind with its id, like "Switch 22816039", when the note wraps.
        if node_id == self.object_id:
            return ""
        return localized("from %1", re.sub(r" (?=\d+$)", " ", self.labeler(node_id)))

    def setter(self, overrides) -> tuple:
        # Wwise takes a part from the nearest node that overrides its parent, or from the top of what the bank holds when none does.
        for node_id, fields in self.chain:
            if overrides(props_holder(fields)):
                return node_id, fields
        return self.chain[-1]


def properties_card(context: CardContext) -> dict:
    values_by_prop = {prop_id: [] for prop_id in MAIN_PROPS}
    for node_id, fields in context.chain:
        for prop in props_holder(fields)["props"]:
            values_by_prop.setdefault(prop["id"], []).append((node_id, prop["value"]))
    game_values = {prop["id"]: prop["value"] for prop in props_holder(context.game)["props"]}
    # A property the game sets here stays listed once taken off, so it shows as edited and can go back.
    for prop_id in game_values:
        values_by_prop.setdefault(prop_id, [])
    fields = []
    for prop_id in sorted(values_by_prop, key=lambda prop_id: (prop_id not in MAIN_PROPS, prop_id)):
        values = values_by_prop[prop_id]
        own = next((value for node_id, value in values if node_id == context.object_id), None)
        numeric = all(isinstance(value, (int, float)) and not isinstance(value, bool) for _, value in values)
        if prop_id in ADDITIVE_PROPS and numeric:
            effective = sum(value for _, value in values)
        elif values:
            effective = values[0][1]
        else:
            effective = None
        inherited = [localized("%1 %2", number_text(value), context.origin(node_id)) for node_id, value in values if node_id != context.object_id]
        note = ""
        if inherited:
            note = localized("%1 · in the end %2", ", ".join(inherited), number_text(effective))
        if context.kind == "track" and prop_id == VOLUME_PROP_ID:
            target = context.target("trkvol")
        else:
            target = context.target("prop", prop_id)
        entry = field(prop_label(prop_id), "number", target, own, None, "dB" if prop_id in DB_PROPS else "", note, clear=own is not None)
        if own != game_values.get(prop_id):
            entry["edited"] = True
            if prop_id in game_values:
                entry["was"] = localized("game: %1", number_text(game_values[prop_id]))
            else:
                entry["was"] = localized("game: not set")
        fields.append(entry)
    addable = [{"text": prop_label(prop_id), "value": prop_id} for prop_id in ADDABLE_PROPS if prop_id not in values_by_prop]
    if addable:
        fields.append(field(localized("Add a property"), "select", context.target("addprop"), -1, None,
                            options=[{"text": localized("Choose…"), "value": -1}] + addable))
    return card("properties", localized("Properties"), localized("Volumes and filters add up along the music hierarchy; an empty field leaves the "
                                                                 "property to the containers above and Wwise's default."), fields)


def tempo_card(context: CardContext) -> dict:
    path = MUSIC_NODE_PATHS[context.object_type]
    fields = [
        context.path_field(localized("Own tempo"), "check", f"{path}.meter_override"),
        context.path_field(localized("Tempo (BPM)"), "number", f"{path}.meter.tempo"),
        context.path_field(localized("Beats per bar"), "number", f"{path}.meter.time_signature_beat_count"),
        context.path_field(localized("Beat value"), "select", f"{path}.meter.time_signature_beat_value",
                       options=[{"text": str(value), "value": value} for value in (1, 2, 4, 8, 16, 32)]),
        context.path_field(localized("Grid period (ms)"), "number", f"{path}.meter.grid_period"),
        context.path_field(localized("Grid offset (ms)"), "number", f"{path}.meter.grid_offset"),
    ]
    return card("tempo", localized("Tempo"), localized("A segment without its own tempo takes the one of the nearest container above it that has one; "
                                                       "changing a value turns Own tempo on."), fields)


def stingers_card(context: CardContext) -> dict:
    path = f"{MUSIC_NODE_PATHS[context.object_type]}.stingers"
    stingers = context.value_at(context.current, path) or []
    game = context.objects.game_value(context.key, context.object_id, path) or []
    segments = context.draft.cur["segments"]
    segment_options = None
    if len(segments) <= MAX_SELECT_OPTIONS:
        segment_options = [{"text": localized("nothing"), "value": 0}]
        segment_options += [{"text": f"{context.draft.seg_label(segment_id)} · {segment_id}", "value": segment_id} for segment_id in segments]
        played_ids = dict.fromkeys(stinger["segment_id"] for stinger in game + stingers)
        segment_options += [{"text": context.draft.seg_label(segment_id), "value": segment_id} for segment_id in played_ids if segment_id and segment_id not in segments]
    columns = [column("trigger_id", localized("Trigger"), "number"),
               column("segment_id", localized("Plays"), "select" if segment_options else "number", segment_options or [], 220),
               column("sync_play_at", localized("Starts at"), "select", option_list(exit_at_names())),
               column("cue_filter_hash", localized("Cue filter"), "number"),
               column("dont_repeat_time", localized("Not again for (ms)"), "number"),
               column("segment_look_ahead_count", localized("Look-ahead"), "number")]
    rows = [{"cells": {name: stinger[name] if name in ("segment_id", "sync_play_at") else number_text(stinger[name]) for name in stinger},
             "edited": index >= len(game) or stinger != game[index]} for index, stinger in enumerate(stingers)]
    return card("stingers", localized("Stingers"), localized("A stinger plays a short segment over the music when the game posts its trigger, at the "
                                                             "next point of the kind chosen."),
                tables=[table("", context.target("list", path), columns, rows, add=localized("Add a stinger"))])


def switch_track_card(context: CardContext) -> dict:
    fields = [
        context.path_field(localized("Chosen by"), "select", "switch_params.group_type",
                       options=[{"text": localized("Switch group"), "value": 0}, {"text": localized("State group"), "value": GROUP_TYPE_STATE}]),
        context.path_field(localized("Group"), "number", "switch_params.group_id"),
        context.path_field(localized("Default value"), "number", "switch_params.default_switch"),
        context.path_field(localized("Fade-out (ms)"), "number", "transition_params.source_fade.time"),
        context.path_field(localized("Fade-out curve"), "select", "transition_params.source_fade.curve", options=option_list(curve_names())),
        context.path_field(localized("Fade-out offset (ms)"), "number", "transition_params.source_fade.offset"),
        context.path_field(localized("Change at"), "select", "transition_params.sync_type", options=option_list(exit_at_names())),
        context.path_field(localized("Cue filter"), "number", "transition_params.cue_filter_hash"),
        context.path_field(localized("Fade-in (ms)"), "number", "transition_params.destination_fade.time"),
        context.path_field(localized("Fade-in curve"), "select", "transition_params.destination_fade.curve", options=option_list(curve_names())),
        context.path_field(localized("Fade-in offset (ms)"), "number", "transition_params.destination_fade.offset"),
    ]
    values = context.value_at(context.current, "switch_params.switch_associations") or []
    game = context.objects.game_value(context.key, context.object_id, "switch_params.switch_associations") or []
    rows = [{"cells": {"subtrack": localized("Subtrack %1", index + 1), "value": number_text(value)}, "edited": index >= len(game) or value != game[index]}
            for index, value in enumerate(values)]
    associations = table(localized("Value that plays each subtrack"), context.target("values", "switch_params.switch_associations"),
                         [column("subtrack", localized("Subtrack"), "value", width=110), column("value", localized("Value"), "number")], rows,
                         add=localized("Add a value"))
    return card("switch_track", localized("Switch track"), localized("The value of the group picks which subtrack plays; a change cross-fades with the "
                                                                     "times below, at the point chosen."), fields, [associations])


def streaming_card(context: CardContext) -> dict:
    return card("streaming", localized("Streaming"), localized("How long before a streamed clip plays the game starts reading it."),
                [context.path_field(localized("Look-ahead (ms)"), "number", "look_ahead_time")])


def automation_card(context: CardContext) -> dict:
    track = context.draft.track(context.object_id)
    original = context.draft.orig["tracks"].get(context.object_id) or {"clips": []}
    if not track or not track["clips"]:
        return None
    names = {0: localized("Volume (dB)"), 1: localized("Low-pass filter"), 2: localized("High-pass filter")}
    columns = [column("from", localized("Time (s)"), "number"), column("to", localized("Value"), "number"),
               column("interpolation", localized("Curve to the next point"), "select", option_list(curve_names()))]
    tables, charts, fields = [], [], []
    for clip_index, clip in enumerate(track["clips"]):
        old_clip = original["clips"][clip_index] if clip_index < len(original["clips"]) else {"automations": []}
        old_by_type = {entry["type"]: entry["points"] for entry in old_clip.get("automations", [])}
        present = set()
        for entry in clip.get("automations", []):
            if entry["type"] not in AUTOMATION_TYPES:
                continue
            present.add(entry["type"])
            old_points = old_by_type.get(entry["type"], [])
            shown_values = [curve_volume_db(point[1]) if entry["type"] == VOLUME_AUTOMATION else point[1] for point in entry["points"]]
            rows = [{"cells": {"from": number_text(point[0]), "to": number_text(shown_value), "interpolation": point[2]},
                     "edited": index >= len(old_points) or list(point) != list(old_points[index])}
                    for index, (point, shown_value) in enumerate(zip(entry["points"], shown_values))]
            title = localized("Clip %1 · %2", clip_index + 1, names[entry["type"]])
            tables.append(table(title, f"auto|{context.key}|{context.object_id}|{clip_index}|{entry['type']}", columns, rows, add=localized("Add a point")))
            charts.append(chart(title, "dB" if entry["type"] == VOLUME_AUTOMATION else "",
                                [{"x": point[0], "y": point[1], "value": shown_value} for point, shown_value in zip(entry["points"], shown_values)], localized("seconds")))
        missing = [{"text": names[automation_type], "value": automation_type} for automation_type in AUTOMATION_TYPES if automation_type not in present]
        if missing:
            fields.append(field(localized("Add a curve to clip %1", clip_index + 1), "select", f"autoadd|{context.key}|{context.object_id}|{clip_index}", -1, None,
                                options=[{"text": localized("Choose…"), "value": -1}] + missing))
    return card("automation", localized("Clip curves"), localized("Volume and filter curves over each clip, in seconds from where the clip is heard; "
                                                                  "the fades are edited on the timeline."), fields, tables, charts)


def states_card(context: CardContext) -> dict:
    # A state's values live in a State object of the bank, one per state of each group, which the cells edit.
    tables = []
    for node_id, fields in context.chain:
        states = props_holder(fields)["states"]
        prop_ids = [prop["property_id"] for prop in states["state_props"]]
        in_db = {prop["property_id"]: prop["in_db"] for prop in states["state_props"]}
        for group_index, group in enumerate(states["state_groups"]):
            columns = [column("state", localized("State"), "value", width=130)]
            columns += [column(str(prop_id), parameter_name(context.version, prop_id) + (" (dB)" if in_db.get(prop_id) else ""), "number")
                        for prop_id in prop_ids]
            rows = []
            for state in group["states"]:
                values = {prop["id"]: prop["value"] for prop in (context.objects.plain_fields(context.key, state["state_instance_id"]) or {"props": []})["props"]}
                cells = {"state": str(state["state_id"])}
                cells.update({str(prop_id): number_text(values.get(prop_id)) for prop_id in prop_ids})
                rows.append({"cells": cells, "edited": state["state_instance_id"] in context.objects.edits})
            title = localized("State group %1", group["state_group_id"])
            if node_id != context.object_id:
                title = localized("%1 · %2", title, context.origin(node_id))
            tables.append(table(title, context.target("states", group_index, object_id=node_id), columns, rows, remove=False))
    if not tables:
        return None
    return card("states", localized("States"), localized("While the game is in a state, the music takes the values of its row; an empty cell leaves "
                                                         "that property alone."), tables=tables)


def rtpc_card(context: CardContext) -> dict:
    tables, charts, fields = [], [], []
    names = RTPC_PARAMETERS_134 if context.version <= 134 else RTPC_PARAMETERS
    parameter_options = [{"text": localized(name), "value": parameter_id} for parameter_id, name in sorted(names.items())]
    for node_id, fields_of_node in context.chain:
        node_path = context.node_path(node_id)
        for rtpc_index, rtpc in enumerate(props_holder(fields_of_node)["rtpcs"]):
            source = {0: localized("Game parameter %1", rtpc["rtpc_id"]), 1: localized("MIDI parameter %1", rtpc["rtpc_id"]),
                      2: localized("Modulator %1", rtpc["rtpc_id"])}.get(rtpc["rtpc_type"], localized("Game parameter %1", rtpc["rtpc_id"]))
            driven = parameter_name(context.version, rtpc["param_id"])
            title = localized("%1 → %2", source, driven) + (" · " + context.origin(node_id) if node_id != context.object_id else "")
            path = f"{node_path}.rtpcs.{rtpc_index}"
            fields.append(context.path_field(localized("%1 drives", source), "select", f"{path}.param_id", object_id=node_id, options=parameter_options))
            game_points = context.objects.game_value(context.key, node_id, f"{path}.points") or []
            in_db = rtpc["scaling"] == CURVE_SCALING_DB
            shown_values = [curve_volume_db(point["to"]) if in_db else point["to"] for point in rtpc["points"]]
            rows = [{"cells": {"from": number_text(point["from"]), "to": number_text(shown_value), "interpolation": point["interpolation"]},
                     "edited": index >= len(game_points) or point != game_points[index]}
                    for index, (point, shown_value) in enumerate(zip(rtpc["points"], shown_values))]
            columns = [column("from", localized("Parameter value"), "number"), column("to", driven + (" (dB)" if in_db else ""), "number"),
                       column("interpolation", localized("Curve to the next point"), "select", option_list(curve_names()))]
            tables.append(table(title, context.target("volumelist" if in_db else "list", f"{path}.points", object_id=node_id), columns, rows,
                                add=localized("Add a point")))
            # The chart writes the parameter under its horizontal axis, so its title names only what the curve drives.
            chart_title = driven + (" · " + context.origin(node_id) if node_id != context.object_id else "")
            charts.append(chart(chart_title, "dB" if in_db else "",
                                [{"x": point["from"], "y": point["to"], "value": shown_value} for point, shown_value in zip(rtpc["points"], shown_values)], source))
    if not tables:
        return None
    return card("rtpc", localized("Game parameters"), localized("Values the game sets while it plays, like the music volume of the settings or a "
                                                                "fight's intensity, each through a curve."), fields, tables, charts)


def bus_chain(context: CardContext, bus_id: int) -> str:
    init_bnk = context.objects.init_bnk()
    names, seen = [], set()
    while bus_id and bus_id not in seen:
        seen.add(bus_id)
        names.append(KNOWN_BUS_NAMES.get(bus_id, str(bus_id)))
        bus = init_bnk.fields(bus_id) if init_bnk and bus_id in init_bnk.spans else None
        if not bus:
            break
        bus_id = bus.get("override_bus_id", 0)
    return " › ".join(names)


def output_card(context: CardContext) -> dict:
    node_path = context.node_path()
    node = props_holder(context.current)
    bus_node = next((node_id for node_id, fields in context.chain if props_holder(fields)["override_bus_id"]), None)
    note = localized("from the containers above this bank")
    if bus_node is not None:
        bus_id = props_holder(dict(context.chain)[bus_node])["override_bus_id"]
        if bus_node != context.object_id:
            note = localized("%1 · %2", bus_chain(context, bus_id), context.origin(bus_node))
        else:
            note = bus_chain(context, bus_id)
    fields = [context.path_field(localized("Output bus"), "number", f"{node_path}.override_bus_id", note=note)]
    fields.append(context.path_field(localized("Own game-defined aux sends"), "check", f"{node_path}.aux.bits.override_game_aux_sends"))
    fields.append(context.path_field(localized("Use game-defined aux sends"), "check", f"{node_path}.aux.bits.use_game_aux_sends"))
    fields.append(context.path_field(localized("Own user-defined aux sends"), "check", f"{node_path}.aux.bits.override_user_aux_sends"))
    aux_ids = node["aux"].get("aux_ids") or [0, 0, 0, 0]
    game_aux = (props_holder(context.game)["aux"].get("aux_ids") or [0, 0, 0, 0])
    for index, aux_id in enumerate(aux_ids):
        fields.append(field(localized("User aux bus %1", index + 1), "number", context.target("auxid", index), aux_id, game_aux[index]))
    if "reflections_aux_bus_id" in node["aux"]:
        fields.append(context.path_field(localized("Reflections aux bus"), "number", f"{node_path}.aux.reflections_aux_bus_id"))
    return card("output", localized("Output and sends"), localized("The bus the music plays through, then the buses above it up to the master; 0 takes "
                                                                   "the bus of the container above."), fields)


def effects_card(context: CardContext) -> dict:
    node_path = context.node_path()
    fields = [context.path_field(localized("Own effects"), "check", f"{node_path}.fx.override_parent")]
    setter_id, setter_fields = context.setter(lambda node: node["fx"]["override_parent"])
    fx = props_holder(setter_fields)["fx"]
    game_fx = props_holder(context.objects.object_bnk(context.key).fields(setter_id))["fx"]
    tables = []
    for slot in fx["slots"]:
        effect = context.objects.plain_fields(context.key, slot["fx_id"])
        if slot["is_share_set"]:
            kind = localized("share set %1", slot["fx_id"])
        else:
            kind = localized("custom effect %1", slot["fx_id"])
        if effect:
            name = localized("%1 (%2)", plugin_name(effect["plugin_id"]), kind)
        else:
            name = localized("%1, not in this bank", kind)
        fields.append(info(localized("Slot %1", slot["fx_index"] + 1), name, context.origin(setter_id)))
        bit = 1 << slot["fx_index"]
        fields.append(field(localized("Bypass slot %1", slot["fx_index"] + 1), "check", context.target("fxbypass", slot["fx_index"], object_id=setter_id),
                            bool(fx.get("bypass_bits", 0) & bit), bool(game_fx.get("bypass_bits", 0) & bit)))
        params = effect.get("plugin_params") if effect else None
        if isinstance(params, dict):
            game_params = (context.objects.object_bnk(context.key).fields(slot["fx_id"]) or {}).get("plugin_params") or {}
            rows = [{"cells": {"name": name_key, "value": number_text(value)}, "edited": value != game_params.get(name_key)}
                    for name_key, value in params.items() if isinstance(value, (int, float)) and not isinstance(value, bool)]
            if rows:
                tables.append(table(localized("%1 · parameters", plugin_name(effect["plugin_id"])), f"fxparam|{context.key}|{slot['fx_id']}",
                                    [column("name", localized("Parameter"), "value", width=220), column("value", localized("Value"), "number")], rows,
                                    remove=False))
    if fx["slots"]:
        fields.append(field(localized("Bypass all"), "check", context.target("fxbypass", BYPASS_ALL_BIT, object_id=setter_id),
                            bool(fx.get("bypass_bits", 0) & 1 << BYPASS_ALL_BIT), bool(game_fx.get("bypass_bits", 0) & 1 << BYPASS_ALL_BIT)))
    return card("effects", localized("Effects"), localized("The effects run in slot order on everything below the node that sets them; a share set "
                                                           "is shared with every other object that uses it."), fields, tables)


def positioning_card(context: CardContext) -> dict:
    setter_id, setter_fields = context.setter(lambda node: node["positioning"]["bits"]["override_parent"])
    positioning = props_holder(setter_fields)["positioning"]
    bits, bits_3d = positioning["bits"], positioning.get("bits_3d")
    origin = context.origin(setter_id)
    panners = {0: localized("Direct speaker assignment"), 1: localized("Balance-fade-height"), 2: localized("Steering")}
    fields = [info(localized("Speaker panning"), panners.get(bits["panner_type"], str(bits["panner_type"])), origin)]
    if bits_3d is None:
        fields.append(info(localized("3D"), localized("off: plays in 2D"), origin))
    else:
        modes = {0: localized("None"), 1: localized("Position"), 2: localized("Position and orientation")}
        fields.append(info(localized("3D spatialization"), modes.get(bits_3d["spatialization_mode"], str(bits_3d["spatialization_mode"])), origin))
        fields.append(info(localized("Attenuation"), localized("on") if bits_3d["enable_attenuation"] else localized("off"), origin))
    return card("positioning", localized("3D positioning"), localized("Music plays in 2D unless a node of the hierarchy turns 3D on."), fields)


def limit_card(context: CardContext) -> dict:
    node_path = context.node_path()
    below = {0: localized("keeps playing"), 1: localized("stops"), 2: localized("becomes virtual"), 3: localized("stops if one-shot, else virtual")}
    queue = {0: localized("plays from the beginning"), 1: localized("plays from the elapsed time"), 2: localized("resumes")}
    fields = [
        context.path_field(localized("Playback limit"), "number", f"{node_path}.advanced.max_instances", note=localized("0 = none")),
        context.path_field(localized("Past the limit, stop the"), "select", f"{node_path}.advanced.bits.kill_newest",
                       options=[{"text": localized("oldest"), "value": False}, {"text": localized("newest"), "value": True}]),
        context.path_field(localized("Ignore the parent's limit"), "check", f"{node_path}.advanced.bits.ignore_parent_max_instances"),
        context.path_field(localized("Own virtual voice setting"), "check", f"{node_path}.advanced.bits.virtual_voices_override_parent"),
        context.path_field(localized("When too quiet"), "select", f"{node_path}.advanced.below_threshold_behavior", options=[
            {"text": text, "value": value} for value, text in below.items()]),
        context.path_field(localized("When it comes back"), "select", f"{node_path}.advanced.virtual_queue_behavior", options=[
            {"text": text, "value": value} for value, text in queue.items()]),
        context.path_field(localized("Own priority"), "check", f"{node_path}.priority_bits.priority_override_parent"),
    ]
    return card("limit", localized("Playback limit and priority"), "", fields)


def started_by_card(context: CardContext) -> dict:
    rows = context.objects.started_by([node_id for node_id, _ in context.chain])
    if not rows:
        return card("started_by", localized("Started by"), localized("No event of StreamingAssets acts on it or on a container above it."), [])
    fields = []
    for row in rows[:MAX_STARTED_BY]:
        if row["via_id"] != context.object_id:
            where = localized("%1 · %2", row["bnk_label"], context.origin(row["via_id"]))
        else:
            where = row["bnk_label"]
        fields.append(info(action_label(row["action_type"]), localized("Event %1", row["event_id"]), where))
    if len(rows) > MAX_STARTED_BY:
        fields.append(info("", localized("and %1 more", len(rows) - MAX_STARTED_BY)))
    return card("started_by", localized("Started by"), localized("The events whose actions act on this object or on a container above it."), fields)


def property_cards(objects, bnk, object_id: int, labeler) -> list:
    context = CardContext(objects, bnk, object_id, labeler)
    if context.current is None:
        return []
    cards = [properties_card(context)]
    if context.kind in ("playlist", "switch"):
        cards.append(tempo_card(context))
    if context.kind != "track":
        cards.append(stingers_card(context))
    if context.kind == "track":
        if context.current["track_type"] == TRACK_TYPE_SWITCH:
            cards.append(switch_track_card(context))
        cards.append(streaming_card(context))
        cards.append(automation_card(context))
    cards += [states_card(context), rtpc_card(context), output_card(context), effects_card(context), positioning_card(context), limit_card(context), started_by_card(context)]
    return [entry for entry in cards if entry]
