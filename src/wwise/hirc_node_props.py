# A patch sets or removes single properties and sets single fields, and leaves the rest as the bank has it, so applying it again gives the same bank.

import copy

from src.system.logger import get_logger
from src.wwise.hirc_objects import bnk_version, read_hirc_object, write_hirc_object
from src.wwise.hirc_music_bnk import chunk_span, iter_hirc_objects, rebuild_hirc

logger = get_logger(__name__)


def props_holder(fields: dict):
    if not isinstance(fields, dict):
        return None
    for path in (("node_base",), ("music_node", "node_base"), ("transition_node", "music_node", "node_base")):
        node = fields
        for name in path:
            node = node.get(name) if isinstance(node, dict) else None
        if node:
            return node
    return fields if "props" in fields else None


def field_value(fields: dict, path: str):
    for name in path.split("."):
        fields = fields[int(name)] if isinstance(fields, list) else fields[name]
    return fields


def apply_edit_to_fields(fields: dict, patch: dict):
    holder = props_holder(fields)
    if holder is not None and (patch.get("set") or patch.get("remove")):
        props = holder["props"]
        # Wwise stores the property ids in ascending order.
        changed_ids = {prop["id"] for prop in patch.get("set", [])} | set(patch.get("remove", []))
        kept = [prop for prop in props if prop["id"] not in changed_ids]
        holder["props"] = sorted(kept + [dict(prop) for prop in patch.get("set", [])], key=lambda prop: prop["id"])
    # A field sets a whole group or list before the fields inside it, which sort after it.
    for path, value in sorted((patch.get("fields") or {}).items()):
        parents = path.split(".")
        name = parents.pop()
        target = field_value(fields, ".".join(parents)) if parents else fields
        if isinstance(target, list):
            target[int(name)] = copy.deepcopy(value)
        else:
            target[name] = copy.deepcopy(value)


def apply_node_prop_patches(bnk_bytes: bytes, patches: list):
    # Each rewritten object is read again, so a patch that would break it fails before anything is written.
    if not patches:
        return bnk_bytes, 0
    if chunk_span(bnk_bytes, b"HIRC") is None:
        raise ValueError("the bank has no HIRC chunk")
    version = bnk_version(bnk_bytes)
    # An object can take several patches, like a switch's paths and its volume, which apply in the order given.
    patches_by_id = {}
    for patch in patches:
        patches_by_id.setdefault(int(patch["id"]), []).append(patch)
    replaced = {}
    for object_type, object_id, data_start, data_end in iter_hirc_objects(bnk_bytes):
        object_patches = [patch for patch in patches_by_id.get(object_id, []) if int(patch["type"]) == object_type]
        if not object_patches:
            continue
        fields = read_hirc_object(object_type, version, bnk_bytes, data_start, data_end)
        try:
            for patch in object_patches:
                apply_edit_to_fields(fields, patch)
            body = write_hirc_object(object_type, version, fields)
            read_hirc_object(object_type, version, body)
        except Exception:
            logger.exception(f"The patches of object {object_id} do not fit the game's bank any more, so it stays as it is")
            continue
        replaced[(object_type, object_id)] = body
    if not replaced:
        return bnk_bytes, 0
    return rebuild_hirc(bnk_bytes, replaced, {}, []), len(replaced)
