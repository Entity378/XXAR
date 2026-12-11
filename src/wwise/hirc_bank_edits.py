import struct
from collections import defaultdict
from io import BytesIO

from src.system.logger import get_logger
from src.wwise.bnk_file import BNKFile, RawChunk
from src.wwise.hirc_objects import HIRC_TYPE_ACTION, HIRC_TYPE_EVENT, bank_version, read_hirc_object, write_hirc_object
from src.wwise.hirc_music_bank import chunk_span, fnv1_hash, iter_hirc_objects, rebuild_hirc

logger = get_logger(__name__)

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


def entries_by_id(body: bytes, position: int, entry_size: int, item_count_offset=None, item_size=0):
    # A count, then that many entries that start with their id, each followed by the items counted at item_count_offset, if any.
    entries = {}
    entry_count = struct.unpack_from("<I", body, position)[0]
    position += 4
    for _ in range(entry_count):
        size = entry_size
        if item_count_offset is not None:
            item_count = struct.unpack_from("<I", body, position + item_count_offset)[0]
            size += item_count * item_size
        entry_id = struct.unpack_from("<I", body, position)[0]
        if entry_id in entries:
            raise ValueError(f"A list names the id {entry_id} twice")
        entries[entry_id] = body[position:position + size]
        position += size
    return entries, position


def stmg_lists(body: bytes):
    # The state groups with their transitions, the switch groups with their graph points, the game parameters and the acoustic textures.
    state_groups, position = entries_by_id(body, STMG_COUNT_OFFSET, entry_size=STATE_GROUP_ENTRY.size, item_count_offset=8, item_size=TRANSITION_SIZE)
    switch_groups, position = entries_by_id(body, position, entry_size=13, item_count_offset=9, item_size=12)
    game_parameters, position = entries_by_id(body, position, entry_size=21)
    acoustic_textures, position = entries_by_id(body, position, entry_size=32)
    if position != len(body):
        raise ValueError("STMG does not end with its lists")
    return [state_groups, switch_groups, game_parameters, acoustic_textures]


def init_lists(body: bytes):
    # The plugins, each followed by the name of its library.
    plugins, position = entries_by_id(body, 0, entry_size=8, item_count_offset=4, item_size=1)
    if position != len(body):
        raise ValueError("INIT does not end with its plugins")
    return [plugins]


def merged_lists_chunk(own_chunk, override_chunk, read_lists, head_size: int):
    # Each list keeps its entries in their order, takes the override's version of one both have and gains at its end those only the override has.
    own_body = own_chunk.data.getvalue()
    override_body = override_chunk.data.getvalue()
    try:
        own_lists = read_lists(own_body)
        override_lists = read_lists(override_body)
    except (struct.error, ValueError):
        logger.warning(f"A copy of a bank has a {override_chunk.tag.decode()} chunk that does not read as its lists, so the bank takes the override's")
        return override_chunk
    parts = [override_body[:head_size]]
    for own_entries, override_entries in zip(own_lists, override_lists):
        entries = dict(own_entries)
        entries.update(override_entries)
        parts.append(struct.pack("<I", len(entries)))
        parts.extend(entries.values())
    merged_body = b"".join(parts)
    return RawChunk(override_chunk.tag, BytesIO(merged_body))


def patched_with_override(bnk_bytes: bytes, override_bytes: bytes) -> bytes:
    # This copy of a bank takes the override's objects in the override's order, where each container follows the children it links.
    # What only this copy has goes first, so the bank loses nothing and none of it joins a container of the override, which loads after it.
    own_span = chunk_span(bnk_bytes, b"HIRC")
    if own_span is not None and chunk_span(override_bytes, b"HIRC") is not None:
        override_objects = list(iter_hirc_objects(override_bytes))
        override_keys = {(object_type, object_id) for object_type, object_id, _, _ in override_objects}
        parts = []
        for object_type, object_id, data_start, data_end in iter_hirc_objects(bnk_bytes):
            if (object_type, object_id) not in override_keys:
                parts.append(bnk_bytes[data_start - 5:data_end])
        for _, _, data_start, data_end in override_objects:
            parts.append(override_bytes[data_start - 5:data_end])
        hirc = struct.pack("<I", len(parts)) + b"".join(parts)
        own_start, own_end = own_span
        bnk_bytes = bnk_bytes[:own_start - 8] + b"HIRC" + struct.pack("<I", len(hirc)) + hirc + bnk_bytes[own_end:]
    own = BNKFile(bnk_bytes=bnk_bytes)
    override = BNKFile(bnk_bytes=override_bytes)
    for tag, chunk in override.data.items():
        # DIDX and DATA come with the WEMs below, also into a copy that embeds none.
        if tag in ("DIDX", "DATA"):
            continue
        if tag not in own.data:
            logger.warning(f"The {tag} chunk only the override copy of a bank has is left out")
        elif tag == "STMG":
            own.data[tag] = merged_lists_chunk(own.data[tag], chunk, stmg_lists, head_size=STMG_COUNT_OFFSET)
        elif tag == "INIT":
            own.data[tag] = merged_lists_chunk(own.data[tag], chunk, init_lists, head_size=0)
        elif tag not in ("BKHD", "HIRC"):
            own.data[tag] = chunk
    if "DATA" in override.data:
        own_wems = {wem_id: own.extract_wem(wem_id) for wem_id in own.list_wems()}
        override_wems = {wem_id: override.extract_wem(wem_id) for wem_id in override.list_wems()}
        if any(own_wems.get(wem_id) != wem_bytes for wem_id, wem_bytes in override_wems.items()):
            # Wwise lists a bank's WEMs by id, so one only the override has takes its place in that order.
            own_wems.update(override_wems)
            sorted_wems = {wem_id: own_wems[wem_id] for wem_id in sorted(own_wems)}
            own.set_wems(sorted_wems)
    return own.get_bytes()
