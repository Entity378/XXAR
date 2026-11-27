# The edits of the Properties tab, which the timeline and the sequence groups don't make, by music object.
# An edit belongs to an object id and reaches every bank that holds the object, since Wwise keeps the copy of the bank it loads first.

import copy

from src.gui.bridges.hirc_editor_model import METER_RANGES, check_fields_fit, number_in_range, number_text, parse_number, same_as_game
from src.gui.bridges.hirc_music_cards import NODE_PATHS, parameter_name, path_label, prop_label, prop_typed
from src.gui.bridges.hirc_music_library import read_bank_bytes
from src.gui.bridges.hirc_switch_model import SWITCH_TYPE, switch_patch
from src.system.localization import localized, translatable
from src.system.logger import get_logger
from src.wwise.hirc_fields import HircLayoutError
from src.wwise.hirc_node_props import apply_edit_to_fields, field_value, props_holder
from src.wwise.hirc_objects import bank_version, read_hirc_object
from src.wwise.music_bank import iter_hirc_objects, write_music_object

logger = get_logger(__name__)

STATE_TYPE = 0x01
WRITTEN_BY_DRAFT = (0x0A, 0x0B, 0x0D)
METER_FIELD_RANGES = {"meter.tempo": METER_RANGES["tempo"], "meter.time_signature_beat_count": METER_RANGES["sig_n"],
                      "meter.grid_period": METER_RANGES["grid_period"], "meter.grid_offset": METER_RANGES["grid_offset"]}


def bank_id_of(key: str) -> int:
    return int(key.rpartition(":")[2])


def override_key(key: str) -> tuple:
    # The folder of the bank's pck and its id, the way an override in Persistent stands for it.
    pck_name, _, bank_id = key.rpartition(":")
    return pck_name.rpartition("/")[0], int(bank_id)


def new_list_item(path: str, items: list):
    # A new row copies the last one, so it starts with values the game already uses; a point goes one unit further along.
    if items:
        item = copy.deepcopy(items[-1])
        if isinstance(item, dict) and "from" in item:
            item["from"] = float(item["from"]) + 1.0
        return item
    if path.endswith("stingers"):
        return {"trigger_id": 0, "segment_id": 0, "sync_play_at": 0, "cue_filter_hash": 0, "dont_repeat_time": 0, "segment_look_ahead_count": 0}
    if path.endswith("points"):
        return {"from": 0.0, "to": 0.0, "interpolation": 4}
    return 0


def typed_like(game_value, value):
    # A field keeps the type the game stores it with: the writer packs an int, a float or a flag byte by it.
    if isinstance(game_value, bool):
        return bool(value)
    if isinstance(game_value, int):
        return int(round(float(value)))
    if isinstance(game_value, float):
        return float(value)
    return value


class ObjectBank:
    # One bank's objects by id, each read field by field the first time the page needs it.

    def __init__(self, key: str, content: bytes):
        self.key = key
        self.content = content
        self.version = bank_version(content)
        self.spans = {obj_id: (obj_type, data_start, data_end) for obj_type, obj_id, data_start, data_end in iter_hirc_objects(content)}
        self.parsed = {}

    def type_of(self, obj_id: int):
        span = self.spans.get(obj_id)
        return span[0] if span else None

    def fields(self, obj_id: int):
        if obj_id not in self.parsed:
            span = self.spans.get(obj_id)
            try:
                self.parsed[obj_id] = read_hirc_object(span[0], self.version, self.content, span[1], span[2]) if span else None
            except HircLayoutError as e:
                logger.warning(f"[HIRC Editor] Object {obj_id} of {self.key} not read: {e}")
                self.parsed[obj_id] = None
        return self.parsed[obj_id]


class MusicObjects:

    def __init__(self):
        self.object_banks = {}
        self.bank_entries = {}
        self.events_by_target = {}
        self.override_banks = {}
        self.init_bank_entry = None
        self.banks = {}
        self.edits = {}

    def set_library(self, library: dict):
        self.object_banks = library.get("object_banks", {})
        self.bank_entries = library.get("bank_entries", {})
        self.override_banks = library.get("override_banks", {})
        self.init_bank_entry = library.get("init_bank")
        self.events_by_target = {}
        for key, event_id, action_type, target_id in library.get("event_actions", []):
            self.events_by_target.setdefault(target_id, []).append((key, event_id, action_type))
        self.banks = {}

    def bank(self, key: str):
        if key not in self.banks:
            entry = self.bank_entries.get(key)
            if entry is None:
                return None
            self.banks[key] = ObjectBank(key, read_bank_bytes(entry["pck_path"], entry["offset"], entry["size"]))
        return self.banks[key]

    def init_bank(self):
        # The buses sit in the Init bank, which holds no music, so the library keeps where it is apart.
        entry = self.init_bank_entry
        if entry is None:
            return None
        if "init" not in self.banks:
            self.banks["init"] = ObjectBank("init", read_bank_bytes(entry["pck_path"], entry["offset"], entry["size"]))
        return self.banks["init"]

    def banks_of(self, obj_id: int, key: str) -> list:
        return self.object_banks.get(obj_id) or [key]

    # The object as the page shows it and the apply writes it.

    def structure_fields(self, draft, obj_id: int):
        # The draft's own edits first: segments, tracks and playlists as its music bank writer writes them, a switch with its paths and rules.
        object_bank = self.bank(draft.key)
        obj_type = object_bank.type_of(obj_id) if object_bank else None
        game_fields = object_bank.fields(obj_id) if object_bank else None
        if game_fields is None:
            return None
        try:
            if obj_type in WRITTEN_BY_DRAFT and obj_id in draft.layouts:
                body = write_music_object(draft.cur, draft.layouts, obj_type, obj_id)
                return read_hirc_object(obj_type, object_bank.version, body)
            fields = copy.deepcopy(game_fields)
            if obj_type == SWITCH_TYPE and "rules" in (draft.cur["switches"].get(obj_id) or {}):
                bank_true_flag = next((switch["true_flag"] for switch in draft.orig["switches"].values() if switch.get("true_flag")), 1)
                patch = switch_patch(obj_id, draft.orig["switches"][obj_id], draft.cur["switches"][obj_id], bank_true_flag)
                if patch:
                    apply_edit_to_fields(fields, patch)
            return fields
        except (HircLayoutError, ValueError, KeyError) as e:
            logger.warning(f"[HIRC Editor] Object {obj_id} of {draft.key} shown as the game has it: {e}")
            return copy.deepcopy(game_fields)

    def current_fields(self, draft, obj_id: int):
        fields = self.structure_fields(draft, obj_id)
        edit = self.edits.get(obj_id)
        if fields is not None and edit:
            apply_edit_to_fields(fields, edit)
        return fields

    def plain_fields(self, key: str, obj_id: int):
        # An object the draft does not write, like a state or an effect, as the game has it with its edit.
        object_bank = self.bank(key)
        game_fields = object_bank.fields(obj_id) if object_bank else None
        if game_fields is None:
            return None
        fields = copy.deepcopy(game_fields)
        if obj_id in self.edits:
            apply_edit_to_fields(fields, self.edits[obj_id])
        return fields

    # Edits.

    def edit_parts(self, obj_id: int):
        edit = self.edits.get(obj_id) or {}
        return {prop["id"]: prop["value"] for prop in edit.get("set", [])}, set(edit.get("remove", [])), dict(edit.get("fields", {}))

    def store_edit(self, key: str, obj_id: int, set_values: dict, removed: set, field_values: dict) -> bool:
        before = self.edits.get(obj_id)
        after = None
        if set_values or removed or field_values:
            after = {"type": self.bank(key).type_of(obj_id), "id": obj_id, "key": before["key"] if before else key,
                     "set": [{"id": prop_id, "value": value} for prop_id, value in sorted(set_values.items())], "remove": sorted(removed),
                     "fields": dict(sorted(field_values.items()))}
            if before and "owner" in before:
                after["owner"] = before["owner"]
        if after == before:
            return False
        if after is None:
            del self.edits[obj_id]
        else:
            self.edits[obj_id] = after
        return True

    def game_props(self, key: str, obj_id: int) -> dict:
        holder = props_holder(self.bank(key).fields(obj_id))
        return {prop["id"]: prop["value"] for prop in holder["props"]} if holder else {}

    def set_prop(self, key: str, obj_id: int, prop_id: int, value) -> bool:
        if props_holder(self.bank(key).fields(obj_id)) is None:
            return False
        set_values, removed, field_values = self.edit_parts(obj_id)
        removed.discard(prop_id)
        if same_as_game(self.game_props(key, obj_id).get(prop_id), value):
            set_values.pop(prop_id, None)
        else:
            set_values[prop_id] = value
        return self.store_edit(key, obj_id, set_values, removed, field_values)

    def remove_prop(self, key: str, obj_id: int, prop_id: int) -> bool:
        if props_holder(self.bank(key).fields(obj_id)) is None:
            return False
        set_values, removed, field_values = self.edit_parts(obj_id)
        set_values.pop(prop_id, None)
        if prop_id in self.game_props(key, obj_id):
            removed.add(prop_id)
        return self.store_edit(key, obj_id, set_values, removed, field_values)

    def game_value(self, key: str, obj_id: int, path: str):
        try:
            return field_value(self.bank(key).fields(obj_id), path)
        except (KeyError, IndexError, TypeError, ValueError):
            return None

    def set_path(self, key: str, obj_id: int, path: str, value) -> bool:
        # A field equal to the game's value leaves the edit, so reverting a field by hand reverts it.
        if self.bank(key) is None or self.bank(key).fields(obj_id) is None:
            return False
        set_values, removed, field_values = self.edit_parts(obj_id)
        if same_as_game(self.game_value(key, obj_id, path), value):
            field_values.pop(path, None)
        else:
            field_values[path] = copy.deepcopy(value)
        return self.store_edit(key, obj_id, set_values, removed, field_values)

    def drop_fields(self, obj_id: int, prefix: str) -> bool:
        # The field edits under a part of an object that is gone, like the switch values of a track no longer of the Switch type.
        edit = self.edits.get(obj_id)
        if not edit or not any(path.startswith(prefix) for path in edit["fields"]):
            return False
        set_values, removed, field_values = self.edit_parts(obj_id)
        return self.store_edit(edit["key"], obj_id, set_values, removed, {path: value for path, value in field_values.items() if not path.startswith(prefix)})

    def revert(self, obj_ids) -> bool:
        reverted = [obj_id for obj_id in obj_ids if obj_id in self.edits]
        for obj_id in reverted:
            del self.edits[obj_id]
        return bool(reverted)

    # The undo history of the page holds these edits next to the music banks: snapshot and restore are what it calls.

    def snapshot(self) -> dict:
        return copy.deepcopy(self.edits)

    def restore(self, edits: dict):
        self.edits = copy.deepcopy(edits)

    def reset_edits(self) -> bool:
        if not self.edits:
            return False
        self.edits = {}
        return True

    def draft_state(self) -> list:
        return [copy.deepcopy(edit) for edit in self.edits.values()]

    def restore_draft(self, edits: list):
        self.edits = {int(edit["id"]): dict({"set": [], "remove": [], "fields": {}}, **edit) for edit in edits or []}

    def write_patches(self) -> list:
        # One patch list per bank that holds an edited object, in the pck the library found it in.
        objects_by_key = {}
        for obj_id, edit in self.edits.items():
            patch = {name: edit[name] for name in ("type", "id", "set", "remove", "fields")}
            for key in self.banks_of(obj_id, edit["key"]):
                if key == edit["key"] or self.same_fields(edit["key"], key, obj_id, edit["fields"]):
                    objects_by_key.setdefault(key, []).append(patch)
                else:
                    logger.warning(f"[HIRC Editor] The copy of {obj_id} in {key} differs where the edit writes, so it keeps the game's values")
        return [{"pck_name": key.rpartition(":")[0], "bnk_id": bank_id_of(key), "objects": objects} for key, objects in objects_by_key.items()]

    def copies_view(self, obj_id: int, key: str) -> dict:
        keys = self.banks_of(obj_id, key)
        overridden = [bank_key for bank_key in keys if override_key(bank_key) in self.override_banks]
        return {"copy_count": len(keys), "copies": [bank_key.replace(":", " › bnk ") for bank_key in keys if bank_key != key][:8],
                "overridden_count": len(overridden), "override_pck": self.override_banks.get(override_key(key), "")}

    def started_by(self, obj_ids: list) -> list:
        # The events whose actions act on the object or on a container above it, each once.
        rows, seen = [], set()
        for node_id in obj_ids:
            for key, event_id, action_type in self.events_by_target.get(node_id, []):
                if (event_id, action_type, node_id) in seen:
                    continue
                seen.add((event_id, action_type, node_id))
                rows.append({"event_id": event_id, "action_type": action_type, "via_id": node_id, "bank": key.replace(":", " › bnk ")})
        return rows

    def edited_ids(self) -> set:
        return set(self.edits)

    def edits_owned_by(self, owner_ids) -> set:
        return {obj_id for obj_id, edit in self.edits.items() if edit.get("owner") in owner_ids}

    # The fields and tables of the Properties tab send back their target; this turns one into the edit it stands for.

    def edit_target(self, draft, target: str, value, row: int = -1, column: str = "", action: str = "set") -> bool:
        # Each object an edit changes is written once before the edit stays, and an edit that fails leaves the others as they were.
        before = self.snapshot()
        try:
            changed = self.apply_target(draft, target, value, row, column, action)
            for obj_id in set(before) | set(self.edits):
                if before.get(obj_id) != self.edits.get(obj_id):
                    self.check_writes(draft, obj_id)
        except Exception:
            self.restore(before)
            raise
        return changed

    def check_writes(self, draft, obj_id: int):
        edit = self.edits.get(obj_id)
        object_bank = self.bank(edit["key"]) if edit else None
        if object_bank is None:
            return
        fields = self.current_fields(draft, obj_id) if draft is not None and draft.key == edit["key"] else self.plain_fields(edit["key"], obj_id)
        if fields is not None:
            check_fields_fit(object_bank.type_of(obj_id), object_bank.version, fields)

    def apply_target(self, draft, target: str, value, row: int, column: str, action: str) -> bool:
        kind, key, obj_text, *rest = target.split("|")
        obj_id = int(obj_text)
        if self.bank(key) is None:
            return False
        if action == "reset":
            return self.reset_field(draft, target)
        if kind == "prop":
            prop_id = int(rest[0])
            if action == "clear" or str(value).strip() == "":
                return self.remove_prop(key, obj_id, prop_id)
            return self.set_prop(key, obj_id, prop_id, prop_typed(prop_id, parse_number(value)))
        if kind == "addprop":
            prop_id = int(parse_number(value))
            return prop_id >= 0 and self.set_prop(key, obj_id, prop_id, prop_typed(prop_id, 0.0))
        if kind == "path":
            return self.edit_path(draft, key, obj_id, rest[0], value)
        if kind in ("list", "values"):
            return self.edit_list(draft, key, obj_id, rest[0], value, row, column, action)
        if kind == "states":
            group = props_holder(self.current_fields(draft, obj_id))["states"]["state_groups"][int(rest[0])]
            state_id = group["states"][row]["state_instance_id"]
            if str(value).strip() == "":
                changed = self.remove_prop(key, state_id, int(column))
            else:
                changed = self.set_prop(key, state_id, int(column), float(parse_number(value)))
            # A state object belongs to the object whose card edits it, so that object's page counts the edit and its Revert takes it back.
            if state_id in self.edits:
                self.edits[state_id]["owner"] = obj_id
            return changed
        if kind == "fxparam":
            params = (self.plain_fields(key, obj_id) or {}).get("plugin_params") or {}
            names = [name for name, param in params.items() if isinstance(param, (int, float)) and not isinstance(param, bool)]
            name = names[row]
            return self.set_path(key, obj_id, f"plugin_params.{name}", typed_like(params[name], parse_number(value)))
        node_path = NODE_PATHS[self.bank(key).type_of(obj_id)]
        node = props_holder(self.current_fields(draft, obj_id))
        if kind == "auxid":
            aux_path = f"{node_path}.aux.aux_ids"
            aux_ids = list(node["aux"].get("aux_ids") or [0, 0, 0, 0])
            aux_ids[int(rest[0])] = int(parse_number(value))
            # An object the game gives no user aux bus has no list, which four zeros stand for.
            if not any(aux_ids) and self.game_value(key, obj_id, aux_path) is None:
                aux_ids = None
            changed = self.set_path(key, obj_id, aux_path, aux_ids)
            return self.set_path(key, obj_id, f"{node_path}.aux.bits.has_aux", 1 if aux_ids and any(aux_ids) else 0) or changed
        if kind == "fxbypass":
            bit = 1 << int(rest[0])
            bits = node["fx"].get("bypass_bits", 0)
            return self.set_path(key, obj_id, f"{node_path}.fx.bypass_bits", bits | bit if value else bits & ~bit)
        return False

    def reset_field(self, draft, target: str) -> bool:
        # One field back to the game's value, while the other edits of its object stay.
        kind, key, obj_text, *rest = target.split("|")
        obj_id = int(obj_text)
        set_values, removed, field_values = self.edit_parts(obj_id)
        if kind == "prop":
            set_values.pop(int(rest[0]), None)
            removed.discard(int(rest[0]))
            return self.store_edit(key, obj_id, set_values, removed, field_values)
        if kind == "path":
            field_values.pop(rest[0], None)
            changed = self.store_edit(key, obj_id, set_values, removed, field_values)
            if ".meter." in rest[0]:
                changed = self.settle_meter_override(draft, key, obj_id, rest[0]) or changed
            return changed
        # A user aux bus and an effect bypass are a part of a value they share with others, so only that part takes the game's value.
        node = props_holder(self.bank(key).fields(obj_id))
        if kind == "auxid":
            return self.edit_target(draft, target, (node["aux"].get("aux_ids") or [0, 0, 0, 0])[int(rest[0])])
        if kind == "fxbypass":
            return self.edit_target(draft, target, bool(node["fx"].get("bypass_bits", 0) & 1 << int(rest[0])))
        return False

    def edit_path(self, draft, key: str, obj_id: int, path: str, value) -> bool:
        fields = self.current_fields(draft, obj_id)
        current, game = field_value(fields, path), self.game_value(key, obj_id, path)
        if isinstance(value, bool) and isinstance(game, bool):
            new_value = value
        elif isinstance(value, bool):
            # A flag byte turned on takes the byte the game uses for it, 255 in GI and 1 elsewhere.
            new_value = (game if game else 1) if value else 0
        else:
            limits = next((limits for suffix, limits in METER_FIELD_RANGES.items() if path.endswith(suffix)), None)
            new_value = typed_like(current, number_in_range(value, *limits) if limits else parse_number(value))
        changed = self.set_path(key, obj_id, path, new_value)
        if ".meter." in path:
            changed = self.settle_meter_override(draft, key, obj_id, path) or changed
        return changed

    def settle_meter_override(self, draft, key: str, obj_id: int, meter_path: str) -> bool:
        # A container that follows its parent's tempo gets its own while one of its meter values differs from the game's, and follows again once none does.
        base = meter_path.rsplit(".meter.", 1)[0]
        override_path = base + ".meter_override"
        set_values, removed, field_values = self.edit_parts(obj_id)
        meter_edited = any(path.startswith(base + ".meter.") for path in field_values)
        if meter_edited and not field_value(self.current_fields(draft, obj_id), override_path):
            override_game = self.game_value(key, obj_id, override_path)
            return self.set_path(key, obj_id, override_path, override_game if override_game else 1)
        if not meter_edited and override_path in field_values:
            field_values.pop(override_path)
            return self.store_edit(key, obj_id, set_values, removed, field_values)
        return False

    def edit_list(self, draft, key: str, obj_id: int, path: str, value, row: int, column: str, action: str) -> bool:
        items = copy.deepcopy(field_value(self.current_fields(draft, obj_id), path)) or []
        if action == "remove":
            if not 0 <= row < len(items):
                return False
            del items[row]
        elif action == "add":
            items.append(new_list_item(path, items))
        else:
            if not 0 <= row < len(items):
                return False
            if isinstance(items[row], dict):
                *parents, name = column.split(".")
                holder = field_value(items[row], ".".join(parents)) if parents else items[row]
                holder[name] = typed_like(holder[name], parse_number(value))
            else:
                items[row] = typed_like(items[row], parse_number(value))
        return self.set_path(key, obj_id, path, items)

    def same_object(self, key: str, other_key: str, obj_id: int) -> bool:
        # A copy takes a patch made on another only when the game has it byte for byte the same.
        first, second = self.bank(key), self.bank(other_key)
        if first is None or second is None or obj_id not in first.spans or obj_id not in second.spans:
            return False
        _, first_start, first_end = first.spans[obj_id]
        _, second_start, second_end = second.spans[obj_id]
        return first.content[first_start:first_end] == second.content[second_start:second_end]

    def same_fields(self, key: str, other_key: str, obj_id: int, paths) -> bool:
        # A copy that differs only where a patch doesn't write, like a switch whose copy lists fewer children, takes the patch too.
        first, second = self.bank(key), self.bank(other_key)
        if first is None or second is None or first.type_of(obj_id) is None or first.type_of(obj_id) != second.type_of(obj_id):
            return False
        first_fields, second_fields = first.fields(obj_id), second.fields(obj_id)
        if first_fields is None or second_fields is None:
            return False
        try:
            return all(field_value(first_fields, path) == field_value(second_fields, path) for path in paths)
        except (KeyError, IndexError, TypeError, ValueError):
            return False

    def change_rows(self) -> list:
        kinds = {STATE_TYPE: translatable("STATE"), 0x0A: translatable("SEGMENT"), 0x0B: translatable("TRACK"), 0x0C: translatable("SWITCH"),
                 0x0D: translatable("PLAYLIST"), 0x10: translatable("EFFECT"), 0x11: translatable("EFFECT")}
        # The second line names an object the way the page's own rows do.
        short_kinds = {0x0A: "seg", 0x0B: "trk", 0x0C: "sw", 0x0D: "pl"}
        rows = []
        for obj_id, edit in self.edits.items():
            target, many = self.describe_edit(edit)
            object_bank = self.bank(edit["key"])
            game = self.game_props(edit["key"], obj_id) if object_bank else {}
            version = object_bank.version if object_bank else 135

            def label(prop_id):
                return parameter_name(version, prop_id) if edit["type"] == STATE_TYPE else prop_label(prop_id)

            lines = [localized("%1: %2 → %3", label(prop["id"]), number_text(game[prop["id"]]) if prop["id"] in game else localized("not set"),
                               number_text(prop["value"])) for prop in edit["set"]]
            lines += [localized("%1 removed (was %2)", label(prop_id), number_text(game.get(prop_id))) for prop_id in edit["remove"]]
            for path, value in edit["fields"].items():
                if path.endswith("aux.bits.has_aux"):
                    continue
                old = self.game_value(edit["key"], obj_id, path) if object_bank else None
                if path.endswith(("meter_override", "override_parent")) or "bits." in path:
                    lines.append(localized("%1: %2 → %3", path_label(path), localized("on") if old else localized("off"),
                                           localized("on") if value else localized("off")))
                elif isinstance(value, (int, float)) and isinstance(old, (int, float)):
                    lines.append(localized("%1: %2 → %3", path_label(path), number_text(old), number_text(value)))
                else:
                    lines.append(localized("%1 changed", path_label(path)))
            named = f"{short_kinds.get(edit['type'], 'id')} {obj_id}"
            sub = named if many else f"bnk {bank_id_of(edit['key'])} · {named}"
            rows.append({"kind": localized(kinds.get(edit["type"], translatable("OBJECT"))), "cls": "", "target": target, "sub": sub, "lines": lines, "rev": f"obj|{obj_id}"})
        return rows

    def describe_edit(self, edit: dict) -> tuple:
        # Where an edit goes, for Show Changes: its bank, or how many banks hold the object.
        keys = self.banks_of(edit["id"], edit["key"])
        if len(keys) > 1:
            pck_count = len({key.rpartition(":")[0] for key in keys})
            return localized("%1 banks in 1 pck", len(keys)) if pck_count == 1 else localized("%1 banks in %2 pcks", len(keys), pck_count), True
        pck_name, _, bank_id = edit["key"].rpartition(":")
        return pck_name, False
