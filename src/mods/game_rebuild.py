# The one write path of the three Apply buttons: a page stores what it puts in the game, then Persistent is rebuilt from every page.
# Each rebuild starts from StreamingAssets, so whatever a page takes back leaves the game while the other pages' changes stay.

import copy
from collections import defaultdict
from pathlib import Path

from src.games.browser_handlers import get_browser_handler_class
from src.games.game_registry import get_game
from src.mods.applied_changes import HIRC_PATCH_KEYS, PAGES, load_applied_changes, save_applied_changes
from src.mods.hirc_mod_apply import apply_hirc_patches
from src.mods.mod_relinker import GameAudioIndex, relink_replacements
from src.mods.original_id_index import allocate_free_ids, get_original_id_index
from src.mods.override_pck_patcher import patch_override_pcks
from src.mods.patch_target_resolver import add_streamed_duplicates, canonicalize_pck_keys, install_whole_patch_bnks, resolve_and_extract, streamed_wem_pcks
from src.mods.persistent_originals import cleanup_persistent_overlay, locate_pck_paths, record_written_overlays
from src.settings.config_manager import get_game_state_dir
from src.system.atomic_files import remove_partial_files, replaced_when_written
from src.system.filesystem_errors import exists_or_raise
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.music_bank import patch_source_ids, rename_patch_sources
from src.wwise.pck_packer import PCKPacker

logger = get_logger(__name__)


class ModApplicationError(Exception):

    pass


def apply_page_changes(game_id, page, changes, streaming_root, persistent_root, progress_callback=None) -> dict:
    # Store what one page puts in the game, then rebuild the game audio from what every page has put in it.
    # An unset Persistent folder would be Path("."), and the cleanup would then sweep the working directory.
    if not persistent_root or Path(persistent_root) == Path("."):
        raise ModApplicationError(localized("Persistent audio directory not set. Please configure it in settings first."))
    streaming_root = Path(streaming_root)
    if not exists_or_raise(streaming_root):
        raise ModApplicationError(localized("Game audio directory not found: %1", streaming_root))
    applied = load_applied_changes(game_id)
    previous_page_keys = set(applied[page]["replacements"])
    applied[page] = changes
    save_applied_changes(game_id, applied)
    return rebuild_game_audio(game_id, applied, streaming_root, persistent_root, progress_callback, previous_page_keys)


def _entry_wem_id(tracker_key, info):
    raw_id = info.get("file_id") or (tracker_key.split("|")[-1] if "|" in tracker_key else tracker_key)
    try:
        return int(raw_id)
    except (TypeError, ValueError):
        return None


def _reallocate_add_collisions(replacements, track_patches, streaming_root, object_patches) -> dict:
    # Move every is_add entry whose id already exists in the originals to a free id, so an add never overwrites original audio.
    # The source remaps and object patches that play it follow; everything is changed in place and the old->new map returned.
    original_ids = get_original_id_index(streaming_root)
    if not original_ids:
        return {}
    colliding_ids = []
    used_ids = set(original_ids)
    for entries in replacements.values():
        for tracker_key, info in entries.items():
            wem_id = _entry_wem_id(tracker_key, info)
            if wem_id is None:
                continue
            used_ids.add(wem_id)
            if info.get("is_add") and wem_id in original_ids:
                colliding_ids.append(wem_id)
    for patch in track_patches:
        for remap in patch.get("source_remaps") or []:
            try:
                used_ids.add(int(remap["new_source_id"]))
            except (KeyError, TypeError, ValueError):
                pass
    for group in object_patches:
        used_ids.update(patch_source_ids(group.get("objects") or []))
    if not colliding_ids:
        return {}
    new_id_by_old_id = allocate_free_ids(colliding_ids, used_ids)

    for entries in replacements.values():
        for tracker_key in list(entries):
            info = entries[tracker_key]
            wem_id = _entry_wem_id(tracker_key, info)
            if wem_id in new_id_by_old_id and info.get("is_add"):
                new_id = new_id_by_old_id[wem_id]
                info["file_id"] = str(new_id)
                del entries[tracker_key]
                entries[f"{info['bnk_id']}|{new_id}" if info.get("bnk_id") is not None else str(new_id)] = info
    for patch in track_patches:
        for remap in patch.get("source_remaps") or []:
            try:
                new_source_id = int(remap["new_source_id"])
            except (KeyError, TypeError, ValueError):
                continue
            if new_source_id in new_id_by_old_id:
                remap["new_source_id"] = new_id_by_old_id[new_source_id]
    for group in object_patches:
        rename_patch_sources(group.get("objects") or [], new_id_by_old_id)
    logger.warning(f"[Game rebuild] Reallocated {len(new_id_by_old_id)} colliding add id(s): {new_id_by_old_id}")
    return new_id_by_old_id


def _rebuild_pck(original_pck: Path, output_pck: Path, entries: dict, pck_patch_content: dict):
    # Rebuild one pck from its StreamingAssets original with the replacements every page put in it.
    # The new pck replaces the old one only once it is complete.
    output_pck.parent.mkdir(parents=True, exist_ok=True)
    with replaced_when_written(output_pck) as partial_pck:
        _pack_replacements(original_pck, partial_pck, entries, pck_patch_content)


def _pack_replacements(original_pck: Path, output_pck: Path, entries: dict, pck_patch_content: dict):
    packer = PCKPacker(str(original_pck), str(output_pck))
    try:
        packer.load_original_pck()
        direct_wems = {}
        bnk_wems = defaultdict(dict)
        bnk_lang_ids = {}
        for tracker_key, info in entries.items():
            wem_path = info["wem_path"]
            if not Path(wem_path).exists():
                logger.warning(f"Warning: WEM file not found: {wem_path}, skipping...")
                continue
            wem_id = int(info.get("file_id") or (tracker_key.split("|")[-1] if "|" in tracker_key else tracker_key))
            lang_id = info.get("lang_id", 0)
            if info.get("bnk_id"):
                bnk_wems[info["bnk_id"]][wem_id] = wem_path
                bnk_lang_ids[info["bnk_id"]] = lang_id
            else:
                direct_wems[wem_id] = (wem_path, lang_id)

        for wem_id, (wem_path, lang_id) in direct_wems.items():
            packer.replace_file(wem_id, wem_path, lang_id=lang_id)

        install_whole_patch_bnks(packer, bnk_wems.keys(), pck_patch_content, bnk_lang_ids)
        # An overridden bnk no page touches still gets merged, so its pristine Patch.pck WEMs survive when the override is nulled.
        for patch_bnk_id in list(pck_patch_content):
            if patch_bnk_id not in bnk_wems and any(patch_bnk_id in bnk_ids for bnk_ids in packer.soundbank_titles.values()):
                bnk_wems[patch_bnk_id] = {}

        for bnk_id, wem_paths_by_id in bnk_wems.items():
            lang_id = next((search_lang_id for search_lang_id, bnk_ids in packer.soundbank_titles.items() if bnk_id in bnk_ids), None)
            if lang_id is None:
                logger.warning(f"Warning: BNK {bnk_id} not found in {original_pck.name}, skipping merge")
                continue
            patch_wems = pck_patch_content[bnk_id].get("wems") if bnk_id in pck_patch_content else None
            packer.merge_bnk_wems(bnk_id, wem_paths_by_id, patch_bnk_wems=patch_wems, lang_id=lang_id)

        packer.pack(use_patching=False)
    finally:
        # Release file handles on Windows or they block the mod swap-in.
        packer.close()


def rebuild_game_audio(game_id, applied, streaming_root, persistent_root, progress_callback=None, previous_page_keys=()) -> dict:
    # Wipe XXAR's overlays, then rewrite Persistent with every page's replacements, the loop and volume steps and the HIRC patches, in page order.
    # The pcks the applying page had in the game are wiped too: up to 1.1.6 XXAR did not record the pcks it rebuilt for replacements.
    game = get_game(game_id)
    streaming_root, persistent_root = Path(streaming_root), Path(persistent_root)
    report = progress_callback or (lambda message, current, total: None)
    persistent_root.mkdir(parents=True, exist_ok=True)

    for root in (streaming_root, persistent_root, get_game_state_dir(game.id)):
        removed = remove_partial_files(root)
        if removed:
            logger.warning(f"[Game rebuild] Removed {removed} partial file(s) a cut write left under {root}")

    try:
        report(localized("Cleaning up old PCK files..."), 0, 1)
        modded_keys = {pck_name for page in PAGES for pck_name in applied[page]["replacements"]} | set(previous_page_keys)
        cleanup_stats = cleanup_persistent_overlay(game.id, streaming_root, persistent_root, modded_keys,
                                                   progress_cb=lambda message: report(message, 0, 1))
        logger.info(f"[Game rebuild] Persistent cleanup: {cleanup_stats}")
    except Exception as e:
        logger.error(f"[Game rebuild] Warning: Failed to clean up Persistent folder: {e}")

    # A game update can move a sound to another pck, so every page's stored targets are repaired first and the repair is kept.
    audio_index = GameAudioIndex(streaming_root, game)
    relinked = 0
    for page in PAGES:
        try:
            relinked += relink_replacements(applied[page]["replacements"], streaming_root, game,
                                            progress_callback=lambda message: report(message, 0, 1), index=audio_index)["relinked"]
        except Exception:
            logger.exception(f"[Game rebuild] Relinking the {page} changes failed")
    if relinked:
        save_applied_changes(game_id, applied)

    # Each page's keys are merged into canonical pck names first, so a later page wins the same sound under any spelling.
    replacements = {}
    for page in PAGES:
        page_replacements = copy.deepcopy(applied[page]["replacements"])
        try:
            canonicalize_pck_keys(page_replacements, streaming_root, game)
        except Exception as e:
            logger.error(f"[Game rebuild] Warning: pck key canonicalization failed: {e}")
        for pck_name, entries in page_replacements.items():
            replacements.setdefault(pck_name, {}).update(entries)
    hirc_patches = {key: [patch for page in PAGES for patch in copy.deepcopy(applied[page][key])] for key in HIRC_PATCH_KEYS}
    track_patches, object_patches = hirc_patches["hirc_track_patches"], hirc_patches["hirc_object_patches"]

    try:
        new_id_by_old_id = _reallocate_add_collisions(replacements, track_patches, streaming_root, object_patches)
        if new_id_by_old_id:
            report(localized("Reallocated %1 colliding WEM id(s) to free id(s)", len(new_id_by_old_id)), 0, 1)
    except Exception as e:
        logger.error(f"[Game rebuild] Add-collision reallocation failed: {e}")

    # The streamed pcks are indexed once for the resolver and the mirror step.
    streamed_index = streamed_wem_pcks(streaming_root, game)
    patch_bnk_content = {}
    try:
        # Entries aimed at a protected override move to their StreamingAssets target, with the pristine bnk content the rebuild merges.
        patch_info = resolve_and_extract(replacements, streaming_root, persistent_root, game, streamed_index=streamed_index)
        patch_bnk_content = patch_info.get("patch_bnk_content", {})
        if patch_info.get("remapped"):
            logger.info(f"[Game rebuild] Remapped {patch_info['remapped']} protected-PCK entries to SoundBank/Streamed targets")
        if patch_info.get("orphan_added"):
            logger.info(f"[Game rebuild] Added {patch_info['orphan_added']} orphan Patch BNK(s) whole into a host SoundBank")
        if patch_info.get("dropped"):
            logger.warning(f"[Game rebuild] WARNING: {patch_info['dropped']} protected-PCK entries had no matching PCK, dropped")
    except Exception as e:
        logger.error(f"[Game rebuild] Warning: patch target resolution failed: {e}")
    try:
        # A WEM that lives both in a bnk and in a streamed pck is replaced in both.
        mirrored = add_streamed_duplicates(replacements, streaming_root, game, streamed_index=streamed_index)
        if mirrored:
            logger.info(f"[Game rebuild] Mirrored {mirrored} BNK patch(es) into their streamed duplicate pck")
    except Exception as e:
        logger.error(f"[Game rebuild] Warning: streamed-duplicate mirroring failed: {e}")

    pck_names = list(replacements)
    total_pcks = len(pck_names)
    applied_pcks = 0
    skipped_missing_original = []
    written_paths = []
    try:
        for position, pck_name in enumerate(pck_names):
            report(localized("Processing %1...", pck_name), position, total_pcks)
            # A protected pck that slipped past the remapping is never rebuilt, since that produces a broken stub.
            if game.is_protected_pck(pck_name):
                logger.info(f"[Game rebuild] Skipping rebuild of protected PCK {pck_name} (unexpected post-remap)")
                continue
            original_pck, output_pck = locate_pck_paths(streaming_root, persistent_root, pck_name, entries=replacements[pck_name])
            if original_pck is None:
                logger.warning(f"Warning: Original PCK not found: {pck_name}, skipping...")
                skipped_missing_original.append(pck_name)
                continue
            written_paths.append(output_pck)
            try:
                _rebuild_pck(original_pck, output_pck, replacements[pck_name], patch_bnk_content.get(pck_name, {}))
            except Exception as e:
                raise ModApplicationError(localized("Failed to process %1: %2", pck_name, e)) from e
            applied_pcks += 1

        def report_step(message):
            report(message, total_pcks, max(total_pcks, 1))

        try:
            patch_override_pcks(persistent_root, replacements, game, streaming_root=streaming_root, progress_callback=report_step)
        except Exception as e:
            logger.error(f"[Game rebuild] Warning: Override PCK patching failed: {e}")

        try:
            post_step_result = get_browser_handler_class(game.id).apply_post_mod_manager_steps(
                replacements, streaming_root=streaming_root, persistent_root=persistent_root,
                resolved_pck_names=pck_names, status_callback=report_step,
            )
            written_paths += post_step_result.get("written_paths") or []
        except Exception as e:
            raise ModApplicationError(localized("Failed to run loop point post-processing: %1", e)) from e

        # The HIRC patches run last, so they stack on the rebuilt overlays and on the loop and volume step.
        try:
            hirc_summary = apply_hirc_patches(track_patches, hirc_patches["hirc_playlist_patches"], streaming_root, persistent_root, status_cb=report_step,
                                              object_patches=object_patches, node_prop_patches=hirc_patches["hirc_node_prop_patches"],
                                              bank_edits=hirc_patches["hirc_bank_edits"])
            written_paths += hirc_summary["written_paths"]
        except Exception as e:
            raise ModApplicationError(localized("Failed to apply HIRC track patches: %1", e)) from e
    finally:
        # Every pck written is recorded, even when a later step fails, so the next cleanup knows it as XXAR's.
        record_written_overlays(game.id, persistent_root, written_paths)

    if skipped_missing_original:
        report(localized("Applied %1 of %2 PCK(s); %3 skipped (original audio missing)", applied_pcks, total_pcks, len(skipped_missing_original)),
               total_pcks, total_pcks)
    elif total_pcks:
        report(localized("Applied %1 PCK(s) successfully", total_pcks), total_pcks, total_pcks)
    # The HIRC pcks that failed and the bnks no pck holds come back too, for the HIRC editor to name them.
    return {"applied_pcks": applied_pcks, "skipped_missing_original": skipped_missing_original,
            "failed_pcks": hirc_summary["failed_pcks"], "missing_bnk_ids": hirc_summary["missing_bnk_ids"]}
