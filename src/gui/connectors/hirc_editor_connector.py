from PyQt6.QtCore import QObject

from src.system.logger import get_logger

logger = get_logger(__name__)


class HircEditorConnector:
    def _connect_hirc_editor(self):
        # The page talks to hircEditorBackend directly, so this only shows its messages and, while the tab shows, starts the first scan.
        if not self.root.findChild(QObject, "hircEditorPage"):
            logger.info("hircEditorPage not present (page disabled)")
            return
        self.hirc_editor_bridge.toastRequested.connect(self.show_success_toast)
        self.hirc_editor_bridge.errorOccurred.connect(self.show_error_toast)
        self.hirc_editor_bridge.alertDialogRequested.connect(self.show_alert_dialog)
        if bool(self.root.property("hircEditorTabShown")):
            self.hirc_editor_bridge.refresh()
        logger.info("Page connected")
