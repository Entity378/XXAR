from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from src.gui import alert_dialogs
from src.gui.bridges.base_worker import FunctionWorker, game_write_state, refuse_if_writing, report_finished_write, report_interrupted_write
from src.mods.applied_changes import has_changes, load_applied_changes, page_changes
from src.mods.game_rebuild import apply_page_changes
from src.settings.config_manager import get_game_audio_dirs
from src.system.localization import localized, translatable


def refuse_missing_wem(replacements: dict, notify: Callable) -> bool:
    for entries in replacements.values():
        for replacement in entries.values():
            if not Path(replacement["wem_path"]).exists():
                notify("", localized("A staged WEM is missing on disk: %1", replacement["wem_path"]))
                return True
    return False


class DraftPageBridge(QObject):
    # What the Browser and the HIRC editor do alike with their draft: put its changes in the game, take them out, reset it.
    # Each of them gives its draft_page and its game_id, and says how it clears its draft (clear_draft) and stops what it plays (stop).
    toastRequested = pyqtSignal(str, arguments=["message"])
    errorOccurred = pyqtSignal(str, str, arguments=["title", "message"])
    alertDialogRequested = pyqtSignal(str, str, str, arguments=["title", "message", "sticker"])
    writeStatusReported = pyqtSignal(str)
    draftReset = pyqtSignal()

    def _refuse_if_writing(self):
        return refuse_if_writing(self.alertDialogRequested.emit)

    def _put_changes_in_game(self, make_changes, result_text, failure_text, on_success=None):
        if self._refuse_if_writing():
            return
        game_id = self.game_id
        streaming_root, persistent_root = get_game_audio_dirs(game_id)
        if streaming_root is None or persistent_root is None:
            self.errorOccurred.emit("", localized("The game's audio folders are not set. Set the game folder in Settings."))
            return
        self.stop()
        result = {}

        def show_progress(message, percent):
            self.writeStatusReported.emit(localized("%1 %2%", message, percent))
            game_write_state().progressReported.emit(percent)

        def work():
            try:
                result["changes"] = make_changes()
                result["summary"] = apply_page_changes(game_id, self.draft_page, result["changes"], streaming_root, persistent_root, show_progress)
            except Exception as e:
                text = localized(failure_text, e)
                self.writeStatusReported.emit(text)
                report_interrupted_write(self, e, text)

        def on_done():
            if "summary" not in result:
                return
            if on_success:
                on_success()
            summary = result["summary"]
            text = result_text(summary)
            self.writeStatusReported.emit(text)
            if summary["skipped_missing_original"] and has_changes(result["changes"]):
                self.alertDialogRequested.emit(*alert_dialogs.original_audio_missing(summary["skipped_missing_original"]))
            else:
                report_finished_write(self, summary, text)

        self._workers.start_write("apply", FunctionWorker(work), self.alertDialogRequested.emit, on_done)

    @pyqtSlot()
    def removeChangesFromGame(self):
        self._put_changes_in_game(page_changes, lambda summary: localized("Changes removed from the game."), translatable("Failed to remove changes from the game: %1"))

    @pyqtSlot()
    def resetAllChanges(self):
        # The write runs first, so a failed one leaves the draft as it was, and none runs while the page has nothing in the game.
        def clear():
            self.clear_draft()
            self.draftReset.emit()

        if has_changes(load_applied_changes(self.game_id)[self.draft_page]):
            self._put_changes_in_game(page_changes, lambda summary: localized("All changes reset"), translatable("Failed to reset: %1"), clear)
        elif not self._refuse_if_writing():
            clear()
            self.writeStatusReported.emit(localized("All changes reset"))
            self.toastRequested.emit(localized("All changes reset"))
