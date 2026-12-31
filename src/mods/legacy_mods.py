# Old data is brought to today's layout where it comes in, so the rest of the app never meets it; with nothing old, each part stops at its first check.

import json
from collections import defaultdict
from pathlib import Path

from src.games.game_registry import get_audio_settings_keys, get_game, get_supported_games
from src.mods import patch_backup
from src.mods.applied_changes import (
    BROWSER,
    MOD_MANAGER,
    PAGES,
    applied_mods_file,
    load_applied_changes,
    page_changes,
    save_applied_changes,
    save_applied_mod_uuids,
)
from src.mods.game_audio_lists import xxh64_tag
from src.mods.hirc_mod_apply import bnk_pcks
from src.mods.mod_metadata import replacement_key, split_replacement_key
from src.mods.original_id_index import get_original_id_index
from src.mods.persistent_originals import (
    load_manifest_md5s,
    locate_pck_paths,
    parse_hash_sidecar,
    record_written_overlays,
    reunite_sidecars,
)
from src.settings.config_manager import get_game_browser_changes_file, get_game_mod_tracker_file, load_settings, resolve_mod_library_dir
from src.system.atomic_files import copy_file_atomically, replaced_when_written
from src.system.logger import get_logger
from src.wwise.hirc_legacy_music_patches import legacy_object_patches
from src.wwise.hirc_music_bnk import fnv1_hash
from src.wwise.hirc_switch_edits import write_path_keys
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)

# How mods and applied changes held what they change up to 1.2.4: the WEMs, a list of patches per kind and the editor's own draft next to them.
_OLD_PATCH_LISTS = ("hirc_object_patches", "hirc_node_prop_patches", "hirc_switch_edits", "hirc_bnk_edits", "hirc_patches", "hirc_playlist_patches")
# The first editor's patches wait among the others, under kinds only this module reads, until the game has their bank.
FIRST_EDITOR_TRACK, FIRST_EDITOR_PLAYLIST = "first_editor_track", "first_editor_playlist"


def _current_replacement(old: dict) -> dict:
    replacement = {"file": old.get("wem_path") or old.get("wem_file", "")}
    if old.get("is_add"):
        replacement["new"] = True
    if old.get("sound_name"):
        replacement["name"] = old["sound_name"]
    if old.get("lang_id"):
        replacement["lang_id"] = old["lang_id"]
    if old.get("loop_point_mode", "disabled") != "disabled":
        replacement["loop_point"] = old["loop_point_mode"]
    if old.get("loop_point_manual_ms"):
        replacement["loop_point_ms"] = old["loop_point_manual_ms"]
    if old.get("volume_enabled"):
        replacement["volume_db"] = old.get("volume_db", 0.0)
    elif old.get("volume_db"):
        replacement["volume_enabled"] = False
        replacement["volume_db"] = old["volume_db"]
    for name in ("date_modified", "mod_uuid"):
        if name in old:
            replacement[name] = old[name]
    return replacement


def _current_replacements(old_replacements: dict) -> dict:
    # A mod of format 2.0 or 3.0 keeps its WEMs by bank, one of 1.0 and every draft all together.
    replacements = {}
    for pck_name, entries in (old_replacements or {}).items():
        for old_key, value in entries.items():
            if old_key == "direct" or old_key.endswith(".bnk"):
                bnk_id = old_key.removesuffix(".bnk")
                if not bnk_id.isdecimal():
                    bnk_id = None
                old_by_wem_id = value
            else:
                bnk_id = value.get("bnk_id")
                wem_id = value.get("file_id") or old_key.split("|")[-1]
                old_by_wem_id = {str(wem_id): value}
            for wem_id, old in old_by_wem_id.items():
                if not wem_id.isdecimal():
                    logger.warning(f"{wem_id} of {pck_name} is no WEM id, so its replacement is left out")
                    continue
                key = replacement_key(bnk_id, wem_id)
                replacements.setdefault(pck_name, {})[key] = _current_replacement(old)
    return replacements


def current_switch_edit(old: dict) -> dict:
    # Up to 1.2.4 the keys of a path were a list of pairs, a group and its value.
    edit = dict(old)
    if "set_paths" in old:
        edit["set_paths"] = [dict(path, keys=write_path_keys(path["keys"])) for path in old["set_paths"]]
    if "remove_paths" in old:
        edit["remove_paths"] = [write_path_keys(keys) for keys in old["remove_paths"]]
    return edit


def _id_of(text: str) -> int:
    # The draft holds an event as it was typed, by its name, which Wwise hashes into its id, or by the id itself.
    return int(text) if text.isdecimal() else fnv1_hash(text)


def _current_patches(old: dict) -> list:
    # Each change stood in its list once per bank that takes it, and again in the draft in the bank it was made in.
    # So a change of the lists is one patch with all its banks, and the draft tells which of them comes first.
    draft = old.get("hirc_editor_draft") or {}
    states = draft.get("states") or {}
    patch_by_content = {}

    def patch_of(patch) -> dict:
        content = json.dumps(patch, sort_keys=True)
        return patch_by_content.setdefault(content, dict(patch, bnks=[]))

    def add_bnk(patch, group):
        bnk = [group.get("pck_name") or "", int(group["bnk_id"])]
        if "mod_uuid" in group:
            patch["mod_uuid"] = group["mod_uuid"]
        patch = patch_of(patch)
        if bnk not in patch["bnks"]:
            patch["bnks"].append(bnk)

    def put_first(patch, bnk):
        # A bank the lists name in another pck since, as after a relink, is left out.
        if bnk in patch["bnks"]:
            patch["bnks"].remove(bnk)
        elif patch["bnks"]:
            return
        patch["bnks"].insert(0, bnk)

    def props_patch(edit) -> dict:
        patch = {"kind": "props", "type": edit["type"], "id": edit["id"], "set": [], "remove": [], "fields": {}}
        for name in ("set", "remove", "fields"):
            if edit.get(name):
                patch[name] = edit[name]
        return patch

    def object_patch(patch) -> dict:
        if patch["kind"] == "switch":
            fields = current_switch_edit(patch["edits"])
        else:
            fields = patch["fields"]
        return {"kind": patch["kind"], "id": patch["id"], "fields": fields}

    for group in old.get("hirc_object_patches") or []:
        for patch in group["objects"]:
            add_bnk(object_patch(patch), group)
    for group in old.get("hirc_node_prop_patches") or []:
        for edit in group["objects"]:
            add_bnk(props_patch(edit), group)
    for group in old.get("hirc_switch_edits") or []:
        for edit in group["objects"]:
            fields = {name: value for name, value in edit.items() if name != "id"}
            add_bnk({"kind": "switch", "id": edit["id"], "fields": current_switch_edit(fields)}, group)
    for bnk in draft.get("bnks") or []:
        for patch in bnk["patches"]:
            put_first(patch_of(object_patch(patch)), [bnk["pck"], int(bnk["bnk"])])
    for edit in draft.get("objects") or []:
        pck_name, bnk_id = edit["key"].rsplit(":", 1)
        patch = patch_of(props_patch(edit))
        put_first(patch, [pck_name, int(bnk_id)])
        if "owner" in edit:
            patch["owner"] = edit["owner"]

    state_ids_by_group_id = {}
    for state_group in states.get("groups") or []:
        state_ids_by_group_id[state_group["id"]] = [state["id"] for state in state_group["states"]]
    next_to_id_by_event_id = {}
    for trigger in states.get("triggers") or []:
        if trigger["next_to"]:
            next_to_id_by_event_id[_id_of(trigger["event"])] = _id_of(trigger["next_to"])
    for edit in old.get("hirc_bnk_edits") or []:
        for group_id in edit.get("register_state_groups") or []:
            add_bnk({"kind": "state_group", "id": group_id, "states": state_ids_by_group_id.get(group_id, [])}, edit)
        for action in edit.get("event_actions") or []:
            event_id = action["event_id"]
            trigger = {"kind": "trigger", "id": event_id, "group_id": action["group_id"], "state_id": action["state_id"],
                       "new": action.get("create", False), "next_to": next_to_id_by_event_id.get(event_id, 0)}
            add_bnk(trigger, edit)
    # Applied changes keep the first editor's tracks under a name of their own.
    for patch in (old.get("hirc_patches") or []) + (old.get("hirc_track_patches") or []):
        add_bnk({"kind": FIRST_EDITOR_TRACK, "id": patch["track_obj_id"], "fields": patch}, patch)
    for patch in old.get("hirc_playlist_patches") or []:
        add_bnk({"kind": FIRST_EDITOR_PLAYLIST, "id": patch["playlist_obj_id"], "fields": patch}, patch)
    return list(patch_by_content.values())


def legacy_mod_metadata(metadata: dict):
    # What a mod of format 1.0 to 3.0 changes, the way the app keeps it now, or None when it holds no change of theirs.
    if "replacements" not in metadata and not any(metadata.get(name) for name in _OLD_PATCH_LISTS):
        return None
    draft = metadata.get("hirc_editor_draft") or {}
    states = draft.get("states") or {}
    names = dict(states.get("names") or {})
    for group in states.get("groups") or []:
        names[str(group["id"])] = group["name"]
        for state in group["states"]:
            names[str(state["id"])] = state["name"]
    replacements = _current_replacements(metadata.get("replacements"))
    for bnk in draft.get("bnks") or []:
        for source in bnk["added"]:
            added = replacements.get(source["pck"], {}).get(str(source["id"]))
            if added is not None:
                added["ms"] = source["ms"]
    current = page_changes(replacements, _current_patches(metadata))
    current["names"] = names
    for name, value in metadata.items():
        if name not in _OLD_PATCH_LISTS and name not in ("replacements", "hirc_editor_draft", "format_version"):
            current[name] = value
    return current


def upgrade_installed_mods(mod_config: dict) -> bool:
    upgraded = False
    for mod_info in mod_config.get("installed_mods", {}).values():
        metadata = mod_info.get("metadata") or {}
        if "hirc" not in metadata:
            mod_info["metadata"] = legacy_mod_metadata(metadata) or dict(metadata, names={}, **page_changes())
            upgraded = True
    return upgraded


def upgrade_applied_changes(game_id):
    applied = load_applied_changes(game_id)
    old_pages = [page for page in PAGES if "hirc_object_patches" in applied[page]]
    if not old_pages:
        return
    for page in old_pages:
        old = applied[page]
        applied[page] = page_changes(_current_replacements(old["replacements"]), _current_patches(old))
    for patch in applied[MOD_MANAGER]["hirc"]:
        # The rebuild tells a mod's patches from the editor's by the mod they name.
        patch.setdefault("mod_uuid", "")
    save_applied_changes(game_id, applied)
    logger.info(f"Brought the applied changes of {game_id} to today's layout")


def upgrade_browser_draft(game_id):
    draft_file = get_game_browser_changes_file(game_id)
    if not draft_file.exists():
        return
    try:
        draft = json.loads(draft_file.read_text(encoding="utf-8"))
    except ValueError:
        # The Browser says so when it opens it.
        return
    is_old = False
    for entries in draft.values():
        is_old = is_old or any("wem_path" in replacement for replacement in entries.values())
    if not is_old:
        return
    with replaced_when_written(draft_file) as partial_draft:
        partial_draft.write_text(json.dumps(_current_replacements(draft), indent=2), encoding="utf-8")
    logger.info(f"Brought the Browser's draft of {game_id} to today's layout")


def upgrade_legacy_state_of_every_game():
    # At the start, before any page reads a game's state; each game looks only in its own Persistent folder.
    settings = load_settings()
    for game in get_supported_games():
        _, persistent_key = get_audio_settings_keys(game.id)
        try:
            upgrade_applied_changes(game.id)
            upgrade_browser_draft(game.id)
            migrate_legacy_mod_tracker(game.id)
            record_mods_already_applied(game.id)
            if settings.get(persistent_key):
                move_legacy_patch_backups(Path(settings[persistent_key]), game)
        except Exception as e:
            logger.error(f"Upgrading the old data of {game.id} failed: {e}")


def upgrade_legacy_game_state(game_id, streaming_root, persistent_root):
    # Before every Apply reads what the pages applied, for a game folder set after the start.
    # The first editor's patches stored with the applied mods are converted only here, on the Apply's worker, since converting reads the banks.
    upgrade_applied_changes(game_id)
    migrate_legacy_mod_tracker(game_id)
    if persistent_root:
        move_legacy_patch_backups(Path(persistent_root), get_game(game_id))
        try:
            adopt_old_root_copies(Path(persistent_root), get_game(game_id))
        except Exception as e:
            logger.error(f"Sorting out the copies an older audio root left failed: {e}")
        # A failed sweep of what older builds left must not stop the Apply.
        try:
            remove_misplaced_copies(game_id, Path(streaming_root), Path(persistent_root))
        except Exception as e:
            logger.error(f"Misplaced-copy sweep failed: {e}")
        try:
            relocate_orphan_sidecars(get_game(game_id), Path(streaming_root), Path(persistent_root))
        except Exception as e:
            logger.error(f"Sidecar relocation failed: {e}")
        try:
            record_old_overlays(game_id, Path(streaming_root), Path(persistent_root))
        except Exception as e:
            logger.error(f"Recording the overlays of an older XXAR failed: {e}")
    applied = load_applied_changes(game_id)
    if _convert_first_editor_patches(applied[MOD_MANAGER]["hirc"], Path(streaming_root), get_game(game_id)):
        for patch in applied[MOD_MANAGER]["hirc"]:
            patch.setdefault("mod_uuid", "")
        save_applied_changes(game_id, applied)


def remove_misplaced_copies(game_id, streaming_root: Path, persistent_root: Path, manifest=None):
    # Old builds wrote resolver targets at the audio-root level and promotion then adopted them.
    # Deletes a root-level pck only when the manifest skips it there, lists its name under a subfolder, and that original exists on disk.
    if manifest is None:
        manifest = load_manifest_md5s(streaming_root)
    if not manifest:
        return 0
    game = get_game(game_id)
    subfolder_rels = {}
    for rel_key in manifest:
        if "/" in rel_key:
            subfolder_rels.setdefault(Path(rel_key).name, []).append(rel_key)
    removed = 0
    for root in (streaming_root, persistent_root):
        if not root.is_dir():
            continue
        for pck in root.glob("*.pck"):
            if game.is_protected_pck(pck.name) or pck.name in manifest:
                continue
            true_rels = subfolder_rels.get(pck.name, [])
            if not any((streaming_root / r).is_file() for r in true_rels):
                continue
            try:
                pck.chmod(0o644)
                pck.unlink()
                removed += 1
                logger.info(f"Removed misplaced {pck} (original lives at {true_rels[0]})")
            except Exception as e:
                logger.error(f"Failed to remove misplaced {pck.name}: {e}")
    return removed


def relocate_orphan_sidecars(game, streaming_root, persistent_root):
    # Earlier promotions moved the pck but stranded its .hash in Persistent; reunite them.
    moved = 0
    for h in persistent_root.rglob("*.hash"):
        parsed = parse_hash_sidecar(h.name)
        if not parsed:
            continue
        pck_name = parsed[0]
        if game.is_protected_pck(pck_name) or (h.parent / pck_name).exists():
            continue
        try:
            rel_folder = h.parent.relative_to(persistent_root)
        except ValueError:
            continue
        s_folder = streaming_root / rel_folder
        if not (s_folder / pck_name).is_file():
            continue
        moved += reunite_sidecars(s_folder, h.parent, pck_name)
    return moved


def record_old_overlays(game_id, streaming_root: Path, persistent_root: Path):
    # Up to 1.1.6 XXAR recorded only the pcks of its loop and HIRC steps, and none of those it rebuilt for replacements.
    # Recording the ones the pages still have in the game lets the cleanup take them out like any other overlay.
    applied = load_applied_changes(game_id)
    overlays = []
    for page in PAGES:
        for pck_name, entries in applied[page]["replacements"].items():
            _, overlay = locate_pck_paths(streaming_root, persistent_root, pck_name, entries=entries)
            if overlay is not None and overlay.is_file():
                overlays.append(overlay)
    record_written_overlays(game_id, persistent_root, overlays)


def _tracker_entries(tracker_file: Path, keep_entry) -> dict:
    # A tracker that is not valid JSON counts as empty, while one the disk will not read raises, so the migration waits for a later start.
    try:
        tracker = json.loads(tracker_file.read_text(encoding="utf-8"))
    except ValueError as e:
        logger.error(f"{tracker_file} is not valid JSON, so it migrates empty: {e}")
        return {}
    entries_by_pck = {}
    for pck_name, entries in (tracker or {}).items():
        for replacement_key, replacement in (entries or {}).items():
            if isinstance(replacement, dict) and keep_entry(replacement):
                entries_by_pck.setdefault(pck_name, {})[replacement_key] = replacement
    return entries_by_pck


def migrate_legacy_mod_tracker(game_id):
    # Up to 1.1.6 mod_tracker.json held both the mods the Mod Manager applied and the Browser's staged replacements.
    mod_manager_tracker = resolve_mod_library_dir(game_id) / "mod_tracker.json"
    browser_tracker = get_game_mod_tracker_file(game_id)
    if not mod_manager_tracker.exists() and not browser_tracker.exists():
        return
    try:
        mod_manager_entries = None
        if mod_manager_tracker.exists():
            mod_manager_entries = _tracker_entries(mod_manager_tracker, lambda replacement: replacement.get("source") == "mod_manager")
        browser_entries = None
        if browser_tracker.exists():
            browser_entries = _tracker_entries(browser_tracker, lambda replacement: replacement.get("source") != "mod_manager")
    except OSError as e:
        logger.error(f"mod_tracker.json of {game_id} could not be read, so it stays for a later start: {e}")
        return
    applied = load_applied_changes(game_id)
    if mod_manager_entries is not None:
        applied[MOD_MANAGER]["replacements"] = _current_replacements(mod_manager_entries)
    if browser_entries is not None:
        applied[BROWSER]["replacements"] = _current_replacements(browser_entries)
        draft_file = get_game_browser_changes_file(game_id)
        if not draft_file.exists():
            with replaced_when_written(draft_file) as partial_draft:
                partial_draft.write_text(json.dumps(_current_replacements(browser_entries), indent=2), encoding="utf-8")
    save_applied_changes(game_id, applied)
    for tracker_file in {mod_manager_tracker, browser_tracker}:
        tracker_file.unlink(missing_ok=True)
    logger.info(f"Split mod_tracker.json of {game_id} into the Mod Manager's and the Browser's applied changes")


def record_mods_already_applied(game_id):
    # Older builds applied mods without noting which, but each WEM they put in the game sits in the folder of its mod.
    if applied_mods_file(game_id).exists():
        return
    mods_dir = resolve_mod_library_dir(game_id) / "mods"
    mod_uuids = set()
    for replacements in load_applied_changes(game_id)[MOD_MANAGER]["replacements"].values():
        for replacement in replacements.values():
            wem_path = Path(replacement["file"])
            if wem_path.is_relative_to(mods_dir):
                mod_uuids.add(wem_path.relative_to(mods_dir).parts[0])
    for metadata_file in mods_dir.glob("*/metadata.json"):
        metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
        if metadata.get("hirc_patches") or metadata.get("hirc_playlist_patches"):
            mod_uuids.discard(metadata_file.parent.name)
    if mod_uuids:
        save_applied_mod_uuids(game_id, mod_uuids)


def move_legacy_patch_backups(persistent_root: Path, game) -> int:
    # Older versions kept the pristine Patch.pck and Hotfix.pck next to the live files, where the game's wipes of Persistent took them.
    # A copy that does not match the game's tag of the current original goes, since restoring it would make the game download its files again.
    current_tag_by_override = patch_backup.listed_override_tags(persistent_root, game)
    moved = 0
    for old_backup in persistent_root.rglob(f"*{patch_backup.BACKUP_SUFFIX}"):
        live_pck = old_backup.with_suffix("")
        if not game.is_protected_pck(live_pck.name):
            continue
        try:
            live_rel = live_pck.relative_to(persistent_root).as_posix()
            current_tag = current_tag_by_override.get(live_rel)
            if current_tag is not None and xxh64_tag(old_backup) != current_tag:
                old_backup.chmod(0o644)
                old_backup.unlink()
                logger.info(f"Removed the legacy backup {old_backup.name}, which is not the current original")
                continue
            if not patch_backup.store_backup_copy(old_backup, live_pck, persistent_root, game):
                continue
            old_backup.chmod(0o644)
            old_backup.unlink()
            moved += 1
            logger.info(f"Migrated legacy backup {old_backup.name} into the state dir")
        except Exception as e:
            logger.error(f"Failed to migrate legacy backup {old_backup.name}: {e}")
    return moved


def adopt_old_root_copies(persistent_root: Path, game) -> int:
    # Backups taken and copies restored under an older audio root fill the slot of the override they match, or are removed.
    listed = patch_backup.listed_override_tags(persistent_root, game)
    if not listed:
        return 0
    root = patch_backup.backup_root(game.id)
    ledger = patch_backup.load_ledger(game.id)
    loaded_ledger = dict(ledger)
    strays = []
    for bfile in list(root.rglob(f"*{patch_backup.BACKUP_SUFFIX}")) if root.exists() else []:
        relative_path = bfile.relative_to(root)
        rel_key = relative_path.with_name(relative_path.name[:-len(patch_backup.BACKUP_SUFFIX)]).as_posix()
        if rel_key not in listed:
            ledger.pop(rel_key, None)
            strays.append(bfile)
    for pck in persistent_root.rglob("*.pck"):
        if game.is_protected_pck(pck.name) and pck.relative_to(persistent_root).as_posix() not in listed:
            strays.append(pck)
    adopted = 0
    for stray in strays:
        try:
            owner_rel = _adopt_pristine_copy(stray, listed, persistent_root, game, ledger)
            if owner_rel:
                adopted += 1
                logger.info(f"Kept the stray copy {stray} as the original of {owner_rel}")
                continue
            stray.chmod(0o644)
            stray.unlink()
            logger.info(f"Removed the stray copy {stray}")
        except OSError as e:
            logger.error(f"Failed to sort out the stray copy {stray}: {e}")
    if ledger != loaded_ledger:
        patch_backup.save_ledger(game.id, ledger)
    return adopted


def _adopt_pristine_copy(copy_path, listed, persistent_root, game, ledger):
    # Moves a copy into the backup slot of the override whose current tag its content hashes to.
    # A slot whose backup is not the current original counts as empty, since the check of the backups comes later in the Apply and drops it.
    tag = xxh64_tag(copy_path)
    for rel_key, current_tag in listed.items():
        slot = patch_backup.backup_path(persistent_root / rel_key, persistent_root, game.id)
        if current_tag != tag or (slot.exists() and ledger.get(rel_key) == current_tag):
            continue
        # The stray copy goes only once the slot holds all of it, like a legacy backup.
        slot.parent.mkdir(parents=True, exist_ok=True)
        copy_path.chmod(0o644)
        copy_file_atomically(copy_path, slot)
        copy_path.unlink()
        ledger[rel_key] = tag
        return rel_key
    return None


def convert_first_editor_mod(metadata: dict, streaming_root, game) -> int:
    # The mod's added WEMs are marked first, while its patches still name them.
    marked = _mark_first_editor_adds(metadata, streaming_root)
    return marked + _convert_first_editor_patches(metadata["hirc"], streaming_root, game)


def _mark_first_editor_adds(metadata: dict, streaming_root) -> int:
    # The WEMs a first-editor mod remaps its tracks to are its own, yet some made with XXAR 1.1.4 carry them without saying they are new.
    # One the game does not hold becomes an add, so "Import for Editing" brings it in and the apply moves it if the game ever takes its id.
    remapped_ids = set()
    for patch in metadata["hirc"]:
        if patch["kind"] == FIRST_EDITOR_TRACK:
            for remap in patch["fields"].get("source_remaps") or []:
                remapped_ids.add(remap.get("new_source_id"))
    if not remapped_ids or not streaming_root:
        return 0
    new_ids = remapped_ids - get_original_id_index(Path(streaming_root))
    marked = 0
    for files in metadata["replacements"].values():
        for key, replacement in files.items():
            _, wem_id = split_replacement_key(key)
            if wem_id in new_ids and not replacement.get("new"):
                replacement["new"] = True
                marked += 1
    return marked


def _convert_first_editor_patches(patches: list, streaming_root, game) -> int:
    # The converted patches follow the list's own, as the first editor's applied on top of them.
    track_patches = [patch["fields"] for patch in patches if patch["kind"] == FIRST_EDITOR_TRACK]
    playlist_patches = [patch["fields"] for patch in patches if patch["kind"] == FIRST_EDITOR_PLAYLIST]
    if not (track_patches or playlist_patches) or not streaming_root or not Path(streaming_root).exists():
        return 0
    try:
        converted_patches, left_patches = first_editor_object_patches(track_patches, playlist_patches, Path(streaming_root), game)
    except Exception:
        logger.exception("The first editor's patches could not be converted, so they stay for a later try")
        return 0
    converted = len(track_patches) + len(playlist_patches) - len(left_patches)
    if not converted:
        return 0
    kept_patches = []
    for patch in patches:
        is_first_editors = patch["kind"] in (FIRST_EDITOR_TRACK, FIRST_EDITOR_PLAYLIST)
        if not is_first_editors or patch["fields"] in left_patches:
            kept_patches.append(patch)
    patches[:] = kept_patches + converted_patches
    return converted


def first_editor_object_patches(track_patches: list, playlist_patches: list, streaming_root: Path, game) -> tuple:
    patches_by_bnk_id = defaultdict(lambda: ([], []))
    for patch in track_patches:
        patches_by_bnk_id[int(patch["bnk_id"])][0].append(patch)
    for patch in playlist_patches:
        patches_by_bnk_id[int(patch["bnk_id"])][1].append(patch)
    patches, left_patches = [], []
    for bnk_id, (bnk_track_patches, bnk_playlist_patches) in patches_by_bnk_id.items():
        found = _original_bnk(streaming_root, [patch.get("pck_name") for patch in bnk_track_patches + bnk_playlist_patches], bnk_id, game)
        if found is None:
            logger.warning(f"Bank {bnk_id} of the first editor's patches is in no pck of the game now, so they wait")
            left_patches += bnk_track_patches + bnk_playlist_patches
            continue
        pck_name, bnk_bytes = found
        for patch in legacy_object_patches(bnk_bytes, bnk_track_patches, bnk_playlist_patches):
            patches.append(dict(patch, bnks=[[pck_name, bnk_id]]))
    return patches, left_patches


def _original_bnk(streaming_root: Path, named_pcks: list, bnk_id: int, game):
    for pck_path in bnk_pcks(streaming_root, named_pcks, game):
        try:
            indexer = PCKIndexer(str(pck_path))
            bnk = next((entry for entry in indexer.build_index().get("bnks") or [] if entry["id"] == bnk_id), None)
            if bnk is not None:
                return pck_path.relative_to(streaming_root).as_posix(), indexer.extract_single_file(bnk_id, "bnk", bnk["lang_id"])
        except Exception:
            logger.exception(f"{pck_path.name} could not be read while looking for bank {bnk_id}")
    return None
