from pathlib import Path

from PyQt6.QtCore import Q_ARG, QMetaObject, QObject, Qt

import src.games.app_config as app_config
from src.games.app_config import APP_NAME
from src.gui.file_dialogs import FileDialogs
from src.system.localization import localized
from src.system.logger import get_logger
from src.system.subprocess_utils import open_folder

logger = get_logger(__name__)


class ModManagerConnector:

    def _connect_mod_manager(self):
        root = self.root
        mod_page = root.findChild(QObject, "modManagerPage")

        self.mod_manager_bridge.applySucceeded.connect(self.show_success_toast)
        self.mod_manager_bridge.errorOccurred.connect(self.show_error_toast)
        self.mod_manager_bridge.alertDialogRequested.connect(self.show_alert_dialog)

        if not mod_page:
            return

        self.mod_page = mod_page

        self.mod_manager_bridge.modsLoaded.connect(
            lambda mods: QMetaObject.invokeMethod(
                mod_page, "loadMods",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", mods)
            )
        )
        self.mod_manager_bridge.refreshMods()

        mod_page.installModRequested.connect(self.on_install_mod_clicked)
        mod_page.importModRequested.connect(self.on_import_mod_clicked)
        mod_page.removeModsRequested.connect(self.on_remove_mods_clicked)
        mod_page.refreshRequested.connect(self.mod_manager_bridge.refreshMods)
        mod_page.openFolderRequested.connect(self.on_open_folder_clicked)
        mod_page.applyModsRequested.connect(self.mod_manager_bridge.applyMods)
        mod_page.enableAllRequested.connect(self.mod_manager_bridge.enableAllMods)
        mod_page.disableAllRequested.connect(self.mod_manager_bridge.disableAllMods)
        mod_page.clearModsRequested.connect(self.mod_manager_bridge.clearMods)
        mod_page.modToggled.connect(self.on_mod_toggled)
        mod_page.modSelected.connect(self.on_mod_selected)
        mod_page.moreInfoRequested.connect(self.on_more_info_clicked)

        root.dialogConfirmed.connect(self.on_dialog_confirmed)
        root.dialogCancelled.connect(self.on_dialog_cancelled)
        root.conflictsResolved.connect(self.on_conflicts_resolved)

        logger.info(f"[{APP_NAME}] Mod manager page connected")

    def on_install_mod_clicked(self):
        logger.info("[Mod Manager] Opening file dialog for mod installation...")

        file_paths = FileDialogs.get_open_files(
            localized("Select %1 Mod Package(s)", app_config.MOD_FILE_EXT),
            filter_str=localized("%1 Mod Packages (*%2);;ZIP Files (*.zip);;All Files (*)", app_config.MOD_FILE_EXT_UPPER, app_config.MOD_FILE_EXT),
            remember_key="install_mod",
        )

        if file_paths:
            logger.info(f"[Mod Manager] Installing {len(file_paths)} mod(s)...")
            self.mod_manager_bridge.installMods(list(file_paths))
        else:
            logger.info("[Mod Manager] Installation cancelled")

    def on_import_mod_clicked(self):
        logger.info("[Import Wizard] Opening import wizard...")
        if self.import_wizard:
            QMetaObject.invokeMethod(self.import_wizard, "show", Qt.ConnectionType.QueuedConnection)
        else:
            logger.error("[Import Wizard] ERROR: Import wizard not found")
            self.mod_manager_bridge.errorOccurred.emit(
                localized("Error"), localized("Import wizard component not found")
            )

    def on_remove_mods_clicked(self, mod_uuids):
        uuids = mod_uuids.toVariant()
        if not uuids:
            logger.info("[Mod Manager] No mods selected for removal")
            self.mod_manager_bridge.progressUpdate.emit(
                localized("Select one or more mods from the list first")
            )
            return

        self.pending_remove_uuids = uuids
        count = len(uuids)
        logger.info(f"[Mod Manager] Requesting removal of {count} mod(s)")

        if count == 1:
            title = localized("Remove Mod?")
            message = localized("Are you sure you want to remove this mod? This cannot be undone.")
        else:
            title = localized("Remove %1 Mods?", count)
            message = localized("Are you sure you want to remove %1 mods? This cannot be undone.", count)

        QMetaObject.invokeMethod(
            self.root,
            "showConfirmDialog",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG("QVariant", title),
            Q_ARG("QVariant", message),
            Q_ARG("QVariant", "remove_mod"),
            Q_ARG("QVariant", ""),
        )

    def on_dialog_confirmed(self, action_id):
        logger.info(f"[Dialog] Confirmed action: {action_id}")

        if action_id == "remove_mod":
            uuids = getattr(self, 'pending_remove_uuids', [])
            if uuids:
                logger.info(f"[Mod Manager] Removing {len(uuids)} mod(s)")
                self.mod_manager_bridge.removeMods(uuids)
                self.pending_remove_uuids = []
            else:
                logger.error("[Mod Manager] Error: No mods pending for removal")

    def on_dialog_cancelled(self, action_id):
        logger.info(f"[Dialog] Cancelled action: {action_id}")

    def on_conflicts_detected(self, conflicts):
        logger.info(f"[Mod Manager] Showing per-file conflict resolution dialog with {len(conflicts)} conflicts")
        QMetaObject.invokeMethod(
            self.root,
            "showConflictResolutionDialog",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG("QVariant", conflicts),
        )

    def on_mod_conflicts_detected(self, mod_conflicts, file_conflicts):
        logger.info(f"[Mod Manager] Showing per-mod conflict dialog with {len(mod_conflicts)} mod conflict(s)")
        QMetaObject.invokeMethod(
            self.root,
            "showModConflictDialog",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG("QVariant", mod_conflicts),
            Q_ARG("QVariant", file_conflicts),
        )

    def on_conflicts_resolved(self):
        logger.info("[Mod Manager] Conflicts resolved by user, continuing with mod application")
        self.mod_manager_bridge.applyModsAfterConflictResolution()

    def on_open_folder_clicked(self):
        mod_folder = Path(self.mod_manager_bridge.getModLibraryPath())
        mod_folder.mkdir(parents=True, exist_ok=True)
        logger.info(f"[Mod Manager] Opening mod folder: {mod_folder}")

        try:
            open_folder(mod_folder)

            logger.info(f"[Mod Manager] Opened: {mod_folder}")
            self.mod_manager_bridge.progressUpdate.emit(localized("Opened: %1", mod_folder))
        except Exception as e:
            logger.error(f"[Mod Manager] ERROR: Could not open folder: {e}")
            self.mod_manager_bridge.errorOccurred.emit(
                localized("Error"), localized("Could not open folder: %1", e)
            )

    def on_mod_toggled(self, mod_uuid, enabled):
        state = "enabled" if enabled else "disabled"
        logger.info(f"[Mod Manager] Mod {state}: {mod_uuid}")
        self.mod_manager_bridge.setModEnabled(mod_uuid, enabled)

    def on_mod_selected(self, mod_uuid):
        logger.info(f"[Mod Manager] Mod clicked: {mod_uuid}")

    def on_more_info_clicked(self, mod_uuid):
        logger.info(f"[Mod Manager] More info clicked for: {mod_uuid}")

        if not self.mod_info_dialog:
            logger.error("[Mod Manager] ERROR: Mod info dialog not found")
            return

        mod_info = self.mod_manager_bridge.getModInfo(mod_uuid)

        if mod_info:
            QMetaObject.invokeMethod(
                self.mod_info_dialog,
                "setModInfo",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG("QVariant", mod_info),
            )
            QMetaObject.invokeMethod(self.mod_info_dialog, "show", Qt.ConnectionType.QueuedConnection)
        else:
            logger.error(f"[Mod Manager] ERROR: Could not find mod info for {mod_uuid}")
