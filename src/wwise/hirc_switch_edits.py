# Wwise stores a decision tree flat, each node's children as one block sorted by key, and every block before the blocks of its children.
# A switch edit names what an edit changes in a switch's groups and paths by group id and in its transitions by rule key, so it goes onto whatever version of the switch the game ships.

from itertools import combinations

from src.system.logger import get_logger
from src.wwise.hirc_music_bnk import iter_hirc_objects, rebuild_hirc
from src.wwise.hirc_objects import HIRC_TYPE_MUSIC_SWITCH, bnk_version, read_hirc_object, write_hirc_object

logger = get_logger(__name__)

ANY_KEY = 0
INNER_NODE_WEIGHT = 50
INNER_NODE_PROBABILITY = 100
PATH_EDIT_NAMES = ("add_groups", "remove_groups", "group_order", "set_paths", "remove_paths")
ANY_ID = -1
MODE_BEST_MATCH = 0
MODE_WEIGHTED = 1


def tree_paths(nodes: list, depth: int):
    if not nodes:
        return [], depth == 0
    paths = []

    def walk(index: int, level: int, keys: list) -> bool:
        node = nodes[index]
        if level == depth:
            if "audio_node_id" not in node:
                return False
            paths.append({"keys": keys, "target": node["audio_node_id"], "weight": node["weight"], "probability": node["probability"]})
            return True
        first, count = node.get("children_index", -1), node.get("children_count", 0)
        if first <= index or first + count > len(nodes):
            return False
        return all(walk(child, level + 1, keys + [nodes[child]["key"]]) for child in range(first, first + count))

    regular = walk(0, 0, [])
    if regular and tree_nodes(paths, depth, nodes[0]) != nodes:
        regular = False
    return paths, regular


def tree_nodes(paths: list, depth: int, root: dict) -> list:
    root = {"key": root.get("key", ANY_KEY), "weight": root.get("weight", INNER_NODE_WEIGHT), "probability": root.get("probability", INNER_NODE_PROBABILITY)}
    if depth == 0:
        if paths:
            leaf = paths[0]
        else:
            leaf = {"target": 0, "weight": INNER_NODE_WEIGHT, "probability": INNER_NODE_PROBABILITY}
        return [dict(root, audio_node_id=leaf["target"], weight=leaf["weight"], probability=leaf["probability"])]
    tree = {}
    for path in paths:
        level = tree
        for key in path["keys"][:-1]:
            level = level.setdefault(key, {})
        level[path["keys"][-1]] = path
    nodes = [root]

    def emit_block(parent_index: int, children: dict, level: int):
        keys = sorted(children)
        first = len(nodes)
        nodes[parent_index]["children_index"] = first
        nodes[parent_index]["children_count"] = len(keys)
        for key in keys:
            if level + 1 == depth:
                leaf = children[key]
                nodes.append({"key": key, "audio_node_id": leaf["target"], "weight": leaf["weight"], "probability": leaf["probability"]})
            else:
                nodes.append({"key": key, "weight": INNER_NODE_WEIGHT, "probability": INNER_NODE_PROBABILITY})
        if level + 1 < depth:
            for offset, key in enumerate(keys):
                emit_block(first + offset, children[key], level + 1)

    emit_block(0, tree, 0)
    return nodes


def switch_table(fields: dict) -> dict:
    arguments = [{"group_id": argument["group_id"], "group_type": argument["group_type"]} for argument in fields["arguments"]]
    paths, regular = tree_paths(fields["decision_tree"], len(arguments))
    return {"arguments": arguments, "paths": paths, "regular": regular, "mode": fields["mode"], "continue_playback": fields["is_continue_playback"]}


def group_ids_of(arguments: list) -> list:
    return [argument["group_id"] for argument in arguments]


def path_keys(path: dict, group_ids: list) -> tuple:
    # What names a path: the values of its groups that are not any, whatever place the groups have.
    pairs = [(group_id, key) for group_id, key in zip(group_ids, path["keys"]) if key != ANY_KEY]
    return tuple(sorted(pairs))


def write_path_keys(keys: tuple) -> dict:
    # An edit is kept as JSON, which names the values of an object with text.
    return {str(group_id): key for group_id, key in keys}


def read_path_keys(keys: dict) -> tuple:
    pairs = [(int(group_id), key) for group_id, key in keys.items()]
    return tuple(sorted(pairs))


def has_path_edits(edit: dict) -> bool:
    return any(edit.get(name) for name in PATH_EDIT_NAMES)


def _reordered(items: list, keys: list, order: list) -> list:
    # The items the order names take each other's places, and one it does not name, as one a game update added, keeps its own.
    item_by_key = dict(zip(keys, items))
    waiting_keys = [key for key in order if key in keys]
    reordered = []
    for key, item in zip(keys, items):
        if key in order:
            next_key = waiting_keys.pop(0)
            item = item_by_key[next_key]
        reordered.append(item)
    return reordered


def _with_added_groups(arguments: list, added_groups: list, game_group_ids: list) -> list:
    arguments = list(arguments)
    placed_group_ids = list(game_group_ids)
    for added in added_groups:
        placed_group_ids.append(added["group_id"])
        group_ids = group_ids_of(arguments)
        # A group the switch already has, as one a game update added since, keeps its place.
        if added["group_id"] in group_ids:
            continue
        position = len(arguments)
        if added["before"] in group_ids:
            position = group_ids.index(added["before"])
        # A group an earlier edit added at the same place goes after this one, so with best match the later edit decides first.
        while position > 0 and group_ids[position - 1] not in placed_group_ids:
            position -= 1
        arguments.insert(position, {"group_id": added["group_id"], "group_type": added["group_type"]})
    return arguments


def _path_on_groups(path: dict, key_by_group: dict, group_ids: list) -> dict:
    # A path has a value for each group, any for the groups it does not name.
    keys = [key_by_group.get(group_id, ANY_KEY) for group_id in group_ids]
    return dict(path, keys=keys)


def _path_by_keys(paths: list, group_ids: list) -> dict:
    path_by_keys = {}
    for path in paths:
        keys = path_keys(path, group_ids)
        # Paths that differed only in a group taken out become one, and the first of them stays, as the editor keeps it.
        if keys not in path_by_keys:
            path_by_keys[keys] = path
    return path_by_keys


def with_switch_edit(table: dict, edit: dict, game_group_ids: list) -> dict:
    # game_group_ids tell the groups of the game from those an earlier edit added.
    if not has_path_edits(edit):
        return table
    removed_group_ids = edit.get("remove_groups", [])
    arguments = [argument for argument in table["arguments"] if argument["group_id"] not in removed_group_ids]
    arguments = _reordered(arguments, group_ids_of(arguments), edit.get("group_order", []))
    arguments = _with_added_groups(arguments, edit.get("add_groups", []), game_group_ids)

    old_group_ids, group_ids = group_ids_of(table["arguments"]), group_ids_of(arguments)
    paths = []
    for path in table["paths"]:
        key_by_group = dict(zip(old_group_ids, path["keys"]))
        paths.append(_path_on_groups(path, key_by_group, group_ids))
    path_by_keys = _path_by_keys(paths, group_ids)

    for keys in edit.get("remove_paths", []):
        path_by_keys.pop(read_path_keys(keys), None)
    for path in edit.get("set_paths", []):
        keys = read_path_keys(path["keys"])
        key_by_group = dict(keys)
        if any(group_id not in group_ids for group_id in key_by_group):
            logger.warning(f"A path of a switch edit names a group the switch has not, so it is left out: {path['keys']}")
            continue
        path_by_keys[keys] = _path_on_groups(path, key_by_group, group_ids)
    return dict(table, arguments=arguments, paths=list(path_by_keys.values()))


def _added_groups(game_groups: list, edited_groups: list) -> list:
    # Each group the edit adds, with the game group it comes before, None at the end.
    # They are read from the last back, so before is always the next game group.
    added_groups = []
    before = None
    for group in reversed(edited_groups):
        if group in game_groups:
            before = group["group_id"]
        else:
            added_groups.insert(0, dict(group, before=before))
    return added_groups


def _changed_parts(edit: dict) -> dict:
    # An edit names each of its parts only when it changed.
    return {name: value for name, value in edit.items() if value}


def switch_edits(original: dict, edited: dict) -> dict:
    # A game group whose kind the edit changed is taken out and added again, as a group is the same only with its id and its kind.
    game_groups, edited_groups = original["arguments"], edited["arguments"]
    removed_groups = [group for group in game_groups if group not in edited_groups]
    kept_groups = [group for group in game_groups if group in edited_groups]
    ordered_groups = [group for group in edited_groups if group in game_groups]
    edit = {"add_groups": _added_groups(game_groups, edited_groups), "remove_groups": group_ids_of(removed_groups)}
    if ordered_groups != kept_groups:
        edit["group_order"] = group_ids_of(ordered_groups)

    # With the edited groups on it, the game's switch differs from the edited one only in its paths.
    game_table = with_switch_edit(original, edit, group_ids_of(game_groups))
    group_ids = group_ids_of(edited_groups)
    game_path_by_keys = _path_by_keys(game_table["paths"], group_ids)
    edited_path_by_keys = _path_by_keys(edited["paths"], group_ids)
    edit["set_paths"] = []
    for keys, path in edited_path_by_keys.items():
        if path != game_path_by_keys.get(keys):
            edit["set_paths"].append(dict(path, keys=write_path_keys(keys)))
    edit["remove_paths"] = [write_path_keys(keys) for keys in game_path_by_keys if keys not in edited_path_by_keys]

    edit = _changed_parts(edit)
    if edited["mode"] != original["mode"]:
        edit["mode"] = edited["mode"]
    if edited["continue_playback"] != original["continue_playback"]:
        edit["continue_playback"] = edited["continue_playback"]
    return edit


def used_group_ids(edit: dict) -> set:
    # The groups an edit has paths on or puts a group of its own before.
    group_ids = set()
    for path in edit.get("set_paths", []):
        for group_id in path["keys"]:
            group_ids.add(int(group_id))
    for added in edit.get("add_groups", []):
        group_ids.add(added["before"])
    return group_ids


def rule_keys(rules: list) -> list:
    # What names a rule: its from and to ids, each side as a set, and its place among the rules of that pair, since a few switches repeat a pair.
    count_by_pair = {}
    keys = []
    for rule in rules:
        source_ids = tuple(sorted(rule["source_ids"]))
        destination_ids = tuple(sorted(rule["destination_ids"]))
        place = count_by_pair.get((source_ids, destination_ids), 0)
        count_by_pair[(source_ids, destination_ids)] = place + 1
        keys.append((source_ids, destination_ids, place))
    return keys


def read_rule_key(key: list) -> tuple:
    source_ids, destination_ids, place = key
    return tuple(source_ids), tuple(destination_ids), place


def rule_edits(original: list, edited: list, origins: list) -> dict:
    # origins gives the place in original of the game rule each edited rule comes from, None for a rule the edit adds.
    game_keys = rule_keys(original)
    ordered_keys = [game_keys[origin] for origin in origins if origin is not None]
    kept_keys = [key for key in game_keys if key in ordered_keys]
    edit = {"add_rules": [], "set_rules": [], "remove_rules": [key for key in game_keys if key not in ordered_keys]}
    if ordered_keys != kept_keys:
        edit["rule_order"] = ordered_keys
    # Read from the last rule back, so before is always the next game rule.
    before = None
    rules_with_origins = list(zip(edited, origins))
    for rule, origin in reversed(rules_with_origins):
        if origin is None:
            edit["add_rules"].insert(0, {"rule": rule, "before": before})
            continue
        before = game_keys[origin]
        if rule != original[origin]:
            edit["set_rules"].insert(0, {"key": before, "rule": rule})
    return _changed_parts(edit)


def rule_entries(game_rules: list) -> list:
    # While edits go on a list of rules, each rule keeps the key that names it in the game, or the place of the edit that added it.
    keys = rule_keys(game_rules)
    return [{"key": key, "rule": rule, "edit_index": None} for key, rule in zip(keys, game_rules)]


def _game_place(key: tuple, entries: list, game_keys: list) -> int:
    # Where a game rule stands, or would stand once taken out: before the next rule of the game that is still there.
    present_keys = [entry["key"] for entry in entries]
    later_keys = [key]
    if key in game_keys:
        later_keys = game_keys[game_keys.index(key):]
    for later_key in later_keys:
        if later_key in present_keys:
            return present_keys.index(later_key)
    return len(entries)


def with_rule_edit(entries: list, edit: dict, game_keys: list, edit_index: int) -> list:
    removed_keys = [read_rule_key(key) for key in edit.get("remove_rules", [])]
    ordered_keys = [read_rule_key(key) for key in edit.get("rule_order", [])]
    entries = [entry for entry in entries if entry["key"] not in removed_keys]
    present_keys = [entry["key"] for entry in entries]
    entries = _reordered(entries, present_keys, ordered_keys)
    for change in edit.get("set_rules", []):
        # A game rule an earlier edit took out comes back where the game has it, as the later edit wins.
        key = read_rule_key(change["key"])
        place = _game_place(key, entries, game_keys)
        entries = [entry for entry in entries if entry["key"] != key]
        entries.insert(place, {"key": key, "rule": change["rule"], "edit_index": None})
    for added in edit.get("add_rules", []):
        # It goes below a rule an earlier edit added there, so it plays where both match.
        place = len(entries)
        if added["before"]:
            before_key = read_rule_key(added["before"])
            place = _game_place(before_key, entries, game_keys)
        entries.insert(place, {"key": None, "rule": added["rule"], "edit_index": edit_index})
    return entries


def _ids_meet(ids: list, other_ids: list) -> bool:
    if ANY_ID in ids or ANY_ID in other_ids:
        return True
    return any(object_id in other_ids for object_id in ids)


def rules_share_a_change(rule: dict, other: dict) -> bool:
    return _ids_meet(rule["source_ids"], other["source_ids"]) and _ids_meet(rule["destination_ids"], other["destination_ids"])


def _hides(lower: dict, upper: dict) -> bool:
    # Of the rules that match a change the lowest plays, so a rule an earlier edit added must not stand below a later edit's for the same change.
    if lower["edit_index"] is None or upper["edit_index"] is None:
        return False
    if lower["edit_index"] >= upper["edit_index"] or lower["rule"] == upper["rule"]:
        return False
    return rules_share_a_change(lower["rule"], upper["rule"])


def _first_hidden_rule(entries: list):
    # The place of the first rule that is hidden and the place of the one that hides it.
    for upper, lower in combinations(range(len(entries)), 2):
        if _hides(entries[lower], entries[upper]):
            return upper, lower
    return None


def with_added_rules_by_priority(entries: list) -> list:
    # A hidden rule moves down below the one that hides it.
    # Where a rule between them shares a change with it, that would change its own edit, so the other moves up instead.
    entries = list(entries)
    hidden = _first_hidden_rule(entries)
    while hidden:
        upper, lower = hidden
        hidden_rule = entries[upper]["rule"]
        between = entries[upper + 1:lower]
        if any(rules_share_a_change(hidden_rule, entry["rule"]) for entry in between):
            entries.insert(upper, entries.pop(lower))
        else:
            entries.insert(lower, entries.pop(upper))
        hidden = _first_hidden_rule(entries)
    return entries


def _settle_modes(fields: dict, edits: list, path_edits: list):
    # An edit with paths was made with the values it leaves as they are, so it asks for the game's.
    modes, keeps = [], []
    for edit in edits:
        if "mode" in edit or edit in path_edits:
            modes.append(edit.get("mode", fields["mode"]))
        if "continue_playback" in edit or edit in path_edits:
            keeps.append(edit.get("continue_playback", fields["is_continue_playback"]))
    # Under Weighted a path with any value plays at random where a more precise one should, so Best match wins.
    if MODE_BEST_MATCH in modes:
        fields["mode"] = MODE_BEST_MATCH
    elif modes:
        fields["mode"] = MODE_WEIGHTED
    # Off, a change of the game's states that leads to the same music starts it again, so keeping on wins.
    if keeps:
        fields["is_continue_playback"] = max(keeps)


def _settled_rules(game_rules: list, edits: list) -> list:
    game_keys = rule_keys(game_rules)
    entries = rule_entries(game_rules)
    for edit_index, edit in enumerate(edits):
        entries = with_rule_edit(entries, edit, game_keys, edit_index)
    entries = with_added_rules_by_priority(entries)
    return [entry["rule"] for entry in entries]


def _settled_table(table: dict, path_edits: list) -> dict:
    game_group_ids = group_ids_of(table["arguments"])
    for edit_index, edit in enumerate(path_edits):
        # A game group an edit takes out stays when a later edit has paths on it or puts a group before it.
        used_later = set()
        for later in path_edits[edit_index + 1:]:
            used_later |= used_group_ids(later)
        removed_group_ids = [group_id for group_id in edit.get("remove_groups", []) if group_id not in used_later]
        edit = dict(edit, remove_groups=removed_group_ids)
        table = with_switch_edit(table, edit, game_group_ids)
    # A path of the game that lost a group can take the place of a path an earlier edit set, so the edits' paths go on again.
    for edit in path_edits:
        own_paths = {"set_paths": edit.get("set_paths", []), "remove_paths": edit.get("remove_paths", [])}
        table = with_switch_edit(table, own_paths, game_group_ids)
    return table


def apply_switch_edits_to_fields(fields: dict, edits: list):
    # A switch takes its edits in the order given, so of two edits on one path the later wins.
    table = switch_table(fields)
    path_edits = [edit for edit in edits if has_path_edits(edit)]
    if not table["regular"]:
        # Rebuilt from its paths, a tree of another shape would change, so such a switch takes only its edits' modes and transitions.
        path_edits = []
    _settle_modes(fields, edits, path_edits)
    fields["transition_node"]["rules"] = _settled_rules(fields["transition_node"]["rules"], edits)
    if path_edits:
        table = _settled_table(table, path_edits)
        root = fields["decision_tree"][0] if fields["decision_tree"] else {}
        fields["arguments"] = table["arguments"]
        fields["decision_tree"] = tree_nodes(table["paths"], len(table["arguments"]), root)


def apply_switch_edits(bnk_bytes: bytes, patches: list):
    # Each rewritten switch is read again, so an edit that would break it fails before anything is written.
    if not patches:
        return bnk_bytes, 0
    version = bnk_version(bnk_bytes)
    edits_by_id = {}
    for patch in patches:
        edits_by_id.setdefault(patch["id"], []).append(patch["fields"])
    replaced = {}
    for object_type, object_id, data_start, data_end in iter_hirc_objects(bnk_bytes):
        if object_type != HIRC_TYPE_MUSIC_SWITCH or object_id not in edits_by_id:
            continue
        fields = read_hirc_object(object_type, version, bnk_bytes, data_start, data_end)
        apply_switch_edits_to_fields(fields, edits_by_id[object_id])
        body = write_hirc_object(object_type, version, fields)
        read_hirc_object(object_type, version, body)
        replaced[(object_type, object_id)] = body
    if not replaced:
        return bnk_bytes, 0
    return rebuild_hirc(bnk_bytes, replaced, {}, []), len(replaced)
