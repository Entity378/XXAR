# What each page has put in the game: the Mod Manager its mods, the Browser its replacements and the HIRC editor its draft.
# Every Apply stores only its own page here and the game audio is rebuilt from all three, so no page removes what another put in.

import copy
import json
from pathlib import Path

from src.settings.config_manager import (
    get_game_browser_changes_file,
    get_game_mod_tracker_file,
    get_game_state_dir,
    resolve_mod_library_dir,
)
from src.system.atomic_files import copy_file_atomically, replaced_when_written
from src.system.logger import get_logger

logger = get_logger(__name__)

MOD_MANAGER = "mod_manager"
BROWSER = "browser"
HIRC_EDITOR = "hirc_editor"
# The rebuild stacks the pages in this order, so on the same sound or object field the later page wins.
PAGES = (MOD_MANAGER, BROWSER, HIRC_EDITOR)
HIRC_PATCH_KEYS = ("hirc_track_patches", "hirc_playlist_patches", "hirc_object_patches", "hirc_node_prop_patches", "hirc_bank_edits")


def page_changes(replacements=None, hirc_track_patches=None, hirc_playlist_patches=None, hirc_object_patches=None, hirc_node_prop_patches=None,
                 hirc_bank_edits=None) -> dict:
    # Replacements are keyed by pck and tracker key like mod_tracker.json, the HIRC patches are the lists apply_hirc_patches takes.
    return {
        "replacements": replacements or {},
        "hirc_track_patches": hirc_track_patches or [],
        "hirc_playlist_patches": hirc_playlist_patches or [],
        "hirc_object_patches": hirc_object_patches or [],
        "hirc_node_prop_patches": hirc_node_prop_patches or [],
        "hirc_bank_edits": hirc_bank_edits or [],
    }


def has_changes(changes: dict) -> bool:
    return any(changes["replacements"].values()) or any(changes[key] for key in HIRC_PATCH_KEYS)


def _applied_changes_file(game_id) -> Path:
    return get_game_state_dir(game_id) / "applied_changes.json"


def applied_hirc_editor_wem_dir(game_id) -> Path:
    return get_game_state_dir(game_id) / "applied_hirc_editor_wems"


def _read_applied_changes(game_id) -> dict:
    try:
        stored = json.loads(_applied_changes_file(game_id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        stored = {}
    except (OSError, ValueError) as e:
        logger.error(f"[Applied changes] Could not read what each page applied, starting from none: {e}")
        stored = {}
    return {page: {**page_changes(), **(stored.get(page) or {})} for page in PAGES}


def load_applied_changes(game_id) -> dict:
    migrate_legacy_mod_tracker(game_id)
    return _read_applied_changes(game_id)


def save_applied_changes(game_id, applied: dict):
    # Written through a partial file, so a crash mid-write never leaves half a record of what is in the game.
    target = _applied_changes_file(game_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    with replaced_when_written(target) as partial_file:
        partial_file.write_text(json.dumps(applied, indent=1), encoding="utf-8")


def _tracker_entries(tracker_file: Path, keep_entry) -> dict:
    # A tracker that is not valid JSON counts as empty, while one the disk will not read raises, so the migration waits for a later start.
    try:
        tracker = json.loads(tracker_file.read_text(encoding="utf-8"))
    except ValueError as e:
        logger.error(f"[Applied changes] {tracker_file} is not valid JSON, so it migrates empty: {e}")
        return {}
    entries_by_pck = {}
    for pck_name, entries in (tracker or {}).items():
        for tracker_key, info in (entries or {}).items():
            if isinstance(info, dict) and keep_entry(info):
                entries_by_pck.setdefault(pck_name, {})[tracker_key] = info
    return entries_by_pck


def migrate_legacy_mod_tracker(game_id):
    # Up to 1.1.6 mod_tracker.json held both the mods the Mod Manager applied and the Browser's staged replacements.
    # The Browser's part becomes its draft, both parts count as applied, and the old file goes.
    mod_manager_tracker = resolve_mod_library_dir(game_id) / "mod_tracker.json"
    browser_tracker = get_game_mod_tracker_file(game_id)
    if not mod_manager_tracker.exists() and not browser_tracker.exists():
        return
    try:
        mod_manager_entries = _tracker_entries(mod_manager_tracker, lambda info: info.get("source") == "mod_manager") if mod_manager_tracker.exists() else None
        browser_entries = _tracker_entries(browser_tracker, lambda info: info.get("source") != "mod_manager") if browser_tracker.exists() else None
    except OSError as e:
        logger.error(f"[Applied changes] mod_tracker.json of {game_id} could not be read, so it stays for a later start: {e}")
        return
    applied = _read_applied_changes(game_id)
    if mod_manager_entries is not None:
        applied[MOD_MANAGER]["replacements"] = mod_manager_entries
    if browser_entries is not None:
        applied[BROWSER]["replacements"] = copy.deepcopy(browser_entries)
        draft_file = get_game_browser_changes_file(game_id)
        draft_file.parent.mkdir(parents=True, exist_ok=True)
        draft_file.write_text(json.dumps(browser_entries, indent=2), encoding="utf-8")
    save_applied_changes(game_id, applied)
    for tracker_file in {mod_manager_tracker, browser_tracker}:
        tracker_file.unlink(missing_ok=True)
    logger.info(f"[Applied changes] Split mod_tracker.json of {game_id} into the Mod Manager's and the Browser's applied changes")


def store_hirc_editor_wems(game_id, wem_paths_by_id: dict) -> dict:
    # The applied draft keeps copies of its added WEMs, since the draft drops a WEM file it no longer lists.
    wem_dir = applied_hirc_editor_wem_dir(game_id)
    wem_dir.mkdir(parents=True, exist_ok=True)
    stored_paths_by_id = {}
    for wem_id, wem_path in wem_paths_by_id.items():
        stored_paths_by_id[wem_id] = wem_dir / f"{wem_id}.wem"
        copy_file_atomically(wem_path, stored_paths_by_id[wem_id])
    return stored_paths_by_id


def prune_hirc_editor_wems(game_id, kept_wem_ids):
    # Once an Apply is stored, the copies of WEMs its draft no longer adds go.
    kept_names = {f"{wem_id}.wem" for wem_id in kept_wem_ids}
    wem_dir = applied_hirc_editor_wem_dir(game_id)
    for stored_path in wem_dir.glob("*.wem") if wem_dir.exists() else []:
        if stored_path.name not in kept_names:
            stored_path.unlink(missing_ok=True)
