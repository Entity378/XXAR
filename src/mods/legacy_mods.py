# Old data is brought to today's layout where it comes in, so the rest of the app never meets it; with nothing old, each part stops at its first check.

import copy
import json
from collections import defaultdict
from pathlib import Path

from src.games.game_registry import get_audio_settings_keys, get_game, get_supported_games
from src.mods import patch_backup
from src.mods.applied_changes import BROWSER, MOD_MANAGER, load_applied_changes, save_applied_changes
from src.mods.hirc_mod_apply import bank_pcks
from src.mods.original_id_index import get_original_id_index
from src.settings.config_manager import get_game_browser_changes_file, get_game_mod_tracker_file, load_settings, resolve_mod_library_dir
from src.system.logger import get_logger
from src.wwise.legacy_music_patches import legacy_object_patches
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)


def upgrade_legacy_state_of_every_game():
    # At the start, before any page reads a game's state; each game looks only in its own Persistent folder.
    settings = load_settings()
    for game in get_supported_games():
        _, persistent_key = get_audio_settings_keys(game.id)
        migrate_legacy_mod_tracker(game.id)
        if settings.get(persistent_key):
            move_legacy_patch_backups(Path(settings[persistent_key]), game)


def upgrade_legacy_game_state(game_id, streaming_root, persistent_root):
    # Before every Apply reads what the pages applied, for a game folder set after the start.
    # The first editor's patches stored with the applied mods are converted only here, on the Apply's worker, since converting reads the banks.
    migrate_legacy_mod_tracker(game_id)
    if persistent_root:
        move_legacy_patch_backups(Path(persistent_root), get_game(game_id))
    applied = load_applied_changes(game_id)
    if _convert_first_editor_patches(applied[MOD_MANAGER], "hirc_track_patches", "hirc_playlist_patches", Path(streaming_root), get_game(game_id)):
        save_applied_changes(game_id, applied)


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
    applied = load_applied_changes(game_id)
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


def move_legacy_patch_backups(persistent_root: Path, game) -> int:
    # Older versions kept the pristine Patch.pck and Hotfix.pck next to the live files, where the game's wipes of Persistent took them.
    if not persistent_root.exists():
        return 0
    moved = 0
    for old_backup in persistent_root.rglob(f"*{patch_backup.BACKUP_SUFFIX}"):
        live_pck = old_backup.with_name(old_backup.name[:-len(patch_backup.BACKUP_SUFFIX)])
        if not game.is_protected_pck(live_pck.name):
            continue
        try:
            if not patch_backup.store_backup_copy(old_backup, live_pck, persistent_root, game):
                continue
            old_backup.chmod(0o644)
            old_backup.unlink()
            moved += 1
            logger.info(f"[Patch Backup] Migrated legacy backup {old_backup.name} into the state dir")
        except Exception as e:
            logger.error(f"[Patch Backup] Failed to migrate legacy backup {old_backup.name}: {e}")
    return moved


def convert_first_editor_mod(metadata: dict, streaming_root, game) -> int:
    # The mod's added WEMs are marked first, while its patches still name them.
    marked = mark_first_editor_adds(metadata, streaming_root)
    return marked + _convert_first_editor_patches(metadata, "hirc_patches", "hirc_playlist_patches", streaming_root, game)


def mark_first_editor_adds(metadata: dict, streaming_root) -> int:
    # The WEMs a first-editor mod remaps its tracks to are its own, yet some made with XXAR 1.1.4 carry them without is_add.
    # One the game does not hold becomes an add, so "Import for Editing" brings it in and the apply moves it if the game ever takes its id.
    remapped_ids = {remap["new_source_id"] for patch in metadata.get("hirc_patches") or [] for remap in patch.get("source_remaps") or []
                    if isinstance(remap.get("new_source_id"), int)}
    if not remapped_ids or metadata.get("format_version") not in ("2.0", "3.0") or not streaming_root:
        return 0
    new_ids = remapped_ids - get_original_id_index(Path(streaming_root))
    marked = 0
    for bnk_entries in (metadata.get("replacements") or {}).values():
        for files in bnk_entries.values():
            for file_id, info in files.items():
                if str(file_id).isdigit() and int(file_id) in new_ids and not info.get("is_add"):
                    info["is_add"] = True
                    marked += 1
    return marked


def _convert_first_editor_patches(holder: dict, track_key: str, playlist_key: str, streaming_root, game) -> int:
    # The converted groups follow the holder's own object patches, as the first editor's patches applied on top of them.
    track_patches, playlist_patches = holder.get(track_key) or [], holder.get(playlist_key) or []
    if not (track_patches or playlist_patches) or not streaming_root or not Path(streaming_root).exists():
        return 0
    try:
        groups, left_track_patches, left_playlist_patches = first_editor_object_patches(track_patches, playlist_patches, Path(streaming_root), game)
    except Exception:
        logger.exception("[Legacy mods] The first editor's patches could not be converted, so they stay for a later try")
        return 0
    converted = len(track_patches) + len(playlist_patches) - len(left_track_patches) - len(left_playlist_patches)
    if not converted:
        return 0
    holder["hirc_object_patches"] = (holder.get("hirc_object_patches") or []) + groups
    for key, left in ((track_key, left_track_patches), (playlist_key, left_playlist_patches)):
        if left:
            holder[key] = left
        else:
            holder.pop(key, None)
    return converted


def first_editor_object_patches(track_patches: list, playlist_patches: list, streaming_root: Path, game) -> tuple:
    patches_by_bnk_id = defaultdict(lambda: ([], []))
    for patch in track_patches:
        patches_by_bnk_id[int(patch["bnk_id"])][0].append(patch)
    for patch in playlist_patches:
        patches_by_bnk_id[int(patch["bnk_id"])][1].append(patch)
    groups, left_track_patches, left_playlist_patches = [], [], []
    for bnk_id, (bank_track_patches, bank_playlist_patches) in patches_by_bnk_id.items():
        found = _original_bank(streaming_root, [patch.get("pck_name") for patch in bank_track_patches + bank_playlist_patches], bnk_id, game)
        if found is None:
            logger.warning(f"[Legacy mods] bnk {bnk_id} of the first editor's patches is in no pck of the game now, so they wait")
            left_track_patches += bank_track_patches
            left_playlist_patches += bank_playlist_patches
            continue
        pck_name, content = found
        objects = legacy_object_patches(content, bank_track_patches, bank_playlist_patches)
        if objects:
            groups.append({"pck_name": pck_name, "bnk_id": bnk_id, "objects": objects})
    return groups, left_track_patches, left_playlist_patches


def _original_bank(streaming_root: Path, named_pcks: list, bnk_id: int, game):
    for pck_path in bank_pcks(streaming_root, named_pcks, game):
        try:
            indexer = PCKIndexer(str(pck_path))
            bank = next((entry for entry in indexer.build_index().get("banks") or [] if entry["id"] == bnk_id), None)
            if bank is not None:
                return pck_path.relative_to(streaming_root).as_posix(), indexer.extract_single_file(bnk_id, "bnk", bank["lang_id"])
        except Exception:
            logger.exception(f"[Legacy mods] {pck_path.name} could not be read while looking for bnk {bnk_id}")
    return None
