# Each rebuild starts from StreamingAssets, so whatever a page takes back leaves the game while the other pages' changes stay.

import copy
import os
from collections import Counter, defaultdict
from pathlib import Path

from src.games.game_registry import get_game
from src.mods.applied_changes import (
    BROWSER,
    HIRC_EDITOR,
    HIRC_PATCH_KEYS,
    MOD_MANAGER,
    PAGES,
    hirc_patch_groups,
    load_applied_changes,
    prune_applied_wems,
    save_applied_changes,
    store_applied_wems,
)
from src.mods.audio_browser_handler import AudioBrowserHandler
from src.mods.hirc_conflicts import hirc_conflicts, separate_state_groups, settled_patches
from src.mods.hirc_mod_apply import apply_hirc_patches, named_patch_bnks
from src.mods.legacy_mods import upgrade_legacy_game_state
from src.mods.mod_relinker import GameAudioIndex, relink_hirc_patches, relink_replacements
from src.mods.original_id_index import allocate_free_ids, build_override_id_index, get_original_id_index
from src.mods.override_pck_patcher import patch_override_pcks
from src.mods.patch_target_resolver import (
    add_streamed_duplicates,
    build_duplicate_index,
    canonicalize_pck_keys,
    host_override_patch_groups,
    install_whole_patch_bnks,
    override_music_track_bnks,
    pcks_with_copy,
    resolve_and_extract,
    sound_key,
    streamed_wem_pcks,
    whole_override_bnks,
)
from src.mods.persistent_originals import cleanup_persistent_overlay, locate_pck_paths, record_written_overlays
from src.mods.replacement_keys import replacement_key, replacement_wem_id
from src.settings.config_manager import get_game_state_dir
from src.system.atomic_files import remove_partial_files, replaced_when_written, when_free
from src.system.filesystem_errors import exists_or_raise
from src.system.localization import localized, translatable
from src.system.logger import get_logger
from src.wwise.hirc_bnk_edits import patched_with_override
from src.wwise.hirc_music_bnk import patch_source_ids, rename_patch_sources
from src.wwise.pck_packer import PCKPacker

logger = get_logger(__name__)


# What the user's changes and the mods' can both change, one and many, as the message after an Apply counts it.
_COUNT_TEXTS = {
    "file": (translatable("%1 file"), translatable("%1 files")),
    "switch": (translatable("%1 music switch"), translatable("%1 music switches")),
    "playlist": (translatable("%1 playlist"), translatable("%1 playlists")),
    "segment": (translatable("%1 segment"), translatable("%1 segments")),
    "track": (translatable("%1 track"), translatable("%1 tracks")),
    "effect": (translatable("%1 effect"), translatable("%1 effects")),
    "trigger": (translatable("%1 trigger"), translatable("%1 triggers")),
}


class ModApplicationError(Exception):
    pass


class RebuildProgress:
    def __init__(self, callback):
        self._callback = callback
        self._message = ""
        self._percent = 0
        self._start_percent = 0
        self._later_count = 0

    def start_step(self, later_count=0):
        self._start_percent = self._percent
        self._later_count = later_count

    def show_message(self, message):
        self._message = message
        self._report()

    def show_count(self, done, total):
        left_percent = 100 - self._start_percent
        self._percent = self._start_percent + left_percent * done // (total + self._later_count)
        self._report()

    def _report(self):
        if self._callback:
            self._callback(self._message, self._percent)


def apply_page_changes(game_id, page, changes, streaming_root, persistent_root, progress_callback=None) -> dict:
    # An unset Persistent folder would be Path("."), and the cleanup would then sweep the working directory.
    if not persistent_root or Path(persistent_root) == Path("."):
        raise ModApplicationError(localized("Persistent audio directory not set. Please configure it in settings first."))
    streaming_root = Path(streaming_root)
    if not exists_or_raise(streaming_root):
        raise ModApplicationError(localized("Game audio directory not found: %1", streaming_root))
    # Check whether the file is being used by another process by attempting to rename it with the same name.
    for pck in Path(persistent_root).rglob("*.pck"):
        when_free(os.rename, pck, pck)
    upgrade_legacy_game_state(game_id, streaming_root, persistent_root)
    applied = load_applied_changes(game_id)
    applied[page] = changes
    store_applied_wems(game_id, applied)
    save_applied_changes(game_id, applied)
    prune_applied_wems(game_id, applied)
    return rebuild_game_audio(game_id, applied, streaming_root, persistent_root, progress_callback)


def _reallocate_add_collisions(replacements, streaming_root, persistent_root, game, object_patches) -> dict:
    # An id only an override holds is the game's too, and the Apply would null it there for the add.
    original_ids = get_original_id_index(streaming_root) | build_override_id_index(persistent_root, game)
    if not original_ids:
        return {}
    colliding_ids = []
    used_ids = set(original_ids)
    for entries in replacements.values():
        for key, replacement in entries.items():
            wem_id = replacement_wem_id(key, replacement)
            if wem_id is None:
                continue
            used_ids.add(wem_id)
            if replacement.get("is_add") and wem_id in original_ids:
                colliding_ids.append(wem_id)
    for group in object_patches:
        used_ids.update(patch_source_ids(group.get("objects") or []))
    if not colliding_ids:
        return {}
    new_id_by_old_id = allocate_free_ids(colliding_ids, used_ids)

    for entries in replacements.values():
        for key in list(entries):
            replacement = entries[key]
            wem_id = replacement_wem_id(key, replacement)
            if wem_id in new_id_by_old_id and replacement.get("is_add"):
                new_id = new_id_by_old_id[wem_id]
                replacement["file_id"] = str(new_id)
                del entries[key]
                entries[replacement_key(replacement.get("bnk_id"), new_id)] = replacement
    for group in object_patches:
        rename_patch_sources(group.get("objects") or [], new_id_by_old_id)
    logger.warning(f"Reallocated {len(new_id_by_old_id)} colliding add id(s): {new_id_by_old_id}")
    return new_id_by_old_id


def _rebuild_pck(original_pck: Path, output_pck: Path, entries: dict, pck_patch_content: dict):
    output_pck.parent.mkdir(parents=True, exist_ok=True)
    with replaced_when_written(output_pck) as partial_pck:
        packer = PCKPacker(str(original_pck), str(partial_pck))
        try:
            packer.load_original_pck()
            direct_wems = {}
            # A pck of several languages holds a bank once per language, so a replacement goes to the copy of its own language.
            wem_paths_by_bnk_copy = defaultdict(dict)
            bnk_lang_ids = {}
            for key, replacement in entries.items():
                wem_path = replacement["wem_path"]
                if not Path(wem_path).exists():
                    logger.warning(f"WEM file not found: {wem_path}, skipping...")
                    continue
                wem_id = replacement_wem_id(key, replacement)
                if wem_id is None:
                    logger.warning(f"No WEM id in replacement {key}, skipping...")
                    continue
                lang_id = replacement.get("lang_id", 0)
                if replacement.get("bnk_id"):
                    wem_paths_by_bnk_copy[(replacement["bnk_id"], lang_id)][wem_id] = wem_path
                    bnk_lang_ids[replacement["bnk_id"]] = lang_id
                else:
                    direct_wems[wem_id] = (wem_path, lang_id)

            for wem_id, (wem_path, lang_id) in direct_wems.items():
                packer.replace_file(wem_id, wem_path, lang_id=lang_id)

            # A whole bank from the override of its folder, the copy the game plays, patches this pck's copy, as the HIRC editor shows it.
            # Every other overridden bank is merged even when no page touches it, so its pristine Patch.pck WEMs survive when the override is nulled.
            installed_content = dict(pck_patch_content)
            replaced_bnk_ids = {bnk_id for bnk_id, _ in wem_paths_by_bnk_copy}
            for patch_bnk_id, content in pck_patch_content.items():
                host_lang_id = content.get("host_lang_id", 0)
                copy_lang_id = packer.bnk_copy_lang_id(patch_bnk_id, host_lang_id)
                if copy_lang_id is None:
                    continue
                if content.get("full_bnk_bytes"):
                    pck_bnk = packer.bnk_bytes(patch_bnk_id, copy_lang_id)
                    patched_content = dict(content)
                    patched_content["full_bnk_bytes"] = patched_with_override(pck_bnk, content["full_bnk_bytes"])
                    installed_content[patch_bnk_id] = patched_content
                elif patch_bnk_id not in replaced_bnk_ids:
                    wem_paths_by_bnk_copy[(patch_bnk_id, copy_lang_id)] = {}
            install_whole_patch_bnks(packer, installed_content.keys(), installed_content, bnk_lang_ids)

            # The language of a copy is picked after the whole banks went in, since an orphan bank only then joins the pck.
            for (bnk_id, replacement_lang_id), wem_paths_by_id in wem_paths_by_bnk_copy.items():
                copy_lang_id = packer.bnk_copy_lang_id(bnk_id, replacement_lang_id)
                if copy_lang_id is None:
                    logger.warning(f"Bank {bnk_id} not found in {original_pck.name}, skipping merge")
                    continue
                patch_wems = pck_patch_content[bnk_id].get("wems") if bnk_id in pck_patch_content else None
                packer.merge_bnk_wems(bnk_id, wem_paths_by_id, patch_bnk_wems=patch_wems, lang_id=copy_lang_id)

            packer.pack()
        finally:
            # Release file handles on Windows or they block the mod swap-in.
            packer.close()


def _own_changes_text(contested_counts) -> str:
    # Where the user's own changes are used instead of the mods', empty when nowhere.
    parts = []
    for kind, (one, many) in _COUNT_TEXTS.items():
        count = contested_counts[kind]
        if count == 1:
            parts.append(localized(one, count))
        elif count:
            parts.append(localized(many, count))
    if not parts:
        return ""
    counts_text = " · ".join(parts)
    return localized("Your changes are used instead of the mods' on: %1.", counts_text)


def rebuild_game_audio(game_id, applied, streaming_root, persistent_root, progress_callback=None) -> dict:
    game = get_game(game_id)
    streaming_root, persistent_root = Path(streaming_root), Path(persistent_root)
    progress = RebuildProgress(progress_callback)
    persistent_root.mkdir(parents=True, exist_ok=True)

    for root in (streaming_root, persistent_root, get_game_state_dir(game.id)):
        removed = remove_partial_files(root)
        if removed:
            logger.warning(f"Removed {removed} partial file(s) a cut write left under {root}")

    try:
        progress.show_message(localized("Cleaning up old PCK files..."))
        modded_keys = {pck_name for page in PAGES for pck_name in applied[page]["replacements"]}
        progress.start_step(later_count=len(modded_keys))
        cleanup_stats = cleanup_persistent_overlay(game.id, streaming_root, persistent_root, modded_keys,
                                                   status_callback=progress.show_message, progress_callback=progress.show_count)
        logger.info(f"Persistent cleanup: {cleanup_stats}")
    except Exception as e:
        logger.warning(f"Failed to clean up Persistent folder: {e}")

    # A game update can move a sound to another pck, so every page's stored targets are repaired first and the repair is kept.
    audio_index = GameAudioIndex(streaming_root, game)
    relinked = 0
    for page in PAGES:
        try:
            relinked += relink_replacements(applied[page]["replacements"], streaming_root, game,
                                            status_callback=progress.show_message, index=audio_index)["relinked"]
            relinked += relink_hirc_patches(hirc_patch_groups(applied[page]), streaming_root, game, index=audio_index)
        except Exception:
            logger.exception(f"Relinking the {page} changes failed")
    if relinked:
        save_applied_changes(game_id, applied)

    # Each page's keys are merged into canonical pck names first, so a later page wins the same sound under any spelling.
    copies_by_sound = {}
    contested_counts = Counter()
    streamed_index = streamed_wem_pcks(streaming_root, game)
    duplicate_index = build_duplicate_index(streaming_root, game)
    for page in PAGES:
        page_replacements = copy.deepcopy(applied[page]["replacements"])
        try:
            canonicalize_pck_keys(page_replacements, streaming_root, game)
        except Exception as e:
            logger.warning(f"Canonicalizing the pck keys failed: {e}")
        page_copies_by_sound = {}
        for pck_name, entries in page_replacements.items():
            for key, replacement in entries.items():
                sound = sound_key(pck_name, key, replacement, streamed_index, duplicate_index)
                page_copies_by_sound.setdefault(sound, []).append((pck_name, key, replacement))
        if page == BROWSER:
            contested_sounds = page_copies_by_sound.keys() & copies_by_sound.keys()
            contested_counts["file"] = len(contested_sounds)
        copies_by_sound.update(page_copies_by_sound)
    replacements = {}
    for copies in copies_by_sound.values():
        for pck_name, key, replacement in copies:
            replacements.setdefault(pck_name, {})[key] = replacement
    # The pages settle their music as mods do in the conflict dialog, and the last of them, the user's editor, comes first.
    changes_by_page = copy.deepcopy(applied)
    for page in PAGES:
        for key in HIRC_PATCH_KEYS:
            groups = changes_by_page[page][key]
            copies = []
            for group in groups:
                for pck_name in pcks_with_copy(duplicate_index, group["pck_name"], group["bnk_id"], None):
                    group_copy = dict(copy.deepcopy(group), pck_name=pck_name)
                    if group_copy not in groups and group_copy not in copies:
                        copies.append(group_copy)
            changes_by_page[page][key] = copies + groups
    separate_state_groups(changes_by_page[MOD_MANAGER], changes_by_page[HIRC_EDITOR])
    pages_patches = [(page, changes_by_page[page]) for page in PAGES]
    for conflict in hirc_conflicts(pages_patches, streaming_root, persistent_root):
        contested_counts[conflict["kind"]] += 1
        logger.info(f"The user's changes are used instead of the mods' on {conflict['preference_key']}")
    hirc_patches = settled_patches(pages_patches, streaming_root, persistent_root, {})
    object_patches = hirc_patches["hirc_object_patches"]
    patch_groups = hirc_patch_groups(hirc_patches)
    try:
        hosted = host_override_patch_groups(patch_groups, streaming_root, persistent_root, game)
        if hosted:
            logger.info(f"Hosted {hosted} HIRC patch group(s) of banks only an override holds in a SoundBank pck of its folder")
    except Exception as e:
        logger.warning(f"Hosting the HIRC patches of the banks only an override holds failed: {e}")

    try:
        new_id_by_old_id = _reallocate_add_collisions(replacements, streaming_root, persistent_root, game, object_patches)
        reallocated_count = len(new_id_by_old_id)
        if reallocated_count == 1:
            progress.show_message(localized("Reallocated 1 colliding WEM id to a free id"))
        elif reallocated_count:
            progress.show_message(localized("Reallocated %1 colliding WEM ids to free ids", reallocated_count))
    except Exception as e:
        logger.error(f"Add-collision reallocation failed: {e}")

    override_names = ", ".join(sorted(game.protected_pcks))
    patch_bnk_content = {}
    try:
        patch_info = resolve_and_extract(replacements, streaming_root, persistent_root, game, streamed_index=streamed_index)
        patch_bnk_content = patch_info.get("patch_bnk_content", {})
        if patch_info.get("remapped"):
            logger.info(f"Remapped {patch_info['remapped']} protected-PCK entries to SoundBank/Streamed targets")
        if patch_info.get("orphan_added"):
            logger.info(f"Added {patch_info['orphan_added']} orphan Patch bank(s) whole into a host SoundBank")
        if patch_info.get("dropped"):
            logger.warning(f"{patch_info['dropped']} protected-PCK entries had no matching PCK, dropped")
    except Exception as e:
        # Without the override's content the rebuilt banks would lack what the patch added, and nulling the override would then play them.
        # So the Apply stops here, with the game as the cleanup left it.
        raise ModApplicationError(localized("Failed to process %1: %2", override_names, e)) from e
    try:
        mirrored = add_streamed_duplicates(replacements, streaming_root, game, streamed_index=streamed_index)
        if mirrored:
            logger.info(f"Mirrored {mirrored} bank patch(es) into their streamed duplicate pck")
    except Exception as e:
        logger.warning(f"Streamed-duplicate mirroring failed: {e}")
    for pck_name in list(replacements):
        for key, replacement in list(replacements[pck_name].items()):
            wem_id = replacement_wem_id(key, replacement)
            for copy_pck in pcks_with_copy(duplicate_index, pck_name, replacement.get("bnk_id"), wem_id):
                replacements.setdefault(copy_pck, {}).setdefault(key, replacement)
    try:
        track_handler = AudioBrowserHandler(bridge=None, game_id=game.id, status_callback=progress.show_message)
        duration_ms_by_track, volume_db_by_track = track_handler.track_patch_targets(replacements, streaming_root, persistent_root)
    except Exception as e:
        raise ModApplicationError(localized("Failed to run loop point post-processing: %1", e)) from e
    # The game plays a bank an override holds from there.
    # So the pck's copy of a bank the HIRC patches or the loop and volume step change takes the override's first.
    bnk_ids_by_override, override_bnk_pcks = {}, set()
    track_wem_ids = set(duration_ms_by_track) | set(volume_db_by_track)
    try:
        hirc_bnks = named_patch_bnks(patch_groups, streaming_root, game)
        track_bnks = override_music_track_bnks(track_wem_ids, persistent_root, game, audio_index)
        override_bnk_keys = hirc_bnks | track_bnks
        whole_bnks, bnk_ids_by_override = whole_override_bnks(override_bnk_keys, persistent_root, game)
        for pck_name, content_by_bnk_id in whole_bnks.items():
            if pck_name not in replacements:
                replacements[pck_name] = {}
            pck_content = patch_bnk_content.setdefault(pck_name, {})
            for bnk_id, content in content_by_bnk_id.items():
                if bnk_id not in pck_content:
                    pck_content[bnk_id] = content
        override_bnk_pcks = {pck_name for pck_name, _ in track_bnks}
    except Exception as e:
        logger.warning(f"Moving the overridden banks of the HIRC patches and of the loop and volume step failed: {e}")

    pck_names = list(replacements)
    total_pcks = len(pck_names)
    applied_pcks = 0
    skipped_missing_original = []
    written_paths = []
    progress.start_step(later_count=len(track_wem_ids))
    try:
        for position, pck_name in enumerate(pck_names):
            progress.show_count(position, total_pcks)
            progress.show_message(localized("Processing %1...", pck_name))
            # A protected pck that slipped past the remapping is never rebuilt, since that produces a broken stub.
            if game.is_protected_pck(pck_name):
                logger.info(f"Skipping rebuild of protected PCK {pck_name} (unexpected post-remap)")
                continue
            original_pck, output_pck = locate_pck_paths(streaming_root, persistent_root, pck_name, entries=replacements[pck_name])
            if original_pck is None:
                logger.warning(f"Original PCK not found: {pck_name}, skipping...")
                skipped_missing_original.append(pck_name)
                continue
            written_paths.append(output_pck)
            try:
                _rebuild_pck(original_pck, output_pck, replacements[pck_name], patch_bnk_content.get(pck_name, {}))
            except Exception as e:
                raise ModApplicationError(localized("Failed to process %1: %2", pck_name, e)) from e
            applied_pcks += 1

        try:
            patch_override_pcks(persistent_root, replacements, game, streaming_root=streaming_root, status_callback=progress.show_message,
                                bnk_ids_by_override=bnk_ids_by_override)
        except Exception as e:
            raise ModApplicationError(localized("Failed to process %1: %2", override_names, e)) from e

        try:
            # The WEM file the rebuild writes for each id, which tells the HIRC patches the codec of a new source and which of the game's WEMs are replaced.
            replaced_wem_paths = {}
            wem_ids_by_mod_uuid = defaultdict(set)
            for entries in replacements.values():
                for key, replacement in entries.items():
                    wem_id = replacement_wem_id(key, replacement)
                    if wem_id is not None and replacement.get("wem_path"):
                        replaced_wem_paths.setdefault(wem_id, replacement["wem_path"])
                        if "mod_uuid" in replacement:
                            wem_ids_by_mod_uuid[replacement["mod_uuid"]].add(wem_id)
            hirc_summary = apply_hirc_patches(streaming_root, persistent_root, status_callback=progress.show_message, object_patches=object_patches,
                                              node_prop_patches=hirc_patches["hirc_node_prop_patches"], switch_edits=hirc_patches["hirc_switch_edits"],
                                              bnk_edits=hirc_patches["hirc_bnk_edits"], replaced_wem_paths=replaced_wem_paths)
            written_paths += hirc_summary["written_paths"]
        except Exception as e:
            raise ModApplicationError(localized("Failed to apply HIRC track patches: %1", e)) from e

        # The loop points and volume of a replaced WEM go in after the HIRC patches, so only on the tracks that still play it.
        try:
            progress.start_step()
            AudioBrowserHandler(bridge=None, game_id=game.id, status_callback=progress.show_message).apply_post_mod_manager_steps(
                duration_ms_by_track, volume_db_by_track, streaming_root=streaming_root, persistent_root=persistent_root,
                override_bnk_pcks=override_bnk_pcks, written_paths=written_paths, progress_callback=progress.show_count,
            )
            # What the user sets in the editor's page wins over them too, so what its patches left out goes in now.
            # So does what a mod sets for the WEMs it replaces itself.
            mod_patches = changes_by_page[MOD_MANAGER]["hirc_object_patches"]
            for group in mod_patches:
                own_wem_ids = wem_ids_by_mod_uuid[group.get("mod_uuid")]
                group["objects"] = [patch for patch in group["objects"] if patch.get("left_out") and patch["left_out_for"] <= own_wem_ids]
            editor_patches = changes_by_page[HIRC_EDITOR]["hirc_object_patches"]
            for group in mod_patches + editor_patches:
                group["objects"] = [dict(patch, fields=patch["left_out"]) for patch in group["objects"] if patch.get("left_out")]
            late_patches = hirc_summary["own_time_patches"] + mod_patches + editor_patches
            editor_summary = apply_hirc_patches(streaming_root, persistent_root, object_patches=late_patches)
            written_paths += editor_summary["written_paths"]
        except Exception as e:
            raise ModApplicationError(localized("Failed to run loop point post-processing: %1", e)) from e
    finally:
        # Every pck written is recorded, even when a later step fails, so the next cleanup knows it as XXAR's.
        record_written_overlays(game.id, persistent_root, written_paths)

    skipped_count = len(skipped_missing_original)
    if skipped_count and total_pcks == 1:
        progress.show_message(localized("Applied %1 of 1 PCK; %2 skipped (original audio missing)", applied_pcks, skipped_count))
    elif skipped_count:
        progress.show_message(localized("Applied %1 of %2 PCKs; %3 skipped (original audio missing)", applied_pcks, total_pcks, skipped_count))
    elif total_pcks == 1:
        progress.show_message(localized("Applied 1 PCK successfully"))
    elif total_pcks:
        progress.show_message(localized("Applied %1 PCKs successfully", total_pcks))
    failed_pcks = sorted(set(hirc_summary["failed_pcks"] + editor_summary["failed_pcks"]))
    failed_pcks_text = ""
    if len(failed_pcks) == 1:
        failed_pcks_text = localized("1 pck could not be written: %1. The log has the reason.", failed_pcks[0])
    elif failed_pcks:
        failed_pcks_text = localized("%1 pcks could not be written: %2. The log has the reason.", len(failed_pcks), ", ".join(failed_pcks))
    # A pck that was not written counts as one the game lost, so the pages ask for another Apply, whose cleanup forgets it.
    record_written_overlays(game.id, persistent_root, [persistent_root / f"{pck_name}.not-written" for pck_name in failed_pcks])
    return {"applied_pcks": applied_pcks, "skipped_missing_original": skipped_missing_original,
            "failed_pcks": failed_pcks, "failed_pcks_text": failed_pcks_text, "missing_bnk_ids": hirc_summary["missing_bnk_ids"],
            "own_changes_text": _own_changes_text(contested_counts)}
