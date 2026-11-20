import json
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

from PyQt6.QtCore import (
    QCoreApplication,
    QObject,
    QTimer,
    pyqtSignal,
    pyqtSlot,
)

import src.games.app_config as app_config
from src.games.game_registry import (
    DEFAULT_GAME_ID,
    detect_game_id_from_path,
    normalize_game_id,
)
from src.gui import alert_dialogs
from src.gui.bridges.base_worker import BaseWorker, FunctionWorker, WorkerRegistry, game_lock_holder, game_write_state, refuse_if_writing
from src.gui.native_dialogs import NativeDialogs
from src.mods.mod_tracker import PersistentModManager
from src.mods.package_manager import (
    _AUDIO_SETTING_KEYS,
    InvalidModPackageError,
    ModApplicationError,
    ModPackageManager,
    count_replacements,
)
from src.mods.persistent_originals import cleanup_persistent_overlay
from src.settings.config_manager import (
    get_custom_mod_library_root,
    get_settings_file,
    get_tools_dir,
    resolve_mod_library_dir,
    set_mod_library_dir,
)
from src.system.filesystem_errors import is_file_locked_error, is_permission_error
from src.system.localization import localized
from src.system.logger import get_logger
from src.system.subprocess_utils import IS_WINDOWS, SUBPROCESS_KWARGS, is_frozen

logger = get_logger(__name__)


class WwiseSetupWorker(BaseWorker):
    finished = pyqtSignal(bool, str)

    def work(self):
        try:
            if is_frozen():

                import setup_wwise

                success = setup_wwise.run_setup_from_gui()

                if success:
                    self.finished.emit(True, "Wwise setup completed successfully!")
                else:
                    self.finished.emit(False, localized("Wwise setup failed or was cancelled."))
            else:

                cmd = [sys.executable, "setup_wwise.py"]
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                    **SUBPROCESS_KWARGS,
                )
                self.set_process(process)

                output_lines = []
                for line in iter(process.stdout.readline, ''):
                    if line:
                        line_stripped = line.rstrip()
                        output_lines.append(line_stripped)
                        logger.info(f"[Wwise Setup] {line_stripped}")

                process.wait()

                if process.returncode == 0:
                    self.finished.emit(True, "Wwise setup completed successfully!")
                else:
                    error_preview = '\n'.join(output_lines[-10:]) if len(output_lines) > 10 else '\n'.join(output_lines)
                    logger.error(f"[Wwise Setup] ERROR: Process failed with code {process.returncode}")
                    logger.info("[Wwise Setup] Full output:")
                    for line in output_lines:
                        logger.info(f"  {line}")
                    self.finished.emit(False, localized("Setup failed (see logs for details):\n\n%1", error_preview))

        except Exception as e:
            self.finished.emit(False, str(e))


class WindowsAudioToolsSetupWorker(BaseWorker):

    finished = pyqtSignal(bool, str)

    def work(self):
        try:
            if is_frozen():

                import setup_windows_audio_tools
                success = setup_windows_audio_tools.run_setup_from_gui()

                if success:
                    self.finished.emit(True, "Windows audio tools setup completed successfully!")
                else:
                    self.finished.emit(False, localized("Audio tools setup failed."))
            else:

                cmd = [sys.executable, "setup_windows_audio_tools.py"]
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                    **SUBPROCESS_KWARGS,
                )
                self.set_process(process)

                output_lines = []
                for line in iter(process.stdout.readline, ''):
                    if line:
                        line_stripped = line.rstrip()
                        output_lines.append(line_stripped)
                        logger.info(f"[Audio Tools Setup] {line_stripped}")

                process.wait()

                if process.returncode == 0:
                    self.finished.emit(True, "Windows audio tools setup completed successfully!")
                else:

                    error_preview = '\n'.join(output_lines[-10:]) if len(output_lines) > 10 else '\n'.join(output_lines)
                    logger.error(f"[Audio Tools Setup] ERROR: Process failed with code {process.returncode}")
                    logger.info("[Audio Tools Setup] Full output:")
                    for line in output_lines:
                        logger.info(f"  {line}")
                    self.finished.emit(False, localized("Setup failed (see logs for details):\n\n%1", error_preview))

        except Exception as e:
            self.finished.emit(False, str(e))


class ModManagerBridge(QObject):

    modsLoaded = pyqtSignal(list, arguments=["modList"])
    modInstalled = pyqtSignal(str, arguments=["modUuid"])
    modRemoved = pyqtSignal(str, arguments=["modUuid"])
    progressUpdate = pyqtSignal(str, arguments=["message"])
    applySucceeded = pyqtSignal(str, arguments=["message"])
    errorOccurred = pyqtSignal(str, str, arguments=["title", "message"])
    alertDialogRequested = pyqtSignal(str, str, str, arguments=["title", "message", "stickerPath"])

    wwiseStatusChanged = pyqtSignal(bool, arguments=["installed"])
    modCreationModeChanged = pyqtSignal(bool, arguments=["enabled"])
    wwiseSetupSuccess = pyqtSignal(str, str, arguments=["title", "message"])
    wwiseSetupConfirmation = pyqtSignal(arguments=[])
    conflictsDetected = pyqtSignal(list, arguments=["conflicts"])
    modConflictsDetected = pyqtSignal(list, list, arguments=["modConflicts", "fileConflicts"])
    modInstallSuccess = pyqtSignal(str, str, str, arguments=["title", "message", "imagePath"])

    audioToolsStatusChanged = pyqtSignal(bool, arguments=["installed"])
    audioToolsSetupSuccess = pyqtSignal(str, str, arguments=["title", "message"])

    def __init__(self, parent=None):
        super().__init__(parent)
        self.settings_file = get_settings_file()

        self.mod_creation_mode = False
        self._workers = WorkerRegistry("mod_manager")
        self.game_audio_dir = ""
        self.persistent_dir = ""
        self.active_game_id = DEFAULT_GAME_ID
        self.conflict_preferences = {}
        self._refresh_pending = False
        game_write_state().busyChanged.connect(self._on_game_write_busy_changed)

        self.persistent_mod_manager = PersistentModManager(game_id=self.active_game_id)
        self.mod_package_manager = ModPackageManager(
            persistent_mod_manager=self.persistent_mod_manager,
            game_id=self.active_game_id,
        )

        self.load_settings()

    @staticmethod
    def _resolve_active_game_id(settings, game_audio_dir="", persistent_dir=""):
        selected = normalize_game_id(
            settings.get("selected_game", DEFAULT_GAME_ID), default=DEFAULT_GAME_ID
        )

        detected = None
        if game_audio_dir:
            detected = detect_game_id_from_path(game_audio_dir, default=None)
        if not detected and persistent_dir:
            detected = detect_game_id_from_path(persistent_dir, default=None)

        if detected:
            return normalize_game_id(detected, default=selected)
        return selected

    def load_settings(self):

        try:
            if self.settings_file.exists():
                with open(self.settings_file, "r") as f:
                    settings = json.load(f)
                    self.game_audio_dir = settings.get("game_audio_dir", "")
                    self.persistent_dir = settings.get("persistent_audio_dir", "")
                    self.active_game_id = self._resolve_active_game_id(
                        settings,
                        game_audio_dir=self.game_audio_dir,
                        persistent_dir=self.persistent_dir,
                    )
                    self.mod_creation_mode = settings.get("mod_creation_mode", False)
                    self.conflict_preferences = settings.get("conflict_preferences", {})

                    custom_mods_dir = get_custom_mod_library_root(
                        self.active_game_id, settings=settings
                    )
                    # sync global override for legacy get_mod_library_dir() callers
                    set_mod_library_dir(custom_mods_dir or None)
                    new_library = resolve_mod_library_dir(
                        self.active_game_id, settings=settings
                    )

                    persistent_base = (
                        self.persistent_mod_manager.persistent_base_path
                        if self.persistent_mod_manager
                        else None
                    )
                    self.persistent_mod_manager = PersistentModManager(
                        persistent_base_path=persistent_base,
                        tracker_path=new_library / "mod_tracker.json",
                        game_id=self.active_game_id,
                    )
                    self.mod_package_manager = ModPackageManager(
                        mod_library_path=str(new_library),
                        persistent_mod_manager=self.persistent_mod_manager,
                        game_id=self.active_game_id,
                    )
                    logger.info(f"[Mod Manager]   Mods dir: {new_library}")

                    if self.persistent_dir:
                        self.persistent_mod_manager.set_persistent_path(
                            self.persistent_dir
                        )

                    self.modCreationModeChanged.emit(self.mod_creation_mode)

                    if self.game_audio_dir or self.persistent_dir:
                        logger.info("[Mod Manager] Loaded game directories from settings")
                        logger.info(f"[Mod Manager]   Active game: {self.active_game_id}")
                        if self.game_audio_dir:
                            logger.info(f"[Mod Manager]   Game audio: {self.game_audio_dir}")
                        if self.persistent_dir:
                            logger.info(f"[Mod Manager]   Persistent: {self.persistent_dir}")
            else:
                logger.info("[Mod Manager] No settings file found - please configure game directory in Settings")
                self.active_game_id = DEFAULT_GAME_ID
        except Exception as e:
            logger.error(f"[Mod Manager] Warning: Failed to load settings: {e}")
            self.game_audio_dir = ""
            self.persistent_dir = ""
            self.active_game_id = DEFAULT_GAME_ID

    @pyqtSlot(result=bool)
    def getModCreationMode(self):

        return self.mod_creation_mode

    @pyqtSlot(bool)
    def setModCreationMode(self, enabled):

        self.mod_creation_mode = enabled
        self.modCreationModeChanged.emit(enabled)

        try:
            settings = {}
            if self.settings_file.exists():
                with open(self.settings_file, "r") as f:
                    settings = json.load(f)

            settings["mod_creation_mode"] = enabled

            with open(self.settings_file, "w") as f:
                json.dump(settings, f, indent=2)

            logger.info(f"[Mod Manager] Mod creation mode set to: {enabled}")
        except Exception as e:
            logger.error(f"Error saving mod creation mode: {e}")

    @pyqtSlot()
    def checkWwiseInstalled(self):

        wwise_console = get_tools_dir() / "wwise" / "WWIse" / "Authoring" / "x64" / "Release" / "bin" / "WwiseConsole.exe"
        is_installed = wwise_console.exists()
        logger.info(f"[Mod Manager] Wwise check path: {wwise_console}")
        logger.info(f"[Mod Manager] Wwise installed: {is_installed}")
        self.wwiseStatusChanged.emit(is_installed)
        return is_installed

    @pyqtSlot()
    def runWwiseSetup(self):

        self.wwiseSetupConfirmation.emit()

    @pyqtSlot()
    def startWwiseSetup(self):

        if self._workers.is_running("wwise"):
            return

        worker = WwiseSetupWorker()
        worker.finished.connect(self._on_wwise_setup_finished)
        self._workers.start("wwise", worker)
        self.progressUpdate.emit(localized("Starting Wwise setup..."))

    def _on_wwise_setup_finished(self, success, message):

        if success:
            self.progressUpdate.emit(localized("Wwise setup complete"))
            self.checkWwiseInstalled()
            self.wwiseSetupSuccess.emit(
                localized("Wwise Setup Complete"),
                localized("Wwise has been successfully downloaded and installed.\n\nYou can now use mod creation features.")
            )
        else:
            self.errorOccurred.emit(localized("Wwise Setup Failed"), message)

    @pyqtSlot()
    def checkAudioToolsInstalled(self):

        if not IS_WINDOWS:
            ffmpeg_found = shutil.which("ffmpeg") is not None
            vgmstream_found = shutil.which("vgmstream-cli") is not None
            is_installed = ffmpeg_found and vgmstream_found
            logger.info(
                f"[Mod Manager] Linux audio tools: ffmpeg={ffmpeg_found}, "
                f"vgmstream={vgmstream_found}"
            )
            self.audioToolsStatusChanged.emit(is_installed)
            return is_installed

        tools_root = get_tools_dir()
        ffmpeg_dir = tools_root / "audio" / "ffmpeg"
        vgmstream_exe = tools_root / "audio" / "vgmstream" / "vgmstream-cli.exe"

        logger.info(f"[Mod Manager] Checking for tools in: {tools_root / 'audio'}")

        ffmpeg_found = False
        if ffmpeg_dir.exists():
            ffmpeg_candidates = list(ffmpeg_dir.rglob("ffmpeg.exe"))
            ffmpeg_found = len(ffmpeg_candidates) > 0
            if ffmpeg_found:
                logger.info(f"[Mod Manager] Found ffmpeg at: {ffmpeg_candidates[0]}")

        vgmstream_found = vgmstream_exe.exists()
        if vgmstream_found:
            logger.info(f"[Mod Manager] Found vgmstream at: {vgmstream_exe}")

        is_installed = ffmpeg_found and vgmstream_found
        logger.info(f"[Mod Manager] Windows audio tools installed: {is_installed} (ffmpeg: {ffmpeg_found}, vgmstream: {vgmstream_found})")
        self.audioToolsStatusChanged.emit(is_installed)
        return is_installed

    @pyqtSlot()
    def runAudioToolsSetup(self):

        if not IS_WINDOWS:
            self.errorOccurred.emit(
                localized("Platform Not Supported"),
                localized("Automated audio tools installation is for Windows only.\n\nOn Linux, install via package manager:\n%1",
                          "  sudo pacman -S ffmpeg vgmstream-cli\n  sudo apt install ffmpeg vgmstream-cli")
            )
            return

        if self._workers.is_running("audio_tools"):
            return

        worker = WindowsAudioToolsSetupWorker()
        worker.finished.connect(self._on_audio_tools_setup_finished)
        self._workers.start("audio_tools", worker)
        self.progressUpdate.emit(localized("Starting Windows audio tools setup..."))

    def _on_audio_tools_setup_finished(self, success, message):

        logger.info(f"[Mod Manager] Audio tools setup finished: success={success}")

        logger.info("[Mod Manager] Emitting audioToolsStatusChanged to stop spinner")
        self.audioToolsStatusChanged.emit(False)

        QTimer.singleShot(500, self.checkAudioToolsInstalled)

        if success:
            self.progressUpdate.emit(localized("Audio tools setup complete"))
            self.audioToolsSetupSuccess.emit(
                localized("Audio Tools Setup Complete"),
                localized("FFmpeg and vgmstream have been successfully downloaded and installed.\n\nYou can now convert audio files for modding.")
            )
        else:
            self.errorOccurred.emit(localized("Audio Tools Setup Failed"), message)

    @pyqtSlot(result=list)
    def getInstalledMods(self):

        try:
            mods = self.mod_package_manager.get_installed_mods()
            logger.info(f"[Mod Manager] Found {len(mods)} installed mod(s)")

            qml_mods = []
            for mod in mods:
                metadata = mod["metadata"]
                qml_mod = {
                    "uuid": mod["uuid"],
                    "name": metadata.get("name", "Unknown"),
                    "version": metadata.get("version", "1.0.0"),
                    "author": metadata.get("author", "Unknown"),
                    "description": metadata.get("description", ""),
                    "enabled": mod["enabled"],
                    "priority": mod["priority"],
                    "thumbnailPath": mod["thumbnail_path"].as_uri()
                    if mod["thumbnail_path"]
                    else "",
                    "installDate": mod.get("install_date", ""),
                    "fromGameBanana": bool(metadata.get("gamebanana_id") or metadata.get("gamebanana_download_url")),
                }
                qml_mods.append(qml_mod)
                status = "ENABLED" if mod["enabled"] else "disabled"
                logger.info(f"[Mod Manager]   [{status}] {qml_mod['name']} v{qml_mod['version']} by {qml_mod['author']}")

            return qml_mods
        except Exception as e:
            logger.error(f"[Mod Manager] ERROR getting mods: {e}")
            return []

    @pyqtSlot(str, bool)
    def setModEnabled(self, mod_uuid, enabled):
        if self._refuse_if_writing():
            return
        try:
            self.mod_package_manager.set_mod_enabled(mod_uuid, enabled)
            state = "enabled" if enabled else "disabled"
            logger.info(f"[Mod Manager] Mod {state}: {mod_uuid}")
            self.progressUpdate.emit(localized("Mod enabled") if enabled else localized("Mod disabled"))
        except Exception as e:
            logger.error(f"[Mod Manager] ERROR: Failed to toggle mod: {str(e)}")
            self.errorOccurred.emit(localized("Error"), localized("Failed to toggle mod: %1", e))

    @pyqtSlot()
    def enableAllMods(self):
        if self._refuse_if_writing():
            return
        try:
            self.mod_package_manager.set_all_mods_enabled(True)
            logger.info("[Mod Manager] All mods enabled")
            self.progressUpdate.emit(localized("All mods enabled"))
            self.refreshMods()
        except Exception as e:
            logger.error(f"[Mod Manager] ERROR: Failed to enable all mods: {str(e)}")
            self.errorOccurred.emit(localized("Error"), localized("Failed to enable all mods: %1", e))

    @pyqtSlot()
    def disableAllMods(self):
        if self._refuse_if_writing():
            return
        try:
            self.mod_package_manager.set_all_mods_enabled(False)
            logger.info("[Mod Manager] All mods disabled")
            self.progressUpdate.emit(localized("All mods disabled"))
            self.refreshMods()
        except Exception as e:
            logger.error(f"[Mod Manager] ERROR: Failed to disable all mods: {str(e)}")
            self.errorOccurred.emit(localized("Error"), localized("Failed to disable all mods: %1", e))

    @pyqtSlot()
    def clearMods(self):
        # Revert the game to its original audio while leaving every mod enabled in the manager.
        # It wipes the Persistent overlay and the applied-mod tracker; "Apply Mods" re-applies later.
        logger.info("[Mod Manager] Clearing applied mods from the game...")
        if self._refuse_if_writing():
            return
        self.load_settings()

        if not self.game_audio_dir or not Path(self.game_audio_dir).exists():
            self.errorOccurred.emit(
                localized("Missing Directory"),
                localized("Game audio directory not set. Please configure it in settings first."),
            )
            return
        if not self.persistent_dir:
            self.errorOccurred.emit(
                localized("Missing Directory"),
                localized("Persistent audio directory not set. Please configure it in settings first."),
            )
            return

        game_id = self.active_game_id
        game_audio_dir = self.game_audio_dir
        persistent_path = Path(self.persistent_dir)
        persistent_mod_manager = self.persistent_mod_manager

        def work():
            try:
                self.progressUpdate.emit(localized("Clearing mods from game..."))
                modded_keys = set(persistent_mod_manager.get_all_replacements().keys())
                if persistent_path.exists():
                    stats = cleanup_persistent_overlay(
                        game_id,
                        game_audio_dir,
                        persistent_path,
                        modded_keys,
                        progress_cb=lambda msg: self.progressUpdate.emit(msg),
                    )
                    logger.info(f"[Mod Manager] Clear mods cleanup: {stats}")
                persistent_mod_manager.clear_all_replacements()
                logger.info("[Mod Manager] Mods cleared from game; manager enabled-states untouched")
                self.progressUpdate.emit(localized("Mods cleared (still enabled in the manager)"))
            except Exception as e:
                logger.error(f"[Mod Manager] ERROR: Failed to clear mods: {str(e)}")
                self._report_write_failure(e, localized("Failed to clear mods: %1", e))

        self._start_write("clear", work, refresh=True)

    @pyqtSlot(str)
    def installMod(self, file_path):
        self.installMods([file_path])

    @pyqtSlot(list)
    def installMods(self, file_paths):
        if self._refuse_if_writing():
            return
        mod_package_manager = self.mod_package_manager
        game_audio_dir = self.game_audio_dir or None
        paths = [str(p) for p in file_paths]

        def work():
            for file_path in paths:
                logger.info(f"[Mod Manager] Installing mod from: {file_path}")
                self._install_one(mod_package_manager, game_audio_dir, file_path)

        self._start_write("install", work, refresh=True)

    def _install_one(self, mod_package_manager, game_audio_dir, file_path):
        try:
            logger.info(f"[Mod Manager] Validating mod package: {Path(file_path).name}")

            metadata = mod_package_manager.validate_mod_package(file_path)

            logger.info("[Mod Manager] Package valid:")
            logger.info(f"[Mod Manager]   Name: {metadata['name']}")
            logger.info(f"[Mod Manager]   Author: {metadata.get('author', 'Unknown')}")
            logger.info(f"[Mod Manager]   Version: {metadata.get('version', '1.0.0')}")
            logger.info(f"[Mod Manager]   Description: {metadata.get('description', 'N/A')}")

            replacement_count = count_replacements(metadata)
            pck_count = len(metadata.get("replacements", {}))
            logger.info(f"[Mod Manager]   Replaces {replacement_count} file(s) in {pck_count} PCK(s)")

            logger.info(f"[Mod Manager] Installing mod: {metadata['name']}")
            install_result = mod_package_manager.install_mod(
                file_path, game_audio_dir=game_audio_dir
            )

            if install_result is None:

                logger.info("[Mod Manager] Installation skipped: newer version already installed")
                self.errorOccurred.emit(
                    localized("Installation Skipped"),
                    localized("A newer version of '%1' is already installed.", metadata["name"])
                )
                return

            mod_uuid = install_result['uuid']
            mod_name = install_result['mod_name']
            version = install_result['version']
            replaced = install_result['replaced']

            if replaced:
                logger.info(f"[Mod Manager] Replaced existing mod with v{version}")
                self.progressUpdate.emit(localized("Updated: %1 to v%2", mod_name, version))

                self.modInstallSuccess.emit(
                    localized("Mod Updated Successfully"),
                    localized("Updated to latest version:\n\nName: %1\nVersion: %2\n\nEnable the mod and click 'Apply Mods' to use it.", mod_name, version),
                    ""
                )
            else:
                logger.info(f"[Mod Manager] Installed successfully! UUID: {mod_uuid}")
                self.progressUpdate.emit(localized("Installed: %1 v%2", mod_name, version))

                self.modInstallSuccess.emit(
                    localized("Mod Installed Successfully"),
                    localized("Successfully installed:\n\nName: %1\nVersion: %2\n\nEnable the mod and click 'Apply Mods' to use it.", mod_name, version),
                    ""
                )

            self.modInstalled.emit(mod_uuid)

        except InvalidModPackageError as e:
            logger.error(f"[Mod Manager] ERROR: Invalid mod package: {str(e)}")
            self.errorOccurred.emit(localized("Invalid Mod Package"), str(e))
        except Exception as e:
            logger.error(f"[Mod Manager] ERROR: Failed to install mod: {str(e)}")
            self.errorOccurred.emit(localized("Error"), localized("Failed to install mod: %1", e))

    @pyqtSlot(str)
    def removeMod(self, mod_uuid):
        if self._refuse_if_writing():
            return
        try:
            logger.info(f"[Mod Manager] Removing mod: {mod_uuid}")
            self.mod_package_manager.remove_mod(mod_uuid)
            logger.info("[Mod Manager] Mod removed successfully")
            self.progressUpdate.emit(localized("Mod removed"))
            self.modRemoved.emit(mod_uuid)
            self.refreshMods()
        except Exception as e:
            logger.error(f"[Mod Manager] ERROR: Failed to remove mod: {str(e)}")
            self.errorOccurred.emit(localized("Error"), localized("Failed to remove mod: %1", e))

    @pyqtSlot(list)
    def removeMods(self, mod_uuids):
        if self._refuse_if_writing():
            return
        errors = []
        removed = 0
        for mod_uuid in mod_uuids:
            try:
                logger.info(f"[Mod Manager] Removing mod: {mod_uuid}")
                self.mod_package_manager.remove_mod(mod_uuid)
                self.modRemoved.emit(mod_uuid)
                removed += 1
            except Exception as e:
                logger.error(f"[Mod Manager] ERROR: Failed to remove mod {mod_uuid}: {str(e)}")
                errors.append(str(e))

        if removed > 0:
            self.progressUpdate.emit(localized("%1 mod(s) removed", removed))
            self.refreshMods()

        if errors:
            self.errorOccurred.emit(localized("Error"), localized("Failed to remove some mods: %1", "; ".join(errors)))

    @pyqtSlot()
    def refreshMods(self):
        # A running write still owns mod_config: reloading it now would drop what it is adding.
        # The refresh is replayed once the write releases the game lock.
        if game_lock_holder() is not None:
            self._refresh_pending = True
            return
        self._refresh_pending = False
        logger.info("[Mod Manager] Refreshing mod list...")
        self.mod_package_manager.load_config()
        mods = self.getInstalledMods()
        self.modsLoaded.emit(mods)
        logger.info(f"[Mod Manager] Loaded {len(mods)} mod(s)")

    def _on_game_write_busy_changed(self):
        if self._refresh_pending and not game_write_state().busy:
            self.refreshMods()

    @pyqtSlot(str)
    def saveConflictPreferences(self, preferences_json):

        try:
            preferences = json.loads(preferences_json)
        except (json.JSONDecodeError, TypeError) as e:
            logger.error(f"[Mod Manager] ERROR: Failed to parse conflict preferences: {e}")
            return

        logger.info(f"[Mod Manager] Saving {len(preferences)} conflict preferences")

        for pref in preferences:
            key = f"{pref['pck']}:{pref['file_id']}"
            self.conflict_preferences[key] = pref['winner_mod']
            logger.info(f"[Mod Manager]   {key} -> {pref['winner_mod']}")

        try:
            settings = {}
            if self.settings_file.exists():
                with open(self.settings_file, "r") as f:
                    settings = json.load(f)

            settings["conflict_preferences"] = self.conflict_preferences

            with open(self.settings_file, "w") as f:
                json.dump(settings, f, indent=2)

            logger.info("[Mod Manager] Conflict preferences saved to settings")
        except Exception as e:
            logger.error(f"[Mod Manager] ERROR: Failed to save conflict preferences: {e}")

    @pyqtSlot()
    def applyModsAfterConflictResolution(self):

        self._start_apply()

    @pyqtSlot()
    def applyMods(self):

        logger.info("[Mod Manager] Starting mod application...")
        if self._refuse_if_writing():
            return
        self.load_settings()

        if not self.game_audio_dir or not Path(self.game_audio_dir).exists():
            logger.error("[Mod Manager] ERROR: Game audio directory not set or doesn't exist")
            self.errorOccurred.emit(
                localized("Missing Directory"),
                localized("Game audio directory not set. Please configure it in settings first."),
            )
            return

        if not self.persistent_dir:
            logger.error("[Mod Manager] ERROR: Persistent audio directory not set")
            self.errorOccurred.emit(
                localized("Missing Directory"),
                localized("Persistent audio directory not set. Please configure it in settings first."),
            )
            return

        try:

            mods = self.mod_package_manager.get_installed_mods()
            enabled_mods = [m for m in mods if m["enabled"]]
            logger.info(f"[Mod Manager] Found {len(enabled_mods)} enabled mod(s) out of {len(mods)} total")

            if not enabled_mods:
                logger.info("[Mod Manager] No mods enabled, will clean up modded PCK files...")

            conflicts = self.mod_package_manager.get_mod_conflicts_summary()
            if conflicts["conflicts"]:
                conflict_count = len(conflicts["conflicts"])
                logger.warning(f"[Mod Manager] Warning: {conflict_count} conflict(s) detected")
                for conflict in conflicts["conflicts"][:5]:
                    logger.info(f"[Mod Manager]   - {conflict}")

                conflicts_with_prefs = []
                for conflict in conflicts["conflicts"]:
                    conflict_key = f"{conflict['pck']}:{conflict['file_id']}"
                    saved_winner = self.conflict_preferences.get(conflict_key)

                    if saved_winner and saved_winner != conflict['winner_mod']:

                        if saved_winner in conflict['loser_mods']:
                            logger.info(f"[Mod Manager] Restoring saved preference for {conflict_key}: {saved_winner}")
                            old_winner = conflict['winner_mod']
                            conflict['loser_mods'].remove(saved_winner)
                            conflict['loser_mods'].append(old_winner)
                            conflict['winner_mod'] = saved_winner
                            conflict['saved_preference'] = saved_winner
                        else:

                            logger.info(f"[Mod Manager] Saved preference '{saved_winner}' no longer available for {conflict_key}, ignoring")
                            conflict['saved_preference'] = None
                    elif saved_winner:
                        conflict['saved_preference'] = saved_winner
                    else:
                        conflict['saved_preference'] = None

                    conflicts_with_prefs.append(conflict)

                if self.mod_creation_mode:
                    self.conflictsDetected.emit(conflicts_with_prefs)
                else:
                    mod_conflicts = conflicts.get('mod_conflicts', [])
                    for mc in mod_conflicts:
                        first_file = mc['files'][0] if mc['files'] else {}
                        first_key = f"{first_file.get('pck', '')}:{first_file.get('file_id', '')}"
                        saved = self.conflict_preferences.get(first_key)
                        if saved and saved in mc['mods']:
                            mc['winner_mod'] = saved
                    self.modConflictsDetected.emit(mod_conflicts, conflicts_with_prefs)

                return
            else:
                logger.info("[Mod Manager] No conflicts detected")
                self.progressUpdate.emit(localized("Applying mods..."))

            self._start_apply()

        except Exception as e:
            logger.error(f"[Mod Manager] ERROR: Failed to apply mods: {str(e)}")
            self._report_write_failure(e, localized("Failed to apply mods: %1", e))

    def _start_apply(self):
        game_id = self.active_game_id
        game_audio_dir = self.game_audio_dir
        persistent_dir = self.persistent_dir
        persistent_mod_manager = self.persistent_mod_manager
        mod_package_manager = self.mod_package_manager
        conflict_preferences = dict(self.conflict_preferences)

        def work():
            try:
                # Both must be set: Path("") is Path("."), which exists and would clean the cwd.
                persistent_path = Path(persistent_dir) if (persistent_dir and game_audio_dir) else None
                if persistent_path is not None and persistent_path.exists():
                    try:
                        self.progressUpdate.emit(localized("Cleaning up old PCK files..."))
                        modded_keys = set(persistent_mod_manager.get_all_replacements().keys())
                        stats = cleanup_persistent_overlay(
                            game_id,
                            game_audio_dir,
                            persistent_path,
                            modded_keys,
                            progress_cb=lambda msg: self.progressUpdate.emit(msg),
                        )
                        logger.info(f"[Mod Manager] Persistent cleanup: {stats}")
                    except Exception as e:
                        logger.error(f"[Mod Manager] Warning: Failed to clean up Persistent folder: {e}")

                self.progressUpdate.emit(localized("Applying mods..."))

                def progress_callback(message, current, total):
                    logger.info(f"[Mod Manager] [{current}/{total}] {message}")
                    self.progressUpdate.emit(f"[{current}/{total}] {message}")

                summary = mod_package_manager.apply_mods(
                    game_audio_dir,
                    persistent_dir,
                    progress_callback,
                    conflict_preferences=conflict_preferences
                ) or {}

                skipped = summary.get("skipped_missing_original") or []
                if skipped:
                    logger.warning(f"[Mod Manager] {len(skipped)} PCK(s) skipped, original audio missing: {skipped}")
                    message = localized("Applied with warnings: %1 PCK(s) skipped", len(skipped))
                    self.progressUpdate.emit(message)
                    self.applySucceeded.emit(message)
                    self.alertDialogRequested.emit(*alert_dialogs.original_audio_missing(skipped))
                else:
                    logger.info("[Mod Manager] Mods applied successfully!")
                    message = localized("Mods applied successfully!")
                    self.progressUpdate.emit(message)
                    self.applySucceeded.emit(message)

            except Exception as e:
                logger.error(f"[Mod Manager] ERROR: Failed to apply mods: {str(e)}")
                self._report_write_failure(e, localized("Failed to apply mods: %1", e))

        self._start_write("apply", work)

    def _refuse_if_writing(self):
        return refuse_if_writing(self.alertDialogRequested.emit)

    def _start_write(self, name, work, refresh=False):
        # Every game-file write runs off the GUI thread and holds the game lock.
        # work() must only touch what it captured on the GUI thread and report through signals.
        self._workers.start_write(name, FunctionWorker(work), self.alertDialogRequested.emit, on_done=self.refreshMods if refresh else None)

    def _report_write_failure(self, error, fallback_message):
        # A file held open by the game needs the game closed, not admin rights.
        if is_file_locked_error(error):
            self.alertDialogRequested.emit(*alert_dialogs.game_files_in_use())
        elif is_permission_error(error):
            self.alertDialogRequested.emit(*alert_dialogs.permission_denied())
        else:
            self.errorOccurred.emit(localized("Error"), fallback_message)

    @pyqtSlot(str)
    def simulateApplyError(self, kind):
        # Temporary dev probe mirroring the _start_apply reporting above.
        # Delete it together with the Sim button in ModManagerPage.qml.
        try:
            if kind == "missing_original":
                self.alertDialogRequested.emit(*alert_dialogs.original_audio_missing(["Streamed_Music.pck", "SoundBank_En.pck"]))
                return
            simulated_pck = str(Path(self.game_audio_dir or "C:/") / "Streamed_Music.pck")
            # Shaped like the real Win32 failures: winerror 5 or 32, wrapped without "from e".
            if kind == "permission":
                try:
                    raise PermissionError(13, "Access is denied", simulated_pck, 5)
                except OSError as e:
                    raise ModApplicationError(f"Failed to process Streamed_Music.pck: {e}")
            if kind == "locked":
                try:
                    raise PermissionError(13, "The process cannot access the file because it is being used by another process", simulated_pck, 32)
                except OSError as e:
                    raise ModApplicationError(f"Failed to process Streamed_Music.pck: {e}")
            raise ModApplicationError("Simulated failure with no permission cause")
        except Exception as e:
            logger.error(f"[Mod Manager] ERROR: Failed to apply mods: {str(e)}")
            self._report_write_failure(e, f"Failed to apply mods: {str(e)}")

    @pyqtSlot(result=str)
    def getModLibraryPath(self):

        return str(self.mod_package_manager.mod_library_path)

    @pyqtSlot(str, result="QVariant")
    def getModInfo(self, mod_uuid):

        try:

            if mod_uuid not in self.mod_package_manager.mod_config.get(
                "installed_mods", {}
            ):
                logger.info(f"[Mod Manager] Mod not found: {mod_uuid}")
                return None

            mod_info = self.mod_package_manager.mod_config["installed_mods"][mod_uuid]
            metadata = mod_info.get("metadata", {})
            replacements = metadata.get("replacements", {})
            file_count = count_replacements(metadata)

            thumbnail_path = ""
            if metadata.get("thumbnail"):
                mod_dir = self.mod_package_manager.mods_dir / mod_uuid
                thumb_file = mod_dir / metadata["thumbnail"]
                if thumb_file.exists():
                    thumbnail_path = thumb_file.as_uri()

            return {
                "uuid": mod_uuid,
                "name": metadata.get("name", "Unknown"),
                "author": metadata.get("author", "Unknown"),
                "version": metadata.get("version", "1.0.0"),
                "description": metadata.get("description", ""),
                "thumbnailPath": thumbnail_path,
                "createdDate": metadata.get(
                    "created_date", mod_info.get("install_date", "")
                ),
                "fileCount": file_count,
                "replacements": replacements,
                "gamebananaUrl": (
                    f"https://gamebanana.com/{'sounds' if metadata.get('gamebanana_item_type', 'Sound') == 'Sound' else 'mods'}/{metadata['gamebanana_id']}"
                    if metadata.get("gamebanana_id")
                    else metadata.get("gamebanana_download_url", "")
                ),
            }

        except Exception as e:
            logger.exception(f"[Mod Manager] ERROR getting mod info: {e}")
            return None

    @pyqtSlot(str)
    def playSound(self, path):
        try:
            parsed = urlparse(path)
            if parsed.scheme == 'file':
                path = url2pathname(parsed.path)
                if IS_WINDOWS and path.startswith('/'):
                    path = path[1:]
            if IS_WINDOWS:
                import winsound
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            else:
                from PyQt6.QtCore import QUrl
                from PyQt6.QtMultimedia import QSoundEffect
                if not hasattr(self, "_sound_effect"):
                    self._sound_effect = QSoundEffect()
                self._sound_effect.setSource(QUrl.fromLocalFile(path))
                self._sound_effect.play()
        except Exception as e:
            logger.error(f"[playSound] ERROR: {e}")

    @pyqtSlot(str, result=list)
    def browseImportFiles(self, mode):

        if "pck" in mode:
            filter_str = localized("PCK Files (%1);;All Files (*)", "*.pck")
            title = localized("Select PCK File(s)")
        else:
            filter_str = localized("WEM Files (%1);;All Files (*)", "*.wem")
            title = localized("Select WEM File(s)")

        filenames = NativeDialogs.get_open_files(
            title, filter_str=filter_str, remember_key="import_wem_files"
        )

        if filenames:
            logger.info(f"[Import Wizard] Selected {len(filenames)} file(s)")
            return [Path(f).name for f in filenames]
        return []

    @pyqtSlot(str, result=list)
    def browseImportFolder(self, mode):

        dirname = NativeDialogs.get_directory(
            localized("Select Folder"), remember_key="import_folder"
        )

        if dirname:
            folder_path = Path(dirname)
            logger.info(f"[Import Wizard] Selected folder: {folder_path}")

            folder_path_lower = str(folder_path).lower()
            use_recursive = (
                "soundbank" in folder_path_lower or "streaming" in folder_path_lower
            )

            if not use_recursive:
                for subdir in folder_path.iterdir():
                    if subdir.is_dir():
                        subdir_name_lower = subdir.name.lower()
                        if (
                            "soundbank" in subdir_name_lower
                            or "streaming" in subdir_name_lower
                        ):
                            use_recursive = True
                            break

            if "pck" in mode:
                if use_recursive:
                    files = list(folder_path.rglob("*.pck"))
                else:
                    files = list(folder_path.glob("*.pck"))
            else:
                if use_recursive:
                    files = list(folder_path.rglob("*.wem"))
                else:
                    files = list(folder_path.glob("*.wem"))

            file_names = []
            for path in files:
                if use_recursive:
                    file_names.append(str(path.relative_to(folder_path)))
                else:
                    file_names.append(path.name)

            logger.info(f"[Import Wizard] Found {len(file_names)} file(s) in folder")
            return file_names

        return []

    @pyqtSlot(result=str)
    def browseImportThumbnail(self):

        filename = NativeDialogs.get_open_file(
            localized("Select Thumbnail Image"),
            filter_str=localized("Images (%1);;All Files (*)", "*.png *.jpg *.jpeg *.bmp"),
            remember_key="thumbnail",
        )

        if filename:
            logger.info(f"[Import Wizard] Selected thumbnail: {filename}")
            return filename
        return ""

    @pyqtSlot(str, result=str)
    def getDetectedFilesSummary(self, mode):

        return ""

    @pyqtSlot(str, result=str)
    def askSavePath(self, mod_name):

        default_name = mod_name.replace(" ", "_") + app_config.MOD_FILE_EXT
        save_path = NativeDialogs.get_save_file(
            localized("Save %1 Mod Package", app_config.MOD_FILE_EXT),
            filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.MOD_FILE_EXT_UPPER, app_config.MOD_FILE_EXT),
            remember_key="save_mod",
            default_filename=default_name,
        )

        return save_path if save_path else ""

    @pyqtSlot(str)
    def exportMod(self, mod_uuid):
        if self._refuse_if_writing():
            return

        try:
            logger.info(f"[Mod Manager] Exporting mod: {mod_uuid}")

            installed_mods = self.mod_package_manager.get_installed_mods()
            mod_info = None
            for mod in installed_mods:
                if mod['uuid'] == mod_uuid:
                    mod_info = mod
                    break

            if not mod_info:
                logger.error(f"[Mod Manager] ERROR: Mod {mod_uuid} not found in installed mods")
                self.errorOccurred.emit(localized("Error"), localized("Mod not found"))
                return

            metadata = mod_info['metadata']
            mod_name = metadata.get('name', 'Unknown')
            mod_version = metadata.get('version', '1.0.0')

            default_name = mod_name.replace(" ", "_") + "_v" + mod_version + app_config.MOD_FILE_EXT
            save_path = NativeDialogs.get_save_file(
                localized("Export Mod as %1", app_config.MOD_FILE_EXT),
                filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.MOD_FILE_EXT_UPPER, app_config.MOD_FILE_EXT),
                remember_key="save_mod",
                default_filename=default_name,
            )

            if not save_path:
                logger.info("[Mod Manager] Export cancelled by user")
                return

            if not save_path.lower().endswith(app_config.MOD_FILE_EXT.lower()):
                save_path += app_config.MOD_FILE_EXT

            mod_dir = self.mod_package_manager.mods_dir / mod_uuid
            if not mod_dir.exists():
                self.errorOccurred.emit(localized("Error"), localized("Mod files not found"))
                return

            metadata_path = mod_dir / 'metadata.json'
            if not metadata_path.exists():
                self.errorOccurred.emit(localized("Error"), localized("Mod metadata not found"))
                return

            with open(metadata_path, 'r') as f:
                full_metadata = json.load(f)

            thumbnail_path = None
            if 'thumbnail' in full_metadata:
                thumbnail_file = mod_dir / full_metadata['thumbnail']
                if thumbnail_file.exists():
                    thumbnail_path = str(thumbnail_file)

            wem_dir = mod_dir / 'wem_files'
            if not wem_dir.exists():
                self.errorOccurred.emit(localized("Error"), localized("Mod audio files not found"))
                return

            current_replacements = {}
            for pck_name, bnks in full_metadata.get('replacements', {}).items():
                current_replacements[pck_name] = {}
                for bnk_key, files in bnks.items():
                    if bnk_key == 'direct':
                        bnk_id = None
                        sub_dir = wem_dir / 'direct'
                    else:
                        bnk_id_str = bnk_key[:-len('.bnk')] if bnk_key.endswith('.bnk') else bnk_key
                        try:
                            bnk_id = int(bnk_id_str)
                        except ValueError:
                            bnk_id = bnk_id_str
                        sub_dir = wem_dir / str(bnk_id)
                    for file_id, file_info in files.items():
                        # Use the stored relative path; a migrated entry keeps its original
                        # wem_files/<bnk_id>/ location even when its target PCK changed.
                        rel = file_info.get('wem_file', '')
                        wem_file = mod_dir / rel if rel else sub_dir / f"{file_id}.wem"
                        if not wem_file.exists():
                            continue
                        tracker_key = f"{bnk_id}|{file_id}" if bnk_id is not None else file_id
                        entry = {
                            'wem_path': str(wem_file),
                            'sound_name': file_info.get('sound_name', ''),
                            'lang_id': file_info.get('lang_id', 0),
                            'bnk_id': bnk_id,
                            'file_type': file_info.get('file_type', 'wem'),
                        }
                        for audio_key in _AUDIO_SETTING_KEYS:
                            if audio_key in file_info:
                                entry[audio_key] = file_info[audio_key]
                        # HIRC-editor mods add a new WEM id; keep the flag or apply won't guard the add.
                        if file_info.get('is_add'):
                            entry['is_add'] = True
                        current_replacements[pck_name][tracker_key] = entry

            export_metadata = {
                'name': full_metadata.get('name', 'Unknown'),
                'author': full_metadata.get('author', 'Unknown'),
                'version': full_metadata.get('version', '1.0.0'),
                'description': full_metadata.get('description', '')
            }

            mod_package_manager = self.mod_package_manager
            hirc_patches = full_metadata.get('hirc_patches')
            hirc_playlist_patches = full_metadata.get('hirc_playlist_patches')
            hirc_object_patches = full_metadata.get('hirc_object_patches')

            def work():
                try:
                    self.progressUpdate.emit(localized("Exporting %1...", mod_name))
                    # Forward the HIRC patches so re-export round-trips an editor mod, not a bare WEM add.
                    mod_package_manager.create_mod_package(
                        save_path,
                        export_metadata,
                        current_replacements,
                        thumbnail_path,
                        hirc_patches=hirc_patches,
                        hirc_playlist_patches=hirc_playlist_patches,
                        hirc_object_patches=hirc_object_patches,
                    )
                    logger.info(f"[Mod Manager] Mod exported successfully to: {save_path}")
                    self.progressUpdate.emit(localized("Mod exported to %1", Path(save_path).name))
                except Exception as e:
                    logger.exception(f"[Mod Manager] ERROR: Failed to export mod: {str(e)}")
                    self.errorOccurred.emit(localized("Export Error"), localized("Failed to export mod: %1", e))

            # The export reads the mod library, so it holds the game lock like a write.
            # Otherwise a Remove could delete the mod's files halfway through.
            self._start_write("export", work)

        except Exception as e:
            logger.exception(f"[Mod Manager] ERROR: Failed to export mod: {str(e)}")
            self.errorOccurred.emit(localized("Export Error"), localized("Failed to export mod: %1", e))
