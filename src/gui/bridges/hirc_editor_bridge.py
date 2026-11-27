import difflib
import json
import queue
import shutil
import tempfile
import threading
import zipfile
from collections import defaultdict
from pathlib import Path

from PyQt6.QtCore import QAbstractListModel, QModelIndex, QObject, Qt, pyqtProperty, pyqtSignal, pyqtSlot

import src.games.app_config as app_config
from src.audio.converter import AudioConverter
from src.gui.bridges.base_worker import BaseWorker, FunctionWorker, WorkerRegistry, refuse_if_writing
from src.gui.bridges.hirc_audio_media import MEDIA
from src.gui.bridges.hirc_editor_model import added_source, copy_model, fmt_short, fmt_time, parse_time, parse_wem_id
from src.gui.bridges.hirc_editor_session import EditorSession
from src.gui.bridges.hirc_music_library import read_bank_bytes, scan_music_library
from src.gui.bridges.hirc_playback import AudioOutputWorker, PlaybackEngine
from src.gui.native_dialogs import NativeDialogs
from src.mods.applied_changes import HIRC_EDITOR, has_changes, load_applied_changes, page_changes, prune_hirc_editor_wems, store_hirc_editor_wems
from src.mods.game_rebuild import apply_page_changes
from src.mods.package_manager import ModPackageManager, is_hirc_mod
from src.settings.config_manager import get_game_audio_dirs, get_game_hirc_draft_file, get_game_hirc_draft_wem_dir
from src.system.localization import localized
from src.system.logger import get_logger
from src.system.paths import get_temp_dir
from src.wwise.legacy_music_patches import legacy_object_patches
from src.wwise.music_bank import patch_source_ids, tree_leaves

logger = get_logger(__name__)

AUDIO_FILE_PATTERNS = "*.wav *.mp3 *.ogg *.flac *.m4a *.wem"


def plain(value):
    return value.toVariant() if hasattr(value, "toVariant") else value


def active_game_id() -> str:
    return app_config._active_game.id


class LibraryScanWorker(BaseWorker):
    progress = pyqtSignal(str)
    finished_ok = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, game_id: str):
        super().__init__()
        self.game_id = game_id

    def work(self):
        try:
            library = scan_music_library(self.game_id, self.is_cancelled, self.progress.emit)
        except Exception as e:
            logger.exception("[HIRC Editor] Library scan failed")
            self.failed.emit(str(e))
            return
        if not self.is_cancelled():
            self.finished_ok.emit(dict(library, game_id=self.game_id))


class WemConvertWorker(BaseWorker):
    # Converts an audio file into a WEM of the draft, then decodes it for its length and waveform.
    # A .wem is copied as it is.
    finished_ok = pyqtSignal(float)
    failed = pyqtSignal(str)

    def __init__(self, audio_path: Path, wem_path: Path, wem_id: int):
        super().__init__()
        self.audio_path = audio_path
        self.wem_path = wem_path
        self.wem_id = wem_id

    def work(self):
        try:
            self.wem_path.parent.mkdir(parents=True, exist_ok=True)
            if self.audio_path.suffix.lower() == ".wem":
                shutil.copy2(self.audio_path, self.wem_path)
            else:
                AudioConverter().any_to_wem(str(self.audio_path), output_file=str(self.wem_path))
            MEDIA.forget(self.wem_id)
            if not MEDIA.process(self.wem_id, want_pcm=True):
                self.failed.emit(localized("The converted WEM couldn't be decoded."))
                return
            self.finished_ok.emit(MEDIA.get_pcm(self.wem_id).length_ms)
        except Exception as e:
            logger.exception("[HIRC Editor] WEM conversion failed")
            self.failed.emit(str(e))


class MusicRowsModel(QAbstractListModel):
    # The music list as a model that changes row by row, so expanding a bank or typing a search keeps the scroll.
    ROLE_NAMES = ["kind", "key", "rowId", "label", "sub", "open", "on", "edited", "top"]
    FIELDS = ["kind", "key", "id", "label", "sub", "open", "on", "edited", "top"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []

    def roleNames(self):
        return {Qt.ItemDataRole.UserRole + index: name.encode() for index, name in enumerate(self.ROLE_NAMES)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        field_index = role - Qt.ItemDataRole.UserRole
        if not 0 <= field_index < len(self.FIELDS):
            return None
        return self.rows[index.row()][self.FIELDS[field_index]]

    def set_rows(self, new_rows: list):
        old_keys = [(row["kind"], row["key"], row["id"]) for row in self.rows]
        new_keys = [(row["kind"], row["key"], row["id"]) for row in new_rows]
        opcodes = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False).get_opcodes()
        offset = 0
        for tag, old_start, old_end, new_start, new_end in opcodes:
            if tag == "equal":
                for old_index, new_index in zip(range(old_start, old_end), range(new_start, new_end)):
                    if self.rows[old_index + offset] != new_rows[new_index]:
                        self.rows[old_index + offset] = new_rows[new_index]
                        changed = self.index(old_index + offset)
                        self.dataChanged.emit(changed, changed)
                continue
            if old_end > old_start:
                self.beginRemoveRows(QModelIndex(), old_start + offset, old_end - 1 + offset)
                del self.rows[old_start + offset:old_end + offset]
                self.endRemoveRows()
            if new_end > new_start:
                self.beginInsertRows(QModelIndex(), old_start + offset, old_start + offset + new_end - new_start - 1)
                self.rows[old_start + offset:old_start + offset] = new_rows[new_start:new_end]
                self.endInsertRows()
            offset += (new_end - new_start) - (old_end - old_start)

    @pyqtSlot(str, "QVariant", result=int)
    def indexOf(self, kind, row_id):
        for index, row in enumerate(self.rows):
            if row["kind"] == kind and (row_id is None or str(row["id"]) == str(row_id) or row["key"] == row_id):
                return index
        return -1


class HircEditorBridge(QObject):
    # The HIRC Editor page: the music of the active game, the draft edited over it, its player, and Apply, Export and Import.
    # The draft is saved per game after every edit and comes back over the game's current banks after the next scan.
    playlistChanged = pyqtSignal()
    segmentChanged = pyqtSignal()
    propsChanged = pyqtSignal()
    draftChanged = pyqtSignal()
    statusChanged = pyqtSignal()
    scanChanged = pyqtSignal()
    waveRevisionChanged = pyqtSignal()
    toastRequested = pyqtSignal(str)
    revealRequested = pyqtSignal(str, str, bool)
    mediaReady = pyqtSignal(int)
    playbackChanged = pyqtSignal()
    optionsChanged = pyqtSignal()
    pcmWanted = pyqtSignal(int)
    changesInGameChanged = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._workers = WorkerRegistry("hirc_editor")
        self._rows_model = MusicRowsModel(self)
        self._session = EditorSession(active_game_id())
        self._change_count = 0
        self._changes_in_game = False
        self._playlist_view = {}
        self._segment_view = {}
        self._props_view = {}
        self._scanning = False
        self._scan_status = ""
        self._wave_revision = 0
        self._decode_queue = queue.Queue()
        self._decode_lock = threading.Lock()
        self._decode_wanted = set()
        self._decode_stop = threading.Event()
        self.mediaReady.connect(self._on_media_ready)
        # The engine asks for audio from the output thread, so the request crosses to this thread through a signal.
        self._engine = PlaybackEngine(MEDIA.get_pcm, self.pcmWanted.emit)
        self.pcmWanted.connect(lambda wem_id: self.request_decode([wem_id], want_pcm=True))
        self._play_state = {"playing": False}
        self._paused = False
        self._played_frame = 0.0
        self._scan_again = False

    # Properties.

    @pyqtProperty(QObject, constant=True)
    def musicRows(self):
        return self._rows_model

    @pyqtProperty("QVariant", notify=playlistChanged)
    def playlist(self):
        return self._playlist_view

    @pyqtProperty("QVariant", notify=segmentChanged)
    def segment(self):
        return self._segment_view

    @pyqtProperty("QVariant", notify=propsChanged)
    def props(self):
        return self._props_view

    @pyqtProperty(bool, notify=draftChanged)
    def canUndo(self):
        return bool(self._session.undo_stack)

    @pyqtProperty(bool, notify=draftChanged)
    def canRedo(self):
        return bool(self._session.redo_stack)

    @pyqtProperty(int, notify=draftChanged)
    def changesCount(self):
        return self._change_count

    @pyqtProperty(bool, notify=changesInGameChanged)
    def changesInGame(self):
        return self._changes_in_game

    @pyqtProperty(str, notify=statusChanged)
    def statusText(self):
        return self._session.status

    @pyqtProperty(bool, notify=scanChanged)
    def scanning(self):
        return self._scanning

    @pyqtProperty(str, notify=scanChanged)
    def scanStatus(self):
        return self._scan_status

    @pyqtProperty(int, notify=waveRevisionChanged)
    def waveRevision(self):
        return self._wave_revision

    @pyqtProperty("QVariant", notify=optionsChanged)
    def options(self):
        return self._session.option_lists()

    @pyqtProperty("QVariant", notify=scanChanged)
    def musicPcks(self):
        return self._session.music_pcks

    # Library and game.

    @pyqtSlot()
    def unloadAll(self):
        # A game switch drops the open music and the player; the new game's draft loads with its next scan.
        self.stopPlayback()
        self._workers.cancel("scan")
        self._session = EditorSession(active_game_id())
        self._scanning = False
        self._scan_status = ""
        self.scanChanged.emit()
        self.publish_all()
        # Remove from Game follows the new game's changes, not the ones of the game left.
        self.refresh_changes_in_game()

    @pyqtSlot()
    def refresh(self):
        # Scans the music of the game, and its saved draft comes back once the banks are known.
        # A scan asked for while one is still running, like a cancelled one after a game switch, runs once that one ends.
        if self._workers.is_running("scan"):
            self._scan_again = True
            return
        self._scan_again = False
        self._scanning = True
        self._scan_status = localized("Scanning the game's music banks…")
        self.scanChanged.emit()
        worker = LibraryScanWorker(self._session.game_id)
        worker.progress.connect(self._on_scan_progress)
        worker.finished_ok.connect(self._on_scan_finished)
        worker.failed.connect(self._on_scan_failed)
        self._workers.start("scan", worker, on_done=self._on_scan_done)

    def _on_scan_done(self):
        if self._scan_again:
            self.refresh()

    def _on_scan_progress(self, text):
        self._scan_status = text
        self.scanChanged.emit()

    def _on_scan_finished(self, library):
        if not library or library["game_id"] != self._session.game_id:
            return
        selection = (self._session.bank_key, self._session.playlist_id)
        self._session.set_library(library)
        MEDIA.configure(self._session.game_id, library["media_index"], get_game_hirc_draft_wem_dir(self._session.game_id))
        self._scanning = False
        self._scan_status = ""
        self.scanChanged.emit()
        if not self._session.banks:
            self.load_saved_draft()
        playlist_count = sum(len(summary["playlists"]) for summary in library["summaries"])
        if selection[0] in self._session.summary_by_key:
            self._session.select_playlist(*selection)
        if self._session.playlist() is None:
            self._session.select_first_playlist()
        self._session.status = localized("Loaded %1 playlists in %2 banks.", playlist_count, len(library["summaries"]))
        self.publish_all()

    def _on_scan_failed(self, text):
        self._scanning = False
        self._scan_status = ""
        self.scanChanged.emit()
        self.toastRequested.emit(localized("The music scan failed: %1", text))

    # Saved draft.

    def load_saved_draft(self):
        draft_file = get_game_hirc_draft_file(self._session.game_id)
        try:
            state = json.loads(draft_file.read_text(encoding="utf-8")) if draft_file.exists() else {}
        except (OSError, ValueError) as e:
            logger.warning(f"[HIRC Editor] Draft not loaded: {e}")
            return
        if state and "banks" not in state:
            added = {int(media_add["wem_id"]): added_source(media_add.get("source_name") or f"{media_add['wem_id']}.wem", 0.0, media_add.get("pck_name", ""))
                     for media_add in state.get("media_adds") or []}
            state = self.legacy_draft_state(state.get("track_patches") or [], state.get("playlist_patches") or [], added)
        self._session.restore_draft(state)
        self.prune_draft_wems()
        self.refresh_changes_in_game()

    def legacy_draft_state(self, track_patches: list, playlist_patches: list, added_sources: dict) -> dict:
        # The first editor's patches become object patches against the game's banks, the way the Mod Manager would apply them.
        patches_by_bnk_id = defaultdict(lambda: ([], []))
        for patch in track_patches:
            patches_by_bnk_id[int(patch["bnk_id"])][0].append(patch)
        for patch in playlist_patches:
            patches_by_bnk_id[int(patch["bnk_id"])][1].append(patch)
        groups = []
        for bnk_id, (bank_track_patches, bank_playlist_patches) in patches_by_bnk_id.items():
            key = self._session.find_bank_key((bank_track_patches + bank_playlist_patches)[0].get("pck_name") or "", bnk_id)
            if key is None:
                logger.warning(f"[HIRC Editor] bnk {bnk_id} of an old HIRC edit is not in the game, its edits are dropped")
                continue
            summary = self._session.summary_by_key[key]
            content = read_bank_bytes(summary["pck_path"], summary["offset"], summary["size"])
            groups.append({"pck_name": summary["pck"], "bnk_id": bnk_id, "objects": legacy_object_patches(content, bank_track_patches, bank_playlist_patches)})
        return self.imported_draft_state(groups, added_sources)

    def imported_draft_state(self, object_patch_groups: list, added_sources: dict) -> dict:
        # Each added WEM joins the bank whose patches play it, and one no patch plays joins the first bank, or the game's first one.
        banks = [{"pck": group.get("pck_name") or "", "bnk": int(group["bnk_id"]), "patches": group.get("objects") or [], "added": []}
                 for group in object_patch_groups]
        if not banks and added_sources and self._session.summaries:
            banks.append({"pck": self._session.summaries[0]["pck"], "bnk": self._session.summaries[0]["bnk"], "patches": [], "added": []})
        for wem_id, source in added_sources.items():
            home = next((bank for bank in banks if wem_id in patch_source_ids(bank["patches"])), banks[0] if banks else None)
            if home is not None:
                home["added"].append(dict(source, id=wem_id))
        return {"banks": banks}

    def save_draft(self):
        draft_file = get_game_hirc_draft_file(self._session.game_id)
        try:
            draft_file.parent.mkdir(parents=True, exist_ok=True)
            draft_file.write_text(json.dumps(self._session.draft_state(), indent=1), encoding="utf-8")
        except OSError as e:
            logger.warning(f"[HIRC Editor] Draft not saved: {e}")

    def prune_draft_wems(self):
        # A WEM the saved draft no longer lists is left over from a reset or an undone add, so it goes before any new undo history can want it.
        kept = {f"{source['id']}.wem" for entry in self._session.draft_state()["banks"] for source in entry["added"]}
        wem_dir = get_game_hirc_draft_wem_dir(self._session.game_id)
        for wem_file in wem_dir.glob("*.wem") if wem_dir.exists() else []:
            if wem_file.name not in kept:
                wem_file.unlink(missing_ok=True)

    # Publishing the views.

    @pyqtSlot()
    def retranslate(self):
        # A language change redraws every text the editor makes, keeping the open music, the draft and the playback.
        self.optionsChanged.emit()
        self.playbackChanged.emit()
        self.publish_all()

    def publish_all(self):
        self.publish_rows()
        self.publish_views()
        self.publish_draft()

    def publish_draft(self):
        # The count of the Show Changes button is worked out once per change to the draft, not at every read.
        self._change_count = len(self._session.change_rows())
        self.draftChanged.emit()

    def publish_rows(self):
        self._rows_model.set_rows(self._session.music_rows())

    def publish_views(self):
        self._playlist_view = self._session.playlist_view() if self._session.playlist() is not None else {}
        self._segment_view = self._session.segment_view()
        self._props_view = self._session.props_view()
        self.playlistChanged.emit()
        self.segmentChanged.emit()
        self.propsChanged.emit()
        self.statusChanged.emit()
        self.request_media()

    def after_edit(self, changed: bool):
        if changed:
            self.save_draft()
            self.publish_rows()
            self.publish_draft()
            self.refresh_engine_model()
        self.publish_views()

    def request_media(self):
        bank, segment = self._session.bank(), self._session.segment()
        if bank is None or segment is None:
            return
        wem_ids = [clip["src"] for track_id in segment["tracks"] for clip in (bank.track(track_id) or {"clips": []})["clips"]]
        self.request_decode(list(dict.fromkeys(wem_ids)), want_pcm=False)

    def request_decode(self, wem_ids: list, want_pcm: bool):
        for wem_id in wem_ids:
            with self._decode_lock:
                if (wem_id, want_pcm) in self._decode_wanted or not MEDIA.needs_work(wem_id, want_pcm):
                    continue
                self._decode_wanted.add((wem_id, want_pcm))
            self._decode_queue.put((wem_id, want_pcm))
        self.ensure_decoder()

    def ensure_decoder(self):
        # A request that lands while the decoder is finishing finds it gone, so the decoder looks at the queue again once it ends.
        # Closing the app cancels it: it stops after the WEM it is on and never starts again.
        if self._decode_stop.is_set():
            return
        if not self._decode_queue.empty() and not self._workers.is_running("decode"):
            self._workers.start("decode", FunctionWorker(self._decode_loop, cancel_event=self._decode_stop), on_done=self.ensure_decoder)

    def _decode_loop(self):
        while not self._decode_stop.is_set():
            try:
                wem_id, want_pcm = self._decode_queue.get_nowait()
            except queue.Empty:
                return
            if MEDIA.needs_work(wem_id, want_pcm):
                MEDIA.process(wem_id, want_pcm)
            with self._decode_lock:
                self._decode_wanted.discard((wem_id, want_pcm))
            self.mediaReady.emit(wem_id)

    def _on_media_ready(self, wem_id):
        self._engine.media_arrived(wem_id)
        self._wave_revision += 1
        self.waveRevisionChanged.emit()

    # Music list.

    @pyqtSlot(str)
    def setQuery(self, text):
        self._session.query = text
        self.publish_rows()

    @pyqtSlot(str)
    def setFilter(self, key):
        self._session.filter = key
        self.publish_rows()

    @pyqtSlot(str)
    def toggleBank(self, key):
        self._session.toggle_bank(key)
        self.publish_rows()

    @pyqtSlot(str, "QVariant")
    def selectPlaylist(self, key, playlist_id):
        self.stopPlayback()
        self._session.select_playlist(key, int(plain(playlist_id)))
        self.publish_all()

    @pyqtSlot(str)
    def reveal(self, kind):
        # A crumb of the editor header shows its row in the music list, clearing the search or filter that hides it.
        session = self._session
        session.open_banks.add(session.bank_key)
        target = {"bank": session.bank_key, "sw": str((session.playlist() or {}).get("sw")), "pl": str(session.playlist_id)}[kind]
        row_kind = {"bank": "bank", "sw": "switch", "pl": "playlist"}[kind]
        self.publish_rows()
        cleared = self._rows_model.indexOf(row_kind, target) < 0
        if cleared:
            session.query = ""
            session.filter = "all"
            self.publish_rows()
        self.revealRequested.emit(row_kind, target, cleared)

    # Navigation.

    @pyqtSlot("QVariant")
    def selectItem(self, item_id):
        session = self._session
        session.item_id = int(plain(item_id))
        found = session.node(session.item_id)
        if found and found["node"]["kind"] == "s" and session.bank().segment(found["node"]["seg"]) is not None:
            session.open_segment(found["node"]["seg"])
        self.publish_views()

    @pyqtSlot("QVariant")
    def openSegment(self, segment_id):
        self._session.open_segment(int(plain(segment_id)))
        self.publish_views()

    @pyqtSlot("QVariant", int)
    def selectClip(self, track_id, clip_index):
        self._session.select_clip(int(plain(track_id)), clip_index)
        self.publish_views()

    # Tree.

    @pyqtSlot("QVariant", int)
    def stepLoop(self, item_id, delta):
        self.after_edit(self._session.step_loop(int(plain(item_id)), delta))

    @pyqtSlot("QVariant")
    def toggleInfinite(self, item_id):
        self.after_edit(self._session.toggle_infinite(int(plain(item_id))))

    @pyqtSlot("QVariant", int)
    def setPlayType(self, item_id, rs_type):
        self.after_edit(self._session.set_play_type(int(plain(item_id)), rs_type))

    @pyqtSlot("QVariant", float)
    def setChance(self, item_id, value):
        self.after_edit(self._session.set_chance(int(plain(item_id)), value))

    @pyqtSlot("QVariant", float)
    def setAvoid(self, item_id, value):
        self.after_edit(self._session.set_avoid(int(plain(item_id)), value))

    @pyqtSlot("QVariant", bool)
    def setShuffle(self, item_id, on):
        self.after_edit(self._session.set_shuffle(int(plain(item_id)), on))

    @pyqtSlot("QVariant", result="QVariant")
    def treeMenu(self, item_id):
        return self._session.tree_menu(int(plain(item_id)))

    @pyqtSlot("QVariant", str)
    def treeAction(self, item_id, action):
        self.after_edit(self._session.tree_action(int(plain(item_id)), action))

    @pyqtSlot("QVariant")
    def addSegmentItem(self, segment_id):
        self.after_edit(self._session.add_segment_item(int(plain(segment_id))))

    @pyqtSlot()
    def addGroupItem(self):
        self.after_edit(self._session.add_group_item())

    @pyqtSlot("QVariant", "QVariant", str)
    def moveItem(self, item_id, target_id, position):
        self.after_edit(self._session.move_item(int(plain(item_id)), int(plain(target_id)), position))

    @pyqtSlot(str, "QVariant")
    def setItemField(self, key, value):
        self.after_edit(self._session.set_item_field(key, plain(value)))

    @pyqtSlot()
    def revertPlaylist(self):
        self.after_edit(self._session.revert_playlist())

    # Rules.

    @pyqtSlot(int, str, "QVariant")
    def setRuleField(self, rule_id, key, value):
        self.after_edit(self._session.set_rule_field(rule_id, key, plain(value)))

    @pyqtSlot(int, str)
    def ruleAction(self, rule_id, action):
        self.after_edit(self._session.rule_action(rule_id, action))

    @pyqtSlot()
    def addRule(self):
        self.after_edit(self._session.add_rule())

    # Segment.

    @pyqtSlot(str, "QVariant")
    def setSegmentField(self, key, value):
        value = plain(value)
        if key in ("entry", "exit", "dur") and isinstance(value, str):
            value = parse_time(value)
        self.after_edit(self._session.set_segment_field(key, value))

    @pyqtSlot(str, int, float)
    def moveCue(self, which, cue_index, ms):
        self.after_edit(self._session.move_cue(which, cue_index, ms))

    @pyqtSlot(float, float)
    def setCuesToSelection(self, start, end):
        self.after_edit(self._session.set_cues_to_selection(start, end))

    @pyqtSlot(float)
    def addCue(self, ms):
        self.after_edit(self._session.add_cue(ms))

    @pyqtSlot(int)
    def selectCue(self, index):
        self._session.select_cue(index)
        self.publish_views()

    @pyqtSlot(str)
    def renameCue(self, name):
        self.after_edit(self._session.rename_cue(name))

    @pyqtSlot(str)
    def setCueTime(self, text):
        ms = parse_time(text)
        self.after_edit(ms is not None and self._session.set_cue_time(ms))

    @pyqtSlot()
    def removeCue(self):
        self.after_edit(self._session.remove_cue())

    # Track.

    @pyqtSlot("QVariant", "QVariant")
    def setTrackVolume(self, track_id, value):
        value = plain(value)
        try:
            value = None if value is None or str(value).strip() == "" else float(value)
        except ValueError:
            self.publish_views()
            return
        self.after_edit(self._session.set_track_volume(int(plain(track_id)), value))

    @pyqtSlot("QVariant", int)
    def setTrackType(self, track_id, track_type):
        self.after_edit(self._session.set_track_type(int(plain(track_id)), track_type))

    @pyqtSlot(int)
    def selectSourceEntry(self, index):
        self._session.select_source_entry(index)
        self.publish_views()

    @pyqtSlot(int, str)
    def setSourceEntry(self, index, text):
        wem_id = parse_wem_id(text)
        self.after_edit(wem_id is not None and self._session.set_source_entry(index, wem_id))

    @pyqtSlot("QVariant", result="QVariant")
    def trackMenu(self, track_id):
        return self._session.track_menu(int(plain(track_id)))

    @pyqtSlot("QVariant", str)
    def trackAction(self, track_id, action):
        track_id = int(plain(track_id))
        if action == "removesub":
            self.after_edit(self._session.remove_subtrack(track_id))
        elif action == "restore":
            self.after_edit(self._session.restore_track(track_id))
        elif action == "resetvol":
            self.after_edit(self._session.reset_volume(track_id))
        elif action == "replace":
            self.replaceAudio(track_id)

    @pyqtSlot("QVariant")
    def replaceAudio(self, track_id):
        if self._refuse_if_writing():
            return
        track_id = int(plain(track_id))
        path = NativeDialogs.get_open_file(localized("Replace audio"), filter_str=localized("Audio files (%1);;All files (*)", AUDIO_FILE_PATTERNS),
                                          remember_key="hirc_editor_wem_add")
        if not path:
            return
        session = self._session
        bank_key, clip_index, wem_id = session.bank_key, session.selected_clip_index(track_id) or 0, session.new_wem_id()
        file_name = Path(path).name

        def stage(length_ms):
            changed = self._session.replace_audio(bank_key, track_id, clip_index, wem_id, file_name, length_ms)
            if changed:
                self.toastRequested.emit(localized("Replaced with %1", file_name))
            return changed

        self.start_conversion(path, wem_id, stage)

    @pyqtSlot("QVariant", "QVariant")
    def addSubtrackWith(self, track_id, wem_id):
        self.after_edit(self._session.add_subtrack_with(int(plain(track_id)), int(plain(wem_id))))

    # Clip.

    @pyqtSlot(str, "QVariant")
    def setClipField(self, key, value):
        value = plain(value)
        if key in ("play_at", "begin_trim", "end_trim"):
            value = parse_time(value) if isinstance(value, str) else value
        else:
            try:
                value = float(value)
            except (TypeError, ValueError):
                value = None
        self.after_edit(self._session.set_clip_field(key, value))

    @pyqtSlot("QVariant", int, "QVariant", str)
    def commitClip(self, track_id, clip_index, fields, label):
        self.after_edit(self._session.commit_clip(int(plain(track_id)), clip_index, plain(fields), label))

    @pyqtSlot("QVariant", int, "QVariant")
    def pickClipSource(self, track_id, clip_index, wem_id):
        self.after_edit(self._session.pick_clip_source(int(plain(track_id)), clip_index, int(plain(wem_id))))

    @pyqtSlot(str)
    def setClipSourceOnly(self, text):
        wem_id = parse_wem_id(text)
        self.after_edit(wem_id is not None and self._session.set_clip_source_only(wem_id))

    @pyqtSlot(str, "QVariant", result="QVariant")
    def pickerRows(self, query, target):
        return self._session.picker_rows(query, plain(target) or {})

    # Add WEM.

    @pyqtSlot(result=str)
    def proposeWemId(self):
        return str(self._session.new_wem_id())

    @pyqtSlot(str, result="QVariant")
    def wemIdState(self, text):
        return self._session.wem_id_state(text)

    @pyqtSlot("QVariant", result=str)
    def homePck(self, target):
        target = plain(target) or {}
        bank = self._session.bank()
        if bank is None or "tid" not in target:
            return ""
        original = bank.orig["tracks"].get(int(target["tid"]))
        clip_index = 0 if target.get("new_sub") else int(target.get("ci", 0))
        clips = original["clips"] if original and original["clips"] else bank.track(int(target["tid"]))["clips"]
        if not clips:
            return ""
        return self._session.home_pck(bank, clips[min(clip_index, len(clips) - 1)]["src"])

    @pyqtSlot(result=str)
    def browseAudioFile(self):
        return NativeDialogs.get_open_file(localized("Add WEM"), filter_str=localized("Audio files (%1);;All files (*)", AUDIO_FILE_PATTERNS),
                                           remember_key="hirc_editor_wem_add") or ""

    @pyqtSlot(str, str, str, "QVariant")
    def addWem(self, path, id_text, pck_name, target):
        wem_id = parse_wem_id(id_text)
        if wem_id is None or self._session.wem_id_state(id_text)["block"] or self._refuse_if_writing():
            return
        target = plain(target) or None
        if target is not None:
            target = {"tid": int(target["tid"]), "ci": int(target.get("ci", 0)), "new_sub": bool(target.get("new_sub"))}
        bank_key, file_name = self._session.bank_key, Path(path).name

        def stage(length_ms):
            changed = self._session.add_wem(bank_key, wem_id, file_name, length_ms, pck_name, target)
            if changed:
                self.toastRequested.emit(localized("Added %1 as WEM %2", file_name, wem_id))
            return changed

        self.start_conversion(path, wem_id, stage)

    def start_conversion(self, audio_path: str, wem_id: int, stage):
        # The conversion runs on a worker that holds the game lock, then stage(length_ms) puts the WEM in the draft.
        wem_path = get_game_hirc_draft_wem_dir(self._session.game_id) / f"{wem_id}.wem"
        worker = WemConvertWorker(Path(audio_path), wem_path, wem_id)
        worker.finished_ok.connect(lambda length_ms: self.after_edit(stage(length_ms)))
        worker.failed.connect(lambda message: self.toastRequested.emit(f"{Path(audio_path).name} was not added: {message}"))
        if self._workers.start_write("convert", worker, self._notify_write):
            self.set_status(localized("Converting %1 to WEM…", Path(audio_path).name))

    # Draft.

    @pyqtSlot()
    def undo(self):
        self.after_edit(self._session.undo())

    @pyqtSlot()
    def redo(self):
        self.after_edit(self._session.redo())

    @pyqtSlot(result="QVariant")
    def changeRows(self):
        return self._session.change_rows()

    @pyqtSlot(str)
    def revertChange(self, rev):
        self.after_edit(self._session.revert_change(rev))

    @pyqtSlot()
    def resetAll(self):
        self.after_edit(self._session.reset_all())

    def set_status(self, text: str):
        self._session.status = text
        self.statusChanged.emit()

    @pyqtSlot(float, result=str)
    def formatTime(self, ms):
        return fmt_time(ms)

    @pyqtSlot(float, result=str)
    def formatShort(self, ms):
        return fmt_short(ms)

    @pyqtSlot(str, result="QVariant")
    def parseTime(self, text):
        return parse_time(text)

    # Apply, Export and Import.

    def _notify_write(self, title, message, _sticker):
        self.toastRequested.emit(message.split("\n")[0])

    def _refuse_if_writing(self):
        return refuse_if_writing(self._notify_write)

    def draft_payload(self):
        # The added WEMs with their files and the object patches grouped by bnk, as the apply and the mod package take them.
        state = self._session.draft_state()
        wem_dir = get_game_hirc_draft_wem_dir(self._session.game_id)
        media_adds = [dict(source, path=str(wem_dir / f"{source['id']}.wem")) for bank in state["banks"] for source in bank["added"]]
        object_patches = [{"pck_name": bank["pck"], "bnk_id": bank["bnk"], "objects": bank["patches"]} for bank in state["banks"] if bank["patches"]]
        return media_adds, object_patches

    @staticmethod
    def added_wem_replacements(media_adds: list) -> dict:
        # The added WEMs travel as adds, which the rebuild and the Mod Manager move to a free id if the game takes theirs.
        replacements = {}
        for media_add in media_adds:
            replacements.setdefault(media_add["pck"], {})[str(media_add["id"])] = {
                "wem_path": str(media_add["path"]), "file_type": "wem", "lang_id": 0, "bnk_id": None,
                "sound_name": media_add.get("name", ""), "is_add": True}
        return replacements

    def refresh_changes_in_game(self):
        # Whether the draft applied last is still in the game, for the Remove from Game button.
        self._changes_in_game = has_changes(load_applied_changes(self._session.game_id)[HIRC_EDITOR])
        self.changesInGameChanged.emit()

    def put_changes_in_game(self, media_adds: list, object_patches: list, start_text: str, result_text, failure_text: str):
        # The editor's part of the game becomes this draft, or nothing, and the game audio is rebuilt with every page's changes.
        # result_text turns the rebuild's summary into the toast.
        if self._refuse_if_writing():
            return
        game_id = self._session.game_id
        streaming_root, persistent_root = get_game_audio_dirs(game_id)
        if streaming_root is None or persistent_root is None or not streaming_root.exists():
            self.toastRequested.emit(localized("The game's audio folders are not set. Set the game folder in Settings."))
            return
        self.stopPlayback()
        result = {}

        def work():
            stored_paths_by_id = store_hirc_editor_wems(game_id, {media_add["id"]: media_add["path"] for media_add in media_adds})
            stored_adds = [dict(media_add, path=stored_paths_by_id[media_add["id"]]) for media_add in media_adds]
            changes = page_changes(replacements=self.added_wem_replacements(stored_adds), hirc_object_patches=object_patches)
            result["summary"] = apply_page_changes(game_id, HIRC_EDITOR, changes, streaming_root, persistent_root)
            prune_hirc_editor_wems(game_id, stored_paths_by_id)

        def on_done():
            self.refresh_changes_in_game()
            text = result_text(result["summary"]) if "summary" in result else failure_text
            self.set_status(text)
            self.toastRequested.emit(text)

        self.set_status(start_text)
        self._workers.start_write("apply", FunctionWorker(work), self._notify_write, on_done=on_done)

    @pyqtSlot()
    def applyChanges(self):
        # An empty draft applied takes the editor's earlier changes out of the game.
        media_adds, object_patches = self.draft_payload()
        if not media_adds and not object_patches:
            if self._changes_in_game:
                self.removeChangesFromGame()
            else:
                self.toastRequested.emit(localized("Nothing staged to apply."))
            return
        draft_banks = {(group["pck_name"], int(group["bnk_id"])) for group in object_patches}

        def result_text(summary):
            # The toast counts the draft's banks and WEMs the game took, as the rebuild also rewrites what the other pages put in the game.
            rewritten = [bank for bank in draft_banks if bank[0] not in summary["failed_pcks"] and bank[1] not in summary["missing_bnk_ids"]]
            added = [media_add for media_add in media_adds if media_add["pck"] not in summary["skipped_missing_original"]]
            return localized("Applied to the game: %1 bank(s) rewritten, %2 WEM(s) added.", len(rewritten), len(added))

        self.put_changes_in_game(media_adds, object_patches, localized("Applying the draft to the game…"), result_text,
                                 localized("Apply failed; nothing in the draft was lost. See the log for details."))

    @pyqtSlot()
    def removeChangesFromGame(self):
        # Take the editor's changes out of the game and keep the draft, for a game with only the other pages' changes.
        self.put_changes_in_game([], [], localized("Removing the changes from the game…"), lambda summary: localized("Changes removed from the game."),
                                 localized("Remove from Game failed; nothing in the draft was lost. See the log for details."))

    @pyqtSlot(result=str)
    def browseThumbnail(self):
        return NativeDialogs.get_open_file(localized("Select Thumbnail Image"), filter_str=localized("Images (%1);;All Files (*)", "*.png *.jpg *.jpeg *.bmp"),
                                           remember_key="thumbnail") or ""

    @pyqtSlot(str, str, str, str, str)
    def exportMod(self, name, author, version, description, thumbnail_path):
        media_adds, object_patches = self.draft_payload()
        if not media_adds and not object_patches:
            self.toastRequested.emit(localized("Nothing staged to export."))
            return
        if self._refuse_if_writing():
            return
        missing = [media_add["path"] for media_add in media_adds if not Path(media_add["path"]).exists()]
        if missing:
            self.toastRequested.emit(localized("A staged WEM is missing on disk: %1", missing[0]))
            return
        version = version or "1.0.0"
        file_name = NativeDialogs.get_save_file(
            localized("Save Mod Package"),
            filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.MOD_FILE_EXT_UPPER, app_config.MOD_FILE_EXT),
            remember_key="save_mod",
            default_filename=f"{(name or 'mod').replace(' ', '_')}_v{version}{app_config.MOD_FILE_EXT}",
        )
        if not file_name:
            return
        if not file_name.lower().endswith(app_config.MOD_FILE_EXT.lower()):
            file_name += app_config.MOD_FILE_EXT
        replacements = self.added_wem_replacements(media_adds)
        metadata = {"name": name or "Untitled", "author": author or "", "version": version, "description": description or ""}
        game_id = self._session.game_id
        result = {}

        def work():
            ModPackageManager(game_id=game_id).create_mod_package(file_name, metadata, replacements, thumbnail_path.strip() or None,
                                                                  hirc_object_patches=object_patches)
            result["name"] = Path(file_name).name

        def on_done():
            self.toastRequested.emit(localized("Mod package created: %1", result["name"]) if "name" in result else localized("Export failed. See the log for details."))

        self._workers.start_write("export", FunctionWorker(work), self._notify_write, on_done=on_done)

    @pyqtSlot()
    def importModForEditing(self):
        # A HIRC-editor mod replaces the draft; a plain replacement mod belongs in the Browser.
        if self._refuse_if_writing():
            return
        file_name = NativeDialogs.get_open_file(
            localized("Import Mod for Editing"),
            filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.MOD_FILE_EXT_UPPER, app_config.MOD_FILE_EXT),
            remember_key="import_mod",
        )
        if not file_name:
            return
        game_id = self._session.game_id
        package_manager = ModPackageManager(game_id=game_id)
        try:
            metadata = package_manager.validate_mod_package(file_name)
        except Exception as e:
            self.toastRequested.emit(localized("Not a valid mod package: %1", e))
            return
        if not is_hirc_mod(metadata):
            self.toastRequested.emit(localized("This is an audio-replacement mod, not a HIRC edit: import it from the Browser."))
            return
        wem_dir = get_game_hirc_draft_wem_dir(game_id)
        result = {}

        def work():
            # Inflating the package is the heavy part; the draft itself is rebuilt back on the GUI thread.
            added = {}
            with tempfile.TemporaryDirectory(prefix="hirc_import_", dir=str(get_temp_dir())) as extract_dir:
                with zipfile.ZipFile(file_name) as package:
                    package.extractall(extract_dir)
                for pck_name, entries in package_manager._normalize_metadata_replacements(metadata).items():
                    for info in entries.values():
                        packaged_wem = Path(extract_dir) / info.get("wem_file", "")
                        if not info.get("is_add") or not info.get("wem_file") or not packaged_wem.exists():
                            continue
                        wem_id = int(info["file_id"])
                        wem_dir.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(packaged_wem, wem_dir / f"{wem_id}.wem")
                        added[wem_id] = dict(added_source(f"{wem_id}.wem", 0.0, pck_name), name=info.get("sound_name") or str(wem_id))
            result["added"] = added

        def on_done():
            if "added" not in result:
                self.toastRequested.emit(localized("Import failed. See the log for details."))
                return
            self.stopPlayback()
            self._session.discard_draft()
            for wem_id in result["added"]:
                MEDIA.forget(wem_id)
            if metadata.get("hirc_object_patches"):
                state = self.imported_draft_state(metadata["hirc_object_patches"], result["added"])
            else:
                state = self.legacy_draft_state(metadata.get("hirc_patches") or [], metadata.get("hirc_playlist_patches") or [], result["added"])
            self._session.restore_draft(state)
            self.save_draft()
            self.set_status(localized("Imported '%1' for editing (%2 change(s)).", metadata.get("name", "mod"), len(self._session.change_rows())))
            self.publish_all()

        self._workers.start_write("import", FunctionWorker(work), self._notify_write, on_done=on_done)

    # Playback.

    @pyqtProperty(bool, notify=playbackChanged)
    def playing(self):
        return self._play_state.get("playing", False)

    @pyqtProperty(bool, notify=playbackChanged)
    def paused(self):
        return self._paused

    @pyqtProperty("QVariant", notify=playbackChanged)
    def playSegmentId(self):
        return self._play_state.get("segment_id")

    @pyqtProperty("QVariant", notify=playbackChanged)
    def playItemId(self):
        return self._play_state.get("item_id")

    @pyqtProperty(float, notify=playbackChanged)
    def playPosition(self):
        return float(self._play_state.get("position", 0.0))

    @pyqtProperty(str, notify=playbackChanged)
    def playStatus(self):
        state = self._play_state
        if self._paused:
            return localized("<b>Paused.</b> Press Play to go on.")
        if not state.get("playing"):
            return localized("<b>Stopped.</b>")
        position = state.get("position", 0.0)
        where = localized(" · pre-entry") if position < state.get("entry", 0) else localized(" · post-exit") if position > state.get("exit", 0) else ""
        parts = [localized("<b>Playing the loop seam</b>") if state.get("seam") else localized("<b>Playing</b>"),
                 localized("transition segment %1", state.get("segment_id")) if state.get("transition") else localized("segment %1", state.get("segment_id"))]
        if state.get("pass", 1) > 1:
            parts.append(localized("pass %1", state["pass"]))
        text = " · ".join(parts) + where
        if state.get("pre_entry"):
            text += localized(" · next pass already sounding (pre-entry)")
        if state.get("post_exit"):
            text += localized(" · previous pass still sounding (post-exit)")
        if state.get("loading"):
            text += localized(" · loading audio…")
        return text

    def playback_scope(self):
        # The engine gets its own copy of the segments it can play, so editing the page never races the audio thread.
        bank, playlist = self._session.bank(), self._session.playlist()
        segment_ids = set()
        if playlist is not None:
            segment_ids.update(leaf["seg"] for leaf in tree_leaves(playlist["tree"]))
            segment_ids.update(rule["trans_seg"] for rule in playlist["rules"] if rule["trans_seg"])
        if self._session.segment_id is not None:
            segment_ids.add(self._session.segment_id)
        segments = {segment_id: bank.cur["segments"][segment_id] for segment_id in segment_ids if segment_id in bank.cur["segments"]}
        track_ids = {track_id for segment in segments.values() for track_id in segment["tracks"]}
        tracks = {track_id: bank.cur["tracks"][track_id] for track_id in track_ids if track_id in bank.cur["tracks"]}
        return copy_model({"segments": segments, "tracks": tracks}), copy_model(playlist) if playlist is not None else None

    def refresh_engine_model(self):
        if self._engine.playing and self._session.bank() is not None:
            model, playlist = self.playback_scope()
            self._engine.set_model(model, playlist)

    def ensure_audio_output(self):
        if self._workers.is_running("audio"):
            return
        worker = AudioOutputWorker(self._engine)
        worker.played.connect(self._on_played)
        self._workers.start("audio", worker)

    def prepare_playback(self):
        model, playlist = self.playback_scope()
        self._engine.set_model(model, playlist)
        # The open segment plays first, so its WEMs decode before the rest of the playlist's.
        open_track_ids = model["segments"].get(self._session.segment_id, {"tracks": []})["tracks"]
        open_tracks = [model["tracks"][track_id] for track_id in open_track_ids if track_id in model["tracks"]]
        wem_ids = [clip["src"] for track in open_tracks + list(model["tracks"].values()) for clip in track["clips"]]
        self.request_decode(list(dict.fromkeys(wem_ids)), want_pcm=True)
        self.ensure_audio_output()

    @pyqtSlot(str, float, float, float, bool)
    def play(self, mode, cursor_ms, selection_start, selection_end, loop_on):
        segment = self._session.segment()
        if segment is None:
            return
        self.prepare_playback()
        if self._paused:
            self._paused = False
            self._engine.resume_at(self._play_state, self._play_state["position"])
        else:
            selection = (selection_start, selection_end) if selection_start >= 0 and selection_end > selection_start else None
            if not self._engine.start(mode, segment["id"], cursor_ms, selection, loop_on):
                self.toastRequested.emit(localized("This playlist has nothing to play."))
                return
        self._play_state = dict(self._engine.snapshot(self._played_frame), playing=True)
        self.playbackChanged.emit()

    @pyqtSlot()
    def pausePlayback(self):
        if not self._engine.playing:
            return
        self._play_state = dict(self._engine.pause(self._played_frame), playing=False)
        self._paused = True
        self.playbackChanged.emit()

    @pyqtSlot()
    def stopPlayback(self):
        was_active = self._engine.playing or self._paused
        self._engine.stop()
        self._paused = False
        if was_active:
            self._play_state = dict(self._play_state, playing=False)
            self.playbackChanged.emit()

    @pyqtSlot()
    def playSeam(self):
        segment = self._session.segment()
        if segment is None:
            return
        self._paused = False
        self.prepare_playback()
        self._engine.start_seam(segment["id"])
        self.playbackChanged.emit()

    @pyqtSlot(float)
    def seek(self, ms):
        state = self._play_state
        if not self._engine.playing or state.get("segment_id") != self._session.segment_id:
            return
        self._engine.resume_at(state, ms if ms < state["exit"] else state["entry"])

    @pyqtSlot()
    def skipToNext(self):
        if self._engine.playing:
            self._engine.skip_to_next()

    @pyqtSlot(bool)
    def setLoop(self, on):
        self._engine.loop_on = on

    @pyqtSlot("QVariant")
    def setTrackGains(self, gains):
        self._engine.set_track_gains(plain(gains) or {})

    def _on_played(self, frame):
        self._played_frame = frame
        if self._paused:
            return
        state = self._engine.snapshot(frame)
        if not state.get("playing") and not self._play_state.get("playing"):
            return
        followed = state.get("segment_id")
        # In playlist mode the page follows the music: each segment opens while it plays.
        if self._engine.mode == "playlist" and state.get("playing") and followed is not None and not state.get("transition"):
            if followed != self._session.segment_id or (state.get("item_id") and state["item_id"] != self._session.item_id):
                self._session.open_segment(followed)
                if state.get("item_id"):
                    self._session.item_id = state["item_id"]
                self.publish_views()
        self._play_state = state
        self.playbackChanged.emit()
