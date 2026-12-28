import difflib
import json
import os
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
from src.games.game_registry import get_game
from src.gui import alert_dialogs
from src.gui.bridges.base_worker import BaseWorker, FunctionWorker, WorkerRegistry, game_write_state, refuse_if_writing
from src.gui.bridges.hirc_audio_media import MEDIA, wave_needs_samples
from src.gui.bridges.hirc_editor_model import (
    added_source,
    join_bnk_key,
    change_rev,
    copy_model,
    fmt_short,
    fmt_time,
    parse_number,
    parse_time,
    parse_wem_id,
    patch_groups,
    split_change_rev,
    typed_time,
)
from src.gui.bridges.hirc_editor_session import WAITING_BNKS_KEY, EditorSession
from src.gui.bridges.hirc_legacy_drafts import older_mod_draft_state, upgrade_first_editor_draft
from src.gui.bridges.hirc_music_cards import property_cards
from src.gui.bridges.hirc_music_library import scan_music_library
from src.gui.bridges.hirc_music_objects import MusicObjects
from src.gui.bridges.hirc_playback import AudioOutputWorker, PlaybackEngine
from src.gui.bridges.hirc_state_triggers import STATE_EDITS_KEY, STATE_TARGETS, StateTriggers
from src.gui.bridges.hirc_switch_model import GROUP_TYPE_STATE
from src.gui.file_dialogs import FileDialogs
from src.mods.applied_changes import HIRC_EDITOR, changes_in_game, has_changes, hirc_patch_groups, load_applied_changes, page_changes
from src.mods.game_rebuild import apply_page_changes
from src.mods.legacy_mods import mark_first_editor_adds
from src.mods.package_manager import ModPackageManager, is_hirc_mod
from src.settings.config_manager import get_game_audio_dirs, get_game_hirc_draft_file, get_game_hirc_draft_wem_dir, get_temp_dir
from src.system.atomic_files import replaced_when_written
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.hirc_node_props import props_holder
from src.wwise.hirc_objects import (
    HIRC_TYPE_MUSIC_RANSEQ,
    HIRC_TYPE_MUSIC_SEGMENT,
    HIRC_TYPE_MUSIC_SWITCH,
    HIRC_TYPE_MUSIC_TRACK,
    TRACK_TYPE_SWITCH,
    VOLUME_PROP_ID,
)
from src.wwise.hirc_music_bnk import default_switch_subtrack, tree_leaves
from src.wwise.hirc_switch_edits import ANY_KEY

logger = get_logger(__name__)

AUDIO_FILE_PATTERNS = "*.wav *.mp3 *.ogg *.flac *.m4a *.wem"


def plain(value):
    return value.toVariant() if hasattr(value, "toVariant") else value


OBJECT_EDITS_KEY = "objects"
DRAFT_TARGETS = {"trkvol", "auto", "autoadd", "sw", "swpaths", "swargs"}


def selection_of(selection_start: float, selection_end: float):
    # The page sends -1 for no selection.
    if selection_start >= 0 and selection_end > selection_start:
        return (selection_start, selection_end)
    return None


def position_in_pass(state: dict, ms: float) -> float:
    # A pass goes on from a point inside what it plays, and from its Entry for any other: a selection plays from its start to its end only.
    lowest = state["entry"] if state.get("plain") else 0
    return ms if lowest <= ms < state["exit"] else state["entry"]


class ScanLibraryWorker(BaseWorker):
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
            logger.exception("Library scan failed")
            self.failed.emit(str(e))
            return
        if self.is_cancelled():
            return
        try:
            upgrade_first_editor_draft(self.game_id, {summary["key"]: summary for summary in library["summaries"]})
        except Exception:
            logger.exception("The first editor's draft could not be converted")
        self.finished_ok.emit(dict(library, game_id=self.game_id))


class ConvertWemWorker(BaseWorker):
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
                shutil.copyfile(self.audio_path, self.wem_path)
            else:
                AudioConverter().any_to_vorbis_wem(str(self.audio_path), output_file=str(self.wem_path))
            MEDIA.forget(self.wem_id)
            if not MEDIA.process(self.wem_id, want_pcm=True):
                self.failed.emit(localized("The converted WEM couldn't be decoded."))
                return
            self.finished_ok.emit(MEDIA.get_pcm(self.wem_id).length_ms)
        except Exception as e:
            logger.exception("WEM conversion failed")
            self.failed.emit(str(e))


class MusicRowsModel(QAbstractListModel):
    # The music list as a model that changes row by row, so expanding a bank or typing a search keeps the scroll.
    ROLE_NAMES = ["kind", "key", "rowId", "label", "sub", "open", "on", "edited", "top", "depth", "expandable", "icon"]
    FIELDS = ["kind", "key", "id", "label", "sub", "open", "on", "edited", "top", "depth", "expandable", "icon"]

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
        return self.rows[index.row()].get(self.FIELDS[field_index])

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

    @pyqtSlot(str, "QVariant", str, result=int)
    def indexOf(self, kind, row_id, key):
        for index, row in enumerate(self.rows):
            if row["kind"] == kind and (not key or row["key"] == key) and (row_id is None or str(row["id"]) == str(row_id) or row["key"] == row_id):
                return index
        return -1


class HircEditorBridge(QObject):
    playlistChanged = pyqtSignal()
    segmentChanged = pyqtSignal()
    timelineFieldsChanged = pyqtSignal()
    draftChanged = pyqtSignal()
    statusChanged = pyqtSignal()
    scanChanged = pyqtSignal()
    waveRevisionChanged = pyqtSignal()
    toastRequested = pyqtSignal(str)
    revealRequested = pyqtSignal(str, str, str, bool)
    mediaReady = pyqtSignal("quint64")
    playbackChanged = pyqtSignal()
    optionsChanged = pyqtSignal()
    pcmWanted = pyqtSignal("quint64")
    pageChanged = pyqtSignal()
    subtracksChanged = pyqtSignal()
    changesInGameChanged = pyqtSignal()
    writeStatusReported = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self._workers = WorkerRegistry("hirc_editor")
        self._rows_model = MusicRowsModel(self)
        self._objects = MusicObjects()
        self._objects.draft_pieces = self.draft_pieces
        self._session = EditorSession(app_config.GAME_ID)
        self._session.history_parts[OBJECT_EDITS_KEY] = self._objects
        self._states = StateTriggers()
        self._session.history_parts[STATE_EDITS_KEY] = self._states
        self._states_view = {}
        self._page_view = {}
        self._switch_view = {}
        self._properties_view = {}
        self._change_count = 0
        self._changes_in_game = False
        self._playlist_view = {}
        self._segment_view = {}
        self._timeline_fields_view = {}
        self._scanning = False
        self._scan_status = ""
        self._wave_revision = 0
        self._wave_pixels_per_second = 0.0
        self._decode_queue = queue.Queue()
        self._decode_lock = threading.Lock()
        self._decode_wanted = set()
        self._decode_stop = threading.Event()
        self.mediaReady.connect(self._on_media_ready)
        self.writeStatusReported.connect(self.set_status)
        game_write_state().busyChanged.connect(self._refresh_changes_in_game)
        # The engine asks for audio from the output thread, so the request crosses to this thread through a signal.
        self._engine = PlaybackEngine(MEDIA.get_pcm, self.pcmWanted.emit)
        self.pcmWanted.connect(lambda wem_id: self.request_decode([wem_id], want_pcm=True))
        self._play_state = {"playing": False}
        self._paused = False
        self._play_start = None
        self._reported_unplayable = set()
        self._played_frame = 0.0
        self._subtrack_choices = {}
        self._scan_again = False

    @pyqtProperty(QObject, constant=True)
    def musicRows(self):
        return self._rows_model

    @pyqtProperty("QVariant", notify=pageChanged)
    def page(self):
        return self._page_view

    @pyqtProperty("QVariant", notify=pageChanged)
    def switchView(self):
        return self._switch_view

    @pyqtProperty("QVariant", notify=pageChanged)
    def propertiesView(self):
        return self._properties_view

    @pyqtProperty("QVariant", notify=pageChanged)
    def statesView(self):
        return self._states_view

    @pyqtProperty("QVariant", notify=playlistChanged)
    def playlist(self):
        return self._playlist_view

    @pyqtProperty("QVariant", notify=segmentChanged)
    def segment(self):
        return self._segment_view

    @pyqtProperty("QVariant", notify=timelineFieldsChanged)
    def timelineFields(self):
        return self._timeline_fields_view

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

    @pyqtSlot()
    def unloadAll(self):
        self.stopPlayback()
        self._workers.cancel("scan")
        previous = self._session
        self._session = EditorSession(app_config.GAME_ID)
        self._session.query = previous.query
        self._session.filter = previous.filter
        self._objects = MusicObjects()
        self._objects.draft_pieces = self.draft_pieces
        self._session.history_parts[OBJECT_EDITS_KEY] = self._objects
        self._states = StateTriggers()
        self._session.history_parts[STATE_EDITS_KEY] = self._states
        self._scanning = False
        self._scan_status = ""
        self.scanChanged.emit()
        self.publish_all()
        self._refresh_changes_in_game()

    @pyqtSlot()
    def ensureMusicScanned(self):
        if self._session.library_loaded or self._workers.is_running("scan"):
            return
        self.refresh()

    @pyqtSlot()
    def refresh(self):
        # A scan asked for while one is still running, like a cancelled one after a game switch, runs once that one ends.
        if self._workers.is_running("scan"):
            self._scan_again = True
            return
        self._scan_again = False
        self._scanning = True
        self._scan_status = localized("Scanning the game's music banks…")
        self.scanChanged.emit()
        worker = ScanLibraryWorker(self._session.game_id)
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
        selection = (self._session.page, self._session.bnk_key, self._session.playlist_id, self._session.switch_id, self._session.segment_id)
        self._session.set_library(library)
        self._objects.set_library(library)
        self._states.set_library(library)
        MEDIA.configure(self._session.game_id, library["media_index"], get_game_hirc_draft_wem_dir(self._session.game_id))
        self._scanning = False
        self._scan_status = ""
        self.scanChanged.emit()
        if not self._session.bnks:
            draft_file = get_game_hirc_draft_file(self._session.game_id)
            try:
                state = json.loads(draft_file.read_text(encoding="utf-8")) if draft_file.exists() else {}
            except (OSError, ValueError) as e:
                logger.warning(f"Draft not loaded: {e}")
            else:
                # A draft whose banks a game update moved names their new pcks from now on.
                if self.restore_editor_draft(state):
                    self.save_draft()
                # A WEM the saved draft no longer lists is left over from a reset or an undone add, so it goes before any new undo history can want it.
                if "bnks" in state:
                    kept = {f"{source['id']}.wem" for entry in self._session.draft_state()["bnks"] for source in entry["added"]}
                    for wem_file in get_game_hirc_draft_wem_dir(self._session.game_id).glob("*.wem"):
                        if wem_file.name not in kept:
                            wem_file.unlink(missing_ok=True)
                self._refresh_changes_in_game()
        else:
            # A refresh reads the open banks again from the game's files, with the draft's edits on top as a start puts them.
            state = self._session.draft_state()
            self._session.bnks = {}
            if self._session.restore_draft(state):
                self.save_draft()
        playlist_count = sum(len(summary["playlists"]) for summary in library["summaries"])
        page, key, playlist_id, switch_id, segment_id = selection
        if key in self._session.summary_by_key:
            if page == "switch":
                self._session.select_switch(key, switch_id)
            elif page == "segment":
                self._session.select_segment_page(key, segment_id)
            else:
                self._session.select_playlist(key, playlist_id)
        if not self._session.page_view():
            self._session.select_first_playlist()
        library_bnk_count = len(library["summaries"])
        if playlist_count == 1 and library_bnk_count == 1:
            self._session.status = localized("Loaded 1 playlist in 1 bank.")
        elif playlist_count == 1:
            self._session.status = localized("Loaded 1 playlist in %1 banks.", library_bnk_count)
        elif library_bnk_count == 1:
            self._session.status = localized("Loaded %1 playlists in 1 bank.", playlist_count)
        else:
            self._session.status = localized("Loaded %1 playlists in %2 banks.", playlist_count, library_bnk_count)
        self.publish_all()

    def _on_scan_failed(self, text):
        self._scanning = False
        self._scan_status = ""
        self.scanChanged.emit()
        self.toastRequested.emit(localized("The music scan failed: %1", text))

    def editor_draft_state(self) -> dict:
        return dict(self._session.draft_state(), objects=self._objects.draft_state(), states=self._states.draft_state())

    def restore_editor_draft(self, state: dict) -> int:
        # A draft from the file or from a mod; one saved before Properties and states came in has neither.
        # Returns how many of its banks and edits it found in another pck, as after a game update moved them.
        moved = self._session.restore_draft(state)
        moved += self._objects.restore_draft(state.get("objects") or [])
        self._states.restore_draft(state.get("states") or {})
        # A track edited in Properties marks its segment in the music list, which needs the track's bank loaded to find the segment.
        for edit in self._objects.edits.values():
            pck_name, _, bnk_id = edit["key"].rpartition(":")
            key = None
            if edit["type"] == HIRC_TYPE_MUSIC_TRACK and bnk_id.isdecimal():
                key = self._session.find_bnk_key(pck_name, int(bnk_id))
            if key is not None:
                self._session.ensure_bnk(key)
        return moved

    def save_draft(self):
        draft_file = get_game_hirc_draft_file(self._session.game_id)
        try:
            draft_file.parent.mkdir(parents=True, exist_ok=True)
            with replaced_when_written(draft_file) as partial_draft:
                partial_draft.write_text(json.dumps(self.editor_draft_state(), indent=1), encoding="utf-8")
        except OSError as e:
            logger.warning(f"Draft not saved: {e}")
            self.toastRequested.emit(localized("The draft could not be saved: %1", e))

    @pyqtSlot()
    def retranslate(self):
        self.optionsChanged.emit()
        self.playbackChanged.emit()
        self.publish_all()

    def publish_all(self):
        self.publish_rows()
        self.publish_views()
        self.publish_draft()

    def publish_draft(self):
        self._change_count = len(self.change_rows())
        self.draftChanged.emit()

    def publish_rows(self):
        self._rows_model.set_rows(self._session.music_rows())

    def publish_views(self):
        # Segment mode plays the open segment, so opening another one stops it, playing or paused, and Play starts the new one.
        # Playlist mode goes on, since there the page follows the music.
        if self._engine.mode == "segment" and (self._engine.playing or self._paused) and self._play_state.get("segment_id") != self._session.segment_id:
            self.stopPlayback()
        if self._session.segment() is None:
            self.stopPlayback()
        if self._session.page == "playlist" and self._session.playlist() is not None:
            self._playlist_view = self._session.playlist_view()
        else:
            self._playlist_view = {}
        self._segment_view = self._session.segment_view()
        self._timeline_fields_view = self._session.timeline_fields_view()
        self._page_view = self._session.page_view()
        self._switch_view = self._session.switch_view()
        self._states_view = self._states.view(self.switch_state_groups()) if self._switch_view else {}
        session = self._session
        bnk, object_id = session.bnk(), session.properties_object_id()
        if bnk is None or object_id is None or self._objects.object_bnk(bnk.key) is None:
            self._properties_view = {}
        else:
            try:
                cards = property_cards(self._objects, bnk, object_id, session.object_label)
            except Exception:
                logger.exception(f"Properties of {object_id} not built")
                cards = []
            chips = session.properties_chips()
            selected = next((chip["key"] for chip in chips if chip["id"] == object_id), "")
            self._properties_view = dict(self._objects.copies_view(object_id, bnk.key), chips=chips, selected=selected, id=object_id, key=bnk.key,
                                         label=session.object_label(object_id), cards=cards)
        self.playlistChanged.emit()
        self.segmentChanged.emit()
        self.timelineFieldsChanged.emit()
        self.pageChanged.emit()
        self.statusChanged.emit()
        self.request_wave_audio()

    @pyqtSlot(float)
    def setWaveZoom(self, pixels_per_second):
        self._wave_pixels_per_second = pixels_per_second
        self.request_wave_audio()

    def refresh_audio_tools(self):
        MEDIA.converter = AudioConverter()
        MEDIA.failed = set()
        self.request_wave_audio()

    def request_wave_audio(self):
        bnk, segment = self._session.bnk(), self._session.segment()
        if bnk is None or segment is None:
            return
        wem_ids = [clip["src"] for track_id in segment["tracks"] for clip in (bnk.track(track_id) or {"clips": []})["clips"]]
        self.request_decode(wem_ids, want_pcm=False)
        if wave_needs_samples(self._wave_pixels_per_second):
            self.request_decode(wem_ids, want_pcm=True)

    def after_edit(self, changed: bool):
        if changed:
            self.save_draft()
            self.publish_rows()
            self.publish_draft()
            if self._engine.playing and self._session.bnk() is not None:
                model, playlist = self.playback_scope()
                self._engine.set_model(model, playlist)
        self.publish_views()

    def request_decode(self, wem_ids: list, want_pcm: bool):
        # A WEM listed twice is queued once, since the second finds it wanted.
        unplayable = []
        for wem_id in wem_ids:
            with self._decode_lock:
                if (wem_id, want_pcm) in self._decode_wanted:
                    continue
                if not MEDIA.needs_work(wem_id, want_pcm):
                    if want_pcm and MEDIA.get_pcm(wem_id) is None and wem_id not in unplayable:
                        unplayable.append(wem_id)
                    continue
                self._decode_wanted.add((wem_id, want_pcm))
            self._decode_queue.put((wem_id, want_pcm))
        for wem_id in unplayable:
            self.player_cannot_play(wem_id)
        self.ensure_decoder()

    def player_cannot_play(self, wem_id: int):
        # The player stops waiting for a WEM that will not decode, and a failed decode it waited for is told once.
        if self._engine.media_failed(wem_id) and wem_id in MEDIA.failed and wem_id not in self._reported_unplayable:
            self._reported_unplayable.add(wem_id)
            self.toastRequested.emit(localized("WEM %1 could not be decoded, so it plays as silence; the log has the reason.", wem_id))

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
        if wem_id in MEDIA.failed:
            self.player_cannot_play(wem_id)
        else:
            self._engine.media_arrived(wem_id)
        self._wave_revision += 1
        self.waveRevisionChanged.emit()

    @pyqtSlot(str)
    def setQuery(self, text):
        self._session.query = text
        self.publish_rows()

    @pyqtSlot(str, "QVariant")
    def selectSwitch(self, key, switch_id):
        self.stopPlayback()
        self._session.select_switch(key, int(plain(switch_id)))
        self.publish_all()

    @pyqtSlot(str, "QVariant")
    def selectSegment(self, key, segment_id):
        self.stopPlayback()
        self._session.select_segment_page(key, int(plain(segment_id)))
        self.publish_all()

    @pyqtSlot("QVariant")
    def openChild(self, child_id):
        session, child_id = self._session, int(plain(child_id))
        bnk = session.bnk()
        if bnk is None or not child_id:
            return
        if child_id in bnk.cur["playlists"]:
            self.selectPlaylist(bnk.key, child_id)
        elif child_id in bnk.cur["switches"]:
            self.selectSwitch(bnk.key, child_id)
        elif child_id in bnk.cur["segments"]:
            self.selectSegment(bnk.key, child_id)
        else:
            self.toastRequested.emit(localized("Object %1 is not in this bank.", child_id))

    @pyqtSlot(str)
    def setPropertiesTarget(self, key):
        self._session.properties_target = key
        self.publish_views()

    def switch_state_groups(self) -> list:
        switch = self._session.switch()
        return [argument["group_id"] for argument in (switch or {}).get("arguments", []) if argument["group_type"] == GROUP_TYPE_STATE]

    def draft_switch_group_states(self) -> dict:
        states_by_group = defaultdict(set)
        for bnk in self._session.bnks.values():
            for switch in bnk.cur["switches"].values():
                for position, argument in enumerate(switch.get("arguments", [])):
                    states_by_group[argument["group_id"]].update(path["keys"][position] for path in switch.get("paths", []) if path["keys"][position] != ANY_KEY)
        return dict(states_by_group)

    def follow_renamed(self, renamed_group_ids: dict, renamed_states_by_group: dict) -> list:
        snapshots = []
        for bnk in self._session.bnks.values():
            before = bnk.snapshot()
            changed = False
            for switch in bnk.cur["switches"].values():
                for position, argument in enumerate(switch.get("arguments", [])):
                    if argument["group_id"] in renamed_group_ids:
                        argument["group_id"] = renamed_group_ids[argument["group_id"]]
                        changed = True
                    renamed = renamed_states_by_group.get(argument["group_id"]) or {}
                    for path in switch.get("paths", []):
                        if path["keys"][position] in renamed:
                            path["keys"][position] = renamed[path["keys"][position]]
                            changed = True
            if changed:
                snapshots.append((bnk.key, before))
        if snapshots:
            self._session.after_model_change()
        return snapshots

    def edit_target(self, target: str, value, row: int = -1, column: str = "", action: str = "set"):
        if self._refuse_if_writing():
            self.publish_views()
            return
        kind = target.split("|")[0]
        known_names = dict(self._states.names)
        before_states, before_objects = self._states.snapshot(), self._objects.snapshot()
        bnk_snapshots = []
        try:
            if kind in DRAFT_TARGETS:
                changed = self._session.edit_draft_target(target, value, row, column, action)
            elif kind in STATE_TARGETS:
                changed = self._states.edit_target(target, value, row, column, action, self.switch_state_groups(), self.draft_switch_group_states())
                renamed_group_ids, renamed_states_by_group = self._states.take_renamed()
                bnk_snapshots = self.follow_renamed(renamed_group_ids, renamed_states_by_group)
                self._objects.follow_renamed(renamed_group_ids, renamed_states_by_group)
            else:
                changed = self._objects.edit_target(self._session.bnk(), target, value, row, column, action)
        except Exception as e:
            # A failed edit leaves the states and triggers as they were, as the banks and the Properties edits do on their own.
            self._states.restore(before_states)
            for key, data in bnk_snapshots:
                self._session.bnks[key].restore(data)
            if not isinstance(e, (ValueError, KeyError, IndexError)):
                raise
            self.toastRequested.emit(str(e) if isinstance(e, ValueError) else localized("That value can't be set here."))
            self.publish_views()
            return
        if kind in DRAFT_TARGETS:
            # A name typed for the id a cell already had changes nothing, but the draft keeps it to show it.
            if not changed and self._states.names != known_names:
                self.save_draft()
        elif changed and kind in STATE_TARGETS:
            self._session.push_undo([(STATE_EDITS_KEY, before_states), (OBJECT_EDITS_KEY, before_objects)] + bnk_snapshots)
            self._session.status = localized("States and triggers changed.")
        elif changed:
            self._session.push_undo([(OBJECT_EDITS_KEY, before_objects)])
            self._session.status = localized("%1 changed.", self._session.object_label(int(target.split("|")[2])))
        self.after_edit(changed)

    def edit_typed(self, edit):
        # An edit that refuses a typed value says why in a toast, and the page shows the value it had.
        try:
            changed = edit()
        except ValueError as e:
            self.toastRequested.emit(str(e))
            self.publish_views()
            return
        self.after_edit(changed)

    @pyqtSlot(str, "QVariant")
    def setField(self, target, value):
        self.edit_target(target, plain(value))

    @pyqtSlot(str)
    def clearField(self, target):
        self.edit_target(target, "", action="clear")

    @pyqtSlot(str)
    def resetField(self, target):
        self.edit_target(target, None, action="reset")

    @pyqtSlot(str, int, str, "QVariant")
    def setCell(self, target, row, column, value):
        self.edit_target(target, plain(value), row, column)

    @pyqtSlot(str)
    def addRow(self, target):
        self.edit_target(target, None, action="add")

    @pyqtSlot(str, int)
    def removeRow(self, target, row):
        self.edit_target(target, None, row, action="remove")

    @pyqtSlot(str, int, int)
    def moveRow(self, target, row, delta):
        self.edit_target(target, delta, row, action="move")

    @pyqtSlot("QVariant")
    def revertProperties(self, object_id):
        before = self._objects.snapshot()
        if self._objects.revert([int(plain(object_id))]):
            self._session.push_undo([(OBJECT_EDITS_KEY, before)])
            self._session.status = localized("Change reverted.")
            self.after_edit(True)

    @pyqtSlot(str)
    def setFilter(self, key):
        self._session.filter = key
        self.publish_rows()

    @pyqtSlot(str)
    def toggleBnk(self, key):
        self._session.toggle_bnk(key)
        self.publish_rows()

    @pyqtSlot(str, "QVariant")
    def toggleSwitch(self, key, switch_id):
        self._session.toggle_switch(key, int(plain(switch_id)))
        self.publish_rows()

    @pyqtSlot(str, "QVariant")
    def selectPlaylist(self, key, playlist_id):
        self.stopPlayback()
        self._session.select_playlist(key, int(plain(playlist_id)))
        self.publish_all()

    @pyqtSlot(str)
    def reveal(self, kind):
        session = self._session
        page = session.page_view()
        if not page:
            return
        session.open_bnks.add(session.bnk_key)
        for switch_id in (page["switch_id"], session.switch_id if session.page == "switch" else 0):
            if switch_id:
                session.open_switch_chain(session.bnk_key, switch_id)
        row_kind, target = {"bnk": ("bnk", session.bnk_key), "sw": ("switch", str(page["switch_id"])), "self": (session.page, str(page["id"]))}[kind]
        self.publish_rows()
        cleared = self._rows_model.indexOf(row_kind, target, session.bnk_key) < 0
        if cleared:
            session.query = ""
            session.filter = "all"
            self.publish_rows()
        self.revealRequested.emit(row_kind, target, session.bnk_key, cleared)

    @pyqtSlot("QVariant")
    def selectItem(self, item_id):
        self.stopPlayback()
        session = self._session
        session.item_id = int(plain(item_id))
        found = session.node(session.item_id)
        if found and found["node"]["kind"] == "s" and session.bnk().segment(found["node"]["seg"]) is not None:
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

    @pyqtSlot("QVariant", int)
    def stepLoop(self, item_id, delta):
        self.after_edit(self._session.step_loop(int(plain(item_id)), delta))

    @pyqtSlot("QVariant")
    def toggleInfinite(self, item_id):
        self.after_edit(self._session.toggle_infinite(int(plain(item_id))))

    @pyqtSlot("QVariant", int)
    def setPlayType(self, item_id, rs_type):
        self.after_edit(self._session.set_play_type(int(plain(item_id)), rs_type))

    @pyqtSlot("QVariant", "QVariant")
    def setChance(self, item_id, value):
        self.edit_typed(lambda: self._session.set_chance(int(plain(item_id)), plain(value)))

    @pyqtSlot("QVariant", "QVariant")
    def setAvoid(self, item_id, value):
        self.edit_typed(lambda: self._session.set_avoid(int(plain(item_id)), plain(value)))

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
        self.edit_typed(lambda: self._session.set_item_field(key, plain(value)))

    @pyqtSlot()
    def revertPage(self):
        if self._refuse_if_writing():
            return
        session, bnk = self._session, self._session.bnk()
        if bnk is None:
            return
        before_bnk, before_objects = bnk.snapshot(), self._objects.snapshot()
        # The page's objects before the Revert count too, like a segment the draft added to the playlist, with the state objects their cards edited.
        object_ids = set(session.page_object_ids())
        changed = session.revert_page_structure(bnk)
        object_ids |= set(session.page_object_ids())
        changed = self._objects.revert(object_ids | self._objects.edits_owned_by(object_ids)) or changed
        if changed:
            session.push_undo([(bnk.key, before_bnk), (OBJECT_EDITS_KEY, before_objects)])
            session.after_model_change()
            session.status = localized("Reverted to the game's values.")
        self.after_edit(changed)

    @pyqtSlot(int, str, "QVariant")
    def setRuleField(self, rule_id, key, value):
        self.edit_typed(lambda: self._session.set_rule_field(rule_id, key, plain(value)))

    @pyqtSlot(int, str)
    def ruleAction(self, rule_id, action):
        self.after_edit(self._session.rule_action(rule_id, action))

    @pyqtSlot()
    def addRule(self):
        self.after_edit(self._session.add_rule())

    @pyqtSlot(str, "QVariant")
    def setSegmentField(self, key, value):
        value = plain(value)
        self.edit_typed(lambda: self._session.set_segment_field(key, typed_time(value) if key in ("entry", "exit", "dur") else value))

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
        self.edit_typed(lambda: self._session.rename_cue(name))

    @pyqtSlot(str)
    def setCueTime(self, text):
        self.edit_typed(lambda: self._session.set_cue_time(typed_time(text)))

    @pyqtSlot()
    def removeCue(self):
        self.after_edit(self._session.remove_cue())

    @pyqtSlot("QVariant", "QVariant")
    def setTrackVolume(self, track_id, value):
        if self._refuse_if_writing():
            self.publish_views()
            return
        value = plain(value)
        self.edit_typed(lambda: self._session.set_track_volume(int(plain(track_id)), None if value is None or str(value).strip() == "" else parse_number(value)))

    @pyqtSlot("QVariant", int)
    def setTrackType(self, track_id, track_type):
        # A track that stops being a Switch track has no switch values left, so their Properties edits go in the same undo step.
        track_id = int(plain(track_id))
        before_objects = self._objects.snapshot()
        changed = self._session.set_track_type(track_id, track_type)
        if changed and self._objects.drop_fields(track_id, ("switch_params", "transition_params")):
            self._session.undo_stack[-1].append((OBJECT_EDITS_KEY, before_objects))
        self.after_edit(changed)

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
        path = FileDialogs.get_open_file(localized("Replace audio"), filter_str=localized("Audio files (%1);;All files (*)", AUDIO_FILE_PATTERNS),
                                          remember_key="hirc_editor_wem_add")
        if not path:
            return
        session = self._session
        bnk_key, clip_index, wem_id = session.bnk_key, session.selected_clip_index(track_id) or 0, session.new_wem_id()
        file_name = Path(path).name

        def stage(length_ms):
            changed = self._session.replace_audio(bnk_key, track_id, clip_index, wem_id, file_name, length_ms)
            if changed:
                self.toastRequested.emit(localized("Replaced with %1", file_name))
            return changed

        self.start_conversion(path, wem_id, stage)

    @pyqtSlot("QVariant", "QVariant")
    def addSubtrackWith(self, track_id, wem_id):
        self.after_edit(self._session.add_subtrack_with(int(plain(track_id)), int(plain(wem_id))))

    @pyqtSlot(str, "QVariant")
    def setClipField(self, key, value):
        value = plain(value)
        self.edit_typed(lambda: self._session.set_clip_field(key, typed_time(value) if key in ("play_at", "begin_trim", "end_trim") else parse_number(value)))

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

    @pyqtSlot(result=str)
    def proposeWemId(self):
        return str(self._session.new_wem_id())

    @pyqtSlot(str, result="QVariant")
    def wemIdState(self, text):
        return self._session.wem_id_state(text)

    @pyqtSlot("QVariant", result=str)
    def homePck(self, target):
        target = plain(target) or {}
        bnk = self._session.bnk()
        if bnk is None or "tid" not in target:
            return ""
        original = bnk.orig["tracks"].get(int(target["tid"]))
        clip_index = 0 if target.get("new_sub") else int(target.get("ci", 0))
        clips = original["clips"] if original and original["clips"] else bnk.track(int(target["tid"]))["clips"]
        if not clips:
            return ""
        return self._session.home_pck(bnk, clips[min(clip_index, len(clips) - 1)]["src"])

    @pyqtSlot(result=str)
    def browseAudioFile(self):
        return FileDialogs.get_open_file(localized("Add WEM"), filter_str=localized("Audio files (%1);;All files (*)", AUDIO_FILE_PATTERNS),
                                           remember_key="hirc_editor_wem_add") or ""

    @pyqtSlot(str, str, str, "QVariant")
    def addWem(self, path, id_text, pck_name, target):
        wem_id = parse_wem_id(id_text)
        if wem_id is None or self._session.wem_id_state(id_text)["block"] or self._refuse_if_writing():
            return
        target = plain(target) or None
        if target is not None:
            target = {"tid": int(target["tid"]), "ci": int(target.get("ci", 0)), "new_sub": bool(target.get("new_sub"))}
        bnk_key, file_name = self._session.bnk_key, Path(path).name

        def stage(length_ms):
            changed = self._session.add_wem(bnk_key, wem_id, file_name, length_ms, pck_name, target)
            if changed:
                self.toastRequested.emit(localized("Added %1 as WEM %2", file_name, wem_id))
            return changed

        self.start_conversion(path, wem_id, stage)

    @pyqtSlot(str, str, str, str)
    def addMusicPiece(self, path, id_text, pck_name, switch_id_text):
        # The switch id comes as text, since an id goes past what a Qt int holds.
        wem_id = parse_wem_id(id_text)
        if wem_id is None or self._session.wem_id_state(id_text)["block"] or self._refuse_if_writing():
            return
        bnk_key, file_name, switch_id = self._session.bnk_key, Path(path).name, int(switch_id_text)

        def stage(length_ms):
            changed = self._session.add_music_piece(bnk_key, switch_id, wem_id, file_name, length_ms, pck_name)
            if changed:
                self.toastRequested.emit(localized("Added %1 as new music of switch %2", file_name, switch_id))
            return changed

        self.start_conversion(path, wem_id, stage)

    def start_conversion(self, audio_path: str, wem_id: int, stage):
        wem_path = get_game_hirc_draft_wem_dir(self._session.game_id) / f"{wem_id}.wem"
        worker = ConvertWemWorker(Path(audio_path), wem_path, wem_id)
        worker.finished_ok.connect(lambda length_ms: self.after_edit(stage(length_ms)))
        worker.failed.connect(lambda message: self.conversion_failed(audio_path, message))
        if self._workers.start_write("convert", worker, self._notify_write):
            self.set_status(localized("Converting %1 to WEM…", Path(audio_path).name))

    def conversion_failed(self, audio_path: str, message: str):
        text = localized("%1 could not be converted to WEM: %2", Path(audio_path).name, message)
        self.set_status(text)
        self.toastRequested.emit(text)

    @pyqtSlot()
    def undo(self):
        self.after_edit(self._session.undo())

    @pyqtSlot()
    def redo(self):
        self.after_edit(self._session.redo())

    def change_rows(self) -> list:
        # An object edited both on its page and in Properties is one row, whose Revert takes back both.
        draft_rows = self._session.change_rows()
        rows_by_object = {}
        for row in draft_rows:
            _, kind, object_id = split_change_rev(row["rev"])
            if kind in ("sw", "pl", "seg", "trk"):
                rows_by_object[object_id] = row
        # The Properties edits of a new piece's three objects are part of its row, whose Revert takes the piece out.
        rows_by_rev = {row["rev"]: row for row in draft_rows}
        for bnk in self._session.bnks.values():
            for playlist_id, piece in bnk.pieces().items():
                piece_row = rows_by_rev.get(change_rev(bnk.key, "piece", playlist_id))
                if piece_row is not None:
                    for object_id in (playlist_id, piece["segment"], piece["track"]):
                        rows_by_object[object_id] = piece_row
        object_rows = []
        for row in self._objects.change_rows():
            _, _, object_id = split_change_rev(row["rev"])
            draft_row = rows_by_object.get(object_id)
            if draft_row is None:
                object_rows.append(row)
            else:
                draft_row["lines"] = draft_row["lines"] + row["lines"]
                draft_row["rev"] = f"{draft_row['rev']}\n{row['rev']}"
        rows = draft_rows + object_rows + self._states.change_rows()
        for row in rows:
            row["can_show"] = self.can_show_change(row["rev"])
        return rows

    @pyqtSlot(result="QVariant")
    def changeRows(self):
        return self.change_rows()

    @pyqtSlot(str)
    def revertChange(self, rev):
        if "\n" in rev:
            self.revert_merged_change(rev)
            return
        _, kind, number = split_change_rev(rev)
        if kind == "obj":
            self.revertProperties(number)
            return
        if kind in ("stg", "stt"):
            before = self._states.snapshot()
            try:
                changed = self._states.revert(rev, self.draft_switch_group_states())
            except ValueError as e:
                self.toastRequested.emit(str(e))
                return
            if changed:
                self._session.push_undo([(STATE_EDITS_KEY, before)])
                self._session.status = localized("Change reverted.")
            self.after_edit(changed)
            return
        self.after_edit(self._session.revert_change(rev))

    def revert_merged_change(self, rev: str):
        object_revs = rev.split("\n")
        draft_rev = object_revs.pop(0)
        key, kind, number = split_change_rev(draft_rev)
        bnk = self._session.bnks.get(key)
        if bnk is None:
            return
        before_bnk, before_objects = bnk.snapshot(), self._objects.snapshot()
        bnk.revert_change(kind, number)
        object_ids = []
        for object_rev in object_revs:
            _, _, object_id = split_change_rev(object_rev)
            object_ids.append(object_id)
        self._objects.revert(object_ids)
        self._session.push_undo([(bnk.key, before_bnk), (OBJECT_EDITS_KEY, before_objects)])
        self._session.after_model_change()
        self._session.status = localized("Change reverted.")
        self.after_edit(True)

    @pyqtSlot(str, result=str)
    def showChange(self, rev):
        # A row of an object edited both on its page and in Properties opens on the page.
        key, kind, object_id = split_change_rev(rev.split("\n")[0])
        if kind in ("stg", "stt"):
            return self.show_state_change(kind, object_id)
        if kind == "obj":
            return self.show_object_change(object_id)
        if kind == "sw":
            return self.show_switch_change(key, object_id)
        if kind in ("pl", "piece"):
            self.selectPlaylist(key, object_id)
            return self.revealed("groups")
        if kind == "seg":
            self.show_segment(key, object_id)
            return self.revealed("timeline")
        track_id = object_id if kind == "trk" else self.track_playing_source(key, object_id)
        return self.revealed("timeline") if track_id is not None and self.show_track(key, track_id) else ""

    def can_show_change(self, rev: str) -> bool:
        # States and effects edited in Properties have no page of their own, nor does an added WEM no clip plays yet.
        key, kind, number = split_change_rev(rev.split("\n")[0])
        if key == WAITING_BNKS_KEY or kind == "waiting":
            return False
        if kind == "obj":
            edit = self._objects.edits.get(number)
            if edit is None or edit["key"] not in self._session.summary_by_key:
                return False
            return edit["type"] in (HIRC_TYPE_MUSIC_SEGMENT, HIRC_TYPE_MUSIC_TRACK, HIRC_TYPE_MUSIC_SWITCH, HIRC_TYPE_MUSIC_RANSEQ)
        if kind == "src":
            return self.track_playing_source(key, number) is not None
        return True

    def revealed(self, tab: str) -> str:
        self.reveal("self")
        return tab

    def show_switch_change(self, key: str, switch_id: int) -> str:
        self.selectSwitch(key, switch_id)
        bnk = self._session.bnk()
        current, original = bnk.cur["switches"][switch_id], bnk.orig["switches"][switch_id]
        rules_only = {name: value for name, value in current.items() if name != "rules"} == {name: value for name, value in original.items() if name != "rules"}
        return self.revealed("trans" if rules_only else "paths")

    def show_segment(self, key: str, segment_id: int):
        session = self._session
        playlist = session.playlist() if session.page == "playlist" and session.bnk_key == key else None
        if playlist is None or not any(leaf["seg"] == segment_id for leaf in tree_leaves(playlist["tree"])):
            playlist = next((candidate for candidate in session.ensure_bnk(key).cur["playlists"].values()
                             if any(leaf["seg"] == segment_id for leaf in tree_leaves(candidate["tree"]))), None)
            if playlist is None:
                self.selectSegment(key, segment_id)
                return
            self.selectPlaylist(key, playlist["id"])
        self.selectItem(next(leaf["id"] for leaf in tree_leaves(session.playlist()["tree"]) if leaf["seg"] == segment_id))

    def show_track(self, key: str, track_id: int) -> bool:
        segment = self._session.ensure_bnk(key).segment_of_track(track_id)
        if segment is None:
            return False
        self.show_segment(key, segment["id"])
        self.selectClip(track_id, 0)
        return True

    def track_playing_source(self, key: str, source_id: int):
        tracks = self._session.ensure_bnk(key).cur["tracks"].values()
        return next((track["id"] for track in tracks if any(clip["src"] == source_id for clip in track["clips"])), None)

    def show_object_change(self, object_id: int) -> str:
        edit = self._objects.edits.get(object_id)
        if edit is None:
            return ""
        key = edit["key"]
        if edit["type"] == HIRC_TYPE_MUSIC_SWITCH:
            self.selectSwitch(key, object_id)
        elif edit["type"] == HIRC_TYPE_MUSIC_RANSEQ:
            self.selectPlaylist(key, object_id)
        elif edit["type"] == HIRC_TYPE_MUSIC_SEGMENT:
            self.show_segment(key, object_id)
            self.setPropertiesTarget("segment")
        elif edit["type"] == HIRC_TYPE_MUSIC_TRACK and self.show_track(key, object_id):
            self.setPropertiesTarget("track")
        else:
            return ""
        return self.revealed("properties")

    def show_state_change(self, kind: str, index: int) -> str:
        # Groups and triggers belong to the whole draft and show on the States tab of any switch, best of one that reads the group.
        group_id = self._states.groups[index]["id"] if kind == "stg" else self._states.triggers[index]["group_id"]
        reader = next(((bnk.key, switch_id) for bnk in self._session.bnks.values() for switch_id, switch in bnk.cur["switches"].items()
                       if any(argument["group_id"] == group_id for argument in switch["arguments"])), None)
        if reader is None and self._session.page != "switch":
            bnk = self._session.bnk()
            reader = (bnk.key, next(iter(bnk.cur["switches"]))) if bnk is not None and bnk.cur["switches"] else None
        if reader is not None:
            self.selectSwitch(*reader)
        return self.revealed("states") if self._session.page == "switch" else ""

    @pyqtSlot()
    def resetAll(self):
        # Like the Browser's Reset, it also takes the draft's applied changes out of the game.
        # That write runs first, so a failed one leaves the draft as it was.
        if not has_changes(load_applied_changes(self._session.game_id)[HIRC_EDITOR]):
            self.after_edit(self._session.reset_all())
            return
        self._put_changes_in_game([], {}, localized("Removing the changes from the game…"), lambda summary: localized("All changes reset"),
                                  localized("Reset failed; nothing in the draft was lost. See the log for details."),
                                  on_success=lambda: self.after_edit(self._session.reset_all()))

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

    def _notify_write(self, title, message, _sticker):
        self.toastRequested.emit(message.split("\n")[0])

    def _refuse_if_writing(self):
        return refuse_if_writing(self._notify_write)

    def draft_payload(self):
        # A patch goes to the bank it was made in and to every other bank that holds the same object, as the game has it in both.
        state = self._session.draft_state()
        wem_dir = get_game_hirc_draft_wem_dir(self._session.game_id)
        media_adds = [dict(source, path=str(wem_dir / f"{source['id']}.wem")) for bnk in state["bnks"] for source in bnk["added"]]
        patches_by_key = defaultdict(list)
        loaded_keys = {(bnk.pck, bnk.bnk) for bnk in self._session.bnks.values()}
        for entry in state["bnks"]:
            if (entry["pck"], entry["bnk"]) not in loaded_keys:
                patches_by_key[join_bnk_key(entry["pck"], entry["bnk"])].extend(patch for patch in entry["patches"] if patch.get("kind") != "switch")
        piece_keys_by_object_id = self.piece_keys_by_object_id()
        for bnk in self._session.bnks.values():
            for patch in bnk.patches():
                if patch.get("kind") != "switch":
                    for key in piece_keys_by_object_id.get(patch["id"]) or self.copy_keys(bnk, patch["id"]):
                        patches_by_key[key].append(patch)
        hirc_patches = {"hirc_object_patches": patch_groups(patches_by_key), "hirc_node_prop_patches": self.field_patches(),
                        "hirc_switch_edits": self.switch_edit_groups(), "hirc_bnk_edits": self._states.bnk_edits()}
        return media_adds, hirc_patches

    def draft_pieces(self, key: str) -> dict:
        bnk = self._session.bnks.get(key)
        return bnk.pieces() if bnk is not None else {}

    def piece_keys_by_object_id(self) -> dict:
        # A new piece and every patch of its objects go to each bank that takes a new path of its switch, so the path finds the piece there.
        keys_by_object_id = {}
        for bnk in self._session.bnks.values():
            for playlist_id, piece in bnk.pieces().items():
                keys = self._objects.bnks_of(piece["switch"], bnk.key)
                for object_id in (playlist_id, piece["segment"], piece["track"]):
                    keys_by_object_id[object_id] = keys
        return keys_by_object_id

    def copy_keys(self, bnk, object_id: int) -> list:
        keys = [bnk.key] + list(bnk.copies)
        keys += [key for key in self._objects.bnks_of(object_id, bnk.key) if key not in keys and self._objects.same_object(bnk.key, key, object_id)]
        return keys

    def field_patches(self) -> list:
        patches_by_key = defaultdict(list)
        piece_keys_by_object_id = self.piece_keys_by_object_id()
        for group in self._objects.write_patches():
            group_key = join_bnk_key(group["pck_name"], group["bnk_id"])
            for patch in group["objects"]:
                for key in piece_keys_by_object_id.get(patch["id"], [group_key]):
                    patches_by_key[key].append(patch)
        return patch_groups(patches_by_key)

    def switch_edit_groups(self) -> list:
        edits_by_key = defaultdict(list)
        for bnk in self._session.bnks.values():
            for switch_id, edit in bnk.switch_page_edits().items():
                for key in self._objects.bnks_of(switch_id, bnk.key):
                    edits_by_key[key].append(dict(edit, id=switch_id))
        return patch_groups(edits_by_key)

    @staticmethod
    def added_wem_replacements(media_adds: list) -> dict:
        # The added WEMs travel as adds, which the rebuild and the Mod Manager move to a free id if the game takes theirs.
        replacements = {}
        for media_add in media_adds:
            replacements.setdefault(media_add["pck"], {})[str(media_add["id"])] = {
                "wem_path": str(media_add["path"]), "file_type": "wem", "lang_id": 0, "bnk_id": None,
                "sound_name": media_add.get("name", ""), "is_add": True}
        return replacements

    def _refuse_missing_wem(self, media_adds):
        missing = [media_add["path"] for media_add in media_adds if not Path(media_add["path"]).exists()]
        if missing:
            self.toastRequested.emit(localized("A staged WEM is missing on disk: %1", missing[0]))
        return bool(missing)

    def _refresh_changes_in_game(self):
        self._changes_in_game = changes_in_game(self._session.game_id, HIRC_EDITOR)
        self.changesInGameChanged.emit()

    def _put_changes_in_game(self, media_adds: list, hirc_patches: dict, start_text: str, result_text, failure_text: str, on_success=None):
        if self._refuse_if_writing():
            return
        game_id = self._session.game_id
        streaming_root, persistent_root = get_game_audio_dirs(game_id)
        if streaming_root is None or persistent_root is None or not streaming_root.exists():
            self.toastRequested.emit(localized("The game's audio folders are not set. Set the game folder in Settings."))
            return
        self.stopPlayback()
        result = {}

        def show_progress(message, percent):
            self.writeStatusReported.emit(localized("%1 %2%", start_text, percent))
            game_write_state().progressReported.emit(percent)

        def work():
            try:
                changes = page_changes(replacements=self.added_wem_replacements(media_adds), **hirc_patches)
                result["summary"] = apply_page_changes(game_id, HIRC_EDITOR, changes, streaming_root, persistent_root, show_progress)
            except Exception as e:
                dialog = alert_dialogs.write_failure(e)
                if dialog:
                    result["failure_text"] = dialog[1].split("\n")[0]
                raise

        def on_done():
            self._refresh_changes_in_game()
            if "summary" in result and on_success:
                on_success()
            text = result_text(result["summary"]) if "summary" in result else result.get("failure_text", failure_text)
            self.set_status(text)
            self.toastRequested.emit(text)

        self.set_status(start_text)
        self._workers.start_write("apply", FunctionWorker(work), self._notify_write, on_done=on_done)

    @pyqtSlot()
    def applyChanges(self):
        media_adds, hirc_patches = self.draft_payload()
        if not media_adds and not any(hirc_patches.values()):
            if self._changes_in_game:
                self.removeChangesFromGame()
            else:
                self.toastRequested.emit(localized("Nothing staged to apply."))
            return
        if self._refuse_missing_wem(media_adds):
            return
        skipped_triggers = self._states.skipped_triggers()
        draft_bnks = {(group["pck_name"], int(group["bnk_id"])) for group in hirc_patch_groups(hirc_patches)}

        def result_text(summary):
            # The toast counts the draft's banks and WEMs only, as the rebuild also rewrites what the other pages put in the game.
            missing_bnk_ids = {bnk_id for _, bnk_id in draft_bnks} & set(summary["missing_bnk_ids"])
            rewritten = [bnk for bnk in draft_bnks if bnk[0] not in summary["failed_pcks"] and bnk[1] not in missing_bnk_ids]
            added = [media_add for media_add in media_adds if media_add["pck"] not in summary["skipped_missing_original"]]
            bnks, adds, failed_pcks, missing_bnks = len(rewritten), len(added), summary["failed_pcks"], len(missing_bnk_ids)
            if failed_pcks:
                sentences = [localized("Applied in part.") if bnks or adds else localized("Apply failed.")]
            elif bnks or adds:
                sentences = [localized("Applied to the game.")]
            elif missing_bnks or skipped_triggers:
                sentences = [localized("Nothing was applied.")]
            else:
                sentences = [localized("The game already had every change of the draft.")]
            if bnks == 1:
                sentences.append(localized("1 bank rewritten."))
            elif bnks:
                sentences.append(localized("%1 banks rewritten.", bnks))
            if adds == 1:
                sentences.append(localized("1 WEM added."))
            elif adds:
                sentences.append(localized("%1 WEMs added.", adds))
            if len(failed_pcks) == 1:
                sentences.append(localized("1 pck could not be written: %1. The log has the reason.", failed_pcks[0]))
            elif failed_pcks:
                sentences.append(localized("%1 pcks could not be written: %2. The log has the reason.", len(failed_pcks), ", ".join(failed_pcks)))
            if missing_bnks == 1:
                sentences.append(localized("1 bank of the draft is not in the game right now."))
            elif missing_bnks:
                sentences.append(localized("%1 banks of the draft are not in the game right now.", missing_bnks))
            if skipped_triggers == 1:
                sentences.append(localized("1 trigger was left out, since no bank has its event."))
            elif skipped_triggers:
                sentences.append(localized("%1 triggers were left out, since no bank has their events.", skipped_triggers))
            if summary["own_changes_text"]:
                sentences.append(summary["own_changes_text"])
            return " ".join(sentences)

        self._put_changes_in_game(media_adds, hirc_patches, localized("Applying the draft to the game…"), result_text,
                                  localized("Apply failed; nothing in the draft was lost. See the log for details."))

    @pyqtSlot()
    def removeChangesFromGame(self):
        self._put_changes_in_game([], {}, localized("Removing the changes from the game…"), lambda summary: localized("Changes removed from the game."),
                                  localized("Remove from Game failed; nothing in the draft was lost. See the log for details."))

    @pyqtSlot(result=str)
    def browseThumbnail(self):
        return FileDialogs.get_open_file(localized("Select Thumbnail Image"), filter_str=localized("Images (%1);;All Files (*)", "*.png *.jpg *.jpeg *.bmp"),
                                           remember_key="thumbnail") or ""

    @pyqtSlot(str, str, str, str, str)
    def exportMod(self, name, author, version, description, thumbnail_path):
        media_adds, hirc_patches = self.draft_payload()
        if not media_adds and not any(hirc_patches.values()):
            self.toastRequested.emit(localized("Nothing staged to export."))
            return
        if self._refuse_if_writing():
            return
        if self._refuse_missing_wem(media_adds):
            return
        version = version or "1.0.0"
        file_name = FileDialogs.get_save_file(
            localized("Save Mod Package"),
            filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.APP_SHORT_NAME, app_config.MOD_FILE_EXT),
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
        editor_draft = self.editor_draft_state()
        result = {}

        def work():
            ModPackageManager(game_id=game_id).create_mod_package(file_name, metadata, replacements, thumbnail_path.strip() or None,
                                                                  hirc_editor_draft=editor_draft, **hirc_patches)
            result["name"] = Path(file_name).name

        def on_done():
            if "name" in result:
                self.toastRequested.emit(localized("Mod package created: %1", result["name"]))
            else:
                self.toastRequested.emit(localized("Export failed. See the log for details."))

        self._workers.start_write("export", FunctionWorker(work), self._notify_write, on_done=on_done)

    @pyqtSlot()
    def importModForEditing(self):
        if self._refuse_if_writing():
            return
        file_name = FileDialogs.get_open_file(
            localized("Import Mod for Editing"),
            filter_str=localized("%1 Mod Packages (*%2);;All Files (*)", app_config.APP_SHORT_NAME, app_config.MOD_FILE_EXT),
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
        wem_dir.mkdir(parents=True, exist_ok=True)
        # The mod's WEMs wait in a folder of their own until the import has worked, so a failed one leaves the draft's WEMs as they were.
        staging_dir = Path(tempfile.mkdtemp(prefix="hirc_import_wems_", dir=str(wem_dir)))
        # The worker reads the banks of the library as it is now, since a scan ending meanwhile replaces it on the GUI thread.
        summary_by_key = dict(self._session.summary_by_key)
        streaming_root, _ = get_game_audio_dirs(game_id)
        game = get_game(game_id)
        result = {}

        def work():
            # Inflating the package and turning its edits into a draft are the heavy part, so both run here and the GUI thread only swaps the drafts.
            draft = metadata.get("hirc_editor_draft")
            if not draft:
                # A mod of the first editor can carry its added WEMs without is_add, so they are marked before the adds are picked.
                mark_first_editor_adds(metadata, streaming_root)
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
                        shutil.copyfile(packaged_wem, staging_dir / f"{wem_id}.wem")
                        added[wem_id] = dict(added_source(f"{wem_id}.wem", 0.0, pck_name), name=info.get("sound_name") or str(wem_id))
            result["added"] = added
            try:
                result["state"] = draft or older_mod_draft_state(metadata, summary_by_key, added, streaming_root, game)
            except Exception:
                logger.exception("The mod's edits could not be read")

        def on_done():
            try:
                # The imported draft is built before the current one goes, so a mod that can't be read leaves the draft as it was.
                if "state" not in result:
                    self.toastRequested.emit(localized("Import failed. See the log for details."))
                    return
                state = result["state"]
                self.stopPlayback()
                for wem_id in result["added"]:
                    os.replace(staging_dir / f"{wem_id}.wem", wem_dir / f"{wem_id}.wem")
                    MEDIA.forget(wem_id)
                self._session.discard_draft()
                self.restore_editor_draft(state)
                self.save_draft()
                count = len(self.change_rows())
                name = metadata.get("name", "mod")
                if count == 1:
                    self.set_status(localized("Imported '%1' for editing, with 1 change.", name))
                else:
                    self.set_status(localized("Imported '%1' for editing, with %2 changes.", name, count))
                self.publish_all()
            finally:
                shutil.rmtree(staging_dir, ignore_errors=True)

        self._workers.start_write("import", FunctionWorker(work), self._notify_write, on_done=on_done)

    @pyqtProperty(bool, notify=playbackChanged)
    def playing(self):
        return self._play_state.get("playing", False)

    @pyqtProperty(bool, notify=playbackChanged)
    def paused(self):
        return self._paused

    @pyqtProperty("QVariant", notify=playbackChanged)
    def playSegmentId(self):
        return self._play_state.get("segment_id")

    @pyqtProperty(float, notify=playbackChanged)
    def playPosition(self):
        return float(self._play_state.get("position", 0.0))

    @pyqtProperty("QVariantMap", notify=playbackChanged)
    def playSubtracks(self):
        return {str(track_id): sub for track_id, sub in (self._play_state.get("subs") or {}).items()}

    @pyqtProperty("QVariantMap", notify=subtracksChanged)
    def subtrackChoices(self):
        return {str(track_id): choice for track_id, choice in self._subtrack_choices.items()}

    @pyqtSlot("QVariant", int)
    def setSubtrackChoice(self, track_id, choice):
        track_id = int(plain(track_id))
        self._subtrack_choices[track_id] = choice
        self._engine.set_sub_choices(self._subtrack_choices)
        # A paused pass forgets its subtrack there too, so Play picks again as the new choice says.
        (self._play_state.get("subs") or {}).pop(track_id, None)
        self.subtracksChanged.emit()
        self.playbackChanged.emit()

    @pyqtProperty(str, notify=playbackChanged)
    def playStatus(self):
        state = self._play_state
        if self._paused:
            return localized("<b>Paused.</b> Press Play to go on.")
        if not state.get("playing"):
            return localized("<b>Stopped.</b>")
        position = state.get("position", 0.0)
        if position < state.get("entry", 0):
            where = localized(" · pre-entry")
        elif position > state.get("exit", 0):
            where = localized(" · post-exit")
        else:
            where = ""
        if state.get("seam"):
            parts = [localized("<b>Playing the loop seam</b>")]
        else:
            parts = [localized("<b>Playing</b>")]
        if state.get("transition"):
            parts.append(localized("transition segment %1", state.get("segment_id")))
        else:
            parts.append(localized("segment %1", state.get("segment_id")))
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
        bnk, playlist = self._session.bnk(), self._session.playlist()
        segment_ids = set()
        if playlist is not None:
            segment_ids.update(leaf["seg"] for leaf in tree_leaves(playlist["tree"]))
            segment_ids.update(rule["trans_seg"] for rule in playlist["rules"] if rule["trans_seg"])
        if self._session.segment_id is not None:
            segment_ids.add(self._session.segment_id)
        segments = {segment_id: bnk.cur["segments"][segment_id] for segment_id in segment_ids if segment_id in bnk.cur["segments"]}
        track_ids = {track_id for segment in segments.values() for track_id in segment["tracks"]}
        tracks = {track_id: bnk.cur["tracks"][track_id] for track_id in track_ids if track_id in bnk.cur["tracks"]}
        model = copy_model({"segments": segments, "tracks": tracks})
        for segment_id, segment in model["segments"].items():
            segment["preview_volume"] = self.object_volume(bnk, segment_id)
        # A Switch track left to the game plays the subtrack of its group's default state, after the track's own Properties edits.
        for track_id, track in model["tracks"].items():
            if track["type"] == TRACK_TYPE_SWITCH and track_id in bnk.layouts:
                switch_params = None
                if track_id in self._objects.edits:
                    switch_params = (self._objects.current_fields(bnk, track_id) or {}).get("switch_params")
                if not switch_params:
                    track["default_sub"] = default_switch_subtrack(bnk.layouts[track_id])
                else:
                    values = switch_params["switch_associations"]
                    track["default_sub"] = values.index(switch_params["default_switch"]) if switch_params["default_switch"] in values else -1
        if playlist is None:
            return model, None
        playlist_copy = copy_model(playlist)
        playlist_copy["preview_volume"] = self.object_volume(bnk, playlist["id"])
        return model, playlist_copy

    def object_volume(self, bnk, object_id: int) -> float:
        holder = props_holder(self._objects.plain_fields(bnk.key, object_id))
        if not holder:
            return 0.0
        return next((float(prop["value"]) for prop in holder["props"] if prop["id"] == VOLUME_PROP_ID), 0.0)

    def ensure_audio_output(self):
        if self._workers.is_running("audio"):
            return
        worker = AudioOutputWorker(self._engine)
        worker.played.connect(self._on_played)
        worker.failed.connect(self._on_audio_failed)
        self._workers.start("audio", worker)

    def prepare_playback(self):
        model, playlist = self.playback_scope()
        self._engine.set_model(model, playlist)
        # The open segment plays first, so its WEMs decode before the rest of the playlist's.
        open_track_ids = model["segments"].get(self._session.segment_id, {"tracks": []})["tracks"]
        open_tracks = [model["tracks"][track_id] for track_id in open_track_ids if track_id in model["tracks"]]
        wem_ids = [clip["src"] for track in open_tracks + list(model["tracks"].values()) for clip in track["clips"]]
        self.request_decode(wem_ids, want_pcm=True)
        self.ensure_audio_output()

    @pyqtSlot(str, float, float, float, bool)
    def play(self, mode, cursor_ms, selection_start, selection_end, loop_on):
        segment = self._session.segment()
        if segment is None:
            return
        self.prepare_playback()
        selection = selection_of(selection_start, selection_end)
        if self._paused and self._play_start == (mode, selection):
            self._paused = False
            state = self._play_state
            position = state["position"]
            if state.get("segment_id") == segment["id"] and abs(cursor_ms - position) > 1:
                position = position_in_pass(state, cursor_ms)
            self._engine.resume_at(state, position)
        else:
            self._paused = False
            if not self._engine.start(mode, segment["id"], cursor_ms, selection, loop_on):
                self.toastRequested.emit(localized("This playlist has nothing to play."))
                return
            self._play_start = (mode, selection)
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
        self._engine.resume_at(state, position_in_pass(state, ms))

    @pyqtSlot()
    def skipToNext(self):
        if not self._engine.playing:
            return
        self._engine.skip_to_next()
        if not self._engine.playing:
            self._play_state = dict(self._play_state, playing=False, position=self._play_state.get("exit", 0.0))
            self.playbackChanged.emit()

    @pyqtSlot(bool)
    def setLoop(self, on):
        self._engine.set_loop(on)

    @pyqtSlot(float, float)
    def setSelection(self, selection_start, selection_end):
        state = self._play_state
        if self._engine.mode != "segment" or not self._engine.playing or state.get("segment_id") != self._session.segment_id:
            return
        selection = selection_of(selection_start, selection_end)
        if self._play_start == ("segment", selection):
            return
        if self._engine.start("segment", state["segment_id"], state.get("position", 0.0), selection, self._engine.loop_on):
            self._play_start = ("segment", selection)
            self._play_state = dict(self._engine.snapshot(self._played_frame), playing=True)
            self.playbackChanged.emit()

    @pyqtSlot("QVariant")
    def setTrackGains(self, gains):
        self._engine.set_track_gains(plain(gains) or {})

    def _on_audio_failed(self):
        self.stopPlayback()
        self.toastRequested.emit(localized("There is no audio device to play this on."))

    def _on_played(self, frame):
        self._played_frame = frame
        if self._paused:
            return
        state = self._engine.snapshot(frame)
        if not state.get("playing") and not self._play_state.get("playing"):
            return
        followed = state.get("segment_id")
        if self._engine.mode == "playlist" and state.get("playing") and followed is not None and not state.get("transition"):
            if followed != self._session.segment_id or (state.get("item_id") and state["item_id"] != self._session.item_id):
                self._session.open_segment(followed)
                if state.get("item_id"):
                    self._session.item_id = state["item_id"]
                self.publish_views()
        self._play_state = state
        self.playbackChanged.emit()
