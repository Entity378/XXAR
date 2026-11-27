# The music switches of a bank in the editor's shape: their transition rules like a playlist's, their decision tree as a list of paths, and back.
# Wwise stores a decision tree flat, each node's children as one block sorted by key, and every block before the blocks of its children.

import copy

from src.wwise.music_bank import CURVE_LINEAR

SWITCH_TYPE = 0x0C
SWITCH_FIELDS = ("rules", "paths", "arguments", "mode", "continue_playback")
ANY_KEY = 0
INNER_NODE_WEIGHT = 50
INNER_NODE_PROBABILITY = 100
GROUP_TYPE_SWITCH = 0
GROUP_TYPE_STATE = 1
MODE_BEST_MATCH = 0
MODE_WEIGHTED = 1


def editor_rule(index: int, rule: dict) -> dict:
    source, destination = rule["source"], rule["destination"]
    transition = rule.get("transition_object") or {}
    fade_in, fade_out = transition.get("fade_in") or {}, transition.get("fade_out") or {}
    return {
        "id": index + 1, "from_ids": list(rule["source_ids"]), "to_ids": list(rule["destination_ids"]),
        "exit_at": source["sync_type"], "cue_filter": source["cue_filter_hash"], "fade_out": source["transition_time"],
        "curve_out": source["fade_curve"], "fade_out_offset": source["fade_offset"], "post_exit": bool(source["play_post_exit"]),
        "sync_to": destination["entry_type"], "fade_in": destination["transition_time"], "curve_in": destination["fade_curve"],
        "fade_in_offset": destination["fade_offset"], "pre_entry": bool(destination["play_pre_entry"]), "jump_to": destination["jump_to_id"],
        "jump_type": destination["jump_to_type"], "destination_cue_filter": destination["cue_filter_hash"],
        "match_cue": bool(destination["match_source_cue_name"]), "has_transition": bool(rule["has_transition_object"]),
        "trans_seg": transition.get("segment_id", 0), "trans_fade_in": fade_in.get("time", 0), "trans_curve_in": fade_in.get("curve", CURVE_LINEAR),
        "trans_fade_in_offset": fade_in.get("offset", 0), "trans_fade_out": fade_out.get("time", 0),
        "trans_curve_out": fade_out.get("curve", CURVE_LINEAR), "trans_fade_out_offset": fade_out.get("offset", 0),
        "trans_pre_entry": bool(transition.get("play_pre_entry")), "trans_post_exit": bool(transition.get("play_post_exit")),
    }


def hirc_rule(rule: dict, true_flag: int) -> dict:
    def flag(key):
        return true_flag if rule[key] else 0

    written = {
        "source_ids": list(rule["from_ids"]), "destination_ids": list(rule["to_ids"]),
        "source": {"transition_time": rule["fade_out"], "fade_curve": rule["curve_out"], "fade_offset": rule["fade_out_offset"],
                   "sync_type": rule["exit_at"], "cue_filter_hash": rule["cue_filter"], "play_post_exit": flag("post_exit")},
        "destination": {"transition_time": rule["fade_in"], "fade_curve": rule["curve_in"], "fade_offset": rule["fade_in_offset"],
                        "cue_filter_hash": rule["destination_cue_filter"], "jump_to_id": rule["jump_to"], "jump_to_type": rule["jump_type"],
                        "entry_type": rule["sync_to"], "play_pre_entry": flag("pre_entry"), "match_source_cue_name": flag("match_cue")},
        "has_transition_object": 1 if rule["has_transition"] else 0,
    }
    if rule["has_transition"]:
        written["transition_object"] = {
            "segment_id": rule["trans_seg"],
            "fade_in": {"time": rule["trans_fade_in"], "curve": rule["trans_curve_in"], "offset": rule["trans_fade_in_offset"]},
            "fade_out": {"time": rule["trans_fade_out"], "curve": rule["trans_curve_out"], "offset": rule["trans_fade_out_offset"]},
            "play_pre_entry": flag("trans_pre_entry"), "play_post_exit": flag("trans_post_exit"),
        }
    return written


def rules_true_flag(rules: list) -> int:
    # GI writes a true flag as 255 and the other games as 1, so a list keeps the byte it already uses.
    for rule in rules:
        flags = [rule["source"]["play_post_exit"], rule["destination"]["play_pre_entry"], rule["destination"]["match_source_cue_name"]]
        transition = rule.get("transition_object") or {}
        flags += [transition.get("play_pre_entry", 0), transition.get("play_post_exit", 0)]
        found = next((value for value in flags if value), 0)
        if found:
            return found
    return 0


def tree_paths(nodes: list, depth: int):
    # Every leaf of the tree as the keys that lead to it, one per argument; a tree whose blocks don't read that way is not editable.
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


def move_argument(arguments: list, paths: list, row: int, position: int) -> bool:
    # A group that changes place takes its value along in every path, since with best match the first group decides first.
    # The paths keep their order: the tree sorts each block by key anyway.
    if not (0 <= row < len(arguments) and 0 <= position < len(arguments)) or position == row:
        return False
    arguments.insert(position, arguments.pop(row))
    for path in paths:
        path["keys"].insert(position, path["keys"].pop(row))
    return True


def tree_nodes(paths: list, depth: int, root: dict) -> list:
    root = {"key": root.get("key", ANY_KEY), "weight": root.get("weight", INNER_NODE_WEIGHT), "probability": root.get("probability", INNER_NODE_PROBABILITY)}
    if depth == 0:
        leaf = paths[0] if paths else {"target": 0, "weight": INNER_NODE_WEIGHT, "probability": INNER_NODE_PROBABILITY}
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


def switch_extras(fields: dict) -> dict:
    # What the editor keeps of a switch, next to the children the music list shows.
    transition_node = fields["transition_node"]
    depth = len(fields["arguments"])
    paths, regular = tree_paths(fields["decision_tree"], depth)
    rules = transition_node["rules"]
    return {
        "children": list(transition_node["music_node"]["children"]),
        "rules": [editor_rule(index, rule) for index, rule in enumerate(rules)],
        "true_flag": rules_true_flag(rules),
        "arguments": [{"group_id": argument["group_id"], "group_type": argument["group_type"]} for argument in fields["arguments"]],
        "mode": fields["mode"], "continue_playback": fields["is_continue_playback"],
        "paths": paths, "regular": regular, "tree_root": {key: value for key, value in fields["decision_tree"][0].items()
                                                         if key in ("key", "weight", "probability")} if fields["decision_tree"] else {},
    }


def switch_patch(switch_id: int, original: dict, edited: dict, bank_true_flag: int):
    # The changed parts of a switch as a patch of its fields, for hirc_node_props to write.
    fields = {}
    if edited["rules"] != original["rules"]:
        true_flag = edited.get("true_flag") or bank_true_flag or 1
        fields["transition_node.rules"] = [hirc_rule(rule, true_flag) for rule in edited["rules"]]
    if edited["continue_playback"] != original["continue_playback"]:
        fields["is_continue_playback"] = edited["continue_playback"]
    if edited["mode"] != original["mode"]:
        fields["mode"] = edited["mode"]
    if edited["arguments"] != original["arguments"] or edited["paths"] != original["paths"]:
        fields["arguments"] = copy.deepcopy(edited["arguments"])
        fields["decision_tree"] = tree_nodes(edited["paths"], len(edited["arguments"]), edited.get("tree_root") or {})
    if not fields:
        return None
    return {"type": SWITCH_TYPE, "id": switch_id, "set": [], "remove": [], "fields": fields}


def switch_draft_patch(switch_id: int, original: dict, edited: dict):
    # The draft keeps a switch's edits in the editor's shape, like the music bank patches it sits next to.
    changed = {name: copy.deepcopy(edited[name]) for name in SWITCH_FIELDS if edited[name] != original[name]}
    return {"kind": "switch", "id": switch_id, "fields": changed} if changed else None
