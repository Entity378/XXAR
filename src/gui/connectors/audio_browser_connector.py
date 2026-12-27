from PyQt6.QtCore import Q_ARG, QMetaObject, QObject, Qt

from src.games.game_registry import DEFAULT_GAME_ID, build_audio_paths
from src.settings.config_manager import get_game_sound_database_file, load_settings
from src.system.localization import localized
from src.system.logger import get_logger
from src.system.subprocess_utils import open_folder

logger = get_logger(__name__)


class AudioBrowserConnector:
    def _connect_audio_browser(self):
        self.audio_page = self.root.findChild(QObject, "audioBrowserPage")
        if not self.audio_page:
            return

        browser_bridge = self.audio_browser_bridge

        self.audio_page.openAudioFolderRequested.connect(self.on_open_audio_folder)
        self.audio_page.languageTabChanged.connect(browser_bridge.onLanguageTabChanged)
        self.audio_page.searchRequested.connect(browser_bridge.search)
        self.audio_page.clearSearchRequested.connect(browser_bridge.clearSearch)
        self.audio_page.mergeWemToggled.connect(browser_bridge.setMergeWem)
        self.audio_page.hideUselessPckToggled.connect(browser_bridge.setHideUselessPck)
        self.audio_page.hideEmptyBnkToggled.connect(browser_bridge.setHideEmptyBnk)
        self.audio_page.treeItemExpanded.connect(browser_bridge.onTreeItemExpanded)

        self.audio_page.treeItemDoubleClicked.connect(browser_bridge.onTreeItemDoubleClicked)
        self.audio_page.tagSoundRequested.connect(browser_bridge.tagSound)
        self.audio_page.importModForEditingRequested.connect(browser_bridge.importModForEditing)
        self.audio_page.showChangesRequested.connect(browser_bridge.showChanges)
        self.audio_page.removeChangeRequested.connect(browser_bridge.removeChange)
        self.audio_page.navigateToChangeRequested.connect(browser_bridge.navigateToChange)
        self.audio_page.playReplacementRequested.connect(browser_bridge.playReplacementAudio)
        self.audio_page.playOriginalRequested.connect(browser_bridge.playOriginalAudio)
        self.audio_page.applyChangesRequested.connect(browser_bridge.applyChanges)
        self.audio_page.removeChangesFromGameRequested.connect(browser_bridge.removeChangesFromGame)
        self.audio_page.exportModRequested.connect(browser_bridge.exportMod)
        self.audio_page.createModPackageRequested.connect(browser_bridge.createModPackage)
        self.audio_page.resetAllRequested.connect(self._on_reset_requested)
        self.root.dialogConfirmed.connect(self._on_browser_dialog_confirmed)
        self.audio_page.playRequested.connect(browser_bridge.play)
        self.audio_page.pauseRequested.connect(browser_bridge.pause)
        self.audio_page.stopRequested.connect(browser_bridge.stop)
        self.audio_page.seekRequested.connect(browser_bridge.seekTo)
        self.audio_page.normalizeAudioToggled.connect(browser_bridge.setNormalizeAudio)
        self.audio_page.normalizeTargetLufsSet.connect(browser_bridge.setNormalizeTargetLufs)
        self.audio_page.changeLoopPointModeSet.connect(browser_bridge.setChangeLoopPointMode)
        self.audio_page.changeLoopPointManualMsSet.connect(browser_bridge.setChangeLoopPointManualMs)
        self.audio_page.changeVolumeEnabledSet.connect(browser_bridge.setChangeVolumeEnabled)
        self.audio_page.changeVolumeDbSet.connect(browser_bridge.setChangeVolumeDb)

        browser_bridge.statusUpdate.connect(
            lambda message: self.audio_page.setProperty("statusText", message)
        )
        browser_bridge.toastRequested.connect(self.show_success_toast)
        browser_bridge.nowPlayingUpdate.connect(
            lambda text: self.audio_page.setProperty("nowPlayingText", text)
        )
        browser_bridge.playbackStateUpdate.connect(self._on_audio_playback_state)
        browser_bridge.progressUpdate.connect(self._on_audio_progress)
        browser_bridge.treeCleared.connect(
            lambda: QMetaObject.invokeMethod(self.audio_page, "clearTree", Qt.ConnectionType.QueuedConnection)
        )
        browser_bridge.treeItemsReady.connect(self._on_audio_tree_items)
        browser_bridge.languageTabsReady.connect(
            lambda tabs: QMetaObject.invokeMethod(
                self.audio_page, "setLanguageTabs",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", tabs)
            )
        )
        browser_bridge.languageTabSelected.connect(
            lambda index: self.audio_page.setProperty("languageTabIndex", index)
        )
        browser_bridge.languageTabLabelsChanged.connect(
            lambda labels: QMetaObject.invokeMethod(
                self.audio_page, "relabelLanguageTabs",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", labels)
            )
        )
        browser_bridge.gameDirectoryReady.connect(
            lambda path: QMetaObject.invokeMethod(
                self.audio_page, "setGameDirectory",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", path)
            )
        )
        browser_bridge.errorOccurred.connect(self.show_error_toast)
        browser_bridge.alertDialogRequested.connect(self.show_alert_dialog)
        browser_bridge.successDialogRequested.connect(self.show_success_dialog)
        browser_bridge.searchResultsReady.connect(self._on_audio_search_results)
        browser_bridge.navigateToItem.connect(self._on_audio_navigate_to_item)
        browser_bridge.changesReady.connect(self._on_audio_changes)
        browser_bridge.changeInfoReady.connect(self._on_change_info)
        browser_bridge.closeChangesDialog.connect(self._on_close_changes_dialog)
        browser_bridge.tagDialogReady.connect(self._on_audio_tag_dialog)
        browser_bridge.tagUpdated.connect(self._on_audio_tag_updated)
        browser_bridge.exportMetadataDialogReady.connect(self._on_audio_metadata_dialog)
        browser_bridge.thumbnailPathSelected.connect(self._on_audio_thumbnail_selected)
        browser_bridge.changesCountUpdated.connect(self._on_changes_count_updated)
        browser_bridge.changesInGameUpdated.connect(
            lambda in_game: self.audio_page.setProperty("changesInGame", in_game)
        )
        browser_bridge.normalizeAudioChanged.connect(
            lambda enabled: self.audio_page.setProperty("normalizeAudioChecked", enabled)
        )
        browser_bridge.normalizeTargetLufsChanged.connect(
            lambda lufs: self.audio_page.setProperty("normalizeTargetLufs", lufs)
        )
        browser_bridge.hideEmptyBnkChanged.connect(
            lambda enabled: self.audio_page.setProperty("hideEmptyBnkChecked", enabled)
        )
        browser_bridge.mergeWemChanged.connect(
            lambda enabled: self.audio_page.setProperty("mergeWemChecked", enabled)
        )
        browser_bridge.hideUselessPckChanged.connect(
            lambda enabled: self.audio_page.setProperty("hideUselessPckChecked", enabled)
        )

        self.audio_page.downloadOfficialTagDatabaseRequested.connect(browser_bridge.downloadOfficialTagDatabase)
        self.audio_page.applyOfficialTagDatabaseRequested.connect(browser_bridge.applyOfficialTagDatabase)
        self.audio_page.openTagDatabaseFolderRequested.connect(self.on_open_tag_database_folder)
        browser_bridge.tagDatabaseDownloadStarted.connect(
            lambda: QMetaObject.invokeMethod(
                self.audio_page, "showTagDatabaseDownloading", Qt.ConnectionType.QueuedConnection
            )
        )
        browser_bridge.tagDatabaseDownloadReady.connect(
            lambda count: QMetaObject.invokeMethod(
                self.audio_page, "showTagDatabaseDownloaded",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", count)
            )
        )
        browser_bridge.tagDatabaseDownloadError.connect(
            lambda message: QMetaObject.invokeMethod(
                self.audio_page, "showTagDatabaseDownloadFailed",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", message)
            )
        )
        browser_bridge.tagDatabaseImportComplete.connect(
            lambda count: QMetaObject.invokeMethod(
                self.audio_page, "showTagDatabaseImported",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", count)
            )
        )
        browser_bridge.newTagDatabaseAvailable.connect(self._on_new_tag_database_available)
        self.audio_page.dismissTagDatabaseNoticeRequested.connect(browser_bridge.dismissTagDatabaseNotice)

        browser_bridge.matchResultsReady.connect(self._on_match_results)

        browser_bridge.loadingStarted.connect(
            lambda message: QMetaObject.invokeMethod(
                self.root, "showLoadingPopup",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", message)
            )
        )
        browser_bridge.loadingFinished.connect(
            lambda: QMetaObject.invokeMethod(
                self.root, "hideLoadingPopup", Qt.ConnectionType.QueuedConnection
            )
        )

        browser_bridge.loadFromSettings()
        if load_settings().get("auto_check_updates", True):
            browser_bridge.checkForNewTagDatabase()
        logger.info("Audio browser page connected")

    def _on_new_tag_database_available(self, count):
        self.root.setProperty("pendingTagDatabaseCount", count)

    def _on_audio_playback_state(self, playing, paused, enabled):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "setPlaybackState",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", playing),
                Q_ARG("QVariant", paused),
                Q_ARG("QVariant", enabled),
            )

    def _on_audio_progress(self, position, time_str):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "setProgress",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", position),
                Q_ARG("QVariant", time_str),
            )

    def _on_audio_tree_items(self, items):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "addTreeItems",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", items),
            )

    def _on_audio_search_results(self, query, results):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "showSearchResults",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", query),
                Q_ARG("QVariant", results),
            )

    def _on_audio_navigate_to_item(self, file_id, pck_path, bnk_id=""):
        logger.info(f"_on_audio_navigate_to_item called: file_id={file_id}, pck_path={pck_path}, bnk_id={bnk_id}")
        if self.audio_page:
            logger.info("audio_page exists, invoking scrollToItem")
            result = QMetaObject.invokeMethod(
                self.audio_page, "scrollToItem",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", file_id),
                Q_ARG("QVariant", pck_path),
                Q_ARG("QVariant", bnk_id),
            )
            logger.info(f"invokeMethod returned: {result}")
        else:
            logger.info("audio_page is None!")

    def _on_audio_changes(self, changes):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "showChanges",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", changes),
            )

    def _on_change_info(self, row_key, original_ms, replacement_ms, replacement_format):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "setChangeInfo",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", row_key), Q_ARG("QVariant", original_ms), Q_ARG("QVariant", replacement_ms), Q_ARG("QVariant", replacement_format),
            )

    def _on_changes_count_updated(self, count):
        if self.audio_page:
            self.audio_page.setProperty("changesCount", count)

    def _on_close_changes_dialog(self):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "closeChangesDialog",
                Qt.ConnectionType.QueuedConnection,
            )

    def _on_reset_requested(self):
        # The same Reset as the HIRC editor's: it asks first, and only when the draft or the game has something to take back.
        browser_bridge = self.audio_browser_bridge
        if not any(browser_bridge.draft.get_all_replacements().values()) and not browser_bridge.changes_in_game():
            self.show_success_toast(localized("Nothing to reset."))
            return
        QMetaObject.invokeMethod(
            self.root, "showConfirmDialog",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG("QVariant", localized("Reset all changes?")),
            Q_ARG("QVariant", localized("Every edit in this draft is dropped, and taken out of the game if it was applied. Mods from the Mod Manager are not touched.")),
            Q_ARG("QVariant", "reset_browser_changes"),
        )

    def _on_browser_dialog_confirmed(self, action_id):
        if action_id == "reset_browser_changes":
            self.audio_browser_bridge.resetAllChanges()
        elif action_id == "import_mod_for_editing":
            self.audio_browser_bridge.importModForEditing()

    def _on_audio_tag_dialog(self, sound_info):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "showTagDialog",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", sound_info),
            )

    def _on_audio_tag_updated(self, item_id, item_type, pck_path, tag_text):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "updateTreeItemTag",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", item_id),
                Q_ARG("QVariant", item_type),
                Q_ARG("QVariant", pck_path),
                Q_ARG("QVariant", tag_text),
            )

    def _on_audio_metadata_dialog(self, metadata):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "showMetadataDialog",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", metadata or {}),
            )

    def _on_audio_thumbnail_selected(self, path):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "setThumbnailPath",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", path),
            )

    def on_open_audio_folder(self, folder_type):
        game_dir = self.audio_browser_bridge.game_data_dir
        if not game_dir:
            return

        game_id = getattr(self.audio_browser_bridge, "game_id", DEFAULT_GAME_ID)
        streaming_dir, persistent_dir = build_audio_paths(game_id, game_dir)
        if folder_type == "streaming":
            folder = streaming_dir
        else:
            folder = persistent_dir

        if not folder.exists():
            logger.info(f"Folder does not exist: {folder}")
            self.show_error_toast("", localized("Folder does not exist:\n%1", folder))
            return

        logger.info(f"Opening folder: {folder}")
        try:
            open_folder(folder)
        except Exception as e:
            logger.error(f"Could not open folder: {e}")

    def on_open_tag_database_folder(self):
        game_id = getattr(self.audio_browser_bridge, "game_id", DEFAULT_GAME_ID)
        folder = get_game_sound_database_file(game_id).parent
        folder.mkdir(parents=True, exist_ok=True)

        logger.info(f"Opening tag DB folder: {folder}")
        try:
            open_folder(folder)
        except Exception as e:
            logger.error(f"Could not open tag DB folder: {e}")

    def _on_match_results(self, results):
        if self.audio_page:
            QMetaObject.invokeMethod(
                self.audio_page, "showMatchResults",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", results),
            )
