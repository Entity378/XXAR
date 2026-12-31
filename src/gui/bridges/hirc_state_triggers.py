import copy
import random

from src.gui.bridges.hirc_editor_model import change_rev, split_bnk_key, split_change_rev
from src.gui.bridges.hirc_music_cards import column, table
from src.system.localization import localized
from src.wwise.hirc_music_bnk import fnv1_hash

STATE_EDITS_KEY = "states"
GROUP_TARGET = "stgroups"
TRIGGER_TARGET = "sttriggers"
STATE_TARGETS = {GROUP_TARGET, TRIGGER_TARGET}
NEW_GROUP_NAME = "StateGroup_XXAR_{:08X}"
MAX_ID = 0xFFFFFFFF


def parse_name_or_id(text) -> tuple:
    # A cell takes a name, which Wwise hashes into its id, or the id itself.
    text = str(text if text is not None else "").strip()
    if not text:
        return 0, ""
    if text.isdecimal():
        if int(text) > MAX_ID:
            raise ValueError(localized("An id is a whole number from 0 to 4294967295."))
        return int(text), ""
    return fnv1_hash(text), text


def bnks_text(keys: list) -> str:
    pck_name, bnk_id = split_bnk_key(keys[0])
    return localized("%1 · bnk %2", pck_name, bnk_id) + (localized(" and %1 more", len(keys) - 1) if len(keys) > 1 else "")


def pcks_text(keys: list) -> str:
    pck_names = []
    for key in keys:
        pck_name, _ = split_bnk_key(key)
        if pck_name not in pck_names:
            pck_names.append(pck_name)
    return pck_names[0] + (localized(" +%1", len(pck_names) - 1) if len(pck_names) > 1 else "")


class StateTriggers:
    # The names typed anywhere on the switch page stay with the draft, so an id the game has shows by its name from then on.

    def __init__(self):
        self.groups = []
        self.triggers = []
        # What the last edit renamed, group ids and states by group, for the page to carry the switches' groups and paths along.
        self.renamed_group_ids = {}
        self.renamed_states = {}
        self.names = {}
        self.event_bnks = {}
        self.init_keys = []
        self.game_group_ids = set()

    def set_library(self, library: dict):
        self.event_bnks = library.get("event_bnks", {})
        self.init_keys = list(library.get("init_bnks") or [])
        self.game_group_ids = set(library.get("init_state_groups") or [])

    def snapshot(self) -> dict:
        return copy.deepcopy({"groups": self.groups, "triggers": self.triggers})

    def restore(self, data: dict):
        self.groups = copy.deepcopy(data["groups"])
        self.triggers = copy.deepcopy(data["triggers"])

    def reset_edits(self) -> bool:
        if not self.groups and not self.triggers:
            return False
        self.groups, self.triggers = [], []
        return True

    def draft_state(self) -> dict:
        return dict(self.snapshot(), names={str(name_id): name for name_id, name in self.names.items()})

    def restore_draft(self, state: dict):
        self.groups = copy.deepcopy((state or {}).get("groups") or [])
        self.triggers = copy.deepcopy((state or {}).get("triggers") or [])
        self.names = {int(name_id): name for name_id, name in ((state or {}).get("names") or {}).items()}
        # Of two groups sharing an id the later one gets a free id of its own, since the paths and triggers using it were set for the earlier one.
        seen_ids = set()
        for group in self.groups:
            if group["id"] in seen_ids:
                group["id"] = fnv1_hash(self.new_group_name())
            seen_ids.add(group["id"])

    def remember(self, text) -> int:
        name_id, name = parse_name_or_id(text)
        if name:
            self.names[name_id] = name
        return name_id

    def known_name(self, name_id: int) -> str:
        return self.names.get(name_id, "")

    def group_by_id(self, group_id: int):
        return next((group for group in self.groups if group["id"] == group_id), None)

    def group_by_name(self, name: str):
        return next((group for group in self.groups if group["name"].lower() == name.strip().lower()), None)

    def resolve_group(self, text) -> int:
        group = self.group_by_name(str(text)) if not str(text).strip().isdecimal() else None
        return group["id"] if group else self.remember(text)

    def resolve_state(self, group_id: int, text) -> int:
        group = self.group_by_id(group_id)
        state = None
        if group:
            state = next((state for state in group["states"] if state["name"].lower() == str(text).strip().lower()), None)
        return state["id"] if state else self.remember(text)

    def group_label(self, group_id: int) -> str:
        group = self.group_by_id(group_id)
        return group["name"] if group else self.known_name(group_id) or localized("State group %1", group_id)

    def state_label(self, group_id: int, state_id: int, typed_name: str = "") -> str:
        # Id 0 is the None every state group has in Wwise.
        if state_id == 0:
            return localized("None")
        group = self.group_by_id(group_id)
        state = next((state for state in group["states"] if state["id"] == state_id), None) if group else None
        return state["name"] if state else typed_name or self.known_name(state_id) or str(state_id)

    def event_id(self, trigger: dict) -> int:
        return parse_name_or_id(trigger["event"])[0]

    def where_short(self, trigger: dict) -> str:
        # The table says only which pcks; Show Changes says the banks and what is missing.
        keys = self.event_bnks.get(self.event_id(trigger)) or [] if trigger["event"].strip() else []
        if keys:
            return pcks_text(keys)
        host_keys = []
        if trigger["next_to"].strip():
            host_keys = self.event_bnks.get(parse_name_or_id(trigger["next_to"])[0]) or []
        return localized("New in %1", pcks_text(host_keys)) if host_keys else localized("Not in the game")

    def where_text(self, trigger: dict) -> str:
        if not trigger["event"].strip():
            return localized("Write the event the game posts")
        keys = self.event_bnks.get(self.event_id(trigger)) or []
        if keys:
            return bnks_text(keys)
        if not trigger["next_to"].strip():
            return localized("No bank has it: pick an event to make it next to")
        host_keys = self.event_bnks.get(parse_name_or_id(trigger["next_to"])[0]) or []
        if not host_keys:
            return localized("No bank has it, nor %1", trigger["next_to"])
        return localized("Made in %1", bnks_text(host_keys))

    def view(self, read_group_ids: list) -> dict:
        group_rows = [{"cells": {"name": group["name"], "states": ", ".join(state["name"] for state in group["states"]), "id": str(group["id"]),
                                 "read": localized("reads it") if group["id"] in read_group_ids else localized("doesn't read it")}, "edited": True, "link": 0}
                      for group in self.groups]
        group_options = [{"text": group["name"], "value": str(group["id"])} for group in self.groups]
        group_options += [{"text": self.group_label(group_id), "value": str(group_id)} for group_id in read_group_ids
                          if self.group_by_id(group_id) is None]
        trigger_rows = []
        for trigger in self.triggers:
            group = self.group_by_id(trigger["group_id"])
            options = list(group_options)
            if str(trigger["group_id"]) not in {option["value"] for option in options}:
                options.append({"text": self.group_label(trigger["group_id"]), "value": str(trigger["group_id"])})
            found = bool(self.event_bnks.get(self.event_id(trigger)))
            if group:
                state_text = str(trigger["state_id"])
            else:
                state_text = self.state_label(trigger["group_id"], trigger["state_id"], trigger["state_name"])
            cells = {"event": trigger["event"], "where": self.where_short(trigger), "next_to": "" if found else trigger["next_to"],
                     "group": str(trigger["group_id"]), "state": state_text}
            trigger_rows.append({"cells": cells, "edited": True, "link": 0,
                                 "kinds": {"next_to": "value" if found else "text", "state": "select" if group else "text"},
                                 "options": {"group": options, "state": [{"text": state["name"], "value": str(state["id"])} for state in group["states"]]
                                             if group else []}})
        return {
            "groups": table("", GROUP_TARGET, [column("name", localized("Name"), "text"), column("states", localized("States, by commas"), "text"),
                                                column("id", localized("Id"), "value", width=110), column("read", localized("This switch"), "value", width=120)],
                            group_rows, add=localized("Add a group")),
            "triggers": table("", TRIGGER_TARGET, [column("event", localized("When the game posts"), "text"), column("where", localized("In"), "value", width=150),
                                                    column("next_to", localized("Next to"), "text", width=200), column("group", localized("Set"), "select", width=250),
                                                    column("state", localized("To"), "select", width=110)],
                              trigger_rows, add=localized("Add a trigger")),
        }

    def edit_target(self, target: str, value, row: int, column_key: str, action: str, read_group_ids: list, path_states_by_group: dict) -> bool:
        if target.split("|")[0] == GROUP_TARGET:
            return self.edit_group(value, row, column_key, action, path_states_by_group)
        return self.edit_trigger(value, row, column_key, action, read_group_ids)

    def take_renamed(self) -> tuple:
        renamed = self.renamed_group_ids, self.renamed_states
        self.renamed_group_ids, self.renamed_states = {}, {}
        return renamed

    def new_group_name(self) -> str:
        # A random name, so two mods made apart seldom share a group, whose triggers would then move each other's music.
        suffix = random.randrange(2 ** 32)
        return NEW_GROUP_NAME.format(suffix)

    def check_group_free(self, group: dict, path_states_by_group: dict):
        if any(trigger["group_id"] == group["id"] for trigger in self.triggers):
            raise ValueError(localized("A trigger sets %1: remove the trigger first.", group["name"]))
        if group["id"] in path_states_by_group:
            raise ValueError(localized("A switch reads %1: take it off the switch's groups first.", group["name"]))

    def parse_states(self, group: dict, text: str, path_state_ids: set) -> tuple:
        # Each state keeps its id by its name and a new name gets its hash.
        # A state renamed in its place takes its triggers and the switches' paths along, while one taken away must be in use by none of them.
        names = [name.strip() for name in str(text).split(",") if name.strip()]
        if not names:
            raise ValueError(localized("A group needs at least one state."))
        if len({name.lower() for name in names}) != len(names):
            raise ValueError(localized("Two states have the same name."))
        old_by_name = {state["name"].lower(): state for state in group["states"]}
        states = []
        for name in names:
            old = old_by_name.get(name.lower())
            states.append({"id": old["id"], "name": name} if old else {"id": fnv1_hash(name), "name": name})
        if len({state["id"] for state in states}) != len(states):
            raise ValueError(localized("Two states have the same id."))
        kept = {state["id"] for state in states}
        renamed = {}
        if len(states) == len(group["states"]):
            renamed = {old["id"]: new["id"] for old, new in zip(group["states"], states) if old["id"] != new["id"] and old["id"] not in kept}
        for trigger in self.triggers:
            if trigger["group_id"] == group["id"] and trigger["state_id"] not in kept and trigger["state_id"] not in renamed:
                raise ValueError(localized("A trigger sets %1: change the trigger first.", self.state_label(group["id"], trigger["state_id"])))
        taken_away = sorted(path_state_ids - kept - set(renamed))
        if taken_away:
            raise ValueError(localized("A switch path plays on %1: change the path first.", self.state_label(group["id"], taken_away[0])))
        return states, renamed

    def edit_group(self, value, row: int, column_key: str, action: str, path_states_by_group: dict) -> bool:
        if action == "add":
            name = self.new_group_name()
            self.groups.append({"id": fnv1_hash(name), "name": name, "states": [{"id": fnv1_hash(state), "name": state} for state in ("On", "Off")]})
            return True
        if not 0 <= row < len(self.groups):
            return False
        group = self.groups[row]
        if action == "remove":
            self.check_group_free(group, path_states_by_group)
            del self.groups[row]
            return True
        if column_key == "name":
            name = str(value).strip()
            if not name or name.isdecimal():
                raise ValueError(localized("A group needs a name; the game's own groups are picked by id in the switch's groups."))
            other = self.group_by_name(name)
            if other is not None and other is not group:
                raise ValueError(localized("Another group has this name."))
            if name == group["name"]:
                return False
            group_id = fnv1_hash(name)
            if group_id in self.game_group_ids:
                raise ValueError(localized("The game already has a group with this name."))
            if any(draft_group["id"] == group_id for draft_group in self.groups if draft_group is not group):
                raise ValueError(localized("This name gives the id of another group."))
            for trigger in self.triggers:
                if trigger["group_id"] == group["id"]:
                    trigger.update(group_id=group_id, group_name=name)
            self.renamed_group_ids[group["id"]] = group_id
            group.update(id=group_id, name=name)
            return True
        if column_key == "states":
            states, renamed = self.parse_states(group, value, path_states_by_group.get(group["id"], set()))
            if states == group["states"]:
                return False
            group["states"] = states
            for trigger in self.triggers:
                if trigger["group_id"] == group["id"] and trigger["state_id"] in renamed:
                    trigger["state_id"] = renamed[trigger["state_id"]]
            if renamed:
                self.renamed_states[group["id"]] = renamed
            return True
        return False

    def edit_trigger(self, value, row: int, column_key: str, action: str, read_group_ids: list) -> bool:
        if action == "add":
            group = self.groups[0] if self.groups else None
            if group:
                group_id = group["id"]
            elif read_group_ids:
                group_id = read_group_ids[0]
            else:
                group_id = 0
            self.triggers.append({"event": "", "next_to": "", "group_id": group_id, "group_name": group["name"] if group else "",
                                  "state_id": group["states"][0]["id"] if group else 0, "state_name": ""})
            return True
        if not 0 <= row < len(self.triggers):
            return False
        trigger = copy.deepcopy(self.triggers[row])
        if action == "remove":
            del self.triggers[row]
            return True
        if column_key == "event":
            self.remember(value)
            trigger["event"] = str(value).strip()
        elif column_key == "next_to":
            self.remember(value)
            trigger["next_to"] = str(value).strip()
        elif column_key == "group":
            group_id = self.resolve_group(value)
            group = self.group_by_id(group_id)
            trigger.update(group_id=group_id, group_name=group["name"] if group else "")
            if group and trigger["state_id"] not in {state["id"] for state in group["states"]}:
                trigger.update(state_id=group["states"][0]["id"], state_name="")
            elif group is None and group_id != self.triggers[row]["group_id"]:
                # The page doesn't know a game group's values, so the state starts at the None every group has.
                trigger.update(state_id=0, state_name="")
        elif column_key == "state":
            state_id = self.resolve_state(trigger["group_id"], value)
            typed = str(value).strip()
            if typed.isdecimal() or self.group_by_id(trigger["group_id"]):
                typed = ""
            trigger.update(state_id=state_id, state_name=typed)
        else:
            return False
        if trigger["event"] and any(other is not self.triggers[row] and self.event_id(other) == self.event_id(trigger) and other["group_id"] == trigger["group_id"]
                                    for other in self.triggers):
            raise ValueError(localized("Another trigger of this event already sets this group."))
        if trigger == self.triggers[row]:
            return False
        self.triggers[row] = trigger
        return True

    def change_rows(self) -> list:
        rows = []
        for index, group in enumerate(self.groups):
            rows.append({"kind": localized("STATE GROUP"), "cls": "", "target": group["name"], "sub": localized("id %1 · added to the Init bank", group["id"]),
                         "lines": [localized("States: %1", ", ".join(state["name"] for state in group["states"]))], "rev": change_rev("", "stg", index)})
        for index, trigger in enumerate(self.triggers):
            rows.append({"kind": localized("TRIGGER"), "cls": "", "target": trigger["event"] or localized("(no event yet)"), "sub": self.where_text(trigger),
                         "lines": [localized("Sets %1 to %2", self.group_label(trigger["group_id"]),
                                             self.state_label(trigger["group_id"], trigger["state_id"], trigger["state_name"]))], "rev": change_rev("", "stt", index)})
        return rows

    def revert(self, rev: str, path_states_by_group: dict) -> bool:
        _, kind, index = split_change_rev(rev)
        if kind == "stg" and 0 <= index < len(self.groups):
            self.check_group_free(self.groups[index], path_states_by_group)
            del self.groups[index]
            return True
        if kind == "stt" and 0 <= index < len(self.triggers):
            del self.triggers[index]
            return True
        return False

    def patches(self) -> list:
        patches = []
        init_bnks = [split_bnk_key(key) for key in self.init_keys]
        if init_bnks:
            for group in self.groups:
                state_ids = [state["id"] for state in group["states"]]
                patches.append({"kind": "state_group", "id": group["id"], "bnks": init_bnks, "states": state_ids})
        for trigger in self.triggers:
            event_id = self.event_id(trigger)
            next_to_id, _ = parse_name_or_id(trigger["next_to"])
            if not event_id or not trigger["group_id"]:
                continue
            # An event no bank has is made in the banks of the one it goes next to.
            is_new = event_id not in self.event_bnks
            host_event_id = next_to_id if is_new else event_id
            keys = self.event_bnks.get(host_event_id)
            if keys:
                bnks = [split_bnk_key(key) for key in keys]
                patches.append({"kind": "trigger", "id": event_id, "bnks": bnks, "group_id": trigger["group_id"], "state_id": trigger["state_id"],
                                "new": is_new, "next_to": next_to_id})
        return patches

    def skipped_triggers(self) -> int:
        return sum(1 for trigger in self.triggers if not self.event_id(trigger) or not trigger["group_id"]
                   or not (self.event_bnks.get(self.event_id(trigger)) or self.event_bnks.get(parse_name_or_id(trigger["next_to"])[0])))
