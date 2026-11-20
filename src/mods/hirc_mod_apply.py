# Apply offset-free HIRC patches (by bnk and object id) carried by add-based mods and by the HIRC editor.
# Size-preserving edits patch in place; a bnk that changes size triggers a pck repack.

import os
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

from src.games.game_registry import DEFAULT_GAME_ID, detect_game_id_from_path, get_game
from src.mods.persistent_originals import locate_pck_paths
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.legacy_music_patches import apply_playlist_patches_to_bnk, apply_track_patches_to_bnk
from src.wwise.music_bank import apply_object_patches
from src.wwise.pck_indexer import PCKIndexer
from src.wwise.pck_packer import PCKPacker

logger = get_logger(__name__)


def _rebuild_overlay(overlay_pck, stage):
    # PCKPacker reads the overlay while it writes, so stage(packer) feeds a rebuild into a temp file that then replaces it.
    # The temp file goes away whatever happens, so a failed rebuild leaves the overlay as it was.
    fd, tmp_name = tempfile.mkstemp(suffix=".pck", dir=str(overlay_pck.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        packer = PCKPacker(str(overlay_pck), str(tmp_path))
        try:
            packer.load_original_pck()
            stage(packer)
            packer.pack(use_patching=False)
        finally:
            packer.close()
        os.replace(str(tmp_path), str(overlay_pck))
    finally:
        tmp_path.unlink(missing_ok=True)


def _ensure_writable_overlay(source_pck, streaming_root, persistent_root, fresh_clone):
    # Return a writable Persistent overlay for source_pck, mirroring its StreamingAssets location.
    # With fresh_clone the file is re-copied from Streaming so the draft's old_source_id checks match.
    # Otherwise an existing overlay is reused, since this run's cleanup already wiped stale ones.
    try:
        rel_path = source_pck.relative_to(streaming_root)
    except ValueError:
        rel_path = Path(source_pck.name)
    overlay_path = persistent_root / rel_path
    overlay_path.parent.mkdir(parents=True, exist_ok=True)
    if not overlay_path.exists() or fresh_clone:
        if overlay_path.exists():
            try:
                overlay_path.chmod(0o644)
            except Exception:
                pass
        shutil.copy2(source_pck, overlay_path)
    try:
        overlay_path.chmod(0o644)
    except Exception:
        pass
    return overlay_path


def add_wems_to_pck(streaming_root, persistent_root, pck_name, wem_paths_by_id):
    # Add new WEMs to the Persistent overlay of a media pck in one rebuild, keeping every WEM added before.
    streaming_root, persistent_root = Path(streaming_root), Path(persistent_root)
    source_pck = locate_pck_paths(streaming_root, persistent_root, pck_name)[0] if pck_name else None
    if source_pck is None or not source_pck.is_file():
        raise FileNotFoundError(f"{pck_name!r} is not a pck of StreamingAssets")
    overlay_pck = _ensure_writable_overlay(source_pck, streaming_root, persistent_root, fresh_clone=False)

    def stage(packer):
        # Banks find their WEMs by u32 id in the sounds section, and a new id needs a full rebuild rather than patching.
        for wem_id, wem_path in wem_paths_by_id.items():
            packer.replace_file(int(wem_id), str(wem_path), lang_id=0, target_section="soundbank_files")

    _rebuild_overlay(overlay_pck, stage)
    return overlay_pck


def _bank_pcks(streaming_root, persistent_root, named_pcks, game):
    # A bnk is found by id wherever the game keeps it: in the pck its patch names, then in the soundbank pcks, then in any other pck.
    # GI keeps many music banks outside the soundbank glob (Minimum, BeyondUGC, MusicGame), and the protected overrides are never written.
    candidates = [locate_pck_paths(streaming_root, persistent_root, pck_name)[0] for pck_name in dict.fromkeys(named_pcks) if pck_name]
    candidates += sorted(streaming_root.rglob(game.soundbank_pck_glob)) + sorted(streaming_root.rglob("*.pck"))
    seen = set()
    for pck_path in candidates:
        if pck_path is not None and pck_path.is_file() and pck_path not in seen and not game.is_protected_pck(pck_path.name):
            seen.add(pck_path)
            yield pck_path


def apply_hirc_patches(track_patches, playlist_patches, streaming_root, persistent_root, fresh_clone=False, status_cb=None, object_patches=None):
    # Object patches rewrite whole objects and run first, so the track and playlist patches of older mods stack on them.
    # Each bnk is found by id, since a stored pck_name can be stale; the summary counts patched files and bnks and lists the overlays written.
    apply_summary = {"patched_files": 0, "patched_bnks": 0, "written_paths": []}
    if not track_patches and not playlist_patches and not object_patches:
        return apply_summary
    streaming_root = Path(streaming_root) if streaming_root else None
    persistent_root = Path(persistent_root) if persistent_root else None
    if not streaming_root or not streaming_root.exists() or not persistent_root:
        logger.warning("[HIRC mod] Missing streaming/persistent root; skipping HIRC patches")
        return apply_summary
    game = get_game(detect_game_id_from_path(streaming_root, default=DEFAULT_GAME_ID))

    track_patches_by_bnk_id = defaultdict(list)
    for patch in track_patches or []:
        if patch.get("bnk_id") is not None:
            track_patches_by_bnk_id[int(patch["bnk_id"])].append(patch)
    playlist_patches_by_bnk_id = defaultdict(list)
    for patch in playlist_patches or []:
        if patch.get("bnk_id") is not None:
            playlist_patches_by_bnk_id[int(patch["bnk_id"])].append(patch)
    object_patches_by_bnk_id = defaultdict(list)
    for group in object_patches or []:
        if group.get("bnk_id") is not None:
            object_patches_by_bnk_id[int(group["bnk_id"])].extend(group.get("objects") or [])
    unresolved_bnk_ids = set(track_patches_by_bnk_id) | set(playlist_patches_by_bnk_id) | set(object_patches_by_bnk_id)
    named_pcks = [patch.get("pck_name") for patch in [*(object_patches or []), *(track_patches or []), *(playlist_patches or [])]]

    # The scan stops once every requested bnk has been found.
    for bank_pck in _bank_pcks(streaming_root, persistent_root, named_pcks, game):
        if not unresolved_bnk_ids:
            break
        try:
            bnk_ids_in_pck = {bank["id"] for bank in PCKIndexer(str(bank_pck)).build_index().get("banks", [])}
        except Exception:
            continue
        matched_bnk_ids = unresolved_bnk_ids & bnk_ids_in_pck
        if not matched_bnk_ids:
            continue
        unresolved_bnk_ids -= matched_bnk_ids

        overlay_pck = _ensure_writable_overlay(bank_pck, streaming_root, persistent_root, fresh_clone)
        try:
            # Re-index the overlay: after a per-pck rebuild its bnk offsets can differ from the source.
            bank_info_by_id = {
                bank["id"]: bank for bank in PCKIndexer(str(overlay_pck)).build_index().get("banks", [])
            }
            # Patch each matched bnk in memory, since an object rewrite or a volume insert can change its size.
            # Then write size-preserving edits in place, or repack the whole pck if any bnk changed size.
            modified = {}  # bnk_id -> (lang_id, new_bytes)
            resized = False
            with open(overlay_pck, "rb") as overlay_file:
                for bnk_id in matched_bnk_ids:
                    bank_info = bank_info_by_id.get(bnk_id)
                    if bank_info is None:
                        continue
                    overlay_file.seek(bank_info["offset"])
                    new_bytes, object_count = apply_object_patches(overlay_file.read(bank_info["size"]), object_patches_by_bnk_id.get(bnk_id, []))
                    bnk_bytes = bytearray(new_bytes)
                    patch_counts = apply_track_patches_to_bnk(bnk_bytes, track_patches_by_bnk_id.get(bnk_id, []))
                    playlist_fields = apply_playlist_patches_to_bnk(bnk_bytes, playlist_patches_by_bnk_id.get(bnk_id, []))
                    if object_count + patch_counts["remaps"] + patch_counts["loops"] + patch_counts["volumes"] + playlist_fields <= 0:
                        continue
                    modified[bnk_id] = (bank_info["lang_id"], bytes(bnk_bytes))
                    if len(bnk_bytes) != bank_info["size"]:
                        resized = True
                    logger.info(
                        f"[HIRC mod] {bank_pck.name}:{bnk_id} -> {object_count} object(s), "
                        f"{patch_counts['remaps']} remap(s), {patch_counts['loops']} loop(s), "
                        f"{patch_counts['volumes']} volume(s), {playlist_fields} playlist field(s)"
                    )

            if not modified:
                continue

            if resized:
                def stage(packer):
                    for bnk_id, (lang_id, new_bytes) in modified.items():
                        packer.replace_bnk_raw(bnk_id, new_bytes, lang_id)

                _rebuild_overlay(overlay_pck, stage)
            else:
                with open(overlay_pck, "r+b") as overlay_file:
                    for bnk_id, (lang_id, new_bytes) in modified.items():
                        overlay_file.seek(bank_info_by_id[bnk_id]["offset"])
                        overlay_file.write(new_bytes)
            apply_summary["patched_bnks"] += len(modified)
            apply_summary["patched_files"] += 1
            apply_summary["written_paths"].append(overlay_pck)
        except Exception as e:
            logger.error(f"[HIRC mod] Failed to patch {bank_pck.name}: {e}")
            continue

    if unresolved_bnk_ids:
        logger.warning(f"[HIRC mod] bnk(s) not found in any pck, skipped: {sorted(unresolved_bnk_ids)}")
    if status_cb and apply_summary["patched_files"]:
        status_cb(localized("HIRC patches applied in %1 bank file(s).", apply_summary['patched_files']))
    return apply_summary
