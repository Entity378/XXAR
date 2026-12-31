# The metadata.json of a mod package, format 4.0: a tree laid out like the game, pck > bnk > what the mod changes in it.

import json

from src.wwise.hirc_music_pieces import PIECE_KIND
from src.wwise.hirc_objects import (
    HIRC_TYPE_EFFECT,
    HIRC_TYPE_FX_SHARE_SET,
    HIRC_TYPE_MUSIC_RANSEQ,
    HIRC_TYPE_MUSIC_SEGMENT,
    HIRC_TYPE_MUSIC_SWITCH,
    HIRC_TYPE_MUSIC_TRACK,
    HIRC_TYPE_STATE,
)

FORMAT_VERSION = "4.0"
OBJECT_TYPES = {
    HIRC_TYPE_STATE: "state",
    HIRC_TYPE_MUSIC_SEGMENT: "segment",
    HIRC_TYPE_MUSIC_TRACK: "track",
    HIRC_TYPE_MUSIC_SWITCH: "switch",
    HIRC_TYPE_MUSIC_RANSEQ: "playlist",
    HIRC_TYPE_FX_SHARE_SET: "shared_effect",
    HIRC_TYPE_EFFECT: "effect",
}


def replacement_key(bnk_id, wem_id):
    # A WEM in a bank is stored under "bnk_id|wem_id", since one WEM id can sit in several banks.
    if bnk_id is None:
        return str(wem_id)
    return f"{bnk_id}|{wem_id}"


def split_replacement_key(key):
    # The bank and the WEM a key names, with None as the bank of a loose WEM.
    if "|" not in key:
        return None, int(key)
    bnk_id, wem_id = key.split("|")
    return int(bnk_id), int(wem_id)


def write_mod_metadata(metadata_file, metadata: dict, game_id: str):
    changes = {}

    def changes_in(pck_name, bnk_id) -> dict:
        pck_changes = changes.setdefault(pck_name, {})
        if bnk_id is None:
            return pck_changes
        bnks = pck_changes.setdefault("bnks", {})
        return bnks.setdefault(str(bnk_id), {})

    for pck_name, files in metadata["replacements"].items():
        for key, replacement in files.items():
            bnk_id, wem_id = split_replacement_key(key)
            wems = changes_in(pck_name, bnk_id).setdefault("wems", {})
            wems[str(wem_id)] = replacement
    for patch in metadata["hirc"]:
        kind = patch["kind"]
        label = str(patch["id"])
        if kind == "state_group":
            for pck_name, bnk_id in patch["bnks"]:
                state_groups = changes_in(pck_name, bnk_id).setdefault("state_groups", {})
                state_groups[label] = {"states": patch["states"]}
            continue
        # A change stands in the bank it was made in and names the others that take it.
        copies = [f"{pck_name}/{bnk_id}" for pck_name, bnk_id in patch["bnks"][1:]]
        pck_name, bnk_id = patch["bnks"][0]
        objects = changes_in(pck_name, bnk_id).setdefault("hirc", {})
        if kind == "props":
            object_type = OBJECT_TYPES.get(patch["type"], patch["type"])
            entry = objects.setdefault(label, {"type": object_type})
            props = {name: patch[name] for name in ("owner", "set", "remove", "fields") if patch.get(name)}
            if copies:
                props["copies"] = copies
            entry["props"] = props
            continue
        if kind == "trigger":
            entry = objects.setdefault(label, {"type": "event"})
            set_states = entry.setdefault("set_state", [])
            set_states.append({"group_id": patch["group_id"], "state_id": patch["state_id"]})
            if patch["next_to"]:
                entry["next_to"] = patch["next_to"]
            is_new = patch["new"]
        else:
            is_new = kind == PIECE_KIND
            object_type = "playlist" if is_new else kind
            entry = objects.setdefault(label, {"type": object_type})
            entry.update(patch["fields"])
            # The type of an entry says what the object is, so the one a track has goes by another name.
            if kind == "track" and "type" in patch["fields"]:
                entry["type"], entry["track_type"] = "track", patch["fields"]["type"]
        if is_new:
            entry["new"] = True
        if copies:
            entry["copies"] = copies

    content = {"format_version": FORMAT_VERSION, "game": game_id}
    for name in ("name", "author", "version", "description", "thumbnail", "created_date", "app_version"):
        if name in metadata:
            content[name] = metadata[name]
    content["changes"] = changes
    if metadata["names"]:
        content["names"] = metadata["names"]
    metadata_file.write_text(json.dumps(content, indent=2, ensure_ascii=False), encoding="utf-8")


def read_mod_metadata(metadata: dict) -> dict:
    type_id_by_name = {name: type_id for type_id, name in OBJECT_TYPES.items()}
    replacements, hirc_patches, state_group_by_id = {}, [], {}

    def bnks_of(pck_name, bnk_id, entry) -> list:
        bnks = [[pck_name, bnk_id]]
        for copy_path in entry.pop("copies", []):
            copy_pck, copy_bnk_id = copy_path.rsplit("/", 1)
            bnks.append([copy_pck, int(copy_bnk_id)])
        return bnks

    for pck_name, pck_changes in metadata.pop("changes").items():
        changes_by_bnk_id = {None: pck_changes}
        for bnk_id, bnk_changes in pck_changes.get("bnks", {}).items():
            changes_by_bnk_id[int(bnk_id)] = bnk_changes
        for bnk_id, bnk_changes in changes_by_bnk_id.items():
            for wem_id, replacement in bnk_changes.get("wems", {}).items():
                key = replacement_key(bnk_id, int(wem_id))
                replacements.setdefault(pck_name, {})[key] = replacement
            for label, state_group in bnk_changes.get("state_groups", {}).items():
                group_id = int(label)
                if group_id not in state_group_by_id:
                    state_group_by_id[group_id] = {"kind": "state_group", "id": group_id, "bnks": [], "states": state_group["states"]}
                    hirc_patches.append(state_group_by_id[group_id])
                state_group_by_id[group_id]["bnks"].append([pck_name, bnk_id])
            for label, entry in bnk_changes.get("hirc", {}).items():
                object_id = int(label)
                object_type = entry.pop("type")
                props = entry.pop("props", None)
                if props is not None:
                    props_bnks = bnks_of(pck_name, bnk_id, props)
                    type_id = type_id_by_name.get(object_type, object_type)
                    patch = {"kind": "props", "id": object_id, "bnks": props_bnks, "type": type_id, "set": [], "remove": [], "fields": {}}
                    patch.update(props)
                    hirc_patches.append(patch)
                if not entry:
                    continue
                bnks = bnks_of(pck_name, bnk_id, entry)
                is_new = entry.pop("new", False)
                if object_type == "event":
                    for set_state in entry["set_state"]:
                        trigger = {"kind": "trigger", "id": object_id, "bnks": bnks, "new": is_new, "next_to": entry.get("next_to", 0)}
                        trigger.update(set_state)
                        hirc_patches.append(trigger)
                    continue
                if is_new:
                    piece = {name: entry.pop(name) for name in ("name", "switch", "segment", "track", "wem", "ms")}
                    hirc_patches.append({"kind": PIECE_KIND, "id": object_id, "bnks": bnks, "fields": piece})
                if "track_type" in entry:
                    entry["type"] = entry.pop("track_type")
                hirc_patches.append({"kind": object_type, "id": object_id, "bnks": bnks, "fields": entry})
    return dict(metadata, replacements=replacements, hirc=hirc_patches, names=metadata.get("names", {}))
