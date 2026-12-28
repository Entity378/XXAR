import math
import re
import struct
from io import BytesIO
from pathlib import Path

from src.games.game_registry import get_game
from src.mods.hirc_music_index import load_music_track_pcks
from src.mods.patch_target_resolver import override_music_wem_ids_by_bnk
from src.mods.persistent_originals import scan_sidecars
from src.mods.replacement_keys import replacement_wem_id
from src.system.atomic_files import replaced_when_written
from src.system.localization import localized, translatable
from src.system.logger import get_logger
from src.wwise.bnk_file import BNKFile
from src.wwise.hirc_replacement_patcher import (
    apply_duration_patches,
    apply_volume_inserts,
    apply_volume_patches,
    scan_bnk_for_patch_targets,
)
from src.wwise.pck_indexer import PCKIndexer
from src.wwise.pck_packer import PCKPacker

logger = get_logger(__name__)


def _natural_sort_key(value: str):
    text = value or ""
    parts = re.split(r"(\d+)", text.lower())
    return [int(part) if part.isdigit() else part for part in parts]


FULL_FOLDER_LABEL = translatable("SFX/Music")
TITLESCREEN_FOLDER_KEY = "__Titlescreen__"
TITLESCREEN_FOLDER_LABEL = translatable("Title Screen")


class AudioBrowserHandler:
    LOOP_POINT_MODES = {"auto", "manual", "disabled"}

    def __init__(self, bridge, game_id, status_callback=None):
        self.bridge = bridge
        self.game = get_game(game_id)
        self._status_callback = status_callback
        self.music_track_pcks = None

    def load_music_tracks(self, streaming_root, cancel_event=None, persistent_root=None):
        pck_keys_by_wem_id = load_music_track_pcks(self.game, streaming_root, cancel_event)
        if pck_keys_by_wem_id is None:
            return
        if persistent_root is not None:
            # A WEM only the music of an override's banks plays has no pck here, since the rebuild moves those banks into a pck of their folder.
            pck_keys_by_wem_id = dict(pck_keys_by_wem_id)
            music_wem_ids_by_bnk = override_music_wem_ids_by_bnk(persistent_root, self.game)
            for music_wem_ids in music_wem_ids_by_bnk.values():
                for wem_id in music_wem_ids:
                    pck_keys_by_wem_id.setdefault(wem_id, [])
        self.music_track_pcks = pck_keys_by_wem_id

    def _reset_bridge_state(self, data_folder):
        b = self.bridge
        b.game_id = self.game.id
        b._invalidate_caches()
        b._item_data.clear()
        b._pck_loaded.clear()
        b._bnk_loaded.clear()
        b.game_data_dir = data_folder

    def _emit_missing_audio_folder_error(self, folder):
        self.bridge.errorOccurred.emit(
            localized("Invalid Directory"),
            localized("Could not find audio folder at:\n%1", folder),
        )

    def _emit_no_pck_error(self, folder):
        self.bridge.errorOccurred.emit(
            localized("No Audio Files"),
            localized("No PCK files found in:\n%1", folder),
        )

    def scan_language_folders(self, data_folder):
        b = self.bridge
        self._reset_bridge_state(data_folder)

        audio_root = data_folder.joinpath(*self.game.game_audio_subpath)
        if not audio_root.exists():
            self._emit_missing_audio_folder_error(audio_root)
            return

        main_dir = audio_root.joinpath(*self.game.main_audio_subpath)
        if not main_dir.exists():
            self._emit_missing_audio_folder_error(main_dir)
            return

        b._audio_root = audio_root
        persistent_root = data_folder.joinpath(*self.game.persistent_audio_subpath)
        b._load_music_tracks(audio_root, persistent_root)
        b.language_folders = {}
        language_mapping = dict(self.game.language_folders)
        special_dirs = set(self.game.special_audio_dirs)
        known_dirs = set(language_mapping) | special_dirs
        include_all_subdirs = not known_dirs

        pck_files = list(main_dir.glob("*.pck"))
        if pck_files:
            b.language_folders["Full"] = {
                "path": main_dir,
                "friendly_name": FULL_FOLDER_LABEL,
                "pck_count": len(pck_files),
            }

        for subfolder in main_dir.iterdir():
            if not subfolder.is_dir():
                continue
            if not include_all_subdirs and subfolder.name not in known_dirs:
                continue
            pck_files = list(subfolder.glob("*.pck"))
            if not pck_files:
                continue
            b.language_folders[subfolder.name] = {
                "path": subfolder,
                "friendly_name": language_mapping.get(subfolder.name, subfolder.name),
                "pck_count": len(pck_files),
            }

        persistent_main_dir = persistent_root.joinpath(*self.game.main_audio_subpath)
        if persistent_main_dir.exists():
            for subfolder in persistent_main_dir.iterdir():
                if not subfolder.is_dir():
                    continue
                if not include_all_subdirs and subfolder.name not in known_dirs:
                    continue
                if subfolder.name in b.language_folders:
                    folder_info = b.language_folders[subfolder.name]
                    streaming_md5_by_pck_name = scan_sidecars(folder_info["path"])
                    pck_path_by_name = {pck.name: pck for pck in folder_info["path"].glob("*.pck")}
                    for pck_name, original_md5 in scan_sidecars(subfolder).items():
                        pck_path = subfolder / pck_name
                        if original_md5 != streaming_md5_by_pck_name.get(pck_name) and pck_path.is_file():
                            pck_path_by_name[pck_name] = pck_path
                    folder_info["pck_files"] = sorted(pck_path_by_name.values(), key=lambda p: _natural_sort_key(p.name))
                    folder_info["pck_count"] = len(pck_path_by_name)
                    continue
                pck_files = list(subfolder.glob("*.pck"))
                if not pck_files:
                    continue
                b.language_folders[subfolder.name] = {
                    "path": subfolder,
                    "friendly_name": language_mapping.get(subfolder.name, subfolder.name),
                    "pck_count": len(pck_files),
                }

        titlescreen_pcks = self._find_titlescreen_pcks(audio_root)
        if titlescreen_pcks:
            b.language_folders[TITLESCREEN_FOLDER_KEY] = {
                "path": audio_root / TITLESCREEN_FOLDER_KEY,
                "friendly_name": TITLESCREEN_FOLDER_LABEL,
                "pck_count": len(titlescreen_pcks),
                "pck_files": list(titlescreen_pcks),
            }

        if not b.language_folders:
            self._emit_no_pck_error(audio_root)
            return

        b.languageTabsReady.emit(self.language_tab_labels())
        if self.game.check_streaming_pairing:
            b._check_missing_streaming_pcks(main_dir)
        self.load_language_tab(0)

    def language_tab_labels(self):
        labels = []
        for folder_name in self.ordered_folder_keys():
            info = self.bridge.language_folders[folder_name]
            labels.append(f"{localized(info['friendly_name'])} ({info['pck_count']})")
        return labels

    def load_language_tab(self, index):
        b = self.bridge
        ordered = self.ordered_folder_keys()
        if index < 0 or index >= len(ordered):
            return

        folder_name = ordered[index]
        b.current_language_folder = folder_name
        folder_path = b.language_folders[folder_name]["path"]
        b._load_pck_files(folder_path)

    def ordered_folder_keys(self):
        priority = dict(self.game.subfolder_sort_priority)

        def sort_key(name: str):
            if name == TITLESCREEN_FOLDER_KEY:
                return (2, 999, name.lower())
            if name == "Full":
                return (0, 0, name.lower())
            return (1, priority.get(name, 99), name.lower())

        return sorted(self.bridge.language_folders.keys(), key=sort_key)

    def collect_pck_files(self, directory: Path):
        if self.bridge:
            current = getattr(self.bridge, "current_language_folder", None)
            info = (getattr(self.bridge, "language_folders", None) or {}).get(current) or {}
            explicit = info.get("pck_files")
            if explicit:
                return list(explicit)
        return sorted(directory.glob("*.pck"), key=lambda p: _natural_sort_key(p.name))

    def include_pck_file(
        self,
        pck_file,
        current_language_folder,
        hide_useless_pck_enabled,
    ):
        if current_language_folder == TITLESCREEN_FOLDER_KEY:
            return True

        if pck_file.name in self.game.protected_pcks:
            return False

        non_language_tabs = set(self.game.non_language_tabs)
        is_language_folder = current_language_folder not in non_language_tabs
        if hide_useless_pck_enabled and self.game.hide_useless_pck_supported and is_language_folder:
            if not pck_file.name.startswith(self.game.soundbank_pck_filter_prefix):
                return False
        return True

    def _emit_status(self, message: str):
        if not message:
            return
        if callable(self._status_callback):
            try:
                self._status_callback(message)
            except Exception:
                pass
            return
        if self.bridge and hasattr(self.bridge, "statusUpdate"):
            try:
                self.bridge.statusUpdate.emit(message)
            except Exception:
                pass

    def enrich_change_entry(self, replacement_key, replacement, entry):
        if not self.is_loop_entry_applicable(replacement_key, replacement):
            return

        suggested_ms = self.suggested_manual_ms(replacement)
        entry["loopPointEditable"] = True
        entry["loopPointMode"] = self.normalize_loop_mode(
            replacement.get("loop_point_mode", "auto")
        )
        entry["loopPointManualMs"] = self.normalize_loop_manual_ms(
            replacement.get("loop_point_manual_ms", 0)
        )
        entry["loopPointSuggestedMs"] = suggested_ms
        entry["volumeEditable"] = True
        entry["volumeEnabled"] = bool(replacement.get("volume_enabled", True))
        entry["volumeDb"] = self.normalize_volume_db(
            replacement.get("volume_db", 0.0)
        )

    def is_loop_entry_applicable(self, replacement_key, replacement):
        # Loop points and volume act only on the WEMs a MusicTrack plays, whichever pck holds them.
        file_type = str((replacement or {}).get("file_type", "")).lower()
        if file_type not in ("wem", "bnk"):
            return False
        # The Browser loads the index off the GUI thread when its tabs load, and here only if that is not done yet.
        if self.music_track_pcks is None:
            persistent_root = None
            if self.bridge.game_data_dir:
                persistent_root = Path(self.bridge.game_data_dir).joinpath(*self.game.persistent_audio_subpath)
            self.load_music_tracks(self.bridge._audio_root, persistent_root=persistent_root)
        return replacement_wem_id(replacement_key, replacement) in self.music_track_pcks

    @classmethod
    def normalize_loop_mode(cls, mode):
        normalized = str(mode or "").strip().lower()
        if normalized not in cls.LOOP_POINT_MODES:
            return "auto"
        return normalized

    @staticmethod
    def normalize_loop_manual_ms(duration_ms):
        try:
            value = float(duration_ms)
        except Exception:
            value = 0.0
        if not math.isfinite(value):
            value = 0.0
        return max(0.0, round(value * 1000) / 1000)

    @staticmethod
    def normalize_volume_db(volume_db):
        try:
            value = round(float(volume_db), 1)
        except Exception:
            value = 0.0
        return max(-96.0, min(24.0, value))

    def suggested_manual_ms(self, replacement):
        wem_path = Path(str((replacement or {}).get("wem_path", "")))
        if not wem_path.exists():
            return 0
        duration_ms = self._get_wem_duration_ms(wem_path)
        if duration_ms is None:
            return 0
        return self.normalize_loop_manual_ms(duration_ms)

    @staticmethod
    def _get_wem_duration_ms(wem_path: Path):
        try:
            wem_bytes = wem_path.read_bytes()
        except OSError:
            return None
        return AudioBrowserHandler.wem_duration_ms(wem_bytes)

    @staticmethod
    def wem_duration_ms(wem_bytes: bytes):
        try:
            if len(wem_bytes) < 12:
                return None
            if wem_bytes[:4] != b"RIFF" or wem_bytes[8:12] != b"WAVE":
                return None

            position = 12
            fmt_tag = 0
            sample_rate = 0
            avg_bytes = 0
            channels = 0
            bits = 0
            total_samples = 0
            data_size = 0

            while position <= len(wem_bytes) - 8:
                chunk_id = wem_bytes[position : position + 4]
                chunk_size = struct.unpack_from("<I", wem_bytes, position + 4)[0]
                chunk_data = position + 8
                chunk_end = min(chunk_data + chunk_size, len(wem_bytes))

                if (
                    chunk_id == b"fmt "
                    and chunk_size >= 16
                    and chunk_end >= chunk_data + 16
                ):
                    fmt_tag = struct.unpack_from("<H", wem_bytes, chunk_data)[0]
                    channels = struct.unpack_from("<H", wem_bytes, chunk_data + 2)[0]
                    sample_rate = struct.unpack_from("<I", wem_bytes, chunk_data + 4)[0]
                    avg_bytes = struct.unpack_from("<I", wem_bytes, chunk_data + 8)[0]
                    bits = struct.unpack_from("<H", wem_bytes, chunk_data + 14)[0]
                    if (
                        fmt_tag == 0xFFFF
                        and chunk_size >= 0x1C
                        and chunk_end >= chunk_data + 0x1C + 4
                    ):
                        total_samples = struct.unpack_from(
                            "<I", wem_bytes, chunk_data + 0x18
                        )[0]

                elif (
                    chunk_id == b"fact"
                    and chunk_size >= 4
                    and chunk_end >= chunk_data + 4
                ):
                    if total_samples <= 0:
                        total_samples = struct.unpack_from("<I", wem_bytes, chunk_data)[0]

                elif (
                    chunk_id == b"vorb"
                    and chunk_size >= 4
                    and chunk_end >= chunk_data + 4
                ):
                    if total_samples <= 0:
                        total_samples = struct.unpack_from("<I", wem_bytes, chunk_data)[0]

                elif chunk_id == b"data":
                    data_size = max(data_size, max(chunk_end - chunk_data, 0))
                    if fmt_tag == 1 and sample_rate > 0 and total_samples <= 0:
                        frame_size = max(bits // 8, 1) * max(channels, 1)
                        if frame_size > 0:
                            total_samples = data_size // frame_size

                position = chunk_data + chunk_size
                if chunk_size % 2:
                    position += 1

            if sample_rate > 0 and total_samples > 0:
                return (float(total_samples) / float(sample_rate)) * 1000.0

            if sample_rate > 0 and avg_bytes > 0:
                size_for_avg = data_size if data_size > 0 else len(wem_bytes)
                return (float(size_for_avg) / float(avg_bytes)) * 1000.0
        except Exception:
            return None
        return None

    def track_patch_targets(self, replacements, streaming_root: Path, persistent_root: Path):
        self.load_music_tracks(streaming_root, persistent_root=persistent_root)
        duration_ms_by_track = self._collect_loop_patch_targets(replacements)
        volume_db_by_track = self._collect_volume_patch_targets(replacements)
        return duration_ms_by_track, volume_db_by_track

    def apply_post_mod_manager_steps(
        self,
        duration_ms_by_track,
        volume_db_by_track,
        streaming_root: Path,
        persistent_root: Path,
        override_bnk_pcks=(),
        written_paths=None,
        progress_callback=None,
    ):
        # The overrides are never written, since the rebuild already put their banks with these tracks into the pcks override_bnk_pcks names.
        # Each pck written goes into the caller's written_paths at once, so it is recorded even when a later one fails.
        if not duration_ms_by_track and not volume_db_by_track:
            return {"patched_files": 0, "patched_ids": 0}
        self.load_music_tracks(streaming_root)

        if not persistent_root:
            raise FileNotFoundError(
                localized("Could not locate Persistent AudioAssets folder.")
            )

        source_ids = set(duration_ms_by_track.keys()) | set(volume_db_by_track.keys())
        patched_file_count = 0
        patched_track_ids = set()
        if written_paths is None:
            written_paths = []

        # Only the pcks whose banks hold the tracks of these WEMs are read, whatever their names.
        track_pck_keys = set(override_bnk_pcks)
        for source_id in source_ids:
            track_pck_keys.update(self.music_track_pcks.get(source_id, []))
        for position, pck_key in enumerate(sorted(track_pck_keys)):
            if progress_callback:
                progress_callback(position, len(track_pck_keys))
            source_pck = streaming_root / pck_key
            target_pck = persistent_root / pck_key
            target_pck.parent.mkdir(parents=True, exist_ok=True)

            if target_pck in written_paths:
                base_file = target_pck
            else:
                base_file = source_pck

            try:
                raw = base_file.read_bytes()
            except Exception:
                continue

            did_patch = self._patch_bnk_content(
                raw, target_pck, base_file, source_ids,
                duration_ms_by_track, volume_db_by_track,
                patched_track_ids,
            )
            if did_patch:
                patched_file_count += 1
                written_paths.append(target_pck)

        result = {
            "patched_files": patched_file_count,
            "patched_ids": len(patched_track_ids),
            "written_paths": written_paths,
        }
        if result["patched_files"] > 0:
            label = self.game.short_label
            patched_files = result["patched_files"]
            patched_ids = result["patched_ids"]
            if patched_files == 1 and patched_ids == 1:
                self._emit_status(localized("%1 HIRC patched in 1 bank file for 1 track ID.", label))
            elif patched_files == 1:
                self._emit_status(localized("%1 HIRC patched in 1 bank file for %2 track IDs.", label, patched_ids))
            elif patched_ids == 1:
                self._emit_status(localized("%1 HIRC patched in %2 bank files for 1 track ID.", label, patched_files))
            else:
                self._emit_status(localized("%1 HIRC patched in %2 bank files for %3 track IDs.", label, patched_files, patched_ids))
        return result

    @staticmethod
    def _patch_bnk_content(
        raw, target_path, base_file, source_ids,
        duration_ms_by_track, volume_db_by_track,
        patched_track_ids,
    ):
        # Patch in-memory on a bytearray so volume insertions don't shift duration offsets mid-pass.
        # A single write happens at the end.
        targets = scan_bnk_for_patch_targets(raw, source_ids)
        has_duration = targets.tracks or targets.segments
        has_volume = targets.volume_patches and volume_db_by_track
        if not has_duration and not has_volume:
            return False

        logger.info(f"{target_path.name}: {len(targets.tracks)} track(s), {len(targets.segments)} seg(s), {len(targets.volume_patches)} vol target(s), has_volume={has_volume}")

        # Inserting a missing Volume grows the bank and shifts every pck offset.
        # The in-place poke below can't do that, so escalate to a per-bank rebuild.
        needs_insert = has_volume and any(
            (not volume_patch.has_existing_volume) and volume_patch.source_id in volume_db_by_track
            for volume_patch in targets.volume_patches
        )
        if needs_insert:
            return AudioBrowserHandler._rebuild_pck_with_hirc_patches(
                raw, target_path, base_file, source_ids,
                duration_ms_by_track, volume_db_by_track, patched_track_ids,
            )

        content = bytearray(raw)
        original_size = len(content)

        # Volume patches first (may insert bytes and shift offsets).
        vol_result = {"patched": 0, "inserted": 0, "total_shift": 0}
        if has_volume:
            vol_result = apply_volume_patches(
                content, targets.volume_patches, volume_db_by_track,
            )
            logger.info(f"Volume: {vol_result['patched']} in-place, {vol_result['inserted']} inserted, size {original_size} -> {len(content)}")

        # If volume insertions shifted bytes, re-scan for duration offsets.
        if vol_result["inserted"] > 0 and has_duration:
            targets = scan_bnk_for_patch_targets(bytes(content), source_ids)

        dur_result = {"patched_offsets": 0, "patched_source_ids": set()}
        if has_duration and duration_ms_by_track:
            dur_result = apply_duration_patches(
                content, targets, duration_ms_by_track,
            )
            logger.info(f"Duration: {dur_result['patched_offsets']} offset(s), {len(dur_result['patched_source_ids'])} source(s)")

        if vol_result["patched"] + vol_result["inserted"] + dur_result["patched_offsets"] <= 0:
            return False

        target_path.parent.mkdir(parents=True, exist_ok=True)
        with replaced_when_written(target_path) as partial_pck:
            partial_pck.write_bytes(content)
        patched_track_ids.update(dur_result["patched_source_ids"])
        logger.info(f"Wrote {len(content)} bytes to {target_path}")
        return True

    @staticmethod
    def _patch_bnk_bytes(bnk_bytes, source_ids, duration_ms_by_track, volume_db_by_track):
        # Patch one isolated bank: insert missing volumes, overwrite existing ones, apply durations.
        # Returns (modified_bytes, patched_source_ids), or (None, set()) when nothing changed.
        try:
            bnk = BNKFile(bnk_bytes=bnk_bytes)
        except Exception:
            return None, set()
        if "HIRC" not in bnk.data:
            return None, set()

        # Operate on the HIRC chunk bytes (header + payload) so scan offsets are local to it.
        mini = bytearray(bnk.data["HIRC"].getdata())
        targets = scan_bnk_for_patch_targets(mini, source_ids)
        if not (targets.tracks or targets.segments or targets.volume_patches):
            return None, set()

        inserted = 0
        if targets.volume_patches and volume_db_by_track:
            inserted = apply_volume_inserts(
                mini, targets.volume_patches, volume_db_by_track
            )["inserted"]
            if inserted:
                # Inserts grew the blob; re-scan so overwrite + duration offsets are fresh.
                targets = scan_bnk_for_patch_targets(bytes(mini), source_ids)

        vol_patched = 0
        if targets.volume_patches and volume_db_by_track:
            vol_patched = apply_volume_patches(
                mini, targets.volume_patches, volume_db_by_track
            )["patched"]

        dur_result = {"patched_offsets": 0, "patched_source_ids": set()}
        if (targets.tracks or targets.segments) and duration_ms_by_track:
            dur_result = apply_duration_patches(mini, targets, duration_ms_by_track)

        if inserted + vol_patched + dur_result["patched_offsets"] <= 0:
            return None, set()

        bnk.data["HIRC"].data = BytesIO(bytes(mini[12:]))
        return bnk.get_bytes(), dur_result["patched_source_ids"]

    @staticmethod
    def _rebuild_pck_with_hirc_patches(
        raw, target_path, base_file, source_ids,
        duration_ms_by_track, volume_db_by_track, patched_track_ids,
    ):
        # Repack base_file into target_path, swapping in the HIRC-patched banks.
        # Used when a Volume must be inserted (size grows), which the in-place poke can't do.
        try:
            index = PCKIndexer(base_file).build_index()
        except Exception:
            logger.exception(f"rebuild: failed to index {base_file}")
            return False

        bnks = index.get("bnks", [])
        if not bnks:
            return False

        patches = []
        for bnk in bnks:
            off, size = bnk["offset"], bnk["size"]
            new_bytes, psids = AudioBrowserHandler._patch_bnk_bytes(
                raw[off:off + size], source_ids, duration_ms_by_track, volume_db_by_track
            )
            if new_bytes is not None:
                patches.append((bnk["id"], bnk["lang_id"], new_bytes, psids))

        if not patches:
            return False

        # The patches come from base_file's own index, so every bank is found.
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with replaced_when_written(target_path) as partial_pck:
            packer = PCKPacker(base_file, partial_pck)
            try:
                packer.load_original_pck()
                for bnk_id, lang_id, new_bytes, psids in patches:
                    if packer.replace_bnk_raw(bnk_id, new_bytes, lang_id):
                        patched_track_ids.update(psids)
                packer.pack()
            finally:
                packer.close()
        logger.info(f"Rebuilt {target_path.name}: {len(patches)} bank(s) patched (volume-insert path)")
        return True

    def _find_titlescreen_pcks(self, audio_root: Path):
        # Every game keeps its title-screen pck under the audio root: ZZZ in Min/, GI and HSR at the top.
        names = {name.lower() for name in self.game.titlescreen_pcks}
        if not names or not audio_root:
            return []
        return sorted(
            (p for p in audio_root.rglob("*.pck") if p.name.lower() in names),
            key=lambda p: _natural_sort_key(p.name),
        )

    def _collect_loop_patch_targets(self, replacements):
        duration_ms_by_track = {}
        missing_durations = set()
        invalid_manual = []

        for files in (replacements or {}).values():
            for replacement_key, replacement in (files or {}).items():
                if not self.is_loop_entry_applicable(replacement_key, replacement):
                    continue

                track_id = replacement_wem_id(replacement_key, replacement)
                loop_mode = self.normalize_loop_mode(
                    replacement.get("loop_point_mode", "disabled")
                )
                if loop_mode == "disabled":
                    continue

                if loop_mode == "manual":
                    manual_ms = self.normalize_loop_manual_ms(
                        replacement.get("loop_point_manual_ms", 0)
                    )
                    if manual_ms <= 0:
                        manual_ms = self.suggested_manual_ms(replacement)
                        if manual_ms <= 0:
                            invalid_manual.append(str(track_id))
                            continue
                    duration_ms_by_track[track_id] = float(manual_ms)
                    continue

                wem_path = Path(str(replacement.get("wem_path", "")))
                if not wem_path.exists():
                    missing_durations.add(track_id)
                    continue

                duration_ms = self._get_wem_duration_ms(wem_path)
                if duration_ms is None:
                    missing_durations.add(track_id)
                    continue
                duration_ms_by_track[track_id] = duration_ms

        invalid_manual_count = len(invalid_manual)
        if invalid_manual_count == 1:
            self._emit_status(localized("Loop point Manual mode ignored for 1 track with invalid manual duration."))
        elif invalid_manual_count:
            self._emit_status(localized("Loop point Manual mode ignored for %1 tracks with invalid manual duration.", invalid_manual_count))

        if missing_durations:
            shown_ids = ", ".join(str(track_id) for track_id in sorted(missing_durations)[:8])
            missing_count = len(missing_durations)
            if missing_count == 1:
                self._emit_status(localized("Could not determine duration for 1 track: %1", shown_ids))
            else:
                self._emit_status(localized("Could not determine duration for %1 tracks: %2", missing_count, shown_ids))
        return duration_ms_by_track

    def _collect_volume_patch_targets(self, replacements):
        volume_db_by_track = {}

        for files in (replacements or {}).values():
            for replacement_key, replacement in (files or {}).items():
                if not self.is_loop_entry_applicable(replacement_key, replacement):
                    continue
                if not replacement.get("volume_enabled", False):
                    continue

                track_id = replacement_wem_id(replacement_key, replacement)
                volume_db_by_track[track_id] = self.normalize_volume_db(
                    replacement.get("volume_db", 0.0)
                )

        return volume_db_by_track
