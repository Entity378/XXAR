import os

from PyQt6.QtCore import Q_ARG, QMetaObject, QObject, Qt

from src.games.app_config import APP_NAME
from src.system.localization import localized
from src.system.logger import get_logger
from src.system.subprocess_utils import open_folder

logger = get_logger(__name__)


class GameBananaConnector:

    def _connect_gamebanana(self):

        self.gamebanana_page = self.root.findChild(QObject, "gameBananaPage")
        if not self.gamebanana_page:
            logger.info(f"[{APP_NAME}] GameBanana page not found")
            return

        gamebanana_bridge = self.gamebanana_bridge

        self.gamebanana_page.loadModsRequested.connect(gamebanana_bridge.fetchMods)
        self.gamebanana_page.modDetailsRequested.connect(lambda mod_id: gamebanana_bridge.fetchModDetails(mod_id))
        self.gamebanana_page.refreshRequested.connect(gamebanana_bridge.refresh)
        self.gamebanana_page.downloadModRequested.connect(
            lambda url, filename, mod_name, mod_id: gamebanana_bridge.downloadMod(url, filename, mod_name, mod_id)
        )
        self.gamebanana_page.installChosenModRequested.connect(gamebanana_bridge.installChosenMod)

        gamebanana_bridge.modsLoaded.connect(
            lambda mods: QMetaObject.invokeMethod(
                self.gamebanana_page, "showMods",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", mods)
            )
        )

        gamebanana_bridge.totalModsCount.connect(
            lambda count: QMetaObject.invokeMethod(
                self.gamebanana_page, "setTotalModsCount",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", count)
            )
        )

        gamebanana_bridge.modDetailsLoaded.connect(
            lambda details: QMetaObject.invokeMethod(
                self.gamebanana_page, "showModDetails",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", details)
            )
        )

        gamebanana_bridge.loadingStateChanged.connect(
            lambda loading: QMetaObject.invokeMethod(
                self.gamebanana_page, "setLoadingState",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", loading)
            )
        )

        gamebanana_bridge.downloadProgress.connect(
            lambda progress: QMetaObject.invokeMethod(
                self.gamebanana_page, "setDownloadProgress",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", progress)
            )
        )

        gamebanana_bridge.downloadComplete.connect(self.on_gamebanana_download_complete)
        gamebanana_bridge.installComplete.connect(self.on_gamebanana_install_complete)
        gamebanana_bridge.multipleModsFound.connect(self.on_gamebanana_multiple_mods)
        gamebanana_bridge.installStateChanged.connect(
            lambda installing: QMetaObject.invokeMethod(
                self.gamebanana_page, "setInstallState",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", installing)
            )
        )

        gamebanana_bridge.thumbnailUpdated.connect(
            lambda mod_id, url: QMetaObject.invokeMethod(
                self.gamebanana_page, "setThumbnail",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", mod_id), Q_ARG("QVariant", url)
            )
        )

        gamebanana_bridge.modSupportUpdated.connect(
            lambda mod_id, supported: QMetaObject.invokeMethod(
                self.gamebanana_page, "setModSupport",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", mod_id), Q_ARG("QVariant", supported)
            )
        )

        gamebanana_bridge.installedModsChanged.connect(
            lambda names: QMetaObject.invokeMethod(
                self.gamebanana_page, "refreshInstalledMods",
                Qt.ConnectionType.QueuedConnection, Q_ARG("QVariant", names)
            )
        )

        gamebanana_bridge.errorOccurred.connect(self.show_error_toast)
        gamebanana_bridge.nonNativeDownloadComplete.connect(self.on_non_native_download_complete)

        mod_dialog = self.gamebanana_page.findChild(QObject, "modDialog")
        if mod_dialog:
            mod_dialog.downloadToPathRequested.connect(gamebanana_bridge.downloadModToPath)

        self.root.dialogConfirmed.connect(self.on_gamebanana_dialog_confirmed)

        self._non_native_saved_path = ""

        logger.info(f"[{APP_NAME}] GameBanana page connected")

    def on_non_native_download_complete(self, file_path):
        self._non_native_saved_path = file_path
        QMetaObject.invokeMethod(
            self.root, "showConfirmDialog",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG("QVariant", localized("Download Complete")),
            Q_ARG("QVariant", localized("Saved to:\n%1\n\nOpen containing folder?", file_path)),
            Q_ARG("QVariant", "open_non_native_folder"),
            Q_ARG("QVariant", "")
        )

    def on_gamebanana_dialog_confirmed(self, action_id):
        if action_id == "open_non_native_folder" and self._non_native_saved_path:
            open_folder(os.path.dirname(self._non_native_saved_path))
            self._non_native_saved_path = ""

    def on_gamebanana_download_complete(self, file_path):
        logger.info(f"[{APP_NAME}] Mod downloaded to: {file_path}")

    def on_gamebanana_install_complete(self, message):
        self.show_success_toast(message)
        self.mod_manager_bridge.refreshMods()
        logger.info(f"[{APP_NAME}] {message}")

    def on_gamebanana_multiple_mods(self, mod_names, zip_path):
        QMetaObject.invokeMethod(
            self.gamebanana_page, "showModChooser",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG("QVariant", mod_names),
            Q_ARG("QVariant", zip_path)
        )
