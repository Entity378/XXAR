import copy
import shutil
import tempfile
import zipfile
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

import src.games.app_config as app_config
from src.games.game_registry import get_game
from src.gui import alert_dialogs
from src.gui.bridges.base_worker import FunctionWorker, WorkerRegistry, refuse_if_writing
from src.gui.bridges.draft_page_bridge import refuse_missing_wem
from src.gui.file_dialogs import FileDialogs
from src.mods.legacy_mods import mark_first_editor_adds
from src.mods.mod_relinker import relink_browser_draft, relink_replacements
from src.mods.package_manager import ModPackageManager, is_hirc_mod
from src.settings.config_manager import get_config_dir, get_game_audio_dirs, get_temp_dir, load_settings
from src.system.localization import localized
from src.system.logger import get_logger

logger = get_logger(__name__)


# The mod being made is one, part in the Browser's draft and part in the HIRC editor's, and both pages export and import it from here.
class ModPackageBridge(QObject):
    toastRequested = pyqtSignal(str)
    errorOccurred = pyqtSignal(str, str)
    alertDialogRequested = pyqtSignal(str, str, str)
    successDialogRequested = pyqtSignal(str, str, str)
    modMetadataChanged = pyqtSignal()

    def __init__(self, browser_bridge, hirc_editor_bridge):
        super().__init__()
        self._browser = browser_bridge
        self._hirc_editor = hirc_editor_bridge
        self._workers = WorkerRegistry("mod_package")
        self._metadata_by_game_id = {}
        self._browser.draftReset.connect(self._on_draft_reset)
        self._hirc_editor.draftReset.connect(self._on_draft_reset)

    @pyqtProperty("QVariant", notify=modMetadataChanged)
    def modMetadata(self):
        return self._metadata_by_game_id.get(app_config.GAME_ID, {})

    def _on_draft_reset(self):
        # The export form belongs to the whole mod, so it stays while the other page still has changes.
        if self._browser.changesCount == 0 and self._hirc_editor.changesCount == 0:
            self._metadata_by_game_id.pop(app_config.GAME_ID, None)
            self.modMetadataChanged.emit()

    def _show_status(self, text):
        self._browser.statusUpdate.emit(text)
        self._hirc_editor.writeStatusReported.emit(text)

    @pyqtSlot(result=str)
    def browseThumbnail(self):
        return FileDialogs.get_open_file(
            localized("Select Thumbnail Image"),
            filter_str=localized("Images (%1);;All Files (*)", "*.png *.jpg *.jpeg *.bmp"),
            remember_key="thumbnail",
        ) or ""

    @pyqtSlot(str, str, str, str, str, bool, bool)
    def exportMod(self, name, author, version, description, thumbnail_path, with_browser_changes, with_hirc_changes):
        if refuse_if_writing(self.alertDialogRequested.emit):
            return
        replacements, hirc_patches, hirc_editor_draft = {}, {}, None
        if with_browser_changes:
            replacements = copy.deepcopy(self._browser.draft.get_all_replacements())
        if with_hirc_changes:
            media_adds, hirc_patches = self._hirc_editor.draft_payload()
            for pck_name, added_wems in self._hirc_editor.added_wem_replacements(media_adds).items():
                replacements.setdefault(pck_name, {}).update(added_wems)
            hirc_editor_draft = self._hirc_editor.editor_draft_state()
        if not any(replacements.values()) and not any(hirc_patches.values()):
            self.errorOccurred.emit("", localized("Nothing staged to export."))
            return
        if refuse_missing_wem(replacements, self.errorOccurred.emit):
            return
        file_name = FileDialogs.get_save_file(
            localized("Save Mod Package"),
            filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.APP_SHORT_NAME, app_config.MOD_FILE_EXT),
            remember_key="save_mod",
            default_filename=f"{name.replace(' ', '_')}_v{version}{app_config.MOD_FILE_EXT}",
        )
        if not file_name:
            return
        if not file_name.lower().endswith(app_config.MOD_FILE_EXT.lower()):
            file_name += app_config.MOD_FILE_EXT
        game_id = app_config.GAME_ID
        streaming_root, _ = get_game_audio_dirs(game_id)
        metadata = {"name": name, "author": author, "version": version, "description": description}

        def work():
            try:
                self._show_status(localized("Creating mod package..."))
                if streaming_root:
                    try:
                        relink_replacements(replacements, streaming_root, get_game(game_id))
                    except Exception:
                        logger.exception("Relink before export failed")
                ModPackageManager(game_id=game_id).create_mod_package(file_name, metadata, replacements, thumbnail_path,
                                                                      hirc_editor_draft=hirc_editor_draft, **hirc_patches)
                message = localized("Mod package created: %1", Path(file_name).name)
                self._show_status(message)
                self.toastRequested.emit(message)
            except Exception as e:
                logger.exception("The mod package could not be created")
                self._show_status(localized("Failed to create mod package"))
                self.errorOccurred.emit("", localized("Failed to create mod package:\n%1", e))

        self._workers.start_write("export", FunctionWorker(work), self.alertDialogRequested.emit)

    @pyqtSlot()
    def importModForEditing(self):
        if refuse_if_writing(self.alertDialogRequested.emit):
            return
        file_name = FileDialogs.get_open_file(
            localized("Import Mod for Editing"),
            filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.APP_SHORT_NAME, app_config.MOD_FILE_EXT),
            remember_key="import_mod_for_editing",
        )
        if not file_name:
            return
        game_id = app_config.GAME_ID
        package_manager = ModPackageManager(game_id=game_id)
        try:
            metadata = package_manager.validate_mod_package(file_name)
        except Exception as e:
            self.errorOccurred.emit("", localized("Not a valid mod package: %1", e))
            return
        # An editor that is off, or that could not read the game's music, shows no draft, so the one it has saved stays as it is.
        hirc_editor_ready = load_settings().get("hirc_editor_enabled", False) and self._hirc_editor.library_loaded
        if is_hirc_mod(metadata) and not hirc_editor_ready:
            self.alertDialogRequested.emit(*alert_dialogs.hirc_editor_needed())
            return
        draft = self._browser.draft
        streaming_root, _ = get_game_audio_dirs(game_id)
        result = {}

        def work():
            try:
                self._show_status(localized("Importing %1 mod for editing...", app_config.MOD_FILE_EXT))
                with tempfile.TemporaryDirectory(prefix="mod_import_", dir=str(get_temp_dir())) as package_dir:
                    with zipfile.ZipFile(file_name) as package:
                        package.extractall(package_dir)
                    result["thumbnail"] = ""
                    packaged_thumbnail = Path(package_dir) / (metadata.get("thumbnail") or "")
                    if packaged_thumbnail.is_file():
                        # The next export takes the picture from here, since the folder the package is unpacked in goes.
                        thumbnail_dir = get_config_dir() / "imported_mods"
                        thumbnail_dir.mkdir(parents=True, exist_ok=True)
                        thumbnail_path = thumbnail_dir / f"thumbnail_{game_id}{packaged_thumbnail.suffix}"
                        shutil.copyfile(packaged_thumbnail, thumbnail_path)
                        result["thumbnail"] = str(thumbnail_path)
                    # A mod of the first editor can carry its added WEMs without is_add, which tells them from the Browser's part.
                    mark_first_editor_adds(metadata, streaming_root)
                    replacements = package_manager._normalize_metadata_replacements(metadata)
                    if hirc_editor_ready:
                        result["hirc_draft"] = self._hirc_editor.read_mod_draft(metadata, replacements, package_dir)
                    draft.load_mod(replacements, package_dir)
                if streaming_root:
                    try:
                        relink_browser_draft(draft, streaming_root, get_game(game_id), status_callback=self._browser.statusUpdate.emit)
                    except Exception:
                        logger.exception("Mod target relink failed")
                result["imported"] = True
            except Exception as e:
                logger.exception("The mod could not be imported")
                self._show_status(localized("Failed to import %1", app_config.MOD_FILE_EXT))
                self.errorOccurred.emit("", localized("Failed to import %1 mod for editing:\n\n%2", app_config.MOD_FILE_EXT, e))

        def on_done():
            self._browser.changesCountUpdated.emit(self._browser.changesCount)
            if not result.get("imported"):
                return
            if hirc_editor_ready:
                self._hirc_editor.replace_draft(result["hirc_draft"])
            name, author, version = metadata["name"], metadata["author"], metadata["version"]
            self._metadata_by_game_id[game_id] = {"name": name, "author": author, "version": version,
                                                  "description": metadata.get("description", ""), "thumbnail": result["thumbnail"]}
            self.modMetadataChanged.emit()
            replacement_count = self._browser.changesCount
            music_change_count = self._hirc_editor.changesCount
            if not is_hirc_mod(metadata):
                summary = localized("Successfully imported:\n\n"
                                    "Name: %1\n"
                                    "Author: %2\n"
                                    "Version: %3\n"
                                    "Replacements: %4\n\n"
                                    "The replacements are now loaded in the Browser.\n"
                                    "You can view them in 'Show Changes', add more replacements, "
                                    "or export as a new mod package.", name, author, version, replacement_count)
            elif replacement_count == 0:
                summary = localized("Successfully imported:\n\n"
                                    "Name: %1\n"
                                    "Author: %2\n"
                                    "Version: %3\n"
                                    "Music changes: %4\n\n"
                                    "The music changes are now loaded in the HIRC Editor.\n"
                                    "You can view them in 'Show Changes', add more changes, "
                                    "or export as a new mod package.", name, author, version, music_change_count)
            else:
                summary = localized("Successfully imported:\n\n"
                                    "Name: %1\n"
                                    "Author: %2\n"
                                    "Version: %3\n"
                                    "Replacements: %4 · Music changes: %5\n\n"
                                    "The replacements are now loaded in the Browser, and the music changes in the HIRC Editor.\n"
                                    "Either page can export both as a new mod package.", name, author, version, replacement_count, music_change_count)
            self._show_status(localized("Imported '%1' for editing.", name))
            self.successDialogRequested.emit(localized("Mod Imported for Editing"), summary, "mod-imported")

        self._workers.start_write("import", FunctionWorker(work), self.alertDialogRequested.emit, on_done=on_done)
