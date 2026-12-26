import copy
import hashlib
import io
import json
import os
import shutil
import struct
import tempfile
import threading
import urllib.error
import urllib.request
import wave
import zipfile
from collections import Counter
from pathlib import Path

from PyQt6.QtCore import (
    Q_ARG,
    QMetaObject,
    QObject,
    Qt,
    QTimer,
    pyqtProperty,
    pyqtSignal,
    pyqtSlot,
)

import src.games.app_config as app_config
from src.audio import constellation
from src.audio.constellation_index import ConstellationIndex
from src.audio.converter import AudioConverter, wem_format_tag_and_channels
from src.audio.fingerprint_database import FingerprintDatabase
from src.audio.matcher import AudioMatcher
from src.audio.playback_cache import PlaybackCache
from src.audio.player import AudioPlayer
from src.audio.sound_tags import SoundTags
from src.games.app_config import APP_NAME
from src.games.audio_browser_handler import AudioBrowserHandler
from src.games.game_registry import (
    DEFAULT_GAME_ID,
    detect_game_id_from_path,
    find_game_data_dir,
    get_game,
    get_supported_games,
    is_valid_game_data_dir,
    stored_audio_dirs,
)
from src.gui import alert_dialogs
from src.gui.bridges.base_worker import BaseWorker, FunctionWorker, WorkerRegistry, game_write_state, refuse_if_writing
from src.gui.file_dialogs import FileDialogs
from src.mods import patch_backup
from src.mods.applied_changes import BROWSER, has_changes, load_applied_changes, page_changes
from src.mods.browser_draft import BrowserDraft
from src.mods.game_rebuild import apply_page_changes
from src.mods.mod_relinker import relink_browser_draft
from src.mods.package_manager import ModPackageManager, is_hirc_mod
from src.mods.patch_backup import BACKUP_SUFFIX
from src.mods.patch_target_resolver import find_patch_pck_sources, soundbank_bnk_ids_by_folder
from src.mods.replacement_keys import replacement_wem_id
from src.settings.config_manager import (
    get_config_dir,
    get_game_constellation_index_file,
    get_game_fingerprint_database_file,
    get_game_sound_database_file,
    get_temp_dir,
    load_settings,
    save_setting,
    save_settings,
)
from src.system.bundle_paths import get_base_path
from src.system.localization import localized
from src.system.logger import get_logger
from src.system.network import open_url
from src.wwise.bnk_indexer import BNKIndexer, count_didx_wems
from src.wwise.pck_indexer import PCKIndexer
from src.wwise.wem_format import riff_format
from src.wwise.wem_ptadpcm import PTADPCM_FORMAT_TAG
from src.wwise.wem_vorbis import WWISE_VORBIS_FORMAT_TAG

logger = get_logger(__name__)


_DATA_DIR_NAMES = tuple(game.data_dir_name for game in get_supported_games())
IN_GAME_FIELDS = ("file_type", "bnk_id", "lang_id", "date_modified", "loop_point_mode", "loop_point_manual_ms", "volume_enabled", "volume_db")
MATCH_RESULT_COUNT = 20
MATCH_BATCH_SIZE = 20

CODEC_NAMES = {WWISE_VORBIS_FORMAT_TAG: "Vorbis", PTADPCM_FORMAT_TAG: "PTADPCM", 0x0001: "PCM"}


def _get_tag_database_url():
    if app_config.DEBUG:
        dev_path = get_base_path() / "data" / app_config.APP_SHORT_NAME / "dev_sound_database.json"
        return dev_path.as_uri()
    return f"https://raw.githubusercontent.com/Entity378/{APP_NAME}/main/data/{app_config.APP_SHORT_NAME}/official_sound_database.json"


def _mirrored_folder(pck_path):
    # The StreamingAssets folder a pck stands for, so a Persistent override and the pcks of its folder compare equal.
    streaming_path = Path(str(pck_path).replace("Persistent", "StreamingAssets"))
    return os.path.normcase(str(streaming_path.parent))


def _staging_pck_key(metadata, audio_root):
    # The one staging key for every action on an item: rel path like 'En/Patch.pck' from the audio root, name as fallback.
    # Items surfaced from a protected override carry pck_name and stage under that live name.
    if metadata.get("pck_name"):
        return metadata["pck_name"]
    pck_file_path = Path(metadata["pck_path"])
    try:
        norm_pck = Path(str(pck_file_path).replace("Persistent", "StreamingAssets"))
        norm_root = Path(str(audio_root).replace("Persistent", "StreamingAssets"))
        return str(norm_pck.relative_to(norm_root)).replace("\\", "/")
    except (ValueError, TypeError):
        return pck_file_path.name


class ReplaceAudioWorker(BaseWorker):
    progress = pyqtSignal(str)
    finished = pyqtSignal(bool, str)

    def __init__(self, custom_file_path, metadata, normalize, draft, audio_root=None, normalize_lufs=-9, replaced_format_tag=None, replaced_channels=None):
        super().__init__()
        self.custom_file_path = custom_file_path
        self.metadata = metadata
        self.normalize = normalize
        self.normalize_lufs = normalize_lufs
        self.draft = draft
        self.audio_root = audio_root
        self.replaced_format_tag = replaced_format_tag
        self.replaced_channels = replaced_channels

    def work(self):
        try:
            pck_key = _staging_pck_key(self.metadata, self.audio_root)

            if self.metadata["type"] == "wem":
                file_id = self.metadata["file_id"]
                lang_id = self.metadata["lang_id"]
                bnk_id = None
            else:
                file_id = self.metadata["wem_id"]
                lang_id = self.metadata.get("lang_id", 0)
                bnk_id = self.metadata["bnk_id"]

            custom_file = Path(self.custom_file_path)
            converter = AudioConverter()
            # The bank names the codec of each sound, so a PTADPCM sound needs a PTADPCM WEM to be decoded at all.
            needs_ptadpcm = self.replaced_format_tag == PTADPCM_FORMAT_TAG
            if custom_file.suffix.lower() == ".wem":
                wem_file = custom_file
                wem_format = wem_format_tag_and_channels(custom_file.read_bytes())
                is_ptadpcm = bool(wem_format) and wem_format[0] == PTADPCM_FORMAT_TAG
                if self.replaced_format_tag and is_ptadpcm != needs_ptadpcm:
                    encode = converter.wav_to_ptadpcm_wem if needs_ptadpcm else converter.wav_to_vorbis_wem
                    with tempfile.TemporaryDirectory(dir=get_temp_dir()) as temp_dir:
                        decoded_wav = converter.wem_to_wav(custom_file, Path(temp_dir) / "decoded.wav")
                        wem_file = encode(decoded_wav, self.draft.new_wem_path(custom_file.stem), self.replaced_channels)
            else:
                self.progress.emit(
                    localized("Converting %1 to WEM...", custom_file.suffix)
                )
                draft_wem = str(self.draft.new_wem_path(custom_file.stem))
                if needs_ptadpcm:
                    wem_file = converter.any_to_ptadpcm_wem(
                        str(custom_file), draft_wem, normalize=self.normalize, normalize_lufs=self.normalize_lufs, replaced_channels=self.replaced_channels
                    )
                else:
                    wem_file = converter.any_to_vorbis_wem(
                        str(custom_file), draft_wem, normalize=self.normalize, normalize_lufs=self.normalize_lufs, replaced_channels=self.replaced_channels
                    )

            self.progress.emit(
                localized("Staging replacement...")
            )
            self.draft.add_replacement(
                pck_key, file_id, str(wem_file),
                "wem" if bnk_id is None else "bnk",
                lang_id, bnk_id,
            )

            self.finished.emit(True,
                localized("Replacement staged: %1 (ID: %2) - Click 'Apply Changes' to activate", pck_key, file_id)
            )

        except RuntimeError as e:
            self.finished.emit(False, str(e))
        except Exception as e:
            logger.exception("unhandled")
            self.finished.emit(False, str(e))


class DownloadTagDatabaseWorker(BaseWorker):
    downloadFinished = pyqtSignal(str)
    errorOccurred = pyqtSignal(str)

    def work(self):
        try:
            url = _get_tag_database_url()
            request = urllib.request.Request(url)
            request.add_header("User-Agent", "XXAR-TagDB")

            with open_url(request, timeout=30) as response:
                data = response.read()
            if self.is_cancelled():
                return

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
            self.errorOccurred.emit(localized("Downloaded file is not valid JSON"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                self.errorOccurred.emit(localized("Official tag database not found on GitHub"))
            else:
                self.errorOccurred.emit(localized("HTTP error: %1 %2", e.code, e.reason))
        except urllib.error.URLError as e:
            self.errorOccurred.emit(localized("Network error: %1", e.reason))
        except Exception as e:
            self.errorOccurred.emit(localized("Download failed: %1", e))


class CheckTagDatabaseWorker(BaseWorker):
    newTagsFound = pyqtSignal(int, str)

    def __init__(self, last_seen_hash):
        super().__init__()
        self.last_seen_hash = last_seen_hash

    def work(self):
        try:
            url = _get_tag_database_url()
            request = urllib.request.Request(url)
            request.add_header("User-Agent", "XXAR-TagDB")

            with open_url(request, timeout=15) as response:
                data = response.read()

            content_hash = hashlib.sha256(data).hexdigest()

            if content_hash == self.last_seen_hash:
                return

            tag_database = json.loads(data.decode("utf-8"))
            entry_count = len(tag_database)

            if entry_count == 0:
                return

            self.newTagsFound.emit(entry_count, content_hash)

        except Exception:
            logger.exception("Tag database update check failed")


class AudioBrowserBridge(QObject):
    statusUpdate = pyqtSignal(str, arguments=["message"])
    toastRequested = pyqtSignal(str, arguments=["message"])
    nowPlayingUpdate = pyqtSignal(str, arguments=["text"])
    playbackStateUpdate = pyqtSignal(bool, bool, bool, arguments=["playing", "paused", "enabled"])
    progressUpdate = pyqtSignal(float, str, arguments=["position", "timeText"])
    volumeChanged = pyqtSignal()
    treeCleared = pyqtSignal()
    treeItemsReady = pyqtSignal(list, arguments=["items"])
    languageTabsReady = pyqtSignal(list, arguments=["tabs"])
    languageTabLabelsChanged = pyqtSignal(list, arguments=["labels"])
    languageTabSelected = pyqtSignal(int, arguments=["index"])
    gameDirectoryReady = pyqtSignal(str, arguments=["path"])
    errorOccurred = pyqtSignal(str, str, arguments=["title", "message"])
    alertDialogRequested = pyqtSignal(str, str, str, arguments=["title", "message", "sticker"])
    successDialogRequested = pyqtSignal(str, str, str, arguments=["title", "message", "sticker"])
    searchResultsReady = pyqtSignal(str, list, arguments=["query", "results"])
    navigateToItem = pyqtSignal(str, str, str, arguments=["fileId", "pckPath", "bnkId"])
    changesReady = pyqtSignal(list, arguments=["changes"])
    changeInfoReady = pyqtSignal(str, float, float, str, arguments=["rowKey", "originalMs", "replacementMs", "replacementFormat"])
    closeChangesDialog = pyqtSignal()
    tagDialogReady = pyqtSignal(object, arguments=["soundInfo"])
    tagUpdated = pyqtSignal(str, str, str, str, arguments=["itemId", "itemType", "pckPath", "tagText"])
    exportMetadataDialogReady = pyqtSignal(object, arguments=["metadata"])
    thumbnailPathSelected = pyqtSignal(str, arguments=["path"])
    changesCountUpdated = pyqtSignal(int, arguments=["count"])
    changesInGameUpdated = pyqtSignal(bool, arguments=["inGame"])
    normalizeAudioChanged = pyqtSignal(bool, arguments=["enabled"])
    normalizeTargetLufsChanged = pyqtSignal(int, arguments=["lufs"])
    hideEmptyBnkChanged = pyqtSignal(bool, arguments=["enabled"])
    mergeWemChanged = pyqtSignal(bool, arguments=["enabled"])
    hideUselessPckChanged = pyqtSignal(bool, arguments=["enabled"])
    loadingStarted = pyqtSignal(str, arguments=["message"])
    loadingFinished = pyqtSignal()
    tagDatabaseDownloadStarted = pyqtSignal()
    tagDatabaseDownloadReady = pyqtSignal(int, arguments=["entryCount"])
    tagDatabaseDownloadError = pyqtSignal(str, arguments=["message"])
    tagDatabaseImportComplete = pyqtSignal(int, arguments=["importedCount"])
    newTagDatabaseAvailable = pyqtSignal(int, arguments=["entryCount"])
    matchResultsReady = pyqtSignal(list, arguments=["results"])

    def __init__(self, parent=None):
        super().__init__(parent)


        self.playback_cache = PlaybackCache(max_cached_files=100)
        self.audio_player = AudioPlayer(AudioConverter(), self.playback_cache)
        # Real DBs are constructed by _set_active_game_databases() at end of __init__.
        self.sound_tags = None
        self.fingerprint_database = None
        self.constellation_index = None
        self.draft = None

        self.game_data_dir = None
        self.game_id = DEFAULT_GAME_ID
        active_game = get_game(self.game_id)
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
        self._index_seq = 0
        self._latest_index_seq_by_tab_key = {}
        self._tree_cache = {}

        # Mapping {bnk_id: {wem_id: (override_name, lang_id)}} from Patch/Hotfix PCKs.
        # The mapping is cached per game so tab switches don't redo the scan.
        self._patch_pck_wems_by_bnk = None
        self._patch_pck_cache_key = None
        # {bnk_id: {"path", "lang_id", "override"}} for Patch/Hotfix banks with no SoundBank counterpart.
        self._orphan_patch_bnks = None
        self._orphan_bnks_cache_key = None
        # {override path: {wem_id: entry}} for the streamed WEMs and voice lines only a Patch/Hotfix pck holds in its folder.
        self._override_only_streamed = None
        self._override_only_streamed_key = None
        # {StreamingAssets folder: (streamed, banks)} of the Patch/Hotfix pcks, the copies the game plays.
        self._override_copies = None
        self._override_copies_key = None
        # {wem_id: (sw, pck_path)} of every StreamingAssets streamed WEM (all languages), for merge pairing.
        self._streaming_streamed_wem_index = None
        self._streaming_streamed_index_key = None
        self._current_directory = None
        self._current_tree_key = None
        self._audio_root = None
        self._match_metadata = {}
        self._active_browser_handler = AudioBrowserHandler(self, self.game_id)

        self._workers = WorkerRegistry("audio_browser")
        self._index_cancel = threading.Event()
        self._pending_change_info = None
        self._pending_navigation = None
        self._playback_duration = 0
        self._playing_text = ""

        self._imported_mod_metadata = {}
        self._match_cancel = threading.Event()
        self._tag_database_temp_path = None
        self._tag_database_notify_dismissed = False
        self._tag_database_last_seen_hash = ""
        self._tag_database_check_done = False
        self._active_database_game_id = None

        self.audio_player.state_changed.connect(self._on_playback_state_changed)
        self.audio_player.position_changed.connect(self._on_position_changed)
        self.audio_player.duration_changed.connect(self._on_duration_changed)
        self.audio_player.error_occurred.connect(self._on_playback_error)
        self._set_active_game_databases(self.game_id)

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
        self._override_only_streamed = None
        self._override_only_streamed_key = None
        self._override_copies = None
        self._override_copies_key = None
        self._streaming_streamed_wem_index = None
        self._streaming_streamed_index_key = None

    def _repoint_language_folders_to_streaming(self):
        # After promotion a folder first seen in Persistent exists in StreamingAssets too; retarget its tab to the clean copy.
        # Returns True when at least one tab was repointed.
        if not self.game_data_dir or not self.language_folders:
            return False
        streaming_root, persistent_root = self._audio_roots()
        repointed = False
        for info in self.language_folders.values():
            try:
                relative_path = info["path"].relative_to(persistent_root)
            except (KeyError, ValueError):
                continue
            candidate = streaming_root / relative_path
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
        # Protected overrides (Patch.pck/Hotfix.pck) get their modded banks nulled in the live file on apply.
        # Read the pristine source instead: the state-dir backup when valid, else the live file.
        path = Path(pck_path)
        if path.name.endswith(BACKUP_SUFFIX):
            return str(path)
        if not self._active_game().is_protected_pck(path.name) or not self.game_data_dir:
            return pck_path
        game = self._active_game()
        persistent_root = Path(self.game_data_dir).joinpath(*game.persistent_audio_subpath)
        return patch_backup.pristine_path(path, persistent_root, game)

    def _set_active_browser_handler(self, game_id):
        game_changed = self.game_id != game_id
        self.game_id = game_id
        game = get_game(game_id)
        if game_changed:
            self._workers.cancel("tag_db_download")
            self.merge_wem_enabled = game.merge_wem_default
            self.hide_useless_pck_enabled = game.hide_useless_pck_default
        self._active_browser_handler = AudioBrowserHandler(self, game_id)
        self._set_active_game_databases(game_id)
        self.mergeWemChanged.emit(self.merge_wem_enabled)
        self.hideUselessPckChanged.emit(self.hide_useless_pck_enabled)

    def _show_game_without_folder(self, game_id):
        self.cancel_indexing()
        self.game_data_dir = None
        self.language_folders = {}
        self.current_language_folder = ""
        self.file_id_index = {}
        self._set_active_browser_handler(game_id)
        self.treeCleared.emit()
        self.languageTabsReady.emit([])
        self.statusUpdate.emit(localized("No game directory configured. Set it in Settings."))

    def retranslate(self):
        # A language change relabels the tabs in place, so the open tab and its tree stay as they are.
        if self.language_folders:
            self.languageTabLabelsChanged.emit(self._active_browser_handler.language_tab_labels())

    def _set_active_game_databases(self, game_id):
        if self._active_database_game_id == game_id:
            return

        self.sound_tags = SoundTags(
            path=get_game_sound_database_file(game_id)
        )
        self.fingerprint_database = FingerprintDatabase(
            path=get_game_fingerprint_database_file(game_id)
        )
        if self.constellation_index is not None:
            self.constellation_index.close()
        self.constellation_index = ConstellationIndex(
            sqlite_path=get_game_constellation_index_file(game_id)
        )
        self.draft = BrowserDraft(game_id=game_id)
        self._active_database_game_id = game_id
        self._emit_changes_count()
        self._refresh_changes_in_game()

    def _active_game(self):
        return get_game(self.game_id)

    @pyqtSlot()
    def loadFromSettings(self):
        try:
            settings = load_settings()

            normalize = settings.get("normalize_audio", True)
            self.normalize_audio_enabled = normalize
            self.normalizeAudioChanged.emit(normalize)

            lufs = settings.get("normalize_target_lufs", -9)
            self.normalize_target_lufs = lufs
            self.normalizeTargetLufsChanged.emit(lufs)

            hide_empty_bnk = settings.get("hide_empty_bnk", True)
            self.hide_empty_bnk_enabled = hide_empty_bnk
            self.hideEmptyBnkChanged.emit(hide_empty_bnk)

            self._tag_database_notify_dismissed = settings.get("tag_db_notify_dismissed", False)

            selected_game = settings.get("selected_game", DEFAULT_GAME_ID)
            self._tag_database_last_seen_hash = settings.get(f"{selected_game}_tag_db_last_seen_hash", "")
            game_audio_dir, _ = stored_audio_dirs(settings, selected_game)
            game_data_dir = find_game_data_dir(game_audio_dir)
            if is_valid_game_data_dir(game_data_dir):
                self.gameDirectoryReady.emit(game_data_dir)
                self.scanLanguageFolders(game_data_dir)
            else:
                self._show_game_without_folder(selected_game)

            self._emit_changes_count()

        except Exception as e:
            logger.error(f"Error loading settings: {e}")

    @pyqtSlot(str)
    def scanLanguageFolders(self, selected_dir):
        if self._refuse_if_writing():
            return
        selected_dir = Path(selected_dir)

        data_folder = None
        if selected_dir.name in _DATA_DIR_NAMES:
            data_folder = selected_dir
        else:
            for data_dir_name in _DATA_DIR_NAMES:
                candidate = selected_dir / data_dir_name
                if candidate.exists():
                    data_folder = candidate
                    break

        if not data_folder:
            data_folder = Path(find_game_data_dir(selected_dir))
            if data_folder.name not in _DATA_DIR_NAMES:
                data_folder = None

        if not data_folder or not data_folder.exists():
            self.errorOccurred.emit(
                localized("Invalid Directory"),
                localized("Could not find a supported *_Data folder. Supported folders: %1", ", ".join(_DATA_DIR_NAMES)),
            )
            return

        game_id = detect_game_id_from_path(data_folder, default=DEFAULT_GAME_ID)
        self._set_active_browser_handler(game_id)
        self._active_browser_handler.scan_language_folders(data_folder)

    def _load_music_tracks(self, audio_root, persistent_root):
        # The first build of the index reads the HIRC of every bank of the game, so it runs off the GUI thread while the tabs load.
        handler = self._active_browser_handler
        cancel_event = threading.Event()
        worker = FunctionWorker(lambda: handler.load_music_tracks(audio_root, cancel_event, persistent_root), cancel_event=cancel_event)
        self._workers.start("music_tracks", worker)

    def _check_missing_streaming_pcks(self, full_folder):
        worker = FunctionWorker(lambda: self._check_missing_streaming_threaded(full_folder))
        self._workers.start("missing_check", worker)

    def _check_missing_streaming_threaded(self, full_folder):
        try:
            game = self._active_game()
            soundbank_files = sorted(full_folder.glob(game.soundbank_pck_glob))
            streamed_files = sorted(full_folder.glob(game.streamed_pck_glob))

            logger.info(f"Found {len(soundbank_files)} soundbank PCK(s), "
                  f"{len(streamed_files)} streamed PCK(s) in {full_folder.name}/")

            if not soundbank_files:
                logger.info("No soundbank files found, skipping check")
                return

            if not streamed_files:
                logger.warning("Missing all streamed PCK files!")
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
                    logger.warning(f"{sb_file.name} has no matching {expected_streamed}")

            empty_pcks = []
            corrupt_pcks = []
            total_streaming_wems = 0

            for streamed_pck in streamed_files:
                try:
                    file_size = streamed_pck.stat().st_size
                    if file_size < 16:
                        empty_pcks.append(streamed_pck.name)
                        logger.warning(f"{streamed_pck.name} is empty ({file_size} bytes)")
                        continue

                    streamed_indexer = PCKIndexer(str(streamed_pck))
                    streamed_indexer.build_index()
                    wem_count = len(streamed_indexer.index_data["sounds"]) + len(streamed_indexer.index_data["externals"])
                    total_streaming_wems += wem_count

                    if wem_count == 0:
                        empty_pcks.append(streamed_pck.name)
                        logger.warning(f"{streamed_pck.name} contains 0 WEM files")
                    else:
                        logger.info(f"{streamed_pck.name}: {wem_count} WEM(s)")

                except Exception as e:
                    corrupt_pcks.append(streamed_pck.name)
                    logger.error(f"{streamed_pck.name} could not be parsed: {e}")

            logger.info(f"Total streaming WEMs: {total_streaming_wems}")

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
                logger.warning("Issues found with streaming PCK files")
                title, message, _ = alert_dialogs.damaged_streamed_pcks(detail)
                QMetaObject.invokeMethod(
                    self, "_emitStreamingAlert",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, title),
                    Q_ARG(str, message),
                )
            else:
                logger.info(f"All {len(streamed_files)} Streamed PCK files look healthy - all clear")

        except Exception as e:
            logger.error(f"Streamed pck check failed: {e}")

    @pyqtSlot(str, str)
    def _emitStreamingAlert(self, title, message):
        self.alertDialogRequested.emit(title, message, "error")

    @pyqtSlot(int)
    def onLanguageTabChanged(self, index):
        self._pending_navigation = None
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
        self._load_pck_files(folder_path)

    @staticmethod
    def _pck_row(pck_path):
        return {
            "fileName": Path(pck_path).name,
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

    def _load_pck_files(self, directory: Path):
        cache_key = str(directory)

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
                    logger.error(f"Patch.pck index merge on restore failed: {e}")
                self.index_ready = True
                file_id_count = len(self.file_id_index)
                if file_id_count == 1:
                    self.statusUpdate.emit(localized("Index ready - 1 unique file ID"))
                else:
                    self.statusUpdate.emit(localized("Index ready - %1 unique file IDs", file_id_count))
            else:
                self._build_file_index(cached["pck_files"])

            return

        self._item_data.clear()
        self._pck_loaded.clear()
        self._bnk_loaded.clear()

        handler = self._active_browser_handler
        pck_files = list(handler.collect_pck_files(directory))
        if not pck_files:
            self.statusUpdate.emit(localized("No PCK files found"))
            return

        items = []
        for pck_file in pck_files:
            if not handler.include_pck_file(
                pck_file,
                self.current_language_folder,
                self.hide_useless_pck_enabled,
            ):
                continue

            pck_path = str(pck_file)
            items.append(self._pck_row(pck_path))

            self._item_data[f"pck:{pck_path}"] = {
                "type": "pck",
                "path": pck_path,
            }

        # Surface Patch.pck/Hotfix.pck (which live in Persistent) carrying orphan banks, or streamed WEMs and voice lines, no pck of the folder has.
        # Only the override for the tab being listed, mirroring how SoundBank pcks are listed per language folder.
        persistent_dir = Path(str(directory).replace("StreamingAssets", "Persistent"))
        orphan_sources = {}
        for info in self._get_orphan_patch_bnks().values():
            src = Path(info["path"])
            if src.parent == persistent_dir:
                orphan_sources.setdefault(str(src), info["override"])
        for patch_path in self._get_override_only_streamed():
            if Path(patch_path).parent == persistent_dir:
                orphan_sources[patch_path] = Path(patch_path).name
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
        pck_count = len(items)
        if pck_count == 1:
            self.statusUpdate.emit(localized("Found 1 PCK file - building index..."))
        else:
            self.statusUpdate.emit(localized("Found %1 PCK files - building index...", pck_count))

        self._build_file_index(pck_files)

    @pyqtSlot(str, str, str, str)
    def onTreeItemExpanded(self, item_id, item_type, pck_path, lang_id):
        # A pck may hold a bank once per language, so a bank row is told apart by its pck and language too.
        if item_type == "BNK":
            bnk_lang_id = int(lang_id or 0)
            self._expand_bnk_item(item_id, pck_path, bnk_lang_id)

    @pyqtSlot(str, str, str, str)
    def onItemCollapsed(self, item_id, item_type, pck_path, lang_id):
        if item_type == "PCK":
            self._pck_loaded.pop(item_id, None)

            to_remove = [k for k in self._bnk_loaded if k.startswith(item_id + ":")]
            for k in to_remove:
                self._bnk_loaded.pop(k, None)
        elif item_type == "BNK":
            bnk_lang_id = int(lang_id or 0)
            self._bnk_loaded.pop(f"{pck_path}:{item_id}:{bnk_lang_id}", None)

    @pyqtSlot(str)
    def expandPckItem(self, pck_path):
        if pck_path in self._pck_loaded:
            return

        self._pck_loaded[pck_path] = True
        self.statusUpdate.emit(localized("Indexing %1...", Path(pck_path).name))

        try:
            # Read pristine (backup-preferred) for overrides; emit/key under pck_path so the tree nests as displayed.
            indexer = PCKIndexer(self._pristine_read_path(pck_path))
            indexer.build_index()

            # A protected override source (Patch.pck/Hotfix.pck, maybe its .xxar_backup) lists only its orphan banks and the streamed WEMs only it holds.
            # Counterpart-present ones are folded under their SoundBank, and pck_name carries the live name for staging.
            pck_base_name = Path(pck_path).name
            if pck_base_name.endswith(BACKUP_SUFFIX):
                pck_base_name = pck_base_name[:-len(BACKUP_SUFFIX)]
            is_protected_source = self._active_game().is_protected_pck(pck_base_name)
            orphan_ids = set()
            if is_protected_source:
                orphan_ids = {info["bnk_id"] for info in self._get_orphan_patch_bnks().values() if info["path"] == pck_path}

            items = []

            # Sweep the banks once through a single handle, reading DIDX headers instead of whole banks.
            # An unreadable bank stays listed, as it did when the per-bank parse raised.
            non_empty_bnk_offsets = None
            if self.hide_empty_bnk_enabled:
                non_empty_bnk_offsets = set()
                with open(self._pristine_read_path(pck_path), "rb") as bnk_scan:
                    for bnk_info in indexer.index_data["bnks"]:
                        try:
                            has_wems = count_didx_wems(
                                bnk_scan, bnk_info["offset"], bnk_info["size"]
                            ) > 0
                        except Exception:
                            has_wems = True
                        if has_wems:
                            non_empty_bnk_offsets.add(bnk_info["offset"])

            # A pck such as GI's Banks0.pck holds a bank once per language, each copy with its own WEMs, so each row names its language.
            # The name is the word the game's tabs use for it, else the pck's own.
            copy_count_by_bnk_id = Counter(bnk_info["id"] for bnk_info in indexer.index_data["bnks"])
            friendly_name_by_language = {friendly_name.lower(): friendly_name for _, friendly_name in self._active_game().language_folders}

            for bnk_info in indexer.index_data["bnks"]:
                bnk_id = str(bnk_info["id"])
                lang_id = bnk_info["lang_id"]

                if is_protected_source and bnk_info["id"] not in orphan_ids:
                    continue

                if non_empty_bnk_offsets is not None and bnk_info["offset"] not in non_empty_bnk_offsets:
                    continue

                data_key = f"bnk:{pck_path}:{bnk_id}:{lang_id}"
                self._item_data[data_key] = {
                    "type": "bnk",
                    "file_id": bnk_info["id"],
                    "lang_id": lang_id,
                    "pck_path": pck_path,
                    "metadata": bnk_info,
                }
                if is_protected_source:
                    self._item_data[data_key]["pck_name"] = pck_base_name

                file_name = f"{bnk_id}.bnk"
                if copy_count_by_bnk_id[bnk_info["id"]] > 1:
                    pck_language_name = indexer.lang_map.get(lang_id, str(lang_id))
                    base_language_name, _, _ = pck_language_name.partition("(")
                    friendly_name = friendly_name_by_language.get(base_language_name)
                    language_label = localized(friendly_name) if friendly_name else pck_language_name
                    file_name = f"{bnk_id}.bnk · {language_label}"

                items.append({
                    "fileName": file_name,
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
                    "langId": str(lang_id),
                })

            streamed_wems = indexer.index_data["sounds"] + indexer.index_data["externals"]
            if is_protected_source:
                override_only = self._get_override_only_streamed().get(pck_path, {})
                streamed_wems = [wem_info for wem_info in streamed_wems if wem_info["id"] in override_only]
            for wem_info in streamed_wems:
                # Merge on: skip a streamed WEM also embedded in a bank (shown merged there); keep standalone ones.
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
                if is_protected_source:
                    self._item_data[data_key]["pck_name"] = pck_base_name

                tag_text = ""
                duration_text = ""
                display_name = f"{wem_id}.wem"
                display_size = wem_info["size"]
                try:
                    wem_bytes, _ = self._streamed_wem_bytes(pck_path, wem_info["id"], wem_info["lang_id"], indexer)
                    display_size = len(wem_bytes)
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
                    "fileSize": self._format_size(display_size),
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

            self.treeItemsReady.emit(items)
            item_count = len(items)
            pck_file_name = Path(pck_path).name
            if item_count == 1:
                self.statusUpdate.emit(localized("Loaded 1 file from %1", pck_file_name))
            else:
                self.statusUpdate.emit(localized("Loaded %1 files from %2", item_count, pck_file_name))

        except Exception as e:
            logger.error(f"Expanding the pck failed: {e}")
            self.statusUpdate.emit(localized("Error loading %1: %2", Path(pck_path).name, e))

    def _expand_bnk_item(self, bnk_id: str, pck_path, lang_id):
        bnk_data = self._item_data.get(f"bnk:{pck_path}:{bnk_id}:{lang_id}")
        if not bnk_data:
            logger.warning(f"Bank {bnk_id} of {Path(pck_path).name} in language {lang_id} not found in loaded items; cannot expand")
            return

        load_key = f"{pck_path}:{bnk_id}:{lang_id}"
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
            logger.info(f"Bank {bnk_id}: loaded {len(wem_list)} embedded WEM(s)")

            # Pair against the shared streamed index so merge works for SoundBank and orphan Patch.pck banks alike.
            streaming_wem_data = self._get_streaming_streamed_wem_index() if self.merge_wem_enabled else {}
            # The override of the folder holds the copy of this bank the game plays, so a WEM both copies have is shown from there, as it plays.
            override_bnk = self._override_bnk_copy(bnk_data["pck_path"], bnk_data["file_id"])
            override_wems = {}
            if override_bnk is not None:
                _, override_bnk_bytes = override_bnk
                override_bnk_indexer = BNKIndexer(override_bnk_bytes)
                override_wems = {wem["wem_id"]: wem for wem in override_bnk_indexer.parse_didx()}

            items = []
            for wem_info in wem_list:
                wem_id = wem_info["wem_id"]
                streaming = streaming_wem_data.get(wem_id) if self.merge_wem_enabled else None
                played_wem = override_wems.get(wem_id, wem_info)

                display_size = played_wem["size"]
                is_merged = False
                if streaming:
                    streamed_wem, streamed_pck_path = streaming
                    if streamed_wem["size"] > played_wem["size"]:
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
                    # Orphan bank shown under Patch.pck: stage under the live override name, not the pristine source path.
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
                        streaming_indexer = PCKIndexer(self._pristine_read_path(streamed_pck_path))
                        streaming_indexer.build_index()
                        wem_bytes = streaming_indexer.extract_single_file(streamed_wem["id"], "wem", streamed_wem["lang_id"])
                    elif wem_id in override_wems:
                        wem_bytes = override_bnk_indexer.extract_wem(wem_id)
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
                    "parentLang": str(lang_id),
                })

            # Surface override-only WEMs (Patch/Hotfix banks) under the StreamingAssets SoundBank so staged replacements target a stable PCK name.
            # Skipped when this bank is itself an orphan shown under Patch.pck, since its WEMs are already listed above.
            existing_wem_ids = {w["wem_id"] for w in wem_list}
            try:
                if self.game_data_dir and not bnk_data.get("pck_name"):
                    persistent_root = Path(self.game_data_dir).joinpath(
                        *self._active_game().persistent_audio_subpath
                    )
                    bnk_folder = _mirrored_folder(bnk_data["pck_path"])
                    for patch_path, override_name in find_patch_pck_sources(
                        persistent_root, self._active_game()
                    ):
                        # The game plays the bank of the first override of its own folder, so the other languages and the copy it reads later stay out.
                        if _mirrored_folder(patch_path) != bnk_folder:
                            continue
                        read_path = self._pristine_read_path(patch_path)
                        try:
                            patch_pck_idx = PCKIndexer(read_path).build_index()
                        except Exception:
                            continue
                        matching_bnk = next(
                            (b for b in patch_pck_idx.get("bnks", [])
                             if b["id"] == bnk_data["file_id"]),
                            None,
                        )
                        if not matching_bnk:
                            continue
                        try:
                            with open(read_path, "rb") as f:
                                f.seek(matching_bnk["offset"])
                                patch_bnk_bytes = f.read(matching_bnk["size"])
                            patch_bnk_indexer = BNKIndexer(patch_bnk_bytes)
                            patch_wem_list = patch_bnk_indexer.parse_didx()
                        except Exception as e:
                            logger.error(f"Failed reading {override_name} bank {bnk_data['file_id']}: {e}")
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
                            # The patch bank only carries the prefetch; pair it with the full streamed copy so playback isn't truncated.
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
                                    p_streaming_indexer = PCKIndexer(self._pristine_read_path(p_streamed_pck_path))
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
                                "parentLang": str(lang_id),
                            })
                        break
            except Exception as e:
                logger.error(f"Patch.pck merge in bank view failed: {e}")

            self.treeItemsReady.emit(items)

        except Exception as e:
            self.statusUpdate.emit(localized("Error loading BNK %1: %2", bnk_id, e))

    @pyqtSlot(str, str, str)
    def onTreeItemDoubleClicked(self, item_id, item_type, pck_path):
        metadata = self._find_item_meta(item_id, item_type, pck_path)
        if not metadata:
            meta_key = f"{item_id}:{pck_path}"
            if meta_key in self._match_metadata:
                metadata = self._match_metadata[meta_key]
            else:
                metadata = self._meta_from_search_index(item_id, pck_path)
                if metadata is None:
                    return

        if metadata["type"] == "wem":
            self._play_wem_from_pck(metadata)
        elif metadata["type"] == "wem_embedded":
            self._play_wem_from_bnk(metadata)

    def _play_wem_from_pck(self, metadata):
        try:
            self.statusUpdate.emit(localized("Loading audio..."))
            wem_bytes, read_path = self._streamed_wem_bytes(metadata["pck_path"], metadata["file_id"], metadata["lang_id"])
            cache_key = self.playback_cache.get_cache_key(read_path, metadata["file_id"], "wem")
            self._playing_text = localized("Playing: %1.wem", metadata["file_id"])
            self.audio_player.play_wem(wem_bytes, cache_key)

            self.playbackStateUpdate.emit(True, False, True)
            self.statusUpdate.emit(localized("Playing %1.wem", metadata["file_id"]))

        except Exception as e:
            self.errorOccurred.emit(localized("Playback Error"), str(e))

    def _play_wem_from_bnk(self, metadata):
        try:
            if "bnk_bytes" not in metadata and "streaming_wem" not in metadata:
                self.statusUpdate.emit(localized("Extracting BNK from PCK..."))
            wem_bytes, read_path = self._embedded_wem_bytes(metadata)
            if "streaming_wem" in metadata and "streaming_pck_path" in metadata:
                wem_id = metadata["streaming_wem"]["id"]
                cache_key = self.playback_cache.get_cache_key(read_path, wem_id, "wem_streaming")
            else:
                wem_id = metadata.get("wem_id") or metadata.get("file_id")
                cache_key = self.playback_cache.get_cache_key(read_path, f"{metadata['bnk_id']}_{wem_id}", "wem_bnk")

            self._playing_text = localized("Playing: %1.wem (from BNK %2)", wem_id, metadata.get("bnk_id", ""))
            self.audio_player.play_wem(wem_bytes, cache_key)
            self.playbackStateUpdate.emit(True, False, True)
            self.statusUpdate.emit(localized("Playing %1.wem from BNK", wem_id))

        except Exception as e:
            self.errorOccurred.emit(localized("Playback Error"), str(e))

    @pyqtSlot()
    def play(self):
        self.audio_player.play()

    @pyqtSlot()
    def pause(self):
        self.audio_player.pause()

    @pyqtSlot()
    def stop(self):
        self.audio_player.stop()
        self.progressUpdate.emit(0.0, "00:00 / 00:00")
        self.statusUpdate.emit(localized("Stopped"))

    @pyqtSlot(str)
    def playUrl(self, url):
        try:
            self._playing_text = localized("Playing: %1", Path(url).name)
            self.audio_player.play_url(url)
        except Exception as e:
            self.errorOccurred.emit(localized("Preview Error"), str(e))

    @pyqtProperty(int, notify=volumeChanged)
    def volume(self):
        return self.audio_player.volume

    @pyqtSlot(int)
    def setVolume(self, value):
        self.audio_player.set_volume(value)
        self.volumeChanged.emit()

    @pyqtSlot(float)
    def seekTo(self, position):
        if self._playback_duration > 0:
            self.audio_player.set_position(int(position * self._playback_duration))

    def _on_playback_state_changed(self, state: str):
        state_names = {
            "playing": localized("playing"),
            "paused": localized("paused"),
            "stopped": localized("stopped"),
        }
        self.statusUpdate.emit(localized("Playback: %1", state_names.get(state, state)))
        has_audio = self.audio_player.current_file is not None
        if state == "playing":
            self.nowPlayingUpdate.emit(self._playing_text)
            self.playbackStateUpdate.emit(True, False, True)
        elif state == "paused":
            self.playbackStateUpdate.emit(False, True, True)
        elif state == "stopped":
            self.nowPlayingUpdate.emit(localized("Not playing"))
            self.playbackStateUpdate.emit(False, False, has_audio)

    def _on_position_changed(self, position):
        if self._playback_duration > 0:
            norm = position / self._playback_duration
            time_str = f"{self._format_time(position)} / {self._format_time(self._playback_duration)}"
            self.progressUpdate.emit(norm, time_str)

    def _on_duration_changed(self, duration):
        self._playback_duration = duration

    def _on_playback_error(self, error):
        self.errorOccurred.emit(localized("Playback Error"), error)

    @pyqtSlot(bool)
    def setMergeWem(self, enabled):
        if self.merge_wem_enabled != enabled:
            self.merge_wem_enabled = enabled
            self._invalidate_caches()

            if self.current_language_folder:
                folder_path = self.language_folders[self.current_language_folder]["path"]
                self._load_pck_files(folder_path)
                self.statusUpdate.emit(localized("Merge mode enabled") if enabled else localized("Merge mode disabled"))

    @pyqtSlot(bool)
    def setHideUselessPck(self, enabled):
        if self.hide_useless_pck_enabled != enabled:
            self.hide_useless_pck_enabled = enabled
            self._invalidate_caches()

            if self.current_language_folder:
                folder_path = self.language_folders[self.current_language_folder]["path"]
                self._load_pck_files(folder_path)
                self.statusUpdate.emit(localized("Hide useless PCK enabled") if enabled else localized("Hide useless PCK disabled"))

    @pyqtSlot(bool)
    def setHideEmptyBnk(self, enabled):
        if self.hide_empty_bnk_enabled != enabled:
            self.hide_empty_bnk_enabled = enabled
            self.hideEmptyBnkChanged.emit(enabled)
            self._invalidate_caches()

            if self.current_language_folder:
                folder_path = self.language_folders[self.current_language_folder]["path"]
                self._load_pck_files(folder_path)
                self.statusUpdate.emit(localized("Hide empty BNK enabled") if enabled else localized("Hide empty BNK disabled"))

            try:
                save_setting("hide_empty_bnk", enabled)
            except OSError as e:
                logger.error(f"Error saving hide_empty_bnk setting: {e}")

    @pyqtSlot(bool)
    def setNormalizeAudio(self, enabled):
        self.normalize_audio_enabled = enabled
        self.normalizeAudioChanged.emit(enabled)
        try:
            save_setting("normalize_audio", enabled)
        except OSError as e:
            logger.error(f"Error saving normalize setting: {e}")

    @pyqtSlot(int)
    def setNormalizeTargetLufs(self, lufs):
        self.normalize_target_lufs = lufs
        self.normalizeTargetLufsChanged.emit(lufs)
        try:
            save_setting("normalize_target_lufs", lufs)
        except OSError as e:
            logger.error(f"Error saving normalize_target_lufs setting: {e}")

    @pyqtSlot(str, str, str)
    def setChangeLoopPointMode(self, pck_key: str, replacement_key: str, mode):
        if self._refuse_if_writing():
            return
        replacements = self.draft.get_all_replacements()
        file_changes = replacements.get(pck_key, {})
        replacement = file_changes.get(replacement_key)
        if not replacement:
            return

        handler = self._active_browser_handler
        if not handler.is_loop_entry_applicable(replacement_key, replacement):
            return

        normalized = handler.normalize_loop_mode(mode)
        current_mode = handler.normalize_loop_mode(replacement.get("loop_point_mode", "auto"))
        if current_mode == normalized:
            return

        update_fields = {"loop_point_mode": normalized}
        if normalized == "manual":
            current_manual_ms = handler.normalize_loop_manual_ms(
                replacement.get("loop_point_manual_ms", 0)
            )
            if current_manual_ms <= 0:
                suggested_ms = handler.normalize_loop_manual_ms(handler.suggested_manual_ms(replacement))
                if suggested_ms > 0:
                    update_fields["loop_point_manual_ms"] = suggested_ms

        if self.draft.update_replacement_fields(
            pck_key,
            replacement_key,
            **update_fields,
        ):
            self.statusUpdate.emit(
                localized("Loop point mode updated for %1 (%2).", pck_key, replacement_key)
            )

    @staticmethod
    def _parse_duration_to_ms(duration_text: str):
        # Accept "mm:ss.SSSSSS", "mm:ss", or plain milliseconds; return ms to the microsecond or None.
        text = (duration_text or "").strip()
        if not text:
            return None
        if ":" not in text:
            try:
                return round(float(text) * 1000) / 1000
            except (ValueError, OverflowError):
                return None
        minutes_part, _, seconds_part = text.partition(":")
        seconds_str, _, fraction_str = seconds_part.partition(".")
        try:
            minutes = int(minutes_part)
            seconds = int(seconds_str)
            micros = int((fraction_str + "000000")[:6]) if fraction_str else 0
        except ValueError:
            return None
        return (minutes * 60 + seconds) * 1000 + micros / 1000

    @pyqtSlot(str, str, str)
    def setChangeLoopPointManualMs(self, pck_key: str, replacement_key: str, duration_text):
        if self._refuse_if_writing():
            return
        replacements = self.draft.get_all_replacements()
        file_changes = replacements.get(pck_key, {})
        replacement = file_changes.get(replacement_key)
        if not replacement:
            return

        handler = self._active_browser_handler
        if not handler.is_loop_entry_applicable(replacement_key, replacement):
            return

        parsed_ms = self._parse_duration_to_ms(duration_text)
        if parsed_ms is None:
            self.statusUpdate.emit(
                localized("Invalid loop duration format. Use mm:ss.SSS.")
            )
            return

        normalized = handler.normalize_loop_manual_ms(parsed_ms)
        current = handler.normalize_loop_manual_ms(replacement.get("loop_point_manual_ms", 0))
        if current == normalized:
            return

        if self.draft.update_replacement_fields(
            pck_key,
            replacement_key,
            loop_point_manual_ms=normalized,
        ):
            self.statusUpdate.emit(
                localized("Loop point manual duration updated for %1 (%2).", pck_key, replacement_key)
            )

    @pyqtSlot(str, str, bool)
    def setChangeVolumeEnabled(self, pck_key, replacement_key, enabled):
        if self._refuse_if_writing():
            return
        replacements = self.draft.get_all_replacements()
        file_changes = replacements.get(pck_key, {})
        replacement = file_changes.get(replacement_key)
        if not replacement:
            return
        current = bool(replacement.get("volume_enabled", True))
        if current == enabled:
            return
        self.draft.update_replacement_fields(
            pck_key, replacement_key, volume_enabled=enabled,
        )

    @pyqtSlot(str, str, str)
    def setChangeVolumeDb(self, pck_key: str, replacement_key: str, volume_text):
        if self._refuse_if_writing():
            return
        replacements = self.draft.get_all_replacements()
        file_changes = replacements.get(pck_key, {})
        replacement = file_changes.get(replacement_key)
        if not replacement:
            return

        handler = self._active_browser_handler
        if not handler.is_loop_entry_applicable(replacement_key, replacement):
            return

        try:
            parsed = float(volume_text)
        except (ValueError, TypeError):
            return

        normalized = handler.normalize_volume_db(parsed)
        current = handler.normalize_volume_db(replacement.get("volume_db", 0.0))
        if current == normalized:
            return

        if self.draft.update_replacement_fields(
            pck_key,
            replacement_key,
            volume_db=normalized,
        ):
            self.statusUpdate.emit(
                localized("Volume updated to %3 dB for %1 (%2).", pck_key, replacement_key, normalized)
            )

    @pyqtSlot(str)
    def search(self, query):
        query = query.strip()
        if not query:
            return

        if not self.index_ready:
            self.statusUpdate.emit(localized("Index still building... Please wait"))
            return

        matches = []

        def _make_match(file_id, name, tags, location):
            return {
                "fileId": str(file_id),
                "name": name,
                "tags": tags,
                "type": location["type"],
                "pckPath": location["pck_path"],
                "bnkId": str(location.get("bnk_id", "")),
            }

        if query.isdecimal():
            file_id = int(query)
            if file_id in self.file_id_index:
                for location in self.file_id_index[file_id]:
                    matches.append(_make_match(file_id, localized("File %1", file_id), "", location))

        if not matches:
            tag_results = self.sound_tags.search_by_tag(query)
            name_results = self.sound_tags.search_by_name(query)
            all_results = dict(tag_results)
            all_results.update(name_results)

            for info in all_results.values():
                for file_id in info.get("file_ids", []):
                    if file_id in self.file_id_index:
                        tag_str = ", ".join(info.get("tags", []))
                        for location in self.file_id_index[file_id]:
                            matches.append(_make_match(
                                file_id, info.get("name", f"File {file_id}"), tag_str, location))

        if not matches:
            query_lower = query.lower()
            for file_id in self.file_id_index:
                if query_lower in str(file_id):
                    for location in self.file_id_index[file_id]:
                        matches.append(_make_match(file_id, localized("File %1", file_id), "", location))
                    if len(matches) >= 100:
                        break

        # Filter prefix covers voices too, not only Streamed_SFX_.
        streamed_prefix = self._active_game().streamed_pck_filter_prefix
        if self.merge_wem_enabled and matches:
            # Drop a streamed copy only when the same id also lives in a non-streamed pck (its bank/SoundBank/Patch).
            # A streamed-only WEM (a full track with no embedded copy) has no duplicate, so keep it findable.
            tagged = [(m, Path(m["pckPath"]).name.startswith(streamed_prefix)) for m in matches]

            non_streamed_ids = {m["fileId"] for m, streamed in tagged if not streamed}

            matches = [m for m, streamed in tagged
                       if not (streamed and m["fileId"] in non_streamed_ids)]

        if matches:
            match_count = len(matches)
            if match_count == 1:
                self.statusUpdate.emit(localized("Found 1 match for '%1'", query))
            else:
                self.statusUpdate.emit(localized("Found %1 matches for '%2'", match_count, query))
            self.searchResultsReady.emit(query, matches)
        else:
            self.statusUpdate.emit(localized("No files found matching '%1'", query))

    @pyqtSlot(str, str, str, str)
    def navigateToSearchResult(self, file_id: str, item_type, pck_path, bnk_id):
        if not pck_path:
            self.statusUpdate.emit(localized("Cannot navigate to file %1", file_id))
            return

        streamed_prefix = self._active_game().streamed_pck_prefix
        if self.merge_wem_enabled and Path(pck_path).name.startswith(streamed_prefix):
            file_id_int = int(file_id) if file_id.isdigit() else file_id
            locs = self.file_id_index.get(file_id_int, [])

            alt_loc = None
            for location in locs:
                if location.get("type") == "wem_embedded" and not Path(location["pck_path"]).name.startswith(streamed_prefix):
                    alt_loc = location
                    break
            if alt_loc:
                pck_path = alt_loc["pck_path"]
                bnk_id = str(alt_loc.get("bnk_id", ""))
                item_type = "wem_embedded"

        if f"pck:{pck_path}" not in self._item_data:
            self._item_data[f"pck:{pck_path}"] = {"type": "pck", "path": pck_path}
            self.treeItemsReady.emit([self._pck_row(pck_path)])

        needs_delay = False
        if pck_path not in self._pck_loaded:
            self.expandPckItem(pck_path)
            needs_delay = True

        if bnk_id and item_type == "wem_embedded":
            # Each language's copy of a bank holds its own WEM ids, so the index tells which copy holds this one.
            lookup_id = int(file_id) if file_id.isdigit() else file_id
            lang_id = 0
            for location in self.file_id_index.get(lookup_id, []):
                if location["pck_path"] == pck_path and str(location.get("bnk_id", "")) == bnk_id:
                    lang_id = location.get("lang_id", 0)
                    break
            load_key = f"{pck_path}:{bnk_id}:{lang_id}"
            if load_key not in self._bnk_loaded:
                self._expand_bnk_item(bnk_id, pck_path, lang_id)
                needs_delay = True

        if needs_delay:
            QTimer.singleShot(500, lambda: self._do_navigate(file_id, pck_path, bnk_id))
        else:
            self._do_navigate(file_id, pck_path, bnk_id)

    def _do_navigate(self, file_id: str, pck_path, bnk_id=""):
        self.statusUpdate.emit(localized("Navigated to file %1 in %2", file_id, Path(pck_path).name))
        self.navigateToItem.emit(file_id, pck_path, bnk_id if bnk_id else "")

    @pyqtSlot()
    def clearSearch(self):
        self.statusUpdate.emit(localized("Ready"))

    def _original_wem_bytes(self, metadata):
        # The copy the game plays, whose codec and channels a replacement takes.
        if metadata["type"] == "wem":
            wem_bytes, _ = self._streamed_wem_bytes(metadata["pck_path"], metadata["file_id"], metadata["lang_id"])
        else:
            wem_bytes, _ = self._embedded_wem_bytes(metadata)
        return wem_bytes

    def _replaced_format(self, metadata):
        try:
            return wem_format_tag_and_channels(self._original_wem_bytes(metadata)) or (None, None)
        except Exception as e:
            logger.warning(f"The format of the WEM being replaced could not be read, so the replacement keeps the app's own: {e}")
            return None, None

    @pyqtSlot(str, str, str, bool, str)
    def replaceAudio(self, item_id, item_type, pck_path, normalize=True, parent_bnk=""):
        if self._refuse_if_writing():
            return
        metadata = self._find_item_meta(item_id, item_type, pck_path, parent_bnk)
        if not metadata:
            self.errorOccurred.emit(localized("Error"), localized("Could not find item data"))
            return

        filename = FileDialogs.get_open_file(
            localized("Select Custom Audio"),
            filter_str=localized("Audio Files (%1);;All Files (*)", "*.mp3 *.wav *.wem *.flac *.ogg *.m4a"),
            remember_key="custom_audio_replace",
        )
        if not filename:
            return

        # A write can start while the file dialog is open, and the loading popup must not open over a refused start.
        if self._refuse_if_writing():
            return

        self.loadingStarted.emit(localized("Converting audio..."))
        self.statusUpdate.emit(localized("Processing your custom audio..."))

        replaced_format_tag, replaced_channels = self._replaced_format(metadata)
        worker = ReplaceAudioWorker(filename, metadata, normalize, self.draft, self._audio_root, self.normalize_target_lufs, replaced_format_tag, replaced_channels)
        worker.progress.connect(self._on_replace_progress)
        worker.finished.connect(self._on_replace_finished)
        # The worker stages the replacement into the draft, so it holds the game lock like a write.
        self._start_write("replace", worker)

    def _on_replace_progress(self, message):
        self.loadingStarted.emit(message)
        self.statusUpdate.emit(message)

    def _on_replace_finished(self, success, message):
        self.loadingFinished.emit()

        if success:
            self.statusUpdate.emit(message)
            self._emit_changes_count()
        else:
            self.statusUpdate.emit(localized("Error: Failed to stage replacement"))
            self.errorOccurred.emit(
                "",
                localized("Failed to stage replacement:\n%1", message)
            )

    @pyqtSlot(str, str, str, str)
    def exportAsWav(self, item_id, item_type, pck_path, parent_bnk=""):
        metadata = self._find_item_meta(item_id, item_type, pck_path, parent_bnk)
        if not metadata:
            return

        file_id = metadata.get("file_id", metadata.get("wem_id"))

        filename = FileDialogs.get_save_file(
            localized("Export as WAV"),
            filter_str=localized("WAV Files (%1)", "*.wav"),
            remember_key="export_wav",
            default_filename=f"{file_id}.wav",
        )
        if not filename:
            return

        try:
            self.statusUpdate.emit(localized("Exporting audio..."))

            wem_bytes = self._original_wem_bytes(metadata)

            with tempfile.TemporaryDirectory(dir=get_temp_dir()) as temp_dir:
                temp_wem = Path(temp_dir) / f"{file_id}.wem"
                temp_wem.write_bytes(wem_bytes)
                temp_wav = AudioConverter().wem_to_wav(temp_wem)
                shutil.copyfile(temp_wav, filename)

            self.statusUpdate.emit(localized("Exported to %1", Path(filename).name))

        except Exception as e:
            self.statusUpdate.emit(localized("Export failed"))
            self.errorOccurred.emit(localized("Export Error"), str(e))

    @pyqtSlot(str, str, str, str)
    def muteAudio(self, item_id, item_type, pck_path, parent_bnk=""):
        if self._refuse_if_writing():
            return
        metadata = self._find_item_meta(item_id, item_type, pck_path, parent_bnk)
        if not metadata:
            self.errorOccurred.emit(localized("Error"), localized("Could not find item data"))
            return

        try:
            pck_key = _staging_pck_key(metadata, self._audio_root)

            self.statusUpdate.emit(localized("Creating silent audio replacement..."))

            if metadata["type"] == "wem":
                file_id = metadata["file_id"]
                lang_id = metadata["lang_id"]
                bnk_id = None
            else:
                file_id = metadata["wem_id"]
                lang_id = metadata.get("lang_id", 0)
                bnk_id = metadata["bnk_id"]

            silent_wav = Path(tempfile.mktemp(suffix=".wav", dir=str(get_temp_dir())))
            sample_rate = 48000
            duration_samples = int(0.1 * sample_rate)

            with wave.open(str(silent_wav), "w") as wav_file:
                wav_file.setnchannels(2)
                wav_file.setsampwidth(2)
                wav_file.setframerate(sample_rate)

                silent_data = struct.pack("<h", 0) * (duration_samples * 2)
                wav_file.writeframes(silent_data)

            self.statusUpdate.emit(localized("Converting silent audio to WEM..."))
            converter = AudioConverter()
            replaced_format_tag, _ = self._replaced_format(metadata)
            try:
                if replaced_format_tag == PTADPCM_FORMAT_TAG:
                    wem_file = converter.wav_to_ptadpcm_wem(str(silent_wav))
                else:
                    wem_file = converter.wav_to_vorbis_wem(str(silent_wav))
            finally:
                silent_wav.unlink(missing_ok=True)

            self.draft.add_replacement(
                pck_key, file_id, str(wem_file),
                "wem" if bnk_id is None else "bnk",
                lang_id, bnk_id, loop_point_mode="disabled",
            )

            self.statusUpdate.emit(localized("Audio muted: %1 (ID: %2) - Click 'Apply Changes' to activate", pck_key, file_id))
            self._emit_changes_count()

        except Exception as e:
            self.statusUpdate.emit(localized("Error: Failed to mute audio"))
            self.errorOccurred.emit("", localized("Failed to mute audio:\n%1", e))
            logger.exception("unhandled")

    def _get_user_replacements(self, draft=None):
        # The draft is a live dict a write worker may be adding to, so each level is copied before it is walked.
        all_replacements = (draft or self.draft).get_all_replacements()
        return {pck_name: dict(files) for pck_name, files in list(all_replacements.items()) if files}

    def _refuse_missing_wem(self, replacements):
        for entries in replacements.values():
            for replacement in entries.values():
                if not Path(replacement["wem_path"]).exists():
                    self.errorOccurred.emit("", localized("A staged WEM is missing on disk: %1", replacement["wem_path"]))
                    return True
        return False

    def _emit_changes_count(self):
        replacements = self._get_user_replacements()
        count = sum(len(files) for files in replacements.values())
        self.changesCountUpdated.emit(count)

    def changes_in_game(self):
        return has_changes(load_applied_changes(self._active_database_game_id)[BROWSER])

    def _refresh_changes_in_game(self):
        self.changesInGameUpdated.emit(self.changes_in_game())

    @pyqtSlot()
    def showChanges(self):
        replacements = self._get_user_replacements()
        if not replacements and not self.changes_in_game():
            self.alertDialogRequested.emit(*alert_dialogs.no_changes_to_show())
            return

        changes = []
        info_rows = []
        applied_replacements = load_applied_changes(self._active_database_game_id)[BROWSER]["replacements"]
        for pck_key, files in replacements.items():
            for replacement_key, replacement in files.items():
                display_file_id = str(replacement_wem_id(replacement_key, replacement))

                if replacement["file_type"] == "bnk" and replacement.get("bnk_id"):
                    display_type = localized("WEM (in BNK)")
                    item_type = "wem_embedded"
                    bnk_id = str(replacement["bnk_id"])
                else:
                    display_type = "WEM"
                    item_type = "wem"
                    bnk_id = ""
                lang_id = str(replacement.get("lang_id", 0))

                tagged_name = ""
                try:
                    results = self.sound_tags.search_by_id(int(display_file_id))
                    if results:
                        sound_info = list(results.values())[0]
                        tagged_name = sound_info.get("name", "")
                except Exception:
                    pass

                wem_path = replacement.get("wem_path", "")
                source_file = Path(wem_path).name if wem_path else ""
                pck_label = Path(pck_key).as_posix().replace("/", " › ")
                if bnk_id:
                    location = localized("WEM %1 · %2 › bnk %3", display_file_id, pck_label, bnk_id)
                else:
                    location = localized("WEM %1 · %2", display_file_id, pck_label)
                applied_entry = applied_replacements.get(pck_key, {}).get(replacement_key)
                in_game = applied_entry is not None and all(applied_entry.get(field) == replacement.get(field) for field in IN_GAME_FIELDS)
                row_key = f"{pck_key}|{replacement_key}"
                change_entry = {
                    "rowKey": row_key,
                    "fileId": display_file_id,
                    "replacementKey": replacement_key,
                    "pckKey": pck_key,
                    "pckPath": self._resolve_pck_path(pck_key),
                    "fileType": display_type,
                    "itemType": item_type,
                    "bnkId": bnk_id,
                    "langId": lang_id,
                    "location": location,
                    "inGame": in_game,
                    "dateModified": replacement.get("date_modified", "Unknown"),
                    "taggedName": tagged_name,
                    "sourceFile": source_file,
                    "wemPath": wem_path,
                    "loopPointEditable": False,
                    "loopPointMode": "auto",
                    "loopPointManualMs": 0,
                    "loopPointSuggestedMs": 0,
                }

                self._active_browser_handler.enrich_change_entry(replacement_key, replacement, change_entry)
                metadata = self._original_metadata(display_file_id, item_type, change_entry["pckPath"], bnk_id, lang_id)
                info_rows.append({"row_key": row_key, "wem_path": wem_path, "metadata": metadata})

                changes.append(change_entry)

        if not changes and not applied_replacements:
            self.alertDialogRequested.emit(*alert_dialogs.no_manual_changes_to_show())
            return

        self.changesReady.emit(changes)
        self._start_change_info(info_rows)
        replacement_count = len(changes)
        if replacement_count == 1:
            self.statusUpdate.emit(localized("Showing 1 replacement"))
        else:
            self.statusUpdate.emit(localized("Showing %1 replacements", replacement_count))

    def _start_change_info(self, rows):
        if self._workers.is_running("change_info"):
            self._pending_change_info = rows
            return
        self._pending_change_info = None
        cancel_event = threading.Event()

        def work():
            for row in rows:
                if cancel_event.is_set():
                    return
                original_ms = -1.0
                if row["metadata"]:
                    try:
                        original_bytes = self._original_wem_bytes(row["metadata"])
                        original_ms = AudioBrowserHandler.wem_duration_ms(original_bytes) or -1.0
                    except Exception as e:
                        logger.warning(f"The length of the original of {row['row_key']} could not be read: {e}")
                try:
                    wem_bytes = Path(row["wem_path"]).read_bytes()
                except OSError:
                    self.changeInfoReady.emit(row["row_key"], original_ms, -1.0, "")
                    continue
                replacement_ms = AudioBrowserHandler.wem_duration_ms(wem_bytes) or -1.0
                wem_format = riff_format(io.BytesIO(wem_bytes))
                if wem_format is None:
                    self.changeInfoReady.emit(row["row_key"], original_ms, replacement_ms, "")
                    continue
                format_tag, channels, sample_rate = wem_format
                if channels == 1:
                    layout = localized("mono")
                elif channels == 2:
                    layout = localized("stereo")
                else:
                    layout = localized("%1 channels", channels)
                codec = CODEC_NAMES.get(format_tag, f"0x{format_tag:04X}")
                kilohertz = f"{sample_rate / 1000:g}"
                replacement_format = localized("%1 kHz · %2 · %3", kilohertz, layout, codec)
                self.changeInfoReady.emit(row["row_key"], original_ms, replacement_ms, replacement_format)

        self._workers.start("change_info", FunctionWorker(work, cancel_event=cancel_event), on_done=self._after_change_info)

    def _after_change_info(self):
        rows = self._pending_change_info
        if rows is not None:
            self._start_change_info(rows)

    def _audio_roots(self):
        game = self._active_game()
        if self._audio_root:
            streaming_root = Path(self._audio_root)
        else:
            streaming_root = Path(self.game_data_dir).joinpath(*game.game_audio_subpath)
        return streaming_root, Path(self.game_data_dir).joinpath(*game.persistent_audio_subpath)

    def _put_changes_in_game(self, game_id, replacements, streaming_root, persistent_root):
        summary = apply_page_changes(game_id, BROWSER, page_changes(replacements=replacements), streaming_root, persistent_root,
                                     self._show_progress)
        for pck_name in summary["skipped_missing_original"]:
            self.statusUpdate.emit(localized("Warning: %1 not found, skipping", pck_name))
        return summary

    def _show_progress(self, message, percent):
        self.statusUpdate.emit(localized("%1 %2%", message, percent))
        game_write_state().progressReported.emit(percent)

    def _report_write_failure(self, error, fallback_message):
        dialog = alert_dialogs.write_failure(error)
        if dialog:
            self.alertDialogRequested.emit(*dialog)
        else:
            self.errorOccurred.emit("", fallback_message)
        logger.exception("Game write failed")

    def _after_game_write(self):
        self._reload_language_tab_if_repointed()
        self._emit_changes_count()
        self._refresh_changes_in_game()

    @pyqtSlot()
    def applyChanges(self):
        replacements = self._get_user_replacements()
        if not self.game_data_dir:
            if replacements:
                self.errorOccurred.emit(
                    localized("No Directory"),
                    localized("Please select a game directory first."),
                )
            else:
                self.errorOccurred.emit(
                    "",
                    localized("No changes to apply."),
                )
            return

        if self._refuse_if_writing() or self._refuse_missing_wem(replacements):
            return
        draft = self.draft
        game = self._active_game()
        streaming_root, persistent_root = self._audio_roots()

        def work():
            try:
                # The draft is repaired against the current game first, so a later export carries the repair too.
                try:
                    relink_browser_draft(draft, streaming_root, game, status_callback=lambda message: self.statusUpdate.emit(message))
                except Exception:
                    logger.exception("Relink before apply failed")
                staged = copy.deepcopy(self._get_user_replacements(draft))
                change_count = sum(len(files) for files in staged.values())
                if change_count == 1:
                    self.statusUpdate.emit(localized("Applying 1 change..."))
                else:
                    self.statusUpdate.emit(localized("Applying %1 changes...", change_count))
                summary = self._put_changes_in_game(game.id, staged, streaming_root, persistent_root)
                skipped = summary["skipped_missing_original"]
                skipped_count = len(skipped)
                if skipped_count == 1:
                    message = localized("Applied with warnings: 1 PCK skipped.")
                elif skipped_count:
                    message = localized("Applied with warnings: %1 PCKs skipped.", skipped_count)
                elif change_count == 1:
                    message = localized("Successfully applied 1 change!")
                else:
                    message = localized("Successfully applied %1 changes!", change_count)
                if summary["own_changes_text"]:
                    message += " " + summary["own_changes_text"]
                    self.toastRequested.emit(message)
                self.statusUpdate.emit(message)
                if skipped:
                    self.alertDialogRequested.emit(*alert_dialogs.original_audio_missing(skipped))
            except Exception as e:
                self.statusUpdate.emit(localized("Failed to apply changes"))
                self._report_write_failure(e, localized("Failed to apply changes:\n%1", e))

        self._start_write("apply", FunctionWorker(work), on_done=self._after_game_write)

    @pyqtSlot()
    def removeChangesFromGame(self):
        if not self.game_data_dir or self._refuse_if_writing():
            return
        game_id = self._active_game().id
        streaming_root, persistent_root = self._audio_roots()

        def work():
            try:
                self._put_changes_in_game(game_id, {}, streaming_root, persistent_root)
                self.statusUpdate.emit(localized("Changes removed from the game."))
            except Exception as e:
                self.statusUpdate.emit(localized("Failed to remove changes from the game"))
                self._report_write_failure(e, localized("Failed to remove changes from the game:\n%1", e))

        self._start_write("remove", FunctionWorker(work), on_done=self._after_game_write)

    @pyqtSlot()
    def exportMod(self):
        replacements = self._get_user_replacements()
        if not replacements:
            self.errorOccurred.emit("", localized("No audio replacements found. Replace some audio files first."))
            return

        self.exportMetadataDialogReady.emit(self._imported_mod_metadata.get(self.game_id, {}))

    @pyqtSlot()
    def browseThumbnail(self):
        filename = FileDialogs.get_open_file(
            localized("Select Thumbnail Image"),
            filter_str=localized("Images (%1);;All Files (*)", "*.png *.jpg *.jpeg *.bmp"),
            remember_key="thumbnail",
        )
        if filename:
            self.thumbnailPathSelected.emit(filename)

    @pyqtSlot(str, str, str, str, str)
    def createModPackage(self, name, author, version, description, thumbnail_path):
        replacements = self._get_user_replacements()
        if not replacements:
            self.errorOccurred.emit("", localized("No audio replacements found."))
            return
        if self._refuse_if_writing() or self._refuse_missing_wem(replacements):
            return

        default_name = f"{name.replace(' ', '_')}_v{version}{app_config.MOD_FILE_EXT}"

        filename = FileDialogs.get_save_file(
            localized("Save Mod Package"),
            filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.APP_SHORT_NAME, app_config.MOD_FILE_EXT),
            remember_key="save_mod",
            default_filename=default_name,
        )
        if not filename:
            return

        if not filename.lower().endswith(app_config.MOD_FILE_EXT.lower()):
            filename += app_config.MOD_FILE_EXT

        draft = self.draft
        game_id = self.game_id
        active_game = self._active_game()
        game_data_dir = self.game_data_dir
        audio_root = self._audio_root

        def work():
            # Relink targets (Patch-aware) so the exported package carries the fix for the current game version.
            replacements = self._get_user_replacements(draft)
            if game_data_dir:
                try:
                    streaming_base = Path(audio_root) if audio_root else Path(game_data_dir).joinpath(*active_game.game_audio_subpath)
                    relink_browser_draft(draft, streaming_base, active_game)
                    replacements = self._get_user_replacements(draft)
                except Exception:
                    logger.exception("Relink before export failed")
            try:
                self.statusUpdate.emit(localized("Creating mod package..."))
                mod_pkg = ModPackageManager(game_id=game_id)

                metadata = {
                    "name": name,
                    "author": author,
                    "version": version,
                    "description": description
                }

                thumb_path = thumbnail_path if thumbnail_path and thumbnail_path.strip() else None

                mod_pkg.create_mod_package(filename, metadata, replacements, thumb_path)
                self.statusUpdate.emit(localized("Mod package created: %1", Path(filename).name))
            except Exception as e:
                self.statusUpdate.emit(localized("Failed to create mod package"))
                self.errorOccurred.emit("", localized("Failed to create mod package:\n%1", e))

        self._start_write("export", FunctionWorker(work))

    @pyqtSlot(str, str)
    def removeChange(self, pck_key, replacement_key):
        if self._refuse_if_writing():
            return
        display_id = replacement_wem_id(replacement_key)

        try:
            success = self.draft.remove_replacement(pck_key, replacement_key)

            if success:
                self._emit_changes_count()
                self.statusUpdate.emit(localized("Removed replacement for file %1", display_id))

                replacements = self.draft.get_all_replacements()
                if not replacements and not self.changes_in_game():
                    self.closeChangesDialog.emit()
                    self.statusUpdate.emit(localized("All changes have been removed"))
                else:
                    self.showChanges()
            else:
                self.statusUpdate.emit(localized("Could not find replacement for file %1", display_id))

        except Exception as e:
            self.errorOccurred.emit("", localized("Failed to remove change: %1", e))

    @pyqtSlot(str)
    def playReplacementAudio(self, wem_path):
        if not wem_path or not Path(wem_path).exists():
            self.statusUpdate.emit(localized("Replacement audio file not found: %1", wem_path))
            return

        try:
            wem_bytes = Path(wem_path).read_bytes()

            cache_key = f"replacement_{Path(wem_path).parent.name}_{Path(wem_path).name}"
            self._playing_text = localized("Playing: %1", Path(wem_path).name)
            self.audio_player.play_wem(wem_bytes, cache_key)

            self.playbackStateUpdate.emit(True, False, True)
            self.statusUpdate.emit(localized("Playing replacement audio"))

        except Exception as e:
            self.errorOccurred.emit(localized("Playback Error"), str(e))

    @pyqtSlot(str, str, str, str, str)
    def playOriginalAudio(self, file_id, item_type, pck_path, bnk_id, lang_id):
        metadata = self._original_metadata(file_id, item_type, pck_path, bnk_id, lang_id)
        if not metadata:
            return

        if metadata["type"] == "wem":
            self._play_wem_from_pck(metadata)
        elif metadata["type"] == "wem_embedded":
            self._play_wem_from_bnk(metadata)

    def _original_metadata(self, file_id, item_type, pck_path, bnk_id, lang_id):
        metadata = self._find_item_meta(file_id, item_type, pck_path, bnk_id)
        if not metadata:
            metadata = self._match_metadata.get(f"{file_id}:{pck_path}")
        if not metadata:
            metadata = self._meta_from_search_index(file_id, pck_path, bnk_id)
        if not metadata and pck_path and file_id.isdecimal():
            # The tree and the search index know only the open tab, and the index only once it is built, so any other change is read from its own pck.
            metadata = {"type": item_type, "pck_path": pck_path, "file_id": int(file_id), "wem_id": int(file_id), "lang_id": int(lang_id or 0)}
            if bnk_id:
                metadata["bnk_id"] = int(bnk_id)
        if not metadata or metadata["type"] != "wem_embedded" or not self.merge_wem_enabled:
            return metadata
        # A bank may hold only the start of a WEM a streamed pck holds whole, so with merge on the whole copy plays, as in the tree.
        streaming = self._get_streaming_streamed_wem_index().get(int(file_id))
        if not streaming:
            return metadata
        streamed_wem, streamed_pck_path = streaming
        return dict(metadata, streaming_wem=streamed_wem, streaming_pck_path=streamed_pck_path)

    @pyqtSlot(str, str, str, str)
    def navigateToChange(self, pck_key, file_id: str, item_type, bnk_id: str):
        if not self.game_data_dir:
            self.statusUpdate.emit(localized("Cannot navigate: no game directory selected"))
            return

        # Protected overrides (Patch.pck/Hotfix.pck) have only a stub in StreamingAssets, so the tree lists them under the pristine Persistent source.
        # Resolve via the index so pck_path matches the tree node.
        if self._active_game().is_protected_pck(pck_key):
            lookup_id = int(file_id) if file_id.isdigit() else file_id
            embedded = [location for location in self.file_id_index.get(lookup_id, []) if location.get("type") == "wem_embedded"]
            match = next((location for location in embedded if not bnk_id or str(location.get("bnk_id", "")) == bnk_id), None)
            target = match or (embedded[0] if embedded else None)
            if target:
                self.navigateToSearchResult(file_id, "wem_embedded", target["pck_path"], str(target.get("bnk_id", "")))
                return

        pck_path = None
        for loaded_path in self._pck_loaded:
            if Path(loaded_path).name == pck_key:
                pck_path = loaded_path
                break

        if not pck_path:
            game = self._active_game()
            if self._audio_root:
                base_path = Path(self._audio_root)
            else:
                base_path = Path(self.game_data_dir).joinpath(*game.game_audio_subpath)

            potential_path = base_path / pck_key
            if potential_path.exists():
                pck_path = str(potential_path)

            if not pck_path and base_path.exists():
                for pck_file in base_path.rglob("*.pck"):
                    if pck_file.name == pck_key:
                        pck_path = str(pck_file)
                        break

        if not pck_path:
            self.statusUpdate.emit(localized("Could not find PCK file: %1", pck_key))
            return

        pck_file = Path(pck_path)
        for tab_index, folder_name in enumerate(self._active_browser_handler.ordered_folder_keys()):
            folder = self.language_folders[folder_name]
            if pck_file.parent == folder["path"] or pck_file in folder.get("pck_files", []):
                self.languageTabSelected.emit(tab_index)
                self._load_language_tab(tab_index)
                break
        if not self.index_ready:
            self._pending_navigation = (pck_key, file_id, item_type, bnk_id)
            return
        self.navigateToSearchResult(file_id, item_type, pck_path, bnk_id)

    @pyqtSlot()
    def resetAllChanges(self):
        if self._refuse_if_writing():
            return
        draft = self.draft
        game_id = self._active_game().id
        game_data_dir = self.game_data_dir
        streaming_root, persistent_root = self._audio_roots() if game_data_dir else (None, None)
        result = {}

        def work():
            try:
                # The rebuild runs first, so a failed one leaves the draft as it was, and none runs while the Browser has nothing in the game.
                if game_data_dir and has_changes(load_applied_changes(game_id)[BROWSER]):
                    self._put_changes_in_game(game_id, {}, streaming_root, persistent_root)
                draft.clear_all_replacements()
                result["reset"] = True
                self.statusUpdate.emit(localized("All changes reset"))
            except Exception as e:
                self._report_write_failure(e, localized("Failed to reset: %1", e))

        def on_done():
            if result.get("reset"):
                self._imported_mod_metadata.pop(game_id, None)
            self._after_game_write()

        self._start_write("reset", FunctionWorker(work), on_done=on_done)

    @pyqtSlot(str, str, str)
    def tagSound(self, item_id, item_type, pck_path):
        metadata = self._find_item_meta(item_id, item_type, pck_path)
        if not metadata:
            self.errorOccurred.emit(localized("Error"), localized("Could not find item data"))
            return

        try:
            wem_bytes = self._original_wem_bytes(metadata)
            file_id = metadata["file_id"] if metadata["type"] == "wem" else metadata.get("wem_id", metadata.get("file_id"))

            existing_info = self.sound_tags.get_sound_info(wem_bytes)
            sound_hash = self.sound_tags.calculate_hash(wem_bytes)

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
            self.errorOccurred.emit("", localized("Failed to load sound info:\n%1", e))

    @pyqtSlot(str, str, str, str, str, str)
    def saveTag(self, item_id, item_type, pck_path, name, tags_text, notes):
        if not hasattr(self, "_tag_context"):
            self.errorOccurred.emit(localized("Error"), localized("No tagging context available"))
            return

        try:
            wem_bytes = self._tag_context["wem_bytes"]
            file_id = self._tag_context["file_id"]

            tags = [t.strip() for t in tags_text.split(",") if t.strip()]

            self.sound_tags.add_sound(wem_bytes, name, tags, notes, file_id)

            self.statusUpdate.emit(localized("Tagged sound: %1", name))

            tag_text = name
            if tags:
                tag_text += f" [{', '.join(tags)}]"

            self.tagUpdated.emit(item_id, item_type, pck_path, tag_text)

            del self._tag_context

        except Exception as e:
            self.errorOccurred.emit("", localized("Failed to save tag:\n%1", e))

    @pyqtSlot()
    def cancelMatchingSound(self):
        self._match_cancel.set()
        self.statusUpdate.emit(localized("Match cancelled"))

    @pyqtSlot()
    def selectRecordingFile(self):
        recording_path = FileDialogs.get_open_file(
            localized("Select Audio Recording"),
            filter_str=localized("Audio Files (%1);;All Files (*)", "*.wav *.mp3 *.m4a *.ogg *.flac"),
            remember_key="audio_recording",
        )
        if recording_path:
            QMetaObject.invokeMethod(
                self.audio_browser_match_dialog, "setSelectedFile",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", recording_path)
            )

    @pyqtSlot(str, bool)
    def startMatchingWithFile(self, recording_path, language_only=False):
        if not self.game_data_dir:
            self._onMatchError(localized("Please select a game directory first."))
            return

        if not self.index_ready:
            self._onMatchError(localized("The file index is still building. Please wait."))
            return

        if self._workers.is_running("match"):
            self._onMatchError(localized("A match is already in progress"))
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
                # Both names go in as placeholders, so each language joins them with its own word.
                if len(missing) == 2:
                    message = localized("%1 and %2 not found. Install audio tools from Settings first.", *missing)
                else:
                    message = localized("%1 not found. Install audio tools from Settings first.", missing[0])
                QMetaObject.invokeMethod(
                    self, "_onMatchError",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, message),
                )
                return

            matcher = AudioMatcher(
                ffmpeg_path=ffmpeg_path,
                vgmstream_path=vgmstream_path,
                fingerprint_database=self.fingerprint_database,
            )

            QMetaObject.invokeMethod(
                self, "_onMatchStatus", Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, localized("Analyzing recording...")),
            )

            recording_audio = constellation.decode_file(ffmpeg_path, recording_path)
            if recording_audio is None or len(recording_audio) == 0:
                QMetaObject.invokeMethod(
                    self, "_onMatchError",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, localized("Failed to process the selected audio file.")),
                )
                return

            recording_hashes = constellation.extract_hashes(recording_audio)
            recording_fp = matcher._build_fingerprint(recording_audio, constellation.SAMPLE_RATE)
            if recording_fp is None:
                QMetaObject.invokeMethod(
                    self, "_onMatchError",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, localized("Failed to process the selected audio file.")),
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
                    Q_ARG(str, localized("No audio directory loaded.")),
                )
                return

            pck_files = list(self._active_browser_handler.collect_pck_files(directory))
            total_pcks = len(pck_files)

            active_folder = self.language_folders.get(self.current_language_folder, {})
            active_lang_name = active_folder.get("friendly_name", "").lower()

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
                    hashes = constellation.extract_hashes(audio)
                    constellation_idx.add_file(wem_bytes, hashes)
                    index_stats["indexed"] += 1
                except Exception as e:
                    index_stats["skipped"] += 1
                    logger.debug(f"Failed to index a WEM for the audio match: {e}")

            if total_pcks == 1:
                scan_status = localized("Scanning 1 PCK file for sounds...")
            else:
                scan_status = localized("Scanning %1 PCK files for sounds...", total_pcks)
            QMetaObject.invokeMethod(
                self, "_onMatchStatus",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, scan_status),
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
                                and not indexer.lang_map.get(wem_info["lang_id"], "").startswith(active_lang_name)):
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

                            candidates.append({
                                "id": wem_info["id"],
                                "type": "wem",
                                "pck_path": str(pck_file),
                                "pck_name": pck_file.name,
                                "lang_id": wem_info["lang_id"],
                                "tags": tag_text,
                                "hash": hashlib.sha256(wem_bytes).hexdigest(),
                                "offset": wem_info["offset"],
                                "size": wem_info["size"],
                            })
                        except Exception:
                            pass

                    for bnk_info in indexer.index_data["bnks"]:
                        if cancel_event.is_set():
                            return
                        if (language_only and active_lang_name and bnk_info["lang_id"] != 0
                                and not indexer.lang_map.get(bnk_info["lang_id"], "").startswith(active_lang_name)):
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

                                    candidates.append({
                                        "id": wem["wem_id"],
                                        "type": "wem_embedded",
                                        "pck_path": str(pck_file),
                                        "pck_name": pck_file.name,
                                        "bnk_id": bnk_info["id"],
                                        "lang_id": bnk_info["lang_id"],
                                        "tags": tag_text,
                                        "hash": hashlib.sha256(wem_bytes).hexdigest(),
                                        "offset": bnk_info["offset"] + bnk_indexer.data_offset + wem["offset"],
                                        "size": wem["size"],
                                    })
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
                    Q_ARG(str, localized("No audio files found in the current directory.")),
                )
                return

            if index_stats["indexed"] > 0 or index_stats["skipped"] > 0:
                indexed_count = index_stats["indexed"]
                if indexed_count == 1:
                    summary = localized("Indexed 1 new sound (%1 skipped)", index_stats["skipped"])
                else:
                    summary = localized("Indexed %1 new sounds (%2 skipped)", indexed_count, index_stats["skipped"])
                logger.info(f"Audio match: {summary}")
                QMetaObject.invokeMethod(
                    self, "_onMatchStatus",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, summary),
                )

            votes_by_hash = {}
            if constellation_idx is not None and recording_hashes:
                try:
                    for wem_hash, votes, _ in constellation_idx.query(recording_hashes, top_k=2000):
                        votes_by_hash[wem_hash] = votes
                except Exception as e:
                    logger.error(f"Constellation query failed: {e}")

            voted_candidates = [info for info in candidates if info["hash"] in votes_by_hash]
            voted_candidates.sort(key=lambda info: votes_by_hash[info["hash"]], reverse=True)
            shortlist = voted_candidates[:MATCH_RESULT_COUNT] or candidates

            candidate_count = len(shortlist)
            if candidate_count == 1:
                match_status = localized("Matching against 1 sound...")
            else:
                match_status = localized("Matching against %1 sounds...", candidate_count)
            QMetaObject.invokeMethod(
                self, "_onMatchStatus",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, match_status),
            )

            def progress_callback(current, total):
                if cancel_event.is_set():
                    return
                QMetaObject.invokeMethod(
                    self, "_onMatchProgress",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(int, batch_start + current), Q_ARG(int, candidate_count),
                )

            results = []
            for batch_start in range(0, candidate_count, MATCH_BATCH_SIZE):
                batch = []
                for info in shortlist[batch_start:batch_start + MATCH_BATCH_SIZE]:
                    with open(info["pck_path"], "rb") as pck:
                        pck.seek(info["offset"])
                        batch.append((pck.read(info["size"]), info))
                matches = matcher.find_matches(
                    recording_fp, batch, top_n=MATCH_RESULT_COUNT,
                    progress_callback=progress_callback,
                    cancel_event=cancel_event,
                )
                if cancel_event.is_set():
                    return
                for similarity, info in matches:
                    # A sound that holds a fifth of the recording's peaks, lined up as in the recording, is the one.
                    votes = votes_by_hash.get(info["hash"], 0)
                    found_share = min(1, 5 * votes / max(len(recording_hashes), 1))
                    results.append((similarity + (100 - similarity) * found_share, info))
            results.sort(key=lambda result: result[0], reverse=True)

            self.fingerprint_database.save()

            match_results = []
            self._match_metadata = {}

            for score, info in results[:MATCH_RESULT_COUNT]:
                tag_text = info.get("tags", "")
                location = None
                file_id = info["id"]
                if file_id in self.file_id_index:
                    locs = self.file_id_index[file_id]
                    if locs:
                        location = locs[0]

                score_val = float(round(score, 1))
                logger.info(f"Match {file_id}: score={score_val}")

                pck_path = info.get("pck_path", location["pck_path"] if location else "")
                item_type = info.get("type", location["type"] if location else "wem")
                lang_id = info.get("lang_id", location.get("lang_id", "0") if location else "0")
                bnk_id = info.get("bnk_id", location.get("bnk_id", "") if location else "")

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
                    "name": tag_text if tag_text else localized("File %1", file_id),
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
                Q_ARG(str, localized("Matching failed: %1", e)),
            )

    @pyqtSlot(str)
    def _onMatchStatus(self, message):
        self.statusUpdate.emit(message)
        if hasattr(self, "audio_browser_match_dialog") and self.audio_browser_match_dialog:
            QMetaObject.invokeMethod(
                self.audio_browser_match_dialog, "setStatus",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", message)
            )

    @pyqtSlot(int, int)
    def _onMatchProgress(self, current, total):
        if total == 1:
            self.statusUpdate.emit(localized("Matching... %1/%2 sound", current, total))
        else:
            self.statusUpdate.emit(localized("Matching... %1/%2 sounds", current, total))
        if hasattr(self, "audio_browser_match_dialog") and self.audio_browser_match_dialog:
            QMetaObject.invokeMethod(
                self.audio_browser_match_dialog, "setProgress",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", current), Q_ARG("QVariant", total)
            )

    @pyqtSlot(object)
    def _onMatchResults(self, results):
        self.matchResultsReady.emit(results)
        count = len(results)
        if count > 0:
            if count == 1:
                status_msg = localized("Found 1 match -- best score: %1%", results[0]["score"])
            else:
                status_msg = localized("Found %1 matches -- best score: %2%", count, results[0]["score"])
            self.statusUpdate.emit(status_msg)
        else:
            status_msg = localized("No matches found")
            self.statusUpdate.emit(status_msg)

        if hasattr(self, "audio_browser_match_dialog") and self.audio_browser_match_dialog:
            QMetaObject.invokeMethod(
                self.audio_browser_match_dialog, "setMatching",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", False)
            )
            QMetaObject.invokeMethod(
                self.audio_browser_match_dialog, "setStatus",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", status_msg)
            )

            QTimer.singleShot(1000, lambda: QMetaObject.invokeMethod(
                self.audio_browser_match_dialog, "hide", Qt.ConnectionType.QueuedConnection
            ))

    @pyqtSlot(str)
    def _onMatchError(self, message):
        self.errorOccurred.emit(localized("Match Error"), message)

        if hasattr(self, "audio_browser_match_dialog") and self.audio_browser_match_dialog:
            QMetaObject.invokeMethod(
                self.audio_browser_match_dialog, "setMatching",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", False)
            )
            QMetaObject.invokeMethod(
                self.audio_browser_match_dialog, "hide", Qt.ConnectionType.QueuedConnection
            )

    @pyqtSlot()
    def importModForEditing(self):
        mod_path = FileDialogs.get_open_file(
            localized("Select %1 Mod to Import for Editing", app_config.MOD_FILE_EXT),
            filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.APP_SHORT_NAME, app_config.MOD_FILE_EXT),
            remember_key="import_mod_for_editing",
        )
        if not mod_path:
            return

        self._import_mod_for_editing(mod_path)

    def _import_mod_for_editing(self, mod_path):
        if self._refuse_if_writing():
            return
        draft = self.draft
        game_id = self.game_id
        active_game = self._active_game()
        game_data_dir = self.game_data_dir
        audio_root = self._audio_root
        result = {}

        def work():
            try:
                self.statusUpdate.emit(localized("Importing %1 mod for editing...", app_config.MOD_FILE_EXT))

                mod_pkg = ModPackageManager(game_id=game_id)
                metadata = mod_pkg.validate_mod_package(mod_path)

                # HIRC-editor mods carry track patches the Browser can't represent; refuse before touching current changes.
                if is_hirc_mod(metadata):
                    self.statusUpdate.emit("")
                    self.errorOccurred.emit(
                        localized("Wrong mod type"),
                        localized("This mod contains HIRC edits.\nImport it from the HIRC Editor instead."),
                    )
                    return

                mod_name = metadata.get("name", "Unknown")
                mod_author = metadata.get("author", "Unknown")
                mod_version = metadata.get("version", "1.0.0")
                mod_description = metadata.get("description", "")

                logger.info(f"Importing mod: {mod_name} v{mod_version} by {mod_author}")

                with zipfile.ZipFile(mod_path, "r") as zip_file:
                    temp_dir = Path(tempfile.mkdtemp(prefix="mod_import_", dir=str(get_temp_dir())))

                    try:
                        zip_file.extractall(temp_dir)

                        thumbnail_path = ""
                        thumbnail_filename = metadata.get("thumbnail", "")
                        if thumbnail_filename:
                            source_thumbnail = temp_dir / thumbnail_filename
                            if source_thumbnail.exists():
                                permanent_storage = get_config_dir() / "imported_mods"
                                permanent_storage.mkdir(parents=True, exist_ok=True)

                                permanent_thumbnail = permanent_storage / f"thumbnail_{game_id}{source_thumbnail.suffix}"

                                shutil.copyfile(source_thumbnail, permanent_thumbnail)
                                thumbnail_path = str(permanent_thumbnail)
                                logger.info(f"Saved thumbnail to: {thumbnail_path}")

                        result["imported_mod_metadata"] = {
                            "name": mod_name,
                            "author": mod_author,
                            "version": mod_version,
                            "description": mod_description,
                            "thumbnail": thumbnail_path
                        }

                        if draft.get_all_replacements():
                            logger.info("Clearing existing changes before importing new mod")
                            draft.clear_all_replacements()

                        replacement_count = 0
                        normalized_replacements = mod_pkg._normalize_metadata_replacements(metadata)
                        for pck_name, files in normalized_replacements.items():
                            for replacement_key, replacement in files.items():
                                file_id = replacement_wem_id(replacement_key, replacement)
                                wem_file = replacement.get("wem_file", "")
                                if not wem_file:
                                    continue

                                wem_path = temp_dir / wem_file
                                if not wem_path.exists():
                                    logger.warning(f"WEM file not found: {wem_file}")
                                    continue

                                draft_wem = draft.new_wem_path(wem_path.stem)
                                shutil.copyfile(wem_path, draft_wem)

                                file_type = replacement.get("file_type", "wem")
                                lang_id = replacement.get("lang_id", 0)
                                bnk_id = replacement.get("bnk_id")
                                loop_point_mode = replacement.get("loop_point_mode", "disabled")
                                loop_point_manual_ms = replacement.get("loop_point_manual_ms", 0)
                                volume_enabled = replacement.get("volume_enabled", False)
                                volume_db = replacement.get("volume_db", 0.0)
                                draft.add_replacement(
                                    pck_name,
                                    int(file_id),
                                    str(draft_wem),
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
                            if game_data_dir:
                                game = active_game
                                game_audio_dir = (
                                    Path(audio_root)
                                    if audio_root
                                    else Path(game_data_dir).joinpath(*game.game_audio_subpath)
                                )
                                relink_browser_draft(
                                    draft, game_audio_dir, game,
                                    status_callback=lambda message: self.statusUpdate.emit(message),
                                )
                        except Exception:
                            logger.exception("Mod target relink failed")

                        if replacement_count == 1:
                            self.statusUpdate.emit(localized("Imported '%1' - 1 replacement loaded. You can now view, edit, or add more replacements.", mod_name))
                        else:
                            self.statusUpdate.emit(localized("Imported '%1' - %2 replacements loaded. You can now view, edit, or add more replacements.", mod_name, replacement_count))

                        self.successDialogRequested.emit(
                            localized("Mod Imported for Editing"),
                            localized("Successfully imported:\n\n"
                            "Name: %1\n"
                            "Author: %2\n"
                            "Version: %3\n"
                            "Replacements: %4\n\n"
                            "The replacements are now loaded in your session.\n"
                            "You can view them in 'Show Changes', add more replacements, "
                            "or export as a new mod package.", mod_name, mod_author, mod_version, replacement_count),
                            "mod-imported"
                        )

                    except Exception:
                        if temp_dir.exists():
                            shutil.rmtree(temp_dir, ignore_errors=True)
                        raise

            except Exception as e:
                self.statusUpdate.emit(localized("Failed to import %1", app_config.MOD_FILE_EXT))
                self.errorOccurred.emit(
                    "",
                    localized("Failed to import %1 mod for editing:\n\n%2", app_config.MOD_FILE_EXT, e)
                )
                logger.exception("unhandled")

        def on_done():
            if "imported_mod_metadata" in result:
                self._imported_mod_metadata[game_id] = result["imported_mod_metadata"]
            self._emit_changes_count()

        self._start_write("import", FunctionWorker(work), on_done=on_done)

    def _get_patch_pck_wems_by_bnk(self):
        # Cached per game_root: {(patch_path, bnk_id): {wem_id: (override_name, lang_id)}} from Persistent overrides.
        # Keyed by path too so the same bnk_id in each language's Patch.pck stays separate (VO differs per language).
        if not self.game_data_dir:
            return {}
        cache_key = str(self.game_data_dir)
        if self._patch_pck_cache_key == cache_key and self._patch_pck_wems_by_bnk is not None:
            return self._patch_pck_wems_by_bnk
        result = {}
        try:
            persistent_root = Path(self.game_data_dir).joinpath(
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
                for bnk in patch_idx.get("bnks", []):
                    try:
                        with open(read_path, "rb") as f:
                            f.seek(bnk["offset"])
                            patch_bnk_bytes = f.read(bnk["size"])
                        patch_bnk_indexer = BNKIndexer(patch_bnk_bytes)
                        patch_bnk_indexer.parse_didx()
                    except Exception:
                        continue
                    bnk_map = result.setdefault((patch_path, bnk["id"]), {})
                    for wem in patch_bnk_indexer.wem_list:
                        bnk_map.setdefault(
                            wem["wem_id"], (override_name, bnk["lang_id"])
                        )
        except Exception as e:
            logger.error(f"Patch.pck bank scan failed: {e}")
        self._patch_pck_cache_key = cache_key
        self._patch_pck_wems_by_bnk = result
        return result

    def _get_orphan_patch_bnks(self):
        # {(path, bnk_id): {...}} for Patch/Hotfix banks no SoundBank pck of their folder holds, each under the first override of the folder, whose copy the game loads.
        # "path" is the live override under Persistent (its folder scopes it to a tab); reads redirect to the pristine backup.
        if not self.game_data_dir:
            return {}
        cache_key = str(self.game_data_dir)
        if self._orphan_bnks_cache_key == cache_key and self._orphan_patch_bnks is not None:
            return self._orphan_patch_bnks
        result = {}
        try:
            game = self._active_game()
            streaming_root = Path(self.game_data_dir).joinpath(*game.game_audio_subpath)
            persistent_root = Path(self.game_data_dir).joinpath(*game.persistent_audio_subpath)
            counterpart_ids_by_folder = soundbank_bnk_ids_by_folder(streaming_root, game)
            listed_folder_bnks = set()
            for patch_path, override_name in find_patch_pck_sources(persistent_root, game):
                read_path = self._pristine_read_path(patch_path)
                try:
                    bnks = PCKIndexer(read_path).build_index().get("bnks", [])
                except Exception:
                    continue
                override_folder = Path(patch_path).parent.relative_to(persistent_root).as_posix()
                counterpart_ids = counterpart_ids_by_folder.get(override_folder, set())
                for bnk in bnks:
                    folder_bnk_key = (override_folder, bnk["id"])
                    if bnk["id"] in counterpart_ids or folder_bnk_key in listed_folder_bnks:
                        continue
                    listed_folder_bnks.add(folder_bnk_key)
                    result[(patch_path, bnk["id"])] = {"path": patch_path, "bnk_id": bnk["id"], "lang_id": bnk.get("lang_id", 0), "override": override_name}
        except Exception as e:
            logger.error(f"Orphan Patch.pck scan failed: {e}")
        self._orphan_bnks_cache_key = cache_key
        self._orphan_patch_bnks = result
        return result

    def _get_override_only_streamed(self):
        # {live override path: {wem_id: index entry}} for the streamed WEMs and voice lines a Patch/Hotfix pck holds and no pck of its folder in StreamingAssets does.
        # They are listed under the first override of the folder that holds them, as its orphan banks are, and an apply hosts them in a pck of that folder.
        if not self.game_data_dir:
            return {}
        cache_key = str(self.game_data_dir)
        if self._override_only_streamed_key == cache_key and self._override_only_streamed is not None:
            return self._override_only_streamed
        result = {}
        try:
            game = self._active_game()
            streaming_root = Path(self.game_data_dir).joinpath(*game.game_audio_subpath)
            persistent_root = Path(self.game_data_dir).joinpath(*game.persistent_audio_subpath)
            overrides = find_patch_pck_sources(persistent_root, game)
            folders = {Path(patch_path).parent.relative_to(persistent_root) for patch_path, _ in overrides}
            streaming_ids_by_folder = {}
            for folder in folders:
                streaming_ids = set()
                for pck_file in (streaming_root / folder).glob("*.pck"):
                    if game.is_protected_pck(pck_file.name):
                        continue
                    try:
                        index = PCKIndexer(str(pck_file)).build_index()
                    except Exception as e:
                        logger.warning(f"Could not index {pck_file.name}: {e}")
                        continue
                    streaming_ids |= {entry["id"] for entry in index.get("sounds", []) + index.get("externals", [])}
                streaming_ids_by_folder[folder] = streaming_ids
            listed_ids_by_folder = {}
            for patch_path, _override_name in overrides:
                folder = Path(patch_path).parent.relative_to(persistent_root)
                try:
                    index = PCKIndexer(self._pristine_read_path(patch_path)).build_index()
                except Exception as e:
                    logger.warning(f"Could not index {Path(patch_path).name}: {e}")
                    continue
                # The game streams a WEM from the first override of the folder that holds it, so only that one lists it.
                listed_ids = listed_ids_by_folder.setdefault(folder, set())
                only_here = {}
                for entry in index.get("sounds", []) + index.get("externals", []):
                    if entry["id"] not in streaming_ids_by_folder[folder] and entry["id"] not in listed_ids:
                        only_here[entry["id"]] = entry
                listed_ids.update(only_here)
                if only_here:
                    result[patch_path] = only_here
        except Exception as e:
            logger.error(f"Scan of the WEMs only the overrides stream failed: {e}")
        self._override_only_streamed_key = cache_key
        self._override_only_streamed = result
        return result

    def _get_override_copies(self):
        # {StreamingAssets folder: ({wem_id: (live path, entry)}, {bnk_id: (live path, entry)})} of every Patch/Hotfix pck, by the folder it overrides.
        # The game plays their copy of what StreamingAssets holds too, so the Browser shows and plays that one, read through _pristine_read_path when it reads.
        if not self.game_data_dir:
            return {}
        cache_key = str(self.game_data_dir)
        if self._override_copies_key == cache_key and self._override_copies is not None:
            return self._override_copies
        result = {}
        try:
            game = self._active_game()
            persistent_root = Path(self.game_data_dir).joinpath(*game.persistent_audio_subpath)
            for patch_path, _override_name in sorted(find_patch_pck_sources(persistent_root, game)):
                read_path = self._pristine_read_path(patch_path)
                try:
                    index = PCKIndexer(read_path).build_index()
                except Exception as e:
                    logger.warning(f"Could not index {Path(read_path).name}: {e}")
                    continue
                folder = _mirrored_folder(patch_path)
                if folder not in result:
                    result[folder] = ({}, {})
                streamed, bnks = result[folder]
                # An Apply removes the backups it no longer needs, so the live path is kept and the copy to read is found when reading.
                for entry in index.get("sounds", []) + index.get("externals", []):
                    if entry["id"] not in streamed:
                        streamed[entry["id"]] = (patch_path, entry)
                for entry in index.get("bnks", []):
                    if entry["id"] not in bnks:
                        bnks[entry["id"]] = (patch_path, entry)
        except Exception as e:
            logger.error(f"Scan of the overrides' copies failed: {e}")
        self._override_copies_key = cache_key
        self._override_copies = result
        return result

    def _override_bnk_copy(self, pck_path, bnk_id):
        # (read path, bytes) of the override's copy of a bank the pck's folder holds, or None.
        folder = _mirrored_folder(pck_path)
        _, bnks = self._get_override_copies().get(folder, ({}, {}))
        bnk_copy = bnks.get(int(bnk_id))
        if bnk_copy is None:
            return None
        live_path, entry = bnk_copy
        read_path = self._pristine_read_path(live_path)
        with open(read_path, "rb") as handle:
            handle.seek(entry["offset"])
            bnk_bytes = handle.read(entry["size"])
        return read_path, bnk_bytes

    def _streamed_wem_bytes(self, pck_path, file_id, lang_id, indexer=None):
        # A streamed WEM as the game plays it, the copy of the override of its folder when that has one, and the file it was read from.
        # A caller listing a whole pck passes its indexer, so the pck is indexed once.
        folder = _mirrored_folder(pck_path)
        streamed, _ = self._get_override_copies().get(folder, ({}, {}))
        override_copy = streamed.get(int(file_id))
        if override_copy is not None:
            live_path, entry = override_copy
            read_path = self._pristine_read_path(live_path)
            with open(read_path, "rb") as handle:
                handle.seek(entry["offset"])
                wem_bytes = handle.read(entry["size"])
            return wem_bytes, read_path
        read_path = self._pristine_read_path(pck_path)
        if indexer is None:
            indexer = PCKIndexer(read_path)
            indexer.build_index()
        wem_bytes = indexer.extract_single_file(file_id, "wem", lang_id)
        return wem_bytes, read_path

    def _embedded_wem_bytes(self, metadata):
        # An embedded WEM as the game plays it, its paired streamed copy or else the override's copy of the bank when that holds it, and the file it was read from.
        # The playback cache keys a decoded copy by that file's name, so switching to the game's copy decodes it anew.
        if "streaming_wem" in metadata and "streaming_pck_path" in metadata:
            streamed_wem = metadata["streaming_wem"]
            read_path = self._pristine_read_path(metadata["streaming_pck_path"])
            indexer = PCKIndexer(read_path)
            indexer.build_index()
            wem_bytes = indexer.extract_single_file(streamed_wem["id"], "wem", streamed_wem["lang_id"])
            return wem_bytes, read_path
        wem_id = metadata.get("wem_id") or metadata.get("file_id")
        bnk_copy = self._override_bnk_copy(metadata["pck_path"], metadata["bnk_id"])
        if bnk_copy is not None:
            read_path, override_bnk_bytes = bnk_copy
            bnk_indexer = BNKIndexer(override_bnk_bytes)
            bnk_indexer.parse_didx()
            if wem_id in bnk_indexer.get_wem_ids():
                wem_bytes = bnk_indexer.extract_wem(wem_id)
                return wem_bytes, read_path
        bnk_bytes = metadata.get("bnk_bytes")
        if bnk_bytes is None:
            indexer = PCKIndexer(self._pristine_read_path(metadata["pck_path"]))
            indexer.build_index()
            bnk_bytes = indexer.extract_single_file(metadata["bnk_id"], "bnk", metadata.get("lang_id", 0))
        bnk_indexer = BNKIndexer(bnk_bytes)
        bnk_indexer.parse_didx()
        wem_bytes = bnk_indexer.extract_wem(wem_id)
        return wem_bytes, metadata["pck_path"]

    def _get_streaming_streamed_wem_index(self):
        # Cached {wem_id: (sw, pck_path)} of every streamed WEM available for merge pairing.
        # Covers StreamingAssets Streamed_*.pck plus the Patch/Hotfix sounds tables.
        if not self.game_data_dir:
            return {}
        cache_key = str(self.game_data_dir)
        if self._streaming_streamed_index_key == cache_key and self._streaming_streamed_wem_index is not None:
            return self._streaming_streamed_wem_index
        result = {}
        try:
            game = self._active_game()
            # The full streamed copy of new patch content lives only inside Patch.pck, and the game plays its copy of what StreamingAssets streams too.
            # So the overrides come first, and a Patch bank prefetch pairs with the full WEM, not the ~0.5s prefetch.
            persistent_root = Path(self.game_data_dir).joinpath(*game.persistent_audio_subpath)
            for patch_path, _override_name in sorted(find_patch_pck_sources(persistent_root, game)):
                read_path = self._pristine_read_path(patch_path)
                try:
                    index = PCKIndexer(read_path).build_index()
                except Exception:
                    continue
                # The live path is kept, since an Apply may remove the backup the reader then finds through _pristine_read_path.
                for streamed_wem in index.get("sounds", []) + index.get("externals", []):
                    result.setdefault(streamed_wem["id"], (streamed_wem, patch_path))
            streaming_root = Path(self.game_data_dir).joinpath(*game.game_audio_subpath)
            for pck_file in streaming_root.rglob(f"{game.streamed_pck_filter_prefix}*.pck"):
                try:
                    index = PCKIndexer(str(pck_file)).build_index()
                except Exception:
                    continue
                for streamed_wem in index.get("sounds", []) + index.get("externals", []):
                    result.setdefault(streamed_wem["id"], (streamed_wem, str(pck_file)))
        except Exception as e:
            logger.error(f"Streamed WEM index scan failed: {e}")
        self._streaming_streamed_index_key = cache_key
        self._streaming_streamed_wem_index = result
        return result

    def _merge_patch_entries_into_index(self, index_dict, tab_directory):
        # Surface a tab's own Patch.pck WEMs in its search index, mapped to a SoundBank in the same folder.
        # Persistent mirrors StreamingAssets, so a Patch.pck merges only into the tab whose folder it shares.
        patch_map = self._get_patch_pck_wems_by_bnk()
        override_only_streamed = self._get_override_only_streamed()
        if not patch_map and not override_only_streamed:
            logger.warning("No Patch.pck banks or streamed WEMs found, so the Patch.pck sounds are not searchable")
            return
        game = self._active_game()
        # Normalised streaming/persistent audio roots; a folder is identified by its subpath under whichever root holds it.
        norm_roots = []
        if getattr(self, "_audio_root", None):
            norm_roots.append(os.path.normcase(os.path.abspath(str(self._audio_root))))
        for subpath in (game.game_audio_subpath, game.persistent_audio_subpath):
            norm_roots.append(os.path.normcase(os.path.abspath(str(Path(self.game_data_dir).joinpath(*subpath)))))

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
        for file_id, locs in index_dict.items():
            for location in locs:
                if location.get("type") == "bnk" and file_id in patch_bnk_ids:
                    bnk_to_streaming_pck.setdefault(file_id, location["pck_path"])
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
            # Counterpart-present banks map to their SoundBank; orphans map to the Patch source so search reaches them.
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
        # The streamed WEMs and voice lines only an override holds are found under it, where the tree lists them.
        for patch_path, override_wems in override_only_streamed.items():
            if folder_key(Path(patch_path).parent) != tab_folder:
                continue
            for wem_id, entry in override_wems.items():
                locs = index_dict.setdefault(wem_id, [])
                if not any(location.get("pck_path") == patch_path for location in locs):
                    locs.append({"pck_path": patch_path, "type": "wem", "lang_id": entry["lang_id"]})
        logger.info(f"Merged '{tab_folder}' Patch.pck into search: {len(patch_map)} bank(s), {len(orphan_bnks)} orphan(s) scanned")

    def cancel_indexing(self):
        # Public stop for the file-index build (called on game switch / directory change).
        self._index_cancel.set()

    def _build_file_index(self, pck_files):
        self._index_cancel.set()

        self.file_id_index = {}
        self.index_ready = False
        pck_paths = [str(pck) for pck in pck_files]
        # The build carries its tab's key, since a result already queued can arrive after a switch to another tab.
        tab_key = str(self._current_tree_key or self._current_directory)

        self._index_cancel = threading.Event()
        cancel = self._index_cancel
        # Snapshot the tab's folder now so a mid-build tab switch can't scope the merge to the wrong folder.
        tab_directory = self._current_directory

        # A new key per rebuild keeps a superseding index from being refused.
        # The prior run sees its cancel event set above and exits.
        self._index_seq += 1
        index_seq = self._index_seq
        self._latest_index_seq_by_tab_key[tab_key] = index_seq
        worker = FunctionWorker(
            lambda: self._build_index_threaded(pck_paths, cancel, tab_directory, tab_key, index_seq),
            cancel_event=cancel,
        )
        self._workers.start(f"index:{index_seq}", worker)

    def _build_index_threaded(self, pck_paths, cancel_event, tab_directory, tab_key, index_seq):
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

                for bnk_info in indexer.index_data["bnks"]:
                    if cancel_event.is_set():
                        return

                    bnk_id = bnk_info["id"]
                    temp_index.setdefault(bnk_id, []).append({
                        "pck_path": pck_path, "type": "bnk", "lang_id": bnk_info["lang_id"]
                    })

                    try:
                        bnk_bytes = indexer.extract_single_file(bnk_id, "bnk", bnk_info["lang_id"])
                        bnk_indexer = BNKIndexer(bnk_bytes)
                        bnk_indexer.parse_didx()
                        for wem in bnk_indexer.wem_list:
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
                logger.error(f"Patch.pck index merge failed: {e}")

        if cancel_event.is_set():
            return

        QMetaObject.invokeMethod(
            self, "_finalizeIndex",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG(object, temp_index), Q_ARG(str, tab_key), Q_ARG(int, index_seq),
        )

    @pyqtSlot(int, int)
    def _updateIndexProgress(self, current, total):
        if total == 1:
            self.statusUpdate.emit(localized("Indexing... %1/%2 PCK file", current, total))
        else:
            self.statusUpdate.emit(localized("Indexing... %1/%2 PCK files", current, total))

    @pyqtSlot(object, str, int)
    def _finalizeIndex(self, index_data, tab_key, index_seq):
        # A result already queued can arrive after a newer build of its tab or a switch to another, so it counts only as its tab's latest.
        # And it becomes the index in use only while its tab is the one open.
        if index_seq != self._latest_index_seq_by_tab_key.get(tab_key):
            return
        self._index_cache[tab_key] = index_data
        if tab_key != str(self._current_tree_key or self._current_directory):
            return
        self.file_id_index = index_data
        self.index_ready = True
        file_id_count = len(self.file_id_index)
        if file_id_count == 1:
            self.statusUpdate.emit(localized("Index ready - 1 unique file ID"))
        else:
            self.statusUpdate.emit(localized("Index ready - %1 unique file IDs", file_id_count))
        if self._pending_navigation:
            navigation, self._pending_navigation = self._pending_navigation, None
            self.navigateToChange(*navigation)

    def _resolve_pck_path(self, pck_key):
        for data in self._item_data.values():
            p = data.get("pck_path", "")
            if p and Path(p).match(pck_key):
                return p

        for loaded_path in self._pck_loaded:
            if Path(loaded_path).match(pck_key):
                return loaded_path

        if self.game_data_dir:
            game = self._active_game()
            if self._audio_root:
                base_path = Path(self._audio_root)
            else:
                base_path = Path(self.game_data_dir).joinpath(*game.game_audio_subpath)
            candidate = base_path / Path(pck_key)
            if candidate.exists():
                return str(candidate)

            direct_candidate = base_path / Path(pck_key).name
            if direct_candidate.exists():
                return str(direct_candidate)

            if base_path.exists():
                target_name = Path(pck_key).name
                target_rel = str(Path(pck_key)).replace("\\", "/")
                for pck_file in base_path.rglob("*.pck"):
                    relative_path = str(pck_file.relative_to(base_path)).replace("\\", "/")
                    if pck_file.name == target_name or relative_path == target_rel:
                        return str(pck_file)

        return ""

    def _find_item_meta(self, item_id, item_type, pck_path, parent_bnk=""):
        for key, data in self._item_data.items():
            if data.get("type") == "wem" and str(data.get("file_id")) == item_id and not parent_bnk:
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

    def _meta_from_search_index(self, file_id, pck_path, bnk_id=""):
        # A search result or a change in a pck the tree never expanded has no meta, but the index knows where its file is.
        if not file_id.isdecimal():
            return None
        for location in self.file_id_index.get(int(file_id), []):
            if location["pck_path"] != pck_path:
                continue
            if bnk_id and str(location.get("bnk_id", "")) != bnk_id:
                continue
            metadata = dict(location)
            metadata["file_id"] = int(file_id)
            metadata["wem_id"] = int(file_id)
            return metadata
        return None

    def _lookup_sound_info(self, wem_bytes, file_id=None):
        try:
            info = self.sound_tags.get_sound_info(wem_bytes)
            if info:
                return info
        except Exception:
            pass

        if file_id is None:
            return None

        try:
            by_id = self.sound_tags.search_by_id(file_id)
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
            if wem_bytes[:4] != b"RIFF":
                return ""

            position = 12
            fmt_tag = 0
            sample_rate = 0
            avg_bytes = 0
            total_samples = 0

            while position < len(wem_bytes) - 8:
                chunk_id = wem_bytes[position:position + 4]
                chunk_size = struct.unpack_from("<I", wem_bytes, position + 4)[0]
                chunk_data = position + 8

                if chunk_id == b"fmt ":
                    if chunk_size >= 16:
                        fmt_tag = struct.unpack_from("<H", wem_bytes, chunk_data)[0]
                        sample_rate = struct.unpack_from("<I", wem_bytes, chunk_data + 4)[0]
                        avg_bytes = struct.unpack_from("<I", wem_bytes, chunk_data + 8)[0]

                        if fmt_tag == 0xFFFF and chunk_size >= 0x1C:
                            total_samples = struct.unpack_from("<I", wem_bytes, chunk_data + 0x18)[0]

                elif chunk_id == b"vorb":
                    if chunk_size >= 4 and not total_samples:
                        total_samples = struct.unpack_from("<I", wem_bytes, chunk_data)[0]

                elif chunk_id == b"data" and fmt_tag == 1 and sample_rate > 0 and not total_samples:
                    channels = struct.unpack_from("<H", wem_bytes, 12 + 8 + 2)[0] if len(wem_bytes) > 24 else 1
                    bits = struct.unpack_from("<H", wem_bytes, 12 + 8 + 14)[0] if len(wem_bytes) > 34 else 16
                    frame_size = max(bits // 8, 1) * max(channels, 1)
                    total_samples = chunk_size // frame_size

                position = chunk_data + chunk_size
                if chunk_size % 2 != 0:
                    position += 1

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
    def downloadOfficialTagDatabase(self):
        if self._workers.is_running("tag_db_download"):
            return

        self.statusUpdate.emit(localized("Downloading official tag database..."))
        self.tagDatabaseDownloadStarted.emit()

        worker = DownloadTagDatabaseWorker()
        worker.downloadFinished.connect(self._on_tag_database_downloaded)
        worker.errorOccurred.connect(self._on_tag_database_error)
        self._workers.start("tag_db_download", worker)

    def _on_tag_database_downloaded(self, temp_path):
        self._tag_database_temp_path = temp_path
        try:
            with open(temp_path, "rb") as f:
                raw = f.read()
            self._tag_database_latest_hash = hashlib.sha256(raw).hexdigest()
            data = json.loads(raw.decode("utf-8"))
            entry_count = len(data)
            self.tagDatabaseDownloadReady.emit(entry_count)
            if entry_count == 1:
                self.statusUpdate.emit(localized("Official tag database downloaded (1 entry)"))
            else:
                self.statusUpdate.emit(localized("Official tag database downloaded (%1 entries)", entry_count))
        except Exception as e:
            self.tagDatabaseDownloadError.emit(localized("Failed to read downloaded database: %1", e))

    def _on_tag_database_error(self, message):
        self._tag_database_temp_path = None
        self.tagDatabaseDownloadError.emit(message)
        self.statusUpdate.emit(localized("Tag database download failed: %1", message))

    @pyqtSlot(bool)
    def applyOfficialTagDatabase(self, merge):
        if not self._tag_database_temp_path:
            self.tagDatabaseDownloadError.emit(localized("No downloaded database available"))
            return

        try:
            count = self.sound_tags.import_from_file(self._tag_database_temp_path, merge=merge)
            self.tagDatabaseImportComplete.emit(count)
            if merge and count == 1:
                self.statusUpdate.emit(localized("Merged tag database -- 1 entry imported"))
            elif merge:
                self.statusUpdate.emit(localized("Merged tag database -- %1 entries imported", count))
            elif count == 1:
                self.statusUpdate.emit(localized("Replaced tag database -- 1 entry imported"))
            else:
                self.statusUpdate.emit(localized("Replaced tag database -- %1 entries imported", count))

            if hasattr(self, "_tag_database_latest_hash"):
                self._tag_database_last_seen_hash = self._tag_database_latest_hash
                try:
                    save_setting(f"{self.game_id}_tag_db_last_seen_hash", self._tag_database_latest_hash)
                except OSError as e:
                    logger.warning(f"Could not save the tag database hash: {e}")
        except Exception as e:
            self.tagDatabaseDownloadError.emit(localized("Failed to apply tag database: %1", e))
            self.statusUpdate.emit(localized("Failed to apply tag database: %1", e))
        finally:
            try:
                os.unlink(self._tag_database_temp_path)
            except Exception:
                pass
            self._tag_database_temp_path = None

    @pyqtSlot()
    def checkForNewTagDatabase(self):
        if self._tag_database_notify_dismissed:
            return
        if self._tag_database_check_done:
            return
        if self._workers.is_running("tag_db_check"):
            return

        self._tag_database_check_done = True
        worker = CheckTagDatabaseWorker(self._tag_database_last_seen_hash)
        worker.newTagsFound.connect(self._on_new_tags_found)
        self._workers.start("tag_db_check", worker)

    def _on_new_tags_found(self, entry_count, content_hash):
        self._tag_database_latest_hash = content_hash
        self.newTagDatabaseAvailable.emit(entry_count)

    @pyqtSlot(bool)
    def dismissTagDatabaseNotice(self, dont_show_again):
        try:
            settings = load_settings()
            if hasattr(self, "_tag_database_latest_hash"):
                settings[f"{self.game_id}_tag_db_last_seen_hash"] = self._tag_database_latest_hash
                self._tag_database_last_seen_hash = self._tag_database_latest_hash

            if dont_show_again:
                settings["tag_db_notify_dismissed"] = True
                self._tag_database_notify_dismissed = True

            save_settings(settings)
        except OSError as e:
            logger.error(f"Error saving tag DB notify preference: {e}")

    @pyqtSlot()
    def refresh_audio_tools(self):
        self.audio_player.refresh_tools()
        logger.info("Audio tools refreshed")

    def cleanup(self):
        self.audio_player.stop()
        self.playback_cache.cleanup()
        # Stop background work before closing the SQLite-backed index those threads write to.
        self._match_cancel.set()
        self._index_cancel.set()
        self._workers.shutdown()
        if self._tag_database_temp_path:
            try:
                os.unlink(self._tag_database_temp_path)
            except Exception:
                pass
        if self.constellation_index is not None:
            try:
                self.constellation_index.close()
            except Exception:
                pass
