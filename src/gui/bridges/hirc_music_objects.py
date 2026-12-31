# An edit belongs to an object id and reaches every bank that holds the object, since Wwise keeps the copy of the bank it loads first.

import copy

from src.gui.bridges.hirc_editor_model import (
    METER_RANGES,
    change_rev,
    check_fields_fit,
    clamp,
    curve_volume_db,
    round_half_up,
    number_in_range,
    number_text,
    parse_number,
    same_as_game,
    typed_curve_volume,
    bnk_label,
    split_bnk_key,
)
from src.gui.bridges.hirc_music_cards import (
    MUSIC_NODE_PATHS,
    NODE_PATHS,
    RTPC_VOLUMES,
    RTPC_VOLUMES_134,
    parameter_name,
    path_label,
    prop_label,
    prop_typed,
)
from src.system.localization import localized, translatable
from src.system.logger import get_logger
from src.wwise.hirc_codec import HircLayoutError
from src.wwise.hirc_node_props import apply_edit_to_fields, field_value, props_holder
from src.wwise.hirc_objects import (
    CURVE_SCALING_DB,
    HIRC_TYPE_MUSIC_RANSEQ,
    HIRC_TYPE_MUSIC_SEGMENT,
    HIRC_TYPE_MUSIC_SWITCH,
    HIRC_TYPE_MUSIC_TRACK,
    HIRC_TYPE_STATE,
    bnk_version,
    read_hirc_object,
)
from src.wwise.hirc_music_bnk import iter_hirc_objects, write_music_object
from src.wwise.hirc_music_pieces import PIECE_KIND, with_music_pieces
from src.wwise.hirc_switch_edits import apply_switch_edits_to_fields
from src.wwise.pck_indexer import read_pck_bytes

logger = get_logger(__name__)

WRITTEN_BY_DRAFT = (HIRC_TYPE_MUSIC_SEGMENT, HIRC_TYPE_MUSIC_TRACK, HIRC_TYPE_MUSIC_RANSEQ)
METER_FIELD_RANGES = {"meter.tempo": METER_RANGES["tempo"], "meter.time_signature_beat_count": METER_RANGES["sig_n"],
                      "meter.grid_period": METER_RANGES["grid_period"], "meter.grid_offset": METER_RANGES["grid_offset"]}
METER_FIELD_NAMES = {"grid_period": "grid_period", "grid_offset": "grid_offset", "tempo": "tempo", "sig_n": "time_signature_beat_count",
                     "sig_d": "time_signature_beat_value"}


def typed_like(game_value, value):
    # A field keeps the type the game stores it with: the writer packs an int, a float or a flag byte by it.
    if isinstance(game_value, bool):
        return bool(value)
    if isinstance(game_value, int):
        return round_half_up(float(value))
    if isinstance(game_value, float):
        return float(value)
    return value


def rescaled_points(points: list, scaling: int) -> list:
    if scaling == CURVE_SCALING_DB:
        return [dict(point, to=typed_curve_volume(clamp(point["to"], -200, 200))) for point in points]
    return [dict(point, to=curve_volume_db(point["to"])) for point in points]


class ObjectBNK:
    def __init__(self, key: str, bnk_bytes: bytes, pieces: dict = None):
        self.key = key
        self.bnk_bytes = bnk_bytes
        self.pieces = pieces or {}
        self.version = bnk_version(bnk_bytes)
        self.spans = {object_id: (object_type, data_start, data_end) for object_type, object_id, data_start, data_end in iter_hirc_objects(bnk_bytes)}
        self.parsed = {}

    def type_of(self, object_id: int):
        span = self.spans.get(object_id)
        return span[0] if span else None

    def fields(self, object_id: int):
        if object_id not in self.parsed:
            span = self.spans.get(object_id)
            try:
                self.parsed[object_id] = read_hirc_object(span[0], self.version, self.bnk_bytes, span[1], span[2]) if span else None
            except HircLayoutError as e:
                logger.warning(f"Object {object_id} of {self.key} not read: {e}")
                self.parsed[object_id] = None
        return self.parsed[object_id]


class MusicObjects:
    def __init__(self):
        self.object_bnks = {}
        self.bnk_entries = {}
        self.events_by_target = {}
        self.init_bnk_entry = None
        self.loaded_bnks = {}
        self.edits = {}
        self.draft_pieces = None

    def set_library(self, library: dict):
        self.object_bnks = library.get("object_bnks", {})
        self.bnk_entries = library.get("bnk_entries", {})
        self.init_bnk_entry = library.get("init_bnk")
        self.events_by_target = {}
        for key, event_id, action_type, target_id in library.get("event_actions", []):
            self.events_by_target.setdefault(target_id, []).append((key, event_id, action_type))
        self.loaded_bnks = {}

    def object_bnk(self, key: str):
        # A bank holds the draft's new pieces of music as the Apply writes them, so their Properties show and take edits like the game's objects.
        pieces = self.draft_pieces(key) if self.draft_pieces else {}
        cached = self.loaded_bnks.get(key)
        if cached is not None and cached.pieces == pieces:
            return cached
        entry = self.bnk_entries.get(key)
        if entry is None:
            return None
        bnk_bytes = read_pck_bytes(entry["pck_path"], entry["offset"], entry["size"])
        if pieces:
            bnk_bytes, _ = with_music_pieces(bnk_bytes, [{"kind": PIECE_KIND, "id": playlist_id, "fields": fields} for playlist_id, fields in pieces.items()])
        self.loaded_bnks[key] = ObjectBNK(key, bnk_bytes, copy.deepcopy(pieces))
        return self.loaded_bnks[key]

    def init_bnk(self):
        # The buses sit in the Init bank, which holds no music, so the library keeps where it is apart.
        entry = self.init_bnk_entry
        if entry is None:
            return None
        if "init" not in self.loaded_bnks:
            self.loaded_bnks["init"] = ObjectBNK("init", read_pck_bytes(entry["pck_path"], entry["offset"], entry["size"]))
        return self.loaded_bnks["init"]

    def bnks_of(self, object_id: int, key: str) -> list:
        return self.object_bnks.get(object_id) or [key]

    def current_fields(self, bnk, object_id: int):
        # The draft's own edits first: segments, tracks and playlists as its music bank writer writes them, a switch with its paths and rules.
        object_bnk = self.object_bnk(bnk.key)
        object_type = object_bnk.type_of(object_id) if object_bnk else None
        game_fields = object_bnk.fields(object_id) if object_bnk else None
        if game_fields is None:
            return None
        try:
            if object_type in WRITTEN_BY_DRAFT and object_id in bnk.layouts:
                body = write_music_object(bnk.cur, bnk.layouts, object_type, object_id)
                fields = read_hirc_object(object_type, object_bnk.version, body)
            else:
                fields = copy.deepcopy(game_fields)
                page_edit = bnk.switch_page_edits().get(object_id)
                if page_edit:
                    apply_switch_edits_to_fields(fields, [page_edit])
        except (HircLayoutError, ValueError, KeyError) as e:
            logger.warning(f"Object {object_id} of {bnk.key} shown as the game has it: {e}")
            fields = copy.deepcopy(game_fields)
        edit = self.edits.get(object_id)
        if fields is not None and edit:
            apply_edit_to_fields(fields, edit)
        return fields

    def plain_fields(self, key: str, object_id: int):
        object_bnk = self.object_bnk(key)
        game_fields = object_bnk.fields(object_id) if object_bnk else None
        if game_fields is None:
            return None
        fields = copy.deepcopy(game_fields)
        if object_id in self.edits:
            apply_edit_to_fields(fields, self.edits[object_id])
        return fields

    def inherited_meter(self, key: str, object_id: int):
        # The tempo of the nearest container above that has its own, or of the top one when none has.
        meter = None
        object_bnk = self.object_bnk(key)
        fields = object_bnk.fields(object_id) if object_bnk else None
        while fields:
            container_id = props_holder(fields)["direct_parent_id"]
            fields = self.plain_fields(key, container_id) if container_id in self.edits else object_bnk.fields(container_id)
            if not fields or object_bnk.type_of(container_id) not in MUSIC_NODE_PATHS:
                break
            music_node = field_value(fields, MUSIC_NODE_PATHS[object_bnk.type_of(container_id)])
            meter = {name: music_node["meter"][field] for name, field in METER_FIELD_NAMES.items()}
            if music_node["meter_override"]:
                break
        return meter

    def edit_parts(self, object_id: int):
        edit = self.edits.get(object_id) or {}
        return {prop["id"]: prop["value"] for prop in edit.get("set", [])}, set(edit.get("remove", [])), dict(edit.get("fields", {}))

    def store_edit(self, key: str, object_id: int, set_values: dict, removed: set, field_values: dict) -> bool:
        before = self.edits.get(object_id)
        after = None
        if set_values or removed or field_values:
            after = {"type": self.object_bnk(key).type_of(object_id), "id": object_id, "key": before["key"] if before else key,
                     "set": [{"id": prop_id, "value": value} for prop_id, value in sorted(set_values.items())], "remove": sorted(removed),
                     "fields": dict(sorted(field_values.items()))}
            if before and "owner" in before:
                after["owner"] = before["owner"]
        if after == before:
            return False
        if after is None:
            del self.edits[object_id]
        else:
            self.edits[object_id] = after
        return True

    def game_props(self, key: str, object_id: int) -> dict:
        holder = props_holder(self.object_bnk(key).fields(object_id))
        return {prop["id"]: prop["value"] for prop in holder["props"]} if holder else {}

    def set_prop(self, key: str, object_id: int, prop_id: int, value) -> bool:
        if props_holder(self.object_bnk(key).fields(object_id)) is None:
            return False
        set_values, removed, field_values = self.edit_parts(object_id)
        removed.discard(prop_id)
        if same_as_game(self.game_props(key, object_id).get(prop_id), value):
            set_values.pop(prop_id, None)
        else:
            set_values[prop_id] = value
        return self.store_edit(key, object_id, set_values, removed, field_values)

    def remove_prop(self, key: str, object_id: int, prop_id: int) -> bool:
        if props_holder(self.object_bnk(key).fields(object_id)) is None:
            return False
        set_values, removed, field_values = self.edit_parts(object_id)
        set_values.pop(prop_id, None)
        if prop_id in self.game_props(key, object_id):
            removed.add(prop_id)
        return self.store_edit(key, object_id, set_values, removed, field_values)

    def game_value(self, key: str, object_id: int, path: str):
        try:
            return field_value(self.object_bnk(key).fields(object_id), path)
        except (KeyError, IndexError, TypeError, ValueError):
            return None

    def set_path(self, key: str, object_id: int, path: str, value) -> bool:
        # A field equal to the game's value leaves the edit, so reverting a field by hand reverts it.
        if self.object_bnk(key) is None or self.object_bnk(key).fields(object_id) is None:
            return False
        set_values, removed, field_values = self.edit_parts(object_id)
        if same_as_game(self.game_value(key, object_id, path), value):
            field_values.pop(path, None)
        else:
            field_values[path] = copy.deepcopy(value)
        return self.store_edit(key, object_id, set_values, removed, field_values)

    def drop_fields(self, object_id: int, prefixes: tuple) -> bool:
        edit = self.edits.get(object_id)
        if not edit or not any(path.startswith(prefixes) for path in edit["fields"]):
            return False
        set_values, removed, field_values = self.edit_parts(object_id)
        return self.store_edit(edit["key"], object_id, set_values, removed, {path: value for path, value in field_values.items() if not path.startswith(prefixes)})

    def follow_renamed(self, renamed_group_ids: dict, renamed_states_by_group: dict):
        # The Properties of a Switch track name by id the group of the draft that picks its subtrack, and its states.
        for edit in self.edits.values():
            fields = edit["fields"]
            group_id = fields.get("switch_params.group_id")
            if group_id in renamed_group_ids:
                fields["switch_params.group_id"] = renamed_group_ids[group_id]
            renamed_states = renamed_states_by_group.get(group_id, {})
            default_state_id = fields.get("switch_params.default_switch")
            if default_state_id in renamed_states:
                fields["switch_params.default_switch"] = renamed_states[default_state_id]
            if "switch_params.switch_associations" in fields:
                state_ids = fields["switch_params.switch_associations"]
                fields["switch_params.switch_associations"] = [renamed_states.get(state_id, state_id) for state_id in state_ids]

    def revert(self, object_ids) -> bool:
        reverted = [object_id for object_id in object_ids if object_id in self.edits]
        for object_id in reverted:
            del self.edits[object_id]
        return bool(reverted)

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

    def restore_draft(self, edits: list) -> int:
        # A game update can move a bank to another pck, so an edit whose bank is gone follows the music bank of the same id; returns how many did.
        self.edits = {}
        moved = 0
        for edit in edits or []:
            object_id = int(edit["id"])
            self.edits[object_id] = {"set": [], "remove": [], "fields": {}}
            self.edits[object_id].update(edit)
            if edit["key"] in self.bnk_entries:
                continue
            _, bnk_id = split_bnk_key(edit["key"])
            moved_key = next((key for key, entry in self.bnk_entries.items() if entry["bnk"] == bnk_id), None)
            if moved_key is not None:
                self.edits[object_id]["key"] = moved_key
                moved += 1
        return moved

    def patches(self) -> list:
        # Each names the bank it was made in, then the others that take it.
        patches = []
        for object_id, edit in self.edits.items():
            keys = [edit["key"]]
            for key in self.bnks_of(object_id, edit["key"]):
                if key == edit["key"]:
                    continue
                if self.same_fields(edit["key"], key, object_id, edit["fields"]):
                    keys.append(key)
                else:
                    logger.warning(f"The copy of {object_id} in {key} differs where the edit writes, so it keeps the game's values")
            patch = {name: value for name, value in edit.items() if name != "key"}
            bnks = [split_bnk_key(key) for key in keys]
            patches.append(dict(patch, kind="props", bnks=bnks))
        return patches

    def copies_view(self, object_id: int, key: str) -> dict:
        keys = self.bnks_of(object_id, key)
        return {"copy_count": len(keys), "copies": [bnk_label(bnk_key) for bnk_key in keys if bnk_key != key][:8]}

    def started_by(self, object_ids: list) -> list:
        rows, seen = [], set()
        for node_id in object_ids:
            for key, event_id, action_type in self.events_by_target.get(node_id, []):
                if (event_id, action_type, node_id) in seen:
                    continue
                seen.add((event_id, action_type, node_id))
                rows.append({"event_id": event_id, "action_type": action_type, "via_id": node_id, "bnk_label": bnk_label(key)})
        return rows

    def edited_ids(self) -> set:
        return set(self.edits)

    def edits_owned_by(self, owner_ids) -> set:
        return {object_id for object_id, edit in self.edits.items() if edit.get("owner") in owner_ids}

    def edit_target(self, bnk, target: str, value, row: int = -1, column: str = "", action: str = "set") -> bool:
        # Each object an edit changes is written once before the edit stays, and an edit that fails leaves the others as they were.
        before = self.snapshot()
        try:
            changed = self.apply_target(bnk, target, value, row, column, action)
            for object_id in set(before) | set(self.edits):
                edit = self.edits.get(object_id)
                if before.get(object_id) == edit:
                    continue
                object_bnk = self.object_bnk(edit["key"]) if edit else None
                if object_bnk is None:
                    continue
                if bnk is not None and bnk.key == edit["key"]:
                    fields = self.current_fields(bnk, object_id)
                else:
                    fields = self.plain_fields(edit["key"], object_id)
                if fields is not None:
                    check_fields_fit(object_bnk.type_of(object_id), object_bnk.version, fields)
        except Exception:
            self.restore(before)
            raise
        return changed

    def apply_target(self, bnk, target: str, value, row: int, column: str, action: str) -> bool:
        kind, key, object_text, *rest = target.split("|")
        object_id = int(object_text)
        if self.object_bnk(key) is None:
            return False
        if action == "reset":
            return self.reset_field(bnk, target)
        if kind == "prop":
            prop_id = int(rest[0])
            if action == "clear" or str(value).strip() == "":
                return self.remove_prop(key, object_id, prop_id)
            return self.set_prop(key, object_id, prop_id, prop_typed(prop_id, parse_number(value)))
        if kind == "addprop":
            prop_id = int(parse_number(value))
            return prop_id >= 0 and self.set_prop(key, object_id, prop_id, prop_typed(prop_id, 0.0))
        if kind == "path":
            return self.edit_path(bnk, key, object_id, rest[0], value)
        if kind == "volumelist" and column == "to":
            value = typed_curve_volume(value)
        if kind in ("list", "values", "volumelist"):
            return self.edit_list(bnk, key, object_id, rest[0], value, row, column, action)
        if kind == "states":
            group = props_holder(self.current_fields(bnk, object_id))["states"]["state_groups"][int(rest[0])]
            state_id = group["states"][row]["state_instance_id"]
            if str(value).strip() == "":
                changed = self.remove_prop(key, state_id, int(column))
            else:
                changed = self.set_prop(key, state_id, int(column), float(parse_number(value)))
            # A state object belongs to the object whose card edits it, so that object's page counts the edit and its Revert takes it back.
            if state_id in self.edits:
                self.edits[state_id]["owner"] = object_id
            return changed
        if kind == "fxparam":
            params = (self.plain_fields(key, object_id) or {}).get("plugin_params") or {}
            names = [name for name, param in params.items() if isinstance(param, (int, float)) and not isinstance(param, bool)]
            name = names[row]
            return self.set_path(key, object_id, f"plugin_params.{name}", typed_like(params[name], parse_number(value)))
        node_path = NODE_PATHS[self.object_bnk(key).type_of(object_id)]
        node = props_holder(self.current_fields(bnk, object_id))
        if kind == "auxid":
            aux_path = f"{node_path}.aux.aux_ids"
            aux_ids = list(node["aux"].get("aux_ids") or [0, 0, 0, 0])
            aux_ids[int(rest[0])] = int(parse_number(value))
            # An object the game gives no user aux bus has no list, which four zeros stand for.
            if not any(aux_ids) and self.game_value(key, object_id, aux_path) is None:
                aux_ids = None
            changed = self.set_path(key, object_id, aux_path, aux_ids)
            return self.set_path(key, object_id, f"{node_path}.aux.bits.has_aux", 1 if aux_ids and any(aux_ids) else 0) or changed
        if kind == "fxbypass":
            bit = 1 << int(rest[0])
            bits = node["fx"].get("bypass_bits", 0)
            return self.set_path(key, object_id, f"{node_path}.fx.bypass_bits", bits | bit if value else bits & ~bit)
        return False

    def reset_field(self, bnk, target: str) -> bool:
        kind, key, object_text, *rest = target.split("|")
        object_id = int(object_text)
        set_values, removed, field_values = self.edit_parts(object_id)
        if kind == "prop":
            set_values.pop(int(rest[0]), None)
            removed.discard(int(rest[0]))
            return self.store_edit(key, object_id, set_values, removed, field_values)
        if kind == "path":
            field_values.pop(rest[0], None)
            changed = self.store_edit(key, object_id, set_values, removed, field_values)
            if ".meter." in rest[0]:
                changed = self.settle_meter_override(bnk, key, object_id, rest[0]) or changed
            if rest[0].endswith(".param_id"):
                changed = self.settle_curve_scaling(bnk, key, object_id, rest[0]) or changed
            return changed
        # A user aux bus and an effect bypass are a part of a value they share with others, so only that part takes the game's value.
        node = props_holder(self.object_bnk(key).fields(object_id))
        if kind == "auxid":
            return self.edit_target(bnk, target, (node["aux"].get("aux_ids") or [0, 0, 0, 0])[int(rest[0])])
        if kind == "fxbypass":
            return self.edit_target(bnk, target, bool(node["fx"].get("bypass_bits", 0) & 1 << int(rest[0])))
        return False

    def edit_path(self, bnk, key: str, object_id: int, path: str, value) -> bool:
        fields = self.current_fields(bnk, object_id)
        current, game = field_value(fields, path), self.game_value(key, object_id, path)
        if isinstance(value, bool) and isinstance(game, bool):
            new_value = value
        elif isinstance(value, bool):
            # A flag byte turned on takes the byte the game uses for it, 255 in GI and 1 elsewhere.
            new_value = (game or 1) if value else 0
        else:
            limits = next((limits for suffix, limits in METER_FIELD_RANGES.items() if path.endswith(suffix)), None)
            new_value = typed_like(current, number_in_range(value, *limits) if limits else parse_number(value))
        changed = self.set_path(key, object_id, path, new_value)
        if ".meter." in path:
            changed = self.settle_meter_override(bnk, key, object_id, path) or changed
        if path.endswith(".param_id"):
            changed = self.settle_curve_scaling(bnk, key, object_id, path) or changed
        return changed

    def settle_meter_override(self, bnk, key: str, object_id: int, meter_path: str) -> bool:
        # A container that follows its parent's tempo gets its own while one of its meter values differs from the game's, and follows again once none does.
        base = meter_path.rsplit(".meter.", 1)[0]
        override_path = base + ".meter_override"
        set_values, removed, field_values = self.edit_parts(object_id)
        meter_edited = any(path.startswith(base + ".meter.") for path in field_values)
        if meter_edited and not field_value(self.current_fields(bnk, object_id), override_path):
            override_game = self.game_value(key, object_id, override_path)
            return self.set_path(key, object_id, override_path, override_game if override_game else 1)
        if not meter_edited and override_path in field_values:
            field_values.pop(override_path)
            return self.store_edit(key, object_id, set_values, removed, field_values)
        return False

    def settle_curve_scaling(self, bnk, key: str, object_id: int, param_path: str) -> bool:
        # Wwise keeps the curve of a volume in a scale of its own, so the scaling follows what the curve drives and the points keep the values they show.
        rtpc_path = param_path.removesuffix(".param_id")
        rtpc, game = field_value(self.current_fields(bnk, object_id), rtpc_path), self.game_value(key, object_id, rtpc_path)
        volumes = RTPC_VOLUMES_134 if self.object_bnk(key).version <= 134 else RTPC_VOLUMES
        if rtpc["param_id"] == game["param_id"]:
            scaling = game["scaling"]
        else:
            scaling = CURVE_SCALING_DB if rtpc["param_id"] in volumes else 0
        if scaling == rtpc["scaling"]:
            return False
        points = rescaled_points(rtpc["points"], scaling)
        # The page shows a volume rounded, so points no one edited go back to the game's own.
        if scaling == game["scaling"] and rtpc["points"] == rescaled_points(game["points"], rtpc["scaling"]):
            points = game["points"]
        self.set_path(key, object_id, f"{rtpc_path}.scaling", scaling)
        return self.set_path(key, object_id, f"{rtpc_path}.points", points)

    def edit_list(self, bnk, key: str, object_id: int, path: str, value, row: int, column: str, action: str) -> bool:
        items = copy.deepcopy(field_value(self.current_fields(bnk, object_id), path)) or []
        if action == "remove":
            if not 0 <= row < len(items):
                return False
            del items[row]
        elif action == "add":
            # A new row copies the last one, so it starts with values the game already uses; a point goes one unit further along.
            if items:
                item = copy.deepcopy(items[-1])
                if isinstance(item, dict) and "from" in item:
                    item["from"] = float(item["from"]) + 1.0
            elif path.endswith("stingers"):
                item = {"trigger_id": 0, "segment_id": 0, "sync_play_at": 0, "cue_filter_hash": 0, "dont_repeat_time": 0, "segment_look_ahead_count": 0}
            elif path.endswith("points"):
                item = {"from": 0.0, "to": 0.0, "interpolation": 4}
            else:
                item = 0
            items.append(item)
        else:
            if not 0 <= row < len(items):
                return False
            if isinstance(items[row], dict):
                parents = column.split(".")
                name = parents.pop()
                holder = field_value(items[row], ".".join(parents)) if parents else items[row]
                holder[name] = typed_like(holder[name], parse_number(value))
            else:
                items[row] = typed_like(items[row], parse_number(value))
        return self.set_path(key, object_id, path, items)

    def same_object(self, key: str, other_key: str, object_id: int) -> bool:
        # A copy takes a patch made on another only when the game has it byte for byte the same.
        first, second = self.object_bnk(key), self.object_bnk(other_key)
        if first is None or second is None or object_id not in first.spans or object_id not in second.spans:
            return False
        _, first_start, first_end = first.spans[object_id]
        _, second_start, second_end = second.spans[object_id]
        return first.bnk_bytes[first_start:first_end] == second.bnk_bytes[second_start:second_end]

    def same_fields(self, key: str, other_key: str, object_id: int, paths) -> bool:
        # A copy that differs only where a patch doesn't write, like a switch whose copy lists fewer children, takes the patch too.
        first, second = self.object_bnk(key), self.object_bnk(other_key)
        if first is None or second is None or first.type_of(object_id) is None or first.type_of(object_id) != second.type_of(object_id):
            return False
        if first.fields(object_id) is None or second.fields(object_id) is None:
            return False
        return all(self.game_value(key, object_id, path) == self.game_value(other_key, object_id, path) for path in paths)

    def change_rows(self) -> list:
        kinds = {HIRC_TYPE_STATE: translatable("STATE"), HIRC_TYPE_MUSIC_SEGMENT: translatable("SEGMENT"), HIRC_TYPE_MUSIC_TRACK: translatable("TRACK"),
                 HIRC_TYPE_MUSIC_SWITCH: translatable("SWITCH"), HIRC_TYPE_MUSIC_RANSEQ: translatable("PLAYLIST"), 0x10: translatable("EFFECT"),
                 0x11: translatable("EFFECT")}
        # The second line names an object the way the page's own rows do.
        short_kinds = {HIRC_TYPE_MUSIC_SEGMENT: "seg", HIRC_TYPE_MUSIC_TRACK: "trk", HIRC_TYPE_MUSIC_SWITCH: "sw", HIRC_TYPE_MUSIC_RANSEQ: "pl"}
        rows = []
        for object_id, edit in self.edits.items():
            keys = self.bnks_of(edit["id"], edit["key"])
            many = len(keys) > 1
            if many:
                pck_count = len({split_bnk_key(key)[0] for key in keys})
                if pck_count == 1:
                    target = localized("%1 banks in 1 pck", len(keys))
                else:
                    target = localized("%1 banks in %2 pcks", len(keys), pck_count)
            else:
                target, _ = split_bnk_key(edit["key"])
            object_bnk = self.object_bnk(edit["key"])
            game = self.game_props(edit["key"], object_id) if object_bnk else {}
            version = object_bnk.version if object_bnk else 135

            def label(prop_id):
                return parameter_name(version, prop_id) if edit["type"] == HIRC_TYPE_STATE else prop_label(prop_id)

            lines = [localized("%1: %2 → %3", label(prop["id"]), number_text(game[prop["id"]]) if prop["id"] in game else localized("not set"),
                               number_text(prop["value"])) for prop in edit["set"]]
            lines += [localized("%1 removed (was %2)", label(prop_id), number_text(game.get(prop_id))) for prop_id in edit["remove"]]
            for path, value in edit["fields"].items():
                if path.endswith(("aux.bits.has_aux", ".scaling")):
                    continue
                old = self.game_value(edit["key"], object_id, path) if object_bnk else None
                if path.endswith(("meter_override", "override_parent")) or "bits." in path:
                    lines.append(localized("%1: %2 → %3", path_label(path), localized("on") if old else localized("off"),
                                           localized("on") if value else localized("off")))
                elif isinstance(value, (int, float)) and isinstance(old, (int, float)):
                    lines.append(localized("%1: %2 → %3", path_label(path), number_text(old), number_text(value)))
                else:
                    lines.append(localized("%1 changed", path_label(path)))
            named = f"{short_kinds.get(edit['type'], 'id')} {object_id}"
            _, bnk_id = split_bnk_key(edit["key"])
            sub = named if many else f"bnk {bnk_id} · {named}"
            rows.append({"kind": localized(kinds.get(edit["type"], translatable("OBJECT"))), "cls": "", "target": target, "sub": sub, "lines": lines, "rev": change_rev("", "obj", object_id)})
        return rows
