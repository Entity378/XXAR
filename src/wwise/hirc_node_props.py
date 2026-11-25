# A patch sets or removes single properties and sets single fields, and leaves the rest as the bank has it, so applying it again gives the same bank.

import copy

from src.wwise.hirc_objects import bank_version, read_hirc_object, write_hirc_object
from src.wwise.music_bank import chunk_span, iter_hirc_objects, rebuild_hirc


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
        *parents, name = path.split(".")
        target = field_value(fields, ".".join(parents)) if parents else fields
        if isinstance(target, list):
            target[int(name)] = copy.deepcopy(value)
        else:
            target[name] = copy.deepcopy(value)


def apply_node_prop_patches(content: bytes, patches: list):
    # Each rewritten object is read again, so a patch that would break it fails before anything is written.
    if not patches:
        return content, 0
    if chunk_span(content, b"HIRC") is None:
        raise ValueError("the bnk has no HIRC chunk")
    version = bank_version(content)
    # An object can take several patches, like a switch's paths and its volume, which apply in the order given.
    patches_by_id = {}
    for patch in patches:
        patches_by_id.setdefault(int(patch["id"]), []).append(patch)
    replaced = {}
    for obj_type, obj_id, data_start, data_end in iter_hirc_objects(content):
        object_patches = [patch for patch in patches_by_id.get(obj_id, []) if int(patch["type"]) == obj_type]
        if not object_patches:
            continue
        fields = read_hirc_object(obj_type, version, content, data_start, data_end)
        for patch in object_patches:
            apply_edit_to_fields(fields, patch)
        body = write_hirc_object(obj_type, version, fields)
        read_hirc_object(obj_type, version, body)
        replaced[(obj_type, obj_id)] = body
    if not replaced:
        return content, 0
    return rebuild_hirc(content, replaced, {}, []), len(replaced)
