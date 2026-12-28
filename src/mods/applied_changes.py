# Every Apply stores only its own page here and the game audio is rebuilt from all three, so no page removes what another put in.

import json
import shutil
from pathlib import Path

from src.mods.game_audio_lists import xxh64_tag
from src.mods.persistent_originals import load_written_overlays, overlays_left_in_game
from src.settings.config_manager import get_game_state_dir
from src.system.atomic_files import replaced_when_written, when_free
from src.system.logger import get_logger

logger = get_logger(__name__)

MOD_MANAGER = "mod_manager"
BROWSER = "browser"
HIRC_EDITOR = "hirc_editor"
# The rebuild stacks the pages in this order, so what two pages change apart goes to the later one.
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


def applied_wem_dir(game_id) -> Path:
    return get_game_state_dir(game_id) / "applied_wems"


def load_applied_changes(game_id) -> dict:
    try:
        stored = json.loads(when_free(_applied_changes_file(game_id).read_text, encoding="utf-8"))
    except FileNotFoundError:
        stored = {}
    except ValueError as e:
        logger.error(f"Could not read what each page applied, starting from none: {e}")
        stored = {}
    applied = {}
    for page in PAGES:
        applied[page] = page_changes()
        applied[page].update(stored.get(page) or {})
    return applied


def changes_in_game(game_id, page) -> bool:
    if load_written_overlays(game_id) and not overlays_left_in_game(game_id):
        return False
    return has_changes(load_applied_changes(game_id)[page])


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


def _applied_replacements(applied: dict):
    for page in PAGES:
        for entries in applied[page]["replacements"].values():
            yield from entries.values()


def store_applied_wems(game_id, applied: dict):
    # The pages keep copies of what they applied, since a mod can leave the library and a draft goes on changing.
    wem_dir = applied_wem_dir(game_id)
    wem_dir.mkdir(parents=True, exist_ok=True)
    for replacement in _applied_replacements(applied):
        wem_path = Path(replacement["wem_path"])
        if wem_path.parent == wem_dir or not wem_path.is_file():
            continue
        stored_path = wem_dir / f"{xxh64_tag(wem_path)}.wem"
        if not stored_path.exists():
            with replaced_when_written(stored_path) as partial_wem:
                shutil.copyfile(wem_path, partial_wem)
        replacement["wem_path"] = str(stored_path)


def prune_applied_wems(game_id, applied: dict):
    used_names = {Path(replacement["wem_path"]).name for replacement in _applied_replacements(applied)}
    for stored_path in applied_wem_dir(game_id).glob("*.wem"):
        if stored_path.name not in used_names:
            stored_path.unlink(missing_ok=True)
