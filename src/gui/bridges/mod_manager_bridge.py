import json
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname

from PyQt6.QtCore import (
    QObject,
    QTimer,
    pyqtSignal,
    pyqtSlot,
)

import src.games.app_config as app_config
from src.games.game_registry import (
    DEFAULT_GAME_ID,
    detect_game_id_from_path,
)
from src.gui import alert_dialogs
from src.gui.bridges.base_worker import BaseWorker, FunctionWorker, WorkerRegistry, game_lock_holder, game_write_state, refuse_if_writing
from src.gui.file_dialogs import FileDialogs
from src.mods.applied_changes import MOD_MANAGER, load_applied_mod_uuids, page_changes, save_applied_mod_uuids
from src.mods.game_rebuild import apply_page_changes
from src.mods.package_manager import (
    _AUDIO_SETTING_KEYS,
    InvalidModPackageError,
    ModPackageManager,
    count_replacements,
)
from src.mods.persistent_originals import overlays_in_place
from src.mods.replacement_keys import replacement_key
from src.settings.config_manager import (
    get_settings_file,
    get_tools_dir,
    load_settings,
    resolve_mod_library_dir,
    save_setting,
)
from src.system.bundle_paths import is_frozen
from src.system.localization import localized
from src.system.logger import get_logger
from src.system.subprocess_utils import IS_WINDOWS, SUBPROCESS_KWARGS

logger = get_logger(__name__)


class SetupAudioToolsWorker(BaseWorker):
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
                command = [sys.executable, "setup_windows_audio_tools.py"]
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    text=True,
                    bufsize=1,
                    **SUBPROCESS_KWARGS,
                )
                self.set_process(process)

                output_lines = []
                for line in iter(process.stdout.readline, ""):
                    if line:
                        line_stripped = line.rstrip()
                        output_lines.append(line_stripped)
                        logger.info(f"Audio tools setup: {line_stripped}")

                process.wait()

                if process.returncode == 0:
                    self.finished.emit(True, "Windows audio tools setup completed successfully!")
                else:
                    error_preview = "\n".join(output_lines[-10:]) if len(output_lines) > 10 else "\n".join(output_lines)
                    logger.error(f"Audio tools setup failed with code {process.returncode}")
                    logger.info("Audio tools setup output:")
                    for line in output_lines:
                        logger.info(f"  {line}")
                    self.finished.emit(False, localized("Audio tools setup failed (see the log for details):\n\n%1", error_preview))

        except Exception as e:
            logger.exception("Audio tools setup failed")
            self.finished.emit(False, localized("Audio tools setup failed (see the log for details):\n\n%1", e))


class ModManagerBridge(QObject):
    modsLoaded = pyqtSignal(list, arguments=["modList"])
    gameStateUpdated = pyqtSignal(int, int, int, arguments=["inGameCount", "modCount", "changesToApplyCount"])
    modInstalled = pyqtSignal(str, arguments=["modUuid"])
    modRemoved = pyqtSignal(str, arguments=["modUuid"])
    progressUpdate = pyqtSignal(str, arguments=["message"])
    applySucceeded = pyqtSignal(str, arguments=["message"])
    errorOccurred = pyqtSignal(str, str, arguments=["title", "message"])
    alertDialogRequested = pyqtSignal(str, str, str, arguments=["title", "message", "stickerPath"])

    modCreationModeChanged = pyqtSignal(bool, arguments=["enabled"])
    conflictsDetected = pyqtSignal(list, arguments=["conflicts"])
    modConflictsDetected = pyqtSignal(list, list, arguments=["modConflicts", "fileConflicts"])
    modInstallSuccess = pyqtSignal(str, str, str, arguments=["title", "message", "imagePath"])

    audioToolsStatusChanged = pyqtSignal(bool, arguments=["installed"])
    audioToolsSetupSuccess = pyqtSignal(str, str, arguments=["title", "message"])

    def __init__(self, parent=None):
        super().__init__(parent)

        self.mod_creation_mode = False
        self._workers = WorkerRegistry("mod_manager")
        self.game_audio_dir = ""
        self.persistent_dir = ""
        self.active_game_id = DEFAULT_GAME_ID
        self.conflict_preferences = {}
        self._refresh_pending = False
        game_write_state().busyChanged.connect(self._on_game_write_busy_changed)

        self.mod_package_manager = ModPackageManager(game_id=self.active_game_id)

        self.reload_settings()

    @staticmethod
    def _resolve_active_game_id(settings, game_audio_dir="", persistent_dir=""):
        selected = settings.get("selected_game", DEFAULT_GAME_ID)

        detected = None
        if game_audio_dir:
            detected = detect_game_id_from_path(game_audio_dir, default=None)
        if not detected and persistent_dir:
            detected = detect_game_id_from_path(persistent_dir, default=None)

        return detected or selected

    def reload_settings(self):
        try:
            if get_settings_file().exists():
                settings = load_settings()
                self.game_audio_dir = settings.get("game_audio_dir", "")
                self.persistent_dir = settings.get("persistent_audio_dir", "")
                self.active_game_id = self._resolve_active_game_id(
                    settings,
                    game_audio_dir=self.game_audio_dir,
                    persistent_dir=self.persistent_dir,
                )
                self.mod_creation_mode = settings.get("mod_creation_mode", False)
                self.conflict_preferences = settings.get("conflict_preferences", {})

                new_library = resolve_mod_library_dir(
                    self.active_game_id, settings=settings
                )

                self.mod_package_manager = ModPackageManager(
                    mod_library_path=str(new_library),
                    game_id=self.active_game_id,
                )
                logger.info(f"Mods dir: {new_library}")

                self.modCreationModeChanged.emit(self.mod_creation_mode)

                if self.game_audio_dir or self.persistent_dir:
                    logger.info("Loaded game directories from settings")
                    logger.info(f"Active game: {self.active_game_id}")
                    if self.game_audio_dir:
                        logger.info(f"Game audio: {self.game_audio_dir}")
                    if self.persistent_dir:
                        logger.info(f"Persistent: {self.persistent_dir}")
            else:
                logger.info("No settings file found - please configure game directory in Settings")
                self.active_game_id = DEFAULT_GAME_ID
        except Exception as e:
            logger.warning(f"Failed to load settings: {e}")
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
            save_setting("mod_creation_mode", enabled)
            logger.info(f"Mod creation mode set to: {enabled}")
        except OSError as e:
            logger.error(f"Error saving mod creation mode: {e}")

    @pyqtSlot()
    def checkAudioToolsInstalled(self):
        if not IS_WINDOWS:
            ffmpeg_found = shutil.which("ffmpeg") is not None
            vgmstream_found = shutil.which("vgmstream-cli") is not None
            is_installed = ffmpeg_found and vgmstream_found
            logger.info(
                f"Linux audio tools: ffmpeg={ffmpeg_found}, "
                f"vgmstream={vgmstream_found}"
            )
            self.audioToolsStatusChanged.emit(is_installed)
            return is_installed

        tools_root = get_tools_dir()
        ffmpeg_dir = tools_root / "audio" / "ffmpeg"
        vgmstream_exe = tools_root / "audio" / "vgmstream" / "vgmstream-cli.exe"

        logger.info(f"Checking for tools in: {tools_root / 'audio'}")

        ffmpeg_found = False
        if ffmpeg_dir.exists():
            ffmpeg_candidates = list(ffmpeg_dir.rglob("ffmpeg.exe"))
            ffmpeg_found = bool(ffmpeg_candidates)
            if ffmpeg_found:
                logger.info(f"Found ffmpeg at: {ffmpeg_candidates[0]}")

        vgmstream_found = vgmstream_exe.exists()
        if vgmstream_found:
            logger.info(f"Found vgmstream at: {vgmstream_exe}")

        is_installed = ffmpeg_found and vgmstream_found
        logger.info(f"Windows audio tools installed: {is_installed} (ffmpeg: {ffmpeg_found}, vgmstream: {vgmstream_found})")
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

        worker = SetupAudioToolsWorker()
        worker.finished.connect(self._on_audio_tools_setup_finished)
        self._workers.start("audio_tools", worker)
        self.progressUpdate.emit(localized("Starting Windows audio tools setup..."))

    def _on_audio_tools_setup_finished(self, success, message):
        logger.info(f"Audio tools setup finished: success={success}")

        logger.info("Emitting audioToolsStatusChanged to stop spinner")
        self.audioToolsStatusChanged.emit(False)

        QTimer.singleShot(500, self.checkAudioToolsInstalled)

        if success:
            self.progressUpdate.emit(localized("Audio tools setup complete"))
            self.audioToolsSetupSuccess.emit(
                localized("Audio Tools Setup Complete"),
                localized("FFmpeg and vgmstream have been successfully downloaded and installed.\n\nYou can now convert audio files for modding.")
            )
        else:
            self.errorOccurred.emit("", message)

    @pyqtSlot(result=list)
    def getInstalledMods(self):
        try:
            mods = self.mod_package_manager.get_installed_mods()
            logger.info(f"Found {len(mods)} installed mod(s)")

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
                logger.info(f"[{status}] {qml_mod['name']} v{qml_mod['version']} by {qml_mod['author']}")

            return qml_mods
        except Exception as e:
            logger.error(f"Error getting mods: {e}")
            return []

    @pyqtSlot(str, bool)
    def setModEnabled(self, mod_uuid, enabled):
        if self._refuse_if_writing():
            return
        try:
            self.mod_package_manager.set_mod_enabled(mod_uuid, enabled)
            state = "enabled" if enabled else "disabled"
            logger.info(f"Mod {state}: {mod_uuid}")
            self.progressUpdate.emit(localized("Mod enabled") if enabled else localized("Mod disabled"))
            self._refresh_game_state()
        except Exception as e:
            logger.error(f"Failed to toggle mod: {str(e)}")
            self.errorOccurred.emit("", localized("Failed to toggle mod: %1", e))

    @pyqtSlot()
    def enableAllMods(self):
        if self._refuse_if_writing():
            return
        try:
            self.mod_package_manager.set_all_mods_enabled(True)
            logger.info("All mods enabled")
            self.progressUpdate.emit(localized("All mods enabled"))
            self.refreshMods()
        except Exception as e:
            logger.error(f"Failed to enable all mods: {str(e)}")
            self.errorOccurred.emit("", localized("Failed to enable all mods: %1", e))

    @pyqtSlot()
    def disableAllMods(self):
        if self._refuse_if_writing():
            return
        try:
            self.mod_package_manager.set_all_mods_enabled(False)
            logger.info("All mods disabled")
            self.progressUpdate.emit(localized("All mods disabled"))
            self.refreshMods()
        except Exception as e:
            logger.error(f"Failed to disable all mods: {str(e)}")
            self.errorOccurred.emit("", localized("Failed to disable all mods: %1", e))

    @pyqtSlot()
    def clearMods(self):
        logger.info("Clearing applied mods from the game...")
        if self._refuse_if_writing():
            return
        self.reload_settings()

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

        def work():
            try:
                self.progressUpdate.emit(localized("Clearing mods from game..."))
                apply_page_changes(game_id, MOD_MANAGER, page_changes(), game_audio_dir, persistent_path,
                                   lambda message, current, total: self.progressUpdate.emit(message))
                save_applied_mod_uuids(game_id, [])
                logger.info("Mods cleared from game; manager enabled-states untouched")
                self.progressUpdate.emit(localized("Mods cleared (still enabled in the manager)"))
                self.applySucceeded.emit(localized("Mods removed from the game"))
            except Exception as e:
                logger.error(f"Failed to clear mods: {str(e)}")
                self._report_write_failure(e, localized("Failed to clear mods: %1", e))

        self._start_write("clear", work, refresh=True)

    @pyqtSlot(list)
    def installMods(self, file_paths):
        if self._refuse_if_writing():
            return
        mod_package_manager = self.mod_package_manager
        game_audio_dir = self.game_audio_dir or None
        paths = [str(p) for p in file_paths]

        def work():
            for file_path in paths:
                logger.info(f"Installing mod from: {file_path}")
                self._install_one(mod_package_manager, game_audio_dir, file_path)

        self._start_write("install", work, refresh=True)

    def _install_one(self, mod_package_manager, game_audio_dir, file_path):
        try:
            logger.info(f"Validating mod package: {Path(file_path).name}")

            metadata = mod_package_manager.validate_mod_package(file_path)

            logger.info("Package valid:")
            logger.info(f"Name: {metadata['name']}")
            logger.info(f"Author: {metadata.get('author', 'Unknown')}")
            logger.info(f"Version: {metadata.get('version', '1.0.0')}")
            logger.info(f"Description: {metadata.get('description', 'N/A')}")

            replacement_count = count_replacements(metadata)
            pck_count = len(metadata.get("replacements", {}))
            logger.info(f"Replaces {replacement_count} file(s) in {pck_count} PCK(s)")

            logger.info(f"Installing mod: {metadata['name']}")
            install_result = mod_package_manager.install_mod(
                file_path, game_audio_dir=game_audio_dir
            )

            if install_result is None:
                logger.info("Installation skipped: newer version already installed")
                self.errorOccurred.emit(
                    localized("Installation Skipped"),
                    localized("A newer version of '%1' is already installed.", metadata["name"])
                )
                return

            mod_uuid = install_result["uuid"]
            mod_name = install_result["mod_name"]
            version = install_result["version"]
            replaced = install_result["replaced"]

            if replaced:
                logger.info(f"Replaced existing mod with v{version}")
                self.progressUpdate.emit(localized("Updated: %1 to v%2", mod_name, version))

                self.modInstallSuccess.emit(
                    localized("Mod Updated Successfully"),
                    localized("Updated to latest version:\n\nName: %1\nVersion: %2\n\nEnable the mod and click 'Apply Mods' to use it.", mod_name, version),
                    ""
                )
            else:
                logger.info(f"Installed successfully! UUID: {mod_uuid}")
                self.progressUpdate.emit(localized("Installed: %1 v%2", mod_name, version))

                self.modInstallSuccess.emit(
                    localized("Mod Installed Successfully"),
                    localized("Successfully installed:\n\nName: %1\nVersion: %2\n\nEnable the mod and click 'Apply Mods' to use it.", mod_name, version),
                    ""
                )

            self.modInstalled.emit(mod_uuid)

        except InvalidModPackageError as e:
            logger.error(f"Invalid mod package: {str(e)}")
            self.errorOccurred.emit(localized("Invalid Mod Package"), str(e))
        except Exception as e:
            logger.error(f"Failed to install mod: {str(e)}")
            self.errorOccurred.emit("", localized("Failed to install mod: %1", e))

    @pyqtSlot(str)
    def removeMod(self, mod_uuid):
        if self._refuse_if_writing():
            return
        try:
            logger.info(f"Removing mod: {mod_uuid}")
            self.mod_package_manager.remove_mod(mod_uuid)
            logger.info("Mod removed successfully")
            self.progressUpdate.emit(localized("Mod removed"))
            self.modRemoved.emit(mod_uuid)
            self.refreshMods()
        except Exception as e:
            logger.error(f"Failed to remove mod: {str(e)}")
            self.errorOccurred.emit("", localized("Failed to remove mod: %1", e))

    @pyqtSlot(list)
    def removeMods(self, mod_uuids):
        if self._refuse_if_writing():
            return
        errors = []
        removed = 0
        for mod_uuid in mod_uuids:
            try:
                logger.info(f"Removing mod: {mod_uuid}")
                self.mod_package_manager.remove_mod(mod_uuid)
                self.modRemoved.emit(mod_uuid)
                removed += 1
            except Exception as e:
                logger.error(f"Failed to remove mod {mod_uuid}: {str(e)}")
                errors.append(str(e))

        if removed > 0:
            if removed == 1:
                self.progressUpdate.emit(localized("1 mod removed"))
            else:
                self.progressUpdate.emit(localized("%1 mods removed", removed))
            self.refreshMods()

        if errors:
            self.errorOccurred.emit("", localized("Failed to remove some mods: %1", "; ".join(errors)))

    @pyqtSlot()
    def refreshMods(self):
        # A running write still owns mod_config: reloading it now would drop what it is adding.
        # The refresh is replayed once the write releases the game lock.
        if game_lock_holder() is not None:
            self._refresh_pending = True
            return
        self._refresh_pending = False
        logger.info("Refreshing mod list...")
        self.mod_package_manager.load_config()
        mods = self.getInstalledMods()
        self.modsLoaded.emit(mods)
        self._refresh_game_state()
        logger.info(f"Loaded {len(mods)} mod(s)")

    def _refresh_game_state(self):
        mods = self.mod_package_manager.get_installed_mods()
        installed_uuids = {mod["uuid"] for mod in mods}
        enabled_uuids = {mod["uuid"] for mod in mods if mod["enabled"]}
        applied_uuids = load_applied_mod_uuids(self.active_game_id)
        if not overlays_in_place(self.active_game_id, Path(self.persistent_dir)):
            applied_uuids = set()
        # A mod removed after the Apply still counts, since the game plays it until the next one.
        mod_count = len(installed_uuids.union(applied_uuids))
        changes_to_apply_count = len(applied_uuids.symmetric_difference(enabled_uuids))
        self.gameStateUpdated.emit(len(applied_uuids), mod_count, changes_to_apply_count)

    def _on_game_write_busy_changed(self):
        if self._refresh_pending and not game_write_state().busy:
            self.refreshMods()

    @pyqtSlot(str)
    def saveConflictPreferences(self, preferences_json):
        try:
            preferences = json.loads(preferences_json)
        except (json.JSONDecodeError, TypeError) as e:
            logger.error(f"Failed to parse conflict preferences: {e}")
            return

        logger.info(f"Saving {len(preferences)} conflict preferences")

        for pref in preferences:
            key = f"{pref['pck']}:{pref['file_id']}"
            self.conflict_preferences[key] = pref["winner_mod"]
            logger.info(f"{key} -> {pref['winner_mod']}")

        try:
            save_setting("conflict_preferences", self.conflict_preferences)
            logger.info("Conflict preferences saved to settings")
        except OSError as e:
            logger.error(f"Failed to save conflict preferences: {e}")

    @pyqtSlot()
    def applyResolvedMods(self):
        self._start_apply()

    @pyqtSlot()
    def applyMods(self):
        logger.info("Starting mod application...")
        if self._refuse_if_writing():
            return
        self.reload_settings()

        if not self.game_audio_dir or not Path(self.game_audio_dir).exists():
            logger.error("Game audio directory not set or doesn't exist")
            self.errorOccurred.emit(
                localized("Missing Directory"),
                localized("Game audio directory not set. Please configure it in settings first."),
            )
            return

        if not self.persistent_dir:
            logger.error("Persistent audio directory not set")
            self.errorOccurred.emit(
                localized("Missing Directory"),
                localized("Persistent audio directory not set. Please configure it in settings first."),
            )
            return

        try:
            mods = self.mod_package_manager.get_installed_mods()
            enabled_mods = [m for m in mods if m["enabled"]]
            logger.info(f"Found {len(enabled_mods)} enabled mod(s) out of {len(mods)} total")

            if not enabled_mods:
                logger.info("No mods enabled, will clean up modded PCK files...")

            conflicts = self.mod_package_manager.get_mod_conflicts_summary(self.game_audio_dir)
            if conflicts["conflicts"]:
                conflict_count = len(conflicts["conflicts"])
                logger.warning(f"{conflict_count} conflict(s) detected")
                for conflict in conflicts["conflicts"][:5]:
                    logger.info(f"- {conflict}")

                conflicts_with_prefs = []
                for conflict in conflicts["conflicts"]:
                    conflict_key = f"{conflict['pck']}:{conflict['file_id']}"
                    saved_winner = self.conflict_preferences.get(conflict_key)

                    if saved_winner and saved_winner != conflict["winner_mod"]:
                        if saved_winner in conflict["loser_mods"]:
                            logger.info(f"Restoring saved preference for {conflict_key}: {saved_winner}")
                            old_winner = conflict["winner_mod"]
                            conflict["loser_mods"].remove(saved_winner)
                            conflict["loser_mods"].append(old_winner)
                            conflict["winner_mod"] = saved_winner
                            conflict["saved_preference"] = saved_winner
                        else:
                            logger.info(f"Saved preference '{saved_winner}' no longer available for {conflict_key}, ignoring")
                            conflict["saved_preference"] = None
                    elif saved_winner:
                        conflict["saved_preference"] = saved_winner
                    else:
                        conflict["saved_preference"] = None

                    conflicts_with_prefs.append(conflict)

                if self.mod_creation_mode:
                    self.conflictsDetected.emit(conflicts_with_prefs)
                else:
                    mod_conflicts = conflicts.get("mod_conflicts", [])
                    for mod_conflict in mod_conflicts:
                        first_file = mod_conflict["files"][0] if mod_conflict["files"] else {}
                        first_key = f"{first_file.get('pck', '')}:{first_file.get('file_id', '')}"
                        saved = self.conflict_preferences.get(first_key)
                        if saved and saved in mod_conflict["mods"]:
                            mod_conflict["winner_mod"] = saved
                    self.modConflictsDetected.emit(mod_conflicts, conflicts_with_prefs)

                return
            else:
                logger.info("No conflicts detected")
                self.progressUpdate.emit(localized("Applying mods..."))

            self._start_apply()

        except Exception as e:
            logger.error(f"Failed to apply mods: {str(e)}")
            self._report_write_failure(e, localized("Failed to apply mods: %1", e))

    def _start_apply(self):
        game_audio_dir = self.game_audio_dir
        persistent_dir = self.persistent_dir
        mod_package_manager = self.mod_package_manager
        conflict_preferences = dict(self.conflict_preferences)

        def work():
            try:
                self.progressUpdate.emit(localized("Applying mods..."))

                def progress_callback(message, current, total):
                    logger.info(f"[{current}/{total}] {message}")
                    self.progressUpdate.emit(f"[{current}/{total}] {message}")

                summary = mod_package_manager.apply_mods(
                    game_audio_dir,
                    persistent_dir,
                    progress_callback,
                    conflict_preferences=conflict_preferences
                ) or {}

                skipped = summary.get("skipped_missing_original") or []
                if skipped:
                    logger.warning(f"{len(skipped)} PCK(s) skipped, original audio missing: {skipped}")
                    skipped_count = len(skipped)
                    if skipped_count == 1:
                        message = localized("Applied with warnings: 1 PCK skipped")
                    else:
                        message = localized("Applied with warnings: %1 PCKs skipped", skipped_count)
                    self.progressUpdate.emit(message)
                    self.applySucceeded.emit(message)
                    self.alertDialogRequested.emit(*alert_dialogs.original_audio_missing(skipped))
                else:
                    logger.info("Mods applied successfully!")
                    message = localized("Mods applied successfully!")
                    self.progressUpdate.emit(message)
                    self.applySucceeded.emit(message)

            except Exception as e:
                logger.error(f"Failed to apply mods: {str(e)}")
                self._report_write_failure(e, localized("Failed to apply mods: %1", e))

        self._start_write("apply", work)

    def _refuse_if_writing(self):
        return refuse_if_writing(self.alertDialogRequested.emit)

    def _start_write(self, name, work, refresh=False):
        # Every game-file write runs off the GUI thread and holds the game lock.
        # work() must only touch what it captured on the GUI thread and report through signals.
        self._workers.start_write(name, FunctionWorker(work), self.alertDialogRequested.emit, on_done=self.refreshMods if refresh else self._refresh_game_state)

    def _report_write_failure(self, error, fallback_message):
        dialog = alert_dialogs.write_failure(error)
        if dialog:
            self.alertDialogRequested.emit(*dialog)
        else:
            self.errorOccurred.emit("", fallback_message)

    @pyqtSlot(result=str)
    def getModLibraryPath(self):
        return str(self.mod_package_manager.mod_library_path)

    @pyqtSlot(str, result="QVariant")
    def getModInfo(self, mod_uuid):
        try:
            if mod_uuid not in self.mod_package_manager.mod_config.get(
                "installed_mods", {}
            ):
                logger.info(f"Mod not found: {mod_uuid}")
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

            gamebanana_url = metadata.get("gamebanana_download_url", "")
            if metadata.get("gamebanana_id"):
                gamebanana_section = "sounds" if metadata.get("gamebanana_item_type", "Sound") == "Sound" else "mods"
                gamebanana_url = f"https://gamebanana.com/{gamebanana_section}/{metadata['gamebanana_id']}"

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
                "gamebananaUrl": gamebanana_url,
            }

        except Exception as e:
            logger.exception(f"Error getting mod info: {e}")
            return None

    @pyqtSlot(str)
    def playSound(self, path):
        try:
            parsed = urlparse(path)
            if parsed.scheme == "file":
                path = url2pathname(parsed.path)
                if IS_WINDOWS and path.startswith("/"):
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
            logger.error(f"Playing the sound failed: {e}")

    @pyqtSlot(str)
    def exportMod(self, mod_uuid):
        if self._refuse_if_writing():
            return

        try:
            logger.info(f"Exporting mod: {mod_uuid}")

            installed_mods = self.mod_package_manager.get_installed_mods()
            mod_info = None
            for mod in installed_mods:
                if mod["uuid"] == mod_uuid:
                    mod_info = mod
                    break

            if not mod_info:
                logger.error(f"Mod {mod_uuid} not found in installed mods")
                self.errorOccurred.emit(localized("Error"), localized("Mod not found"))
                return

            metadata = mod_info["metadata"]
            mod_name = metadata.get("name", "Unknown")
            mod_version = metadata.get("version", "1.0.0")

            default_name = mod_name.replace(" ", "_") + "_v" + mod_version + app_config.MOD_FILE_EXT
            save_path = FileDialogs.get_save_file(
                localized("Export Mod as %1", app_config.MOD_FILE_EXT),
                filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.APP_SHORT_NAME, app_config.MOD_FILE_EXT),
                remember_key="save_mod",
                default_filename=default_name,
            )

            if not save_path:
                logger.info("Export cancelled by user")
                return

            if not save_path.lower().endswith(app_config.MOD_FILE_EXT.lower()):
                save_path += app_config.MOD_FILE_EXT

            mod_dir = self.mod_package_manager.mods_dir / mod_uuid
            if not mod_dir.exists():
                self.errorOccurred.emit(localized("Error"), localized("Mod files not found"))
                return

            metadata_path = mod_dir / "metadata.json"
            if not metadata_path.exists():
                self.errorOccurred.emit(localized("Error"), localized("Mod metadata not found"))
                return

            with open(metadata_path, "r", encoding="utf-8") as f:
                full_metadata = json.load(f)

            thumbnail_path = None
            if "thumbnail" in full_metadata:
                thumbnail_file = mod_dir / full_metadata["thumbnail"]
                if thumbnail_file.exists():
                    thumbnail_path = str(thumbnail_file)

            # A music editor mod can carry only HIRC edits, with no audio to look for.
            wem_dir = mod_dir / "wem_files"
            if full_metadata.get("replacements") and not wem_dir.exists():
                self.errorOccurred.emit(localized("Error"), localized("Mod audio files not found"))
                return

            current_replacements = {}
            for pck_name, bnks in full_metadata.get("replacements", {}).items():
                current_replacements[pck_name] = {}
                for bnk_key, files in bnks.items():
                    if bnk_key == "direct":
                        bnk_id = None
                        sub_dir = wem_dir / "direct"
                    else:
                        bnk_id_str = bnk_key[:-len(".bnk")] if bnk_key.endswith(".bnk") else bnk_key
                        try:
                            bnk_id = int(bnk_id_str)
                        except ValueError:
                            bnk_id = bnk_id_str
                        sub_dir = wem_dir / str(bnk_id)
                    for file_id, replacement in files.items():
                        # A migrated entry keeps its original wem_files/<bnk_id>/ location even when its target pck changed.
                        relative_path = replacement.get("wem_file", "")
                        wem_file = mod_dir / relative_path if relative_path else sub_dir / f"{file_id}.wem"
                        if not wem_file.exists():
                            continue
                        key = replacement_key(bnk_id, file_id)
                        entry = {
                            "wem_path": str(wem_file),
                            "sound_name": replacement.get("sound_name", ""),
                            "lang_id": replacement.get("lang_id", 0),
                            "bnk_id": bnk_id,
                            "file_type": replacement.get("file_type", "wem"),
                        }
                        for audio_key in _AUDIO_SETTING_KEYS:
                            if audio_key in replacement:
                                entry[audio_key] = replacement[audio_key]
                        # HIRC-editor mods add a new WEM id; keep the flag or apply won't guard the add.
                        if replacement.get("is_add"):
                            entry["is_add"] = True
                        current_replacements[pck_name][key] = entry

            export_metadata = {
                "name": full_metadata.get("name", "Unknown"),
                "author": full_metadata.get("author", "Unknown"),
                "version": full_metadata.get("version", "1.0.0"),
                "description": full_metadata.get("description", "")
            }

            mod_package_manager = self.mod_package_manager
            hirc_patches = full_metadata.get("hirc_patches")
            hirc_playlist_patches = full_metadata.get("hirc_playlist_patches")
            hirc_object_patches = full_metadata.get("hirc_object_patches")
            hirc_node_prop_patches = full_metadata.get("hirc_node_prop_patches")
            hirc_switch_edits = full_metadata.get("hirc_switch_edits")
            hirc_bnk_edits = full_metadata.get("hirc_bnk_edits")
            hirc_editor_draft = full_metadata.get("hirc_editor_draft")

            def work():
                try:
                    self.progressUpdate.emit(localized("Exporting %1...", mod_name))
                    mod_package_manager.create_mod_package(
                        save_path,
                        export_metadata,
                        current_replacements,
                        thumbnail_path,
                        hirc_patches=hirc_patches,
                        hirc_playlist_patches=hirc_playlist_patches,
                        hirc_object_patches=hirc_object_patches,
                        hirc_node_prop_patches=hirc_node_prop_patches,
                        hirc_switch_edits=hirc_switch_edits,
                        hirc_bnk_edits=hirc_bnk_edits,
                        hirc_editor_draft=hirc_editor_draft,
                    )
                    logger.info(f"Mod exported successfully to: {save_path}")
                    self.progressUpdate.emit(localized("Mod exported to %1", Path(save_path).name))
                except Exception as e:
                    logger.exception(f"Failed to export mod: {str(e)}")
                    self.errorOccurred.emit("", localized("Failed to export mod: %1", e))

            # The export reads the mod library, so it holds the game lock like a write.
            # Otherwise a Remove could delete the mod's files halfway through.
            self._start_write("export", work)

        except Exception as e:
            logger.exception(f"Failed to export mod: {str(e)}")
            self.errorOccurred.emit("", localized("Failed to export mod: %1", e))
