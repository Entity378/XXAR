import struct
from collections import defaultdict

from src.wwise.hirc_objects import HIRC_TYPE_ACTION, HIRC_TYPE_EVENT, bank_version, read_hirc_object, write_hirc_object
from src.wwise.hirc_music_bank import chunk_span, fnv1_hash, iter_hirc_objects, rebuild_hirc

# Every Wwise project registers its state groups in the bank named Init, whose id is the FNV hash of that name.
INIT_BANK_ID = fnv1_hash("Init")
SET_STATE_ACTION = 0x1204
STMG_COUNT_OFFSET = 8
STATE_GROUP_ENTRY = struct.Struct("<III")
TRANSITION_SIZE = 12


def stmg_state_groups(body: bytes):
    # The state groups come first in STMG, each with its default transition time and its own transitions.
    count = struct.unpack_from("<I", body, STMG_COUNT_OFFSET)[0]
    position, group_ids = STMG_COUNT_OFFSET + 4, []
    for _ in range(count):
        group_id, _default_time, transition_count = STATE_GROUP_ENTRY.unpack_from(body, position)
        group_ids.append(group_id)
        position += STATE_GROUP_ENTRY.size + transition_count * TRANSITION_SIZE
    if position > len(body):
        raise ValueError("STMG state groups run past the chunk")
    return group_ids, position


def stmg_state_group_ids(bnk_bytes: bytes) -> list:
    span = chunk_span(bnk_bytes, b"STMG")
    return stmg_state_groups(bnk_bytes[span[0]:span[1]])[0] if span else []


def with_state_groups(bnk_bytes: bytes, group_ids: list):
    # A missing group goes at the end of the list with no transition time, as Wwise writes one nobody gave a time to.
    span = chunk_span(bnk_bytes, b"STMG")
    if span is None:
        return bnk_bytes, 0
    start, end = span
    body = bnk_bytes[start:end]
    registered, groups_end = stmg_state_groups(body)
    missing = []
    for group_id in group_ids:
        if group_id not in registered and group_id not in missing:
            missing.append(group_id)
    if not missing:
        return bnk_bytes, 0
    new_body = (body[:STMG_COUNT_OFFSET] + struct.pack("<I", len(registered) + len(missing)) + body[STMG_COUNT_OFFSET + 4:groups_end]
                + b"".join(STATE_GROUP_ENTRY.pack(group_id, 0, 0) for group_id in missing) + body[groups_end:])
    return bnk_bytes[:start - 8] + b"STMG" + struct.pack("<I", len(new_body)) + new_body + bnk_bytes[end:], len(missing)


def with_event_actions(bnk_bytes: bytes, event_actions: list):
    version = bank_version(bnk_bytes)
    states_by_event, created = defaultdict(list), set()
    for item in event_actions:
        state = (int(item["group_id"]), int(item["state_id"]))
        # A trigger listed twice, by two edits or two pages, still sets its state once.
        if state not in states_by_event[int(item["event_id"])]:
            states_by_event[int(item["event_id"])].append(state)
        if item.get("create"):
            created.add(int(item["event_id"]))
    objects = list(iter_hirc_objects(bnk_bytes))
    taken = {object_id for _, object_id, _, _ in objects}
    replaced, inserted_before, appended, added = {}, {}, [], 0

    def new_actions(event_id, action_ids):
        bodies, ids = [], []
        for group_id, state_id in states_by_event[event_id]:
            taken_by_others = taken - set(action_ids)
            # The id comes from what the action does, so applying the same trigger twice never adds it twice.
            name, attempt = f"XXAR_SetState_{event_id}_{group_id}_{state_id}", 0
            action_id = fnv1_hash(name)
            while action_id in taken_by_others:
                attempt += 1
                action_id = fnv1_hash(f"{name}_{attempt}")
            if action_id in action_ids:
                continue
            taken.add(action_id)
            ids.append(action_id)
            # The games name the state an action sets as its target too, in every Set State of the three.
            bodies.append((HIRC_TYPE_ACTION, write_hirc_object(HIRC_TYPE_ACTION, version, {
                "id": action_id, "action_type": SET_STATE_ACTION, "target_id": state_id, "target_bits": {"is_bus": False, "other_bits": 0},
                "props": [], "ranged_props": [], "state_group_id": group_id, "target_state_id": state_id})))
        return bodies, ids

    found = set()
    for object_type, object_id, data_start, data_end in objects:
        if object_type != HIRC_TYPE_EVENT or object_id not in states_by_event:
            continue
        found.add(object_id)
        event = read_hirc_object(HIRC_TYPE_EVENT, version, bnk_bytes, data_start, data_end)
        bodies, ids = new_actions(object_id, list(event["action_ids"]))
        if ids:
            inserted_before[(HIRC_TYPE_EVENT, object_id)] = bodies
            replaced[(HIRC_TYPE_EVENT, object_id)] = write_hirc_object(HIRC_TYPE_EVENT, version, dict(event, action_ids=list(event["action_ids"]) + ids))
            added += len(ids)
    for event_id in sorted(created - found):
        bodies, ids = new_actions(event_id, [])
        appended += bodies + [(HIRC_TYPE_EVENT, write_hirc_object(HIRC_TYPE_EVENT, version, {"id": event_id, "action_ids": ids}))]
        added += len(ids) + 1
    if not added:
        return bnk_bytes, 0
    return rebuild_hirc(bnk_bytes, replaced, inserted_before, appended), added


def apply_bank_edits(bnk_bytes: bytes, edits: list):
    count = 0
    group_ids = [group_id for edit in edits for group_id in edit.get("register_state_groups") or []]
    if group_ids:
        bnk_bytes, registered = with_state_groups(bnk_bytes, group_ids)
        count += registered
    event_actions = [item for edit in edits for item in edit.get("event_actions") or []]
    if event_actions:
        bnk_bytes, changed = with_event_actions(bnk_bytes, event_actions)
        count += changed
    return bnk_bytes, count
