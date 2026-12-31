# The conflicts of the enabled mods over the game's music, and what is left of each mod once its cards are settled.
# The groups, paths and transition rules of a switch merge; a playlist with everything under it, the Properties of a switch, a shared effect and a trigger go whole to one mod.

import json
from itertools import combinations
from pathlib import Path

from src.games.game_registry import DEFAULT_GAME_ID, detect_game_id_from_path, get_game
from src.mods.patch_target_resolver import whole_override_bnks
from src.mods.persistent_originals import locate_source_pck
from src.wwise.hirc_codec import HircLayoutError
from src.wwise.hirc_music_bnk import MUSIC_OBJECT_TYPES, PATCH_FIELDS, fnv1_hash, iter_hirc_objects, parse_music_bnk
from src.wwise.hirc_node_props import props_holder
from src.wwise.hirc_objects import (
    HIRC_TYPE_FX_SHARE_SET,
    HIRC_TYPE_MUSIC_RANSEQ,
    HIRC_TYPE_MUSIC_SEGMENT,
    HIRC_TYPE_MUSIC_SWITCH,
    HIRC_TYPE_MUSIC_TRACK,
    bnk_version,
    read_hirc_object,
)
from src.wwise.hirc_switch_edits import read_path_keys, read_rule_key, rules_share_a_change, used_group_ids
from src.wwise.pck_indexer import PCKIndexer

CARD_KIND_BY_TYPE = {
    HIRC_TYPE_MUSIC_RANSEQ: "playlist",
    HIRC_TYPE_MUSIC_SEGMENT: "segment",
    HIRC_TYPE_MUSIC_TRACK: "track",
    HIRC_TYPE_MUSIC_SWITCH: "switch",
    HIRC_TYPE_FX_SHARE_SET: "effect",
}


def preference_ranking(preference) -> list:
    # Older builds saved the winner alone.
    if isinstance(preference, str):
        return [preference]
    return preference or []


def ranked_by_preference(ranking: list, preference) -> list:
    saved = [name for name in preference_ranking(preference) if name in ranking]
    return saved + [name for name in ranking if name not in saved]


class _Card:
    # A playlist, a switch, a shared effect or a trigger that some mod changes, with what each mod changes in it and the mods that conflict on it.

    def __init__(self, kind: str, preference_key: str, target: dict):
        self.kind = kind
        self.preference_key = preference_key
        self.target = target
        self.patches_by_mod = {}
        self.switch_patches = []
        self.mod_names = set()
        self.reasons = []
        self.contested_paths = set()
        self.contested_rules = set()

    def add_patch(self, mod_name: str, patch: dict, patches: list):
        # patches is the list of the mod that holds the patch, which drop_patches takes it out of.
        self.patches_by_mod.setdefault(mod_name, []).append((patch, patches))

    def drop_patches(self, mod_name: str):
        for patch, patches in self.patches_by_mod.pop(mod_name, []):
            patches.remove(patch)

    def add_reason(self, reason: str, mod_names):
        self.mod_names.update(mod_names)
        if reason not in self.reasons:
            self.reasons.append(reason)


def _shared_bnks(mods_patches: list) -> list:
    # The banks two or more mods change music in, the only ones worth reading.
    mods_by_bnk = {}
    for mod_name, patches in mods_patches:
        for patch in patches:
            if patch["kind"] not in PATCH_FIELDS and patch["kind"] != "props":
                continue
            # A shared effect has a card of its own, and GI holds one in more than a hundred banks.
            if patch.get("type") == HIRC_TYPE_FX_SHARE_SET:
                continue
            for pck_name, bnk_id in patch["bnks"]:
                mods_by_bnk.setdefault((pck_name, bnk_id), set()).add(mod_name)
    return [bnk for bnk, mod_names in mods_by_bnk.items() if len(mod_names) > 1]


def _read_bnk(streaming_root, pck_name: str, bnk_id: int):
    pck_path = locate_source_pck(Path(streaming_root), pck_name)
    if pck_path is None:
        return None
    indexer = PCKIndexer(str(pck_path))
    bnk_ids = [bnk["id"] for bnk in indexer.build_index()["bnks"]]
    if bnk_id not in bnk_ids:
        return None
    return indexer.extract_single_file(bnk_id, "bnk")


def _own_part_ids(node: dict) -> list:
    # The objects that hold the values a music object takes in each state, and the effects of its own.
    part_ids = []
    for group in node["states"]["state_groups"]:
        for state in group["states"]:
            part_ids.append(state["state_instance_id"])
    for slot in node["fx"]["slots"]:
        if not slot["is_share_set"]:
            part_ids.append(slot["fx_id"])
    return part_ids


def _add_part_owners(owner_by_id: dict, bnk_bytes: bytes):
    version = bnk_version(bnk_bytes)
    for object_type, object_id, data_start, data_end in iter_hirc_objects(bnk_bytes):
        if object_type not in MUSIC_OBJECT_TYPES:
            continue
        try:
            fields = read_hirc_object(object_type, version, bnk_bytes, data_start, data_end)
        except HircLayoutError:
            # After a game update to a newer Wwise the playlists still read, so they still have their cards.
            continue
        # What no playlist or segment holds, as a switch, goes with itself.
        owner = (CARD_KIND_BY_TYPE[object_type], object_id)
        if object_id in owner_by_id:
            owner = owner_by_id[object_id]
        for part_id in _own_part_ids(props_holder(fields)):
            owner_by_id[part_id] = owner


def _music_owners(bnk_bytes: bytes) -> dict:
    # What each music object of a bank goes with: its playlist, or its segment when no playlist holds it.
    model, layouts = parse_music_bnk(bnk_bytes)
    owner_by_id = {}
    for playlist_id in model["playlists"]:
        owner_by_id[playlist_id] = ("playlist", playlist_id)
        for segment_id in layouts[playlist_id]["children"]:
            owner_by_id[segment_id] = ("playlist", playlist_id)
    for segment_id, segment in model["segments"].items():
        if segment_id not in owner_by_id:
            owner_by_id[segment_id] = ("segment", segment_id)
        for track_id in segment["tracks"]:
            owner_by_id[track_id] = owner_by_id[segment_id]
    _add_part_owners(owner_by_id, bnk_bytes)
    return owner_by_id


def _read_owners(mods_patches: list, streaming_root, persistent_root) -> dict:
    # An object goes with the same playlist in every bank that holds it.
    shared_bnks = _shared_bnks(mods_patches)
    game = get_game(detect_game_id_from_path(streaming_root, default=DEFAULT_GAME_ID))
    override_bnks, _ = whole_override_bnks(shared_bnks, Path(persistent_root), game)
    owner_by_id = {}
    for pck_name, bnk_id in shared_bnks:
        bnk_bytes = _read_bnk(streaming_root, pck_name, bnk_id)
        if bnk_bytes is not None:
            owner_by_id.update(_music_owners(bnk_bytes))
        # The game plays the copy a Patch.pck or Hotfix.pck holds, and the newest music is only there.
        override_bnk = override_bnks.get(pck_name, {}).get(bnk_id)
        if override_bnk is not None:
            owner_by_id.update(_music_owners(override_bnk["full_bnk_bytes"]))
    return owner_by_id


def _card_of(cards: dict, kind: str, key: str, target: dict) -> _Card:
    if key not in cards:
        cards[key] = _Card(kind, key, target)
    return cards[key]


def _object_card(cards: dict, patch: dict, kind: str, object_id: int) -> _Card:
    # One card for all the banks that hold the object, since the game keeps the copy it loads first.
    key = f"{kind}:{object_id}"
    card = _card_of(cards, kind, key, {"object_id": object_id, "pcks": []})
    for pck_name, _ in patch["bnks"]:
        if pck_name not in card.target["pcks"]:
            card.target["pcks"].append(pck_name)
    return card


def _add_patches(cards: dict, mod_name: str, patches: list, owner_by_id: dict):
    for patch in patches:
        kind, object_id = patch["kind"], patch["id"]
        if kind == "switch":
            card = _object_card(cards, patch, kind, object_id)
            card.switch_patches.append((mod_name, patch))
            continue
        if kind == "trigger":
            group_id = patch["group_id"]
            card = _card_of(cards, kind, f"trigger:{object_id}|{group_id}", {"event_id": object_id, "group_id": group_id})
            card.add_patch(mod_name, patch, patches)
            continue
        if kind == "props":
            kind = CARD_KIND_BY_TYPE.get(patch["type"])
        if object_id in owner_by_id:
            kind, object_id = owner_by_id[object_id]
        # A new piece of music and a state group have ids of their own, and a state of a bank the game lacks goes nowhere.
        if kind not in CARD_KIND_BY_TYPE.values():
            continue
        card = _object_card(cards, patch, kind, object_id)
        card.add_patch(mod_name, patch, patches)


def _changed_paths(edit: dict) -> dict:
    # Each path an edit changes, None for one it takes out.
    path_by_keys = {}
    for keys in edit.get("remove_paths", []):
        path_by_keys[read_path_keys(keys)] = None
    for path in edit.get("set_paths", []):
        path_by_keys[read_path_keys(path["keys"])] = path
    return path_by_keys


def _changed_rules(edit: dict) -> dict:
    # Each game rule an edit changes, None for one it takes out.
    rule_by_key = {}
    for key in edit.get("remove_rules", []):
        rule_by_key[read_rule_key(key)] = None
    for change in edit.get("set_rules", []):
        rule_by_key[read_rule_key(change["key"])] = change["rule"]
    return rule_by_key


def _changed_apart(first: dict, second: dict) -> set:
    return {key for key in first if key in second and first[key] != second[key]}


def _add_groups_at_one_place(first: dict, second: dict) -> bool:
    first_added, second_added = first.get("add_groups", []), second.get("add_groups", [])
    first_ids = [added["group_id"] for added in first_added]
    second_ids = [added["group_id"] for added in second_added]
    # A group both add is one group, so only the groups of one of them count.
    first_places = [added["before"] for added in first_added if added["group_id"] not in second_ids]
    second_places = [added["before"] for added in second_added if added["group_id"] not in first_ids]
    return any(place in second_places for place in first_places)


def _takes_out_a_used_group(edit: dict, other: dict) -> bool:
    used = used_group_ids(other)
    return any(group_id in used for group_id in edit.get("remove_groups", []))


def _orders_differ(first: dict, second: dict, name: str) -> bool:
    first_order, second_order = first.get(name, []), second.get(name, [])
    first_common = [key for key in first_order if key in second_order]
    second_common = [key for key in second_order if key in first_order]
    return first_common != second_common


def _add_rules_for_one_change(first: dict, second: dict) -> bool:
    for added in first.get("add_rules", []):
        for other in second.get("add_rules", []):
            if added["rule"] != other["rule"] and rules_share_a_change(added["rule"], other["rule"]):
                return True
    return False


def _compare_switch_edits(card: _Card):
    for (first_mod, first_patch), (second_mod, second_patch) in combinations(card.switch_patches, 2):
        if first_mod == second_mod:
            continue
        both = (first_mod, second_mod)
        first, second = first_patch["fields"], second_patch["fields"]
        paths = _changed_apart(_changed_paths(first), _changed_paths(second))
        rules = _changed_apart(_changed_rules(first), _changed_rules(second))
        card.contested_paths |= paths
        card.contested_rules |= rules
        if paths:
            card.add_reason("paths", both)
        if _add_groups_at_one_place(first, second):
            card.add_reason("same_place", both)
        if _orders_differ(first, second, "group_order"):
            card.add_reason("group_order", both)
        if _takes_out_a_used_group(first, second) or _takes_out_a_used_group(second, first):
            card.add_reason("removed_group", both)
        if rules:
            card.add_reason("transitions", both)
        if _orders_differ(first, second, "rule_order"):
            card.add_reason("rule_order", both)
        if _add_rules_for_one_change(first, second):
            card.add_reason("same_change", both)


def _compare_patches(card: _Card):
    contents = []
    for patches in card.patches_by_mod.values():
        content = set()
        for patch, _ in patches:
            # Where a change goes and who made it are no difference.
            change = {name: value for name, value in patch.items() if name not in ("bnks", "mod_uuid", "next_to", "owner")}
            content.add(json.dumps(change, sort_keys=True))
        if content not in contents:
            contents.append(content)
    if len(contents) > 1:
        # What goes whole is its own reason: for a switch, its Properties.
        card.add_reason(card.kind, card.patches_by_mod)


def _cards(mods_patches: list, streaming_root, persistent_root) -> list:
    owner_by_id = _read_owners(mods_patches, streaming_root, persistent_root)
    cards = {}
    for mod_name, patches in mods_patches:
        _add_patches(cards, mod_name, patches, owner_by_id)
    for card in cards.values():
        _compare_switch_edits(card)
        _compare_patches(card)
    return list(cards.values())


def _ranking_by_load_order(card: _Card, mods_patches: list) -> list:
    # The last loaded comes first, as the Apply picks without a saved choice.
    ranking = []
    for mod_name, _ in reversed(mods_patches):
        if mod_name in card.mod_names and mod_name not in ranking:
            ranking.append(mod_name)
    return ranking


def hirc_conflicts(mods_patches: list, streaming_root, persistent_root) -> list:
    # mods_patches holds the name and the HIRC patches of each enabled mod, in load order.
    conflicts = []
    for card in _cards(mods_patches, streaming_root, persistent_root):
        if len(card.mod_names) < 2:
            continue
        ranking = _ranking_by_load_order(card, mods_patches)
        conflict = dict(card.target, kind=card.kind, reasons=card.reasons, ranking=ranking, preference_key=card.preference_key)
        conflict["path_count"] = len(card.contested_paths)
        conflict["rule_count"] = len(card.contested_rules)
        conflicts.append(conflict)
    return conflicts


def _settle(card: _Card, ranking: list):
    # What goes whole stays with the first mod of the ranking that changes it, and the others lose it.
    holders = [mod_name for mod_name in ranking if mod_name in card.patches_by_mod]
    for mod_name in holders[1:]:
        card.drop_patches(mod_name)


def _switch_patches_by_priority(card: _Card, ranking: list) -> list:
    # The first mod's edit goes on last, so it wins; a mod out of the ranking meets none of them, so it goes first.
    patches = [patch for mod_name, patch in card.switch_patches if mod_name not in ranking]
    for ranked_mod in reversed(ranking):
        patches += [patch for mod_name, patch in card.switch_patches if mod_name == ranked_mod]
    return patches


def settled_patches(mods_patches: list, streaming_root, persistent_root, preferences: dict) -> list:
    # What the Apply writes: every mod's patches in load order, and each switch's edits in the order of its card.
    # What a mod loses is taken out of mods_patches itself.
    switch_patches = []
    for card in _cards(mods_patches, streaming_root, persistent_root):
        ranking = []
        if len(card.mod_names) > 1:
            saved = preferences.get(card.preference_key)
            ranking = ranked_by_preference(_ranking_by_load_order(card, mods_patches), saved)
            _settle(card, ranking)
        switch_patches += _switch_patches_by_priority(card, ranking)
    settled = []
    for _, patches in mods_patches:
        settled += [patch for patch in patches if patch["kind"] != "switch"]
    return settled + switch_patches


def own_state_group_ids(patches: list) -> set:
    return {patch["id"] for patch in patches if patch["kind"] == "state_group"}


def move_state_groups(patches: list, new_id_by_group_id: dict):
    def new_id(group_id):
        return new_id_by_group_id.get(group_id, group_id)

    def moved_keys(keys):
        return {str(new_id(group_id)): key for group_id, key in read_path_keys(keys)}

    for patch in patches:
        if patch["kind"] == "state_group":
            patch["id"] = new_id(patch["id"])
        elif patch["kind"] == "trigger":
            patch["group_id"] = new_id(patch["group_id"])
        elif patch["kind"] == "switch":
            edit = patch["fields"]
            for added in edit.get("add_groups", []):
                added["group_id"] = new_id(added["group_id"])
            for path in edit.get("set_paths", []):
                path["keys"] = moved_keys(path["keys"])
            removed_paths = edit.get("remove_paths", [])
            for index, keys in enumerate(removed_paths):
                removed_paths[index] = moved_keys(keys)
        elif patch["kind"] == "props" and "switch_params.group_id" in patch["fields"]:
            # The group that picks the subtrack of a Switch track.
            patch["fields"]["switch_params.group_id"] = new_id(patch["fields"]["switch_params.group_id"])


def _triggers_of_group(patches: list, group_id: int) -> set:
    triggers = set()
    for patch in patches:
        if patch["kind"] == "trigger" and patch["group_id"] == group_id:
            triggers.add((patch["id"], patch["state_id"]))
    return triggers


def separate_state_groups(mod_patches: list, own_patches: list):
    # A group the user's draft and a mod name alike takes an id of its own in the draft's patches, or each would move the other's music.
    # A mod made from this draft shares its triggers, and there the group stays one, so the draft still wins over its mod.
    new_id_by_group_id = {}
    group_ids_of_both = own_state_group_ids(mod_patches) & own_state_group_ids(own_patches)
    for group_id in group_ids_of_both:
        triggers_of_both = _triggers_of_group(mod_patches, group_id) & _triggers_of_group(own_patches, group_id)
        if not triggers_of_both:
            new_id_by_group_id[group_id] = fnv1_hash(f"XXAR_StateGroup_{group_id}_hirc_editor")
    move_state_groups(own_patches, new_id_by_group_id)
