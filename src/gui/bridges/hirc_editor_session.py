import copy
import random

from src.gui.bridges.hirc_editor_model import (
    RS_SHORT,
    RULE_DEFAULTS,
    UNDO_DEPTH,
    BankDraft,
    added_source,
    bar_ms,
    beat_ms,
    chance_percent,
    clamp,
    copy_model,
    curve_names,
    exit_at_names,
    find_item,
    item_field_labels,
    fmt_short,
    fmt_time,
    iter_tree,
    js_round,
    loop_text,
    new_rule,
    parse_wem_id,
    rare_rule_field_labels,
    rs_names,
    rule_end_text,
    rule_field_labels,
    rule_for,
    sub_count,
    sync_to_names,
    track_type_names,
)
from src.gui.bridges.hirc_music_library import load_bank_draft
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.music_bank import (
    ANY_OBJECT_ID,
    CURVE_LINEAR,
    MAX_LOOP_COUNT,
    RS_TYPE_CONTINUOUS_RANDOM,
    RS_TYPE_LEAF,
    TRACK_TYPE_SWITCH,
    clip_span,
    fnv1_hash,
    patch_source_ids,
    tree_leaves,
)

logger = get_logger(__name__)

DRAFT_VERSION = 2
PICKER_ROW_LIMIT = 400


def segment_key_labels() -> dict:
    return {"entry": localized("Entry"), "exit": localized("Exit"), "dur": localized("Duration"), "grid_period": localized("Grid period"),
            "grid_offset": localized("Grid offset")}


def clip_key_labels() -> dict:
    return {"play_at": localized("Play at"), "begin_trim": localized("Begin trim"), "end_trim": localized("End trim"), "fade_in": localized("Fade in"),
            "fade_out": localized("Fade out"), "curve_in": localized("Fade-in curve"), "curve_out": localized("Fade-out curve"), "sub": localized("Subtrack")}


def unnamed_cue() -> str:
    return localized("(unnamed)")


def new_group(item_id: int, kids: list) -> dict:
    return {"id": item_id, "kind": "g", "rs": 0, "loop": 1, "loop_min": 0, "loop_max": 0, "weight": 50.0, "use_weight": False,
            "avoid": 0, "shuffle": False, "kids": kids}


def new_leaf(item_id: int, segment_id: int) -> dict:
    return {"id": item_id, "kind": "s", "seg": segment_id, "loop": 1, "loop_min": 0, "loop_max": 0, "weight": 50.0, "use_weight": False,
            "avoid": 0, "shuffle": False}


def set_chance(group: dict, kid: dict, value: float):
    # Setting one item's chance rescales the others to share the rest, so the weights add up to 100.
    others = [other for other in group["kids"] if other is not kid]
    rest = sum(other["weight"] or 0 for other in others)
    percent = clamp(js_round(value) or 1, 1, 99)
    kid["weight"] = float(percent)
    for other in others:
        share = (other["weight"] or 0) / rest if rest else 1 / len(others)
        other["weight"] = js_round(share * (100 - percent) * 1000) / 1000
    group["use_weight"] = True


class EditorSession:
    # Everything the editor page edits: the loaded banks, the selection, and the undo history.
    # The Qt bridge turns its views into QML properties and its methods into slots.

    def __init__(self, game_id: str):
        self.game_id = game_id
        self.summaries = []
        self.summary_by_key = {}
        self.banks = {}
        self.unrestored_banks = []
        self.media_index = {}
        self.original_ids = set()
        self.music_pcks = []
        self.names = {}
        self.undo_stack = []
        self.redo_stack = []
        self.rng = random.Random()
        self.bank_key = None
        self.playlist_id = None
        self.segment_id = None
        self.item_id = None
        self.clip_ref = None
        self.cue_index = {}
        self.source_index = {}
        self.open_banks = set()
        self.query = ""
        self.filter = "all"
        self.status = ""

    def set_library(self, library: dict):
        self.summaries = library["summaries"]
        self.summary_by_key = {summary["key"]: summary for summary in self.summaries}
        self.media_index = library["media_index"]
        self.original_ids = library["original_ids"]
        self.music_pcks = library["music_pcks"]
        self.names = library["names"]

    def bank(self) -> BankDraft:
        return self.banks.get(self.bank_key)

    def ensure_bank(self, key: str) -> BankDraft:
        if key not in self.banks:
            self.banks[key] = load_bank_draft(self.summary_by_key[key], self.names, self.media_index)
        return self.banks[key]

    def playlist(self) -> dict:
        bank = self.bank()
        return bank.playlist(self.playlist_id) if bank else None

    def segment(self) -> dict:
        bank = self.bank()
        return bank.segment(self.segment_id) if bank and self.segment_id is not None else None

    def select_first_playlist(self):
        for summary in self.summaries:
            if summary["playlists"]:
                self.select_playlist(summary["key"], summary["playlists"][0]["id"])
                return

    def first_leaf(self, bank: BankDraft, playlist: dict):
        return next((leaf for leaf in tree_leaves(playlist["tree"]) if bank.segment(leaf["seg"]) is not None), None)

    def select_playlist(self, key: str, playlist_id: int):
        bank = self.ensure_bank(key)
        playlist = bank.playlist(playlist_id)
        if playlist is None:
            return
        self.bank_key = key
        self.open_banks.add(key)
        self.playlist_id = playlist_id
        first = self.first_leaf(bank, playlist)
        self.item_id = first["id"] if first else playlist["tree"]["id"]
        self.segment_id = first["seg"] if first else None
        self.clip_ref = None

    def open_segment(self, segment_id: int):
        if self.segment_id != segment_id:
            self.segment_id = segment_id
            self.clip_ref = None

    def after_model_change(self):
        playlist, bank = self.playlist(), self.bank()
        if playlist is None or bank is None:
            return
        if self.segment_id is None or bank.segment(self.segment_id) is None:
            first = self.first_leaf(bank, playlist)
            self.segment_id = first["seg"] if first else None
        if find_item(playlist["tree"], self.item_id) is None:
            self.item_id = playlist["tree"]["id"]

    def edit(self, label: str, change, bank: BankDraft = None) -> bool:
        bank = bank or self.bank()
        if bank is None:
            return False
        before = bank.snapshot()
        change(bank)
        if bank.snapshot() == before:
            return False
        self.push_undo([(bank.key, before)])
        self.after_model_change()
        if label:
            self.status = label
        return True

    def push_undo(self, snapshots: list):
        # One entry holds every bank a single operation changed, so a Reset All comes back with one Undo.
        self.undo_stack.append(snapshots)
        if len(self.undo_stack) > UNDO_DEPTH:
            self.undo_stack.pop(0)
        self.redo_stack = []

    def step_history(self, from_stack: list, to_stack: list, status: str) -> bool:
        if not from_stack:
            return False
        snapshots = from_stack.pop()
        to_stack.append([(key, self.banks[key].snapshot()) for key, _ in snapshots])
        for key, data in snapshots:
            self.banks[key].restore(data)
        self.after_model_change()
        self.status = status
        return True

    def undo(self) -> bool:
        return self.step_history(self.undo_stack, self.redo_stack, localized("Undone."))

    def redo(self) -> bool:
        return self.step_history(self.redo_stack, self.undo_stack, localized("Redone."))

    def selected_clip(self):
        bank, segment = self.bank(), self.segment()
        if bank is None or segment is None:
            return None, None
        if self.clip_ref is not None:
            track_id, clip_index = self.clip_ref
            track = bank.track(track_id)
            if track is not None and track_id in segment["tracks"] and clip_index < len(track["clips"]):
                return track, clip_index
        for track_id in segment["tracks"]:
            track = bank.track(track_id)
            if track is not None and track["clips"]:
                self.clip_ref = (track_id, 0)
                return track, 0
        if segment["tracks"] and bank.track(segment["tracks"][0]) is not None:
            self.clip_ref = (segment["tracks"][0], 0)
            return bank.track(segment["tracks"][0]), None
        return None, None

    # Music list.

    def playlist_rows_of(self, summary: dict) -> tuple:
        # A loaded bank shows its playlists as edited, the others as the scan summed them up.
        bank = self.banks.get(summary["key"])
        if bank is None:
            return summary["playlists"], set()
        return bank.playlist_entries(), {playlist["id"] for playlist in bank.cur["playlists"].values() if bank.playlist_touched(playlist)}

    def playlist_visible(self, playlist: dict, edited: set) -> bool:
        if self.filter == "edited" and playlist["id"] not in edited:
            return False
        query = self.query.strip().lower()
        return not query or query in playlist["search"]

    def music_rows(self) -> list:
        rows = []
        searching = bool(self.query.strip()) or self.filter != "all"
        for summary in self.summaries:
            playlists, edited = self.playlist_rows_of(summary)
            switches = summary["switches"]
            if not playlists:
                continue
            visible = [playlist for playlist in playlists if self.playlist_visible(playlist, edited)]
            if searching and not visible:
                continue
            key = summary["key"]
            is_open = key in self.open_banks or (searching and bool(visible))
            switch_count = len(switches)
            rows.append({"kind": "bank", "key": key, "id": 0, "label": f"{summary['pck']} › bnk {summary['bnk']}",
                         "sub": (localized("%1 playlist", len(playlists)) if len(playlists) == 1 else localized("%1 playlists", len(playlists))) + " · " + (localized("%1 switch", switch_count) if switch_count == 1 else localized("%1 switches", switch_count)),
                         "open": is_open, "on": False, "edited": bool(edited), "top": False})
            if not is_open:
                continue
            visible_ids = {playlist["id"] for playlist in visible}
            playlists_by_id = {playlist["id"]: playlist for playlist in playlists}
            for switch in switches:
                kids = [playlists_by_id[kid] for kid in switch["kids"] if kid in visible_ids]
                if not kids:
                    continue
                under = localized(" · under %1", " ‹ ".join(str(ancestor_id) for ancestor_id in switch["path"])) if switch["path"] else ""
                rows.append({"kind": "switch", "key": key, "id": switch["id"], "label": localized("Switch %1", switch["id"]),
                             "sub": (localized("%1 of its %2 child", len(switch["kids"]), switch["total"]) if switch["total"] == 1
                                     else localized("%1 of its %2 children", len(switch["kids"]), switch["total"])) + under, "open": False, "on": False,
                             "edited": False, "top": False})
                rows.extend(self.playlist_row(key, playlist, edited, False) for playlist in kids)
            rows.extend(self.playlist_row(key, playlist, edited, True) for playlist in visible if not playlist["sw"])
            if not visible:
                rows.append({"kind": "empty", "key": key, "id": 0, "label": localized("No music here matches this filter."), "sub": "",
                             "open": False, "on": False, "edited": False, "top": False})
        return rows

    def playlist_row(self, key: str, playlist: dict, edited: set, top: bool) -> dict:
        return {"kind": "playlist", "key": key, "id": playlist["id"], "label": playlist["name"], "sub": localized("Playlist %1", playlist["id"]),
                "open": False, "on": key == self.bank_key and playlist["id"] == self.playlist_id, "edited": playlist["id"] in edited, "top": top}

    def toggle_bank(self, key: str):
        if key in self.open_banks:
            self.open_banks.discard(key)
        else:
            self.open_banks.add(key)

    # Playlist view.

    def was_text(self, node: dict, parent: dict, original_by_id: dict) -> str:
        if node["id"] not in original_by_id:
            return localized("new")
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
        return localized("was %1", " ".join(bits)) if bits else ""

    def tree_rows(self) -> list:
        bank, playlist = self.bank(), self.playlist()
        original_by_id = {node["id"]: (node, parent) for node, parent, _ in iter_tree(bank.orig_playlist(playlist["id"])["tree"])}
        rows = []
        for node, parent, depth in iter_tree(playlist["tree"]):
            in_random = bool(parent) and parent["rs"] >= RS_TYPE_CONTINUOUS_RANDOM
            row = {"id": node["id"], "kind": node["kind"], "depth": depth, "is_root": parent is None, "loop": node["loop"],
                   "selected": node["id"] == self.item_id, "was": self.was_text(node, parent, original_by_id),
                   "in_random": in_random, "chance": chance_percent(parent, node) if in_random else 0,
                   "chance_enabled": in_random and len(parent["kids"]) > 1}
            if node["kind"] == "g":
                row.update({"label": localized("%1 item", 1) if len(node["kids"]) == 1 else localized("%1 items", len(node["kids"])), "rs": node["rs"], "seg": 0,
                            "color": "", "show_subopts": node["rs"] >= RS_TYPE_CONTINUOUS_RANDOM, "avoid": node["avoid"],
                            "shuffle": node["shuffle"], "missing": False})
            else:
                row.update({"label": bank.seg_label(node["seg"]), "rs": RS_TYPE_LEAF, "seg": node["seg"], "color": bank.seg_color(node["seg"]),
                            "show_subopts": False, "avoid": 0, "shuffle": False, "missing": bank.segment(node["seg"]) is None})
            rows.append(row)
        return rows

    def item_props(self) -> dict:
        playlist = self.playlist()
        found = find_item(playlist["tree"], self.item_id) or {"node": playlist["tree"], "parent": None}
        node = found["node"]
        is_group = node["kind"] == "g"
        return {"id": node["id"], "is_group": is_group, "seg_text": localized("0 (group)") if is_group else str(node["seg"]),
                "children": len(node["kids"]) if is_group else 0,
                "rs_text": f"{node['rs']} · {rs_names()[node['rs']]}" if is_group else localized("−1 (segment)"),
                "loop_min": node["loop_min"], "loop_max": node["loop_max"], "weight": node["weight"], "use_weight": node["use_weight"]}

    def rule_views(self) -> list:
        bank, playlist = self.bank(), self.playlist()
        looping = rule_for(playlist, self.segment_id, self.segment_id) if playlist["rules"] else None
        views = []
        count = len(playlist["rules"])
        for index, rule in enumerate(playlist["rules"]):
            in_use = [label for key, label in rare_rule_field_labels().items() if rule[key] != RULE_DEFAULTS[key]]
            views.append({
                "id": rule["id"], "index": index, "hit": rule is looping,
                "from": self.rule_end_value(rule["from_ids"]), "to": self.rule_end_value(rule["to_ids"]),
                "from_text": rule_end_text(rule["from_ids"]), "to_text": rule_end_text(rule["to_ids"]),
                "exit_at": rule["exit_at"], "fade_out": rule["fade_out"], "post_exit": rule["post_exit"],
                "sync_to": rule["sync_to"], "fade_in": rule["fade_in"], "pre_entry": rule["pre_entry"],
                "cue_filter": bank.cue_filter_text(rule["cue_filter"]), "fade_out_offset": rule["fade_out_offset"],
                "curve_out": rule["curve_out"], "jump_to": rule["jump_to"], "fade_in_offset": rule["fade_in_offset"],
                "curve_in": rule["curve_in"], "trans_seg": rule["trans_seg"], "trans_fade_in": rule["trans_fade_in"],
                "trans_fade_out": rule["trans_fade_out"], "trans_pre_entry": rule["trans_pre_entry"],
                "trans_post_exit": rule["trans_post_exit"], "in_use": localized("set: %1", ", ".join(in_use)) if in_use else "",
                "can_up": index > 1, "can_down": 0 < index < count - 1, "can_delete": index > 0,
            })
        return views

    def rule_end_value(self, ids: list) -> str:
        if ids == [ANY_OBJECT_ID]:
            return "any"
        return str(ids[0]) if len(ids) == 1 else "multi"

    def segment_choices(self, segment_ids: list) -> list:
        bank = self.bank()
        return [{"id": segment_id, "label": f"{bank.seg_label(segment_id)} · {segment_id}"} for segment_id in segment_ids]

    def playlist_view(self) -> dict:
        bank, playlist = self.bank(), self.playlist()
        if bank is None or playlist is None:
            return {}
        switch = bank.switch(playlist["sw"]) if playlist["sw"] else None
        siblings = []
        if switch:
            for kid in switch["kids"]:
                sibling = bank.playlist(kid)
                if sibling is not None:
                    siblings.append({"id": kid, "name": bank.playlist_name(sibling), "open": kid == playlist["id"]})
        checks = bank.timing_checks(playlist)
        for check in checks:
            check["seg_label"] = bank.seg_label(check["seg_id"]) if check["seg_id"] else ""
        segment_ids = bank.playlist_segments(playlist)
        return {
            "key": bank.key, "pck": bank.pck, "bnk": bank.bnk, "id": playlist["id"], "name": bank.playlist_name(playlist),
            "edited": bank.playlist_touched(playlist),
            "switch": {"id": switch["id"], "kids": len(switch["kids"]), "total": switch["total"]} if switch else None,
            "siblings": siblings, "tree_rows": self.tree_rows(), "item": self.item_props(), "rules": self.rule_views(),
            "checks": checks, "checks_warn": sum(1 for check in checks if check["sev"] == "warn"),
            "segments": self.segment_choices([s for s in segment_ids if bank.segment(s) is not None]),
            "all_segments": self.segment_choices(list(bank.cur["segments"].keys())),
            "leaves": [{"id": leaf["id"], "label": localized("item %1", leaf["id"]) + " · " + bank.seg_label(leaf["seg"])} for leaf in tree_leaves(playlist["tree"])],
            "seg_name": bank.seg_label(self.segment_id) if self.segment_id is not None else "",
        }

    # Segment view.

    def segment_view(self) -> dict:
        bank, segment = self.bank(), self.segment()
        if bank is None or segment is None:
            return {}
        selected_track, selected_clip = self.selected_clip()
        tracks = []
        for track_id in segment["tracks"]:
            track = bank.track(track_id)
            if track is None:
                continue
            original = bank.orig["tracks"].get(track_id)
            clips = []
            for clip_index, clip in enumerate(track["clips"]):
                original_clip = original["clips"][clip_index] if original and clip_index < len(original["clips"]) else None
                clips.append(dict(clip, src_name=bank.src_name(clip["src"]), replaced=clip != original_clip,
                                  selected=selected_track is track and selected_clip == clip_index))
            first = track["clips"][0] if track["clips"] else None
            tracks.append({
                "id": track_id, "type": track["type"], "type_name": track_type_names()[track["type"]], "nsub": sub_count(track),
                "vol": track["vol"], "clips": clips,
                "src_label": f"WEM {first['src']} · {bank.src_name(first['src'])}" if first else localized("No clips"),
            })
        return {
            "key": bank.key, "id": segment["id"], "label": bank.seg_label(segment["id"]), "color": bank.seg_color(segment["id"]),
            "edited": bank.segment_edited(segment["id"]), "entry": segment["entry"], "exit": segment["exit"], "dur": segment["dur"],
            "tempo": segment["tempo"], "sig_n": segment["sig_n"], "sig_d": segment["sig_d"], "grid_period": segment["grid_period"],
            "grid_offset": segment["grid_offset"], "meter_override": segment["meter_override"], "beat_ms": beat_ms(segment), "bar_ms": bar_ms(segment),
            "cues": [{"index": index, "name": cue["name"], "ms": cue["ms"]} for index, cue in enumerate(segment["cues"])],
            "view_start": bank.view_start(segment), "view_end": bank.view_end(segment), "tracks": tracks,
        }

    def props_view(self) -> dict:
        bank, segment = self.bank(), self.segment()
        if bank is None or segment is None:
            return {}
        track, clip_index = self.selected_clip()
        view = {"cue_index": self.selected_cue_index(segment), "seg_note": (localized("%1 custom cue", 1) if len(segment["cues"]) == 1 else localized("%1 custom cues", len(segment["cues"]))) if segment["cues"] else ""}
        if track is None:
            view.update({"has_track": False, "has_clip": False})
            return view
        nsub = sub_count(track)
        listed = track["src_list"]
        source_index = clamp(self.source_index.get(track["id"], 0), 0, max(0, len(listed) - 1))
        original = bank.orig["tracks"].get(track["id"])
        view.update({
            "has_track": True, "track_id": track["id"], "vol": track["vol"], "type": track["type"], "nsub": nsub,
            "src_list": listed, "source_index": source_index,
            "trk_note": localized("Source list edited") if original is not None and listed != original["src_list"] else "",
            "type_tip": self.track_type_tip(track, nsub), "clip_count": len(track["clips"]),
            "has_clip": clip_index is not None,
        })
        if clip_index is not None:
            clip = track["clips"][clip_index]
            start, end = clip_span(clip)
            notes = []
            if clip["fade_in"] or clip["fade_out"]:
                notes.append(localized("Fades set"))
            if nsub > 1:
                notes.append(localized("Subtrack %1 of %2", clip["sub"] + 1, nsub))
            source = bank.cur["sources"].get(clip["src"])
            view.update({"clip_index": clip_index, "clip": dict(clip, span_a=start, span_b=end),
                         "src_name": bank.src_name(clip["src"]) if source else localized("not found"), "clip_note": " · ".join(notes)})
        return view

    def track_type_tip(self, track: dict, nsub: int) -> str:
        if nsub < 2:
            return localized("A track can hold alternative versions of itself, its subtracks: add one from the track menu (…). With Random step or Sequence step each pass plays one of them.")
        if track["type"] == 0:
            return localized("Normal is meant for one subtrack, so this page plays only the first. Random step or Sequence step alternate them.")
        if track["type"] == TRACK_TYPE_SWITCH:
            return localized("A game state picks one of the %1 subtracks. Replace every one of them, or the original still plays on some passes.", nsub)
        return localized("Each pass picks one of the %1 subtracks. Replace every one of them, or the original still plays on some passes.", nsub)

    # Tree edits.

    def node(self, item_id: int):
        playlist = self.playlist()
        return find_item(playlist["tree"], item_id) if playlist else None

    def step_loop(self, item_id: int, delta: int) -> bool:
        found = self.node(item_id)
        if found is None:
            return False
        node = found["node"]
        if delta < 0 and node["loop"] > 1:
            return self.edit(localized("Loop count %1.", loop_text(node["loop"] - 1)), lambda bank: node.__setitem__("loop", node["loop"] - 1))
        if delta > 0 and node["loop"] != 0 and node["loop"] < MAX_LOOP_COUNT:
            return self.edit(localized("Loop count %1.", loop_text(node["loop"] + 1)), lambda bank: node.__setitem__("loop", node["loop"] + 1))
        return False

    def toggle_infinite(self, item_id: int) -> bool:
        found = self.node(item_id)
        if found is None:
            return False
        node = found["node"]
        return self.edit(localized("Plays once now.") if node["loop"] == 0 else localized("Loops forever now."), lambda bank: node.__setitem__("loop", 1 if node["loop"] == 0 else 0))

    def set_play_type(self, item_id: int, rs_type: int) -> bool:
        found = self.node(item_id)
        if found is None or found["node"]["kind"] != "g":
            return False
        node = found["node"]

        def change(bank):
            node["rs"] = rs_type
            node["avoid"] = min(node["avoid"], max(0, len(node["kids"]) - 1))

        return self.edit(localized("Group set to %1.", rs_names()[rs_type]), change)

    def set_chance(self, item_id: int, value: float) -> bool:
        found = self.node(item_id)
        if found is None or found["parent"] is None:
            return False
        return self.edit(localized("Chance changed."), lambda bank: set_chance(found["parent"], found["node"], value))

    def set_avoid(self, item_id: int, value: float) -> bool:
        found = self.node(item_id)
        if found is None:
            return False
        node = found["node"]
        return self.edit(localized("Avoid-repeat count changed."), lambda bank: node.__setitem__("avoid", clamp(js_round(value or 0), 0, max(0, len(node["kids"]) - 1))))

    def set_shuffle(self, item_id: int, on: bool) -> bool:
        found = self.node(item_id)
        if found is None:
            return False
        return self.edit(localized("Shuffle on.") if on else localized("Shuffle off."), lambda bank: found["node"].__setitem__("shuffle", bool(on)))

    def tree_menu(self, item_id: int) -> list:
        found = self.node(item_id)
        if found is None:
            return []
        node, parent, index = found["node"], found["parent"], found["index"]
        items = [{"head": localized("Group %1", node["id"]) if node["kind"] == "g" else localized("Segment %1", node["seg"])}]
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
            def change(bank):
                parent["kids"].insert(index + offset, parent["kids"].pop(index))
            return change

        def duplicate(bank):
            clone = copy.deepcopy(node)
            for item, _, _ in iter_tree(clone):
                item["id"] = bank.new_item_id(self.rng)
            parent["kids"].insert(index + 1, clone)
            self.item_id = clone["id"]

        def wrap(bank):
            group = new_group(bank.new_item_id(self.rng), [node])
            parent["kids"][index] = group
            self.item_id = group["id"]

        def ungroup(bank):
            parent["kids"][index:index + 1] = node["kids"]
            self.item_id = parent["id"]

        def remove(bank):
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
        def change(bank):
            group, at = self.target_group()
            leaf = new_leaf(bank.new_item_id(self.rng), segment_id)
            group["kids"].insert(at, leaf)
            self.item_id = leaf["id"]

        return self.edit(localized("Added segment %1.", segment_id), change)

    def add_group_item(self) -> bool:
        def change(bank):
            group, at = self.target_group()
            created = new_group(bank.new_item_id(self.rng), [])
            group["kids"].insert(at, created)
            self.item_id = created["id"]

        return self.edit(localized("Added an empty group."), change)

    def move_item(self, item_id: int, target_id: int, position: str) -> bool:
        # The item goes before or after the target, or at the end of the target when that is a group.
        playlist = self.playlist()
        dragged, target = find_item(playlist["tree"], item_id), find_item(playlist["tree"], target_id)
        if dragged is None or target is None or item_id == target_id or find_item(dragged["node"], target_id):
            return False
        if position == "into" and target["node"]["kind"] != "g":
            return False
        if position != "into" and target["parent"] is None:
            return False

        def change(bank):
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

        def change(bank):
            if key == "weight":
                node["weight"] = clamp(js_round(float(value) * 1000) / 1000, 0, 100)
            elif key == "use_weight":
                node["use_weight"] = bool(value)
            else:
                node[key] = clamp(js_round(float(value)), 0, MAX_LOOP_COUNT)

        return self.edit(localized("Item %1: %2 set.", node["id"], item_field_labels().get(key, key)), change)

    def revert_playlist(self) -> bool:
        playlist = self.playlist()

        def change(bank):
            original = bank.orig_playlist(playlist["id"])
            for leaf in tree_leaves(playlist["tree"]) + tree_leaves(original["tree"]):
                if leaf["seg"] in bank.orig["segments"]:
                    bank.cur["segments"][leaf["seg"]] = copy.deepcopy(bank.orig["segments"][leaf["seg"]])
                    for track_id in bank.orig["segments"][leaf["seg"]]["tracks"]:
                        if track_id in bank.orig["tracks"]:
                            bank.cur["tracks"][track_id] = copy.deepcopy(bank.orig["tracks"][track_id])
            playlist["tree"] = copy.deepcopy(original["tree"])
            playlist["rules"] = copy.deepcopy(original["rules"])
            if find_item(playlist["tree"], self.item_id) is None:
                self.item_id = playlist["tree"]["id"]

        return self.edit(localized("Playlist reverted to the game's values."), change)

    # Rule edits.

    def rule(self, rule_id: int):
        playlist = self.playlist()
        return next((rule for rule in playlist["rules"] if rule["id"] == rule_id), None) if playlist else None

    def set_rule_field(self, rule_id: int, key: str, value) -> bool:
        rule = self.rule(rule_id)
        if rule is None:
            return False
        if key in ("from", "to"):
            field = "from_ids" if key == "from" else "to_ids"
            new_value = [ANY_OBJECT_ID] if value == "any" else [int(value)]
        elif key == "cue_filter":
            text = str(value).strip()
            new_value = 0 if not text else int(text) if text.isdigit() else fnv1_hash(text)
            field = key
        elif key in ("post_exit", "pre_entry", "trans_pre_entry", "trans_post_exit"):
            new_value, field = bool(value), key
        else:
            try:
                new_value = int(float(value))
            except (TypeError, ValueError):
                new_value = 0
            if key in ("fade_in", "fade_out", "trans_fade_in", "trans_fade_out"):
                new_value = max(0, new_value)
            field = key

        def change(bank):
            rule[field] = new_value
            if field == "trans_seg":
                rule["has_transition"] = bool(new_value)

        return self.edit(localized("Rule %1: %2 changed.", rule_id, rule_field_labels().get(field, key)), change)

    def rule_action(self, rule_id: int, action: str) -> bool:
        playlist = self.playlist()
        index = next((i for i, rule in enumerate(playlist["rules"]) if rule["id"] == rule_id), -1)
        if index < 0:
            return False
        rules = playlist["rules"]
        if action == "del" and index > 0:
            return self.edit(localized("Rule removed."), lambda bank: rules.pop(index))
        if action == "up" and index > 1:
            return self.edit(localized("Rule moved up."), lambda bank: rules.insert(index - 1, rules.pop(index)))
        if action == "down" and 0 < index < len(rules) - 1:
            return self.edit(localized("Rule moved down."), lambda bank: rules.insert(index + 1, rules.pop(index)))
        return False

    def add_rule(self) -> bool:
        playlist = self.playlist()
        if playlist is None or self.segment_id is None:
            return False
        next_id = max((rule["id"] for rule in playlist["rules"]), default=0) + 1
        return self.edit(localized("Rule added."), lambda bank: playlist["rules"].append(new_rule(next_id, from_ids=[self.segment_id])))

    # Segment edits.

    def set_entry(self, segment: dict, ms: float):
        segment["entry"] = float(clamp(js_round(ms), 0, segment["exit"] - 100))

    def set_exit(self, segment: dict, ms: float):
        segment["exit"] = float(clamp(js_round(ms), segment["entry"] + 100, self.bank().content_end(segment) + 30000))
        if segment["dur"] < segment["exit"]:
            segment["dur"] = segment["exit"]

    def set_segment_field(self, key: str, value) -> bool:
        segment = self.segment()
        if segment is None:
            return False
        if key == "meter_override":
            return self.edit(localized("Own tempo on.") if value else localized("Own tempo off."), lambda bank: self.apply_meter_override(segment, bool(value)))
        if key in ("tempo", "sig_n", "sig_d", "grid_period", "grid_offset"):
            try:
                number = float(value)
            except (TypeError, ValueError):
                return False
            if key == "tempo" and not 20 <= number <= 300:
                return False
            if key == "sig_n" and not 1 <= number <= 16:
                return False

            def change(bank):
                # A segment that follows its parent's tempo gets its own meter as soon as one of its values changes.
                if not segment["meter_override"]:
                    self.apply_meter_override(segment, True)
                if key in ("sig_n", "sig_d"):
                    segment[key] = int(round(number))
                elif key == "grid_offset":
                    segment[key] = float(js_round(number))
                elif key == "grid_period":
                    segment[key] = number if number > 0 else 0.0
                else:
                    segment[key] = number

            label = (localized("Tempo of segment %1 changed.", segment["id"]) if key == "tempo" else localized("Time signature changed.") if key in ("sig_n", "sig_d")
                     else localized("%1 set.", segment_key_labels()[key]))
            return self.edit(label, change)
        ms = value if isinstance(value, (int, float)) else None
        if ms is None:
            return False

        def change_time(bank):
            if key == "entry":
                self.set_entry(segment, ms)
            elif key == "exit":
                self.set_exit(segment, ms)
            elif key == "dur":
                segment["dur"] = float(max(1, js_round(ms)))

        return self.edit(localized("%1 set.", segment_key_labels()[key]), change_time)

    def apply_meter_override(self, segment: dict, on: bool):
        segment["meter_override"] = on

    def move_cue(self, which: str, cue_index: int, ms: float) -> bool:
        segment = self.segment()
        if segment is None:
            return False
        if which == "custom":
            if not 0 <= cue_index < len(segment["cues"]):
                return False
            moved = segment["cues"][cue_index]
            end = self.bank().view_end(segment)

            def change(bank):
                moved["ms"] = float(clamp(js_round(ms), 0, end))
                segment["cues"].sort(key=lambda cue: cue["ms"])
                self.cue_index[segment["id"]] = segment["cues"].index(moved)

            return self.edit(localized("Custom cue %1 moved to %2.", moved["name"] or unnamed_cue(), fmt_time(clamp(js_round(ms), 0, end))), change)
        # The status names where the cue landed, which the clamp of set_entry or set_exit decides.
        setter, field = (self.set_entry, "entry") if which == "entry" else (self.set_exit, "exit")
        changed = self.edit("", lambda bank: setter(segment, ms))
        if changed:
            self.status = localized("Entry moved to %1.", fmt_time(segment[field])) if field == "entry" else localized("Exit moved to %1.", fmt_time(segment[field]))
        return changed

    def set_cues_to_selection(self, start: float, end: float) -> bool:
        segment = self.segment()
        if segment is None:
            return False

        def change(bank):
            segment["entry"] = 0.0
            self.set_exit(segment, end)
            self.set_entry(segment, start)

        return self.edit(localized("Entry %1 and Exit %2 set from the selection.", fmt_time(start), fmt_time(end)), change)

    def add_cue(self, ms: float) -> bool:
        segment = self.segment()
        if segment is None:
            return False
        at = float(js_round(clamp(ms, 0, self.bank().view_end(segment))))

        def change(bank):
            cue = {"id": 0, "name": f"Cue {len(segment['cues']) + 1}", "ms": at}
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
        old_name = segment["cues"][index]["name"] or unnamed_cue()
        return self.edit(localized("Cue %1 renamed to %2.", old_name, name), lambda bank: segment["cues"][index].__setitem__("name", name))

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
        name = segment["cues"][index]["name"] or unnamed_cue()
        return self.edit(localized("Cue %1 removed.", name), lambda bank: segment["cues"].pop(index))

    # Track edits.

    def set_track_volume(self, track_id: int, value) -> bool:
        track = self.bank().track(track_id)
        if track is None:
            return False
        volume = None if value is None else clamp(value, -96, 24)
        original = self.bank().orig["tracks"][track_id]["vol"]
        suffix = localized(" (a Volume property is inserted on apply)") if original is None and volume is not None else ""
        text = localized("none") if volume is None else f"{'+' if volume > 0 else ''}{volume:.1f} dB"
        return self.edit(localized("Track %1 volume %2%3.", track_id, text, suffix), lambda bank: track.__setitem__("vol", volume))

    def set_track_type(self, track_id: int, track_type: int) -> bool:
        track = self.bank().track(track_id)
        if track is None or track_type == TRACK_TYPE_SWITCH:
            return False
        return self.edit(localized("Track %1 is now %2.", track_id, track_type_names()[track_type]), lambda bank: track.__setitem__("type", track_type))

    def select_source_entry(self, index: int):
        track, _ = self.selected_clip()
        if track is not None:
            self.source_index[track["id"]] = index

    def set_source_entry(self, index: int, source_id: int) -> bool:
        track, _ = self.selected_clip()
        if track is None or not 0 <= index < len(track["src_list"]):
            return False

        def change(bank):
            track["src_list"][index] = source_id
            self.ensure_source(bank, source_id)

        return self.edit(localized("Track %1: source %2 set to WEM %3.", track["id"], index + 1, source_id), change)

    def ensure_source(self, bank: BankDraft, source_id: int):
        # A WEM another bank or a media pck holds gets a record in this bank too, so its views can name and place it.
        if source_id not in bank.cur["sources"]:
            location = self.media_index.get(source_id)
            bank.cur["sources"][source_id] = {"name": self.names.get(source_id, ""), "ms": 0.0, "pck": location["pck"] if location else ""}

    def home_pck(self, bank: BankDraft, source_id: int) -> str:
        # A new WEM goes into the media pck of the one it takes over, or into the game's first one when that WEM lives in a bank.
        names = [pck["name"] for pck in self.music_pcks]
        pck_name = bank.cur["sources"].get(source_id, {}).get("pck", "")
        return pck_name if pck_name in names else (names[0] if names else "")

    def move_in_source_list(self, track: dict, old_id: int, new_id: int):
        # The track's source list keeps up with the clips: a WEM no clip plays any more makes room for the new one.
        listed = track["src_list"]
        if new_id in listed:
            return
        if old_id in listed and not any(clip["src"] == old_id for clip in track["clips"]):
            listed[listed.index(old_id)] = new_id
        else:
            listed.append(new_id)

    def set_clip_source(self, track: dict, clip_index: int, source_id: int, bank: BankDraft):
        # Picking a WEM points the clip at it and takes its length; unlike Replace audio, the segment is not re-timed.
        clip = track["clips"][clip_index]
        old_id = clip["src"]
        clip["src"] = source_id
        wem = bank.cur["sources"].get(source_id)
        if wem and wem.get("ms"):
            clip["src_dur"] = float(wem["ms"])
            start, end = clip_span(clip)
            if end - start < 100:
                clip["begin_trim"] = 0.0
                clip["end_trim"] = 0.0
        self.ensure_source(bank, source_id)
        self.move_in_source_list(track, old_id, source_id)

    def pick_clip_source(self, track_id: int, clip_index: int, source_id: int) -> bool:
        track = self.bank().track(track_id)
        if track is None or not 0 <= clip_index < len(track["clips"]) or track["clips"][clip_index]["src"] == source_id:
            return False
        return self.edit(localized("Clip %1 of track %2 now plays WEM %3.", clip_index + 1, track_id, source_id),
                         lambda bank: self.set_clip_source(track, clip_index, source_id, bank))

    def set_clip_source_only(self, source_id: int) -> bool:
        track, clip_index = self.selected_clip()
        if track is None or clip_index is None:
            return False

        def change(bank):
            track["clips"][clip_index]["src"] = source_id
            self.ensure_source(bank, source_id)

        return self.edit(localized("Clip %1 of track %2: source id %3.", clip_index + 1, track["id"], source_id), change)

    def add_subtrack(self, track: dict, source_id: int, bank: BankDraft) -> int:
        # A new subtrack gets one clip with the chosen WEM, heard where the track's first clip is heard; a Normal track becomes Random step.
        first = track["clips"][0] if track["clips"] else None
        wem = bank.cur["sources"].get(source_id)
        length = wem["ms"] if wem and wem.get("ms") else first["src_dur"] if first else 10000.0
        sub = sub_count(track) if track["clips"] else 0
        track["clips"].append({"sub": sub, "src": source_id, "event_id": 0, "play_at": clip_span(first)[0] if first else 0.0,
                               "begin_trim": 0.0, "end_trim": 0.0, "src_dur": float(length), "fade_in": 0.0, "curve_in": CURVE_LINEAR,
                               "fade_out": 0.0, "curve_out": CURVE_LINEAR})
        track["sub_count"] = max(track["sub_count"], sub + 1)
        if track["type"] == 0 and sub > 0:
            track["type"] = 1
        self.ensure_source(bank, source_id)
        if source_id not in track["src_list"]:
            track["src_list"].append(source_id)
        return len(track["clips"]) - 1

    def add_subtrack_with(self, track_id: int, source_id: int) -> bool:
        track = self.bank().track(track_id)
        if track is None:
            return False
        was_normal = track["type"] == 0 and bool(track["clips"])
        added = []
        label = localized("Subtrack %1 added to track %2 with WEM %3%4.", sub_count(track) + (1 if track["clips"] else 0), track_id, source_id,
                          localized("; the track is now Random step") if was_normal else "")
        changed = self.edit(label, lambda bank: added.append(self.add_subtrack(track, source_id, bank)))
        if changed:
            self.clip_ref = (track_id, added[0])
        return changed

    def selected_clip_index(self, track_id: int):
        # The selected clip when it belongs to this track, else None.
        track = self.bank().track(track_id)
        if self.clip_ref and self.clip_ref[0] == track_id and self.clip_ref[1] < len(track["clips"]):
            return self.clip_ref[1]
        return None

    def subtrack_to_remove(self, track_id: int) -> int:
        track = self.bank().track(track_id)
        clip_index = self.selected_clip_index(track_id)
        return track["clips"][clip_index]["sub"] if clip_index is not None else sub_count(track) - 1

    def can_remove_subtrack(self, track_id: int) -> bool:
        track = self.bank().track(track_id)
        sub = self.subtrack_to_remove(track_id)
        return sub_count(track) > 1 and any(clip["sub"] != sub for clip in track["clips"])

    def remove_subtrack(self, track_id: int) -> bool:
        if not self.can_remove_subtrack(track_id):
            return False
        track = self.bank().track(track_id)
        sub = self.subtrack_to_remove(track_id)

        def change(bank):
            track["clips"] = [clip for clip in track["clips"] if clip["sub"] != sub]
            for clip in track["clips"]:
                if clip["sub"] > sub:
                    clip["sub"] -= 1
            track["sub_count"] = max(1, track["sub_count"] - 1)

        return self.edit(localized("Subtrack %1 removed from track %2.", sub + 1, track_id), change)

    def track_replaced(self, track_id: int) -> bool:
        bank = self.bank()
        track, original = bank.track(track_id), bank.orig["tracks"][track_id]
        return (track["src_list"] != original["src_list"] or track["type"] != original["type"] or len(track["clips"]) != len(original["clips"])
                or any(clip["src"] != old["src"] for clip, old in zip(track["clips"], original["clips"])))

    def track_menu(self, track_id: int) -> list:
        bank = self.bank()
        track = bank.track(track_id)
        return [
            {"head": localized("Track %1", track_id)},
            {"label": localized("Replace audio…"), "action": "replace", "disabled": not track["clips"]},
            {"label": localized("Add WEM…"), "action": "addwem", "disabled": False},
            {"label": localized("Add subtrack…"), "action": "addsub", "disabled": False},
            {"label": localized("Remove subtrack %1", self.subtrack_to_remove(track_id) + 1), "action": "removesub", "disabled": not self.can_remove_subtrack(track_id)},
            {"label": localized("Restore the original audio"), "action": "restore", "disabled": not self.track_replaced(track_id)},
            {"label": localized("Reset volume"), "action": "resetvol", "disabled": track["vol"] == bank.orig["tracks"][track_id]["vol"]},
        ]

    def restore_track(self, track_id: int) -> bool:
        def change(bank):
            segment = bank.segment_of_track(track_id)
            bank.cur["tracks"][track_id] = copy.deepcopy(bank.orig["tracks"][track_id])
            if segment is not None:
                bank.cur["segments"][segment["id"]] = copy.deepcopy(bank.orig["segments"][segment["id"]])

        return self.edit(localized("Original audio restored."), change)

    def reset_volume(self, track_id: int) -> bool:
        bank = self.bank()
        return self.edit(localized("Volume reset."), lambda b: b.cur["tracks"][track_id].__setitem__("vol", bank.orig["tracks"][track_id]["vol"]))

    # Clip edits.

    def select_clip(self, track_id: int, clip_index: int):
        self.clip_ref = (track_id, clip_index)

    def set_clip_field(self, key: str, value: float) -> bool:
        track, clip_index = self.selected_clip()
        if track is None or clip_index is None or value is None:
            return False
        clip = track["clips"][clip_index]

        def change(bank):
            start, end = clip_span(clip)
            length = js_round(end - start)
            if key == "begin_trim":
                clip["begin_trim"] = float(clamp(value, 0, clip["src_dur"] + clip["end_trim"] - 100))
            elif key == "end_trim":
                clip["end_trim"] = float(clamp(value, -(clip["src_dur"] - clip["begin_trim"] - 100), 0))
            elif key == "fade_in":
                clip["fade_in"] = float(clamp(js_round(value), 0, length - clip["fade_out"]))
            elif key == "fade_out":
                clip["fade_out"] = float(clamp(js_round(value), 0, length - clip["fade_in"]))
            elif key in ("curve_in", "curve_out", "sub"):
                clip[key] = int(value)
            else:
                clip["play_at"] = float(js_round(value))

        return self.edit(localized("%1 set.", clip_key_labels()[key]), change)

    def commit_clip(self, track_id: int, clip_index: int, fields: dict, label: str) -> bool:
        track = self.bank().track(track_id)
        if track is None or not 0 <= clip_index < len(track["clips"]):
            return False
        clip = track["clips"][clip_index]
        self.clip_ref = (track_id, clip_index)
        return self.edit(label, lambda bank: clip.update({key: float(value) for key, value in fields.items()}))

    # Draft.

    def revert_change(self, rev: str) -> bool:
        key, kind, raw_id = rev.split("|")
        bank = self.banks.get(key)
        return bank is not None and self.edit(localized("Change reverted."), lambda draft: draft.revert_change(kind, int(raw_id)), bank)

    def change_rows(self) -> list:
        rows = []
        for bank in self.banks.values():
            rows.extend(bank.change_rows())
        return rows

    def discard_draft(self):
        # An imported mod replaces the whole draft, with no way back to the one it replaced.
        for bank in self.banks.values():
            if bank.cur != bank.orig:
                bank.cur = copy_model(bank.orig)
        self.unrestored_banks = []
        self.undo_stack, self.redo_stack = [], []
        self.after_model_change()

    def reset_all(self) -> bool:
        snapshots = []
        for bank in self.banks.values():
            if bank.cur != bank.orig:
                snapshots.append((bank.key, bank.snapshot()))
                bank.cur = copy_model(bank.orig)
        self.unrestored_banks = []
        if snapshots:
            self.push_undo(snapshots)
        self.after_model_change()
        self.status = localized("Draft cleared.")
        return bool(snapshots)

    def new_wem_id(self) -> int:
        candidate = 900000001
        while candidate in self.original_ids or any(candidate in bank.cur["sources"] for bank in self.banks.values()):
            candidate += 1
        return candidate

    def wem_id_state(self, text: str) -> dict:
        wem_id = parse_wem_id(text)
        if wem_id is None:
            return {"block": True, "note": localized("A WEM id is a whole number from 0 to 4294967295.")}
        bank = self.bank()
        if wem_id in self.original_ids or (bank and wem_id in bank.orig["sources"]):
            name = bank.orig["sources"].get(wem_id, {}).get("name") if bank else ""
            return {"block": True, "note": localized("WEM %1 is already in the game files (%2). Pick another id.", wem_id, name) if name
                    else localized("WEM %1 is already in the game files. Pick another id.", wem_id)}
        if bank and bank.cur["sources"].get(wem_id, {}).get("added"):
            return {"block": False, "note": localized("WEM %1 was already added in this draft: adding it again replaces it.", wem_id)}
        return {"block": False, "note": localized("Free id.")}

    def add_wem(self, bank_key: str, wem_id: int, file_name: str, length_ms: float, pck_name: str, target: dict) -> bool:
        # The WEM was converted off the page, so it lands in the bank the dialog was opened on.
        bank = self.banks.get(bank_key)
        if bank is None:
            return False
        if not target:
            label = localized("Added WEM %1 to %2.", wem_id, pck_name)
        elif target.get("new_sub"):
            label = localized("Added WEM %1 to %2 in a new subtrack of track %3.", wem_id, pck_name, target["tid"])
        else:
            label = localized("Added WEM %1 to %2; clip %3 of track %4 plays it.", wem_id, pck_name, target["ci"] + 1, target["tid"])
        added = []

        def change(bank):
            bank.cur["sources"][wem_id] = added_source(file_name, length_ms, pck_name)
            if target and target.get("new_sub"):
                added.append(self.add_subtrack(bank.track(target["tid"]), wem_id, bank))
            elif target:
                self.set_clip_source(bank.track(target["tid"]), target["ci"], wem_id, bank)

        changed = self.edit(label, change, bank)
        if changed and added and bank is self.bank():
            self.clip_ref = (target["tid"], added[0])
        return changed

    def replace_audio(self, bank_key: str, track_id: int, clip_index: int, wem_id: int, file_name: str, length_ms: float) -> bool:
        bank = self.banks.get(bank_key)
        track = bank.track(track_id) if bank else None
        segment = bank.segment_of_track(track_id) if bank else None
        if segment is None or track is None or not 0 <= clip_index < len(track["clips"]):
            return False
        old_id = track["clips"][clip_index]["src"]
        pck_name = self.home_pck(bank, old_id)
        retimed = {}

        def change(draft):
            draft.cur["sources"][wem_id] = added_source(file_name, length_ms, pck_name)
            retimed.update(draft.retime_after_replace(segment, track_id, clip_index, wem_id, length_ms))
            self.move_in_source_list(draft.track(track_id), old_id, wem_id)

        if not self.edit("", change, bank):
            return False
        if bank is self.bank():
            self.segment_id = segment["id"]
        tail = localized(" The clips after it moved with the chain.") if retimed.get("chain") else localized(" Exit moves only when the segment ended with this clip.")
        self.status = localized("Staged %1 as WEM %2 on track %3 (%4).", file_name, wem_id, track_id, fmt_short(length_ms)) + tail
        return True

    # Saved draft.

    def draft_state(self) -> dict:
        # A saved bank the game does not have right now stays in the draft as it was, until it comes back or the draft is reset.
        banks = list(self.unrestored_banks)
        for bank in self.banks.values():
            patches, added = bank.patches(), bank.added_sources()
            if patches or added:
                banks.append({"pck": bank.pck, "bnk": bank.bnk, "patches": patches,
                              "added": [dict(source, id=source_id) for source_id, source in added.items()]})
        return {"version": DRAFT_VERSION, "banks": banks}

    def find_bank_key(self, pck_name: str, bnk_id: int):
        # A game update can move a bank to another pck, so its id alone still finds it.
        key = f"{pck_name}:{bnk_id}"
        if key in self.summary_by_key:
            return key
        return next((summary["key"] for summary in self.summaries if summary["bnk"] == bnk_id), None)

    def restore_draft(self, state: dict):
        for entry in state.get("banks") or []:
            key = self.find_bank_key(entry.get("pck", ""), int(entry["bnk"]))
            if key is None:
                logger.warning(f"[HIRC Editor] bnk {entry['bnk']} of {entry.get('pck')} is not in the game right now, its edits wait in the draft")
                self.unrestored_banks.append(entry)
                continue
            bank = self.ensure_bank(key)
            patches = entry.get("patches") or []
            added = {int(source["id"]): added_source(source["file"], source["ms"], source["pck"]) for source in entry.get("added") or []}
            bank.restore_edits(patches, added)
            for source_id in patch_source_ids(patches):
                self.ensure_source(bank, source_id)
        self.undo_stack, self.redo_stack = [], []

    def picker_rows(self, query: str, target: dict) -> list:
        bank = self.bank()
        query = query.strip().lower()
        current = None
        if target and not target.get("new_sub"):
            track = bank.track(target["tid"])
            if track and target["ci"] < len(track["clips"]):
                current = track["clips"][target["ci"]]["src"]

        def hit(source_id, source):
            return not query or query in str(source_id) or query in (source.get("name") or "").lower()

        def row(source_id, source):
            where = " · ".join(part for part in (source.get("pck"), fmt_short(source["ms"]) if source.get("ms") else "") if part)
            return {"kind": "wem", "id": source_id, "name": source.get("name") or "", "where": where, "current": source_id == current}

        rows = []
        typed = parse_wem_id(query)
        if typed is not None and typed not in bank.cur["sources"]:
            rows.append({"kind": "wem", "id": typed, "name": localized("Use this id"), "where": localized("not in this bank or draft"), "current": False})
        added = [(source_id, source) for source_id, source in bank.cur["sources"].items() if source.get("added") and hit(source_id, source)]
        listed = [(source_id, source) for source_id, source in bank.cur["sources"].items() if not source.get("added") and hit(source_id, source)]
        if added:
            rows.append({"kind": "head", "label": localized("Added in this draft")})
            rows.extend(row(source_id, source) for source_id, source in added)
        if listed:
            rows.append({"kind": "head", "label": localized("In this bank")})
            rows.extend(row(source_id, source) for source_id, source in listed)
        return rows[:PICKER_ROW_LIMIT]

    def option_lists(self) -> dict:
        # The choices of the page's select boxes, as the text and value pairs they show.
        names_by_key = {"rs": rs_names(), "exit_at": exit_at_names(), "sync_to": sync_to_names(), "curves": curve_names(), "track_types": track_type_names()}
        return {key: [{"text": name, "value": index} for index, name in enumerate(names)] for key, names in names_by_key.items()}
