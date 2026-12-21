from src.wwise.hirc_music_bnk import CURVE_LINEAR
from src.wwise.hirc_switch_edits import group_ids_of, rule_edits, rule_entries, rule_keys, switch_edits, switch_table, with_rule_edit, with_switch_edit

SWITCH_FIELDS = ("rules", "paths", "arguments", "mode", "continue_playback")
GROUP_TYPE_SWITCH = 0
GROUP_TYPE_STATE = 1
MODE_BEST_MATCH = 0
MODE_WEIGHTED = 1


def editor_rule(rule_id: int, rule: dict) -> dict:
    source, destination = rule["source"], rule["destination"]
    transition = rule.get("transition_object") or {}
    fade_in, fade_out = transition.get("fade_in") or {}, transition.get("fade_out") or {}
    return {
        "id": rule_id, "from_ids": list(rule["source_ids"]), "to_ids": list(rule["destination_ids"]),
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


def move_argument(arguments: list, paths: list, row: int, position: int) -> bool:
    # A group that changes place takes its value along in every path, since with best match the first group decides first.
    # The paths keep their order: the tree sorts each block by key anyway.
    if not (0 <= row < len(arguments) and 0 <= position < len(arguments)) or position == row:
        return False
    arguments.insert(position, arguments.pop(row))
    for path in paths:
        path["keys"].insert(position, path["keys"].pop(row))
    return True


def switch_extras(fields: dict) -> dict:
    transition_node = fields["transition_node"]
    rules = transition_node["rules"]
    tree_root = {}
    if fields["decision_tree"]:
        tree_root = {key: value for key, value in fields["decision_tree"][0].items() if key in ("key", "weight", "probability")}
    extras = switch_table(fields)
    extras["children"] = list(transition_node["music_node"]["children"])
    extras["rules"] = [editor_rule(rule_id, rule) for rule_id, rule in enumerate(rules, start=1)]
    extras["true_flag"] = rules_true_flag(rules)
    extras["tree_root"] = tree_root
    return extras


def switch_page_edit(original: dict, edited: dict, bnk_true_flag: int) -> dict:
    # A rule keeps the id it had when the page was read, so the edit tells the game's rules, by their place then, from the ones the page added.
    true_flag = edited.get("true_flag") or bnk_true_flag
    place_by_id = {rule["id"]: place for place, rule in enumerate(original["rules"])}
    origins = [place_by_id.get(rule["id"]) for rule in edited["rules"]]
    game_rules = [hirc_rule(rule, true_flag) for rule in original["rules"]]
    edited_rules = [hirc_rule(rule, true_flag) for rule in edited["rules"]]
    edit = switch_edits(original, edited)
    edit.update(rule_edits(game_rules, edited_rules, origins))
    return edit


def switch_with_page_edit(switch: dict, edit: dict, bnk_true_flag: int) -> dict:
    # The inverse of switch_page_edit: the game's rules keep their ids and the added ones take new ones after them.
    true_flag = switch.get("true_flag") or bnk_true_flag
    game_rules = [hirc_rule(rule, true_flag) for rule in switch["rules"]]
    game_keys = rule_keys(game_rules)
    id_by_key = {key: rule["id"] for key, rule in zip(game_keys, switch["rules"])}
    next_id = len(game_rules) + 1
    rules = []
    for entry in with_rule_edit(rule_entries(game_rules), edit, game_keys):
        rule_id = id_by_key.get(entry["key"])
        if rule_id is None:
            rule_id = next_id
            next_id += 1
        rules.append(editor_rule(rule_id, entry["rule"]))
    mode = edit.get("mode", switch["mode"])
    continue_playback = edit.get("continue_playback", switch["continue_playback"])
    new_switch = with_switch_edit(switch, edit, group_ids_of(switch["arguments"]))
    return dict(new_switch, rules=rules, mode=mode, continue_playback=continue_playback)
