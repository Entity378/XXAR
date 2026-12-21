# Every Apply stores only its own page here and the game audio is rebuilt from all three, so no page removes what another put in.

import json
from pathlib import Path

from src.settings.config_manager import get_game_state_dir
from src.system.atomic_files import copy_file_atomically, replaced_when_written
from src.system.logger import get_logger

logger = get_logger(__name__)

MOD_MANAGER = "mod_manager"
BROWSER = "browser"
HIRC_EDITOR = "hirc_editor"
# The rebuild stacks the pages in this order, so on the same sound or object field the later page wins.
PAGES = (MOD_MANAGER, BROWSER, HIRC_EDITOR)
HIRC_PATCH_KEYS = ("hirc_object_patches", "hirc_node_prop_patches", "hirc_switch_edits", "hirc_bnk_edits")


def page_changes(replacements=None, hirc_object_patches=None, hirc_node_prop_patches=None, hirc_switch_edits=None, hirc_bnk_edits=None) -> dict:
    return {
        "replacements": replacements or {},
        "hirc_object_patches": hirc_object_patches or [],
        "hirc_node_prop_patches": hirc_node_prop_patches or [],
        "hirc_switch_edits": hirc_switch_edits or [],
        "hirc_bnk_edits": hirc_bnk_edits or [],
    }


def has_changes(changes: dict) -> bool:
    return any(changes["replacements"].values()) or any(changes[key] for key in HIRC_PATCH_KEYS)


def hirc_patch_groups(changes: dict) -> list:
    # The patch groups of every kind as the same dicts, so a caller that moves one to another pck moves it in the changes.
    return [group for key in HIRC_PATCH_KEYS for group in changes.get(key) or []]


def _applied_changes_file(game_id) -> Path:
    return get_game_state_dir(game_id) / "applied_changes.json"


def applied_hirc_editor_wem_dir(game_id) -> Path:
    return get_game_state_dir(game_id) / "applied_hirc_editor_wems"


def load_applied_changes(game_id) -> dict:
    try:
        stored = json.loads(_applied_changes_file(game_id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        stored = {}
    except (OSError, ValueError) as e:
        logger.error(f"Could not read what each page applied, starting from none: {e}")
        stored = {}
    applied = {}
    for page in PAGES:
        applied[page] = page_changes()
        applied[page].update(stored.get(page) or {})
    return applied


def save_applied_changes(game_id, applied: dict):
    target = _applied_changes_file(game_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    with replaced_when_written(target) as partial_file:
        partial_file.write_text(json.dumps(applied, indent=1), encoding="utf-8")


def applied_mods_file(game_id) -> Path:
    return get_game_state_dir(game_id) / "applied_mods.json"


def load_applied_mod_uuids(game_id) -> set:
    try:
        return set(json.loads(applied_mods_file(game_id).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def save_applied_mod_uuids(game_id, mod_uuids):
    with replaced_when_written(applied_mods_file(game_id)) as partial_file:
        partial_file.write_text(json.dumps(sorted(mod_uuids), indent=1), encoding="utf-8")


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
    kept_names = {f"{wem_id}.wem" for wem_id in kept_wem_ids}
    wem_dir = applied_hirc_editor_wem_dir(game_id)
    for stored_path in wem_dir.glob("*.wem"):
        if stored_path.name not in kept_names:
            stored_path.unlink(missing_ok=True)
