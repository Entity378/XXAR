from PyQt6.QtCore import QObject

from src.system.logger import get_logger

logger = get_logger(__name__)


class HircEditorConnector:

    def _connect_hirc_editor(self):
        # The page talks to hircEditorBackend directly, so this only starts the first scan, and only while the tab is on.
        if not self.root.findChild(QObject, "hircEditorPage"):
            logger.info("[HIRC Editor] hircEditorPage not present (page disabled)")
            return
        if bool(self.root.property("hircEditorTabEnabled")):
            self.hirc_editor_bridge.refresh()
        logger.info("[HIRC Editor] Page connected")
