from pathlib import Path

from PyQt6.QtCore import Q_ARG, QMetaObject, QObject, Qt, QTimer
from PyQt6.QtWidgets import QApplication

import src.games.app_config as app_config
from src.games.app_config import APP_NAME, switch_active_game
from src.games.game_registry import (
    DEFAULT_GAME_ID,
    build_audio_paths,
    detect_game_id_from_path,
    extract_game_data_dir_from_audio_path,
    get_audio_settings_keys,
    get_game,
    is_valid_game_data_dir,
    normalize_game_data_dir,
)
from src.gui import alert_dialogs
from src.gui.bridges.base_worker import game_lock_holder
from src.gui.file_dialogs import FileDialogs
from src.settings.config_manager import (
    get_custom_mod_library_root,
    get_custom_mod_library_settings_key,
    get_game_mod_library_dir,
    get_settings_file,
    load_settings,
    normalize_game_id,
    save_setting,
    save_settings,
)
from src.system.localization import localized
from src.system.logger import get_logger

logger = get_logger(__name__)


class SettingsConnector:
    _settings_target_game_id = None
    _pending_bridge_reload = None
    _bridge_reload_running = False

    @staticmethod
    def _blocking_write():
        # A game-file write blocks a switch, which would swap the managers that write is still using.
        return game_lock_holder()

    def _set_root_active_game_props(self, game_id):
        if not self.root:
            return
        switch_active_game(game_id)
        game = get_game(game_id)

        # Updating context properties refreshes every QML binding globally.
        root_context = self.engine.rootContext()
        root_context.setContextProperty("gameName", game.display_name)
        root_context.setContextProperty("gameShort", game.short_label)
        root_context.setContextProperty("gameDataFolder", game.data_dir_name)
        root_context.setContextProperty("modFileExt", app_config.MOD_FILE_EXT)
        root_context.setContextProperty("modFileExtUpper", app_config.MOD_FILE_EXT_UPPER)
        root_context.setContextProperty("appFullName", app_config.APP_FULL_NAME)

        self.root.setProperty("activeGameShort", game.short_label)
        self.root.setProperty("activeGameName", game.display_name)
        self.root.setProperty("activeModFileExt", app_config.MOD_FILE_EXT)
        self.root.setProperty("activeModFileExtUpper", app_config.MOD_FILE_EXT_UPPER)
        self.root.setProperty("activeAppFullName", app_config.APP_FULL_NAME)

        if getattr(self, "settings_page", None):
            self.settings_page.setProperty("gameDataFolderName", game.data_dir_name)
        if getattr(self, "welcome_dialog", None):
            self.welcome_dialog.setProperty("gameDataFolderName", game.data_dir_name)
        if getattr(self, "ui_theme_bridge", None):
            self.ui_theme_bridge.set_theme_for_game(game_id)

    def _get_selected_or_detected_game_id(self, preferred_path=""):
        detected = detect_game_id_from_path(preferred_path, default=None) if preferred_path else None
        if detected:
            return normalize_game_id(detected)
        settings = load_settings()
        return normalize_game_id(settings.get("selected_game", DEFAULT_GAME_ID))

    def _switch_selected_game(self, target_game_id):
        settings = load_settings()
        target_game_id = normalize_game_id(target_game_id)
        settings["selected_game"] = target_game_id

        game_audio_key, persistent_audio_key = get_audio_settings_keys(target_game_id)
        game_data_dir = self._get_saved_game_data_dir(settings, target_game_id)
        if game_data_dir and is_valid_game_data_dir(game_data_dir):
            audio_dir, persistent_dir = build_audio_paths(target_game_id, game_data_dir)
            settings[game_audio_key] = str(audio_dir)
            settings[persistent_audio_key] = str(persistent_dir)
            settings["game_audio_dir"] = str(audio_dir)
            settings["persistent_audio_dir"] = str(persistent_dir)
        else:
            game_data_dir = ""
            settings["game_audio_dir"] = ""
            settings["persistent_audio_dir"] = ""

        custom_mods_dir = self._get_custom_mods_dir_for_game(settings, target_game_id)

        save_settings(settings)

        if self.settings_page:
            self.settings_page.setProperty(
                "defaultModsDirectory", str(get_game_mod_library_dir(target_game_id))
            )
            self.settings_page.setModsDirectory(custom_mods_dir or "")
            self.settings_page.setGameDirectory(game_data_dir)

        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page,
                "setGameDirectory",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", game_data_dir),
            )

        self._set_root_active_game_props(target_game_id)

        if getattr(self, "hirc_editor_bridge", None) is not None:
            try:
                self.hirc_editor_bridge.unloadAll()
            except Exception as e:
                logger.warning(f"[Settings] HIRC Editor unload failed: {e}")

        self._request_bridge_reload(target_game_id, game_data_dir)

        return target_game_id, game_data_dir

    def _reload_bridges_for_game(self, target_game_id, game_data_dir):
        try:
            if self.audio_browser_bridge:
                if game_data_dir:
                    self.audio_browser_bridge.loadFromSettings()
                else:
                    self.audio_browser_bridge.cancel_indexing()
                    self.audio_browser_bridge.treeCleared.emit()
                    self.audio_browser_bridge.languageTabsReady.emit([])
                    self.audio_browser_bridge.statusUpdate.emit(
                        localized("No game directory configured. Set it in Settings.")
                    )
            if self.mod_manager_bridge:
                self.mod_manager_bridge.reload_settings()
                self.mod_manager_bridge.refreshMods()
            if self.gamebanana_bridge:
                self.gamebanana_bridge.set_active_game(target_game_id, reload=False)
                if self.gamebanana_page:
                    QMetaObject.invokeMethod(
                        self.gamebanana_page,
                        "reloadForActiveGame",
                        Qt.ConnectionType.QueuedConnection,
                    )
                else:
                    self.gamebanana_bridge.refresh()
            hirc_editor_active = bool(self.root.property("hircEditorTabShown")) if self.root else False
            if hirc_editor_active and getattr(self, "hirc_editor_bridge", None) is not None and game_data_dir:
                QMetaObject.invokeMethod(self.hirc_editor_bridge, "refresh", Qt.ConnectionType.QueuedConnection)
        except Exception as e:
            logger.error(f"[Settings] Background game switch error: {e}")

    def on_select_game_requested(self, game_id):
        target = normalize_game_id(game_id)
        current = normalize_game_id(
            load_settings().get("selected_game", DEFAULT_GAME_ID)
        )
        if target == current:
            return
        # A switch already in flight is not queued: its synchronous half would run again on top.
        if self._bridge_reload_running or self._pending_bridge_reload is not None:
            return
        # A switch rebinds app_config and swaps the bridge managers, which a running write still reads.
        if self._blocking_write() is not None:
            self.show_alert_dialog(*alert_dialogs.write_in_progress())
            return
        self._apply_game_switch(target)

    def _apply_game_switch(self, target_game_id):
        try:
            if self.audio_browser_bridge:
                self.audio_browser_bridge.cancel_indexing()

            active_game_id, game_data_dir = self._switch_selected_game(target_game_id)
            active_game = get_game(active_game_id)
            self._set_settings_target_game(active_game_id)

            message = localized("Active game: %1", active_game.display_name)
            if not game_data_dir:
                message += "\n" + localized("No folder configured for this game yet. Set it in Settings.")

            self.show_success_toast(message)
        except Exception as e:
            logger.error(f"[Settings] Failed to swap active game: {e}")
            self.show_error_toast("", localized("Failed to swap game: %1", e))

    def _request_bridge_reload(self, target_game_id, game_data_dir):
        # Single-flight: never run two bridge reloads at once.
        # Deferred one turn so the synchronous half of the switch repaints first.
        self._pending_bridge_reload = (target_game_id, game_data_dir)
        if not self._bridge_reload_running:
            self._set_game_switch_busy(True)
            QTimer.singleShot(0, self._start_bridge_reload)

    def _start_bridge_reload(self):
        # Deliberately on the GUI thread: this calls bridge slots that start their own workers.
        # A worker born on another thread cannot be parented to its registry and is freed mid-run.
        if self._pending_bridge_reload is None:
            self._set_game_switch_busy(False)
            return
        if game_lock_holder() is not None:
            QTimer.singleShot(30, self._start_bridge_reload)
            return
        target_game_id, game_data_dir = self._pending_bridge_reload
        self._pending_bridge_reload = None
        self._bridge_reload_running = True
        try:
            self._reload_bridges_for_game(target_game_id, game_data_dir)
        finally:
            self._bridge_reload_running = False
        self._set_game_switch_busy(False)

    def _set_game_switch_busy(self, busy: bool):
        # Gates the game selector for as long as the reload owns the GUI thread.
        if self.root:
            self.root.setProperty("gameSwitchInProgress", busy)

    def _store_game_data_dir_settings(
        self, settings, game_data_dir, target_game_id, set_active=False
    ):
        if not game_data_dir or not target_game_id:
            return None

        normalized = normalize_game_data_dir(game_data_dir)
        if not is_valid_game_data_dir(normalized):
            return None

        game_id = normalize_game_id(target_game_id)
        expected_data_dir_name = get_game(game_id).data_dir_name
        if normalized.name != expected_data_dir_name:
            return None

        game_audio_key, persistent_audio_key = get_audio_settings_keys(game_id)
        audio_dir, persistent_dir = build_audio_paths(game_id, normalized)
        settings[game_audio_key] = str(audio_dir)
        settings[persistent_audio_key] = str(persistent_dir)

        if set_active:
            settings["selected_game"] = game_id
            # Keep legacy keys for backward compatibility with current bridges.
            settings["game_audio_dir"] = str(audio_dir)
            settings["persistent_audio_dir"] = str(persistent_dir)

        return game_id

    def _get_saved_game_data_dir(self, settings, game_id):
        game_audio_key, _ = get_audio_settings_keys(game_id)
        audio_dir = settings.get(game_audio_key, "")
        if not audio_dir and game_id == DEFAULT_GAME_ID:
            audio_dir = settings.get("game_audio_dir", "")
        return extract_game_data_dir_from_audio_path(audio_dir)

    def _set_settings_target_game(self, game_id, settings=None):
        target = normalize_game_id(game_id)
        self._settings_target_game_id = target
        if not self.settings_page:
            return target
        if settings is None:
            settings = load_settings()
        saved_dir = self._get_saved_game_data_dir(settings, target) or ""
        game = get_game(target)
        self.settings_page.setProperty("gameDataFolderName", game.data_dir_name)
        self.settings_page.setProperty("targetGameId", target)
        self.settings_page.setGameDirectory(saved_dir)
        return target

    def on_settings_target_game_changed(self, game_id):
        self._set_settings_target_game(game_id)

    @staticmethod
    def _get_custom_mods_dir_for_game(settings, game_id):
        # Thin wrapper around the single source of truth in config_manager so the UI display matches what ModPackageManager / ModManagerBridge resolve.
        return get_custom_mod_library_root(game_id, settings=settings)

    def _connect_settings(self):
        self.settings_page = self.root.findChild(QObject, "settingsPage")
        if not self.settings_page:
            return

        self.settings_page.browseGameDirectoryRequested.connect(self.on_browse_game_dir)
        self.settings_page.autoDetectRequested.connect(self.on_auto_detect)
        self.settings_page.browseModsDirectoryRequested.connect(self.on_browse_mods_dir)
        self.settings_page.resetModsDirectoryRequested.connect(self.on_reset_mods_dir)
        self.settings_page.saveSettingsRequested.connect(self.on_save_settings)
        self.settings_page.targetGameChangeRequested.connect(self.on_settings_target_game_changed)

        self.settings_page.modCreationModeToggled.connect(
            self.mod_manager_bridge.setModCreationMode
        )
        self.settings_page.checkAudioToolsRequested.connect(
            self.mod_manager_bridge.checkAudioToolsInstalled
        )
        self.settings_page.runAudioToolsSetupRequested.connect(
            self.mod_manager_bridge.runAudioToolsSetup
        )
        self.settings_page.languageChangeRequested.connect(self.on_language_changed)
        self.settings_page.uiScaleSelected.connect(self.on_ui_scale_changed)
        self.settings_page.hircEditorToggled.connect(self.on_hirc_editor_toggled)
        self.settings_page.autoCheckUpdatesToggled.connect(
            self.on_auto_check_updates_toggled
        )
        self.root.selectGameRequested.connect(self.on_select_game_requested)

        self.mod_manager_bridge.modCreationModeChanged.connect(
            self.on_mod_creation_mode_changed
        )
        self.mod_manager_bridge.audioToolsStatusChanged.connect(
            self.on_audio_tools_status_changed
        )
        self.mod_manager_bridge.audioToolsSetupSuccess.connect(
            self.on_audio_tools_setup_success
        )
        self.mod_manager_bridge.modInstallSuccess.connect(self.show_success_dialog)
        self.mod_manager_bridge.conflictsDetected.connect(
            self.on_conflicts_detected
        )
        self.mod_manager_bridge.modConflictsDetected.connect(
            self.on_mod_conflicts_detected
        )

        self.load_settings_to_ui()
        logger.info(f"[{APP_NAME}] Settings page connected")

    def _connect_welcome_dialog(self):
        self.welcome_dialog = self.root.findChild(QObject, "welcomeDialog")
        if not self.welcome_dialog:
            logger.warning(f"[{APP_NAME}] WARNING: Welcome dialog not found!")
            return

        self.welcome_dialog.modeSelected.connect(self.on_welcome_mode_selected)
        self.welcome_dialog.gameSelected.connect(self.on_welcome_game_selected)
        self.welcome_dialog.browseGameDirectoryRequested.connect(self.on_welcome_browse_game_dir)
        self.welcome_dialog.autoDetectRequested.connect(self.on_welcome_auto_detect)
        self.welcome_dialog.checkAudioToolsRequested.connect(
            self.mod_manager_bridge.checkAudioToolsInstalled
        )
        self.welcome_dialog.runAudioToolsSetupRequested.connect(
            self.mod_manager_bridge.runAudioToolsSetup
        )

        self.mod_manager_bridge.audioToolsStatusChanged.connect(
            self.on_welcome_audio_tools_status_changed
        )

        self.welcome_dialog.welcomeLanguageChanged.connect(self.on_language_changed)

        if hasattr(self.welcome_dialog, 'startTutorialRequested'):
            self.welcome_dialog.startTutorialRequested.connect(self.on_start_tutorial)

        settings = load_settings()
        selected_game = normalize_game_id(
            settings.get("selected_game", DEFAULT_GAME_ID)
        )
        self._set_root_active_game_props(selected_game)

        logger.info(f"[{APP_NAME}] Welcome dialog connected")

    def load_settings_to_ui(self):
        settings = load_settings()
        selected_game = normalize_game_id(
            settings.get("selected_game", DEFAULT_GAME_ID)
        )
        game_audio_key, _ = get_audio_settings_keys(selected_game)
        existing_audio_dir = settings.get(game_audio_key, "") or settings.get(
            "game_audio_dir", ""
        )
        selected_data_dir = extract_game_data_dir_from_audio_path(
            existing_audio_dir
        )

        mod_creation_mode = settings.get("mod_creation_mode", False)
        self.root.setProperty("modCreationEnabled", mod_creation_mode)
        self.settings_page.setProperty("modCreationEnabled", mod_creation_mode)

        enable_gb_thumbnails = settings.get("enable_gb_thumbnails", False)
        self.settings_page.setProperty("gameBananaThumbnailsEnabled", enable_gb_thumbnails)

        horizontal_game_swap = settings.get("horizontal_game_swap", False)
        self.settings_page.setProperty("horizontalGameSwapEnabled", horizontal_game_swap)
        self.root.setProperty("horizontalGameSwapEnabled", horizontal_game_swap)

        gb_page = self.root.findChild(QObject, "gameBananaPage")
        if gb_page:
            gb_page.setProperty("gameBananaThumbnailsEnabled", enable_gb_thumbnails)

        hide_gb_thumbnail_warning = settings.get("hide_gb_thumbnail_warning", False)
        self.settings_page.setProperty("gameBananaThumbnailWarningHidden", hide_gb_thumbnail_warning)

        hirc_editor_enabled = bool(settings.get("hirc_editor_enabled", False))
        self.settings_page.setProperty("hircEditorEnabled", hirc_editor_enabled)
        self.root.setProperty("hircEditorTabEnabled", hirc_editor_enabled)

        self.settings_page.setProperty(
            "autoCheckUpdatesEnabled", bool(settings.get("auto_check_updates", True))
        )

        # The bridge probes Linux PATH internally; safe to call unconditionally.
        self.mod_manager_bridge.checkAudioToolsInstalled()

        if selected_data_dir:
            self.settings_page.setGameDirectory(selected_data_dir)
        self._set_root_active_game_props(selected_game)
        self._set_settings_target_game(selected_game, settings=settings)

        self.settings_page.setProperty(
            "defaultModsDirectory", str(get_game_mod_library_dir(selected_game))
        )
        custom_mods_dir = self._get_custom_mods_dir_for_game(settings, selected_game)
        if custom_mods_dir:
            self.settings_page.setModsDirectory(custom_mods_dir)

        saved_lang = settings.get("language", "en")
        self.settings_page.setProperty("currentLanguage", saved_lang)

        saved_scale = settings.get("ui_scale", 1.0)
        self.settings_page.setProperty("uiScale", saved_scale)

    def on_language_changed(self, lang_code):
        self.translation_bridge.changeLanguage(lang_code)

        if self.settings_page:
            self.settings_page.setProperty("currentLanguage", lang_code)

        try:
            save_setting("language", lang_code)
            logger.info(f"[{APP_NAME}] Language changed to: {lang_code}")
        except OSError as e:
            logger.error(f"[{APP_NAME}] Error saving language preference: {e}")

    def on_auto_check_updates_toggled(self, enabled):
        enabled = bool(enabled)
        if self.settings_page:
            self.settings_page.setProperty("autoCheckUpdatesEnabled", enabled)
        try:
            save_setting("auto_check_updates", enabled)
            logger.info(f"[{APP_NAME}] Automatic update check toggled: {enabled}")
        except OSError as e:
            logger.error(f"[{APP_NAME}] Error saving update check preference: {e}")

    def on_hirc_editor_toggled(self, enabled):
        enabled = bool(enabled)
        self.root.setProperty("hircEditorTabEnabled", enabled)
        if self.settings_page:
            self.settings_page.setProperty("hircEditorEnabled", enabled)
        try:
            save_setting("hirc_editor_enabled", enabled)
            logger.info(f"[{APP_NAME}] HIRC Editor toggled: {enabled}")
        except OSError as e:
            logger.error(f"[{APP_NAME}] Error saving HIRC Editor preference: {e}")
        self.scan_hirc_editor_if_its_tab_shows()

    def scan_hirc_editor_if_its_tab_shows(self):
        if not self.root.property("hircEditorTabShown") or getattr(self, "hirc_editor_bridge", None) is None:
            return
        try:
            QMetaObject.invokeMethod(self.hirc_editor_bridge, "ensureMusicScanned", Qt.ConnectionType.QueuedConnection)
        except Exception as e:
            logger.warning(f"[{APP_NAME}] HIRC Editor refresh failed: {e}")

    def on_ui_scale_changed(self, scale):
        try:
            save_setting("ui_scale", scale)
            logger.info(f"[{APP_NAME}] UI scale changed to: {scale}")
            self.show_success_toast(localized("UI scale saved. Restart to apply."))
        except Exception as e:
            logger.error(f"[{APP_NAME}] Error saving UI scale: {e}")

    def on_mod_creation_mode_changed(self, enabled):
        # The HIRC Editor tab shows only in mod creation mode, so turning the mode on can show it.
        hirc_editor_tab_was_shown = bool(self.root.property("hircEditorTabShown"))
        self.root.setProperty("modCreationEnabled", enabled)

        if self.settings_page:
            self.settings_page.setProperty("modCreationEnabled", enabled)
        if not hirc_editor_tab_was_shown:
            self.scan_hirc_editor_if_its_tab_shows()

    def on_audio_tools_status_changed(self, installed):
        logger.info(f"[{APP_NAME}] on_audio_tools_status_changed called: installed={installed}")
        if self.settings_page:
            logger.info(f"[{APP_NAME}] Setting audioToolsInstalled={installed}, isInstallingAudioTools=False")
            self.settings_page.setProperty("audioToolsInstalled", installed)
            self.settings_page.setProperty("isInstallingAudioTools", False)
            logger.info(f"[{APP_NAME}] Properties set successfully")
        else:
            logger.warning(f"[{APP_NAME}] WARNING: settings_page is None!")

    def on_audio_tools_setup_success(self, title, message):
        if self.audio_browser_bridge:
            self.audio_browser_bridge.refresh_audio_tools()
        self.show_success_dialog(title, message)

    def on_browse_game_dir(self):
        current = self.settings_page.property("gameDirectory")
        start_dir = current if current and Path(current).exists() else str(Path.home())
        game_id = self._settings_target_game_id or self._get_selected_or_detected_game_id(current or "")
        game_data_folder = get_game(game_id).data_dir_name

        dirname = FileDialogs.get_directory(
            localized("Select %1 Folder", game_data_folder), start_dir
        )

        if dirname:
            selected_path = normalize_game_data_dir(dirname)
            if not is_valid_game_data_dir(selected_path) or selected_path.name != game_data_folder:
                self.show_alert_dialog(localized("Invalid Directory"), localized("Please select the %1 folder.\n\nThis folder should contain 'StreamingAssets' and other game data folders.", game_data_folder))
                return

            self.settings_page.setGameDirectory(str(selected_path))

    def on_browse_mods_dir(self):
        current = self.settings_page.property("modsDirectory")
        start_dir = current if current and Path(current).exists() else str(Path.home())

        dirname = FileDialogs.get_directory(
            localized("Select Mods Directory"), start_dir
        )

        if dirname:
            self.settings_page.setModsDirectory(dirname)

    def on_reset_mods_dir(self):
        self.settings_page.setModsDirectory("")

    def on_auto_detect(self):
        if self._app_workers.is_running("auto_detect"):
            return

        if self.settings_page:
            self.settings_page.setProperty("isAutoDetecting", True)

        game_id = self._settings_target_game_id or self._get_selected_or_detected_game_id(
            self.settings_page.property("gameDirectory") if self.settings_page else ""
        )
        game = get_game(game_id)

        from src.gui.application import AutoDetectWorker
        worker = AutoDetectWorker(
            install_dir_name=game.install_dir_name,
            data_dir_name=game.data_dir_name,
        )
        worker.found.connect(self.on_auto_detect_found_settings)
        worker.notFound.connect(self.on_auto_detect_not_found_settings)
        self._app_workers.start("auto_detect", worker)

    def on_auto_detect_found_settings(self, game_data_dir):
        if self.settings_page:
            self.settings_page.setProperty("isAutoDetecting", False)
            self.settings_page.setGameDirectory(game_data_dir)

        self.show_success_toast(localized("Found game directory:\n%1", game_data_dir))

    def on_auto_detect_not_found_settings(self):
        if self.settings_page:
            self.settings_page.setProperty("isAutoDetecting", False)
        game_id = self._settings_target_game_id or self._get_selected_or_detected_game_id(
            self.settings_page.property("gameDirectory") if self.settings_page else ""
        )
        game_data_folder = get_game(game_id).data_dir_name

        self.show_alert_dialog(localized("Not Found"), localized("Could not auto-detect game directory.\n\nPlease select the %1 folder manually using the Browse button.", game_data_folder))

    def on_save_settings(self, game_path):
        logger.info(f"[Settings] Saving settings with game path: {game_path}")
        # Saving swaps the bridge managers and can switch game, which a running write still reads.
        if self._blocking_write() is not None:
            self.show_alert_dialog(*alert_dialogs.write_in_progress())
            return

        mod_creation_mode = self.settings_page.property("modCreationEnabled")
        enable_gb_thumbnails = self.settings_page.property("gameBananaThumbnailsEnabled")
        horizontal_game_swap = self.settings_page.property("horizontalGameSwapEnabled")
        hide_gb_thumbnail_warning = self.settings_page.property("gameBananaThumbnailWarningHidden")
        custom_mods_dir = self.settings_page.property("modsDirectory") or ""

        settings = load_settings()
        settings["mod_creation_mode"] = mod_creation_mode
        settings["enable_gb_thumbnails"] = enable_gb_thumbnails
        settings["horizontal_game_swap"] = horizontal_game_swap
        settings["hide_gb_thumbnail_warning"] = hide_gb_thumbnail_warning
        self.root.setProperty("horizontalGameSwapEnabled", horizontal_game_swap)
        current_game = normalize_game_id(
            settings.get("selected_game", DEFAULT_GAME_ID)
        )
        custom_mods_key = get_custom_mod_library_settings_key(current_game)
        settings[custom_mods_key] = custom_mods_dir
        if current_game == DEFAULT_GAME_ID:
            settings["custom_mod_library_dir"] = custom_mods_dir

        gb_page = self.root.findChild(QObject, "gameBananaPage")
        if gb_page:
            gb_page.setProperty("gameBananaThumbnailsEnabled", bool(enable_gb_thumbnails))
        target_game_id = self._settings_target_game_id or current_game
        saved_game = self._store_game_data_dir_settings(
            settings, game_path, target_game_id, set_active=True
        )
        if saved_game:
            current_game = saved_game
            custom_mods_key = get_custom_mod_library_settings_key(current_game)
            settings[custom_mods_key] = custom_mods_dir
            if current_game == DEFAULT_GAME_ID:
                settings["custom_mod_library_dir"] = custom_mods_dir
            logger.info(f"[Settings] Active game saved: {saved_game}")
        elif game_path:
            expected_folder = get_game(target_game_id).data_dir_name
            self.show_alert_dialog(localized("Invalid Directory"), localized("The selected folder does not match the chosen game (%1). Pick the '%2' folder or switch to a different game tab.", get_game(target_game_id).display_name, expected_folder))
        elif "selected_game" not in settings:
            settings["selected_game"] = DEFAULT_GAME_ID
        logger.info(f"[Settings] Mod Creation Mode: {mod_creation_mode}")
        logger.info(f"[Settings] Custom mods dir: {custom_mods_dir or '(default)'}")

        try:
            save_settings(settings)
            logger.info(f"[Settings] Settings saved to: {get_settings_file()}")

            self.show_success_toast(localized("Settings have been saved successfully!"))

            if self.mod_manager_bridge:
                logger.info("[Settings] Reloading mod manager with new paths...")
                self.mod_manager_bridge.reload_settings()
                self.mod_manager_bridge.refreshMods()

            active_game = normalize_game_id(
                settings.get("selected_game", DEFAULT_GAME_ID)
            )
            self._set_root_active_game_props(active_game)
            self._set_settings_target_game(active_game, settings=settings)
            active_data_dir = self._get_saved_game_data_dir(settings, active_game)
            if active_data_dir and self.audio_page:
                QMetaObject.invokeMethod(
                    self.audio_page,
                    "setGameDirectory",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG("QVariant", active_data_dir),
                )
            if active_data_dir and self.audio_browser_bridge:
                self.audio_browser_bridge.scanLanguageFolders(active_data_dir)

        except Exception as e:
            logger.error(f"[Settings] ERROR: Failed to save settings: {e}")
            self.show_alert_dialog(localized("Error"), localized("Failed to save settings:\n\n%1", e))

    def check_first_launch(self):
        try:
            if not get_settings_file().exists():
                logger.info(f"[{APP_NAME}] First launch detected - showing welcome dialog")
                QMetaObject.invokeMethod(
                    self.root,
                    "showWelcomeDialog",
                    Qt.ConnectionType.QueuedConnection,
                )
                return True
            else:
                logger.info(f"[{APP_NAME}] Settings file exists, skipping welcome dialog")
                return False
        except Exception as e:
            logger.error(f"[{APP_NAME}] Error checking first launch: {e}")
            return False

    def on_welcome_game_selected(self, game_id):
        game_id = normalize_game_id(game_id)
        logger.info(f"[{APP_NAME}] User selected game: {game_id}")
        if self._blocking_write() is not None:
            self.show_alert_dialog(*alert_dialogs.write_in_progress())
            return
        self._set_root_active_game_props(game_id)
        if self.welcome_dialog:
            game = get_game(game_id)
            self.welcome_dialog.setProperty(
                "currentGameDisplayName", game.display_name
            )

    def on_welcome_mode_selected(self, mode):
        logger.info(f"[{APP_NAME}] User selected mode: {mode}")
        if self._blocking_write() is not None:
            self.show_alert_dialog(*alert_dialogs.write_in_progress())
            return

        try:
            settings = load_settings()
            settings["mod_creation_mode"] = (mode == "maker")
            settings["first_launch_complete"] = True

            # QML var properties arrive as QJSValue; call toVariant() first.
            selected_games = []
            game_dirs_map = {}
            if self.welcome_dialog:
                selected_games_value = self.welcome_dialog.property("selectedGames")
                if hasattr(selected_games_value, "toVariant"):
                    selected_games_value = selected_games_value.toVariant()
                selected_games = list(selected_games_value) if selected_games_value else []
                game_directories_value = self.welcome_dialog.property("gameDirectories")
                if hasattr(game_directories_value, "toVariant"):
                    game_directories_value = game_directories_value.toVariant()
                game_dirs_map = dict(game_directories_value) if game_directories_value else {}

            # Primary = the game currently shown in the dialog (the last one configured), not the first clicked.
            # Using selectedGames[0] made the app swap game right as the tutorial started.
            current_game = self.welcome_dialog.property("selectedGame") if self.welcome_dialog else ""
            if current_game:
                primary_game = normalize_game_id(current_game)
            else:
                primary_game = normalize_game_id(selected_games[0]) if selected_games else None
            if primary_game:
                settings["selected_game"] = primary_game

            for game_id in selected_games:
                game_id = normalize_game_id(game_id)
                gdir = game_dirs_map.get(game_id, "")
                if gdir:
                    is_primary = (game_id == primary_game)
                    self._store_game_data_dir_settings(
                        settings, gdir, game_id, set_active=is_primary
                    )

            active_game_id = primary_game or normalize_game_id(
                settings.get("selected_game", DEFAULT_GAME_ID)
            )
            game_dir = self._get_saved_game_data_dir(settings, active_game_id)
            self._set_root_active_game_props(active_game_id)

            save_settings(settings)

            mod_creation = (mode == "maker")
            self.root.setProperty("modCreationEnabled", mod_creation)
            if self.settings_page:
                self.settings_page.setProperty("modCreationEnabled", mod_creation)
                if game_dir:
                    self.settings_page.setGameDirectory(game_dir)

            if game_dir and self.audio_page:
                QMetaObject.invokeMethod(
                    self.audio_page, "setGameDirectory",
                    Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", game_dir),
                )
                if self.audio_browser_bridge:
                    self.audio_browser_bridge.scanLanguageFolders(game_dir)

            self.mod_manager_bridge.setModCreationMode(mod_creation)

            if game_dir:
                self.mod_manager_bridge.reload_settings()
                self.mod_manager_bridge.refreshMods()

            self.show_success_toast(localized("Welcome setup complete! Settings have been saved."))

        except Exception as e:
            logger.error(f"[{APP_NAME}] Error saving welcome mode: {e}")
            self.show_error_toast("", localized("Error saving settings: %1", e))

    def on_start_tutorial(self):
        logger.info(f"[{APP_NAME}] Starting tutorial...")
        self.root.setProperty("tutorialActive", True)
        QMetaObject.invokeMethod(
            self.root,
            "showTutorial",
            Qt.ConnectionType.QueuedConnection,
        )

    def on_welcome_browse_game_dir(self):
        logger.info(f"[{APP_NAME}] Welcome browse button clicked!")
        current = self.welcome_dialog.property("gameDirectory")
        start_dir = current if current and Path(current).exists() else str(Path.home())
        welcome_game = self.welcome_dialog.property("selectedGame") if self.welcome_dialog else ""
        if welcome_game:
            game_id = normalize_game_id(welcome_game)
        else:
            game_id = self._get_selected_or_detected_game_id(current or "")
        game_data_folder = get_game(game_id).data_dir_name

        was_visible = self.welcome_dialog.property("visible")
        if was_visible:
            self.welcome_dialog.setProperty("visible", False)
            QApplication.processEvents()

        dirname = FileDialogs.get_directory(
            localized("Select %1 Folder", game_data_folder), start_dir
        )

        if was_visible:
            self.welcome_dialog.setProperty("visible", True)

        if dirname:
            selected_path = normalize_game_data_dir(dirname)
            if not is_valid_game_data_dir(selected_path):
                self.show_alert_dialog(localized("Invalid Directory"), localized("Please select the %1 folder.\n\nThis folder should contain 'StreamingAssets' and other game data folders.", game_data_folder))
                return

            QMetaObject.invokeMethod(
                self.welcome_dialog,
                "setGameDirectory",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", str(selected_path)),
            )

    def on_welcome_auto_detect(self):
        logger.info(f"[{APP_NAME}] Welcome auto-detect button clicked!")

        if self._app_workers.is_running("auto_detect"):
            return

        if self.welcome_dialog:
            self.welcome_dialog.setProperty("isAutoDetecting", True)

        welcome_game = self.welcome_dialog.property("selectedGame") if self.welcome_dialog else ""
        if welcome_game:
            game_id = normalize_game_id(welcome_game)
        else:
            game_id = self._get_selected_or_detected_game_id(
                self.welcome_dialog.property("gameDirectory") if self.welcome_dialog else ""
            )
        game = get_game(game_id)

        from src.gui.application import AutoDetectWorker
        worker = AutoDetectWorker(
            install_dir_name=game.install_dir_name,
            data_dir_name=game.data_dir_name,
        )
        worker.found.connect(self.on_auto_detect_found_welcome)
        worker.notFound.connect(self.on_auto_detect_not_found_welcome)
        self._app_workers.start("auto_detect", worker)

    def on_auto_detect_found_welcome(self, game_data_dir):
        if self.welcome_dialog:
            self.welcome_dialog.setProperty("isAutoDetecting", False)
            QMetaObject.invokeMethod(
                self.welcome_dialog,
                "setGameDirectory",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", game_data_dir),
            )

        self.show_success_toast(localized("Found game directory!"))

    def on_auto_detect_not_found_welcome(self):
        if self.welcome_dialog:
            self.welcome_dialog.setProperty("isAutoDetecting", False)
        welcome_game = self.welcome_dialog.property("selectedGame") if self.welcome_dialog else ""
        if welcome_game:
            game_id = normalize_game_id(welcome_game)
        else:
            game_id = self._get_selected_or_detected_game_id(
                self.welcome_dialog.property("gameDirectory") if self.welcome_dialog else ""
            )
        game_data_folder = get_game(game_id).data_dir_name

        self.show_alert_dialog(localized("Not Found"), localized("Could not auto-detect game directory.\n\nPlease select the %1 folder manually using the Browse button.", game_data_folder))

    def on_welcome_audio_tools_status_changed(self, installed):
        logger.info(f"[{APP_NAME}] on_welcome_audio_tools_status_changed called: installed={installed}")
        if self.welcome_dialog:
            logger.info(f"[{APP_NAME}] Setting welcome dialog audioToolsInstalled={installed}, isInstallingAudioTools=False")
            self.welcome_dialog.setProperty("audioToolsInstalled", installed)
            self.welcome_dialog.setProperty("isInstallingAudioTools", False)
            logger.info(f"[{APP_NAME}] Welcome dialog properties set successfully")
        else:
            logger.warning(f"[{APP_NAME}] WARNING: welcome_dialog is None!")
