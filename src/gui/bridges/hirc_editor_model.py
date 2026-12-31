import copy
import math
import pickle
import random
import re
import struct
import sys
from collections import deque
from pathlib import Path

import numpy as np

from src.gui.bridges.hirc_switch_model import SWITCH_FIELDS, switch_page_edit, switch_with_page_edit
from src.mods.mod_metadata import split_replacement_key
from src.system.localization import localized
from src.wwise.hirc_codec import HircCodec
from src.wwise.hirc_objects import HIRC_OBJECT_LAYOUTS, TRACK_TYPE_SWITCH
from src.wwise.hirc_music_bnk import (
    ANY_OBJECT_ID,
    CURVE_CONSTANT,
    CURVE_LINEAR,
    PATCH_FIELDS,
    RS_TYPE_CONTINUOUS_RANDOM,
    RS_TYPE_CONTINUOUS_SEQUENCE,
    RS_TYPE_STEP_SEQUENCE,
    apply_patches_to_model,
    chained_clips,
    clip_span,
    fnv1_hash,
    model_object,
    object_patches,
    parse_music_bnk,
    patch_source_ids,
    tree_leaves,
)
from src.wwise.hirc_music_pieces import PIECE_KIND, piece_object_ids, with_music_pieces

SEG_COLORS = ["#7aa2ff", "#ff8fa3", "#ffd166", "#5ed6c4", "#c792ea", "#f78c6c", "#9bd772", "#f2a9e0"]
RS_SHORT = ["SEQ", "STEP", "RAND", "PICK"]
MAX_WEM_ID = 0xFFFFFFFF
F32_MAX = 3.4028234663852886e38
UNDO_DEPTH = 100
# Wwise's volumes end at -200 dB, which is this gain.
SILENT_GAIN = 1e-10
RULE_DEFAULTS = {
    "from_ids": [ANY_OBJECT_ID], "to_ids": [ANY_OBJECT_ID], "exit_at": 7, "cue_filter": 0, "fade_out": 0, "curve_out": CURVE_LINEAR,
    "fade_out_offset": 0, "post_exit": True, "sync_to": 0, "fade_in": 0, "curve_in": CURVE_LINEAR, "fade_in_offset": 0,
    "pre_entry": True, "jump_to": 0, "jump_type": 0, "destination_cue_filter": 0, "match_cue": False, "has_transition": False,
    "trans_seg": 0, "trans_fade_in": 0, "trans_curve_in": CURVE_LINEAR, "trans_fade_in_offset": 0, "trans_fade_out": 0,
    "trans_curve_out": CURVE_LINEAR, "trans_fade_out_offset": 0, "trans_pre_entry": False, "trans_post_exit": False,
}
PLAIN_RULE = {"pre_entry": False, "post_exit": False, "fade_in": 0, "fade_out": 0, "fade_in_offset": 0, "fade_out_offset": 0,
              "curve_in": CURVE_LINEAR, "curve_out": CURVE_LINEAR, "trans_seg": 0}
# The tempo and bar limits of the page, and the grid values the music bank reader still takes as a meter.
METER_RANGES = {"tempo": (20, 300), "sig_n": (1, 16), "grid_period": (0, 9999999), "grid_offset": (-9999999, 9999999)}


def rs_names() -> list:
    # The names are looked up at each call, so they follow the language picked after the import.
    return [localized("Sequence continuous"), localized("Sequence step"), localized("Random continuous"), localized("Random step")]


def exit_at_names() -> list:
    return [localized("Immediate"), localized("Next grid"), localized("Next bar"), localized("Next beat"), localized("Next cue"), localized("Next custom cue"),
            localized("Entry cue"), localized("Exit cue")]


def sync_to_names() -> list:
    return [localized("Entry cue"), localized("Same time as playing segment"), localized("Random cue"), localized("Random custom cue"), localized("Last exit position")]


def jump_names() -> list:
    return [localized("Start of playlist"), localized("Specific item"), localized("Last played segment"), localized("Next segment")]


def curve_names() -> list:
    return [localized("Logarithmic (base 3)"), localized("Sine"), localized("Logarithmic (base 1.41)"), localized("Inverted S-curve"), localized("Linear"),
            localized("S-curve"), localized("Exponential (base 1.41)"), localized("Reciprocal sine"), localized("Exponential (base 3)"), localized("Constant")]


def track_type_names() -> list:
    return [localized("Normal"), localized("Random step"), localized("Sequence step"), localized("Switch")]


def switch_mode_names() -> list:
    return [localized("Best match"), localized("Weighted")]


def rare_rule_field_labels() -> dict:
    return {"cue_filter": localized("cue filter"), "fade_out_offset": localized("fade-out offset"), "curve_out": localized("fade-out curve"),
            "destination_cue_filter": localized("destination cue filter"),
            "jump_type": localized("jump to"), "fade_in_offset": localized("fade-in offset"), "curve_in": localized("fade-in curve"),
            "trans_seg": localized("transition segment")}


def rule_field_labels() -> dict:
    return {"from_ids": localized("from"), "to_ids": localized("to"), "exit_at": localized("Exit source at"), "cue_filter": localized("Cue filter"),
            "fade_out": localized("Fade-out (ms)"), "curve_out": localized("Fade-out curve"), "fade_out_offset": localized("Fade-out offset (ms)"),
            "post_exit": localized("Play post-exit"), "sync_to": localized("Sync to"), "fade_in": localized("Fade-in (ms)"),
            "destination_cue_filter": localized("Destination cue filter"),
            "curve_in": localized("Fade-in curve"), "fade_in_offset": localized("Fade-in offset (ms)"), "pre_entry": localized("Play pre-entry"),
            "jump_type": localized("Jump to"), "jump_to": localized("Item"), "trans_seg": localized("Transition segment"), "trans_fade_in": localized("Transition fade-in (ms)"),
            "trans_fade_in_offset": localized("Transition fade-in offset (ms)"), "trans_curve_in": localized("Transition fade-in curve"),
            "trans_fade_out": localized("Transition fade-out (ms)"), "trans_fade_out_offset": localized("Transition fade-out offset (ms)"),
            "trans_curve_out": localized("Transition fade-out curve"), "trans_pre_entry": localized("Transition pickup"),
            "trans_post_exit": localized("Transition tail")}


def item_field_labels() -> dict:
    return {"weight": localized("Weight"), "use_weight": localized("Use weight"), "loop_min": localized("Loop min"), "loop_max": localized("Loop max")}


def round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


def round_time(ms: float) -> float:
    # The editor places times to the microsecond, as fine as its deepest zoom shows, and the bank stores them as doubles.
    return round_half_up(ms * 1000) / 1000


def fmt_ms(ms: float) -> str:
    return f"{round_time(ms):.3f}".rstrip("0").rstrip(".")


def clamp(value, low, high):
    return max(low, min(high, value))


def number_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        return format(value, ".6g")
    return str(value)


def parse_number(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).strip().replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        number = math.nan
    if not math.isfinite(number):
        raise ValueError(localized("%1 is not a number.", text) if text else localized("Type a number."))
    return number


def same_as_game(game_value, value) -> bool:
    # The game keeps many values as 32-bit floats, which read back a little off the typed number: a value equal to the game's once stored counts as the game's.
    if isinstance(game_value, float) and isinstance(value, float) and math.isfinite(value) and abs(value) <= F32_MAX:
        return value == game_value or struct.unpack("<f", struct.pack("<f", value))[0] == game_value
    return value == game_value


def out_of_range(value, low, high) -> ValueError:
    return ValueError(localized("%1 is out of range: this field takes %2 to %3.", number_text(value), number_text(low), number_text(high)))


def number_in_range(value, low, high):
    number = parse_number(value)
    if not low <= number <= high:
        raise out_of_range(number, low, high)
    return number


FIELD_KIND_RANGES = {
    "u8": (0, 0xFF), "u16": (0, 0xFFFF), "u32": (0, 0xFFFFFFFF), "u64": (0, 0xFFFFFFFFFFFFFFFF),
    "s8": (-0x80, 0x7F), "s16": (-0x8000, 0x7FFF), "s32": (-0x80000000, 0x7FFFFFFF),
    "f32": (-F32_MAX, F32_MAX), "f64": (-sys.float_info.max, sys.float_info.max), "var": (0, (1 << 35) - 1),
}


class RangeCheckCodec(HircCodec):
    def write_value(self, kind: str, value):
        low, high = FIELD_KIND_RANGES[kind]
        checked = isinstance(value, int) or isinstance(value, float) and math.isfinite(value)
        if checked and not low <= value <= high:
            raise out_of_range(value, low, high)
        super().write_value(kind, value)


def check_fields_fit(object_type: int, version: int, fields: dict):
    # An edited object is written once on the page too, so a value its field can't hold is refused there and not at apply.
    HIRC_OBJECT_LAYOUTS[object_type][1](RangeCheckCodec(version, tree=fields))


def fmt_time(ms: float) -> str:
    negative = ms < 0
    whole, micros = divmod(round_half_up(abs(ms) * 1000), 1000)
    text = f"{'−' if negative else ''}{whole // 60000}:{(whole // 1000) % 60:02d}.{whole % 1000:03d}"
    if micros:
        text += f"{micros:03d}".rstrip("0")
    return text


def fmt_short(ms: float) -> str:
    seconds = round_half_up(ms / 100) / 10
    if abs(seconds) < 60:
        return f"{seconds:.1f} s"
    return f"{math.floor(seconds / 60)}:{math.floor(seconds % 60):02d}"


def parse_time(text) -> float:
    raw = str(text or "").strip().replace("−", "-").replace(",", ".")
    if not raw:
        return None
    if ":" not in raw:
        try:
            number = float(raw)
        except ValueError:
            return None
        return round_time(number) if math.isfinite(number) else None
    negative = raw.startswith("-")
    minutes_text, rest = raw.replace("-", "").split(":", 1)
    seconds_text, _, fraction_text = rest.partition(".")
    if fraction_text and not fraction_text.isdigit():
        return None
    try:
        whole_seconds = int(minutes_text) * 60 + int(seconds_text)
    except ValueError:
        return None
    value = whole_seconds * 1000 + int((fraction_text + "000000")[:6]) / 1000
    return -value if negative else value


def typed_time(value) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return parse_number(value)
    ms = parse_time(value)
    if ms is None:
        text = str(value or "").strip()
        raise ValueError(localized("%1 is not a time.", text) if text else localized("Type a time."))
    return ms


def curve_volume_db(value: float) -> float:
    # Wwise keeps a point of a volume curve as its gain less 1, and above 0 dB as 1 less the inverse of its gain.
    if value <= 0:
        return round(20 * math.log10(max(1 + value, SILENT_GAIN)), 2)
    return round(-20 * math.log10(max(1 - value, SILENT_GAIN)), 2)


def typed_curve_volume(value) -> float:
    volume_db = number_in_range(value, -200, 200)
    if volume_db <= 0:
        return 10 ** (volume_db / 20) - 1
    return 1 - 10 ** (-volume_db / 20)


def parse_wem_id(text):
    raw = str(text).strip()
    if not raw.isdecimal() or len(raw) > 10 or int(raw) > MAX_WEM_ID:
        return None
    return int(raw)


def loop_text(count: int) -> str:
    return "×∞" if count == 0 else f"×{count}"


def on_off(value) -> str:
    return localized("on") if value else localized("off")


def curve_name(curve: int) -> str:
    names = curve_names()
    return names[curve] if 0 <= curve < len(names) else localized("Curve %1", curve)


def curve_values(curve: int, fraction):
    t = np.clip(fraction, 0.0, 1.0)
    if curve == 0:
        return 1 - (1 - t) ** 3
    if curve == 1:
        return np.sin(t * math.pi / 2)
    if curve == 2:
        return 1 - (1 - t) ** 1.41
    if curve == 3:
        return 0.5 + np.arcsin(2 * t - 1) / math.pi
    if curve == 5:
        return (1 - np.cos(math.pi * t)) / 2
    if curve == 6:
        return t ** 1.41
    if curve == 7:
        return 1 - np.cos(t * math.pi / 2)
    if curve == 8:
        return t ** 3
    if curve == CURVE_CONSTANT:
        return (t >= 1).astype(np.float64)
    return t


def beat_ms(segment: dict) -> float:
    tempo = segment["tempo"] if segment["tempo"] > 0 else 120.0
    beat_value = segment["sig_d"] if segment["sig_d"] > 0 else 4
    return 60000 / tempo * (4 / beat_value)


def bar_ms(segment: dict) -> float:
    return beat_ms(segment) * max(1, segment["sig_n"])


def sub_count(track: dict) -> int:
    return max(track["sub_count"], max((clip["sub"] + 1 for clip in track["clips"]), default=1), 1)


def iter_tree(node: dict, parent=None, depth=0):
    yield node, parent, depth
    if node["kind"] == "g":
        for child in node["kids"]:
            yield from iter_tree(child, node, depth + 1)


def find_item(tree: dict, item_id: int):
    for node, parent, _ in iter_tree(tree):
        if node["id"] == item_id:
            return {"node": node, "parent": parent, "index": parent["kids"].index(node) if parent else -1}
    return None


def loops_forever(node: dict) -> bool:
    if node["loop"] == 0:
        return True
    if node["kind"] == "s" or not node["kids"]:
        return False
    if node["rs"] == RS_TYPE_CONTINUOUS_SEQUENCE:
        return any(loops_forever(child) for child in node["kids"])
    return all(loops_forever(child) for child in node["kids"])


def rule_for(playlist: dict, from_segment, to_segment) -> dict:
    # Lower rules win when several match, as in Wwise.
    for rule in reversed(playlist["rules"]):
        if (ANY_OBJECT_ID in rule["from_ids"] or from_segment in rule["from_ids"]) and (ANY_OBJECT_ID in rule["to_ids"] or to_segment in rule["to_ids"]):
            return rule
    return playlist["rules"][0] if playlist["rules"] else dict(RULE_DEFAULTS, id=1)


def rule_end_text(ids: list) -> str:
    if ids == [ANY_OBJECT_ID]:
        return localized("Any")
    return ", ".join(str(ident) for ident in ids) if ids else localized("none")


def new_rule(rule_id: int, **fields) -> dict:
    rule = copy.deepcopy(RULE_DEFAULTS)
    rule["id"] = rule_id
    rule.update(fields)
    return rule


def chance_percent(group: dict, child: dict) -> int:
    total = sum(member["weight"] or 0 for member in group["kids"]) or 1
    return round_half_up((child["weight"] or 0) / total * 100)


def weighted_pick(candidates: list, rng: random.Random) -> dict:
    weights = [candidate["weight"] or 1 for candidate in candidates]
    return rng.choices(candidates, weights=weights)[0]


class PlaylistWalker:
    # Walks a playlist with Wwise semantics: a leaf plays loop times (0 is forever) and a group plays its children by its type.

    def __init__(self, rng: random.Random = None):
        self.rng = rng or random.Random()
        self.step_by_group = {}
        self.history_by_group = {}

    def pick(self, group: dict) -> dict:
        history = self.history_by_group.setdefault(group["id"], deque(maxlen=16))
        recent = list(history)[-group["avoid"]:] if group["avoid"] else []
        candidates = [child for child in group["kids"] if child["id"] not in recent] or group["kids"]
        child = weighted_pick(candidates, self.rng)
        history.append(child["id"])
        return child

    def play_group_once(self, group: dict):
        kids = group["kids"]
        if not kids:
            return
        if group["rs"] == RS_TYPE_CONTINUOUS_SEQUENCE:
            for child in kids:
                yield from self.play_node(child)
        elif group["rs"] == RS_TYPE_STEP_SEQUENCE:
            index = (self.step_by_group.get(group["id"], -1) + 1) % len(kids)
            self.step_by_group[group["id"]] = index
            yield from self.play_node(kids[index])
        elif group["rs"] == RS_TYPE_CONTINUOUS_RANDOM:
            if group["shuffle"]:
                remaining, order = list(kids), []
                while remaining:
                    child = weighted_pick(remaining, self.rng)
                    order.append(child)
                    remaining.remove(child)
            else:
                order = [self.pick(group) for _ in kids]
            for child in order:
                yield from self.play_node(child)
        else:
            yield from self.play_node(self.pick(group))

    def play_node(self, node: dict):
        repeats = math.inf if node["loop"] == 0 else max(1, node["loop"])
        count = 0
        while count < repeats:
            count += 1
            if node["kind"] == "s":
                yield node
                continue
            produced = 0
            for leaf in self.play_group_once(node):
                produced += 1
                yield leaf
            if not produced:
                return


def copy_model(model: dict) -> dict:
    # A pickle round trip copies a bank model much faster than deepcopy, and the snapshots use it already.
    return pickle.loads(pickle.dumps(model, protocol=pickle.HIGHEST_PROTOCOL))


def added_source(file_name: str, length_ms: float, pck_name: str) -> dict:
    return {"name": Path(file_name).stem, "ms": float(length_ms), "pck": pck_name, "added": True, "file": file_name}


def music_sources(model: dict) -> dict:
    sources = {}
    for track in model["tracks"].values():
        for clip in track["clips"]:
            # A clip can have no WEM and only post an event.
            if not clip["src"]:
                continue
            source = sources.setdefault(clip["src"], {"name": "", "ms": 0.0, "pck": ""})
            source["ms"] = max(source["ms"], clip["src_dur"])
        for source_id in track["src_list"]:
            sources.setdefault(source_id, {"name": "", "ms": 0.0, "pck": ""})
    return sources


def created_piece_objects(bnk_bytes: bytes, piece: dict):
    bnk_bytes_with_piece, created = with_music_pieces(bnk_bytes, [piece])
    if not created:
        return None
    model, layouts = parse_music_bnk(bnk_bytes_with_piece)
    playlist_id, segment_id, track_id = piece_object_ids(piece)
    objects = {"playlists": {playlist_id: model["playlists"][playlist_id]}, "segments": {segment_id: model["segments"][segment_id]},
               "tracks": {track_id: model["tracks"][track_id]}}
    return objects, {object_id: layouts[object_id] for object_id in (playlist_id, segment_id, track_id)}


def join_bnk_key(pck_name: str, bnk_id: int) -> str:
    # The same bnk id sits in several pcks, so a bank of the library is keyed by both.
    return f"{pck_name}:{bnk_id}"


def split_bnk_key(key: str) -> list:
    pck_name, bnk_id = key.rsplit(":", 1)
    return [pck_name, int(bnk_id)]


def draft_state_of(metadata: dict, summary_by_key: dict) -> dict:
    # The draft a mod opens as, each change in the bank it was made in.
    names = metadata["names"]
    entry_by_bnk = {}
    objects, groups, triggers = [], [], []

    def name_of(name_id: int) -> str:
        return names.get(str(name_id)) or str(name_id)

    for patch in metadata["hirc"]:
        pck_name, bnk_id = patch["bnks"][0]
        if patch["kind"] == "state_group":
            states = [{"id": state_id, "name": name_of(state_id)} for state_id in patch["states"]]
            groups.append({"id": patch["id"], "name": name_of(patch["id"]), "states": states})
        elif patch["kind"] == "trigger":
            next_to = name_of(patch["next_to"]) if patch["next_to"] else ""
            group_id = patch["group_id"]
            group_name = names.get(str(group_id), "")
            triggers.append({"event": name_of(patch["id"]), "next_to": next_to, "group_id": group_id, "group_name": group_name,
                             "state_id": patch["state_id"], "state_name": ""})
        elif patch["kind"] == "props":
            edit = {name: value for name, value in patch.items() if name not in ("kind", "bnks")}
            edit["key"] = join_bnk_key(pck_name, bnk_id)
            objects.append(edit)
        elif patch["kind"] in PATCH_FIELDS or patch["kind"] in (PIECE_KIND, "switch"):
            entry = entry_by_bnk.setdefault((pck_name, bnk_id), {"pck": pck_name, "bnk": bnk_id, "patches": [], "added": []})
            entry["patches"].append({"kind": patch["kind"], "id": patch["id"], "fields": patch["fields"]})

    # An added WEM goes with the bank whose tracks play it, or with any while none does.
    entries = list(entry_by_bnk.values())
    for pck_name, files in metadata["replacements"].items():
        for key, replacement in files.items():
            if not replacement.get("new"):
                continue
            _, wem_id = split_replacement_key(key)
            if not entries and summary_by_key:
                first_summary = list(summary_by_key.values())[0]
                entries.append({"pck": first_summary["pck"], "bnk": first_summary["bnk"], "patches": [], "added": []})
            playing_entries = [entry for entry in entries if wem_id in patch_source_ids(entry["patches"])]
            host_entries = playing_entries or entries
            if host_entries:
                name = replacement.get("name") or wem_id
                source = added_source(f"{name}.wem", replacement.get("ms", 0.0), pck_name)
                host_entries[0]["added"].append(dict(source, id=wem_id))
    return {"bnks": entries, "objects": objects, "states": {"groups": groups, "triggers": triggers, "names": names}}


def bnk_label(key: str) -> str:
    pck_name, bnk_id = split_bnk_key(key)
    return f"{pck_name} › bnk {bnk_id}"


def change_rev(owner: str, kind: str, number: int) -> str:
    # What a row of the Changes list takes back: its bank key, empty for objects, state groups and triggers, then its kind and id.
    return f"{owner}|{kind}|{number}"


def split_change_rev(rev: str) -> tuple:
    owner, kind, number = rev.split("|")
    return owner, kind, int(number)


class BNKDraft:
    def __init__(self, key: str, pck_name: str, bnk_id: int, model: dict):
        self.key = key
        self.pck = pck_name
        self.bnk = bnk_id
        self.names = {}
        model["sources"] = music_sources(model)
        self.orig = model
        self.cur = copy_model(model)
        self.piece_objects = {"playlists": {}, "segments": {}, "tracks": {}}
        # GI writes a true flag as 255 and the other games as 1, so a switch without true flags takes the bank's.
        self.true_flag = next((switch["true_flag"] for switch in model["switches"].values() if switch.get("true_flag")), 1)
        self.segment_color_index = {segment_id: index for index, segment_id in enumerate(model["segments"])}

    def playlist(self, playlist_id: int) -> dict:
        return self.cur["playlists"].get(playlist_id)

    def orig_playlist(self, playlist_id: int) -> dict:
        return self.orig["playlists"].get(playlist_id)

    def segment(self, segment_id: int) -> dict:
        return self.cur["segments"].get(segment_id)

    def track(self, track_id: int) -> dict:
        return self.cur["tracks"].get(track_id)

    def switch(self, switch_id: int) -> dict:
        return self.cur["switches"].get(switch_id)

    def patches(self) -> list:
        # The game has no copy of a piece's objects to tell edits against, so each goes with all its fields after the piece that makes it.
        piece_patches = []
        for playlist_id, piece in self.pieces().items():
            piece_patches.append({"kind": PIECE_KIND, "id": playlist_id, "fields": copy.deepcopy(piece)})
            for kind, object_id in (("playlist", playlist_id), ("segment", piece["segment"]), ("track", piece["track"])):
                music_object = model_object(self.cur, kind, object_id)
                if music_object is not None:
                    piece_patches.append({"kind": kind, "id": object_id, "fields": {field: copy.deepcopy(music_object[field]) for field in PATCH_FIELDS[kind]}})
        # The draft keeps a switch page as a switch edit, which a scan puts on the switch the game ships then.
        switch_patches = [{"kind": "switch", "id": switch_id, "fields": edit} for switch_id, edit in self.switch_page_edits().items()]
        return object_patches(self.orig, self.cur) + piece_patches + switch_patches + list(self.cur.get("waiting_patches", []))

    def pieces(self) -> dict:
        return self.cur.get("pieces", {})

    def add_piece(self, piece: dict, objects: dict, layouts: dict):
        # A new piece of music lives in the edited model only, so Undo, Reset and Revert take it out like any other edit.
        playlist_id, fields = int(piece["id"]), copy.deepcopy(piece["fields"])
        for model_key, items in objects.items():
            self.cur[model_key].update(copy.deepcopy(items))
            self.piece_objects[model_key].update(copy.deepcopy(items))
        self.layouts.update(layouts)
        self.cur.setdefault("pieces", {})[playlist_id] = fields
        switch = self.cur["switches"].get(fields["switch"])
        if switch is not None and "children" in switch:
            switch["children"] = sorted(set(switch["children"]) | {playlist_id})

    def switch_page_edits(self) -> dict:
        edit_by_switch_id = {}
        for switch_id, switch in self.cur["switches"].items():
            if self.switch_edited(switch_id):
                original = self.orig["switches"][switch_id]
                edit_by_switch_id[switch_id] = switch_page_edit(original, switch, self.true_flag)
        return edit_by_switch_id

    def added_sources(self) -> dict:
        return {source_id: source for source_id, source in self.cur["sources"].items() if source.get("added")}

    def restore_edits(self, patches: list, added_sources: dict):
        waiting = []
        for patch in patches:
            switch = self.cur["switches"].get(patch.get("id")) if patch.get("kind") == "switch" else None
            if switch is not None and "rules" in switch:
                switch.update(switch_with_page_edit(switch, patch["fields"], self.true_flag))
            elif patch.get("kind") == "switch":
                waiting.append(copy.deepcopy(patch))
        # A patch whose object a game update took out of the bank waits in the model, so the draft keeps it and it comes back with the object.
        # The pieces of music were made before, so a piece missing now is one the bank can't take yet.
        music_patches = [patch for patch in patches if patch.get("kind") not in ("switch", PIECE_KIND)]
        applied_ids = apply_patches_to_model(self.cur, music_patches)
        waiting += [copy.deepcopy(patch) for patch in patches if patch.get("kind") == PIECE_KIND and int(patch["id"]) not in self.pieces()]
        waiting += [copy.deepcopy(patch) for patch in music_patches if patch.get("id") not in applied_ids]
        if waiting:
            self.cur["waiting_patches"] = waiting
        # An imported WEM has no length of its own yet, so it takes the one its clips give it.
        lengths = music_sources(self.cur)
        for source_id, source in added_sources.items():
            self.cur["sources"][source_id] = dict(source, ms=source["ms"] or lengths.get(source_id, {}).get("ms", 0.0))

    def playlist_entries(self) -> list:
        entries = []
        for playlist in self.cur["playlists"].values():
            parts = [str(playlist["id"]), self.playlist_name(playlist), str(playlist["sw"] or "")]
            parts.extend(self.segment_search_text(leaf["seg"]) for leaf in tree_leaves(playlist["tree"]))
            entries.append({"id": playlist["id"], "name": self.playlist_name(playlist), "sw": playlist["sw"], "search": " ".join(parts).lower()})
        return entries

    def src_name(self, source_id: int) -> str:
        return self.known_source_name(source_id) or f"WEM {source_id}"

    def known_source_name(self, source_id: int) -> str:
        source = self.cur["sources"].get(source_id) or {}
        return source.get("name") or self.names.get(source_id, "")

    def first_clip(self, segment: dict):
        for track_id in segment["tracks"]:
            track = self.cur["tracks"].get(track_id)
            if track and track["clips"]:
                return track["clips"][0]
        return None

    def seg_label(self, segment_id: int) -> str:
        segment = self.segment(segment_id)
        clip = self.first_clip(segment) if segment else None
        return self.src_name(clip["src"]) if clip else localized("Segment %1", segment_id)

    def segment_title(self, segment_id: int) -> str:
        label = self.seg_label(segment_id)
        return label if re.search(rf"\b{segment_id}\b", label) else localized("%1 · segment %2", label, segment_id)

    def item_label(self, node: dict) -> str:
        return localized("Group %1", node["id"]) if node["kind"] == "g" else self.segment_title(node["seg"])

    def seg_label_is_id(self, segment_id: int) -> bool:
        segment = self.segment(segment_id)
        return segment is None or self.first_clip(segment) is None

    def seg_color(self, segment_id: int) -> str:
        return SEG_COLORS[self.segment_color_index.get(segment_id, 0) % len(SEG_COLORS)]

    def clip_refs(self, segment: dict) -> list:
        refs = []
        for track_id in segment["tracks"]:
            track = self.cur["tracks"].get(track_id)
            if track is None:
                continue
            for clip_index, clip in enumerate(track["clips"]):
                if not clip["src"]:
                    continue
                start, end = clip_span(clip)
                refs.append({"tid": track_id, "ci": clip_index, "clip": clip, "a": start, "b": end})
        return refs

    def content_end(self, segment: dict) -> float:
        return max((ref["b"] for ref in self.clip_refs(segment)), default=0.0)

    def content_start(self, segment: dict) -> float:
        refs = self.clip_refs(segment)
        return min(ref["a"] for ref in refs) if refs else 0.0

    def view_start(self, segment: dict) -> float:
        # The view covers each whole source, trimmed parts included, so it starts before 0 when a fPlayAt is negative.
        start = min([0.0] + [min(ref["a"], ref["clip"]["play_at"]) for ref in self.clip_refs(segment)])
        return math.floor((start - 300) / 1000) * 1000.0 if start < 0 else 0.0

    def view_end(self, segment: dict) -> float:
        return max(segment["exit"], self.content_end(segment), max([0.0] + [ref["clip"]["play_at"] + ref["clip"]["src_dur"] for ref in self.clip_refs(segment)])) + 2000

    def playlist_segments(self, playlist: dict) -> list:
        seen = []
        for leaf in tree_leaves(playlist["tree"]):
            if leaf["seg"] not in seen:
                seen.append(leaf["seg"])
        return seen

    def playlist_name(self, playlist: dict) -> str:
        names = []
        for leaf in tree_leaves(playlist["tree"]):
            segment = self.segment(leaf["seg"])
            clip = self.first_clip(segment) if segment else None
            label = self.known_source_name(clip["src"]) if clip else ""
            if label and label not in names:
                names.append(label)
        if not names:
            return localized("Playlist %1", playlist["id"])
        if len(names) == 1:
            return names[0]
        head = names[0].split(" · ")[0]
        return head if all(name.split(" · ")[0] == head for name in names) else names[0]

    def intro_once(self, playlist: dict):
        # One looping segment whose pre-entry plays only at the start is an intro and a loop in a single segment.
        leaves = tree_leaves(playlist["tree"])
        if len(leaves) != 1 or not loops_forever(playlist["tree"]):
            return None
        segment = self.segment(leaves[0]["seg"])
        if segment is None:
            return None
        length = segment["entry"] - max(0.0, self.content_start(segment))
        start_rule, loop_rule = rule_for(playlist, None, segment["id"]), rule_for(playlist, segment["id"], segment["id"])
        if length > 1 and start_rule["pre_entry"] and not loop_rule["pre_entry"]:
            return {"segment": segment, "length": length, "start": start_rule, "loop": loop_rule}
        return None

    def segment_search_text(self, segment_id: int) -> str:
        segment = self.segment(segment_id)
        parts = [str(segment_id), self.seg_label(segment_id)]
        for track_id in (segment["tracks"] if segment else []):
            parts.append(str(track_id))
            for clip in self.cur["tracks"].get(track_id, {"clips": []})["clips"]:
                parts.extend([str(clip["src"]), self.src_name(clip["src"])])
        return " ".join(parts).lower()

    def switch_edited(self, switch_id: int) -> bool:
        switch, original = self.cur["switches"].get(switch_id), self.orig["switches"].get(switch_id)
        return switch is not None and "rules" in switch and any(switch[name] != original[name] for name in SWITCH_FIELDS)

    # A new piece's objects have no game copy to differ from, and the Changes list tells the piece on its own row.
    def playlist_edited(self, playlist_id: int) -> bool:
        playlist, original = self.playlist(playlist_id), self.orig_playlist(playlist_id)
        return original is not None and (playlist["tree"] != original["tree"] or playlist["rules"] != original["rules"])

    def segment_edited(self, segment_id: int) -> bool:
        original = self.orig["segments"].get(segment_id)
        return original is not None and self.cur["segments"].get(segment_id) != original

    def track_edited(self, track_id: int) -> bool:
        original = self.orig["tracks"].get(track_id)
        return original is not None and self.cur["tracks"].get(track_id) != original

    def playlist_touched(self, playlist: dict) -> bool:
        if self.playlist_edited(playlist["id"]):
            return True
        for leaf in tree_leaves(playlist["tree"]):
            segment = self.segment(leaf["seg"])
            if segment is None:
                continue
            if self.segment_edited(leaf["seg"]) or any(self.track_edited(track_id) for track_id in segment["tracks"]):
                return True
        return False

    def segment_of_track(self, track_id: int):
        return next((s for s in self.cur["segments"].values() if track_id in s["tracks"]), None)

    def chain_of(self, segment: dict):
        tracks = [self.cur["tracks"][track_id] for track_id in segment["tracks"] if track_id in self.cur["tracks"]]
        clips = chained_clips(tracks)
        if not clips:
            return None
        return sorted((ref for ref in self.clip_refs(segment) if ref["clip"] in clips), key=lambda ref: ref["a"])

    def retime_after_replace(self, segment: dict, track_id: int, clip_index: int, new_source_id: int, new_length_ms: float) -> dict:
        # Mirrors apply_duration_patches: pass 1 writes fPlayAt at the audible start and clears the trims, then a chain re-times.
        # Otherwise only a concatenation moves Exit, and the Entry cue follows the clip that plays there.
        before, chain = self.clip_refs(segment), self.chain_of(segment)
        old_end, old_duration, old_entry = self.content_end(segment), segment["dur"], segment["entry"]
        track = self.cur["tracks"][track_id]
        clip = track["clips"][clip_index]
        old_start, old_stop = clip_span(clip)
        track["clips"][clip_index] = dict(clip, src=new_source_id, play_at=old_start, begin_trim=0.0, end_trim=0.0,
                                          src_dur=float(new_length_ms), fade_in=0.0, fade_out=0.0, fade_out_end=None)
        growth = old_start + new_length_ms - old_stop

        def is_replaced(ref):
            return ref["tid"] == track_id and ref["ci"] == clip_index

        new_duration = None
        if chain:
            for ref in chain:
                if not is_replaced(ref) and ref["a"] > old_start:
                    self.cur["tracks"][ref["tid"]]["clips"][ref["ci"]]["play_at"] += growth
            if not is_replaced(chain[-1]):
                # A loop that is not replaced keeps its Exit and what follows it.
                segment["exit"] += growth
                segment["dur"] += growth
            elif old_duration >= old_end - 2:
                new_duration = self.content_end(segment) + max(0.0, old_duration - old_end)
        elif abs(old_duration - old_stop) <= 2:
            new_duration = old_start + new_length_ms
        if new_duration is not None:
            segment["dur"] = max(new_duration, segment["entry"] + 100)
            segment["exit"] = segment["dur"]
        at_entry = [ref for ref in before if ref["a"] <= old_entry + 1 and old_entry < ref["b"]]
        owner = next((ref for ref in at_entry if abs(ref["a"] - old_entry) <= 1), at_entry[0] if at_entry else None)
        if owner and is_replaced(owner) and not any(not is_replaced(ref) for ref in at_entry):
            segment["entry"] = clamp(old_start, 0.0, segment["exit"] - 100)
        elif owner and chain and owner["a"] > old_start:
            segment["entry"] = old_entry + growth
        return {"growth": growth, "chain": bool(chain)}

    def timing_checks(self, playlist: dict) -> list:
        checks = []

        def add(severity, segment_id, at, title, detail):
            checks.append({"sev": severity, "seg_id": segment_id, "at": at, "title": title, "detail": detail})

        pairs = {}
        for run in range(4):
            walker = PlaylistWalker(random.Random(run))
            previous, count = None, 0
            for leaf in walker.play_node(playlist["tree"]):
                if previous is not None:
                    pairs[(previous, leaf["seg"])] = True
                previous = leaf["seg"]
                count += 1
                if count > 40:
                    break
        segment_ids = self.playlist_segments(playlist)
        for segment_id in segment_ids:
            segment = self.segment(segment_id)
            if segment is None:
                add("warn", 0, 0, localized("Segment %1 is not in this bank", segment_id), localized("The playlist plays a segment that lives in another bank, so it cannot be shown here."))
                continue
            refs, start, end, chain = self.clip_refs(segment), self.content_start(segment), self.content_end(segment), self.chain_of(segment)
            for ref in refs:
                clip = ref["clip"]
                if clip["play_at"] < 0 and clip["begin_trim"] > 0 and abs(ref["a"]) <= 1:
                    add("info", segment_id, 0, localized("Lead-in of %1 ms trimmed off before 0", round_half_up(clip["begin_trim"])),
                        localized("WEM %1 plays at %2 with a begin trim of %3 ms, so it is heard from 0. A replacement starts at 0 too: XXAR moves it by the trim and clears the trims.",
                                  clip["src"], fmt_time(clip["play_at"]), round_half_up(clip["begin_trim"])))
                elif ref["a"] < -1:
                    add("warn", segment_id, 0, localized("%1 of audio before the segment start", fmt_short(-ref["a"])),
                        localized("WEM %1 is audible from %2: that part never plays. Move the clip or trim its start.", clip["src"], fmt_time(ref["a"])))
            if segment["entry"] > max(0.0, start) + 1:
                into = [rule_for(playlist, from_segment, to_segment) for from_segment, to_segment in pairs if to_segment == segment_id]
                muted = [rule for rule in into if not rule["pre_entry"]]
                length, intro = fmt_short(segment["entry"] - max(0.0, start)), self.intro_once(playlist)
                if intro and intro["segment"]["id"] == segment_id:
                    add("info", segment_id, 0, localized("Intro of %1 before Entry, played once", length),
                        localized("At the start of the music rule %1 has Play pre-entry on, so the part before the Entry (%2) plays as an intro. "
                                  "When the segment loops into itself rule %3 has it off, so every later pass starts at the Entry. "
                                  "A replacement moves the Entry to the start of the new audio, so the intro would loop too: set the Entry again after replacing.",
                                  intro["start"]["id"], fmt_time(segment["entry"]), intro["loop"]["id"]))
                elif muted:
                    rule_ids = ", ".join(str(i) for i in sorted({rule["id"] for rule in muted}))
                    add("warn", segment_id, segment["entry"], localized("The first %1 never play", length),
                        localized("Entry is at %1, after the audio starts, and rule %2 has Play pre-entry off: each pass starts at the Entry cue. "
                                  "XXAR's Entry follows the clip that plays there, so a replacement moves it to the new start.", fmt_time(segment["entry"]), rule_ids))
                elif into:
                    faded = [rule for rule in into if rule["fade_in"] > 0 and segment["entry"] + rule["fade_in_offset"] > max(0.0, start)]
                    if len(faded) == len(into):
                        rule = faded[0]
                        heard = max(0, -rule["fade_in_offset"])
                        add("info", segment_id, segment["entry"], localized("Pre-entry of %1, muted by the fade-in", length),
                            localized("Rule %1 fades the next pass in over %2 ms starting %3 ms before the Entry, so only that last part of the pre-entry is heard at each loop. "
                                      "At the start of the music the segment plays from 0, so the part before the Entry works as an intro.", rule["id"], rule["fade_in"], heard))
                    else:
                        add("info", segment_id, segment["entry"], localized("Pickup of %1 before Entry", length), localized("Pre-entry is on, so the pickup plays over the end of the previous pass."))
            # A segment with no clip at all is silence the game means, like a pause between songs.
            if refs and segment["exit"] > end + 2:
                if chain:
                    replacement_note = localized(" In a chain a replacement keeps this gap.")
                else:
                    replacement_note = localized(" With a single clip a replacement keeps Exit where it is.")
                add("warn" if segment["exit"] - end > 50 else "info", segment_id, end, localized("%1 of silence before Exit", fmt_short(segment["exit"] - end)),
                    localized("The audio ends at %1 and Exit is at %2: a gap at every loop.", fmt_time(end), fmt_time(segment["exit"])) + replacement_note)
            tail_end = max(end, segment["dur"])
            if tail_end > segment["exit"] + 2:
                cut = [rule_for(playlist, from_segment, to_segment) for from_segment, to_segment in pairs if from_segment == segment_id]
                cut = [rule for rule in cut if not rule["post_exit"]]
                if cut:
                    how = localized("Rule %1 has Play post-exit off, so it is cut at Exit.", ", ".join(str(i) for i in sorted({rule["id"] for rule in cut})))
                else:
                    how = localized("It rings over the next pass while Play post-exit is on.")
                if chain:
                    # The note on the chain tells what a replacement does.
                    xxar = ""
                elif segment["dur"] >= end - 2:
                    xxar = localized(" The segment ends %1 after the Exit cue. When XXAR re-times this segment after a replacement it moves the Exit to the new end, so this post-exit goes away.",
                                     fmt_short(segment["dur"] - segment["exit"]))
                else:
                    xxar = localized(" The audio runs past the end of the segment (a loop with a tail), so a replacement keeps the end and the Exit.")
                add("info", segment_id, segment["exit"], localized("Post-exit of %1 after Exit", fmt_short(tail_end - segment["exit"])), how + xxar)
            if chain:
                add("info", segment_id, chain[1]["a"], localized("Chain of %1 clips", len(chain)), localized("Replacing one moves the clips after it by its change in length, and Exit follows."))
                for previous, following in zip(chain, chain[1:]):
                    overlap = previous["b"] - following["a"]
                    if overlap > 0:
                        add("info", segment_id, following["a"], localized("Crossfade of %1 ms between WEM %2 and WEM %3", round_half_up(overlap), previous["clip"]["src"], following["clip"]["src"]),
                            localized("Up to half of the shorter clip still counts as a chain."))
            else:
                for track_id in segment["tracks"]:
                    track = self.cur["tracks"].get(track_id)
                    if track is None or sub_count(track) != 1:
                        continue
                    spans = sorted((clip_span(clip) for clip in track["clips"] if clip["src"]), key=lambda span: span[0])
                    overlap = max((previous[1] - following[0] for previous, following in zip(spans, spans[1:])), default=0)
                    if overlap > 0:
                        add("warn", segment_id, 0, localized("Clips overlap on track %1", track_id),
                            localized("They overlap by up to %1 ms and are not a chain XXAR re-times, so replacing one does not move the other.", round_half_up(overlap)))
            for track_id in segment["tracks"]:
                track = self.cur["tracks"].get(track_id)
                if track is not None and sub_count(track) > 1:
                    add("warn", segment_id, 0, localized("Track %1 has %2 subtracks (%3)", track_id, sub_count(track), track_type_names()[track["type"]]),
                        localized("One subtrack plays per pass. After a replacement the Exit can move to the end of the new audio, while the other subtracks keep their length, so check the cues by hand."))
        segments_by_source = {}
        for segment_id in segment_ids:
            segment = self.segment(segment_id)
            for track_id in (segment["tracks"] if segment else []):
                for clip in self.cur["tracks"].get(track_id, {"clips": []})["clips"]:
                    segments_by_source.setdefault(clip["src"], [])
                    if segment_id not in segments_by_source[clip["src"]]:
                        segments_by_source[clip["src"]].append(segment_id)
        for source_id, users in segments_by_source.items():
            if source_id and len(users) > 1:
                add("info", users[0], 0, localized("WEM %1 is used by %2 segments", source_id, len(users)),
                    localized("One song split into %1 parts (often intro ×1, then loop ×∞). If you replace the parts with different songs the order stays: the second plays only after the first ends.",
                              len(users)))

        for node, _, _ in iter_tree(playlist["tree"]):
            if node["kind"] != "g":
                continue
            if not node["kids"]:
                add("warn", 0, 0, localized("Group %1 is empty", node["id"]), localized("It plays nothing; add a segment or remove it."))
            if node["rs"] == RS_TYPE_CONTINUOUS_SEQUENCE:
                stuck = next((index for index, child in enumerate(node["kids"]) if loops_forever(child)), -1)
                if 0 <= stuck < len(node["kids"]) - 1:
                    add("warn", 0, 0, localized("Items after a forever loop never play"),
                        localized("In group %1, item %2 loops forever, so the %3 after it are unreachable.", node["id"], node["kids"][stuck]["id"], len(node["kids"]) - 1 - stuck))
        for segment_id in segment_ids:
            segment = self.segment(segment_id)
            for track_id in (segment["tracks"] if segment else []):
                track = self.cur["tracks"].get(track_id)
                if track is None:
                    continue
                listed = track["src_list"]

                def who(clip_index):
                    if len(track["clips"]) > 1:
                        return localized("Clip %1 of track %2", clip_index + 1, track_id)
                    return localized("Track %1", track_id)

                for clip_index, clip in enumerate(track["clips"]):
                    if not clip["src"]:
                        continue
                    wem = self.cur["sources"].get(clip["src"])
                    at = clip_span(clip)[0]
                    if wem is None or wem.get("unknown"):
                        add("warn", segment_id, at, localized("WEM %1 is not in the game or in this draft", clip["src"]),
                            localized("%1 plays it, so the game finds no media for it. Add it with Add WEM… or pick another source.", who(clip_index)))
                    elif clip["src"] not in listed:
                        add("warn", segment_id, at, localized("Track %1 does not load WEM %2", track_id, clip["src"]),
                            localized("%1 plays it, but the track's source list (Advanced of the track) doesn't have it, so the game finds no media for this clip. "
                                      "Add the id to the list or pick a listed WEM.", who(clip_index)))
                    elif wem.get("ms") and abs(wem["ms"] - clip["src_dur"]) > 1:
                        add("info", segment_id, at, localized("Source length %1, but WEM %2 lasts %3", fmt_time(clip["src_dur"]), clip["src"], fmt_time(wem["ms"])),
                            localized("%1 kept the length of its old source when only its id changed. Pick the source again to take the WEM's length.", who(clip_index)))
                for source_id in listed:
                    if not any(clip["src"] == source_id for clip in track["clips"]):
                        add("info", segment_id, 0, localized("Track %1 loads WEM %2, but no clip plays it", track_id, source_id), localized("That entry of its source list only costs memory."))
                if not track["clips"]:
                    add("info", segment_id, 0, localized("Track %1 has no clips", track_id), localized("It plays nothing in this segment."))
                    continue
                for sub in range(sub_count(track)):
                    if any(clip["sub"] == sub for clip in track["clips"]):
                        continue
                    # A Switch track keeps one subtrack per value of its group, so the menu can't remove one.
                    if track["type"] == TRACK_TYPE_SWITCH:
                        remedy = localized("On the values of its group that pick it, the track plays nothing. Move a clip there.")
                    else:
                        remedy = localized("On the passes that pick it, the track plays nothing. Move a clip there or remove the subtrack from the track menu.")
                    add("warn", segment_id, 0, localized("Subtrack %1 of track %2 has no clips", sub + 1, track_id), remedy)
        return sorted(checks, key=lambda check: 0 if check["sev"] == "warn" else 1)

    def source_used(self, source_id: int) -> bool:
        return any(clip["src"] == source_id for track in self.cur["tracks"].values() for clip in track["clips"])

    def change_rows(self) -> list:
        rows = []
        kind_labels = {"segment": localized("SEGMENT"), "track": localized("TRACK"), "playlist": localized("PLAYLIST"), "switch": localized("SWITCH")}
        for index, patch in enumerate(self.cur.get("waiting_patches", [])):
            short = {"segment": "seg", "track": "trk", "playlist": "pl", "switch": "sw"}.get(patch.get("kind"), "id")
            rows.append({"kind": kind_labels.get(patch.get("kind"), localized("OBJECT")), "cls": "", "target": self.pck, "sub": f"bnk {self.bnk} · {short} {patch.get('id')}",
                         "lines": [localized("The game's update took this object out of the bank, so its edit waits in the draft until it comes back.")],
                         "rev": change_rev(self.key, "waiting", index)})
        # The WEM of a piece of music shows on the piece's row, which takes it out with the piece.
        piece_wems = {piece["wem"] for piece in self.pieces().values()}
        for source_id, source in self.cur["sources"].items():
            if source.get("added") and source_id not in piece_wems:
                lines = [localized("%1 (%2)", source.get("name") or source.get("file", ""), fmt_short(source["ms"]))]
                if not self.source_used(source_id):
                    lines.append(localized("Not used by any clip yet"))
                rows.append({"kind": localized("ADD"), "cls": "add", "target": source.get("pck", ""), "sub": localized("new WEM %1", source_id), "lines": lines,
                             "rev": change_rev(self.key, "src", source_id), "wem_id": source_id})
        for playlist_id, piece in self.pieces().items():
            source = self.cur["sources"].get(piece["wem"]) or {}
            lines = [localized("%1 (%2), WEM %3 in %4", piece["name"], fmt_short(piece["ms"]), piece["wem"], source.get("pck", "")),
                     localized("A child of switch %1", piece["switch"])]
            rows.append({"kind": localized("NEW MUSIC"), "cls": "add", "target": self.pck, "sub": f"bnk {self.bnk} · pl {playlist_id}", "lines": lines,
                         "rev": change_rev(self.key, "piece", playlist_id), "wem_id": piece["wem"]})
        for switch_id in self.cur["switches"]:
            if not self.switch_edited(switch_id):
                continue
            switch, original = self.cur["switches"][switch_id], self.orig["switches"][switch_id]
            lines = []
            if switch["mode"] != original["mode"]:
                lines.append(localized("Mode %1 → %2", switch_mode_names()[original["mode"]], switch_mode_names()[switch["mode"]]))
            if switch["continue_playback"] != original["continue_playback"]:
                lines.append(localized("Keep playing on a change: %1 → %2", on_off(original["continue_playback"]), on_off(switch["continue_playback"])))
            if len(switch["arguments"]) != len(original["arguments"]):
                lines.append(localized("Groups %1 → %2", len(original["arguments"]), len(switch["arguments"])))
            else:
                for position, (old, new) in enumerate(zip(original["arguments"], switch["arguments"])):
                    if old["group_id"] != new["group_id"]:
                        lines.append(localized("Group %1: %2 → %3", position + 1, old["group_id"], new["group_id"]))
                    elif old != new:
                        lines.append(localized("Group %1: kind changed", position + 1))
            # A path's values follow the groups, so they compare only while the groups are the same.
            if len(switch["paths"]) != len(original["paths"]):
                lines.append(localized("Paths %1 → %2", len(original["paths"]), len(switch["paths"])))
            elif switch["arguments"] == original["arguments"] and switch["paths"] != original["paths"]:
                original_targets = {tuple(path["keys"]): path for path in original["paths"]}
                changed = [path for path in switch["paths"] if original_targets.get(tuple(path["keys"])) != path]
                removed = len({tuple(path["keys"]) for path in original["paths"]} - {tuple(path["keys"]) for path in switch["paths"]})
                lines.append(localized("Paths: %1 changed or added, %2 removed", len(changed), removed))
            if switch["rules"] != original["rules"]:
                if len(switch["rules"]) != len(original["rules"]):
                    lines.append(localized("Transition rules %1 → %2", len(original["rules"]), len(switch["rules"])))
                else:
                    lines.append(localized("Transition rules changed"))
            rows.append({"kind": localized("SWITCH"), "cls": "", "target": self.pck, "sub": f"bnk {self.bnk} · sw {switch_id}", "lines": lines,
                         "rev": change_rev(self.key, "sw", switch_id)})
        for playlist in self.cur["playlists"].values():
            if not self.playlist_edited(playlist["id"]):
                continue
            lines = []
            current = {node["id"]: (node, parent) for node, parent, _ in iter_tree(playlist["tree"])}
            original = {node["id"]: (node, parent) for node, parent, _ in iter_tree(self.orig_playlist(playlist["id"])["tree"])}
            for item_id, (node, parent) in original.items():
                if item_id not in current:
                    lines.append(localized("Removed %1", self.item_label(node)))
            for item_id, (node, parent) in current.items():
                if item_id not in original:
                    lines.append(localized("Added %1", self.item_label(node)))
                    continue
                old, old_parent = original[item_id]
                name = self.item_label(node)
                if node["kind"] == "g" and old["rs"] != node["rs"]:
                    lines.append(f"{name}: {rs_names()[old['rs']]} → {rs_names()[node['rs']]}")
                if old["loop"] != node["loop"]:
                    lines.append(f"{name}: {loop_text(old['loop'])} → {loop_text(node['loop'])}")
                if old["weight"] != node["weight"]:
                    if old_parent and parent:
                        lines.append(localized("%1: chance %2% → %3%", name, chance_percent(old_parent, old), chance_percent(parent, node)))
                    else:
                        lines.append(localized("%1: weight %2 → %3", name, old["weight"], node["weight"]))
                if node["kind"] == "g" and old["avoid"] != node["avoid"]:
                    lines.append(localized("%1: avoid repeat %2 → %3", name, old["avoid"], node["avoid"]))
                if node["kind"] == "g" and old["shuffle"] != node["shuffle"]:
                    lines.append(localized("%1: shuffle %2 → %3", name, on_off(old["shuffle"]), on_off(node["shuffle"])))
                for key in ("loop_min", "loop_max"):
                    if old[key] != node[key]:
                        lines.append(f"{name}: {item_field_labels()[key]} {old[key]} → {node[key]}")
                if old["use_weight"] != node["use_weight"]:
                    lines.append(localized("%1: use weight %2 → %3", name, on_off(old["use_weight"]), on_off(node["use_weight"])))
                if (old_parent or {}).get("id") != (parent or {}).get("id"):
                    lines.append(localized("%1: moved to Group %2", name, parent["id"] if parent else "?"))
                if node["kind"] == "g":
                    old_ids, new_ids = [child["id"] for child in old["kids"]], [child["id"] for child in node["kids"]]
                    if sorted(old_ids) == sorted(new_ids) and old_ids != new_ids:
                        lines.append(localized("%1: items reordered", name))
            original_playlist = self.orig_playlist(playlist["id"])
            rules_before = {rule["id"]: rule for rule in original_playlist["rules"]}

            def value_text(key, value):
                if key == "exit_at":
                    names = exit_at_names()
                    return names[value] if 0 <= value < len(names) else str(value)
                if key == "sync_to":
                    names = sync_to_names()
                    return names[value] if 0 <= value < len(names) else str(value)
                if key == "jump_type":
                    names = jump_names()
                    return names[value] if 0 <= value < len(names) else str(value)
                if key.startswith("curve") or key.startswith("trans_curve"):
                    return curve_name(value)
                if isinstance(value, bool):
                    return on_off(value)
                if key in ("from_ids", "to_ids"):
                    return rule_end_text(value)
                if key in ("trans_seg", "jump_to") and not value:
                    return localized("none")
                return str(value)

            for rule in playlist["rules"]:
                old = rules_before.get(rule["id"])
                if old is None:
                    lines.append(localized("Added rule %1 (%2 → %3)", rule["id"], rule_end_text(rule["from_ids"]), rule_end_text(rule["to_ids"])))
                    continue
                for key in rule:
                    if key not in ("id", "has_transition") and old.get(key) != rule[key]:
                        lines.append(localized("Rule %1: %2 %3 → %4", rule["id"], rule_field_labels().get(key, key), value_text(key, old.get(key)), value_text(key, rule[key])))
            for old in original_playlist["rules"]:
                if not any(rule["id"] == old["id"] for rule in playlist["rules"]):
                    lines.append(localized("Removed rule %1 (%2 → %3)", old["id"], rule_end_text(old["from_ids"]), rule_end_text(old["to_ids"])))
            kept = [rule["id"] for rule in original_playlist["rules"] if any(r["id"] == rule["id"] for r in playlist["rules"])]
            if kept != [rule["id"] for rule in playlist["rules"] if rule["id"] in rules_before]:
                lines.append(localized("Rule order changed"))
            rows.append({"kind": localized("PLAYLIST"), "cls": "", "target": self.pck, "sub": f"bnk {self.bnk} · pl {playlist['id']}", "lines": lines,
                         "rev": change_rev(self.key, "pl", playlist["id"])})
        for segment in self.cur["segments"].values():
            if not self.segment_edited(segment["id"]):
                continue
            old, lines = self.orig["segments"][segment["id"]], []
            if old["entry"] != segment["entry"]:
                lines.append(localized("Entry %1 → %2", fmt_time(old["entry"]), fmt_time(segment["entry"])))
            if old["exit"] != segment["exit"]:
                lines.append(localized("Exit %1 → %2", fmt_time(old["exit"]), fmt_time(segment["exit"])))
            if (old["tempo"], old["sig_n"], old["sig_d"]) != (segment["tempo"], segment["sig_n"], segment["sig_d"]):
                lines.append(localized("Tempo %1 %2/%3 → %4 %5/%6", f"{old['tempo']:g}", old["sig_n"], old["sig_d"], f"{segment['tempo']:g}", segment["sig_n"], segment["sig_d"]))
            # A Duration that follows a moved Exit is told by the Exit line, unless the Exit stayed.
            if old["dur"] != segment["dur"] and (segment["dur"] != segment["exit"] or old["exit"] == segment["exit"]):
                lines.append(localized("Duration %1 → %2", fmt_time(old["dur"]), fmt_time(segment["dur"])))
            if (old["grid_period"], old["grid_offset"]) != (segment["grid_period"], segment["grid_offset"]):
                lines.append(localized("Grid %1 / %2 ms → %3 / %4 ms", fmt_ms(old["grid_period"] or bar_ms(old)), fmt_ms(old["grid_offset"]),
                                       fmt_ms(segment["grid_period"] or bar_ms(segment)), fmt_ms(segment["grid_offset"])))
            if old["meter_override"] != segment["meter_override"]:
                lines.append(localized("Own tempo %1", on_off(segment["meter_override"])))
            if old["cues"] != segment["cues"]:
                if segment["cues"]:
                    cue_text = ", ".join(f"{cue['name']} {fmt_time(cue['ms'])}" for cue in segment["cues"])
                else:
                    cue_text = localized("none")
                lines.append(localized("Custom cues: %1", cue_text))
            rows.append({"kind": localized("SEGMENT"), "cls": "", "target": self.pck, "sub": f"bnk {self.bnk} · seg {segment['id']}", "lines": lines,
                         "rev": change_rev(self.key, "seg", segment["id"])})
        for track in self.cur["tracks"].values():
            if not self.track_edited(track["id"]):
                continue
            old, lines = self.orig["tracks"][track["id"]], []
            if track["type"] != old["type"]:
                lines.append(localized("Track type %1 → %2", track_type_names()[old["type"]], track_type_names()[track["type"]]))
            if track["src_list"] != old["src_list"]:
                lines.append(localized("Source list %1 → %2", ", ".join(map(str, old["src_list"])) or localized("empty"), ", ".join(map(str, track["src_list"])) or localized("empty")))
            if track["vol"] != old["vol"]:
                before = localized("none") if old["vol"] is None else f"{old['vol']:.1f} dB"
                after = localized("none") if track["vol"] is None else f"{track['vol']:.1f} dB"
                inserted = localized(" (inserted on apply)") if old["vol"] is None and track["vol"] is not None else ""
                lines.append(localized("Volume %1 → %2", before, after) + inserted)
            for clip_index, clip in enumerate(track["clips"]):
                old_clip = old["clips"][clip_index] if clip_index < len(old["clips"]) else None
                tag = localized("Clip %1: ", clip_index + 1) if len(track["clips"]) > 1 else ""
                if old_clip is None:
                    lines.append(tag + localized("added: WEM %1, subtrack %2", clip["src"], clip["sub"] + 1))
                    continue
                if clip["src"] != old_clip["src"]:
                    lines.append(tag + localized("source %1 → %2", old_clip["src"], clip["src"]))
                if clip["play_at"] != old_clip["play_at"]:
                    lines.append(tag + localized("play at %1 → %2", fmt_time(old_clip["play_at"]), fmt_time(clip["play_at"])))
                if (clip["begin_trim"], clip["end_trim"]) != (old_clip["begin_trim"], old_clip["end_trim"]):
                    lines.append(tag + localized("trims %1 / %2 → %3 / %4", fmt_time(old_clip["begin_trim"]), fmt_time(old_clip["end_trim"]), fmt_time(clip["begin_trim"]), fmt_time(clip["end_trim"])))
                if clip["src_dur"] != old_clip["src_dur"]:
                    lines.append(tag + localized("source length %1 → %2", fmt_time(old_clip["src_dur"]), fmt_time(clip["src_dur"])))
                if clip["sub"] != old_clip["sub"]:
                    lines.append(tag + localized("subtrack %1 → %2", old_clip["sub"] + 1, clip["sub"] + 1))

                def fade_text(ms, curve):
                    return f"{fmt_ms(ms)} ms {curve_name(curve)}" if ms else localized("none")

                if (clip["fade_in"], clip["curve_in"]) != (old_clip["fade_in"], old_clip["curve_in"]):
                    lines.append(tag + localized("fade in %1 → %2", fade_text(old_clip["fade_in"], old_clip["curve_in"]), fade_text(clip["fade_in"], clip["curve_in"])))
                if (clip["fade_out"], clip["curve_out"]) != (old_clip["fade_out"], old_clip["curve_out"]):
                    lines.append(tag + localized("fade out %1 → %2", fade_text(old_clip["fade_out"], old_clip["curve_out"]), fade_text(clip["fade_out"], clip["curve_out"])))
                if clip.get("automations", []) != old_clip.get("automations", []):
                    lines.append(tag + localized("volume and filter curves changed"))
            if len(track["clips"]) < len(old["clips"]):
                lines.append(localized("Clips %1 → %2", len(old["clips"]), len(track["clips"])))
            # A subtrack removed with no clip of its own changes nothing else.
            if sub_count(track) != sub_count(old):
                lines.append(localized("Subtracks %1 → %2", sub_count(old), sub_count(track)))
            rows.append({"kind": localized("TRACK"), "cls": "", "target": self.pck, "sub": f"bnk {self.bnk} · trk {track['id']}", "lines": lines,
                         "rev": change_rev(self.key, "trk", track["id"])})
        return rows

    def revert_change(self, kind: str, object_id: int):
        if kind == "waiting":
            del self.cur["waiting_patches"][object_id]
            if not self.cur["waiting_patches"]:
                del self.cur["waiting_patches"]
        if kind == "sw":
            self.cur["switches"][object_id] = copy.deepcopy(self.orig["switches"][object_id])
        if kind == "pl":
            playlist, original = self.playlist(object_id), self.orig_playlist(object_id)
            playlist["tree"] = copy.deepcopy(original["tree"])
            playlist["rules"] = copy.deepcopy(original["rules"])
        elif kind == "seg":
            self.cur["segments"][object_id] = copy.deepcopy(self.orig["segments"][object_id])
        elif kind == "trk":
            self.cur["tracks"][object_id] = copy.deepcopy(self.orig["tracks"][object_id])
        elif kind == "piece":
            # The piece goes with its objects and its place among the switch's children, and the paths that played it play nothing.
            piece = self.pieces().get(object_id)
            if piece is None:
                return
            del self.cur["pieces"][object_id]
            if not self.cur["pieces"]:
                del self.cur["pieces"]
            self.cur["playlists"].pop(object_id, None)
            self.cur["segments"].pop(piece["segment"], None)
            self.cur["tracks"].pop(piece["track"], None)
            switch = self.cur["switches"].get(piece["switch"])
            if switch is not None and "children" in switch:
                switch["children"] = [child for child in switch["children"] if child != object_id]
                for path in switch.get("paths", []):
                    if path["target"] == object_id:
                        path["target"] = 0
            if not self.source_used(piece["wem"]):
                self.cur["sources"].pop(piece["wem"], None)
        elif kind == "src":
            self.cur["sources"].pop(object_id, None)
            for track in list(self.cur["tracks"].values()):
                if not any(clip["src"] == object_id for clip in track["clips"]) and object_id not in track["src_list"]:
                    continue
                segment = self.segment_of_track(track["id"])
                if segment is not None:
                    self.restore_segment(segment["id"])
                elif track["id"] in self.orig["tracks"]:
                    self.cur["tracks"][track["id"]] = copy.deepcopy(self.orig["tracks"][track["id"]])

    def restore_segment(self, segment_id: int):
        # A segment with every track of it back to the game's, since a replaced WEM moves its cues and the other clips of its chain.
        # A segment of a new piece has no game copy, so it goes back to how the piece was made.
        original = self.orig if segment_id in self.orig["segments"] else self.piece_objects
        for track_id in original["segments"][segment_id]["tracks"]:
            if track_id in original["tracks"]:
                self.cur["tracks"][track_id] = copy.deepcopy(original["tracks"][track_id])
        self.cur["segments"][segment_id] = copy.deepcopy(original["segments"][segment_id])

    def snapshot(self) -> bytes:
        return pickle.dumps(self.cur, protocol=pickle.HIGHEST_PROTOCOL)

    def restore(self, data: bytes):
        self.cur = pickle.loads(data)

    def new_item_id(self, rng: random.Random) -> int:
        used = {node["id"] for playlist in self.cur["playlists"].values() for node, _, _ in iter_tree(playlist["tree"])}
        while True:
            candidate = 1000000000 + rng.randrange(3000000000)
            if candidate not in used:
                return candidate

    def cue_filter_text(self, cue_hash: int) -> str:
        # Cue filters store the hash of a custom cue name, so the name shows when a cue of this bank has it.
        if not cue_hash:
            return ""
        for segment in self.cur["segments"].values():
            for cue in segment["cues"]:
                if cue["name"] and fnv1_hash(cue["name"]) == cue_hash:
                    return cue["name"]
        return str(cue_hash)
