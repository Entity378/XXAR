import copy
import random
import re
from collections import deque
from pathlib import Path

from src.gui.bridges.hirc_editor_model import (
    F32_MAX,
    METER_RANGES,
    RS_SHORT,
    RULE_DEFAULTS,
    UNDO_DEPTH,
    BNKDraft,
    bnk_label,
    join_bnk_key,
    change_rev,
    added_source,
    bar_ms,
    beat_ms,
    chance_percent,
    clamp,
    copy_model,
    created_piece_objects,
    curve_names,
    exit_at_names,
    find_item,
    fmt_short,
    fmt_time,
    item_field_labels,
    iter_tree,
    jump_names,
    round_half_up,
    round_time,
    loop_text,
    new_rule,
    number_in_range,
    number_text,
    parse_number,
    parse_wem_id,
    rare_rule_field_labels,
    rs_names,
    rule_end_text,
    rule_field_labels,
    rule_for,
    same_as_game,
    split_change_rev,
    sub_count,
    switch_mode_names,
    sync_to_names,
    track_type_names,
    typed_curve_volume,
)
from src.gui.bridges.hirc_music_cards import column, field, table
from src.gui.bridges.hirc_music_library import load_bnk_draft, read_bnk_bytes
from src.gui.bridges.hirc_state_triggers import STATE_EDITS_KEY, parse_name_or_id
from src.gui.bridges.hirc_switch_model import GROUP_TYPE_STATE, GROUP_TYPE_SWITCH, move_argument
from src.settings.config_manager import get_game_hirc_draft_wem_dir
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.hirc_objects import TRACK_TYPE_SWITCH
from src.wwise.hirc_music_bnk import (
    ANY_OBJECT_ID,
    CURVE_LINEAR,
    JUMP_TO_ITEM,
    MAX_LOOP_COUNT,
    METER_KEYS,
    RS_TYPE_CONTINUOUS_RANDOM,
    RS_TYPE_LEAF,
    VOLUME_AUTOMATION,
    clip_span,
    fnv1_hash,
    iter_hirc_objects,
    patch_source_ids,
    tree_leaves,
)
from src.wwise.hirc_music_pieces import PIECE_KIND
from src.wwise.hirc_switch_edits import ANY_KEY, INNER_NODE_PROBABILITY, INNER_NODE_WEIGHT, MODE_BEST_MATCH, MODE_WEIGHTED

logger = get_logger(__name__)

DRAFT_VERSION = 2
PICKER_ROW_LIMIT = 400
WAITING_BNKS_KEY = "waiting"


class WaitingBNKs:
    def __init__(self):
        self.entries = []

    def snapshot(self) -> list:
        return copy.deepcopy(self.entries)

    def restore(self, entries: list):
        self.entries = copy.deepcopy(entries)

    def reset_edits(self) -> bool:
        if not self.entries:
            return False
        self.entries = []
        return True


def segment_key_labels() -> dict:
    return {"entry": localized("Entry"), "exit": localized("Exit"), "dur": localized("Duration"), "grid_period": localized("Grid period"),
            "grid_offset": localized("Grid offset")}


def clip_key_labels() -> dict:
    return {"play_at": localized("Play at"), "begin_trim": localized("Begin trim"), "end_trim": localized("End trim"), "fade_in": localized("Fade in"),
            "fade_out": localized("Fade out"), "curve_in": localized("Fade-in curve"), "curve_out": localized("Fade-out curve"), "sub": localized("Subtrack")}


def row_names(name: str, object_id: int, fallback: str) -> tuple:
    # A row's name and the line under it; a name that holds the object's own id is the scan's fallback, in whatever language it ran.
    # That one shows as this language's fallback, alone.
    if re.search(rf"\b{object_id}\b", name):
        return fallback, ""
    return name, fallback


def new_group(item_id: int, kids: list) -> dict:
    return {"id": item_id, "kind": "g", "rs": 0, "loop": 1, "loop_min": 0, "loop_max": 0, "weight": 50.0, "use_weight": False,
            "avoid": 0, "shuffle": False, "kids": kids}


def track_takes_audio(track: dict) -> bool:
    # A Switch track ties each subtrack to a value of its group, so one with no clips takes no audio, as it takes no new subtrack.
    return bool(track["clips"]) or track["type"] != TRACK_TYPE_SWITCH


class EditorSession:
    def __init__(self, game_id: str):
        self.game_id = game_id
        self.library_loaded = False
        self.summaries = []
        self.summary_by_key = {}
        self.bnks = {}
        self.waiting_bnks = WaitingBNKs()
        self.media_index = {}
        self.original_ids = set()
        self.object_bnks = {}
        self.music_pcks = []
        self.names = {}
        self.game_files = []
        self.undo_stack = deque(maxlen=UNDO_DEPTH)
        self.redo_stack = []
        # Other parts of the page whose edits share this history, by a key that is never a bank's: each has snapshot, restore and reset_edits.
        self.history_parts = {WAITING_BNKS_KEY: self.waiting_bnks}
        self.rng = random.Random()
        self.bnk_key = None
        self.page = "playlist"
        self.switch_id = None
        self.properties_target = "container"
        self.playlist_id = None
        self.segment_id = None
        self.item_id = None
        self.clip_ref = None
        self.cue_index = {}
        self.source_index = {}
        self.loops_before_infinite = {}
        self.meters_before_inherited = {}
        self.open_bnks = set()
        self.closed_switches = set()
        self.query = ""
        self.filter = "all"
        self.status = ""

    def set_library(self, library: dict):
        self.library_loaded = True
        self.game_files = library["game_files"]
        self.summaries = library["summaries"]
        self.summary_by_key = {summary["key"]: summary for summary in self.summaries}
        self.media_index = library["media_index"]
        self.original_ids = library["original_ids"]
        self.object_bnks = library.get("object_bnks", {})
        self.music_pcks = library["music_pcks"]
        self.names = library["names"]

    def bnk(self) -> BNKDraft:
        return self.bnks.get(self.bnk_key)

    def ensure_bnk(self, key: str) -> BNKDraft:
        if key not in self.bnks:
            self.bnks[key] = load_bnk_draft(self.summary_by_key[key], self.names, self.media_index)
        return self.bnks[key]

    def playlist(self) -> dict:
        bnk = self.bnk()
        return bnk.playlist(self.playlist_id) if bnk else None

    def segment(self) -> dict:
        bnk = self.bnk()
        return bnk.segment(self.segment_id) if bnk and self.segment_id is not None else None

    def select_first_playlist(self):
        for summary in self.summaries:
            if summary["playlists"]:
                self.select_playlist(summary["key"], summary["playlists"][0]["id"])
                return

    def first_leaf(self, bnk: BNKDraft, playlist: dict):
        return next((leaf for leaf in tree_leaves(playlist["tree"]) if bnk.segment(leaf["seg"]) is not None), None)

    def select_playlist(self, key: str, playlist_id: int):
        bnk = self.ensure_bnk(key)
        playlist = bnk.playlist(playlist_id)
        if playlist is None:
            return
        self.bnk_key = key
        self.open_bnks.add(key)
        self.page = "playlist"
        self.switch_id = None
        self.properties_target = "container"
        self.playlist_id = playlist_id
        first = self.first_leaf(bnk, playlist)
        self.item_id = first["id"] if first else playlist["tree"]["id"]
        self.segment_id = first["seg"] if first else None
        self.clip_ref = None

    def open_segment(self, segment_id: int):
        if self.segment_id != segment_id:
            self.segment_id = segment_id
            self.clip_ref = None

    def after_model_change(self):
        playlist, bnk = self.playlist(), self.bnk()
        if playlist is None or bnk is None:
            return
        in_playlist = {leaf["seg"] for leaf in tree_leaves(playlist["tree"])} | {rule["trans_seg"] for rule in playlist["rules"] if rule["trans_seg"]}
        if self.segment_id is None or bnk.segment(self.segment_id) is None or (self.page == "playlist" and self.segment_id not in in_playlist):
            first = self.first_leaf(bnk, playlist)
            self.open_segment(first["seg"] if first else None)
        if find_item(playlist["tree"], self.item_id) is None:
            self.item_id = playlist["tree"]["id"]

    def edit(self, label: str, change, bnk: BNKDraft = None) -> bool:
        bnk = bnk or self.bnk()
        if bnk is None:
            return False
        before = bnk.snapshot()
        try:
            change(bnk)
        except Exception:
            bnk.restore(before)
            raise
        if bnk.snapshot() == before:
            return False
        self.push_undo([(bnk.key, before)])
        self.after_model_change()
        if label:
            self.status = label
        return True

    def push_undo(self, snapshots: list):
        # One entry holds every bank a single operation changed, so a Reset All comes back with one Undo.
        self.undo_stack.append(snapshots)
        self.redo_stack = []

    def step_history(self, from_stack: list, to_stack: list, status: str) -> bool:
        if not from_stack:
            return False
        snapshots = from_stack.pop()
        to_stack.append([(key, self.history_part(key).snapshot()) for key, _ in snapshots])
        for key, data in snapshots:
            self.history_part(key).restore(data)
        self.after_model_change()
        self.status = status
        return True

    def history_part(self, key: str):
        return self.history_parts.get(key) or self.bnks[key]

    def undo(self) -> bool:
        return self.step_history(self.undo_stack, self.redo_stack, localized("Undone."))

    def redo(self) -> bool:
        return self.step_history(self.redo_stack, self.undo_stack, localized("Redone."))

    def selected_clip(self):
        bnk, segment = self.bnk(), self.segment()
        if bnk is None or segment is None:
            return None, None
        if self.clip_ref is not None:
            track_id, clip_index = self.clip_ref
            track = bnk.track(track_id)
            if track is not None and track_id in segment["tracks"] and clip_index < len(track["clips"]):
                return track, clip_index
        for track_id in segment["tracks"]:
            track = bnk.track(track_id)
            if track is not None and track["clips"]:
                self.clip_ref = (track_id, 0)
                return track, 0
        if segment["tracks"] and bnk.track(segment["tracks"][0]) is not None:
            self.clip_ref = (segment["tracks"][0], 0)
            return bnk.track(segment["tracks"][0]), None
        return None, None

    def object_edits(self) -> set:
        part = self.history_parts.get("objects")
        return part.edited_ids() if part else set()

    def matches(self, search_text: str, edited: bool) -> bool:
        if self.filter == "edited" and not edited:
            return False
        query = self.query.strip().lower()
        return not query or query in search_text

    def segment_edited(self, key: str, segment_id: int) -> bool:
        bnk = self.bnks.get(key)
        if segment_id in self.object_edits():
            return True
        if bnk is None or bnk.segment(segment_id) is None:
            return False
        return bnk.segment_edited(segment_id) or any(bnk.track_edited(track_id) or track_id in self.object_edits()
                                                      for track_id in bnk.segment(segment_id)["tracks"])

    def switch_edited(self, key: str, switch_id: int) -> bool:
        bnk = self.bnks.get(key)
        return switch_id in self.object_edits() or (bnk is not None and bnk.switch_edited(switch_id))

    def music_rows(self) -> list:
        rows = []
        searching = bool(self.query.strip()) or self.filter != "all"
        for summary in self.summaries:
            key = summary["key"]
            bnk = self.bnks.get(summary["key"])
            object_edits = self.object_edits()
            if bnk is None:
                playlists = summary["playlists"]
                edited = {playlist["id"] for playlist in summary["playlists"] if playlist["id"] in object_edits}
            else:
                playlists = bnk.playlist_entries()
                edited = {playlist["id"] for playlist in bnk.cur["playlists"].values() if bnk.playlist_touched(playlist) or playlist["id"] in object_edits}
            switches = summary["switches"]
            segments = summary.get("segments", [])
            visible = [playlist for playlist in playlists if self.matches(playlist["search"], playlist["id"] in edited)]
            visible_segments = {segment["id"] for segment in segments if self.matches(segment["search"], self.segment_edited(key, segment["id"]))}
            matching_switches = {switch["id"] for switch in switches if self.matches(switch["search"], self.switch_edited(key, switch["id"]))}
            if searching and not visible and not visible_segments and not matching_switches:
                continue
            is_open = key in self.open_bnks or searching
            if len(playlists) == 1:
                parts = [localized("%1 playlist", len(playlists))]
            else:
                parts = [localized("%1 playlists", len(playlists))]
            if len(switches) == 1:
                parts.append(localized("%1 switch", len(switches)))
            else:
                parts.append(localized("%1 switches", len(switches)))
            if summary.get("copies"):
                if len(summary["copies"]) == 1:
                    parts.append(localized("1 more copy"))
                else:
                    parts.append(localized("%1 more copies", len(summary["copies"])))
            rows.append({"kind": "bnk", "key": key, "id": 0, "label": bnk_label(key), "sub": " · ".join(parts),
                         "open": is_open, "on": False, "edited": bool(edited), "top": False, "depth": 0, "expandable": True})
            if not is_open:
                continue
            visible_ids = {playlist["id"] for playlist in visible}
            playlists_by_id = {playlist["id"]: playlist for playlist in playlists}
            segments_by_id = {segment["id"]: segment for segment in segments}
            child_switches = {}
            for switch in switches:
                child_switches.setdefault(switch["path"][0] if switch["path"] else 0, []).append(switch)
            shown = {"ids": visible_ids, "segments": visible_segments, "switches": matching_switches}
            for switch in child_switches.get(0, []):
                self.add_switch_rows(rows, key, switch, child_switches, playlists_by_id, segments_by_id, shown, edited, searching, 1)
            rows.extend(self.playlist_row(key, playlist, edited, True, 1) for playlist in visible if not playlist["sw"])
            rows.extend(self.segment_row(key, segments_by_id[segment_id], 1) for segment_id in segments_by_id
                        if segments_by_id[segment_id]["top"] and segment_id in visible_segments)
            if len(rows) and rows[-1]["kind"] == "bnk":
                rows.append({"kind": "empty", "key": key, "id": 0, "label": localized("No music here matches this filter."), "sub": "",
                             "open": False, "on": False, "edited": False, "top": False, "depth": 1})
        if searching and not rows:
            if self.query.strip():
                empty_label = localized("No music matches this search.")
            else:
                empty_label = localized("No music is edited yet.")
            rows.append({"kind": "empty", "key": "", "id": 0, "sub": "", "open": False, "on": False, "edited": False, "top": False, "depth": 0,
                         "label": empty_label})
        return rows

    def add_switch_rows(self, rows: list, key: str, switch: dict, child_switches: dict, playlists_by_id: dict, segments_by_id: dict, shown: dict,
                        edited: set, searching: bool, depth: int):
        if not self.switch_shows(key, switch, child_switches, shown):
            return
        switch_open = searching or (key, switch["id"]) not in self.closed_switches
        child_ids = self.switch_child_ids(key, switch)
        children_shown = len(child_ids) + len(switch.get("segments", [])) + len(child_switches.get(switch["id"], []))
        children_total = switch["total"] + len(child_ids) - len(switch["kids"])
        if children_shown == children_total and children_total == 1:
            children_text = localized("1 child")
        elif children_shown == children_total:
            children_text = localized("%1 children", children_total)
        elif children_total == 1:
            children_text = localized("%1 of its %2 child", children_shown, children_total)
        else:
            children_text = localized("%1 of its %2 children", children_shown, children_total)
        rows.append({"kind": "switch", "key": key, "id": switch["id"], "label": localized("Switch %1", switch["id"]), "sub": children_text,
                     "open": switch_open, "on": self.page == "switch" and key == self.bnk_key and switch["id"] == self.switch_id,
                     "edited": self.switch_edited(key, switch["id"]), "top": False, "depth": depth, "expandable": True})
        if not switch_open:
            return
        for child in child_switches.get(switch["id"], []):
            self.add_switch_rows(rows, key, child, child_switches, playlists_by_id, segments_by_id, shown, edited, searching, depth + 1)
        rows.extend(self.playlist_row(key, playlists_by_id[child_id], edited, False, depth + 1) for child_id in child_ids if child_id in shown["ids"] and child_id in playlists_by_id)
        rows.extend(self.segment_row(key, segments_by_id[segment_id], depth + 1) for segment_id in switch.get("segments", [])
                    if segment_id in shown["segments"] and segment_id in segments_by_id)

    def switch_child_ids(self, key: str, switch: dict) -> list:
        bnk = self.bnks.get(key)
        pieces = []
        if bnk:
            pieces = [playlist_id for playlist_id, piece in bnk.pieces().items() if piece["switch"] == switch["id"]]
        return list(switch["kids"]) + pieces

    def switch_shows(self, key: str, switch: dict, child_switches: dict, shown: dict) -> bool:
        return (switch["id"] in shown["switches"] or any(child_id in shown["ids"] for child_id in self.switch_child_ids(key, switch))
                or any(segment_id in shown["segments"] for segment_id in switch.get("segments", []))
                or any(self.switch_shows(key, child, child_switches, shown) for child in child_switches.get(switch["id"], [])))

    def toggle_switch(self, key: str, switch_id: int):
        if (key, switch_id) in self.closed_switches:
            self.closed_switches.discard((key, switch_id))
        else:
            self.closed_switches.add((key, switch_id))

    def open_switch_chain(self, key: str, switch_id: int):
        summary = self.summary_by_key.get(key, {})
        switch = next((entry for entry in summary.get("switches", []) if entry["id"] == switch_id), None)
        chain = [switch_id] + (switch["path"] if switch else [])
        self.closed_switches -= {(key, chain_id) for chain_id in chain}

    def playlist_row(self, key: str, playlist: dict, edited: set, top: bool, depth: int = 1) -> dict:
        label, sub = row_names(playlist["name"], playlist["id"], localized("Playlist %1", playlist["id"]))
        return {"kind": "playlist", "key": key, "id": playlist["id"], "label": label, "sub": sub,
                "open": False, "on": self.page == "playlist" and key == self.bnk_key and playlist["id"] == self.playlist_id,
                "edited": playlist["id"] in edited, "top": top, "depth": depth}

    def segment_row(self, key: str, segment: dict, depth: int) -> dict:
        bnk = self.bnks.get(key)
        if bnk is not None and bnk.segment(segment["id"]) is not None:
            name = bnk.seg_label(segment["id"])
        else:
            name = segment["name"]
        label, sub = row_names(name, segment["id"], localized("Segment %1", segment["id"]))
        return {"kind": "segment", "key": key, "id": segment["id"], "label": label, "sub": sub,
                "open": False, "on": self.page == "segment" and key == self.bnk_key and segment["id"] == self.segment_id,
                "edited": self.segment_edited(key, segment["id"]), "top": segment["top"], "depth": depth, "icon": "segment"}

    def toggle_bnk(self, key: str):
        if key in self.open_bnks:
            self.open_bnks.discard(key)
        else:
            self.open_bnks.add(key)

    def tree_rows(self) -> list:
        bnk, playlist = self.bnk(), self.playlist()
        # A new piece's playlist has no game copy, so its own tree is what its items were.
        baseline = bnk.orig_playlist(playlist["id"]) or playlist
        original_by_id = {node["id"]: (node, parent) for node, parent, _ in iter_tree(baseline["tree"])}
        rows = []
        for node, parent, depth in iter_tree(playlist["tree"]):
            if node["id"] not in original_by_id:
                was = localized("new")
            else:
                old, old_parent = original_by_id[node["id"]]
                bits = []
                if node["kind"] == "g" and old["rs"] != node["rs"]:
                    bits.append(RS_SHORT[old["rs"]])
                if old["loop"] != node["loop"]:
                    bits.append(loop_text(old["loop"]))
                if (old["weight"] or 0) != (node["weight"] or 0) and old_parent:
                    bits.append(f"{chance_percent(old_parent, old)}%")
                if node["kind"] == "g" and (old["avoid"] != node["avoid"] or old["shuffle"] != node["shuffle"]):
                    bits.append(localized("options"))
                if old_parent and old_parent["id"] != (parent or {}).get("id"):
                    bits.append(localized("moved"))
                was = localized("was %1", " ".join(bits)) if bits else ""
            in_random = bool(parent) and parent["rs"] >= RS_TYPE_CONTINUOUS_RANDOM
            row = {"id": node["id"], "kind": node["kind"], "depth": depth, "is_root": parent is None, "loop": node["loop"],
                   "selected": node["id"] == self.item_id, "was": was,
                   "in_random": in_random, "chance": chance_percent(parent, node) if in_random else 0,
                   "chance_enabled": in_random and len(parent["kids"]) > 1}
            if node["kind"] == "g":
                item_count = len(node["kids"])
                if item_count == 1:
                    item_label = localized("%1 item", item_count)
                else:
                    item_label = localized("%1 items", item_count)
                row.update({"label": item_label, "rs": node["rs"], "seg": 0,
                            "color": "", "show_subopts": node["rs"] >= RS_TYPE_CONTINUOUS_RANDOM, "avoid": node["avoid"],
                            "shuffle": node["shuffle"], "missing": False})
            else:
                row.update({"label": bnk.seg_label(node["seg"]), "rs": RS_TYPE_LEAF, "seg": node["seg"], "color": bnk.seg_color(node["seg"]),
                            "seg_text": "" if bnk.seg_label_is_id(node["seg"]) else localized("seg %1", node["seg"]),
                            "show_subopts": False, "avoid": 0, "shuffle": False, "missing": bnk.segment(node["seg"]) is None})
            rows.append(row)
        return rows

    def rule_views(self) -> list:
        bnk, container = self.bnk(), self.rule_container()
        looping = None
        if self.page == "playlist" and container["rules"]:
            looping = rule_for(container, self.segment_id, self.segment_id)
        views = []
        count = len(container["rules"])
        for index, rule in enumerate(container["rules"]):
            in_use = [label for key, label in rare_rule_field_labels().items() if rule[key] != RULE_DEFAULTS[key]]
            jump_items = []
            if rule["jump_type"] == JUMP_TO_ITEM:
                destination = bnk.playlist(rule["to_ids"][0]) if self.page == "switch" else container
                leaves = tree_leaves(destination["tree"]) if destination else []
                jump_items = [{"text": localized("None"), "value": 0}]
                for leaf in leaves:
                    jump_items.append({"text": bnk.seg_label(leaf["seg"]) + " · " + localized("item %1", leaf["id"]), "value": leaf["id"]})
                if rule["jump_to"] not in [item["value"] for item in jump_items]:
                    jump_items.append({"text": localized("item %1", rule["jump_to"]), "value": rule["jump_to"]})
            views.append({
                "id": rule["id"], "index": index, "hit": rule is looping,
                "from": self.rule_end_value(rule["from_ids"]), "to": self.rule_end_value(rule["to_ids"]),
                "from_text": rule_end_text(rule["from_ids"]), "to_text": rule_end_text(rule["to_ids"]),
                "exit_at": rule["exit_at"], "fade_out": rule["fade_out"], "post_exit": rule["post_exit"],
                "sync_to": rule["sync_to"], "fade_in": rule["fade_in"], "pre_entry": rule["pre_entry"],
                "cue_filter": bnk.cue_filter_text(rule["cue_filter"]), "fade_out_offset": rule["fade_out_offset"],
                "curve_out": rule["curve_out"], "jump_type": rule["jump_type"], "jump_to": rule["jump_to"], "jump_items": jump_items,
                "destination_cue_filter": bnk.cue_filter_text(rule["destination_cue_filter"]),
                "fade_in_offset": rule["fade_in_offset"],
                "curve_in": rule["curve_in"], "trans_seg": rule["trans_seg"], "trans_fade_in": rule["trans_fade_in"],
                "trans_fade_in_offset": rule["trans_fade_in_offset"], "trans_curve_in": rule["trans_curve_in"],
                "trans_fade_out": rule["trans_fade_out"], "trans_fade_out_offset": rule["trans_fade_out_offset"],
                "trans_curve_out": rule["trans_curve_out"], "trans_pre_entry": rule["trans_pre_entry"],
                "trans_post_exit": rule["trans_post_exit"], "in_use": localized("set: %1", ", ".join(in_use)) if in_use else "",
                "can_up": index > 1, "can_down": 0 < index < count - 1, "can_delete": index > 0,
            })
        return views

    def rule_end_value(self, ids: list) -> str:
        if ids == [ANY_OBJECT_ID]:
            return "any"
        return str(ids[0]) if len(ids) == 1 else "multi"

    def segment_choices(self, segment_ids: list) -> list:
        bnk = self.bnk()
        choices = []
        for segment_id in segment_ids:
            label = bnk.seg_label(segment_id)
            choices.append({"id": segment_id, "label": self.labelled_id(label, segment_id), "name": "" if re.search(rf"\b{segment_id}\b", label) else label})
        return choices

    def playlist_view(self) -> dict:
        bnk, playlist = self.bnk(), self.playlist()
        if bnk is None or playlist is None:
            return {}
        switch = bnk.switch(playlist["sw"]) if playlist["sw"] else None
        siblings = []
        if switch:
            for child_id in switch["kids"]:
                sibling = bnk.playlist(child_id)
                if sibling is not None:
                    siblings.append({"id": child_id, "label": self.labelled_id(bnk.playlist_name(sibling), child_id), "open": child_id == playlist["id"]})
        checks = bnk.timing_checks(playlist)
        for check in checks:
            check["seg_label"] = bnk.segment_title(check["seg_id"]) if check["seg_id"] else ""
        segment_ids = bnk.playlist_segments(playlist)
        found = find_item(playlist["tree"], self.item_id) or {"node": playlist["tree"], "parent": None}
        node = found["node"]
        return {
            "key": bnk.key, "pck": bnk.pck, "bnk": bnk.bnk, "id": playlist["id"], "name": bnk.playlist_name(playlist),
            "edited": bnk.playlist_touched(playlist),
            "switch": {"id": switch["id"], "kids": len(switch["kids"]), "total": switch["total"]} if switch else None,
            "siblings": siblings, "tree_rows": self.tree_rows(),
            "item": {"id": node["id"], "is_group": node["kind"] == "g", "loop_min": node["loop_min"], "loop_max": node["loop_max"], "weight": node["weight"],
                     "use_weight": node["use_weight"]},
            "rules": self.rule_views(), "checks": checks, "checks_warn": sum(1 for check in checks if check["sev"] == "warn"),
            "segments": self.segment_choices([segment_id for segment_id in segment_ids if bnk.segment(segment_id) is not None]),
            "all_segments": self.segment_choices(list(bnk.cur["segments"].keys())),
            "seg_name": bnk.seg_label(self.segment_id) if self.segment_id is not None else "",
        }

    def segment_meter(self, segment: dict) -> dict:
        objects = self.history_parts.get("objects")
        if segment["meter_override"] or objects is None:
            return segment
        return objects.inherited_meter(self.bnk_key, segment["id"]) or segment

    def segment_view(self) -> dict:
        bnk, segment = self.bnk(), self.segment()
        if bnk is None or segment is None:
            return {}
        selected_track, selected_clip = self.selected_clip()
        tracks = []
        for track_id in segment["tracks"]:
            track = bnk.track(track_id)
            if track is None:
                continue
            original = bnk.orig["tracks"].get(track_id)
            clips = []
            for clip_index, clip in enumerate(track["clips"]):
                original_clip = original["clips"][clip_index] if original and clip_index < len(original["clips"]) else None
                clips.append(dict(clip, src_name=bnk.known_source_name(clip["src"]), replaced=clip != original_clip,
                                  selected=selected_track is track and selected_clip == clip_index))
            first = track["clips"][0] if track["clips"] else None
            first_name = bnk.known_source_name(first["src"]) if first else ""
            if first is None:
                src_label = localized("No clips")
            elif first_name:
                src_label = f"WEM {first['src']} · {first_name}"
            else:
                src_label = f"WEM {first['src']}"
            tracks.append({
                "id": track_id, "type": track["type"], "type_name": track_type_names()[track["type"]], "nsub": sub_count(track),
                "vol": track["vol"], "clips": clips, "src_label": src_label, "takes_audio": track_takes_audio(track),
            })
        meter = self.segment_meter(segment)
        return {
            "key": bnk.key, "id": segment["id"], "label": bnk.seg_label(segment["id"]), "label_is_id": bnk.seg_label_is_id(segment["id"]),
            "color": bnk.seg_color(segment["id"]), "entry": segment["entry"], "exit": segment["exit"], "dur": segment["dur"],
            "tempo": meter["tempo"], "sig_n": meter["sig_n"], "sig_d": meter["sig_d"], "grid_period": meter["grid_period"],
            "grid_offset": meter["grid_offset"], "meter_override": segment["meter_override"], "beat_ms": beat_ms(meter), "bar_ms": bar_ms(meter),
            "cues": [{"index": index, "name": cue["name"], "ms": cue["ms"]} for index, cue in enumerate(segment["cues"])],
            "view_start": bnk.view_start(segment), "view_end": bnk.view_end(segment), "tracks": tracks,
        }

    def timeline_fields_view(self) -> dict:
        bnk, segment = self.bnk(), self.segment()
        if bnk is None or segment is None:
            return {}
        track, clip_index = self.selected_clip()
        view = {"cue_index": self.selected_cue_index(segment)}
        if track is None:
            view.update({"has_track": False, "has_clip": False})
            return view
        nsub = sub_count(track)
        listed = track["src_list"]
        source_index = clamp(self.source_index.get(track["id"], 0), 0, max(0, len(listed) - 1))
        original = bnk.orig["tracks"].get(track["id"])
        if nsub < 2:
            type_tip = localized("A track can hold alternative versions of itself, its subtracks: add one from the track menu (…). With Random step or Sequence step each pass plays one of them.")
        elif track["type"] == 0:
            type_tip = localized("Normal is meant for one subtrack, so this page plays only the first. Random step or Sequence step alternate them.")
        elif track["type"] == TRACK_TYPE_SWITCH:
            type_tip = localized("A game state picks one of the %1 subtracks. Replace every one of them, or the original still plays on some passes.", nsub)
        else:
            type_tip = localized("Each pass picks one of the %1 subtracks. Replace every one of them, or the original still plays on some passes.", nsub)
        view.update({
            "has_track": True, "track_id": track["id"], "vol": number_text(track["vol"]), "type": track["type"], "nsub": nsub,
            "src_list": listed, "source_index": source_index,
            "trk_note": localized("Source list edited") if original is not None and listed != original["src_list"] else "",
            "type_tip": type_tip, "clip_count": len(track["clips"]),
            "has_clip": clip_index is not None,
        })
        if clip_index is not None:
            clip = track["clips"][clip_index]
            start, end = clip_span(clip)
            source = bnk.cur["sources"].get(clip["src"])
            view.update({"clip_index": clip_index, "clip": dict(clip, span_a=start, span_b=end),
                         "src_name": bnk.known_source_name(clip["src"]) if source or not clip["src"] else localized("not found")})
        return view

    def node(self, item_id: int):
        playlist = self.playlist()
        return find_item(playlist["tree"], item_id) if playlist else None

    def step_loop(self, item_id: int, delta: int) -> bool:
        found = self.node(item_id)
        if found is None:
            return False
        node = found["node"]
        if delta < 0 and node["loop"] > 1:
            return self.edit(localized("Loop count %1.", loop_text(node["loop"] - 1)), lambda bnk: node.__setitem__("loop", node["loop"] - 1))
        if delta > 0 and node["loop"] != 0 and node["loop"] < MAX_LOOP_COUNT:
            return self.edit(localized("Loop count %1.", loop_text(node["loop"] + 1)), lambda bnk: node.__setitem__("loop", node["loop"] + 1))
        return False

    def toggle_infinite(self, item_id: int) -> bool:
        found = self.node(item_id)
        if found is None:
            return False
        node = found["node"]
        if node["loop"] != 0:
            self.loops_before_infinite[item_id] = node["loop"]
            return self.edit(localized("Loops forever now."), lambda bnk: node.__setitem__("loop", 0))
        game_playlist = self.bnk().orig_playlist(self.playlist_id)
        game_item = find_item(game_playlist["tree"], item_id) if game_playlist else None
        game_loop = game_item["node"]["loop"] if game_item else 0
        loop = self.loops_before_infinite.get(item_id) or game_loop or 1
        label = localized("Plays once now.") if loop == 1 else localized("Loop count %1.", loop_text(loop))
        return self.edit(label, lambda bnk: node.__setitem__("loop", loop))

    def set_play_type(self, item_id: int, rs_type: int) -> bool:
        found = self.node(item_id)
        if found is None or found["node"]["kind"] != "g":
            return False
        return self.edit(localized("Group set to %1.", rs_names()[rs_type]), lambda bnk: found["node"].__setitem__("rs", rs_type))

    def set_chance(self, item_id: int, value) -> bool:
        found = self.node(item_id)
        if found is None or found["parent"] is None:
            return False
        percent = parse_number(value)

        def change(bnk):
            # Setting one item's chance rescales the others to share the rest, so the weights add up to 100.
            group, child = found["parent"], found["node"]
            others = [other for other in group["kids"] if other is not child]
            rest = sum(other["weight"] or 0 for other in others)
            chance = clamp(round_half_up(percent) or 1, 1, 99)
            child["weight"] = float(chance)
            for other in others:
                share = (other["weight"] or 0) / rest if rest else 1 / len(others)
                other["weight"] = round_half_up(share * (100 - chance) * 1000) / 1000
            group["use_weight"] = True

        return self.edit(localized("Chance changed."), change)

    def set_avoid(self, item_id: int, value) -> bool:
        found = self.node(item_id)
        if found is None:
            return False
        node, count = found["node"], parse_number(value)
        return self.edit(localized("Avoid-repeat count changed."), lambda bnk: node.__setitem__("avoid", clamp(round_half_up(count), 0, max(0, len(node["kids"]) - 1))))

    def set_shuffle(self, item_id: int, on: bool) -> bool:
        found = self.node(item_id)
        if found is None:
            return False
        return self.edit(localized("Shuffle on.") if on else localized("Shuffle off."), lambda bnk: found["node"].__setitem__("shuffle", bool(on)))

    def tree_menu(self, item_id: int) -> list:
        found = self.node(item_id)
        if found is None:
            return []
        node, parent, index = found["node"], found["parent"], found["index"]
        items = [{"head": self.bnk().item_label(node)}]
        if parent is None:
            items.append({"label": localized("The root group can't be moved or removed"), "action": "", "disabled": True})
            return items
        items.append({"label": localized("Move up"), "action": "up", "disabled": index == 0})
        items.append({"label": localized("Move down"), "action": "down", "disabled": index == len(parent["kids"]) - 1})
        items.append({"label": localized("Duplicate"), "action": "duplicate", "disabled": False})
        items.append({"label": localized("Wrap in a new group"), "action": "wrap", "disabled": False})
        if node["kind"] == "g":
            items.append({"label": localized("Ungroup (keep its items)"), "action": "ungroup", "disabled": False})
        items.append({"sep": True})
        remaining = len(tree_leaves(self.playlist()["tree"])) - len(tree_leaves(node))
        items.append({"label": localized("Remove"), "action": "remove", "disabled": remaining < 1})
        return items

    def tree_action(self, item_id: int, action: str) -> bool:
        found = self.node(item_id)
        if found is None or found["parent"] is None:
            return False
        node, parent, index = found["node"], found["parent"], found["index"]

        def move(offset):
            def change(bnk):
                parent["kids"].insert(index + offset, parent["kids"].pop(index))
            return change

        def duplicate(bnk):
            clone = copy.deepcopy(node)
            for item, _, _ in iter_tree(clone):
                item["id"] = bnk.new_item_id(self.rng)
            parent["kids"].insert(index + 1, clone)
            self.item_id = clone["id"]

        def wrap(bnk):
            # The new group takes the item's place in its parent's chances too.
            group = dict(new_group(bnk.new_item_id(self.rng), [node]), weight=node["weight"], use_weight=node["use_weight"])
            parent["kids"][index] = group
            self.item_id = group["id"]

        def ungroup(bnk):
            parent["kids"][index:index + 1] = node["kids"]
            self.item_id = parent["id"]

        def remove(bnk):
            parent["kids"].pop(index)
            self.item_id = parent["id"]

        if action == "up" and index > 0:
            return self.edit(localized("Moved up."), move(-1))
        if action == "down" and index < len(parent["kids"]) - 1:
            return self.edit(localized("Moved down."), move(1))
        if action == "duplicate":
            return self.edit(localized("Duplicated."), duplicate)
        if action == "wrap":
            return self.edit(localized("Wrapped in a new group."), wrap)
        if action == "ungroup" and node["kind"] == "g":
            return self.edit(localized("Ungrouped."), ungroup)
        if action == "remove" and len(tree_leaves(self.playlist()["tree"])) - len(tree_leaves(node)) >= 1:
            return self.edit(localized("Removed."), remove)
        return False

    def target_group(self):
        playlist = self.playlist()
        found = find_item(playlist["tree"], self.item_id) or {"node": playlist["tree"], "parent": None, "index": -1}
        if found["node"]["kind"] == "g":
            return found["node"], len(found["node"]["kids"])
        return found["parent"], found["index"] + 1

    def add_segment_item(self, segment_id: int) -> bool:
        def change(bnk):
            group, at = self.target_group()
            leaf = {"id": bnk.new_item_id(self.rng), "kind": "s", "seg": segment_id, "loop": 1, "loop_min": 0, "loop_max": 0, "weight": 50.0,
                    "use_weight": False, "avoid": 0, "shuffle": False}
            group["kids"].insert(at, leaf)
            self.item_id = leaf["id"]

        changed = self.edit(localized("Added segment %1.", self.labelled_id(self.bnk().seg_label(segment_id), segment_id)), change)
        if changed:
            self.open_segment(segment_id)
        return changed

    def add_group_item(self) -> bool:
        def change(bnk):
            group, at = self.target_group()
            created = new_group(bnk.new_item_id(self.rng), [])
            group["kids"].insert(at, created)
            self.item_id = created["id"]

        return self.edit(localized("Added an empty group."), change)

    def move_item(self, item_id: int, target_id: int, position: str) -> bool:
        playlist = self.playlist()
        dragged, target = find_item(playlist["tree"], item_id), find_item(playlist["tree"], target_id)
        if dragged is None or target is None or item_id == target_id or find_item(dragged["node"], target_id):
            return False
        if position == "into" and target["node"]["kind"] != "g":
            return False
        if position != "into" and target["parent"] is None:
            return False

        def change(bnk):
            source = find_item(playlist["tree"], item_id)
            source["parent"]["kids"].pop(source["index"])
            destination = find_item(playlist["tree"], target_id)
            if position == "into":
                destination["node"]["kids"].append(source["node"])
            else:
                destination["parent"]["kids"].insert(destination["index"] + (1 if position == "after" else 0), source["node"])
            self.item_id = item_id

        return self.edit(localized("Moved into group %1.", target_id) if position == "into" else localized("Moved."), change)

    def set_item_field(self, key: str, value) -> bool:
        found = self.node(self.item_id)
        if found is None:
            return False
        node = found["node"]
        number = None if key == "use_weight" else parse_number(value)

        def change(bnk):
            if key == "weight":
                node["weight"] = clamp(round_half_up(number * 1000) / 1000, 0, 100)
            elif key == "use_weight":
                node["use_weight"] = bool(value)
            else:
                node[key] = clamp(round_half_up(number), 0, MAX_LOOP_COUNT)

        return self.edit(localized("Item %1: %2 set.", node["id"], item_field_labels().get(key, key)), change)

    def revert_page_structure(self, bnk) -> bool:
        before = bnk.snapshot()
        # A new piece has no game values to go back to, and the Changes list takes it out whole.
        if self.page == "playlist" and self.playlist() is not None and bnk.orig_playlist(self.playlist()["id"]) is not None:
            playlist = self.playlist()
            original = bnk.orig_playlist(playlist["id"])
            for leaf in tree_leaves(playlist["tree"]) + tree_leaves(original["tree"]):
                if leaf["seg"] in bnk.orig["segments"]:
                    bnk.revert_change("seg", leaf["seg"])
                    for track_id in bnk.orig["segments"][leaf["seg"]]["tracks"]:
                        if track_id in bnk.orig["tracks"]:
                            bnk.revert_change("trk", track_id)
            bnk.revert_change("pl", playlist["id"])
            if find_item(playlist["tree"], self.item_id) is None:
                self.item_id = playlist["tree"]["id"]
        elif self.page == "switch" and self.switch() is not None:
            bnk.revert_change("sw", self.switch_id)
        elif self.page == "segment" and self.segment() is not None and self.segment_id in bnk.orig["segments"]:
            for track_id in bnk.orig["segments"][self.segment_id]["tracks"]:
                if track_id in bnk.orig["tracks"]:
                    bnk.revert_change("trk", track_id)
            bnk.revert_change("seg", self.segment_id)
        return bnk.snapshot() != before

    def page_object_ids(self) -> list:
        bnk = self.bnk()
        if bnk is None:
            return []
        if self.page == "switch":
            return [self.switch_id]
        segment_ids = [self.segment_id] if self.page == "segment" else []
        if self.page == "playlist" and self.playlist() is not None:
            segment_ids = [leaf["seg"] for leaf in tree_leaves(self.playlist()["tree"])]
        ids = [self.playlist_id] if self.page == "playlist" else []
        for segment_id in segment_ids:
            segment = bnk.segment(segment_id)
            ids += [segment_id] + (segment["tracks"] if segment else [])
        return ids

    def rule_container(self):
        bnk = self.bnk()
        if bnk is None:
            return None
        return bnk.switch(self.switch_id) if self.page == "switch" else self.playlist()

    def set_rule_field(self, rule_id: int, key: str, value) -> bool:
        container = self.rule_container()
        rule = next((rule for rule in container["rules"] if rule["id"] == rule_id), None) if container else None
        if rule is None:
            return False
        if key in ("from", "to"):
            field = "from_ids" if key == "from" else "to_ids"
            new_value = [ANY_OBJECT_ID] if value == "any" else [int(value)]
        elif key in ("cue_filter", "destination_cue_filter"):
            new_value = parse_name_or_id(value)[0]
            field = key
        elif key in ("post_exit", "pre_entry", "trans_pre_entry", "trans_post_exit"):
            new_value, field = bool(value), key
        else:
            # Fades and their offsets are written as 32-bit signed numbers, and a fade can't be negative.
            number = parse_number(value)
            if key in ("fade_in", "fade_out", "trans_fade_in", "trans_fade_out"):
                number = number_in_range(number, 0, 0x7FFFFFFF)
            elif key.endswith("_offset"):
                number = number_in_range(number, -0x80000000, 0x7FFFFFFF)
            new_value, field = int(number), key

        def change(bnk):
            rule[field] = new_value
            if field == "trans_seg":
                rule["has_transition"] = bool(new_value)
            if field == "to_ids":
                originals = bnk.orig["switches"] if self.page == "switch" else bnk.orig["playlists"]
                game_rules = originals.get(container["id"], {}).get("rules", [])
                game_rule = next((entry for entry in game_rules if entry["id"] == rule_id), None)
                if game_rule and game_rule["to_ids"] == new_value:
                    rule["jump_to"] = game_rule["jump_to"]
                else:
                    rule["jump_to"] = 0

        return self.edit(localized("Rule %1: %2 changed.", rule_id, rule_field_labels().get(field, key)), change)

    def rule_action(self, rule_id: int, action: str) -> bool:
        container = self.rule_container()
        index = -1
        if container:
            index = next((i for i, rule in enumerate(container["rules"]) if rule["id"] == rule_id), -1)
        if index < 0:
            return False
        rules = container["rules"]
        if action == "del" and index > 0:
            return self.edit(localized("Rule removed."), lambda bnk: rules.pop(index))
        if action == "up" and index > 1:
            return self.edit(localized("Rule moved up."), lambda bnk: rules.insert(index - 1, rules.pop(index)))
        if action == "down" and 0 < index < len(rules) - 1:
            return self.edit(localized("Rule moved down."), lambda bnk: rules.insert(index + 1, rules.pop(index)))
        return False

    def add_rule(self) -> bool:
        container = self.rule_container()
        if container is None or (self.page != "switch" and self.segment_id is None):
            return False
        next_id = max((rule["id"] for rule in container["rules"]), default=0) + 1
        rule = new_rule(next_id) if self.page == "switch" else new_rule(next_id, from_ids=[self.segment_id])
        return self.edit(localized("Rule added."), lambda bnk: container["rules"].append(rule))

    def set_entry(self, segment: dict, ms: float):
        segment["entry"] = float(clamp(round_time(ms), 0, segment["exit"] - 100))

    def set_exit(self, segment: dict, ms: float):
        # The Exit goes up to 30 s past the audio, or to the game's own Exit when that one is later, as in a segment of silence.
        original = self.bnk().orig["segments"].get(segment["id"])
        latest = max(self.bnk().content_end(segment) + 30000, original["exit"] if original else 0)
        segment["exit"] = float(clamp(round_time(ms), segment["entry"] + 100, latest))
        if segment["dur"] < segment["exit"]:
            segment["dur"] = segment["exit"]

    def set_duration(self, segment: dict, ms: float):
        segment["dur"] = float(max(round_time(ms), segment["entry"] + 100))
        if segment["exit"] > segment["dur"]:
            segment["exit"] = segment["dur"]

    def set_segment_field(self, key: str, value) -> bool:
        segment = self.segment()
        if segment is None:
            return False
        if key == "meter_override":
            original = self.bnk().orig["segments"].get(segment["id"], segment)
            if value:
                game_meter = original if original["meter_override"] else self.segment_meter(segment)
                meter = self.meters_before_inherited.get(segment["id"], game_meter)
            else:
                self.meters_before_inherited[segment["id"]] = dict(segment)
                meter = original

            def change_meter(bnk):
                segment.update({name: meter[name] for name in METER_KEYS})
                segment["meter_override"] = bool(value)

            return self.edit(localized("Own tempo on.") if value else localized("Own tempo off."), change_meter)
        if key in ("tempo", "sig_n", "sig_d", "grid_period", "grid_offset"):
            limits = METER_RANGES.get(key)
            number = float(number_in_range(value, *limits) if limits else parse_number(value))

            def change(bnk):
                # A segment that follows its parent's tempo gets its own meter as soon as one of its values changes.
                if not segment["meter_override"]:
                    segment.update(self.segment_meter(segment), meter_override=True)
                if key in ("sig_n", "sig_d"):
                    segment[key] = round_half_up(number)
                elif key == "grid_offset":
                    segment[key] = round_time(number)
                elif key == "grid_period":
                    segment[key] = number if number > 0 else 0.0
                else:
                    segment[key] = number

            if key == "tempo":
                label = localized("Tempo of segment %1 changed.", segment["id"])
            elif key in ("sig_n", "sig_d"):
                label = localized("Time signature changed.")
            else:
                label = localized("%1 set.", segment_key_labels()[key])
            return self.edit(label, change)
        ms = value if isinstance(value, (int, float)) else None
        if ms is None:
            return False

        def change_time(bnk):
            if key == "entry":
                self.set_entry(segment, ms)
            elif key == "exit":
                self.set_exit(segment, ms)
            elif key == "dur":
                self.set_duration(segment, ms)

        return self.edit(localized("%1 set.", segment_key_labels()[key]), change_time)

    def move_cue(self, which: str, cue_index: int, ms: float) -> bool:
        segment = self.segment()
        if segment is None:
            return False
        if which == "custom":
            if not 0 <= cue_index < len(segment["cues"]):
                return False
            moved = segment["cues"][cue_index]
            end = self.bnk().view_end(segment)

            def change(bnk):
                moved["ms"] = float(clamp(round_time(ms), 0, end))
                segment["cues"].sort(key=lambda cue: cue["ms"])
                self.cue_index[segment["id"]] = segment["cues"].index(moved)

            return self.edit(localized("Custom cue %1 moved to %2.", moved["name"] or localized("(unnamed)"), fmt_time(clamp(round_time(ms), 0, end))), change)
        # The status names where the cue landed, which the clamp of set_entry or set_exit decides.
        setter, field = (self.set_entry, "entry") if which == "entry" else (self.set_exit, "exit")
        changed = self.edit("", lambda bnk: setter(segment, ms))
        if changed:
            if field == "entry":
                self.status = localized("Entry moved to %1.", fmt_time(segment[field]))
            else:
                self.status = localized("Exit moved to %1.", fmt_time(segment[field]))
        return changed

    def set_cues_to_selection(self, start: float, end: float) -> bool:
        segment = self.segment()
        if segment is None:
            return False

        def change(bnk):
            segment["entry"] = 0.0
            self.set_exit(segment, end)
            self.set_entry(segment, start)

        return self.edit(localized("Entry %1 and Exit %2 set from the selection.", fmt_time(start), fmt_time(end)), change)

    def add_cue(self, ms: float) -> bool:
        segment = self.segment()
        if segment is None:
            return False
        at = round_time(clamp(ms, 0, self.bnk().view_end(segment)))
        # A cue's id is the hash of its name, so a new cue takes the first number no cue of the segment has.
        taken_names = {cue["name"].lower() for cue in segment["cues"]}
        number = 1
        while f"cue {number}" in taken_names:
            number += 1

        def change(bnk):
            cue = {"id": 0, "name": f"Cue {number}", "ms": at}
            cue["id"] = fnv1_hash(cue["name"])
            segment["cues"].append(cue)
            segment["cues"].sort(key=lambda other: other["ms"])
            self.cue_index[segment["id"]] = segment["cues"].index(cue)

        return self.edit(localized("Custom cue added at %1.", fmt_time(at)), change)

    def select_cue(self, index: int):
        segment = self.segment()
        if segment is not None:
            self.cue_index[segment["id"]] = index

    def selected_cue_index(self, segment: dict) -> int:
        return clamp(self.cue_index.get(segment["id"], 0), 0, max(0, len(segment["cues"]) - 1))

    def rename_cue(self, name: str) -> bool:
        segment = self.segment()
        name = name.strip()
        if segment is None or not segment["cues"] or not name:
            return False
        index = self.selected_cue_index(segment)
        cue = segment["cues"][index]
        old_name = cue["name"] or localized("(unnamed)")
        old_id = fnv1_hash(cue["name"]) if cue["name"] else cue.get("id", 0)
        bnk = self.bnk()
        rules = [rule for container in list(bnk.cur["playlists"].values()) + list(bnk.cur["switches"].values()) for rule in container.get("rules", [])]
        filtered = old_id and any(old_id in (rule.get("cue_filter"), rule.get("destination_cue_filter")) for rule in rules)
        if filtered:
            label = localized("Cue %1 renamed to %2; a transition rule still filters on %1.", old_name, name)
        else:
            label = localized("Cue %1 renamed to %2.", old_name, name)
        return self.edit(label, lambda draft: cue.__setitem__("name", name))

    def set_cue_time(self, ms: float) -> bool:
        segment = self.segment()
        if segment is None or not segment["cues"]:
            return False
        return self.move_cue("custom", self.selected_cue_index(segment), ms)

    def remove_cue(self) -> bool:
        segment = self.segment()
        if segment is None or not segment["cues"]:
            return False
        index = self.selected_cue_index(segment)
        name = segment["cues"][index]["name"] or localized("(unnamed)")
        return self.edit(localized("Cue %1 removed.", name), lambda bnk: segment["cues"].pop(index))

    def set_track_volume(self, track_id: int, value) -> bool:
        track = self.bnk().track(track_id)
        if track is None:
            return False
        volume = None if value is None else clamp(float(value), -200, 24)
        original = (self.bnk().orig["tracks"].get(track_id) or track)["vol"]
        # The game's own volume typed back is the game's value, even when its 32-bit float reads a little off.
        if volume is not None and same_as_game(original, volume):
            volume = original
        suffix = ""
        if original is None and volume is not None:
            suffix = localized(" (a Volume property is inserted on apply)")
        if volume is None:
            text = localized("none")
        elif volume > 0:
            text = f"+{volume:.1f} dB"
        else:
            text = f"{volume:.1f} dB"
        return self.edit(localized("Track %1 volume %2%3.", track_id, text, suffix), lambda bnk: track.__setitem__("vol", volume))

    def set_track_type(self, track_id: int, track_type: int) -> bool:
        track = self.bnk().track(track_id)
        if track is None or track_type == TRACK_TYPE_SWITCH:
            return False
        return self.edit(localized("Track %1 is now %2.", track_id, track_type_names()[track_type]), lambda bnk: track.__setitem__("type", track_type))

    def select_source_entry(self, index: int):
        track, _ = self.selected_clip()
        if track is not None:
            self.source_index[track["id"]] = index

    def set_source_entry(self, index: int, source_id: int) -> bool:
        track, _ = self.selected_clip()
        if track is None or not 0 <= index < len(track["src_list"]):
            return False

        def change(bnk):
            track["src_list"][index] = source_id
            self.ensure_source(bnk, source_id)

        return self.edit(localized("Track %1: source %2 set to WEM %3.", track["id"], index + 1, source_id), change)

    def ensure_source(self, bnk: BNKDraft, source_id: int):
        # An id the game doesn't have is marked unknown, so the timing checks tell that no media plays it.
        if source_id not in bnk.cur["sources"]:
            location = self.media_index.get(source_id)
            record = {"name": "", "ms": 0.0, "pck": location["pck"] if location else ""}
            if location is None and source_id not in self.original_ids:
                record["unknown"] = True
            bnk.cur["sources"][source_id] = record

    def home_pck(self, bnk: BNKDraft, source_id: int) -> str:
        # A new WEM goes into the media pck of the one it takes over, or into the game's first one when that WEM lives in a bank.
        names = [pck["name"] for pck in self.music_pcks]
        pck_name = bnk.cur["sources"].get(source_id, {}).get("pck", "")
        if pck_name in names:
            return pck_name
        return names[0] if names else ""

    def move_in_source_list(self, track: dict, old_id: int, new_id: int):
        listed = track["src_list"]
        if new_id in listed:
            return
        if old_id in listed and not any(clip["src"] == old_id for clip in track["clips"]):
            listed[listed.index(old_id)] = new_id
        else:
            listed.append(new_id)

    def set_clip_source(self, track: dict, clip_index: int, source_id: int, bnk: BNKDraft):
        # Picking a WEM points the clip at it and takes its length; unlike Replace audio, the segment is not re-timed.
        clip = track["clips"][clip_index]
        old_id = clip["src"]
        clip["src"] = source_id
        wem = bnk.cur["sources"].get(source_id)
        if wem and wem.get("ms"):
            clip["src_dur"] = float(wem["ms"])
            start, end = clip_span(clip)
            if end - start < 100:
                clip["begin_trim"] = 0.0
                clip["end_trim"] = 0.0
        self.ensure_source(bnk, source_id)
        self.move_in_source_list(track, old_id, source_id)

    def pick_clip_source(self, track_id: int, clip_index: int, source_id: int) -> bool:
        track = self.bnk().track(track_id)
        if track is None or not 0 <= clip_index < len(track["clips"]) or track["clips"][clip_index]["src"] == source_id:
            return False
        return self.edit(localized("Clip %1 of track %2 now plays WEM %3.", clip_index + 1, track_id, source_id),
                         lambda bnk: self.set_clip_source(track, clip_index, source_id, bnk))

    def set_clip_source_only(self, source_id: int) -> bool:
        track, clip_index = self.selected_clip()
        if track is None or clip_index is None:
            return False

        def change(bnk):
            track["clips"][clip_index]["src"] = source_id
            self.ensure_source(bnk, source_id)

        return self.edit(localized("Clip %1 of track %2: source id %3.", clip_index + 1, track["id"], source_id), change)

    def add_subtrack(self, track: dict, source_id: int, bnk: BNKDraft) -> int:
        # A new subtrack gets one clip with the chosen WEM, heard where the track's first clip is heard; a Normal track becomes Random step.
        first = track["clips"][0] if track["clips"] else None
        wem = bnk.cur["sources"].get(source_id)
        if wem and wem.get("ms"):
            length = wem["ms"]
        elif first:
            length = first["src_dur"]
        else:
            length = 10000.0
        sub = sub_count(track) if track["clips"] else 0
        track["clips"].append({"sub": sub, "src": source_id, "event_id": 0, "play_at": clip_span(first)[0] if first else 0.0,
                               "begin_trim": 0.0, "end_trim": 0.0, "src_dur": float(length), "fade_in": 0.0, "curve_in": CURVE_LINEAR,
                               "fade_out": 0.0, "curve_out": CURVE_LINEAR, "automations": []})
        track["sub_count"] = max(track["sub_count"], sub + 1)
        if track["type"] == 0 and sub > 0:
            track["type"] = 1
        self.ensure_source(bnk, source_id)
        if source_id not in track["src_list"]:
            track["src_list"].append(source_id)
        return len(track["clips"]) - 1

    def add_subtrack_with(self, track_id: int, source_id: int) -> bool:
        track = self.bnk().track(track_id)
        if track is None or track["type"] == TRACK_TYPE_SWITCH:
            return False
        was_normal = track["type"] == 0 and bool(track["clips"])
        added = []
        label = localized("Subtrack %1 added to track %2 with WEM %3%4.", sub_count(track) + (1 if track["clips"] else 0), track_id, source_id,
                          localized("; the track is now Random step") if was_normal else "")
        changed = self.edit(label, lambda bnk: added.append(self.add_subtrack(track, source_id, bnk)))
        if changed:
            self.clip_ref = (track_id, added[0])
        return changed

    def selected_clip_index(self, track_id: int):
        track = self.bnk().track(track_id)
        if self.clip_ref and self.clip_ref[0] == track_id and self.clip_ref[1] < len(track["clips"]) and track["clips"][self.clip_ref[1]]["src"]:
            return self.clip_ref[1]
        return None

    def track_wem_id(self, track_id: int) -> int:
        clips = self.bnk().track(track_id)["clips"]
        if not clips:
            return 0
        clip_index = self.selected_clip_index(track_id) or 0
        return clips[clip_index]["src"]

    def subtrack_to_remove(self, track_id: int) -> int:
        track = self.bnk().track(track_id)
        clip_index = self.selected_clip_index(track_id)
        return track["clips"][clip_index]["sub"] if clip_index is not None else sub_count(track) - 1

    def can_remove_subtrack(self, track_id: int) -> bool:
        # A Switch track's subtracks are tied to its group's values by position, which the bank writer keeps as the game has them.
        track = self.bnk().track(track_id)
        sub = self.subtrack_to_remove(track_id)
        return track["type"] != TRACK_TYPE_SWITCH and sub_count(track) > 1 and any(clip["sub"] != sub for clip in track["clips"])

    def remove_subtrack(self, track_id: int) -> bool:
        if not self.can_remove_subtrack(track_id):
            return False
        track = self.bnk().track(track_id)
        sub = self.subtrack_to_remove(track_id)

        def change(bnk):
            track["clips"] = [clip for clip in track["clips"] if clip["sub"] != sub]
            for clip in track["clips"]:
                if clip["sub"] > sub:
                    clip["sub"] -= 1
            track["sub_count"] = max(1, track["sub_count"] - 1)

        # The clips of the track move up, so the selection would point at another clip.
        changed = self.edit(localized("Subtrack %1 removed from track %2.", sub + 1, track_id), change)
        if changed:
            self.clip_ref = None
        return changed

    def track_menu(self, track_id: int) -> list:
        bnk = self.bnk()
        track = bnk.track(track_id)
        switch_track = track["type"] == TRACK_TYPE_SWITCH
        original = bnk.orig["tracks"].get(track_id)
        replaced = original is not None and (
            track["src_list"] != original["src_list"] or track["type"] != original["type"] or len(track["clips"]) != len(original["clips"])
            or any(clip["src"] != old["src"] for clip, old in zip(track["clips"], original["clips"])))
        takes_audio = track_takes_audio(track)
        wem_id = self.track_wem_id(track_id)
        has_wem = wem_id in self.media_index or wem_id in bnk.added_sources()
        items = [
            {"head": localized("Track %1", track_id)},
            {"label": localized("Replace audio…"), "action": "replace", "disabled": not takes_audio},
            {"label": localized("Add WEM…"), "action": "addwem", "disabled": not takes_audio},
            {"label": localized("Add subtrack…"), "action": "addsub", "disabled": switch_track},
            {"label": localized("Remove subtrack %1", self.subtrack_to_remove(track_id) + 1), "action": "removesub", "disabled": not self.can_remove_subtrack(track_id)},
            {"label": localized("Restore the segment"), "action": "restore", "disabled": not replaced},
            {"label": localized("Reset volume"), "action": "resetvol", "disabled": track["vol"] == (original or track)["vol"]},
            {"label": localized("Export as WAV..."), "action": "exportwav", "disabled": not has_wem},
            {"label": localized("Copy WEM ID"), "action": "copyid", "disabled": not wem_id},
        ]
        if switch_track:
            items.append({"label": localized("Subtracks follow the group"), "action": "", "disabled": True})
        return items

    def restore_track(self, track_id: int) -> bool:
        segment = self.bnk().segment_of_track(track_id)
        if segment is None:
            return self.edit(localized("Original audio restored."), lambda bnk: bnk.cur["tracks"].__setitem__(track_id, copy.deepcopy(bnk.orig["tracks"][track_id])))
        return self.edit(localized("Segment %1 is back to the game's audio, timing and cues; Undo brings the edits back.", segment["id"]),
                         lambda bnk: bnk.restore_segment(segment["id"]))

    def reset_volume(self, track_id: int) -> bool:
        bnk = self.bnk()
        original = bnk.orig["tracks"].get(track_id) or bnk.track(track_id)
        return self.edit(localized("Volume reset."), lambda bnk: bnk.cur["tracks"][track_id].__setitem__("vol", original["vol"]))

    def select_clip(self, track_id: int, clip_index: int):
        self.clip_ref = (track_id, clip_index)

    def set_clip_field(self, key: str, value: float) -> bool:
        track, clip_index = self.selected_clip()
        if track is None or clip_index is None or value is None:
            return False
        clip = track["clips"][clip_index]

        def change(bnk):
            start, end = clip_span(clip)
            length = end - start
            if key == "begin_trim":
                clip["begin_trim"] = float(min(round_time(value), clip["src_dur"] + clip["end_trim"] - 100))
            elif key == "end_trim":
                clip["end_trim"] = float(max(round_time(value), -(clip["src_dur"] - clip["begin_trim"] - 100)))
            elif key == "fade_in":
                clip["fade_in"] = float(clamp(round_time(value), 0, length - clip["fade_out"]))
            elif key == "fade_out":
                clip["fade_out"] = float(clamp(round_time(value), 0, length - clip["fade_in"]))
            elif key in ("curve_in", "curve_out", "sub"):
                clip[key] = int(value)
            else:
                clip["play_at"] = round_time(value)

        return self.edit(localized("%1 set.", clip_key_labels()[key]), change)

    def commit_clip(self, track_id: int, clip_index: int, fields: dict, label: str) -> bool:
        track = self.bnk().track(track_id)
        if track is None or not 0 <= clip_index < len(track["clips"]):
            return False
        clip = track["clips"][clip_index]
        self.clip_ref = (track_id, clip_index)
        return self.edit(label, lambda bnk: clip.update({key: round_time(float(value)) for key, value in fields.items()}))

    def revert_change(self, rev: str) -> bool:
        key, kind, number = split_change_rev(rev)
        if key == WAITING_BNKS_KEY:
            before = self.waiting_bnks.snapshot()
            del self.waiting_bnks.entries[number]
            self.push_undo([(WAITING_BNKS_KEY, before)])
            self.status = localized("Change reverted.")
            return True
        bnk = self.bnks.get(key)
        return bnk is not None and self.edit(localized("Change reverted."), lambda draft: draft.revert_change(kind, number), bnk)

    def change_rows(self) -> list:
        rows = []
        for bnk in self.bnks.values():
            rows.extend(bnk.change_rows())
        for index, entry in enumerate(self.waiting_bnks.entries):
            rows.append({"kind": localized("BANK"), "cls": "", "target": entry.get("pck") or "", "sub": localized("bnk %1", entry["bnk"]),
                         "lines": [localized("The game has no such bank right now, so its edits wait in the draft until it comes back.")],
                         "rev": change_rev(WAITING_BNKS_KEY, "bnk", index)})
        return rows

    def discard_draft(self):
        # An imported mod replaces the whole draft, with no way back to the one it replaced.
        for bnk in self.bnks.values():
            if bnk.cur != bnk.orig:
                bnk.cur = copy_model(bnk.orig)
        for part in self.history_parts.values():
            part.reset_edits()
        self.undo_stack, self.redo_stack = deque(maxlen=UNDO_DEPTH), []
        self.after_model_change()

    def reset_all(self) -> bool:
        snapshots = []
        for bnk in self.bnks.values():
            if bnk.cur != bnk.orig:
                snapshots.append((bnk.key, bnk.snapshot()))
                bnk.cur = copy_model(bnk.orig)
        for key, part in self.history_parts.items():
            before = part.snapshot()
            if part.reset_edits():
                snapshots.append((key, before))
        if snapshots:
            self.push_undo(snapshots)
        self.after_model_change()
        self.status = localized("Draft cleared.")
        return bool(snapshots)

    def taken_wem_ids(self) -> set:
        # A file stays until the next start even when its add is undone, so Undo can bring the add back with its own audio.
        wem_dir = get_game_hirc_draft_wem_dir(self.game_id)
        on_disk = set()
        if wem_dir.exists():
            on_disk = {int(path.stem) for path in wem_dir.glob("*.wem") if path.stem.isdecimal()}
        in_bnks = {source_id for bnk in self.bnks.values() for source_id in bnk.cur["sources"]}
        unrestored = {int(source["id"]) for entry in self.waiting_bnks.entries for source in entry.get("added") or []}
        return on_disk | in_bnks | unrestored

    def new_wem_id(self) -> int:
        # A random id, so two mods made apart seldom add the same one.
        taken = self.taken_wem_ids()
        while True:
            candidate = self.rng.randrange(1, 2 ** 32)
            if candidate not in self.original_ids and candidate not in taken:
                return candidate

    def wem_id_state(self, text: str) -> dict:
        wem_id = parse_wem_id(text)
        if wem_id is None:
            return {"block": True, "note": localized("A WEM id is a whole number from 0 to 4294967295.")}
        bnk = self.bnk()
        if wem_id in self.original_ids or (bnk and wem_id in bnk.orig["sources"]):
            name = self.names.get(wem_id, "")
            if name:
                note = localized("WEM %1 is already in the game files (%2). Pick another id.", wem_id, name)
            else:
                note = localized("WEM %1 is already in the game files. Pick another id.", wem_id)
            return {"block": True, "note": note}
        if wem_id in self.taken_wem_ids():
            return {"block": True, "note": localized("WEM %1 is used by this draft, or by an add Undo can bring back. Pick another id.", wem_id)}
        return {"block": False, "note": localized("Free id.")}

    def bnk_bytes(self, key: str) -> bytes:
        summary = self.summary_by_key[key]
        return read_bnk_bytes(summary["pck_path"], summary["offset"], summary["size"])

    def add_music_piece(self, bnk_key: str, switch_id: int, wem_id: int, file_name: str, length_ms: float, pck_name: str) -> bool:
        bnk = self.bnks.get(bnk_key)
        if bnk is None or bnk.switch(switch_id) is None:
            return False
        bnk_bytes = self.bnk_bytes(bnk_key)
        taken = {object_id for _, object_id, _, _ in iter_hirc_objects(bnk_bytes)} | set(self.object_bnks) | set(self.original_ids)
        taken |= {object_id for draft in self.bnks.values() for playlist_id, piece in draft.pieces().items() for object_id in (playlist_id, piece["segment"], piece["track"])}
        ids = []
        while len(ids) < 3:
            candidate = self.rng.randrange(1, 2 ** 31)
            if candidate not in taken:
                taken.add(candidate)
                ids.append(candidate)
        playlist_id, segment_id, track_id = ids
        name = Path(file_name).stem
        piece = {"kind": PIECE_KIND, "id": playlist_id, "fields": {"switch": switch_id, "segment": segment_id, "track": track_id, "wem": wem_id,
                                                                 "ms": float(length_ms), "name": name}}
        created = created_piece_objects(bnk_bytes, piece)
        if created is None:
            return False

        def change(draft):
            draft.cur["sources"][wem_id] = added_source(file_name, length_ms, pck_name)
            draft.add_piece(piece, *created)

        return self.edit(localized("New music %1 added under switch %2.", name, switch_id), change, bnk)

    def add_wem(self, bnk_key: str, wem_id: int, file_name: str, length_ms: float, pck_name: str, target: dict) -> bool:
        # The WEM was converted off the page, so it lands in the bank the dialog was opened on.
        bnk = self.bnks.get(bnk_key)
        if bnk is None:
            return False
        # A Switch track takes no new subtrack, so the WEM then only joins the draft.
        if target and target.get("new_sub") and bnk.track(target["tid"])["type"] == TRACK_TYPE_SWITCH:
            target = None
        if not target:
            label = localized("Added WEM %1 to %2.", wem_id, pck_name)
        elif target.get("new_sub"):
            label = localized("Added WEM %1 to %2 in a new subtrack of track %3.", wem_id, pck_name, target["tid"])
        else:
            label = localized("Added WEM %1 to %2; clip %3 of track %4 plays it.", wem_id, pck_name, target["ci"] + 1, target["tid"])
        added = []

        def change(bnk):
            bnk.cur["sources"][wem_id] = added_source(file_name, length_ms, pck_name)
            if target and target.get("new_sub"):
                added.append(self.add_subtrack(bnk.track(target["tid"]), wem_id, bnk))
            elif target:
                self.set_clip_source(bnk.track(target["tid"]), target["ci"], wem_id, bnk)

        changed = self.edit(label, change, bnk)
        if changed and added and bnk is self.bnk():
            self.clip_ref = (target["tid"], added[0])
        return changed

    def replace_audio(self, bnk_key: str, track_id: int, clip_index: int, wem_id: int, file_name: str, length_ms: float) -> bool:
        bnk = self.bnks.get(bnk_key)
        track = bnk.track(track_id) if bnk else None
        segment = bnk.segment_of_track(track_id) if bnk else None
        if segment is None or track is None or not track_takes_audio(track):
            return False
        if not track["clips"]:
            return self.fill_empty_track(bnk, segment, track, wem_id, file_name, length_ms)
        if not 0 <= clip_index < len(track["clips"]):
            return False
        old_id = track["clips"][clip_index]["src"]
        pck_name = self.home_pck(bnk, old_id)
        retimed = {}

        def change(draft):
            draft.cur["sources"][wem_id] = added_source(file_name, length_ms, pck_name)
            retimed.update(draft.retime_after_replace(segment, track_id, clip_index, wem_id, length_ms))
            self.move_in_source_list(draft.track(track_id), old_id, wem_id)

        if not self.edit("", change, bnk):
            return False
        if retimed.get("chain"):
            tail = localized(" The clips after it moved with the chain.")
        else:
            tail = localized(" Exit moves only when the segment ended with this clip.")
        self.status = localized("Staged %1 as WEM %2 on track %3 (%4).", file_name, wem_id, track_id, fmt_short(length_ms)) + tail
        return True

    def fill_empty_track(self, bnk: BNKDraft, segment: dict, track: dict, wem_id: int, file_name: str, length_ms: float) -> bool:
        # The games leave a Normal track without clips only in a segment that is a pause, so the audio goes in at 0 as its first subtrack.
        silent = not bnk.clip_refs(segment)
        pck_name = self.music_pcks[0]["name"] if self.music_pcks else ""

        def change(draft):
            draft.cur["sources"][wem_id] = added_source(file_name, length_ms, pck_name)
            self.add_subtrack(track, wem_id, draft)
            if silent:
                segment["dur"] = max(float(length_ms), segment["entry"] + 100)
                segment["exit"] = segment["dur"]

        if not self.edit("", change, bnk):
            return False
        self.status = localized("Staged %1 as WEM %2 on track %3 (%4).", file_name, wem_id, track["id"], fmt_short(length_ms))
        return True

    def draft_state(self) -> dict:
        # A saved bank the game does not have right now stays in the draft as it was, until it comes back or the draft is reset.
        bnks = list(self.waiting_bnks.entries)
        for bnk in self.bnks.values():
            patches, added = bnk.patches(), bnk.added_sources()
            if patches or added:
                bnks.append({"pck": bnk.pck, "bnk": bnk.bnk, "patches": patches,
                              "added": [dict(source, id=source_id) for source_id, source in added.items()]})
        return {"version": DRAFT_VERSION, "bnks": bnks}

    def find_bnk_key(self, pck_name: str, bnk_id: int):
        # A game update can move a bank to another pck, so its id alone still finds it.
        key = join_bnk_key(pck_name, bnk_id)
        if key in self.summary_by_key:
            return key
        return next((summary["key"] for summary in self.summary_by_key.values() if summary["bnk"] == bnk_id), None)

    def restore_draft(self, state: dict) -> int:
        # Returns how many banks it found in another pck than the one the draft names, which the draft saved next names instead.
        self.waiting_bnks.entries = []
        moved = 0
        for entry in state.get("bnks") or []:
            saved_pck, saved_bnk_id = entry.get("pck", ""), int(entry["bnk"])
            key = self.find_bnk_key(saved_pck, saved_bnk_id)
            if key is None:
                logger.warning(f"Bank {entry['bnk']} of {entry.get('pck')} is not in the game right now, its edits wait in the draft")
                self.waiting_bnks.entries.append(entry)
                continue
            if key != join_bnk_key(saved_pck, saved_bnk_id):
                moved += 1
            bnk = self.ensure_bnk(key)
            patches = entry.get("patches") or []
            # A saved piece is made again on the bank the game ships now, and one whose switch is gone waits in the draft.
            for piece in [patch for patch in patches if patch.get("kind") == PIECE_KIND]:
                try:
                    created = created_piece_objects(self.bnk_bytes(bnk.key), piece)
                except (OSError, ValueError) as e:
                    logger.warning(f"Piece of music {piece.get('id')} could not be made again: {e}")
                    continue
                if created is not None:
                    bnk.add_piece(piece, *created)
            # An added WEM keeps the name it was saved with, as an imported song's own name, which its file named by id has lost.
            added = {}
            for source in entry.get("added") or []:
                added[int(source["id"])] = added_source(source["file"], source["ms"], source["pck"])
                if source.get("name"):
                    added[int(source["id"])]["name"] = source["name"]
            bnk.restore_edits(patches, added)
            for source_id in patch_source_ids(patches):
                self.ensure_source(bnk, source_id)
        self.undo_stack, self.redo_stack = deque(maxlen=UNDO_DEPTH), []
        return moved

    def picker_rows(self, query: str, target: dict) -> list:
        bnk = self.bnk()
        query = query.strip().lower()
        current = None
        if target and not target.get("new_sub"):
            track = bnk.track(target["tid"])
            if track and target["ci"] < len(track["clips"]):
                current = track["clips"][target["ci"]]["src"]

        def hit(source_id):
            return not query or query in str(source_id) or query in bnk.known_source_name(source_id).lower()

        def row(source_id, source):
            where = " · ".join(part for part in (source.get("pck"), fmt_short(source["ms"]) if source.get("ms") else "") if part)
            return {"kind": "wem", "id": source_id, "name": bnk.known_source_name(source_id), "where": where, "current": source_id == current}

        rows = []
        typed = parse_wem_id(query)
        if typed is not None and typed not in bnk.cur["sources"]:
            rows.append({"kind": "wem", "id": typed, "name": localized("Use this id"), "where": localized("not in this bank or draft"), "current": False})
        added = [(source_id, source) for source_id, source in bnk.cur["sources"].items() if source.get("added") and hit(source_id)]
        listed = [(source_id, source) for source_id, source in bnk.cur["sources"].items() if not source.get("added") and hit(source_id)]
        if added:
            rows.append({"kind": "head", "label": localized("Added in this draft")})
            rows.extend(row(source_id, source) for source_id, source in added)
        if listed:
            rows.append({"kind": "head", "label": localized("In this bank")})
            rows.extend(row(source_id, source) for source_id, source in listed)
        return rows[:PICKER_ROW_LIMIT]

    def select_switch(self, key: str, switch_id: int):
        bnk = self.ensure_bnk(key)
        if bnk.switch(switch_id) is None:
            return
        self.bnk_key = key
        self.open_bnks.add(key)
        self.page = "switch"
        self.switch_id = switch_id
        self.playlist_id = None
        self.segment_id = None
        self.clip_ref = None
        self.properties_target = "container"

    def select_segment_page(self, key: str, segment_id: int):
        bnk = self.ensure_bnk(key)
        if bnk.segment(segment_id) is None:
            return
        self.bnk_key = key
        self.open_bnks.add(key)
        self.page = "segment"
        self.switch_id = None
        self.playlist_id = None
        self.segment_id = segment_id
        self.item_id = None
        self.clip_ref = None
        self.properties_target = "segment"

    def switch(self):
        bnk = self.bnk()
        if bnk and self.page == "switch" and self.switch_id is not None:
            return bnk.switch(self.switch_id)
        return None

    def child_label(self, bnk, child_id: int) -> str:
        if child_id in bnk.cur["playlists"]:
            return bnk.playlist_name(bnk.cur["playlists"][child_id])
        if child_id in bnk.cur["segments"]:
            return bnk.seg_label(child_id)
        if child_id in bnk.cur["switches"]:
            return localized("Switch %1", child_id)
        return localized("Object %1", child_id)

    def labelled_id(self, label: str, object_id: int) -> str:
        # A name that falls back to the id already shows it, as a whole number and not inside a longer one.
        return label if re.search(rf"\b{object_id}\b", label) else f"{label} · {object_id}"

    def object_label(self, object_id: int) -> str:
        bnk = self.bnk()
        if bnk is None:
            return str(object_id)
        if object_id in bnk.cur["tracks"]:
            return localized("Track %1", object_id)
        # A segment is named after its audio, so its id tells it from the WEM it plays.
        if object_id in bnk.cur["segments"]:
            return bnk.segment_title(object_id)
        return self.child_label(bnk, object_id)

    def page_view(self) -> dict:
        bnk = self.bnk()
        if bnk is None:
            return {}
        if self.page == "switch" and self.switch() is not None:
            object_id, name, edited = self.switch_id, localized("Switch %1", self.switch_id), self.switch_edited(bnk.key, self.switch_id)
        elif self.page == "segment" and self.segment() is not None:
            object_id, name, edited = self.segment_id, bnk.seg_label(self.segment_id), self.segment_edited(bnk.key, self.segment_id)
        elif self.page == "playlist" and self.playlist() is not None:
            playlist = self.playlist()
            object_id, name = playlist["id"], bnk.playlist_name(playlist)
            edited = bnk.playlist_touched(playlist) or playlist["id"] in self.object_edits()
        else:
            return {}
        objects = self.history_parts.get("objects")
        # The state objects the page's own cards edited count as the page's edits, since its Revert takes them back.
        if not edited and objects is not None:
            edited = bool(objects.edits_owned_by(set(self.page_object_ids())))
        copies = objects.copies_view(object_id, bnk.key) if objects else {}
        summary = self.summary_by_key.get(self.bnk_key, {})
        parent_switch_id = 0
        for switch in summary.get("switches", []):
            if object_id in switch["kids"] or object_id in switch.get("segments", []):
                parent_switch_id = switch["id"]
                break
            if self.page == "switch" and switch["id"] == object_id and switch["path"]:
                parent_switch_id = switch["path"][0]
                break
        return dict(copies, kind=self.page, key=bnk.key, pck=bnk.pck, bnk=bnk.bnk, id=object_id, name=name, edited=edited,
                    switch_id=parent_switch_id, bnk_copies=[bnk_label(key) for key in bnk.copies])

    def known_name(self, name_id: int) -> str:
        # A name typed for an id once, which the draft keeps; 0 has none, since it stands for any value.
        states = self.history_parts.get(STATE_EDITS_KEY)
        return states.known_name(name_id) if states and name_id else ""

    def switch_view(self) -> dict:
        bnk, switch = self.bnk(), self.switch()
        if bnk is None or switch is None or "rules" not in switch:
            return {}
        original = bnk.orig["switches"][self.switch_id]
        children = []
        for child_id in switch["children"]:
            if child_id in bnk.cur["playlists"]:
                kind = "playlist"
            elif child_id in bnk.cur["segments"]:
                kind = "segment"
            elif child_id in bnk.cur["switches"]:
                kind = "switch"
            else:
                kind = ""
            children.append({"id": child_id, "label": self.child_label(bnk, child_id), "kind": kind})
        target_options = [{"text": localized("nothing"), "value": 0}] + [{"text": self.labelled_id(child["label"], child["id"]), "value": child["id"]}
                                                                        for child in children]
        for target_id in dict.fromkeys(path["target"] for path in original["paths"] + switch["paths"]):
            if target_id and target_id not in switch["children"]:
                target_options.append({"text": self.labelled_id(self.child_label(bnk, target_id), target_id), "value": target_id})
        group_kinds = [{"text": localized("Switch group"), "value": GROUP_TYPE_SWITCH}, {"text": localized("State group"), "value": GROUP_TYPE_STATE}]
        states = self.history_parts.get(STATE_EDITS_KEY)
        own_groups = []
        for argument in switch["arguments"]:
            if states and argument["group_type"] == GROUP_TYPE_STATE:
                own_groups.append(states.group_by_id(argument["group_id"]))
            else:
                own_groups.append(None)
        columns = []
        for index, (argument, own_group) in enumerate(zip(switch["arguments"], own_groups)):
            if own_group:
                options = [{"text": localized("Anything"), "value": ANY_KEY}] + [{"text": state["name"], "value": state["id"]} for state in own_group["states"]]
                columns.append(column(f"k{index}", own_group["name"], "select", options, width=170))
            else:
                label = self.known_name(argument["group_id"])
                if not label:
                    if argument["group_type"] == GROUP_TYPE_STATE:
                        label = localized("State group %1", argument["group_id"])
                    else:
                        label = localized("Switch group %1", argument["group_id"])
                columns.append(column(f"k{index}", label, "text", width=170))
        columns.append(column("target", localized("Plays"), "select", target_options))
        if switch["mode"] == MODE_WEIGHTED:
            columns += [column("weight", localized("Weight"), "number", width=90), column("probability", localized("Probability"), "number", width=90)]
        original_paths = {tuple(path["keys"]): path for path in original["paths"]}
        rows = []
        for path in switch["paths"]:
            cells = {}
            for index, key in enumerate(path["keys"]):
                if own_groups[index]:
                    cells[f"k{index}"] = key
                elif key == ANY_KEY:
                    cells[f"k{index}"] = localized("Anything")
                else:
                    cells[f"k{index}"] = self.known_name(key) or number_text(key)
            cells.update(target=path["target"], weight=number_text(path["weight"]), probability=number_text(path["probability"]))
            rows.append({"cells": cells, "edited": original_paths.get(tuple(path["keys"])) != path, "link": path["target"]})
        argument_rows = []
        for index, argument in enumerate(switch["arguments"]):
            if own_groups[index]:
                group_text = own_groups[index]["name"]
            else:
                group_text = self.known_name(argument["group_id"]) or number_text(argument["group_id"])
            argument_rows.append({"cells": {"group_type": argument["group_type"], "group_id": group_text},
                                  "edited": index >= len(original["arguments"]) or argument != original["arguments"][index]})
        settings = [
            field(localized("Picks the path by"), "select", f"sw|{bnk.key}|{self.switch_id}|mode", switch["mode"], original["mode"],
                  options=[{"text": name, "value": index} for index, name in enumerate(switch_mode_names())]),
            field(localized("Keep playing on a change"), "check", f"sw|{bnk.key}|{self.switch_id}|continue_playback", bool(switch["continue_playback"]),
                  bool(original["continue_playback"])),
        ]
        segment_choices = [{"id": child["id"], "label": self.labelled_id(child["label"], child["id"])} for child in children]
        children_rows = [{"cells": {"name": self.labelled_id(child["label"], child["id"])}, "edited": False, "link": child["id"] if child["kind"] else 0}
                         for child in children]
        return {
            "children_table": table("", "", [column("name", localized("Name"), "value")], children_rows, remove=False),
            "key": bnk.key, "id": self.switch_id, "regular": switch["regular"], "settings": settings, "children": children,
            "can_add_music": switch["regular"],
            "paths": table("", f"swpaths|{bnk.key}|{self.switch_id}", columns, rows, add=localized("Add a path") if switch["regular"] else "",
                           remove=switch["regular"]),
            # A group is dragged by its row to another place, since with best match the group higher in the list decides first.
            "arguments": table(localized("Groups that pick the path"), f"swargs|{bnk.key}|{self.switch_id}",
                               [column("group_type", localized("Kind"), "select", group_kinds, 160), column("group_id", localized("Group"), "text")],
                               argument_rows, add=localized("Add a group") if switch["regular"] else "", remove=switch["regular"], move=switch["regular"]),
            "rules": self.rule_views(), "segments": segment_choices, "all_segments": self.segment_choices(list(bnk.cur["segments"].keys())),
            "seg_name": "", "any_label": localized("Anything"),
        }

    def edit_switch_field(self, name: str, value) -> bool:
        switch = self.switch()
        if switch is None or "rules" not in switch or name not in ("mode", "continue_playback"):
            return False
        if name == "mode":
            new_value = MODE_WEIGHTED if int(value) == MODE_WEIGHTED else MODE_BEST_MATCH
            if new_value == MODE_WEIGHTED:
                label = localized("The switch now picks by weight.")
            else:
                label = localized("The switch now picks the best match.")
        else:
            original = self.bnk().orig["switches"][self.switch_id]["continue_playback"]
            new_value = (original or 1) if value else 0
            label = localized("Keep playing on a change: %1.", localized("on") if new_value else localized("off"))
        return self.edit(label, lambda bnk: switch.__setitem__(name, new_value))

    def edit_switch_paths(self, value, row: int, column_key: str, action: str) -> bool:
        # Two paths can't have the same values, since the game would find only one of them.
        switch = self.switch()
        if switch is None or not switch.get("regular"):
            raise ValueError(localized("This switch's decision tree has an unusual shape, so it stays as the game has it."))
        paths = copy.deepcopy(switch["paths"])
        depth = len(switch["arguments"])
        if action == "remove":
            if not 0 <= row < len(paths) or len(paths) == 1:
                return False
            del paths[row]
            label = localized("Path removed.")
        elif action == "add":
            if depth == 0:
                raise ValueError(localized("A switch without groups plays one object: add a group first."))
            keys = list(paths[-1]["keys"]) if paths else [ANY_KEY] * depth
            taken = {tuple(path["keys"]) for path in paths}
            keys[-1] = next(value for value in [ANY_KEY] + list(range(1, len(paths) + 2)) if tuple(keys[:-1] + [value]) not in taken)
            paths.append({"keys": keys, "target": paths[-1]["target"] if paths else 0, "weight": INNER_NODE_WEIGHT, "probability": INNER_NODE_PROBABILITY})
            label = localized("Path added.")
        else:
            path = paths[row]
            if column_key == "target":
                path["target"] = int(value)
            elif column_key in ("weight", "probability"):
                path[column_key] = clamp(round_half_up(parse_number(value)), 0, 65535)
            else:
                argument = switch["arguments"][int(column_key[1:])]
                states = self.history_parts.get(STATE_EDITS_KEY)
                # Anything, the word a cell shows for any value, stands for it when typed too.
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    key = int(value)
                elif str(value).strip().lower() == localized("Anything").lower():
                    key = ANY_KEY
                elif states and argument["group_type"] == GROUP_TYPE_STATE:
                    key = states.resolve_state(argument["group_id"], value)
                else:
                    key = states.remember(value) if states else parse_name_or_id(value)[0]
                path["keys"][int(column_key[1:])] = key
            label = localized("Path %1 changed.", row + 1)
        if len({tuple(path["keys"]) for path in paths}) != len(paths):
            raise ValueError(localized("Another path has the same values."))
        return self.edit(label, lambda bnk: switch.__setitem__("paths", paths))

    def edit_switch_arguments(self, value, row: int, column_key: str, action: str) -> bool:
        switch = self.switch()
        if switch is None or not switch.get("regular"):
            raise ValueError(localized("This switch's decision tree has an unusual shape, so it stays as the game has it."))
        arguments, paths = copy.deepcopy(switch["arguments"]), copy.deepcopy(switch["paths"])
        if action == "add":
            arguments.append({"group_id": 0, "group_type": GROUP_TYPE_STATE})
            for path in paths:
                path["keys"].append(ANY_KEY)
            label = localized("Group added; every path takes any of its values.")
        elif action == "remove":
            if not 0 <= row < len(arguments):
                return False
            del arguments[row]
            kept, seen = [], set()
            for path in paths:
                del path["keys"][row]
                if tuple(path["keys"]) not in seen:
                    seen.add(tuple(path["keys"]))
                    kept.append(path)
            paths = kept
            label = localized("Group removed.")
        elif action == "move":
            position = row + int(value)
            if not move_argument(arguments, paths, row, position):
                return False
            label = localized("Group %1 moved to place %2.", row + 1, position + 1)
        elif column_key == "group_id":
            states = self.history_parts.get(STATE_EDITS_KEY)
            group_id = states.resolve_group(value) if states else parse_name_or_id(value)[0]
            group_ids = [argument["group_id"] for argument in arguments]
            if group_id in group_ids and group_id != group_ids[row]:
                raise ValueError(localized("This switch already has group %1.", value))
            arguments[row]["group_id"] = group_id
            label = localized("Group %1 changed.", row + 1)
        elif column_key == "group_type":
            arguments[row]["group_type"] = round_half_up(parse_number(value))
            label = localized("Group %1 changed.", row + 1)
        else:
            return False

        def change(bnk):
            switch["arguments"] = arguments
            switch["paths"] = paths

        return self.edit(label, change)

    def edit_automation(self, track_id: int, clip_index: int, automation_type: int, value, row: int, column_key: str, action: str) -> bool:
        bnk = self.bnk()
        track = bnk.track(track_id) if bnk else None
        if track is None or not 0 <= clip_index < len(track["clips"]):
            return False
        clip = track["clips"][clip_index]
        entry = next((entry for entry in clip.get("automations", []) if entry["type"] == automation_type), None)
        if entry is None:
            return False
        points = copy.deepcopy(entry["points"])
        if action == "remove":
            del points[row]
        elif action == "add":
            last = list(points[-1])
            points.append([last[0] + 1.0, last[1], last[2]])
        else:
            # A point is written as two 32-bit floats and the curve shape.
            index = {"from": 0, "to": 1, "interpolation": 2}[column_key]
            if automation_type == VOLUME_AUTOMATION and column_key == "to":
                number = typed_curve_volume(value)
            else:
                number = number_in_range(value, -F32_MAX, F32_MAX)
            points[row][index] = int(number) if index == 2 else number
        points.sort(key=lambda point: point[0])

        def change(draft):
            if len(points) < 2:
                clip["automations"].remove(entry)
            else:
                entry["points"] = points

        return self.edit(localized("Curve of clip %1 changed.", clip_index + 1), change)

    def add_automation(self, track_id: int, clip_index: int, automation_type: int) -> bool:
        bnk = self.bnk()
        track = bnk.track(track_id) if bnk else None
        if track is None or automation_type < 0 or not 0 <= clip_index < len(track["clips"]):
            return False
        clip = track["clips"][clip_index]
        if any(entry["type"] == automation_type for entry in clip.get("automations", [])):
            return False
        start, end = clip_span(clip)
        length = max((end - start) / 1000, 0.001)
        entry = {"type": automation_type, "points": [[0.0, 0.0, 4], [length, 0.0, 4]]}
        # A clip saved by an older draft can lack its curve list.
        return self.edit(localized("Curve added to clip %1.", clip_index + 1), lambda draft: clip.setdefault("automations", []).append(entry))

    def edit_draft_target(self, target: str, value, row: int = -1, column_key: str = "", action: str = "set") -> bool:
        kind, key, object_text, *rest = target.split("|")
        if key != self.bnk_key:
            return False
        object_id = int(object_text)
        if kind == "trkvol":
            if action == "reset":
                return self.reset_volume(object_id)
            text = str(value).strip()
            return self.set_track_volume(object_id, parse_number(text) if text else None)
        if kind == "auto":
            return self.edit_automation(object_id, int(rest[0]), int(rest[1]), value, row, column_key, action)
        if kind == "autoadd":
            return self.add_automation(object_id, int(rest[0]), int(value))
        if kind == "sw":
            if action == "reset":
                value = self.bnk().orig["switches"][object_id][rest[0]]
            return self.edit_switch_field(rest[0], value)
        if kind == "swpaths":
            return self.edit_switch_paths(value, row, column_key, action)
        if kind == "swargs":
            return self.edit_switch_arguments(value, row, column_key, action)
        return False

    def properties_chips(self) -> list:
        bnk = self.bnk()
        if bnk is None:
            return []
        chips = []
        if self.page == "switch" and self.switch_id is not None:
            chips.append({"key": "container", "id": self.switch_id, "label": localized("Switch")})
        if self.page == "playlist" and self.playlist() is not None:
            chips.append({"key": "container", "id": self.playlist_id, "label": localized("Playlist")})
        if self.page in ("playlist", "segment") and self.segment() is not None:
            chips.append({"key": "segment", "id": self.segment_id, "label": localized("Segment")})
            track, _ = self.selected_clip()
            if track is not None:
                chips.append({"key": "track", "id": track["id"], "label": localized("Track %1", track["id"])})
        return chips

    def properties_object_id(self):
        chips = self.properties_chips()
        chosen = next((chip for chip in chips if chip["key"] == self.properties_target), chips[0] if chips else None)
        return chosen["id"] if chosen else None

    def option_lists(self) -> dict:
        names_by_key = {"rs": rs_names(), "exit_at": exit_at_names(), "sync_to": sync_to_names(), "jump_types": jump_names(), "curves": curve_names(),
                        "track_types": track_type_names()}
        return {key: [{"text": name, "value": index} for index, name in enumerate(names)] for key, names in names_by_key.items()}
