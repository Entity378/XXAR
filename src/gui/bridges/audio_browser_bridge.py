import hashlib
import json
import os
import shutil
import struct
import tempfile
import threading
import traceback
import urllib.error
import urllib.request
import wave
import zipfile
from pathlib import Path

from PyQt6.QtCore import (
    Q_ARG,
    QCoreApplication,
    QMetaObject,
    QObject,
    Qt,
    QTimer,
    pyqtSignal,
    pyqtSlot,
)

import src.games.app_config as app_config
from src.audio import constellation
from src.audio.constellation_index import ConstellationIndex
from src.audio.converter import AudioConverter
from src.audio.fingerprint_database import FingerprintDatabase
from src.audio.matcher import AudioMatcher
from src.audio.player import AudioPlayer
from src.audio.sound_database import SoundDatabase
from src.games.app_config import APP_NAME
from src.games.browser_handlers import (
    build_browser_handlers,
)
from src.games.game_registry import (
    DEFAULT_GAME_ID,
    detect_game_id_from_path,
    extract_game_data_dir_from_audio_path,
    get_audio_settings_keys,
    get_data_dir_to_game_id_map,
    get_game,
    normalize_game_mode,
)
from src.gui import alert_dialogs
from src.gui.bridges.base_worker import BaseWorker, FunctionWorker, WorkerRegistry, refuse_if_writing
from src.gui.bridges.update_manager_bridge import _urlopen
from src.gui.native_dialogs import NativeDialogs
from src.mods import patch_backup
from src.mods.mod_relinker import relink_tracker
from src.mods.mod_tracker import PersistentModManager
from src.mods.override_pck_patcher import patch_override_pcks
from src.mods.package_manager import ModPackageManager, is_hirc_mod
from src.mods.patch_backup import BACKUP_SUFFIX
from src.mods.patch_target_resolver import (
    add_streamed_duplicates,
    canonicalize_pck_keys,
    find_patch_pck_sources,
    install_whole_patch_bnks,
    resolve_and_extract,
    soundbank_bnk_ids,
    streamed_wem_pcks,
)
from src.mods.persistent_originals import cleanup_persistent_overlay, locate_pck_paths, record_written_overlays
from src.settings.config_manager import (
    get_config_dir,
    get_game_constellation_index_file,
    get_game_fingerprint_database_file,
    get_game_mod_tracker_file,
    get_game_sound_database_file,
    get_settings_file,
)
from src.system.filesystem_errors import is_file_locked_error, is_permission_error
from src.system.logger import get_logger
from src.system.paths import get_base_path, get_temp_dir
from src.system.temp_cache_manager import TempCacheManager
from src.wwise.bnk_indexer import BNKIndexer, count_didx_wems
from src.wwise.pck_indexer import PCKIndexer
from src.wwise.pck_packer import PCKPacker

logger = get_logger(__name__)


_DATA_DIR_TO_GAME_MODE = get_data_dir_to_game_id_map()


def _get_tag_db_url():
    if app_config.DEBUG:
        dev_path = get_base_path() / "data" / app_config.DATA_SUBDIR / "dev_sound_database.json"
        return dev_path.as_uri()
    return f"https://raw.githubusercontent.com/Entity378/{APP_NAME}/main/data/{app_config.DATA_SUBDIR}/official_sound_database.json"


def _staging_pck_key(meta, audio_root):
    # The one staging key for every action on an item: rel path like 'En/Patch.pck' from the audio root, name as fallback.
    # Items surfaced from a protected override carry pck_name and stage under that live name.
    if meta.get("pck_name"):
        return meta["pck_name"]
    pck_file_path = Path(meta["pck_path"])
    try:
        norm_pck = Path(str(pck_file_path).replace("Persistent", "StreamingAssets"))
        norm_root = Path(str(audio_root).replace("Persistent", "StreamingAssets"))
        return str(norm_pck.relative_to(norm_root)).replace("\\", "/")
    except (ValueError, TypeError):
        return pck_file_path.name


class ReplaceAudioWorker(BaseWorker):

    progress = pyqtSignal(str)
    finished = pyqtSignal(bool, str)

    def __init__(self, custom_file_path, meta, normalize, mod_manager, audio_root=None, persistent_root=None, normalize_lufs=-9):
        super().__init__()
        self.custom_file_path = custom_file_path
        self.meta = meta
        self.normalize = normalize
        self.normalize_lufs = normalize_lufs
        self.mod_manager = mod_manager
        self.audio_root = audio_root
        self.persistent_root = persistent_root

    def work(self):
        try:
            pck_file_path = Path(self.meta["pck_path"])
            pck_filename = _staging_pck_key(self.meta, self.audio_root)

            if self.meta["type"] == "wem":
                file_id = self.meta["file_id"]
                lang_id = self.meta["lang_id"]
                bnk_id = None
            else:
                file_id = self.meta["wem_id"]
                lang_id = self.meta.get("lang_id", 0)
                bnk_id = self.meta["bnk_id"]

            custom_file = Path(self.custom_file_path)
            if custom_file.suffix.lower() == ".wem":
                wem_file = custom_file
            else:
                self.progress.emit(
                    QCoreApplication.translate("Application", "Converting %1 to WEM...").replace("%1", custom_file.suffix)
                )
                converter = AudioConverter()
                wem_file = converter.any_to_wem(
                    str(custom_file), normalize=self.normalize, normalize_lufs=self.normalize_lufs
                )

            self.progress.emit(
                QCoreApplication.translate("Application", "Staging replacement...")
            )
            self.mod_manager.add_replacement(
                pck_filename, file_id, str(wem_file),
                "wem" if bnk_id is None else "bnk",
                lang_id, bnk_id,
            )

            # Base must be the audio root: pck_filename can already include the lang folder.
            persistent_path = self.persistent_root if self.persistent_root else pck_file_path.parent
            self.mod_manager.set_persistent_path(str(persistent_path))

            self.finished.emit(True,
                QCoreApplication.translate("Application", "Replacement staged: %1 (ID: %2) - Click 'Apply Changes' to activate").replace("%1", pck_filename).replace("%2", str(file_id))
            )

        except RuntimeError as e:
            error_msg = str(e)
            if "Wwise is not installed" in error_msg or "Wwise Not" in error_msg:
                self.finished.emit(False, "WWISE:" + error_msg)
            else:
                self.finished.emit(False, error_msg)
        except Exception as e:
            logger.exception("unhandled")
            self.finished.emit(False, str(e))


class TagDatabaseDownloadWorker(BaseWorker):

    downloadFinished = pyqtSignal(str)
    errorOccurred = pyqtSignal(str)

    def work(self):
        try:
            url = _get_tag_db_url()
            req = urllib.request.Request(url)
            req.add_header("User-Agent", "XXAR-TagDB")

            with _urlopen(req, timeout=30) as response:
                data = response.read()

            json.loads(data.decode("utf-8"))

            temp_file = tempfile.NamedTemporaryFile(
                suffix=".json", prefix="xxar_tagdb_", delete=False
            )
            try:
                temp_file.write(data)
                temp_file.close()
                self.downloadFinished.emit(temp_file.name)
            except Exception:
                try: os.unlink(temp_file.name)
                except OSError: pass
                raise

        except json.JSONDecodeError:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Downloaded file is not valid JSON"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                self.errorOccurred.emit(QCoreApplication.translate("Application", "Official tag database not found on GitHub"))
            else:
                self.errorOccurred.emit(QCoreApplication.translate("Application", "HTTP error: %1 %2").replace("%1", str(e.code)).replace("%2", str(e.reason)))
        except urllib.error.URLError as e:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Network error: %1").replace("%1", str(e.reason)))
        except Exception as e:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Download failed: %1").replace("%1", str(e)))


class TagDatabaseCheckWorker(BaseWorker):

    newTagsFound = pyqtSignal(int, str)
    noNewTags = pyqtSignal()

    def __init__(self, last_seen_hash):
        super().__init__()
        self.last_seen_hash = last_seen_hash

    def work(self):
        try:
            url = _get_tag_db_url()
            req = urllib.request.Request(url)
            req.add_header("User-Agent", "XXAR-TagDB")

            with _urlopen(req, timeout=15) as response:
                data = response.read()

            content_hash = hashlib.sha256(data).hexdigest()

            if content_hash == self.last_seen_hash:
                self.noNewTags.emit()
                return

            db = json.loads(data.decode("utf-8"))
            entry_count = len(db)

            if entry_count == 0:
                self.noNewTags.emit()
                return

            self.newTagsFound.emit(entry_count, content_hash)

        except Exception:
            logger.exception("[Tag DB] Update check failed")


class AudioBrowserBridge(QObject):

    statusUpdate = pyqtSignal(str, arguments=["message"])
    nowPlayingUpdate = pyqtSignal(str, arguments=["text"])
    playbackStateUpdate = pyqtSignal(bool, bool, bool, arguments=["playing", "paused", "enabled"])
    progressUpdate = pyqtSignal(float, str, arguments=["position", "timeStr"])
    treeCleared = pyqtSignal()
    treeItemsReady = pyqtSignal(list, arguments=["items"])
    languageTabsReady = pyqtSignal(list, arguments=["tabs"])
    languageTabLabelsChanged = pyqtSignal(list, arguments=["labels"])
    gameDirectoryReady = pyqtSignal(str, arguments=["path"])
    errorOccurred = pyqtSignal(str, str, arguments=["title", "message"])
    alertDialogRequested = pyqtSignal(str, str, str, arguments=["title", "message", "stickerPath"])
    wwiseErrorDialog = pyqtSignal(str, str, arguments=["title", "message"])
    successDialogRequested = pyqtSignal(str, str, str, arguments=["title", "message", "imagePath"])
    searchResultsReady = pyqtSignal(str, list, arguments=["query", "results"])
    navigateToItem = pyqtSignal(str, str, str, arguments=["fileId", "pckPath", "bnkId"])
    changesReady = pyqtSignal(list, arguments=["changes"])
    closeChangesDialog = pyqtSignal()
    tagDialogReady = pyqtSignal(object, arguments=["soundInfo"])
    tagUpdated = pyqtSignal(str, str, str, str, arguments=["itemId", "itemType", "pckPath", "tagText"])
    exportMetadataDialogReady = pyqtSignal(object, arguments=["metadata"])
    thumbnailPathSelected = pyqtSignal(str, arguments=["path"])
    changesCountUpdated = pyqtSignal(int, arguments=["count"])
    normalizeAudioChanged = pyqtSignal(bool, arguments=["enabled"])
    normalizeTargetLufsChanged = pyqtSignal(int, arguments=["lufs"])
    hideEmptyBnkChanged = pyqtSignal(bool, arguments=["enabled"])
    mergeWemChanged = pyqtSignal(bool, arguments=["enabled"])
    hideUselessPckChanged = pyqtSignal(bool, arguments=["enabled"])
    loadingStarted = pyqtSignal(str, arguments=["message"])
    loadingFinished = pyqtSignal()
    tagDbDownloadStarted = pyqtSignal()
    tagDbDownloadReady = pyqtSignal(int, arguments=["entryCount"])
    tagDbDownloadError = pyqtSignal(str, arguments=["message"])
    tagDbImportComplete = pyqtSignal(int, arguments=["importedCount"])
    newTagDbAvailable = pyqtSignal(int, arguments=["entryCount"])
    matchProgressUpdate = pyqtSignal(int, int, arguments=["current", "total"])
    matchResultsReady = pyqtSignal(list, arguments=["results"])
    matchStarted = pyqtSignal()
    matchFinished = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)

        self.settings_file = get_settings_file()

        self.cache_manager = TempCacheManager(max_cached_files=100)
        self.audio_player = AudioPlayer(AudioConverter(), self.cache_manager)
        # Real DBs are constructed by _set_active_game_databases() at end of __init__.
        self.sound_db = None
        self.fingerprint_db = None
        self.constellation_index = None
        self.mod_manager = None

        self.game_root_dir = None
        self.game_mode = DEFAULT_GAME_ID
        active_game = get_game(self.game_mode)
        self.game_data_name = active_game.data_dir_name
        self.language_folders = {}
        self.current_language_folder = ""
        self.merge_wem_enabled = active_game.merge_wem_default
        self.hide_useless_pck_enabled = active_game.hide_useless_pck_default
        self.hide_empty_bnk_enabled = True
        self.normalize_audio_enabled = True
        self.normalize_target_lufs = -9

        self.file_id_index = {}
        self.index_ready = False

        self._item_data = {}
        self._pck_loaded = {}
        self._bnk_loaded = {}

        self._index_cache = {}
        self._tree_cache = {}

        # Mapping {bnk_id: {wem_id: (override_name, lang_id)}} from Patch/Hotfix PCKs.
        # The mapping is cached per game so tab switches don't redo the scan.
        self._patch_pck_wems_by_bnk = None
        self._patch_pck_cache_key = None
        # {bnk_id: {"path", "lang_id", "override"}} for Patch/Hotfix BNKs with no SoundBank counterpart.
        self._orphan_patch_bnks = None
        self._orphan_bnks_cache_key = None
        # {wem_id: (sw, pck_path)} of every StreamingAssets streamed WEM (all languages), for merge pairing.
        self._streaming_streamed_wem_index = None
        self._streaming_streamed_index_key = None
        self._current_directory = None
        self._current_tree_key = None
        self._audio_root = None
        self._match_metadata = {}
        self._active_pck_filter = None
        self._active_pck_filter_tag = ""
        self._browser_handlers = build_browser_handlers(self)
        self._active_browser_handler = self._browser_handlers.get(
            DEFAULT_GAME_ID,
            next(iter(self._browser_handlers.values())),
        )

        self._workers = WorkerRegistry("audio_browser")
        self._index_cancel = threading.Event()
        self._playback_duration = 0

        self._imported_mod_metadata = None
        self._match_cancel = threading.Event()
        self._tag_db_temp_path = None
        self._tag_db_notify_dismissed = False
        self._tag_db_last_seen_hash = ""
        self._tag_db_check_done = False
        self._active_db_game_id = None

        self.audio_player.state_changed.connect(self._on_playback_state_changed)
        self.audio_player.position_changed.connect(self._on_position_changed)
        self.audio_player.duration_changed.connect(self._on_duration_changed)
        self.audio_player.error_occurred.connect(self._on_playback_error)
        self._set_active_game_databases(self.game_mode)

    def _refuse_if_writing(self):
        return refuse_if_writing(self.alertDialogRequested.emit)

    def _start_write(self, name, worker, on_done=None):
        # Every game-file write runs off the GUI thread and holds the game lock.
        # The worker only touches what it captured on the GUI thread, and on_done() runs back on it once the lock is free.
        self._workers.start_write(name, worker, self.alertDialogRequested.emit, on_done=on_done)

    def _invalidate_caches(self):
        self._index_cache.clear()
        self._tree_cache.clear()
        self._current_directory = None
        self._current_tree_key = None
        self.index_ready = False
        self._patch_pck_wems_by_bnk = None
        self._patch_pck_cache_key = None
        self._orphan_patch_bnks = None
        self._orphan_bnks_cache_key = None
        self._streaming_streamed_wem_index = None
        self._streaming_streamed_index_key = None

    def _repoint_language_folders_to_streaming(self):
        # After promotion a folder first seen in Persistent exists in StreamingAssets too; retarget its tab to the clean copy.
        # Returns True when at least one tab was repointed.
        if not self.game_root_dir or not self.language_folders:
            return False
        game = self._active_game()
        streaming_root = Path(self._audio_root) if self._audio_root else Path(self.game_root_dir).joinpath(*game.game_audio_subpath)
        persistent_root = Path(self.game_root_dir).joinpath(*game.persistent_audio_subpath)
        repointed = False
        for info in self.language_folders.values():
            try:
                rel = info["path"].relative_to(persistent_root)
            except (KeyError, ValueError):
                continue
            candidate = streaming_root / rel
            pck_count = len(list(candidate.glob("*.pck"))) if candidate.is_dir() else 0
            if pck_count:
                info["path"] = candidate
                info["pck_count"] = pck_count
                repointed = True
        if repointed:
            self._invalidate_caches()
        return repointed

    def _reload_language_tab_if_repointed(self):
        if self._repoint_language_folders_to_streaming() and self.current_language_folder in self.language_folders:
            self._load_pck_files(self.language_folders[self.current_language_folder]["path"])

    def _pristine_read_path(self, pck_path):
        # Protected overrides (Patch.pck/Hotfix.pck) get their modded BNKs nulled in the live file on apply.
        # Read the pristine source instead: the state-dir backup when valid, else the live file.
        path = Path(pck_path)
        if path.name.endswith(BACKUP_SUFFIX):
            return str(path)
        if not self._active_game().is_protected_pck(path.name) or not self.game_root_dir:
            return pck_path
        game = self._active_game()
        persistent_root = Path(self.game_root_dir).joinpath(*game.persistent_audio_subpath)
        return patch_backup.pristine_path(path, persistent_root, game)

    @staticmethod
    def _normalize_game_mode(game_mode, default=DEFAULT_GAME_ID):
        return normalize_game_mode(game_mode, default=default)

    def _set_active_pck_filter(self, file_filter, filter_tag=""):
        self._active_pck_filter = file_filter
        self._active_pck_filter_tag = filter_tag or ""

    def _set_active_browser_handler(self, game_mode):
        normalized = self._normalize_game_mode(game_mode)
        game_changed = self.game_mode != normalized
        self.game_mode = normalized
        game = get_game(normalized)
        self.game_data_name = game.data_dir_name
        if game_changed:
            self.merge_wem_enabled = game.merge_wem_default
            self.hide_useless_pck_enabled = game.hide_useless_pck_default
        self._active_browser_handler = self._browser_handlers.get(
            normalized, self._browser_handlers[DEFAULT_GAME_ID]
        )
        self._set_active_game_databases(normalized)
        self.mergeWemChanged.emit(self.merge_wem_enabled)
        self.hideUselessPckChanged.emit(self.hide_useless_pck_enabled)

    def retranslate(self):
        # A language change relabels the tabs in place, so the open tab and its tree stay as they are.
        if self.language_folders:
            self.languageTabLabelsChanged.emit(self._active_browser_handler.language_tab_labels())

    def _set_active_game_databases(self, game_id):
        normalized = self._normalize_game_mode(game_id)
        if self._active_db_game_id == normalized:
            return

        self.sound_db = SoundDatabase(
            db_path=get_game_sound_database_file(normalized)
        )
        self.fingerprint_db = FingerprintDatabase(
            db_path=get_game_fingerprint_database_file(normalized)
        )
        if self.constellation_index is not None:
            self.constellation_index.close()
        self.constellation_index = ConstellationIndex(
            sqlite_path=get_game_constellation_index_file(normalized)
        )
        self.mod_manager = PersistentModManager(
            tracker_path=get_game_mod_tracker_file(normalized),
            game_id=normalized,
        )
        self._active_db_game_id = normalized
        self._emit_changes_count()

    @staticmethod
    def _detect_game_mode_from_path(path, default=DEFAULT_GAME_ID):
        return detect_game_id_from_path(path, default=default)

    @staticmethod
    def _extract_game_data_dir_from_audio_path(path):
        resolved = extract_game_data_dir_from_audio_path(path)
        return Path(resolved)

    def _active_game(self):
        return get_game(self.game_mode)

    def _tracker_display_file_id(self, tracker_key: str):
        handler = self._active_browser_handler
        parse_fn = getattr(handler, "tracker_display_file_id", None)
        if callable(parse_fn):
            try:
                return str(parse_fn(tracker_key))
            except Exception:
                pass
        key_text = tracker_key or ""
        return key_text.split("|")[1] if "|" in key_text else key_text

    def _tracker_plain_file_id(self, tracker_key: str):
        handler = self._active_browser_handler
        parse_fn = getattr(handler, "tracker_plain_file_id", None)
        if callable(parse_fn):
            try:
                return str(parse_fn(tracker_key))
            except Exception:
                pass
        key_text = tracker_key or ""
        return key_text.split("|")[-1] if "|" in key_text else key_text

    @pyqtSlot()
    def invalidateIndexCache(self):
        self._invalidate_caches()

    @pyqtSlot()
    def loadFromSettings(self):

        try:
            if not self.settings_file.exists():
                return

            with open(self.settings_file, "r") as f:
                settings = json.load(f)

            normalize = settings.get("normalize_audio", True)
            self.normalize_audio_enabled = normalize
            self.normalizeAudioChanged.emit(normalize)

            lufs = settings.get("normalize_target_lufs", -9)
            self.normalize_target_lufs = lufs
            self.normalizeTargetLufsChanged.emit(lufs)

            hide_empty_bnk = settings.get("hide_empty_bnk", True)
            self.hide_empty_bnk_enabled = hide_empty_bnk
            self.hideEmptyBnkChanged.emit(hide_empty_bnk)

            self._tag_db_notify_dismissed = settings.get("tag_db_notify_dismissed", False)
            self._tag_db_last_seen_hash = settings.get("tag_db_last_seen_hash", "")

            selected_game = self._normalize_game_mode(
                settings.get("selected_game", DEFAULT_GAME_ID)
            )
            game_audio_key, _ = get_audio_settings_keys(selected_game)
            game_audio_dir = settings.get(game_audio_key, "")
            if not game_audio_dir:
                game_audio_dir = settings.get("game_audio_dir", "")
            if not game_audio_dir:
                return

            game_data_dir = str(
                self._extract_game_data_dir_from_audio_path(Path(game_audio_dir))
            )

            if Path(game_data_dir).exists():
                self.gameDirectoryReady.emit(game_data_dir)
                self.scanLanguageFolders(game_data_dir)

            self._emit_changes_count()

        except Exception as e:
            logger.error(f"[Audio Browser] Error loading settings: {e}")

    @pyqtSlot(str)
    def scanLanguageFolders(self, selected_dir):
        if self._refuse_if_writing():
            return
        selected_dir = Path(selected_dir)

        data_folder = None
        if selected_dir.name in _DATA_DIR_TO_GAME_MODE:
            data_folder = selected_dir
        else:
            for data_dir_name in _DATA_DIR_TO_GAME_MODE:
                candidate = selected_dir / data_dir_name
                if candidate.exists():
                    data_folder = candidate
                    break

        if not data_folder:
            data_folder = self._extract_game_data_dir_from_audio_path(selected_dir)
            if data_folder.name not in _DATA_DIR_TO_GAME_MODE:
                data_folder = None

        if not data_folder or not data_folder.exists():
            self.errorOccurred.emit(
                QCoreApplication.translate("Application", "Invalid Directory"),
                QCoreApplication.translate(
                    "Application",
                    "Could not find a supported *_Data folder. Supported folders: %1",
                ).replace("%1", ", ".join(_DATA_DIR_TO_GAME_MODE.keys())),
            )
            return

        game_mode = self._detect_game_mode_from_path(data_folder, default=DEFAULT_GAME_ID)
        self._set_active_browser_handler(game_mode)
        self._active_browser_handler.scan_language_folders(data_folder)

    def _check_missing_streaming_pcks(self, full_folder):
        worker = FunctionWorker(lambda: self._check_missing_streaming_threaded(full_folder))
        self._workers.start("missing_check", worker)

    def _check_missing_streaming_threaded(self, full_folder):
        try:
            game = self._active_game()
            soundbank_files = sorted(full_folder.glob(game.soundbank_pck_glob))
            streamed_files = sorted(full_folder.glob(game.streamed_pck_glob))

            logger.info(f"[File Check] Found {len(soundbank_files)} soundbank PCK(s), "
                  f"{len(streamed_files)} streamed PCK(s) in {full_folder.name}/")

            if not soundbank_files:
                logger.info("[File Check] No soundbank files found, skipping check")
                return

            if not streamed_files:
                logger.warning("[File Check] WARNING: Missing all streamed PCK files!")
                title, message, _ = alert_dialogs.no_streamed_pcks()
                QMetaObject.invokeMethod(
                    self, "_emitStreamingAlert",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, title),
                    Q_ARG(str, message),
                )
                return

            streamed_names = {f.name for f in streamed_files}

            missing_pairs = []
            for sb_file in soundbank_files:
                suffix = sb_file.name.replace(game.soundbank_pck_prefix, "", 1)
                expected_streamed = f"{game.streamed_pck_prefix}{suffix}"
                if expected_streamed not in streamed_names:
                    missing_pairs.append((sb_file.name, expected_streamed))
                    logger.warning(f"[File Check] WARNING: {sb_file.name} has no matching {expected_streamed}")

            empty_pcks = []
            corrupt_pcks = []
            total_streaming_wems = 0

            for streamed_pck in streamed_files:
                try:
                    file_size = streamed_pck.stat().st_size
                    if file_size < 16:
                        empty_pcks.append(streamed_pck.name)
                        logger.warning(f"[File Check] WARNING: {streamed_pck.name} is empty ({file_size} bytes)")
                        continue

                    si = PCKIndexer(str(streamed_pck))
                    si.build_index()
                    wem_count = len(si.index_data["sounds"]) + len(si.index_data["externals"])
                    total_streaming_wems += wem_count

                    if wem_count == 0:
                        empty_pcks.append(streamed_pck.name)
                        logger.warning(f"[File Check] WARNING: {streamed_pck.name} contains 0 WEM files")
                    else:
                        logger.info(f"[File Check] {streamed_pck.name}: {wem_count} WEM(s)")

                except Exception as e:
                    corrupt_pcks.append(streamed_pck.name)
                    logger.error(f"[File Check] ERROR: {streamed_pck.name} could not be parsed: {e}")

            logger.info(f"[File Check] Total streaming WEMs: {total_streaming_wems}")

            problems = []
            if missing_pairs:
                problems.append(
                    f"{len(missing_pairs)} SoundBank PCK(s) have no matching Streamed PCK:\n"
                    + "\n".join(f"  - {sb} (missing {st})" for sb, st in missing_pairs[:10])
                    + (f"\n  ... and {len(missing_pairs) - 10} more" if len(missing_pairs) > 10 else "")
                )
            if empty_pcks:
                problems.append(f"{len(empty_pcks)} Streamed PCK file(s) are empty or contain no audio:\n"
                                + "\n".join(f"  - {name}" for name in empty_pcks[:10])
                                + (f"\n  ... and {len(empty_pcks) - 10} more" if len(empty_pcks) > 10 else ""))
            if corrupt_pcks:
                problems.append(f"{len(corrupt_pcks)} Streamed PCK file(s) are corrupted:\n"
                                + "\n".join(f"  - {name}" for name in corrupt_pcks[:10])
                                + (f"\n  ... and {len(corrupt_pcks) - 10} more" if len(corrupt_pcks) > 10 else ""))

            if problems:
                detail = "\n\n".join(problems)
                logger.warning("[File Check] WARNING: Issues found with streaming PCK files")
                title, message, _ = alert_dialogs.damaged_streamed_pcks(detail)
                QMetaObject.invokeMethod(
                    self, "_emitStreamingAlert",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, title),
                    Q_ARG(str, message),
                )
            else:
                logger.info(f"[File Check] All {len(streamed_files)} Streamed PCK files look healthy - all clear")

        except Exception as e:
            logger.error(f"[File Check] Error during check: {e}")

    @pyqtSlot(str, str)
    def _emitStreamingAlert(self, title, message):
        self.alertDialogRequested.emit(title, message, "")

    @pyqtSlot(int)
    def onLanguageTabChanged(self, index):

        self._load_language_tab(index)

    def _load_language_tab(self, index):
        if self._active_browser_handler:
            self._active_browser_handler.load_language_tab(index)
            return

        sorted_folders = sorted(
            self.language_folders.keys(),
            key=lambda x: (0, "") if x == "Full" else (1, x),
        )
        if index < 0 or index >= len(sorted_folders):
            return

        folder_name = sorted_folders[index]
        self.current_language_folder = folder_name
        folder_path = self.language_folders[folder_name]["path"]
        self._set_active_pck_filter(None, "")
        self._load_pck_files(folder_path)

    def _load_pck_files(self, directory: Path, file_filter=None, filter_tag=""):

        if file_filter is None:
            file_filter = self._active_pck_filter
        if not filter_tag:
            filter_tag = self._active_pck_filter_tag

        dir_key = str(directory)
        cache_key = dir_key if not filter_tag else f"{dir_key}::{filter_tag}"

        if cache_key == self._current_tree_key and self.index_ready:
            return

        self._current_directory = directory
        self._current_tree_key = cache_key

        self.treeCleared.emit()

        if cache_key in self._tree_cache:
            cached = self._tree_cache[cache_key]
            self._item_data = dict(cached["item_data"])
            self._pck_loaded = dict(cached["pck_loaded"])
            self._bnk_loaded = dict(cached["bnk_loaded"])
            self.treeItemsReady.emit(cached["items"])

            if cache_key in self._index_cache:
                self.file_id_index = self._index_cache[cache_key]
                # Restored caches may predate Persistent/Patch.pck; re-merge this tab's own Patch.pck so its WEMs stay searchable.
                try:
                    self._merge_patch_entries_into_index(self.file_id_index, self._current_directory)
                    self._index_cache[cache_key] = self.file_id_index
                except Exception as e:
                    logger.error(f"[Browser] Patch.pck index merge on restore failed: {e}")
                self.index_ready = True
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Index ready - %1 unique file IDs").replace("%1", str(len(self.file_id_index))))
            else:
                self._build_file_index(cached["pck_files"])

            return

        self._item_data.clear()
        self._pck_loaded.clear()
        self._bnk_loaded.clear()

        handler = self._active_browser_handler
        collect_pck_files = getattr(
            handler,
            "collect_pck_files",
            lambda d: sorted(d.glob("*.pck"), key=lambda p: p.name.lower()),
        )
        include_pck_file = getattr(
            handler,
            "include_pck_file",
            lambda p, folder, merge, hide: True,
        )
        format_pck_display_name = getattr(
            handler,
            "format_pck_display_name",
            lambda p, d: p.name,
        )

        pck_files = list(collect_pck_files(directory))
        if file_filter is not None:
            pck_files = [p for p in pck_files if file_filter(p)]
        if not pck_files:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "No PCK files found"))
            return

        items = []
        for pck_file in pck_files:
            if not include_pck_file(
                pck_file,
                self.current_language_folder,
                self.merge_wem_enabled,
                self.hide_useless_pck_enabled,
            ):
                continue

            pck_path = str(pck_file)
            item = {
                "fileName": format_pck_display_name(pck_file, directory),
                "itemId": "",
                "fileSize": "",
                "duration": "",
                "itemType": "PCK",
                "tags": "",
                "hasChildren": True,
                "depth": 0,
                "pckPath": pck_path,
                "isModified": False,
            }
            items.append(item)

            self._item_data[f"pck:{pck_path}"] = {
                "type": "pck",
                "path": pck_path,
            }

        # Surface Patch.pck/Hotfix.pck (which live in Persistent) carrying orphan BNKs with no SoundBank counterpart.
        # Only the override for the tab being listed, mirroring how SoundBank pcks are listed per language folder.
        persistent_dir = os.path.normcase(str(directory).replace("StreamingAssets", "Persistent"))
        orphan_sources = {}  # pristine_path -> override_name
        for info in self._get_orphan_patch_bnks().values():
            src = Path(info["path"])
            if os.path.normcase(str(src.parent)) == persistent_dir:
                orphan_sources.setdefault(str(src), info["override"])
        for src_path, override_name in orphan_sources.items():
            items.append({
                "fileName": override_name, "itemId": "", "fileSize": "", "duration": "",
                "itemType": "PCK", "tags": "", "hasChildren": True, "depth": 0,
                "pckPath": src_path, "isModified": False,
            })
            self._item_data[f"pck:{src_path}"] = {"type": "pck", "path": src_path}

        self._tree_cache[cache_key] = {
            "items": items,
            "item_data": dict(self._item_data),
            "pck_loaded": dict(self._pck_loaded),
            "bnk_loaded": dict(self._bnk_loaded),
            "pck_files": pck_files,
        }

        self.treeItemsReady.emit(items)
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Found %1 PCK files - building index...").replace("%1", str(len(items))))

        self._build_file_index(pck_files)

    @pyqtSlot(str, str)
    def onTreeItemExpanded(self, item_id, item_type):

        if item_type == "PCK":

            pass
        elif item_type == "BNK":
            self._expand_bnk_item(item_id)

    @pyqtSlot(str, str)
    def onItemCollapsed(self, item_id, item_type):

        if item_type == "PCK":

            self._pck_loaded.pop(item_id, None)

            to_remove = [k for k in self._bnk_loaded if k.startswith(item_id + ":")]
            for k in to_remove:
                self._bnk_loaded.pop(k, None)
        elif item_type == "BNK":

            to_remove = [k for k in self._bnk_loaded if k.endswith(f":{item_id}")]
            for k in to_remove:
                self._bnk_loaded.pop(k, None)

    @pyqtSlot(str)
    def expandPckItem(self, pck_path):
        logger.info(f"[ExpandPCK] expandPckItem called: {pck_path}")

        if pck_path in self._pck_loaded:
            logger.info("[ExpandPCK] PCK already loaded, returning")
            return

        self._pck_loaded[pck_path] = True
        logger.info("[ExpandPCK] Marking PCK as loaded and indexing")
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Indexing %1...").replace("%1", Path(pck_path).name))

        try:
            # Read pristine (backup-preferred) for overrides; emit/key under pck_path so the tree nests as displayed.
            indexer = PCKIndexer(self._pristine_read_path(pck_path))
            indexer.build_index()

            # A protected override source (Patch.pck/Hotfix.pck, maybe its .xxar_backup) lists only its orphan BNKs.
            # Counterpart-present ones are folded under their SoundBank, and pck_name carries the live name for staging.
            pck_base_name = Path(pck_path).name
            if pck_base_name.endswith(BACKUP_SUFFIX):
                pck_base_name = pck_base_name[:-len(BACKUP_SUFFIX)]
            is_protected_source = self._active_game().is_protected_pck(pck_base_name)
            orphan_ids = {
                info["bnk_id"] for info in self._get_orphan_patch_bnks().values()
                if info["path"] == pck_path
            } if is_protected_source else set()

            items = []

            # Sweep the banks once through a single handle, reading DIDX headers instead of whole banks.
            # An unreadable bank stays listed, as it did when the per-bank parse raised.
            non_empty_bnk_offsets = None
            if self.hide_empty_bnk_enabled:
                non_empty_bnk_offsets = set()
                with open(self._pristine_read_path(pck_path), "rb") as bnk_scan:
                    for bnk_info in indexer.index_data["banks"]:
                        try:
                            has_wems = count_didx_wems(
                                bnk_scan, bnk_info["offset"], bnk_info["size"]
                            ) > 0
                        except Exception:
                            has_wems = True
                        if has_wems:
                            non_empty_bnk_offsets.add(bnk_info["offset"])

            for bnk_info in indexer.index_data["banks"]:
                bnk_id = str(bnk_info["id"])

                if is_protected_source and bnk_info["id"] not in orphan_ids:
                    continue

                if non_empty_bnk_offsets is not None and bnk_info["offset"] not in non_empty_bnk_offsets:
                    continue

                data_key = f"bnk:{pck_path}:{bnk_id}"
                self._item_data[data_key] = {
                    "type": "bnk",
                    "file_id": bnk_info["id"],
                    "lang_id": bnk_info["lang_id"],
                    "pck_path": pck_path,
                    "metadata": bnk_info,
                }
                if is_protected_source:
                    self._item_data[data_key]["pck_name"] = pck_base_name

                items.append({
                    "fileName": f"{bnk_id}.bnk",
                    "itemId": bnk_id,
                    "fileSize": self._format_size(bnk_info["size"]),
                    "duration": "",
                    "itemType": "BNK",
                    "tags": "",
                    "hasChildren": True,
                    "depth": 1,
                    "pckPath": pck_path,
                    "isModified": False,
                    "parentPck": pck_path,
                })

            if not is_protected_source:
                for wem_info in indexer.index_data["sounds"] + indexer.index_data["externals"]:
                    # Merge on: skip a streamed WEM also embedded in a BNK (shown merged there); keep standalone ones.
                    if self.merge_wem_enabled and any(
                        location.get("type") == "wem_embedded"
                        for location in self.file_id_index.get(wem_info["id"], [])
                    ):
                        continue
                    wem_id = str(wem_info["id"])
                    data_key = f"wem:{pck_path}:{wem_id}"
                    self._item_data[data_key] = {
                        "type": "wem",
                        "file_id": wem_info["id"],
                        "lang_id": wem_info["lang_id"],
                        "pck_path": pck_path,
                        "metadata": wem_info,
                    }

                    tag_text = ""
                    duration_text = ""
                    display_name = f"{wem_id}.wem"
                    try:
                        wem_bytes = indexer.extract_single_file(
                            wem_info["id"], "wem", wem_info["lang_id"]
                        )
                        duration_text = self._get_wem_duration(wem_bytes)
                        sound_info = self._lookup_sound_info(wem_bytes, wem_info["id"])
                        if sound_info:
                            sound_name = str(sound_info.get("name", "")).strip()
                            if sound_name:
                                display_name = sound_name
                            tag_text = sound_name
                            if sound_info["tags"]:
                                tag_text += f" [{', '.join(sound_info['tags'])}]"
                    except Exception:
                        pass

                    items.append({
                        "fileName": display_name,
                        "itemId": wem_id,
                        "fileSize": self._format_size(wem_info["size"]),
                        "duration": duration_text,
                        "itemType": "WEM",
                        "merged": False,
                        "tags": tag_text,
                        "hasChildren": False,
                        "depth": 1,
                        "pckPath": pck_path,
                        "isModified": False,
                        "parentPck": pck_path,
                    })

            logger.info(f"[ExpandPCK] Emitting {len(items)} items via treeItemsReady")
            self.treeItemsReady.emit(items)
            self.statusUpdate.emit(
                QCoreApplication.translate("Application", "Loaded %1 files from %2").replace("%1", str(len(items))).replace("%2", Path(pck_path).name)
            )
            logger.info("[ExpandPCK] expandPckItem completed successfully")

        except Exception as e:
            logger.error(f"[ExpandPCK] Error during expansion: {e}")
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Error loading %1: %2").replace("%1", Path(pck_path).name).replace("%2", str(e)))

    def _expand_bnk_item(self, bnk_id: str):

        bnk_data = None
        for key, data in self._item_data.items():
            if key.startswith("bnk:") and str(data.get("file_id")) == bnk_id:
                bnk_data = data
                break

        if not bnk_data:
            logger.warning(f"[ExpandBNK] BNK {bnk_id} not found in loaded items; cannot expand")
            return

        load_key = f"{bnk_data['pck_path']}:{bnk_id}"
        if load_key in self._bnk_loaded:
            return
        self._bnk_loaded[load_key] = True

        try:
            indexer = PCKIndexer(self._pristine_read_path(bnk_data["pck_path"]))
            indexer.build_index()
            bnk_bytes = indexer.extract_single_file(
                bnk_data["file_id"], "bnk", bnk_data["lang_id"]
            )

            bnk_indexer = BNKIndexer(bnk_bytes)
            wem_list = bnk_indexer.parse_didx()
            logger.info(f"[ExpandBNK] BNK {bnk_id}: loaded {len(wem_list)} embedded WEM(s)")

            # Pair against the shared streamed index so merge works for SoundBank and orphan Patch.pck BNKs alike.
            streaming_wem_data = self._get_streaming_streamed_wem_index() if self.merge_wem_enabled else {}

            items = []
            for wem_info in wem_list:
                wem_id = wem_info["wem_id"]
                streaming = streaming_wem_data.get(wem_id) if self.merge_wem_enabled else None

                display_size = wem_info["size"]
                is_merged = False
                if streaming:
                    streamed_wem, streamed_pck_path = streaming
                    if streamed_wem["size"] > wem_info["size"]:
                        display_size = streamed_wem["size"]
                        is_merged = True

                data_key = f"wem_embedded:{bnk_data['pck_path']}:{bnk_data['file_id']}:{wem_id}"
                item_meta = {
                    "type": "wem_embedded",
                    "wem_id": wem_id,
                    "bnk_id": bnk_data["file_id"],
                    "bnk_bytes": bnk_bytes,
                    "pck_path": bnk_data["pck_path"],
                    "lang_id": bnk_data.get("lang_id", 0),
                }
                if bnk_data.get("pck_name"):
                    # Orphan BNK shown under Patch.pck: stage under the live override name, not the pristine source path.
                    item_meta["pck_name"] = bnk_data["pck_name"]
                if streaming:
                    streamed_wem, streamed_pck_path = streaming
                    item_meta["streaming_wem"] = streamed_wem
                    item_meta["streaming_pck_path"] = streamed_pck_path

                self._item_data[data_key] = item_meta

                tag_text = ""
                duration_text = ""
                display_name = f"{wem_id}.wem"
                try:
                    if streaming:

                        streamed_wem, streamed_pck_path = streaming
                        streaming_indexer = PCKIndexer(streamed_pck_path)
                        streaming_indexer.build_index()
                        wem_bytes = streaming_indexer.extract_single_file(streamed_wem["id"], "wem", streamed_wem["lang_id"])
                    else:

                        wem_bytes = bnk_indexer.extract_wem(wem_id)

                    duration_text = self._get_wem_duration(wem_bytes)
                    sound_info = self._lookup_sound_info(wem_bytes, wem_id)
                    if sound_info:
                        sound_name = str(sound_info.get("name", "")).strip()
                        if sound_name:
                            display_name = sound_name
                        tag_text = sound_name
                        if sound_info["tags"]:
                            tag_text += f" [{', '.join(sound_info['tags'])}]"
                except Exception:
                    pass

                items.append({
                    "fileName": display_name,
                    "itemId": str(wem_id),
                    "fileSize": self._format_size(display_size),
                    "duration": duration_text,
                    "itemType": "WEM",
                    "merged": is_merged,
                    "tags": tag_text,
                    "hasChildren": False,
                    "depth": 2,
                    "pckPath": bnk_data["pck_path"],
                    "isModified": False,
                    "parentBnk": str(bnk_data["file_id"]),
                })

            # Surface override-only WEMs (Patch/Hotfix BNKs) under the StreamingAssets SoundBank so staged replacements target a stable PCK name.
            # Skipped when this BNK is itself an orphan shown under Patch.pck — its WEMs are already listed above.
            existing_wem_ids = {w["wem_id"] for w in wem_list}
            try:
                if self.game_root_dir and not bnk_data.get("pck_name"):
                    persistent_root = Path(self.game_root_dir).joinpath(
                        *self._active_game().persistent_audio_subpath
                    )
                    for patch_path, override_name in find_patch_pck_sources(
                        persistent_root, self._active_game()
                    ):
                        read_path = self._pristine_read_path(patch_path)
                        try:
                            patch_pck_idx = PCKIndexer(read_path).build_index()
                        except Exception:
                            continue
                        matching_bank = next(
                            (b for b in patch_pck_idx.get("banks", [])
                             if b["id"] == bnk_data["file_id"]),
                            None,
                        )
                        if not matching_bank:
                            continue
                        try:
                            with open(read_path, "rb") as pf:
                                pf.seek(matching_bank["offset"])
                                patch_bnk_bytes = pf.read(matching_bank["size"])
                            patch_bnk_indexer = BNKIndexer(patch_bnk_bytes)
                            patch_wem_list = patch_bnk_indexer.parse_didx()
                        except Exception as e:
                            logger.error(f"[Browser] Failed reading {override_name} BNK {bnk_data['file_id']}: {e}")
                            continue

                        for p_wem_info in patch_wem_list:
                            p_wem_id = p_wem_info["wem_id"]
                            if p_wem_id in existing_wem_ids:
                                continue
                            existing_wem_ids.add(p_wem_id)

                            data_key = f"wem_embedded:{bnk_data['pck_path']}:{bnk_data['file_id']}:{p_wem_id}"
                            p_item_meta = {
                                "type": "wem_embedded",
                                "wem_id": p_wem_id,
                                "bnk_id": bnk_data["file_id"],
                                "bnk_bytes": patch_bnk_bytes,
                                "pck_path": bnk_data["pck_path"],
                                "lang_id": bnk_data.get("lang_id", 0),
                                "source_pck_path": patch_path,
                                "source_override": override_name,
                            }
                            # The patch BNK only carries the prefetch; pair it with the full streamed copy so playback isn't truncated.
                            p_streaming = streaming_wem_data.get(p_wem_id) if self.merge_wem_enabled else None
                            p_display_size = p_wem_info["size"]
                            p_is_merged = False
                            if p_streaming:
                                p_streamed_wem, p_streamed_pck_path = p_streaming
                                p_item_meta["streaming_wem"] = p_streamed_wem
                                p_item_meta["streaming_pck_path"] = p_streamed_pck_path
                                if p_streamed_wem["size"] > p_wem_info["size"]:
                                    p_display_size = p_streamed_wem["size"]
                                    p_is_merged = True
                            self._item_data[data_key] = p_item_meta

                            tag_text = ""
                            duration_text = ""
                            display_name = f"{p_wem_id}.wem"
                            try:
                                if p_streaming:
                                    p_streamed_wem, p_streamed_pck_path = p_streaming
                                    p_streaming_indexer = PCKIndexer(p_streamed_pck_path)
                                    p_streaming_indexer.build_index()
                                    p_wem_bytes = p_streaming_indexer.extract_single_file(
                                        p_streamed_wem["id"], "wem", p_streamed_wem["lang_id"]
                                    )
                                else:
                                    p_wem_bytes = patch_bnk_indexer.extract_wem(p_wem_id)
                                duration_text = self._get_wem_duration(p_wem_bytes)
                                sound_info = self._lookup_sound_info(p_wem_bytes, p_wem_id)
                                if sound_info:
                                    sound_name = str(sound_info.get("name", "")).strip()
                                    if sound_name:
                                        display_name = sound_name
                                    tag_text = sound_name
                                    if sound_info["tags"]:
                                        tag_text += f" [{', '.join(sound_info['tags'])}]"
                            except Exception:
                                pass

                            items.append({
                                "fileName": display_name,
                                "itemId": str(p_wem_id),
                                "fileSize": self._format_size(p_display_size),
                                "duration": duration_text,
                                "itemType": "WEM",
                                "merged": p_is_merged,
                                "tags": tag_text,
                                "hasChildren": False,
                                "depth": 2,
                                "pckPath": bnk_data["pck_path"],
                                "isModified": False,
                                "parentBnk": str(bnk_data["file_id"]),
                            })
            except Exception as e:
                logger.error(f"[Browser] Patch.pck merge in BNK view failed: {e}")

            self.treeItemsReady.emit(items)

        except Exception as e:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Error loading BNK %1: %2").replace("%1", bnk_id).replace("%2", str(e)))

    @pyqtSlot(str, str, str)
    def onTreeItemDoubleClicked(self, item_id, item_type, pck_path):
        logger.info(f"[PlayButton] onTreeItemDoubleClicked called: id={item_id}, type={item_type}, pck={pck_path}")

        meta = self._find_item_meta(item_id, item_type, pck_path)
        if not meta:
            logger.info("[PlayButton] No meta found in _item_data, checking match metadata")

            meta_key = f"{item_id}:{pck_path}"
            if meta_key in self._match_metadata:
                meta = self._match_metadata[meta_key]
                logger.info(f"[PlayButton] Found in match metadata: {meta}")
            else:
                logger.info("[PlayButton] Not in match metadata either")

                if not pck_path or not Path(pck_path).exists():
                    logger.info(f"[PlayButton] Invalid pck_path: {pck_path}")
                    return

                meta = {
                    "type": item_type or "wem",
                    "pck_path": pck_path,
                    "file_id": item_id,
                    "lang_id": "0",
                }
                logger.info(f"[PlayButton] Created minimal meta from params: {meta}")

        logger.info(f"[PlayButton] Playing audio, type={meta.get('type')}")
        if meta["type"] == "wem":
            self._play_wem_from_pck(meta)
        elif meta["type"] == "wem_embedded":
            self._play_wem_from_bnk(meta)

    def _play_wem_from_pck(self, meta):

        try:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Loading audio..."))
            indexer = PCKIndexer(self._pristine_read_path(meta["pck_path"]))
            indexer.build_index()
            wem_bytes = indexer.extract_single_file(
                meta["file_id"], "wem", meta["lang_id"]
            )

            cache_key = self.cache_manager.get_cache_key(
                meta["pck_path"], meta["file_id"], "wem"
            )
            self.audio_player.play_wem(wem_bytes, cache_key)

            self.nowPlayingUpdate.emit(QCoreApplication.translate("Application", "Playing: %1.wem").replace("%1", str(meta['file_id'])))
            self.playbackStateUpdate.emit(True, False, True)
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Playing %1.wem").replace("%1", str(meta['file_id'])))

        except Exception as e:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Playback Error"), str(e))

    def _play_wem_from_bnk(self, meta):

        try:
            if "streaming_wem" in meta and "streaming_pck_path" in meta:
                sw = meta["streaming_wem"]
                wem_id = sw["id"]
                indexer = PCKIndexer(meta["streaming_pck_path"])
                indexer.build_index()
                wem_bytes = indexer.extract_single_file(wem_id, "wem", sw["lang_id"])
                cache_key = self.cache_manager.get_cache_key(
                    meta["pck_path"], wem_id, "wem_streaming"
                )
            else:
                if "bnk_bytes" not in meta:
                    self.statusUpdate.emit(QCoreApplication.translate("Application", "Extracting BNK from PCK..."))
                    indexer = PCKIndexer(self._pristine_read_path(meta["pck_path"]))
                    indexer.build_index()
                    bnk_bytes = indexer.extract_single_file(
                        meta["bnk_id"], "bnk", meta.get("lang_id", 0)
                    )
                else:
                    bnk_bytes = meta["bnk_bytes"]

                bnk_indexer = BNKIndexer(bnk_bytes)
                bnk_indexer.parse_didx()
                wem_id = meta.get("wem_id") or meta.get("file_id")
                wem_bytes = bnk_indexer.extract_wem(wem_id)
                cache_key = self.cache_manager.get_cache_key(
                    meta["pck_path"], f"{meta['bnk_id']}_{wem_id}", "wem_bnk"
                )

            self.audio_player.play_wem(wem_bytes, cache_key)
            self.nowPlayingUpdate.emit(
                QCoreApplication.translate("Application", "Playing: %1.wem (from BNK %2)").replace("%1", str(wem_id)).replace("%2", str(meta.get('bnk_id', '')))
            )
            self.playbackStateUpdate.emit(True, False, True)
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Playing %1.wem from BNK").replace("%1", str(wem_id)))

        except Exception as e:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Playback Error"), str(e))

    @pyqtSlot()
    def play(self):
        self.audio_player.play()

    @pyqtSlot()
    def pause(self):
        self.audio_player.pause()

    @pyqtSlot()
    def stop(self):
        self.audio_player.stop()
        self.nowPlayingUpdate.emit(QCoreApplication.translate("Application", "Not playing"))
        self.progressUpdate.emit(0.0, "00:00 / 00:00")
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Stopped"))

    @pyqtSlot(str)
    def playUrl(self, url):
        try:
            self.audio_player.play_url(url)
        except Exception as e:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Preview Error"), str(e))

    @pyqtSlot(int)
    def setVolume(self, value):
        self.audio_player.set_volume(value)

    @pyqtSlot(float)
    def seekTo(self, position):

        if self._playback_duration > 0:
            self.audio_player.set_position(int(position * self._playback_duration))

    def _on_playback_state_changed(self, state: str):
        state_names = {
            "playing": QCoreApplication.translate("Application", "playing"),
            "paused": QCoreApplication.translate("Application", "paused"),
            "stopped": QCoreApplication.translate("Application", "stopped"),
        }
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Playback: %1").replace("%1", state_names.get(state, state)))
        has_audio = self.audio_player.current_file is not None
        if state == "playing":
            self.playbackStateUpdate.emit(True, False, True)
        elif state == "paused":
            self.playbackStateUpdate.emit(False, True, True)
        elif state == "stopped":
            self.playbackStateUpdate.emit(False, False, has_audio)

    def _on_position_changed(self, position):
        if self._playback_duration > 0:
            norm = position / self._playback_duration
            time_str = f"{self._format_time(position)} / {self._format_time(self._playback_duration)}"
            self.progressUpdate.emit(norm, time_str)

    def _on_duration_changed(self, duration):
        self._playback_duration = duration

    def _on_playback_error(self, error):
        self.errorOccurred.emit(QCoreApplication.translate("Application", "Playback Error"), error)

    @pyqtSlot(bool)
    def setMergeWem(self, enabled):

        if self.merge_wem_enabled != enabled:
            self.merge_wem_enabled = enabled
            self._invalidate_caches()

            if self.current_language_folder:
                folder_path = self.language_folders[self.current_language_folder]["path"]
                self._load_pck_files(folder_path)
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Merge mode enabled") if enabled else QCoreApplication.translate("Application", "Merge mode disabled"))

    @pyqtSlot(bool)
    def setHideUselessPck(self, enabled):

        if self.hide_useless_pck_enabled != enabled:
            self.hide_useless_pck_enabled = enabled
            self._invalidate_caches()

            if self.current_language_folder:
                folder_path = self.language_folders[self.current_language_folder]["path"]
                self._load_pck_files(folder_path)
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Hide useless PCK enabled") if enabled else QCoreApplication.translate("Application", "Hide useless PCK disabled"))

    @pyqtSlot(bool)
    def setHideEmptyBnk(self, enabled):
        if self.hide_empty_bnk_enabled != enabled:
            self.hide_empty_bnk_enabled = enabled
            self.hideEmptyBnkChanged.emit(enabled)
            self._invalidate_caches()

            if self.current_language_folder:
                folder_path = self.language_folders[self.current_language_folder]["path"]
                self._load_pck_files(folder_path)
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Hide empty BNK enabled") if enabled else QCoreApplication.translate("Application", "Hide empty BNK disabled"))

            try:
                if self.settings_file.exists():
                    with open(self.settings_file, "r") as f:
                        settings = json.load(f)
                else:
                    settings = {}
                settings["hide_empty_bnk"] = enabled
                self.settings_file.parent.mkdir(parents=True, exist_ok=True)
                with open(self.settings_file, "w") as f:
                    json.dump(settings, f, indent=2)
            except Exception as e:
                logger.error(f"[Audio Browser] Error saving hide_empty_bnk setting: {e}")

    @pyqtSlot(bool)
    def setNormalizeAudio(self, enabled):
        self.normalize_audio_enabled = enabled
        self.normalizeAudioChanged.emit(enabled)
        try:
            if self.settings_file.exists():
                with open(self.settings_file, "r") as f:
                    settings = json.load(f)
            else:
                settings = {}
            settings["normalize_audio"] = enabled
            self.settings_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.settings_file, "w") as f:
                json.dump(settings, f, indent=2)
        except Exception as e:
            logger.error(f"[Audio Browser] Error saving normalize setting: {e}")

    @pyqtSlot(int)
    def setNormalizeTargetLufs(self, lufs):
        self.normalize_target_lufs = lufs
        self.normalizeTargetLufsChanged.emit(lufs)
        try:
            if self.settings_file.exists():
                with open(self.settings_file, "r") as f:
                    settings = json.load(f)
            else:
                settings = {}
            settings["normalize_target_lufs"] = lufs
            self.settings_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.settings_file, "w") as f:
                json.dump(settings, f, indent=2)
        except Exception as e:
            logger.error(f"[Audio Browser] Error saving normalize_target_lufs setting: {e}")

    @pyqtSlot(str, str, str)
    def setChangeLoopPointMode(self, pck_file: str, tracker_key: str, mode):
        if self._refuse_if_writing():
            return
        replacements = self.mod_manager.get_all_replacements()
        file_changes = replacements.get(pck_file, {})
        repl_info = file_changes.get(tracker_key)
        if not repl_info:
            return

        handler = self._active_browser_handler
        is_applicable = getattr(handler, "is_loop_entry_applicable", None)
        normalize_mode = getattr(handler, "normalize_loop_mode", None)
        if not callable(is_applicable) or not callable(normalize_mode):
            return
        if not is_applicable(pck_file, repl_info):
            return

        normalized = normalize_mode(mode)
        current_mode = normalize_mode(repl_info.get("loop_point_mode", "auto"))
        if current_mode == normalized:
            return

        update_fields = {"loop_point_mode": normalized}
        if normalized == "manual":
            normalize_manual = getattr(handler, "normalize_loop_manual_ms", None)
            get_suggested = getattr(handler, "_get_suggested_manual_ms", None)
            if callable(normalize_manual) and callable(get_suggested):
                current_manual_ms = normalize_manual(
                    repl_info.get("loop_point_manual_ms", 0)
                )
                if current_manual_ms <= 0:
                    suggested_ms = normalize_manual(get_suggested(repl_info))
                    if suggested_ms > 0:
                        update_fields["loop_point_manual_ms"] = suggested_ms

        if self.mod_manager.update_replacement_fields(
            pck_file,
            tracker_key,
            **update_fields,
        ):
            self.statusUpdate.emit(
                QCoreApplication.translate(
                    "Application",
                    "Loop point mode updated for %1 (%2).",
                )
                .replace("%1", pck_file)
                .replace("%2", tracker_key)
            )

    @staticmethod
    def _parse_duration_to_ms(duration_text: str):
        # Accept "mm:ss.SSS", "mm:ss", or plain milliseconds; return int ms or None.
        text = (duration_text or "").strip()
        if not text:
            return None
        if ":" not in text:
            try:
                return round(float(text))
            except ValueError:
                return None
        minutes_part, _, seconds_part = text.partition(":")
        seconds_str, _, millis_str = seconds_part.partition(".")
        try:
            minutes = int(minutes_part)
            seconds = int(seconds_str)
            millis = int((millis_str + "000")[:3]) if millis_str else 0
        except ValueError:
            return None
        return (minutes * 60 + seconds) * 1000 + millis

    @pyqtSlot(str, str, str)
    def setChangeLoopPointManualMs(self, pck_file: str, tracker_key: str, duration_text):
        if self._refuse_if_writing():
            return
        replacements = self.mod_manager.get_all_replacements()
        file_changes = replacements.get(pck_file, {})
        repl_info = file_changes.get(tracker_key)
        if not repl_info:
            return

        handler = self._active_browser_handler
        is_applicable = getattr(handler, "is_loop_entry_applicable", None)
        normalize_manual = getattr(handler, "normalize_loop_manual_ms", None)
        if not callable(is_applicable) or not callable(normalize_manual):
            return
        if not is_applicable(pck_file, repl_info):
            return

        parsed_ms = self._parse_duration_to_ms(duration_text)
        if parsed_ms is None:
            self.statusUpdate.emit(
                QCoreApplication.translate(
                    "Application",
                    "Invalid loop duration format. Use mm:ss.SSS.",
                )
            )
            return

        normalized = normalize_manual(parsed_ms)
        current = normalize_manual(repl_info.get("loop_point_manual_ms", 0))
        if current == normalized:
            return

        if self.mod_manager.update_replacement_fields(
            pck_file,
            tracker_key,
            loop_point_manual_ms=normalized,
        ):
            self.statusUpdate.emit(
                QCoreApplication.translate(
                    "Application",
                    "Loop point manual duration updated for %1 (%2).",
                )
                .replace("%1", pck_file)
                .replace("%2", tracker_key)
            )

    @pyqtSlot(str, str, bool)
    def setChangeVolumeEnabled(self, pck_file, tracker_key, enabled):
        if self._refuse_if_writing():
            return
        replacements = self.mod_manager.get_all_replacements()
        file_changes = replacements.get(pck_file, {})
        repl_info = file_changes.get(tracker_key)
        if not repl_info:
            return
        current = bool(repl_info.get("volume_enabled", True))
        if current == enabled:
            return
        self.mod_manager.update_replacement_fields(
            pck_file, tracker_key, volume_enabled=enabled,
        )

    @pyqtSlot(str, str, str)
    def setChangeVolumeDb(self, pck_file: str, tracker_key: str, volume_text):
        if self._refuse_if_writing():
            return
        replacements = self.mod_manager.get_all_replacements()
        file_changes = replacements.get(pck_file, {})
        repl_info = file_changes.get(tracker_key)
        if not repl_info:
            return

        handler = self._active_browser_handler
        is_applicable = getattr(handler, "is_loop_entry_applicable", None)
        normalize_vol = getattr(handler, "normalize_volume_db", None)
        if not callable(is_applicable) or not callable(normalize_vol):
            return
        if not is_applicable(pck_file, repl_info):
            return

        try:
            parsed = float(volume_text)
        except (ValueError, TypeError):
            return

        normalized = normalize_vol(parsed)
        current = normalize_vol(repl_info.get("volume_db", 0.0))
        if current == normalized:
            return

        if self.mod_manager.update_replacement_fields(
            pck_file,
            tracker_key,
            volume_db=normalized,
        ):
            self.statusUpdate.emit(
                QCoreApplication.translate(
                    "Application",
                    "Volume updated to %3 dB for %1 (%2).",
                )
                .replace("%1", pck_file)
                .replace("%2", tracker_key)
                .replace("%3", str(normalized))
            )

    @pyqtSlot(str)
    def search(self, query):

        query = query.strip()
        if not query:
            return

        if not self.index_ready:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Index still building... Please wait"))
            return

        matches = []

        def _make_match(fid, name, tags, loc):
            return {
                "fileId": str(fid),
                "name": name,
                "tags": tags,
                "type": loc["type"],
                "pckPath": loc["pck_path"],
                "bnkId": str(loc.get("bnk_id", "")),
            }

        if query.isdigit():
            file_id = int(query)
            if file_id in self.file_id_index:
                for loc in self.file_id_index[file_id]:
                    matches.append(_make_match(file_id, QCoreApplication.translate("Application", "File %1").replace("%1", str(file_id)), "", loc))

        if not matches:
            tag_results = self.sound_db.search_by_tag(query)
            name_results = self.sound_db.search_by_name(query)
            all_results = {**tag_results, **name_results}

            for sound_hash, info in all_results.items():
                for file_id in info.get("file_ids", []):
                    if file_id in self.file_id_index:
                        tag_str = ", ".join(info.get("tags", []))
                        for loc in self.file_id_index[file_id]:
                            matches.append(_make_match(
                                file_id, info.get("name", f"File {file_id}"), tag_str, loc))

        if not matches:
            query_lower = query.lower()
            for file_id in self.file_id_index:
                if query_lower in str(file_id):
                    for loc in self.file_id_index[file_id]:
                        matches.append(_make_match(file_id, QCoreApplication.translate("Application", "File %1").replace("%1", str(file_id)), "", loc))
                    if len(matches) >= 100:
                        break

        # Filter prefix covers voices too, not only Streamed_SFX_.
        streamed_prefix = self._active_game().streamed_pck_filter_prefix
        if self.merge_wem_enabled and matches:
            # Drop a streamed copy only when the same id also lives in a non-streamed pck (its BNK/SoundBank/Patch).
            # A streamed-only WEM (a full track with no embedded copy) has no duplicate, so keep it findable.
            tagged = [(m, Path(m["pckPath"]).name.startswith(streamed_prefix)) for m in matches]

            non_streamed_ids = {m["fileId"] for m, streamed in tagged if not streamed}

            matches = [m for m, streamed in tagged
                       if not (streamed and m["fileId"] in non_streamed_ids)]

        if matches:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Found %1 match(es) for '%2'").replace("%1", str(len(matches))).replace("%2", query))
            self.searchResultsReady.emit(query, matches)
        else:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "No files found matching '%1'").replace("%1", query))

    @pyqtSlot(str, str, str, str)
    def navigateToSearchResult(self, file_id: str, item_type, pck_path, bnk_id):
        logger.info(f"[Navigate] navigateToSearchResult called: id={file_id}, type={item_type}, pck={pck_path}, bnk={bnk_id}")

        if not pck_path:
            logger.info("[Navigate] No pck_path provided")
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Cannot navigate to file %1").replace("%1", file_id))
            return

        streamed_prefix = self._active_game().streamed_pck_prefix
        if self.merge_wem_enabled and Path(pck_path).name.startswith(streamed_prefix):
            logger.info(f"[Navigate] {streamed_prefix}* detected with merge enabled, "
                "looking up file_id_index")
            file_id_int = int(file_id) if file_id.isdigit() else file_id
            locs = self.file_id_index.get(file_id_int, [])

            alt_loc = None
            for loc in locs:
                if loc.get("type") == "wem_embedded" and not Path(loc["pck_path"]).name.startswith(streamed_prefix):
                    alt_loc = loc
                    break
            if alt_loc:
                pck_path = alt_loc["pck_path"]
                bnk_id = str(alt_loc.get("bnk_id", ""))
                item_type = "wem_embedded"
                logger.info(f"[Navigate] Redirected to: pck={pck_path}, bnk={bnk_id}, type={item_type}")
            else:
                logger.info("[Navigate] No alternative location found in file_id_index")

        needs_delay = False
        if pck_path not in self._pck_loaded:
            logger.info(f"[Navigate] PCK not loaded, expanding: {pck_path}")
            self.expandPckItem(pck_path)
            needs_delay = True

        if bnk_id and item_type == "wem_embedded":
            load_key = f"{pck_path}:{bnk_id}"
            if load_key not in self._bnk_loaded:
                logger.info(f"[Navigate] BNK not loaded, expanding: {bnk_id}")
                self._expand_bnk_item(bnk_id)
                needs_delay = True

        if needs_delay:
            logger.info("[Navigate] Delaying navigation by 500ms to let tree update")
            QTimer.singleShot(500, lambda: self._do_navigate(file_id, pck_path, bnk_id))
        else:
            self._do_navigate(file_id, pck_path, bnk_id)

    def _do_navigate(self, file_id: str, pck_path, bnk_id=""):
        logger.info(f"[Navigate] Emitting navigateToItem: {file_id}, {pck_path}, bnk={bnk_id}")
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Navigated to file %1 in %2").replace("%1", file_id).replace("%2", Path(pck_path).name))
        self.navigateToItem.emit(file_id, pck_path, bnk_id if bnk_id else "")

    @pyqtSlot()
    def clearSearch(self):
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Ready"))

    @pyqtSlot(str, str, str, bool, str)
    def replaceWithCustomAudio(self, item_id, item_type, pck_path, normalize=True, parent_bnk=""):

        if self._refuse_if_writing():
            return
        meta = self._find_item_meta(item_id, item_type, pck_path, parent_bnk)
        if not meta:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Error"), QCoreApplication.translate("Application", "Could not find item data"))
            return

        filename = NativeDialogs.get_open_file(
            QCoreApplication.translate("Application", "Select Custom Audio"),
            filter_str=QCoreApplication.translate("Application", "Audio Files (%1);;All Files (*)").replace("%1", "*.mp3 *.wav *.wem *.flac *.ogg *.m4a"),
            remember_key="custom_audio_replace",
        )
        if not filename:
            return

        # A write can start while the file dialog is open, and the loading popup must not open over a refused start.
        if self._refuse_if_writing():
            return

        self.loadingStarted.emit(QCoreApplication.translate("Application", "Converting audio..."))
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Processing your custom audio..."))

        game = self._active_game()
        persistent_root = Path(self.game_root_dir).joinpath(*game.persistent_audio_subpath) if self.game_root_dir else None
        worker = ReplaceAudioWorker(filename, meta, normalize, self.mod_manager, self._audio_root, persistent_root, self.normalize_target_lufs)
        worker.progress.connect(self._on_replace_progress)
        worker.finished.connect(self._on_replace_finished)
        # The worker stages the replacement into the tracker, so it holds the game lock like a write.
        self._start_write("replace", worker)

    def _on_replace_progress(self, message):
        self.loadingStarted.emit(message)
        self.statusUpdate.emit(message)

    def _on_replace_finished(self, success, message):
        self.loadingFinished.emit()

        if success:
            self.statusUpdate.emit(message)
            self._emit_changes_count()
        elif message.startswith("WWISE:"):
            self.wwiseErrorDialog.emit(
                QCoreApplication.translate("Application", "Wwise Required"),
                QCoreApplication.translate("Application", message[6:])
            )
        else:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Error: Failed to stage replacement"))
            self.errorOccurred.emit(
                QCoreApplication.translate("Application", "Error"),
                QCoreApplication.translate("Application", "Failed to stage replacement:\n%1").replace("%1", message)
            )

    @pyqtSlot(str, str, str, str)
    def exportAsWav(self, item_id, item_type, pck_path, parent_bnk=""):

        meta = self._find_item_meta(item_id, item_type, pck_path, parent_bnk)
        if not meta:
            return

        file_id = meta.get("file_id", meta.get("wem_id"))

        filename = NativeDialogs.get_save_file(
            QCoreApplication.translate("Application", "Export as WAV"),
            filter_str=QCoreApplication.translate("Application", "WAV Files (%1)").replace("%1", "*.wav"),
            remember_key="export_wav",
            default_filename=f"{file_id}.wav",
        )
        if not filename:
            return

        try:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Exporting audio..."))

            if meta["type"] == "wem":
                indexer = PCKIndexer(self._pristine_read_path(meta["pck_path"]))
                indexer.build_index()
                wem_bytes = indexer.extract_single_file(meta["file_id"], "wem", meta["lang_id"])
            else:

                if "streaming_wem" in meta and "streaming_pck_path" in meta:
                    sw = meta["streaming_wem"]
                    indexer = PCKIndexer(meta["streaming_pck_path"])
                    indexer.build_index()
                    wem_bytes = indexer.extract_single_file(sw["id"], "wem", sw["lang_id"])
                else:
                    bnk_indexer = BNKIndexer(meta["bnk_bytes"])
                    bnk_indexer.parse_didx()
                    wem_bytes = bnk_indexer.extract_wem(meta["wem_id"])

            temp_wem = Path(tempfile.mktemp(suffix=".wem", dir=str(get_temp_dir())))
            temp_wem.write_bytes(wem_bytes)

            converter = AudioConverter()
            converter.wem_to_wav(str(temp_wem), filename)
            temp_wem.unlink()

            self.statusUpdate.emit(QCoreApplication.translate("Application", "Exported to %1").replace("%1", Path(filename).name))

        except Exception as e:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Export failed"))
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Export Error"), str(e))

    @pyqtSlot(str, str, str, str)
    def muteAudio(self, item_id, item_type, pck_path, parent_bnk=""):

        if self._refuse_if_writing():
            return
        meta = self._find_item_meta(item_id, item_type, pck_path, parent_bnk)
        if not meta:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Error"), QCoreApplication.translate("Application", "Could not find item data"))
            return

        try:
            pck_file_path = Path(meta["pck_path"])
            pck_filename = _staging_pck_key(meta, self._audio_root)

            self.statusUpdate.emit(QCoreApplication.translate("Application", "Creating silent audio replacement..."))

            if meta["type"] == "wem":
                file_id = meta["file_id"]
                lang_id = meta["lang_id"]
                bnk_id = None
            else:
                file_id = meta["wem_id"]
                lang_id = meta.get("lang_id", 0)
                bnk_id = meta["bnk_id"]

                logger.info(f"[DEBUG] muteAudio: Detected lang_id={lang_id} for pck: {pck_filename}")

            silent_wav = Path(tempfile.mktemp(suffix=".wav", dir=str(get_temp_dir())))
            sample_rate = 48000
            duration_samples = int(0.1 * sample_rate)

            with wave.open(str(silent_wav), 'w') as wav_file:
                wav_file.setnchannels(2)
                wav_file.setsampwidth(2)
                wav_file.setframerate(sample_rate)

                silent_data = struct.pack('<h', 0) * (duration_samples * 2)
                wav_file.writeframes(silent_data)

            self.statusUpdate.emit(QCoreApplication.translate("Application", "Converting silent audio to WEM..."))
            converter = AudioConverter()
            try:
                wem_file = converter.wav_to_wem(str(silent_wav))
            except RuntimeError as e:
                error_msg = str(e)

                if "Wwise is not installed" in error_msg or "Wwise Not" in error_msg:
                    self.wwiseErrorDialog.emit(QCoreApplication.translate("Application", "Wwise Required"), QCoreApplication.translate("Application", error_msg))
                    silent_wav.unlink()
                    return
                else:
                    raise
            finally:

                if silent_wav.exists():
                    silent_wav.unlink()

            self.mod_manager.add_replacement(
                pck_filename, file_id, str(wem_file),
                "wem" if bnk_id is None else "bnk",
                lang_id, bnk_id,
            )

            # Base must be the audio root: pck_filename can already include the lang folder.
            game = self._active_game()
            persistent_path = Path(self.game_root_dir).joinpath(*game.persistent_audio_subpath) if self.game_root_dir else pck_file_path.parent
            self.mod_manager.set_persistent_path(str(persistent_path))

            self.statusUpdate.emit(QCoreApplication.translate("Application", "Audio muted: %1 (ID: %2) - Click 'Apply Changes' to activate").replace("%1", pck_filename).replace("%2", str(file_id)))
            self._emit_changes_count()

        except Exception as e:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Error: Failed to mute audio"))
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Error"), QCoreApplication.translate("Application", "Failed to mute audio:\n%1").replace("%1", str(e)))
            logger.exception("unhandled")

    def _get_user_replacements(self, mod_manager=None):
        # The tracker is the live dict and a write worker may be adding to it, so each level
        # is snapshotted with list() before being walked.
        all_replacements = (mod_manager or self.mod_manager).get_all_replacements()
        filtered = {}
        for pck_name, files in list(all_replacements.items()):
            user_files = {fid: info for fid, info in list(files.items())
                          if info.get('source') != 'mod_manager'}
            if user_files:
                filtered[pck_name] = user_files
        return filtered

    def _emit_changes_count(self):
        replacements = self._get_user_replacements()
        count = sum(len(files) for files in replacements.values())
        self.changesCountUpdated.emit(count)

    @pyqtSlot()

    def tr(self, text):
        return QCoreApplication.translate("Application", text)

    def showChanges(self):

        replacements = self._get_user_replacements()
        if not replacements:
            self.alertDialogRequested.emit(*alert_dialogs.no_changes_to_show())
            return

        changes = []
        for pck_filename, files in replacements.items():
            for tracker_key, info in files.items():
                display_file_id = self._tracker_display_file_id(tracker_key)

                if info['file_type'] == 'bnk' and info.get('bnk_id'):
                    display_type = QCoreApplication.translate("Application", "WEM (in BNK)")
                    item_type = "wem_embedded"
                    bnk_id = str(info['bnk_id'])
                else:
                    display_type = "WEM"
                    item_type = "wem"
                    bnk_id = ""

                tagged_name = ""
                try:
                    results = self.sound_db.search_by_id(int(display_file_id))
                    if results:
                        sound_info = list(results.values())[0]
                        tagged_name = sound_info.get("name", "")
                except Exception:
                    pass

                wem_path = info.get('wem_path', '')
                source_file = Path(wem_path).name if wem_path else ''
                handler = self._active_browser_handler
                loop_supported = bool(
                    getattr(handler, "_loop_point_supported", lambda: False)()
                ) if handler else False

                change_entry = {
                    "fileId": display_file_id,
                    "trackerKey": tracker_key,
                    "pckFile": pck_filename,
                    "pckPath": self._resolve_pck_path(pck_filename),
                    "fileType": display_type,
                    "itemType": item_type,
                    "bnkId": bnk_id,
                    "dateModified": info.get('date_modified', 'Unknown'),
                    "taggedName": tagged_name,
                    "sourceFile": source_file,
                    "wemPath": wem_path,
                    "loopPointSupported": loop_supported,
                    "loopPointEditable": False,
                    "loopPointMode": "auto",
                    "loopPointManualMs": 0,
                    "loopPointSuggestedMs": 0,
                }

                enrich_change_entry = getattr(
                    self._active_browser_handler, "enrich_change_entry", None
                )
                if callable(enrich_change_entry):
                    enrich_change_entry(pck_filename, tracker_key, info, change_entry)

                changes.append(change_entry)

        if not changes:
            self.alertDialogRequested.emit(*alert_dialogs.no_manual_changes_to_show())
            return

        self.changesReady.emit(changes)
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Showing %1 replacement(s)").replace("%1", str(len(changes))))

    @pyqtSlot()
    def applyAllChanges(self):

        replacements = self.mod_manager.get_all_replacements()
        if not self.game_root_dir:
            if replacements:
                self.errorOccurred.emit(
                    QCoreApplication.translate("Application", "No Directory"),
                    QCoreApplication.translate(
                        "Application", "Please select a game directory first."
                    ),
                )
            else:
                self.errorOccurred.emit(
                    QCoreApplication.translate("Application", "No Changes"),
                    QCoreApplication.translate("Application", "No changes to apply."),
                )
            return

        if self._refuse_if_writing():
            return
        mod_manager = self.mod_manager
        handler = self._active_browser_handler
        active_game = self._active_game()
        game_root_dir = self.game_root_dir
        audio_root = self._audio_root

        def work():
            try:
                game = active_game
                streaming_base = (
                    Path(audio_root)
                    if audio_root
                    else Path(game_root_dir).joinpath(*game.game_audio_subpath)
                )
                persistent_path = Path(game_root_dir).joinpath(
                    *game.persistent_audio_subpath
                )

                # Always rebuild from a clean Persistent state when applying changes.
                if persistent_path.exists():
                    self.statusUpdate.emit(
                        QCoreApplication.translate(
                            "Application", "Cleaning up Persistent folder..."
                        )
                    )

                    modded_keys = set(mod_manager.get_all_replacements().keys())
                    stats = cleanup_persistent_overlay(
                        game.id,
                        streaming_base,
                        persistent_path,
                        modded_keys,
                        progress_cb=lambda msg: self.statusUpdate.emit(msg),
                    )
                    logger.info(f"[Audio Browser] Persistent cleanup: {stats}")
                    if stats["deleted"] > 0:
                        self.statusUpdate.emit(
                            QCoreApplication.translate(
                                "Application",
                                "Cleaned up %1 modded PCK file(s) from Persistent folder",
                            ).replace("%1", str(stats["deleted"]))
                        )
                    else:
                        self.statusUpdate.emit(
                            QCoreApplication.translate(
                                "Application", "No modded PCK files found in Persistent folder"
                            )
                        )
                elif not replacements:
                    self.errorOccurred.emit(
                        QCoreApplication.translate("Application", "No Changes"),
                        QCoreApplication.translate(
                            "Application",
                            "No changes to apply and no Persistent folder found.",
                        ),
                    )
                    return

                if not replacements:
                    return

                # Relink targets against the current game (Patch-aware) before resolving.
                # A Patch override shadowing a streamed/SoundBank target is retargeted to Patch.pck/bnk for the resolve below.
                try:
                    relink_tracker(
                        mod_manager, streaming_base, game,
                        progress_callback=lambda msg: self.statusUpdate.emit(msg),
                    )
                except Exception:
                    logger.exception("[Audio Browser] Relink before apply failed")

                # The resolver rewrites keys in place: never hand it the live tracker.
                resolved_replacements = {pck: {key: dict(info) for key, info in files.items()}
                                for pck, files in mod_manager.get_all_replacements().items()}

                # Merge bare and folder-qualified keys naming the same pck before anything consumes them.
                # Aliased buckets rebuild the same pck twice and the second output clobbers the first.
                try:
                    merged_aliases = canonicalize_pck_keys(resolved_replacements, streaming_base, game)
                    if merged_aliases:
                        logger.info(f"[Audio Browser] Merged {merged_aliases} aliased pck bucket(s) into canonical keys")
                except Exception as e:
                    logger.error(f"[Audio Browser] Warning: pck key canonicalization failed: {e}")

                # Index the streamed pcks once and share it with both the resolver and the mirror step below.
                streamed_index = streamed_wem_pcks(streaming_base, game)

                # Remap protected-PCK entries to StreamingAssets and pre-extract pristine BNK content.
                patch_bnk_content = {}
                try:
                    patch_info = resolve_and_extract(
                        resolved_replacements, streaming_base, persistent_path, game,
                        streamed_index=streamed_index,
                    )
                    patch_bnk_content = patch_info.get("patch_bnk_content", {})
                    if patch_info.get("remapped"):
                        logger.info(f"[Audio Browser] Remapped {patch_info['remapped']} protected-PCK entries to SoundBank/Streamed targets")
                    if patch_info.get("orphan_added"):
                        logger.info(f"[Audio Browser] Added {patch_info['orphan_added']} orphan Patch BNK(s) whole into a host SoundBank")
                    if patch_info.get("dropped"):
                        logger.warning(f"[Audio Browser] WARNING: {patch_info['dropped']} protected-PCK entries had no matching PCK, dropped")
                except Exception as e:
                    logger.error(f"[Audio Browser] Warning: patch target resolution failed: {e}")

                # Also patch the streamed copy of any WEM that lives both in a BNK and in a Streamed_*.pck.
                try:
                    mirrored = add_streamed_duplicates(resolved_replacements, streaming_base, game, streamed_index=streamed_index)
                    if mirrored:
                        logger.info(f"[Audio Browser] Mirrored {mirrored} BNK patch(es) into their streamed duplicate pck")
                except Exception as e:
                    logger.error(f"[Audio Browser] Warning: streamed-duplicate mirroring failed: {e}")

                total_files = sum(len(files) for files in resolved_replacements.values())
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Applying %1 change(s)...").replace("%1", str(total_files)))

                for pck_filename, files in resolved_replacements.items():
                    # Defensive: protected PCKs should have been remapped above.
                    if game.is_protected_pck(pck_filename):
                        logger.info(f"[Audio Browser] Skipping rebuild of protected PCK {pck_filename} (unexpected post-remap)")
                        continue

                    # The output mirrors the source subpath so the game actually loads the overlay.
                    pck_file_path, output_pck = locate_pck_paths(
                        streaming_base, persistent_path, pck_filename, entries=files,
                    )
                    if pck_file_path is None:
                        self.statusUpdate.emit(QCoreApplication.translate("Application", "Warning: %1 not found, skipping").replace("%1", pck_filename))
                        continue

                    # Base must be the audio root: pck_filename can already include the lang folder.
                    persistent_path.mkdir(parents=True, exist_ok=True)
                    mod_manager.set_persistent_path(str(persistent_path))

                    self.statusUpdate.emit(QCoreApplication.translate("Application", "Creating modded %1...").replace("%1", pck_filename))
                    output_pck.parent.mkdir(parents=True, exist_ok=True)

                    if output_pck.exists():
                        output_pck.chmod(0o644)

                    packer = PCKPacker(str(pck_file_path), str(output_pck))
                    packer.load_original_pck()

                    logger.info(f"[Apply] Packing {pck_filename}")
                    logger.info(f"[Apply] Original PCK: {pck_file_path}")
                    logger.info(f"[Apply] Language map: {packer.language_names}")

                    self.statusUpdate.emit(QCoreApplication.translate("Application", "Adding %1 replacement(s) to %2...").replace("%1", str(len(files))).replace("%2", pck_filename))

                    bnk_wem_maps = {}   # {bnk_id: {wem_id: wem_path}}
                    bnk_lang_ids = {}   # {bnk_id: lang_id} fallback

                    for file_id, repl_info in files.items():
                        repl_wem = Path(repl_info["wem_path"])
                        if not repl_wem.exists():
                            self.statusUpdate.emit(QCoreApplication.translate("Application", "Warning: %1 not found, skipping").replace("%1", repl_wem.name))
                            continue

                        logger.info(f"[Apply] Replacing file_id={file_id}, lang_id={repl_info['lang_id']}, type={repl_info['file_type']}")

                        if repl_info["file_type"] == "wem":
                            packer.replace_file(int(file_id), str(repl_wem), repl_info["lang_id"])
                        else:
                            repl_bnk_id = repl_info.get("bnk_id")
                            if not repl_bnk_id:
                                continue
                            plain_wem_id = int(self._tracker_plain_file_id(file_id))
                            bnk_wem_maps.setdefault(int(repl_bnk_id), {})[plain_wem_id] = str(repl_wem)
                            bnk_lang_ids[int(repl_bnk_id)] = repl_info.get("lang_id", 0)

                    # Pristine override content scoped to this pck (keyed by bnk_id), so the rebuild uses its own language.
                    pck_patch_content = patch_bnk_content.get(pck_filename, {})

                    install_whole_patch_bnks(packer, bnk_wem_maps.keys(), pck_patch_content, bnk_lang_ids)

                    # Schedule transport-only merges so pristine override BNKs aren't lost when patch_override_pcks nulls them.
                    touched_bnks = set(bnk_wem_maps.keys())
                    for patch_bnk_id in list(pck_patch_content.keys()):
                        if patch_bnk_id in touched_bnks:
                            continue
                        if any(patch_bnk_id in bnks for bnks in packer.soundbank_titles.values()):
                            bnk_wem_maps[patch_bnk_id] = {}

                    for bnk_id, wem_map in bnk_wem_maps.items():
                        lang_id = None
                        for search_lang_id, bnks in packer.soundbank_titles.items():
                            if bnk_id in bnks:
                                lang_id = search_lang_id
                                break
                        if lang_id is None:
                            lang_id = bnk_lang_ids.get(bnk_id, 0)
                            logger.warning(f"[Apply] Warning: BNK {bnk_id} not found in {pck_filename}, skipping merge")
                            continue

                        patch_wems = None
                        if bnk_id in pck_patch_content:
                            patch_wems = pck_patch_content[bnk_id].get("wems")

                        packer.merge_bnk_wems(
                            bnk_id, wem_map, patch_bnk_wems=patch_wems, lang_id=lang_id,
                        )

                    self.statusUpdate.emit(QCoreApplication.translate("Application", "Packing %1...").replace("%1", pck_filename))
                    packer.pack(use_patching=False)
                    packer.close()

                    output_pck.chmod(0o644)

                try:
                    patch_override_pcks(
                        persistent_path,
                        resolved_replacements,
                        game,
                        streaming_root=streaming_base,
                        progress_callback=lambda msg: self.statusUpdate.emit(msg),
                    )
                except Exception as e:
                    logger.error(f"[Audio Browser] Warning: Override PCK patching failed: {e}")

                post_pack_steps = getattr(
                    handler, "apply_post_pack_steps", None
                )
                if callable(post_pack_steps):
                    post_step_result = post_pack_steps(resolved_replacements)
                    record_written_overlays(game.id, persistent_path, post_step_result.get("written_paths"))


                self.statusUpdate.emit(QCoreApplication.translate("Application", "Successfully applied %1 change(s)!").replace("%1", str(total_files)))

            except Exception as e:
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Failed to apply changes"))
                # A file held open by the game needs the game closed, not admin rights.
                if is_file_locked_error(e):
                    self.alertDialogRequested.emit(*alert_dialogs.game_files_in_use())
                elif is_permission_error(e):
                    self.alertDialogRequested.emit(*alert_dialogs.permission_denied())
                else:
                    self.errorOccurred.emit(QCoreApplication.translate("Application", "Error"), QCoreApplication.translate("Application", "Failed to apply changes:\n%1").replace("%1", str(e)))
                logger.exception("unhandled")

        self._start_write("apply", FunctionWorker(work), on_done=self._reload_language_tab_if_repointed)

    @pyqtSlot()
    def exportAsMod(self):

        replacements = self._get_user_replacements()
        if not replacements:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "No Replacements"),
                                    QCoreApplication.translate("Application", "No audio replacements found. Replace some audio files first."))
            return

        self.exportMetadataDialogReady.emit(self._imported_mod_metadata or {})

    @pyqtSlot()
    def browseThumbnail(self):

        filename = NativeDialogs.get_open_file(
            QCoreApplication.translate("Application", "Select Thumbnail Image"),
            filter_str=QCoreApplication.translate("Application", "Images (%1);;All Files (*)").replace("%1", "*.png *.jpg *.jpeg *.bmp"),
            remember_key="thumbnail",
        )
        if filename:
            self.thumbnailPathSelected.emit(filename)

    @pyqtSlot(str, str, str, str, str)
    def createModPackage(self, name, author, version, description, thumbnail_path):

        replacements = self._get_user_replacements()
        if not replacements:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "No Replacements"), QCoreApplication.translate("Application", "No audio replacements found."))
            return
        if self._refuse_if_writing():
            return

        default_name = f"{name.replace(' ', '_')}_v{version}{app_config.MOD_FILE_EXT}"

        filename = NativeDialogs.get_save_file(
            QCoreApplication.translate("Application", "Save Mod Package"),
            filter_str=QCoreApplication.translate("Application", "%1 Mod Packages (*%2);;All Files (*)").replace("%1", app_config.MOD_FILE_EXT_UPPER).replace("%2", app_config.MOD_FILE_EXT),
            remember_key="save_mod",
            default_filename=default_name,
        )
        if not filename:
            return

        if not filename.lower().endswith(app_config.MOD_FILE_EXT.lower()):
            filename += app_config.MOD_FILE_EXT

        mod_manager = self.mod_manager
        game_mode = self.game_mode
        active_game = self._active_game()
        game_root_dir = self.game_root_dir
        audio_root = self._audio_root

        def work():
            # Relink targets (Patch-aware) so the exported package carries the fix for the current game version.
            replacements = self._get_user_replacements(mod_manager)
            if game_root_dir:
                try:
                    streaming_base = Path(audio_root) if audio_root else Path(game_root_dir).joinpath(*active_game.game_audio_subpath)
                    relink_tracker(mod_manager, streaming_base, active_game)
                    replacements = self._get_user_replacements(mod_manager)
                except Exception:
                    logger.exception("[Audio Browser] Relink before export failed")
            try:
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Creating mod package..."))
                mod_pkg = ModPackageManager(persistent_mod_manager=mod_manager, game_id=game_mode)

                metadata = {
                    "name": name,
                    "author": author,
                    "version": version,
                    "description": description
                }

                thumb_path = thumbnail_path if thumbnail_path and thumbnail_path.strip() else None

                mod_pkg.create_mod_package(filename, metadata, replacements, thumb_path)
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Mod package created: %1").replace("%1", Path(filename).name))
            except Exception as e:
                self.errorOccurred.emit(QCoreApplication.translate("Application", "Export Error"), QCoreApplication.translate("Application", "Failed to create mod package:\n%1").replace("%1", str(e)))

        self._start_write("export", FunctionWorker(work))

    @pyqtSlot(str, str)
    def removeChange(self, pck_file, tracker_key):
        if self._refuse_if_writing():
            return
        display_id = self._tracker_display_file_id(tracker_key)

        try:
            replacements = self.mod_manager.get_all_replacements()
            wem_path_to_delete = None

            if pck_file in replacements and tracker_key in replacements[pck_file]:
                wem_path = replacements[pck_file][tracker_key].get('wem_path', '')

                if wem_path:
                    permanent_storage = get_config_dir() / "imported_mods"
                    wem_path_obj = Path(wem_path)

                    try:
                        if wem_path_obj.is_relative_to(permanent_storage):
                            wem_path_to_delete = wem_path_obj
                    except (ValueError, AttributeError):

                        if str(permanent_storage) in str(wem_path_obj):
                            wem_path_to_delete = wem_path_obj

            success = self.mod_manager.remove_replacement(pck_file, tracker_key)

            if success:
                self._emit_changes_count()

                if wem_path_to_delete and wem_path_to_delete.exists():
                    try:
                        wem_path_to_delete.unlink()
                        self.statusUpdate.emit(QCoreApplication.translate("Application", "Removed replacement and deleted imported mod file"))
                    except Exception as e:
                        self.statusUpdate.emit(QCoreApplication.translate("Application", "Removed replacement (but couldn't delete file: %1)").replace("%1", str(e)))
                else:
                    self.statusUpdate.emit(QCoreApplication.translate("Application", "Removed replacement for file %1").replace("%1", display_id))

                replacements = self.mod_manager.get_all_replacements()
                if not replacements:

                    self.closeChangesDialog.emit()
                    self.statusUpdate.emit(QCoreApplication.translate("Application", "All changes have been removed"))
                else:

                    self.showChanges()
            else:
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Could not find replacement for file %1").replace("%1", display_id))

        except Exception as e:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Error"), QCoreApplication.translate("Application", "Failed to remove change: %1").replace("%1", str(e)))

    @pyqtSlot(str)
    def playReplacementAudio(self, wem_path):

        logger.info(f"[PLAY DEBUG] Attempting to play: {wem_path}")
        logger.info(f"[PLAY DEBUG] Path empty: {not wem_path}")
        logger.info(f"[PLAY DEBUG] Path exists: {Path(wem_path).exists() if wem_path else 'N/A'}")

        if not wem_path or not Path(wem_path).exists():
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Replacement audio file not found: %1").replace("%1", wem_path))
            return

        try:

            wem_bytes = Path(wem_path).read_bytes()

            cache_key = f"replacement_{Path(wem_path).name}"
            self.audio_player.play_wem(wem_bytes, cache_key)

            self.nowPlayingUpdate.emit(QCoreApplication.translate("Application", "Playing: %1").replace("%1", Path(wem_path).name))
            self.playbackStateUpdate.emit(True, False, True)
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Playing replacement audio"))

        except Exception as e:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Playback Error"), str(e))

    @pyqtSlot(str, str, str, str)
    def playOriginalAudio(self, file_id, item_type, pck_path, bnk_id):
        if not pck_path:
            pck_path = ""

        meta = self._find_item_meta(file_id, item_type, pck_path, bnk_id)
        if not meta:
            meta_key = f"{file_id}:{pck_path}"
            meta = self._match_metadata.get(meta_key)

        if not meta:
            # bnk_id is required when wem_embedded fallback playback kicks in.
            if not pck_path or not Path(pck_path).exists():
                return
            meta = {
                "type": item_type or "wem",
                "pck_path": pck_path,
                "file_id": file_id,
                "wem_id": file_id,
                "lang_id": "0",
            }
            if bnk_id:
                meta["bnk_id"] = bnk_id

        if meta["type"] == "wem":
            self._play_wem_from_pck(meta)
        elif meta["type"] == "wem_embedded":
            self._play_wem_from_bnk(meta)

    @pyqtSlot(str, str, str, str)
    def navigateToChange(self, pck_filename, file_id: str, item_type, bnk_id: str):

        if not self.game_root_dir:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Cannot navigate: no game directory selected"))
            return

        # Protected overrides (Patch.pck/Hotfix.pck) have only a stub in StreamingAssets, so the tree lists them under the pristine Persistent source.
        # Resolve via the index so pck_path matches the tree node.
        if self._active_game().is_protected_pck(pck_filename):
            lookup_id = int(file_id) if file_id.isdigit() else file_id
            embedded = [location for location in self.file_id_index.get(lookup_id, []) if location.get("type") == "wem_embedded"]
            match = next((location for location in embedded if not bnk_id or str(location.get("bnk_id", "")) == bnk_id), None)
            target = match or (embedded[0] if embedded else None)
            if target:
                self.navigateToSearchResult(file_id, "wem_embedded", target["pck_path"], str(target.get("bnk_id", "")))
                return

        pck_path = None
        for loaded_path in self._pck_loaded:
            if Path(loaded_path).name == pck_filename:
                pck_path = loaded_path
                break

        if not pck_path:

            game = self._active_game()
            base_path = (
                Path(self._audio_root)
                if self._audio_root
                else Path(self.game_root_dir).joinpath(*game.game_audio_subpath)
            )

            potential_path = base_path / pck_filename
            if potential_path.exists():
                pck_path = str(potential_path)

            if not pck_path and base_path.exists():
                for pck_file in base_path.rglob("*.pck"):
                    if pck_file.name == pck_filename:
                        pck_path = str(pck_file)
                        break

        if not pck_path:
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Could not find PCK file: %1").replace("%1", pck_filename))
            return

        self.navigateToSearchResult(file_id, item_type, pck_path, bnk_id)

    @pyqtSlot()
    def resetAllChanges(self):

        if self._refuse_if_writing():
            return
        mod_manager = self.mod_manager
        active_game = self._active_game()
        game_root_dir = self.game_root_dir
        audio_root = self._audio_root
        result = {}

        def work():
            stats = mod_manager.get_stats()

            try:
                cleaned_files = 0

                if game_root_dir:
                    game = active_game
                    persistent_path = Path(game_root_dir).joinpath(
                        *game.persistent_audio_subpath
                    )
                    if persistent_path.exists():
                        streaming_base = (
                            Path(audio_root)
                            if audio_root
                            else Path(game_root_dir).joinpath(*game.game_audio_subpath)
                        )
                        modded_keys = set(mod_manager.get_all_replacements().keys())
                        cleanup_stats = cleanup_persistent_overlay(
                            game.id,
                            streaming_base,
                            persistent_path,
                            modded_keys,
                            progress_cb=lambda msg: self.statusUpdate.emit(msg),
                        )
                        cleaned_files = cleanup_stats["deleted"]
                        logger.info(f"[Audio Browser] Reset cleanup: {cleanup_stats}")

                if cleaned_files == 0 and mod_manager.persistent_base_path:
                    for pck_name in stats["pcks"]:
                        if active_game.is_protected_pck(pck_name):
                            continue
                        pck_path = mod_manager.get_persistent_pck_path(pck_name)
                        if not pck_path.exists():
                            continue
                        try:
                            pck_path.chmod(0o644)
                            pck_path.unlink()
                            cleaned_files += 1
                        except Exception as e:
                            logger.error(f"[Audio Browser] Failed to delete {pck_path}: {e}")

                if cleaned_files == 0 and stats["modded_pcks"] == 0:
                    self.statusUpdate.emit(
                        QCoreApplication.translate("Application", "No replacements to reset")
                    )
                    return

                mod_manager.clear_all_replacements()

                result["reset"] = True

                if cleaned_files > 0:
                    self.statusUpdate.emit(
                        QCoreApplication.translate(
                            "Application", "All changes reset (%1 PCK file(s) removed)."
                        ).replace("%1", str(cleaned_files))
                    )
                else:
                    self.statusUpdate.emit(
                        QCoreApplication.translate("Application", "All changes reset")
                    )
            except Exception as e:
                self.errorOccurred.emit(QCoreApplication.translate("Application", "Error"), QCoreApplication.translate("Application", "Failed to reset: %1").replace("%1", str(e)))

        def on_done():
            if result.get("reset"):
                self._imported_mod_metadata = None
            self._reload_language_tab_if_repointed()
            self._emit_changes_count()

        self._start_write("reset", FunctionWorker(work), on_done=on_done)

    @pyqtSlot(str, str, str)
    def tagSound(self, item_id, item_type, pck_path):

        meta = self._find_item_meta(item_id, item_type, pck_path)
        if not meta:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Error"), QCoreApplication.translate("Application", "Could not find item data"))
            return

        try:

            if meta["type"] == "wem":
                indexer = PCKIndexer(self._pristine_read_path(meta["pck_path"]))
                indexer.build_index()
                wem_bytes = indexer.extract_single_file(meta["file_id"], "wem", meta["lang_id"])
                file_id = meta["file_id"]
            else:

                if "streaming_wem" in meta and "streaming_pck_path" in meta:
                    sw = meta["streaming_wem"]
                    indexer = PCKIndexer(meta["streaming_pck_path"])
                    indexer.build_index()
                    wem_bytes = indexer.extract_single_file(sw["id"], "wem", sw["lang_id"])
                else:
                    bnk_indexer = BNKIndexer(meta["bnk_bytes"])
                    bnk_indexer.parse_didx()
                    wem_bytes = bnk_indexer.extract_wem(meta["wem_id"])
                file_id = meta.get("wem_id", meta.get("file_id"))

            existing_info = self.sound_db.get_sound_info(wem_bytes)
            sound_hash = self.sound_db.calculate_hash(wem_bytes)

            sound_info = {
                "itemId": item_id,
                "itemType": item_type,
                "pckPath": pck_path,
                "name": existing_info.get("name", "") if existing_info else "",
                "tags": ", ".join(existing_info.get("tags", [])) if existing_info else "",
                "notes": existing_info.get("notes", "") if existing_info else "",
                "hash": sound_hash[:16] + "...",
                "fileId": str(file_id),
            }

            self._tag_context = {
                "wem_bytes": wem_bytes,
                "file_id": file_id,
            }

            self.tagDialogReady.emit(sound_info)

        except Exception as e:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Error"), QCoreApplication.translate("Application", "Failed to load sound info:\n%1").replace("%1", str(e)))

    @pyqtSlot(str, str, str, str, str, str)
    def saveTag(self, item_id, item_type, pck_path, name, tags_text, notes):

        if not hasattr(self, '_tag_context'):
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Error"), QCoreApplication.translate("Application", "No tagging context available"))
            return

        try:
            wem_bytes = self._tag_context["wem_bytes"]
            file_id = self._tag_context["file_id"]

            tags = [t.strip() for t in tags_text.split(',') if t.strip()]

            self.sound_db.add_sound(wem_bytes, name, tags, notes, file_id)

            self.statusUpdate.emit(QCoreApplication.translate("Application", "Tagged sound: %1").replace("%1", name))

            tag_text = name
            if tags:
                tag_text += f" [{', '.join(tags)}]"

            self.tagUpdated.emit(item_id, item_type, pck_path, tag_text)

            del self._tag_context

        except Exception as e:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Error"), QCoreApplication.translate("Application", "Failed to save tag:\n%1").replace("%1", str(e)))

    @pyqtSlot()
    def findMatchingSound(self):

        if not self.game_root_dir:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "No Directory"), QCoreApplication.translate("Application", "Please select a game directory first."))
            return

        if not self.index_ready:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Not Ready"), QCoreApplication.translate("Application", "The file index is still building. Please wait."))
            return

        if self._workers.is_running("match"):
            self.statusUpdate.emit(QCoreApplication.translate("Application", "A match is already in progress"))
            return

        recording_path = NativeDialogs.get_open_file(
            QCoreApplication.translate("Application", "Select Audio Recording"),
            filter_str=QCoreApplication.translate("Application", "Audio Files (%1);;All Files (*)").replace("%1", "*.wav *.mp3 *.m4a *.ogg *.flac"),
            remember_key="audio_recording",
        )
        if not recording_path:
            return

        self._match_cancel = threading.Event()

        self.matchStarted.emit()
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Preparing audio fingerprint..."))

        worker = FunctionWorker(
            lambda: self._run_matching_threaded(recording_path, self._match_cancel),
            cancel_event=self._match_cancel,
        )
        self._workers.start("match", worker)

    @pyqtSlot()
    def cancelMatchingSound(self):
        self._match_cancel.set()
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Match cancelled"))
        self.matchFinished.emit()

    @pyqtSlot()
    def selectRecordingFile(self):

        recording_path = NativeDialogs.get_open_file(
            QCoreApplication.translate("Application", "Select Audio Recording"),
            filter_str=QCoreApplication.translate("Application", "Audio Files (%1);;All Files (*)").replace("%1", "*.wav *.mp3 *.m4a *.ogg *.flac"),
            remember_key="audio_recording",
        )
        if recording_path:
            QMetaObject.invokeMethod(
                self.audio_match_dialog, "setSelectedFile",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", recording_path)
            )

    @pyqtSlot(str, bool)
    def startMatchingWithFile(self, recording_path, language_only=False):

        if not self.game_root_dir:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "No Directory"), QCoreApplication.translate("Application", "Please select a game directory first."))
            return

        if not self.index_ready:
            self.errorOccurred.emit(QCoreApplication.translate("Application", "Not Ready"), QCoreApplication.translate("Application", "The file index is still building. Please wait."))
            return

        if self._workers.is_running("match"):
            self.statusUpdate.emit(QCoreApplication.translate("Application", "A match is already in progress"))
            return

        self._match_cancel = threading.Event()

        worker = FunctionWorker(
            lambda: self._run_matching_threaded(recording_path, self._match_cancel, language_only),
            cancel_event=self._match_cancel,
        )
        self._workers.start("match", worker)

    def _run_matching_threaded(self, recording_path, cancel_event, language_only=False):

        try:

            converter = AudioConverter()
            ffmpeg_path = converter._find_ffmpeg()
            vgmstream_path = converter._find_vgmstream()

            missing = []
            if not ffmpeg_path:
                missing.append("FFmpeg")
            if not vgmstream_path:
                missing.append("vgmstream-cli")
            if missing:
                msg = QCoreApplication.translate(
                    "Application",
                    "%1 not found. Install audio tools from Settings first.",
                ).replace("%1", " and ".join(missing))
                QMetaObject.invokeMethod(
                    self, "_onMatchError",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, msg),
                )
                return

            matcher = AudioMatcher(
                ffmpeg_path=ffmpeg_path,
                vgmstream_path=vgmstream_path,
                fingerprint_db=self.fingerprint_db,
            )

            QMetaObject.invokeMethod(
                self, "_onMatchStatus", Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, QCoreApplication.translate("Application", "Analyzing recording...")),
            )

            recording_audio = constellation.decode_file(ffmpeg_path, recording_path)
            if recording_audio is None or len(recording_audio) == 0:
                QMetaObject.invokeMethod(
                    self, "_onMatchError",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, QCoreApplication.translate("Application", "Failed to process the selected audio file.")),
                )
                return

            recording_hashes = constellation.extract_hashes(recording_audio)
            recording_fp = matcher._build_fingerprint(recording_audio, constellation.SAMPLE_RATE)
            if recording_fp is None:
                QMetaObject.invokeMethod(
                    self, "_onMatchError",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, QCoreApplication.translate("Application", "Failed to process the selected audio file.")),
                )
                return

            if cancel_event.is_set():
                return

            candidates = []
            directory = self._current_directory
            if not directory:
                QMetaObject.invokeMethod(
                    self, "_onMatchError",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, QCoreApplication.translate("Application", "No audio directory loaded.")),
                )
                return

            collect_pck_files = getattr(
                self._active_browser_handler,
                "collect_pck_files",
                lambda d: sorted(d.glob("*.pck"), key=lambda p: p.name.lower()),
            )
            pck_files = list(collect_pck_files(directory))
            total_pcks = len(pck_files)

            active_lang_name = (self.current_language_folder or "").strip().lower()

            constellation_idx = self.constellation_index
            index_stats = {"indexed": 0, "skipped": 0}

            def _index_wem_bytes(wem_bytes):
                if constellation_idx is None or constellation_idx.has_file(wem_bytes):
                    return
                try:
                    audio = constellation.decode_wem_bytes(
                        ffmpeg_path, wem_bytes, vgmstream_path,
                    )
                    if audio is None or len(audio) == 0:
                        index_stats["skipped"] += 1
                        return
                    h = constellation.extract_hashes(audio)
                    constellation_idx.add_file(wem_bytes, h)
                    index_stats["indexed"] += 1
                except Exception as e:
                    index_stats["skipped"] += 1
                    logger.debug(f"[AudioMatch] Failed to index wem: {e}")

            QMetaObject.invokeMethod(
                self, "_onMatchStatus",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, QCoreApplication.translate("Application", "Scanning %1 PCK files for sounds...").replace("%1", str(total_pcks))),
            )

            for pck_idx, pck_file in enumerate(pck_files):
                if cancel_event.is_set():
                    return

                QMetaObject.invokeMethod(
                    self, "_onMatchProgress",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(int, pck_idx + 1), Q_ARG(int, total_pcks),
                )

                try:
                    indexer = PCKIndexer(str(pck_file))
                    indexer.build_index()

                    for wem_info in indexer.index_data["sounds"] + indexer.index_data["externals"]:
                        if cancel_event.is_set():
                            return
                        if (language_only and active_lang_name and wem_info["lang_id"] != 0
                                and indexer.lang_map.get(wem_info["lang_id"], "") != active_lang_name):
                            continue
                        try:
                            wem_bytes = indexer.extract_single_file(
                                wem_info["id"], "wem", wem_info["lang_id"]
                            )
                            tag_text = ""
                            sound_info = self._lookup_sound_info(wem_bytes, wem_info["id"])
                            if sound_info:
                                tag_text = sound_info.get("name", "")
                                if sound_info.get("tags"):
                                    tag_text += f" [{', '.join(sound_info['tags'])}]"

                            _index_wem_bytes(wem_bytes)

                            candidates.append((wem_bytes, {
                                "id": wem_info["id"],
                                "type": "wem",
                                "pck_path": str(pck_file),
                                "pck_name": pck_file.name,
                                "lang_id": wem_info["lang_id"],
                                "tags": tag_text,
                            }))
                        except Exception:
                            pass

                    for bnk_info in indexer.index_data["banks"]:
                        if cancel_event.is_set():
                            return
                        if (language_only and active_lang_name and bnk_info["lang_id"] != 0
                                and indexer.lang_map.get(bnk_info["lang_id"], "") != active_lang_name):
                            continue
                        try:
                            bnk_bytes = indexer.extract_single_file(
                                bnk_info["id"], "bnk", bnk_info["lang_id"]
                            )
                            bnk_indexer = BNKIndexer(bnk_bytes)
                            bnk_indexer.parse_didx()

                            for wem in bnk_indexer.wem_list:
                                if cancel_event.is_set():
                                    return
                                try:
                                    wem_bytes = bnk_indexer.extract_wem(wem["wem_id"])
                                    tag_text = ""
                                    sound_info = self._lookup_sound_info(wem_bytes, wem["wem_id"])
                                    if sound_info:
                                        tag_text = sound_info.get("name", "")
                                        if sound_info.get("tags"):
                                            tag_text += f" [{', '.join(sound_info['tags'])}]"

                                    _index_wem_bytes(wem_bytes)

                                    candidates.append((wem_bytes, {
                                        "id": wem["wem_id"],
                                        "type": "wem_embedded",
                                        "pck_path": str(pck_file),
                                        "pck_name": pck_file.name,
                                        "bnk_id": bnk_info["id"],
                                        "lang_id": bnk_info["lang_id"],
                                        "tags": tag_text,
                                    }))
                                except Exception:
                                    pass
                        except Exception:
                            pass

                except Exception:
                    pass

            if cancel_event.is_set():
                return

            if not candidates:
                QMetaObject.invokeMethod(
                    self, "_onMatchError",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, QCoreApplication.translate("Application", "No audio files found in the current directory.")),
                )
                return

            if index_stats["indexed"] > 0 or index_stats["skipped"] > 0:
                summary = QCoreApplication.translate(
                    "Application",
                    "Indexed %1 new sounds (%2 skipped)",
                ).replace("%1", str(index_stats["indexed"])).replace("%2", str(index_stats["skipped"]))
                logger.info(f"[AudioMatch] {summary}")
                QMetaObject.invokeMethod(
                    self, "_onMatchStatus",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, summary),
                )

            shortlist_candidates = candidates
            if constellation_idx is not None and recording_hashes:
                try:
                    shortlist = constellation_idx.query(recording_hashes, top_k=200)
                    if shortlist:
                        shortlist_hashes = {entry[0] for entry in shortlist}
                        shortlist_candidates = [
                            (wem_bytes, info) for wem_bytes, info in candidates
                            if hashlib.sha256(wem_bytes).hexdigest() in shortlist_hashes
                        ]
                        if not shortlist_candidates:
                            shortlist_candidates = candidates
                except Exception as e:
                    logger.error(f"[AudioMatch] Constellation query failed: {e}")
                    shortlist_candidates = candidates

            QMetaObject.invokeMethod(
                self, "_onMatchStatus",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, QCoreApplication.translate("Application", "Matching against %1 sounds...").replace("%1", str(len(shortlist_candidates)))),
            )

            def progress_cb(current, total):
                if cancel_event.is_set():
                    return
                QMetaObject.invokeMethod(
                    self, "_onMatchProgress",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(int, current), Q_ARG(int, total),
                )

            results = matcher.find_matches(
                recording_fp, shortlist_candidates, top_n=20,
                progress_callback=progress_cb,
                cancel_event=cancel_event,
            )

            if cancel_event.is_set():
                return

            self.fingerprint_db.save()

            match_results = []
            self._match_metadata = {}

            for score, info in results:
                tag_text = info.get("tags", "")
                loc = None
                file_id = info["id"]
                if file_id in self.file_id_index:
                    locs = self.file_id_index[file_id]
                    if locs:
                        loc = locs[0]

                score_val = float(round(score, 1))
                logger.info(f"[Match] ID {file_id}: score={score_val}")

                pck_path = info.get("pck_path", loc["pck_path"] if loc else "")
                item_type = info.get("type", loc["type"] if loc else "wem")
                lang_id = info.get("lang_id", loc.get("lang_id", "0") if loc else "0")
                bnk_id = info.get("bnk_id", loc.get("bnk_id", "") if loc else "")

                meta_key = f"{file_id}:{pck_path}"
                self._match_metadata[meta_key] = {
                    "file_id": file_id,
                    "type": item_type,
                    "pck_path": pck_path,
                    "lang_id": lang_id,
                    "bnk_id": bnk_id,
                }

                match_results.append({
                    "score": score_val,
                    "fileId": str(file_id),
                    "name": tag_text if tag_text else QCoreApplication.translate("Application", "File %1").replace("%1", str(file_id)),
                    "pckName": info.get("pck_name", ""),
                    "pckPath": pck_path,
                    "itemType": item_type,
                    "bnkId": str(bnk_id),
                    "langId": str(lang_id),
                })

            QMetaObject.invokeMethod(
                self, "_onMatchResults",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(object, match_results),
            )

        except Exception as e:
            logger.exception("unhandled")
            QMetaObject.invokeMethod(
                self, "_onMatchError",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, QCoreApplication.translate("Application", "Matching failed: %1").replace("%1", str(e))),
            )

    @pyqtSlot(str)
    def _onMatchStatus(self, message):
        self.statusUpdate.emit(message)
        if hasattr(self, 'audio_match_dialog') and self.audio_match_dialog:
            QMetaObject.invokeMethod(
                self.audio_match_dialog, "setStatus",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", message)
            )

    @pyqtSlot(int, int)
    def _onMatchProgress(self, current, total):
        self.matchProgressUpdate.emit(current, total)
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Matching... %1/%2 sounds").replace("%1", str(current)).replace("%2", str(total)))
        if hasattr(self, 'audio_match_dialog') and self.audio_match_dialog:
            QMetaObject.invokeMethod(
                self.audio_match_dialog, "setProgress",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", current), Q_ARG("QVariant", total)
            )

    @pyqtSlot(object)
    def _onMatchResults(self, results):
        self.matchFinished.emit()
        self.matchResultsReady.emit(results)
        count = len(results)
        if count > 0:
            status_msg = QCoreApplication.translate("Application", "Found %1 match(es) -- best score: %2%").replace("%1", str(count)).replace("%2", str(results[0]['score']))
            self.statusUpdate.emit(status_msg)
        else:
            status_msg = QCoreApplication.translate("Application", "No matches found")
            self.statusUpdate.emit(status_msg)

        if hasattr(self, 'audio_match_dialog') and self.audio_match_dialog:
            QMetaObject.invokeMethod(
                self.audio_match_dialog, "setMatching",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", False)
            )
            QMetaObject.invokeMethod(
                self.audio_match_dialog, "setStatus",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", status_msg)
            )

            QTimer.singleShot(1000, lambda: QMetaObject.invokeMethod(
                self.audio_match_dialog, "hide", Qt.ConnectionType.QueuedConnection
            ))

    @pyqtSlot(str)
    def _onMatchError(self, message):
        self.matchFinished.emit()
        self.errorOccurred.emit(QCoreApplication.translate("Application", "Match Error"), message)

        if hasattr(self, 'audio_match_dialog') and self.audio_match_dialog:
            QMetaObject.invokeMethod(
                self.audio_match_dialog, "setMatching",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", False)
            )
            QMetaObject.invokeMethod(
                self.audio_match_dialog, "hide", Qt.ConnectionType.QueuedConnection
            )

    @pyqtSlot()
    def browseAndImportMod(self):

        mod_path = NativeDialogs.get_open_file(
            QCoreApplication.translate("Application", "Select %1 Mod to Import for Editing").replace("%1", app_config.MOD_FILE_EXT),
            filter_str=QCoreApplication.translate("Application", "%1 Mod Packages (*%2);;All Files (*)").replace("%1", app_config.MOD_FILE_EXT_UPPER).replace("%2", app_config.MOD_FILE_EXT),
            remember_key="import_mod_for_editing",
        )
        if not mod_path:
            return

        self.importModForEditing(mod_path)

    @pyqtSlot(str)
    def importModForEditing(self, mod_path):

        if self._refuse_if_writing():
            return
        mod_manager = self.mod_manager
        game_mode = self.game_mode
        active_game = self._active_game()
        game_root_dir = self.game_root_dir
        audio_root = self._audio_root
        result = {}

        def work():
            try:
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Importing %1 mod for editing...").replace("%1", app_config.MOD_FILE_EXT))

                mod_pkg = ModPackageManager(persistent_mod_manager=mod_manager, game_id=game_mode)
                metadata = mod_pkg.validate_mod_package(mod_path)

                # HIRC-editor mods carry track patches the Browser can't represent; refuse before touching current changes.
                if is_hirc_mod(metadata):
                    self.statusUpdate.emit("")
                    self.errorOccurred.emit(
                        QCoreApplication.translate("Application", "Wrong mod type"),
                        QCoreApplication.translate("Application", "This mod contains HIRC edits.\nImport it from the HIRC Editor instead."),
                    )
                    return

                if mod_manager.get_all_replacements():
                    logger.info("[Audio Browser] Clearing existing changes before importing new mod")
                    mod_manager.clear_all_replacements()

                mod_name = metadata.get('name', 'Unknown')
                mod_author = metadata.get('author', 'Unknown')
                mod_version = metadata.get('version', '1.0.0')
                mod_description = metadata.get('description', '')

                logger.info(f"[Audio Browser] Importing mod: {mod_name} v{mod_version} by {mod_author}")

                with zipfile.ZipFile(mod_path, 'r') as zf:

                    temp_dir = Path(tempfile.mkdtemp(prefix='mod_import_', dir=str(get_temp_dir())))

                    try:

                        zf.extractall(temp_dir)

                        thumbnail_path = ""
                        thumbnail_filename = metadata.get('thumbnail', '')
                        if thumbnail_filename:
                            source_thumbnail = temp_dir / thumbnail_filename
                            if source_thumbnail.exists():

                                permanent_storage = get_config_dir() / "imported_mods"
                                permanent_storage.mkdir(parents=True, exist_ok=True)

                                thumbnail_ext = source_thumbnail.suffix
                                permanent_thumbnail = permanent_storage / f"thumbnail_{mod_name.replace(' ', '_')}{thumbnail_ext}"

                                shutil.copy2(source_thumbnail, permanent_thumbnail)
                                thumbnail_path = str(permanent_thumbnail)
                                logger.info(f"[Audio Browser] Saved thumbnail to: {thumbnail_path}")

                        result["imported_mod_metadata"] = {
                            'name': mod_name,
                            'author': mod_author,
                            'version': mod_version,
                            'description': mod_description,
                            'thumbnail': thumbnail_path
                        }

                        replacement_count = 0
                        normalized_replacements = mod_pkg._normalize_metadata_replacements(metadata)
                        for pck_name, files in normalized_replacements.items():
                            for file_key, file_info in files.items():
                                file_id = self._tracker_plain_file_id(file_key)
                                wem_file = file_info.get('wem_file', '')
                                if not wem_file:
                                    continue

                                wem_path = temp_dir / wem_file
                                if not wem_path.exists():
                                    logger.warning(f"[Audio Browser] Warning: WEM file not found: {wem_file}")
                                    continue

                                permanent_storage = get_config_dir() / "imported_mods"
                                permanent_storage.mkdir(parents=True, exist_ok=True)

                                permanent_wem = permanent_storage / f"imported_{pck_name.replace('/','_')}_{file_id}_{replacement_count}.wem"
                                shutil.copy2(wem_path, permanent_wem)

                                file_type = file_info.get('file_type', 'wem')
                                lang_id = file_info.get('lang_id', 0)
                                bnk_id = file_info.get('bnk_id')
                                loop_point_mode = file_info.get('loop_point_mode', 'disabled')
                                loop_point_manual_ms = file_info.get('loop_point_manual_ms', 0)
                                volume_enabled = file_info.get('volume_enabled', False)
                                volume_db = file_info.get('volume_db', 0.0)
                                mod_manager.add_replacement(
                                    pck_name,
                                    int(file_id),
                                    str(permanent_wem),
                                    file_type,
                                    lang_id,
                                    bnk_id,
                                    loop_point_mode,
                                    loop_point_manual_ms,
                                    volume_enabled,
                                    volume_db
                                )

                                replacement_count += 1

                        shutil.rmtree(temp_dir, ignore_errors=True)

                        try:
                            if game_root_dir:
                                game = active_game
                                game_audio_dir = (
                                    Path(audio_root)
                                    if audio_root
                                    else Path(game_root_dir).joinpath(*game.game_audio_subpath)
                                )
                                relink_tracker(
                                    mod_manager, game_audio_dir, game,
                                    progress_callback=lambda msg: self.statusUpdate.emit(msg),
                                )
                        except Exception:
                            logger.exception("[Audio Browser] Mod target relink failed")

                        self.statusUpdate.emit(
                            QCoreApplication.translate("Application", "Imported '%1' - %2 replacement(s) loaded. You can now view, edit, or add more replacements.")
                            .replace("%1", mod_name).replace("%2", str(replacement_count))
                        )

                        self.successDialogRequested.emit(
                            QCoreApplication.translate("Application", "Mod Imported for Editing"),
                            QCoreApplication.translate("Application", "Successfully imported:\n\n"
                            "Name: %1\n"
                            "Author: %2\n"
                            "Version: %3\n"
                            "Replacements: %4\n\n"
                            "The replacements are now loaded in your session.\n"
                            "You can view them in 'Show Changes', add more replacements, "
                            "or export as a new mod package.")
                            .replace("%1", mod_name).replace("%2", mod_author)
                            .replace("%3", mod_version).replace("%4", str(replacement_count)),
                            f"../assets/{app_config.ASSETS_DIR}/YanagiSmug.png"
                        )

                    except Exception:

                        if temp_dir.exists():
                            shutil.rmtree(temp_dir, ignore_errors=True)
                        raise

            except Exception as e:
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Failed to import %1").replace("%1", app_config.MOD_FILE_EXT))
                self.errorOccurred.emit(
                    QCoreApplication.translate("Application", "Import Error"),
                    QCoreApplication.translate("Application", "Failed to import %1 mod for editing:\n\n%2").replace("%1", app_config.MOD_FILE_EXT).replace("%2", str(e))
                )
                logger.exception("unhandled")

        def on_done():
            if "imported_mod_metadata" in result:
                self._imported_mod_metadata = result["imported_mod_metadata"]
            self._emit_changes_count()

        self._start_write("import", FunctionWorker(work), on_done=on_done)

    def _get_patch_pck_wems_by_bnk(self):
        # Cached per game_root: {(patch_path, bnk_id): {wem_id: (override_name, lang_id)}} from Persistent overrides.
        # Keyed by path too so the same bnk_id in each language's Patch.pck stays separate (VO differs per language).
        if not self.game_root_dir:
            return {}
        cache_key = str(self.game_root_dir)
        if self._patch_pck_cache_key == cache_key and self._patch_pck_wems_by_bnk is not None:
            return self._patch_pck_wems_by_bnk
        result = {}
        try:
            persistent_root = Path(self.game_root_dir).joinpath(
                *self._active_game().persistent_audio_subpath
            )
            for patch_path, override_name in find_patch_pck_sources(
                persistent_root, self._active_game()
            ):
                read_path = self._pristine_read_path(patch_path)
                try:
                    patch_idx = PCKIndexer(read_path).build_index()
                except Exception:
                    continue
                for bank in patch_idx.get("banks", []):
                    try:
                        with open(read_path, "rb") as pf:
                            pf.seek(bank["offset"])
                            patch_bnk_bytes = pf.read(bank["size"])
                        pbi = BNKIndexer(patch_bnk_bytes)
                        pbi.parse_didx()
                    except Exception:
                        continue
                    bnk_map = result.setdefault((patch_path, bank["id"]), {})
                    for wem in pbi.wem_list:
                        bnk_map.setdefault(
                            wem["wem_id"], (override_name, bank["lang_id"])
                        )
        except Exception as e:
            logger.error(f"[Browser] Patch.pck BNK scan failed: {e}")
        self._patch_pck_cache_key = cache_key
        self._patch_pck_wems_by_bnk = result
        return result

    def _get_orphan_patch_bnks(self):
        # {(path, bnk_id): {...}} for Patch/Hotfix BNKs absent from every SoundBank pck; keyed by path so each language's copy of a shared bnk_id is kept.
        # "path" is the live override under Persistent (its folder scopes it to a tab); reads redirect to the pristine backup.
        if not self.game_root_dir:
            return {}
        cache_key = str(self.game_root_dir)
        if self._orphan_bnks_cache_key == cache_key and self._orphan_patch_bnks is not None:
            return self._orphan_patch_bnks
        result = {}
        try:
            game = self._active_game()
            streaming_root = Path(self.game_root_dir).joinpath(*game.game_audio_subpath)
            persistent_root = Path(self.game_root_dir).joinpath(*game.persistent_audio_subpath)
            counterpart_ids = soundbank_bnk_ids(streaming_root, game)
            for patch_path, override_name in find_patch_pck_sources(persistent_root, game):
                read_path = self._pristine_read_path(patch_path)
                try:
                    banks = PCKIndexer(read_path).build_index().get("banks", [])
                except Exception:
                    continue
                for bank in banks:
                    bank_key = (patch_path, bank["id"])
                    if bank["id"] in counterpart_ids or bank_key in result:
                        continue
                    result[bank_key] = {"path": patch_path, "bnk_id": bank["id"], "lang_id": bank.get("lang_id", 0), "override": override_name}
        except Exception as e:
            logger.error(f"[Browser] Orphan Patch.pck scan failed: {e}")
        self._orphan_bnks_cache_key = cache_key
        self._orphan_patch_bnks = result
        return result

    def _get_streaming_streamed_wem_index(self):
        # Cached {wem_id: (sw, pck_path)} of every streamed WEM available for merge pairing.
        # Covers StreamingAssets Streamed_*.pck plus the Patch/Hotfix sounds tables.
        if not self.game_root_dir:
            return {}
        cache_key = str(self.game_root_dir)
        if self._streaming_streamed_index_key == cache_key and self._streaming_streamed_wem_index is not None:
            return self._streaming_streamed_wem_index
        result = {}
        try:
            game = self._active_game()
            streaming_root = Path(self.game_root_dir).joinpath(*game.game_audio_subpath)
            for pck_file in streaming_root.rglob(f"{game.streamed_pck_filter_prefix}*.pck"):
                try:
                    index = PCKIndexer(str(pck_file)).build_index()
                except Exception:
                    continue
                for streamed_wem in index.get("sounds", []) + index.get("externals", []):
                    result.setdefault(streamed_wem["id"], (streamed_wem, str(pck_file)))
            # The full streamed copy of new patch content lives only inside Patch.pck.
            # Index it so a Patch BNK prefetch pairs with the full WEM, not the ~0.5s prefetch.
            persistent_root = Path(self.game_root_dir).joinpath(*game.persistent_audio_subpath)
            for patch_path, _override_name in find_patch_pck_sources(persistent_root, game):
                read_path = self._pristine_read_path(patch_path)
                try:
                    index = PCKIndexer(read_path).build_index()
                except Exception:
                    continue
                for streamed_wem in index.get("sounds", []) + index.get("externals", []):
                    result.setdefault(streamed_wem["id"], (streamed_wem, read_path))
        except Exception as e:
            logger.error(f"[Browser] Streamed WEM index scan failed: {e}")
        self._streaming_streamed_index_key = cache_key
        self._streaming_streamed_wem_index = result
        return result

    def _merge_patch_entries_into_index(self, index_dict, tab_directory):
        # Surface a tab's own Patch.pck WEMs in its search index, mapped to a SoundBank in the same folder.
        # Persistent mirrors StreamingAssets, so a Patch.pck merges only into the tab whose folder it shares.
        patch_map = self._get_patch_pck_wems_by_bnk()
        if not patch_map:
            logger.warning("[Search Index] No Patch.pck banks found (patch_map empty) - Patch.pck sounds will NOT be searchable")
            return
        game = self._active_game()
        # Normalised streaming/persistent audio roots; a folder is identified by its subpath under whichever root holds it.
        norm_roots = []
        if getattr(self, "_audio_root", None):
            norm_roots.append(os.path.normcase(os.path.abspath(str(self._audio_root))))
        for subpath in (game.game_audio_subpath, game.persistent_audio_subpath):
            norm_roots.append(os.path.normcase(os.path.abspath(str(Path(self.game_root_dir).joinpath(*subpath)))))

        def folder_key(path):
            # Relative subpath of `path` under its audio root; a Persistent Patch.pck and its mirrored tab folder match here.
            target = os.path.normcase(os.path.abspath(str(path)))
            for root in norm_roots:
                if target == root:
                    return ""
                if target.startswith(root + os.sep):
                    return target[len(root) + 1:]
            return None

        tab_folder = folder_key(tab_directory)
        patch_bnk_ids = {bnk_id for (_path, bnk_id) in patch_map}
        bnk_to_streaming_pck = {}
        for fid, locs in index_dict.items():
            for loc in locs:
                if loc.get("type") == "bnk" and fid in patch_bnk_ids:
                    bnk_to_streaming_pck.setdefault(fid, loc["pck_path"])
                    break
        orphan_bnks = self._get_orphan_patch_bnks()
        orphan_keys = set(orphan_bnks.keys())
        # Index this folder's orphan BNK ids themselves; they have no SoundBank entry.
        # Without this, searching a Patch.pck-only bnk id finds nothing even though the tree lists it.
        for orphan in orphan_bnks.values():
            if folder_key(Path(orphan["path"]).parent) != tab_folder:
                continue
            bnk_id = orphan["bnk_id"]
            locs = index_dict.setdefault(bnk_id, [])
            if not any(l.get("type") == "bnk" and l.get("pck_path") == orphan["path"] for l in locs):
                locs.append({"pck_path": orphan["path"], "type": "bnk", "lang_id": orphan.get("lang_id", 0)})
        for (patch_path, bnk_id), wems in patch_map.items():
            # A Patch.pck touches only its own folder: skip banks that belong to another tab.
            if folder_key(Path(patch_path).parent) != tab_folder:
                continue
            is_orphan = (patch_path, bnk_id) in orphan_keys
            # Counterpart-present BNKs map to their SoundBank; orphans map to the Patch source so search reaches them.
            target_pck = bnk_to_streaming_pck.get(bnk_id) or (patch_path if is_orphan else None)
            if not target_pck:
                continue
            for wem_id, (override_name, lang_id) in wems.items():
                locs = index_dict.setdefault(wem_id, [])
                if any(
                    l.get("pck_path") == target_pck and l.get("bnk_id") == bnk_id
                    for l in locs
                ):
                    continue
                locs.append({
                    "pck_path": target_pck,
                    "type": "wem_embedded",
                    "bnk_id": bnk_id,
                    "lang_id": lang_id,
                    "source_override": override_name,
                })
        logger.info(f"[Search Index] Merged '{tab_folder}' Patch.pck into search: {len(patch_map)} bank(s), {len(orphan_bnks)} orphan(s) scanned")

    def cancel_indexing(self):
        # Public stop for the file-index build (called on game switch / directory change).
        self._index_cancel.set()

    def _build_file_index(self, pck_files):

        self._index_cancel.set()

        self.file_id_index = {}
        self.index_ready = False
        pck_paths = [str(pck) for pck in pck_files]
        self._indexing_directory = str(self._current_tree_key or self._current_directory)

        self._index_cancel = threading.Event()
        cancel = self._index_cancel
        # Snapshot the tab's folder now so a mid-build tab switch can't scope the merge to the wrong folder.
        tab_directory = self._current_directory

        # Unique key per rebuild so a superseding index is never refused; the prior run sees its
        # cancel event set above and exits.
        self._index_seq = getattr(self, "_index_seq", 0) + 1
        worker = FunctionWorker(
            lambda: self._build_index_threaded(pck_paths, cancel, tab_directory),
            cancel_event=cancel,
        )
        self._workers.start(f"index:{self._index_seq}", worker)

    def _build_index_threaded(self, pck_paths, cancel_event, tab_directory):

        temp_index = {}
        for i, pck_path in enumerate(pck_paths):
            if cancel_event.is_set():
                return

            try:
                QMetaObject.invokeMethod(
                    self, "_updateIndexProgress",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(int, i + 1), Q_ARG(int, len(pck_paths)),
                )

                indexer = PCKIndexer(pck_path)
                indexer.build_index()

                for bnk_info in indexer.index_data["banks"]:
                    if cancel_event.is_set():
                        return

                    bnk_id = bnk_info["id"]
                    temp_index.setdefault(bnk_id, []).append({
                        "pck_path": pck_path, "type": "bnk", "lang_id": bnk_info["lang_id"]
                    })

                    try:
                        bnk_bytes = indexer.extract_single_file(bnk_id, "bnk", bnk_info["lang_id"])
                        bi = BNKIndexer(bnk_bytes)
                        bi.parse_didx()
                        for wem in bi.wem_list:
                            temp_index.setdefault(wem["wem_id"], []).append({
                                "pck_path": pck_path, "type": "wem_embedded",
                                "bnk_id": bnk_id, "lang_id": bnk_info["lang_id"],
                            })
                    except Exception:
                        pass

                for wem_info in indexer.index_data["sounds"] + indexer.index_data["externals"]:
                    temp_index.setdefault(wem_info["id"], []).append({
                        "pck_path": pck_path, "type": "wem", "lang_id": wem_info["lang_id"]
                    })

            except Exception:
                pass

        # Merge this tab's own Patch.pck WEMs into the index (cheap; the scan is already cached).
        if not cancel_event.is_set():
            try:
                self._merge_patch_entries_into_index(temp_index, tab_directory)
            except Exception as e:
                logger.error(f"[Browser] Patch.pck index merge failed: {e}")

        if cancel_event.is_set():
            return

        QMetaObject.invokeMethod(
            self, "_finalizeIndex",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG(object, temp_index),
        )

    @pyqtSlot(int, int)
    def _updateIndexProgress(self, current, total):
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Indexing... %1/%2 PCK files").replace("%1", str(current)).replace("%2", str(total)))

    @pyqtSlot(object)
    def _finalizeIndex(self, index_data):
        self.file_id_index = index_data
        self.index_ready = True

        if hasattr(self, '_indexing_directory') and self._indexing_directory:
            self._index_cache[self._indexing_directory] = index_data

        self.statusUpdate.emit(QCoreApplication.translate("Application", "Index ready - %1 unique file IDs").replace("%1", str(len(self.file_id_index))))

    def _resolve_pck_path(self, pck_filename):
        for data in self._item_data.values():
            p = data.get("pck_path", "")
            if p and Path(p).name == Path(pck_filename).name:
                return p

        for loaded_path in self._pck_loaded:
            if Path(loaded_path).name == Path(pck_filename).name:
                return loaded_path

        if self.game_root_dir:
            game = self._active_game()
            base_path = (
                Path(self._audio_root)
                if self._audio_root
                else Path(self.game_root_dir).joinpath(*game.game_audio_subpath)
            )
            candidate = base_path / Path(pck_filename)
            if candidate.exists():
                return str(candidate)

            direct_candidate = base_path / Path(pck_filename).name
            if direct_candidate.exists():
                return str(direct_candidate)

            if base_path.exists():
                target_name = Path(pck_filename).name
                target_rel = str(Path(pck_filename)).replace("\\", "/")
                for pck_file in base_path.rglob("*.pck"):
                    rel = str(pck_file.relative_to(base_path)).replace("\\", "/")
                    if pck_file.name == target_name or rel == target_rel:
                        return str(pck_file)

        return ""

    def _find_item_meta(self, item_id, item_type, pck_path, parent_bnk=""):

        for key, data in self._item_data.items():
            if data.get("type") == "wem" and str(data.get("file_id")) == item_id:
                if not pck_path or data.get("pck_path") == pck_path:
                    return data
            elif data.get("type") == "wem_embedded" and str(data.get("wem_id")) == item_id:
                if not pck_path or data.get("pck_path") == pck_path:
                    if parent_bnk and str(data.get("bnk_id")) != parent_bnk:
                        continue
                    return data
            elif data.get("type") == "bnk" and str(data.get("file_id")) == item_id:
                if not pck_path or data.get("pck_path") == pck_path:
                    return data
        return None

    def _lookup_sound_info(self, wem_bytes, file_id=None):
        try:
            info = self.sound_db.get_sound_info(wem_bytes)
            if info:
                return info
        except Exception:
            pass

        if file_id is None:
            return None

        try:
            by_id = self.sound_db.search_by_id(file_id)
            if by_id:
                return next(iter(by_id.values()))
        except Exception:
            pass
        return None

    @staticmethod
    def _format_size(bytes_size):
        for unit in ["B", "KB", "MB", "GB"]:
            if bytes_size < 1024:
                return f"{bytes_size:.1f} {unit}"
            bytes_size /= 1024
        return f"{bytes_size:.1f} TB"

    @staticmethod
    def _format_time(ms):
        seconds = ms // 1000
        minutes = seconds // 60
        seconds = seconds % 60
        return f"{minutes:02d}:{seconds:02d}"

    @staticmethod
    def _get_wem_duration(wem_bytes):
        try:
            if len(wem_bytes) < 12:
                return ""
            if wem_bytes[:4] != b'RIFF':
                return ""

            pos = 12
            fmt_tag = 0
            sample_rate = 0
            avg_bytes = 0
            total_samples = 0

            while pos < len(wem_bytes) - 8:
                chunk_id = wem_bytes[pos:pos + 4]
                chunk_size = struct.unpack_from('<I', wem_bytes, pos + 4)[0]
                chunk_data = pos + 8

                if chunk_id == b'fmt ':
                    if chunk_size >= 16:
                        fmt_tag = struct.unpack_from('<H', wem_bytes, chunk_data)[0]
                        sample_rate = struct.unpack_from('<I', wem_bytes, chunk_data + 4)[0]
                        avg_bytes = struct.unpack_from('<I', wem_bytes, chunk_data + 8)[0]

                        if fmt_tag == 0xFFFF and chunk_size >= 0x1C:
                            total_samples = struct.unpack_from('<I', wem_bytes, chunk_data + 0x18)[0]

                elif chunk_id == b'vorb':
                    if chunk_size >= 4 and not total_samples:
                        total_samples = struct.unpack_from('<I', wem_bytes, chunk_data)[0]

                elif chunk_id == b'data' and fmt_tag == 1 and sample_rate > 0 and not total_samples:
                    channels = struct.unpack_from('<H', wem_bytes, 12 + 8 + 2)[0] if len(wem_bytes) > 24 else 1
                    bits = struct.unpack_from('<H', wem_bytes, 12 + 8 + 14)[0] if len(wem_bytes) > 34 else 16
                    frame_size = max(bits // 8, 1) * max(channels, 1)
                    total_samples = chunk_size // frame_size

                pos = chunk_data + chunk_size
                if chunk_size % 2 != 0:
                    pos += 1

            if sample_rate > 0 and total_samples > 0:
                duration_secs = total_samples / sample_rate
                mins = int(duration_secs) // 60
                secs = int(duration_secs) % 60
                return f"{mins}:{secs:02d}"

            if sample_rate > 0 and avg_bytes > 0:
                file_size = len(wem_bytes)
                duration_secs = file_size / avg_bytes
                mins = int(duration_secs) // 60
                secs = int(duration_secs) % 60
                return f"~{mins}:{secs:02d}"
        except Exception:
            pass
        return ""

    @pyqtSlot()
    def downloadOfficialTagDb(self):
        if self._workers.is_running("tag_db_download"):
            return

        self.statusUpdate.emit(QCoreApplication.translate("Application", "Downloading official tag database..."))
        self.tagDbDownloadStarted.emit()

        worker = TagDatabaseDownloadWorker()
        worker.downloadFinished.connect(self._on_tag_db_downloaded)
        worker.errorOccurred.connect(self._on_tag_db_error)
        self._workers.start("tag_db_download", worker)

    def _on_tag_db_downloaded(self, temp_path):
        self._tag_db_temp_path = temp_path
        try:
            with open(temp_path, "rb") as f:
                raw = f.read()
            self._tag_db_latest_hash = hashlib.sha256(raw).hexdigest()
            data = json.loads(raw.decode("utf-8"))
            entry_count = len(data)
            self.tagDbDownloadReady.emit(entry_count)
            self.statusUpdate.emit(
                QCoreApplication.translate("Application", "Official tag database downloaded (%1 entries)").replace("%1", str(entry_count))
            )
        except Exception as e:
            self.tagDbDownloadError.emit(QCoreApplication.translate("Application", "Failed to read downloaded database: %1").replace("%1", str(e)))

    def _on_tag_db_error(self, message):
        self._tag_db_temp_path = None
        self.tagDbDownloadError.emit(message)
        self.statusUpdate.emit(QCoreApplication.translate("Application", "Tag database download failed: %1").replace("%1", message))

    @pyqtSlot(bool)
    def applyOfficialTagDb(self, merge):
        if not self._tag_db_temp_path:
            self.tagDbDownloadError.emit(QCoreApplication.translate("Application", "No downloaded database available"))
            return

        try:
            count = self.sound_db.import_from_file(self._tag_db_temp_path, merge=merge)
            self.tagDbImportComplete.emit(count)
            if merge:
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Merged tag database -- %1 entries imported").replace("%1", str(count)))
            else:
                self.statusUpdate.emit(QCoreApplication.translate("Application", "Replaced tag database -- %1 entries imported").replace("%1", str(count)))

            if hasattr(self, "_tag_db_latest_hash"):
                try:
                    settings = {}
                    if self.settings_file.exists():
                        with open(self.settings_file, "r") as f:
                            settings = json.load(f)
                    settings["tag_db_last_seen_hash"] = self._tag_db_latest_hash
                    self._tag_db_last_seen_hash = self._tag_db_latest_hash
                    with open(self.settings_file, "w") as f:
                        json.dump(settings, f, indent=2)
                except Exception:
                    pass
        except Exception as e:
            self.tagDbDownloadError.emit(QCoreApplication.translate("Application", "Failed to apply tag database: %1").replace("%1", str(e)))
            self.statusUpdate.emit(QCoreApplication.translate("Application", "Failed to apply tag database: %1").replace("%1", str(e)))
        finally:
            try:
                os.unlink(self._tag_db_temp_path)
            except Exception:
                pass
            self._tag_db_temp_path = None

    @pyqtSlot()
    def checkForNewTagDb(self):
        if self._tag_db_notify_dismissed:
            return
        if self._tag_db_check_done:
            return
        if self._workers.is_running("tag_db_check"):
            return

        self._tag_db_check_done = True
        worker = TagDatabaseCheckWorker(self._tag_db_last_seen_hash)
        worker.newTagsFound.connect(self._on_new_tags_found)
        self._workers.start("tag_db_check", worker)

    def _on_new_tags_found(self, entry_count, content_hash):
        self._tag_db_latest_hash = content_hash
        self.newTagDbAvailable.emit(entry_count)

    @pyqtSlot(bool)
    def dismissTagDbNotify(self, dont_show_again):
        try:
            settings = {}
            if self.settings_file.exists():
                with open(self.settings_file, "r") as f:
                    settings = json.load(f)

            if hasattr(self, "_tag_db_latest_hash"):
                settings["tag_db_last_seen_hash"] = self._tag_db_latest_hash
                self._tag_db_last_seen_hash = self._tag_db_latest_hash

            if dont_show_again:
                settings["tag_db_notify_dismissed"] = True
                self._tag_db_notify_dismissed = True

            with open(self.settings_file, "w") as f:
                json.dump(settings, f, indent=2)
        except Exception as e:
            logger.error(f"[Audio Browser] Error saving tag DB notify preference: {e}")

    @pyqtSlot()
    def refresh_audio_tools(self):

        self.audio_player.refresh_tools()
        logger.info("[Audio Browser] Audio tools refreshed")

    def cleanup(self):

        self.audio_player.stop()
        self.cache_manager.cleanup()
        # Stop background work before closing the SQLite-backed index those threads write to.
        self._match_cancel.set()
        self._index_cancel.set()
        self._workers.shutdown()
        if self._tag_db_temp_path:
            try:
                os.unlink(self._tag_db_temp_path)
            except Exception:
                pass
        if self.constellation_index is not None:
            try:
                self.constellation_index.close()
            except Exception:
                pass
