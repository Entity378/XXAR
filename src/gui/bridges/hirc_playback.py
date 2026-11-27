import itertools
import math
import random
import threading

import numpy as np
from PyQt6.QtCore import QIODevice, QTimer, pyqtSignal
from PyQt6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

from src.gui.bridges.base_worker import BaseWorker
from src.gui.bridges.hirc_audio_media import OUTPUT_RATE
from src.gui.bridges.hirc_editor_model import PLAIN_RULE, PlaylistWalker, curve_values, rule_for, sub_count
from src.system.logger import get_logger
from src.wwise.music_bank import clip_span, tree_leaves

logger = get_logger(__name__)

FRAMES_PER_MS = OUTPUT_RATE / 1000
UNFETCHED = object()
# The subtrack choice that leaves each pass to pick one as the game does.
GAME_PICK = -1
# A walk that skips this many leaves in a row, all without a segment, has nothing left to play.
MAX_SKIPPED_LEAVES = 1000
MAX_WALK_STEPS = 10000
VOLUME_AUTOMATION = 0


def automation_values(points: list, seconds: np.ndarray) -> np.ndarray:
    # A clip curve at each time, shaped between two points by the curve of the first one and flat outside them.
    values = np.full(len(seconds), float(points[0][1]))
    for (start, start_value, curve), (end, end_value, _) in zip(points, points[1:]):
        inside = (seconds >= start) & (seconds < end)
        if end > start and inside.any():
            values[inside] = start_value + (end_value - start_value) * curve_values(curve, (seconds[inside] - start) / (end - start))
    values[seconds >= points[-1][0]] = points[-1][1]
    return values


class SegmentPass:
    # One pass of a segment: its position 0 plays at output frame t0, and it sounds from start_ms to end_ms.
    # A plain pass plays a selection, which ends at its own end with no rule; entry is the walk's entry it plays, None for a transition.
    serials = itertools.count(1)

    def __init__(self, segment_id: int, item_id, t0: float, start_ms: float, entry_ms: float, exit_ms: float, subs: dict):
        self.serial = next(SegmentPass.serials)
        self.plain = False
        self.entry = None
        self.segment_id = segment_id
        self.item_id = item_id
        self.t0 = t0
        self.start_ms = start_ms
        self.entry_ms = entry_ms
        self.exit_ms = exit_ms
        self.end_ms = exit_ms
        self.subs = subs
        self.ramps = []
        self.stop_at_ms = None
        self.is_transition = False
        self.closed = False
        self.pass_number = 1

    def frame_of(self, ms: float) -> float:
        return self.t0 + ms * FRAMES_PER_MS

    def ms_at(self, frame: float) -> float:
        return (frame - self.t0) / FRAMES_PER_MS


class PlaybackEngine:
    # Mixes the passes of segments the way the game chains them, with rule fades and transition segments in between.
    # Post-exit keeps the old pass sounding after its Exit, and pre-entry starts the next one early so that its Entry lands on the old Exit.

    def __init__(self, get_pcm, request_pcm):
        self.lock = threading.RLock()
        self.get_pcm = get_pcm
        self.request_pcm = request_pcm
        self.model = None
        self.playlist = None
        self.rng = random.Random()
        self.walker = PlaylistWalker(self.rng)
        self.sequence_step = {}
        self.passes = []
        self.history = []
        self.current = None
        self.next_entry = UNFETCHED
        self.next_pass = None
        self.entries = None
        self.frame = 0
        self.playing = False
        self.track_gain = {}
        self.sub_choice = {}
        self.loop_on = True
        self.seam = False
        self.mode = "segment"
        self.missing_media = set()
        self.unplayable_media = set()

    # Model.

    def set_model(self, model: dict, playlist: dict):
        with self.lock:
            edited_tree = self.playlist is not None and playlist is not None and playlist["tree"] != self.playlist["tree"]
            self.model = model
            self.playlist = playlist
            if edited_tree and self.mode == "playlist" and self.current is not None:
                self.follow_edited_playlist()

    def follow_edited_playlist(self):
        # The walk goes on over the edited tree after the item playing, so the edit is heard from the next entry on.
        # A next pass that already sounds stays and the walk goes on after it, while one still silent is built again from the new walk.
        sounding = self.next_pass is not None and self.frame >= self.next_pass.frame_of(self.next_pass.start_ms)
        if not sounding:
            if self.next_pass is not None:
                self.passes.remove(self.next_pass)
            self.next_pass = None
            # A transition that plays keeps the destination it leads to, while the edit left that segment in.
            kept_destination = self.current.is_transition and isinstance(self.next_entry, dict) and self.segment(self.next_entry["segment_id"]) is not None
            if not kept_destination:
                self.next_entry = UNFETCHED
        leaf_ids = {leaf["id"] for leaf in tree_leaves(self.playlist["tree"])}
        anchors = ([self.next_entry.get("item_id")] if isinstance(self.next_entry, dict) else []) + [self.current.item_id]
        self.walker = PlaylistWalker(self.rng)
        self.entries = self.playlist_entries_after(next((item_id for item_id in anchors if item_id in leaf_ids), None))

    def set_track_gains(self, gains: dict):
        with self.lock:
            self.track_gain = dict(gains)

    def set_sub_choices(self, choices: dict):
        # A track whose choice changed picks again at once, in the passes already sounding too, while the others keep what they play.
        with self.lock:
            changed = {track_id for track_id in set(choices) | set(self.sub_choice) if choices.get(track_id, 0) != self.sub_choice.get(track_id, 0)}
            self.sub_choice = dict(choices)
            for segment_pass in self.passes:
                segment = self.segment(segment_pass.segment_id)
                if segment is not None:
                    kept = {track_id: sub for track_id, sub in segment_pass.subs.items() if track_id not in changed}
                    segment_pass.subs = self.pick_subs(segment, kept)

    def segment(self, segment_id: int):
        return self.model["segments"].get(segment_id) if self.model else None

    def rule(self, from_segment, to_segment) -> dict:
        return rule_for(self.playlist, from_segment, to_segment) if self.playlist else dict(PLAIN_RULE, pre_entry=True, post_exit=True)

    def content_end_of(self, segment_pass: SegmentPass) -> float:
        # A pass whose segment an edit took out of the playlist ends at its Exit.
        segment = self.segment(segment_pass.segment_id)
        return self.content_end(segment, segment_pass.subs) if segment is not None else segment_pass.exit_ms

    def content_end(self, segment: dict, subs: dict) -> float:
        end = segment["exit"]
        for track_id in segment["tracks"]:
            track = self.model["tracks"].get(track_id)
            for clip in (track["clips"] if track else []):
                if clip["sub"] == subs.get(track_id, 0):
                    end = max(end, clip_span(clip)[1])
        return end

    def pick_subs(self, segment: dict, kept: dict = None) -> dict:
        # Each track plays the subtrack the page fixed for it, the first one unless told otherwise.
        # Left to the game, a pass keeps the subtrack it already had, so seeking and pausing never change it.
        subs = {}
        for track_id in segment["tracks"]:
            track = self.model["tracks"].get(track_id)
            if track is None:
                continue
            choice = self.sub_choice.get(track_id, 0)
            if choice != GAME_PICK:
                subs[track_id] = min(choice, sub_count(track) - 1)
            elif kept is not None and track_id in kept:
                subs[track_id] = kept[track_id]
            else:
                subs[track_id] = self.game_sub(track_id, track)
        return subs

    def game_sub(self, track_id: int, track: dict) -> int:
        # Random picks any subtrack, Sequence the next one, Switch the one of its group's default state, and Normal its first.
        count = sub_count(track)
        if track["type"] == 1:
            return self.rng.randrange(count)
        if track["type"] == 2:
            self.sequence_step[track_id] = (self.sequence_step.get(track_id, -1) + 1) % count
            return self.sequence_step[track_id]
        if track["type"] == 3:
            return track.get("default_sub", 0)
        return 0

    # Starting and stopping.

    def reset(self):
        # Every Play tries again the WEMs that could not play, since a conversion may have finished since.
        self.passes = []
        self.history = []
        self.current = None
        self.next_entry = UNFETCHED
        self.next_pass = None
        self.missing_media = set()
        self.unplayable_media = set()

    def start(self, mode: str, segment_id: int, cursor_ms: float, selection, loop_on: bool):
        with self.lock:
            self.reset()
            self.mode = mode
            self.loop_on = loop_on
            self.seam = False
            self.walker = PlaylistWalker(self.rng)
            self.sequence_step = {}
            segment = self.segment(segment_id)
            if segment is None:
                return False
            if mode == "playlist":
                self.entries = self.playlist_entries()
                first = self.fetch()
                if first is None:
                    return False
                first_segment = self.segment(first["segment_id"])
                opening_rule = self.rule(None, first["segment_id"])
                # The music starts with the segment at 0: with Play pre-entry off the part before the Entry stays silent.
                self.start_first(first, 0.0 if opening_rule["pre_entry"] else first_segment["entry"], from_zero=True)
            elif selection:
                start, end = selection
                self.entries = self.selection_entries(segment_id, start, end)
                self.start_first(self.fetch(), start)
            else:
                self.entries = self.segment_entries(segment_id)
                start = segment["entry"] if cursor_ms >= segment["exit"] or cursor_ms < 0 else cursor_ms
                self.start_first(self.fetch(), start)
            self.playing = True
            return True

    def start_seam(self, segment_id: int):
        with self.lock:
            self.reset()
            segment = self.segment(segment_id)
            if segment is None:
                return False
            self.mode = "segment"
            self.seam = True
            self.entries = iter([{"segment_id": segment_id, "stop_after": 4000.0}])
            self.start_first({"segment_id": segment_id}, max(0.0, segment["exit"] - 4000))
            self.playing = True
            return True

    def stop(self):
        with self.lock:
            self.playing = False
            self.reset()

    def pause(self, played_frame: float):
        # Keeps where the pass that is heard has got to, and the walk, so that Play goes on from there.
        with self.lock:
            state = self.snapshot(played_frame)
            self.forget_next_pass(state)
            self.playing = False
            self.passes = []
            return state

    def forget_next_pass(self, state: dict):
        # Play builds the next pass again, and the walk keeps the entry it had taken.
        # The pass heard can lag behind the mix by the sink's buffer: the entries of the passes after it then play again, their transitions built again.
        heard = next((segment_pass for segment_pass in self.history if segment_pass.serial == state.get("serial")), None)
        later = [segment_pass for segment_pass in self.history if heard is not None and segment_pass.serial > heard.serial]
        if later:
            queued = [segment_pass.entry for segment_pass in later if segment_pass.entry is not None]
            if isinstance(self.next_entry, dict):
                queued.append(self.next_entry)
            entries = [dict(entry, transition_rule=None) for entry in queued]
            if entries:
                self.next_entry = entries[0]
                self.entries = itertools.chain(entries[1:], self.entries)
        if heard is not None:
            self.current = heard
            self.history = [segment_pass for segment_pass in self.history if segment_pass.serial <= heard.serial]
        self.next_pass = None

    def skip_to_next(self):
        # The next entry starts at its Entry, which for a selection is where the selection starts.
        with self.lock:
            following = self.fetch() if self.next_entry is UNFETCHED else self.next_entry
            while following is not None and self.segment(following["segment_id"]) is None:
                following = self.fetch()
            if following is None:
                self.playing = False
                self.reset()
                return
            self.passes = []
            self.next_pass = None
            self.start_first(dict(following, transition_rule=None), following.get("entry", self.segment(following["segment_id"])["entry"]))
            self.playing = True

    def resume_at(self, state: dict, position_ms: float):
        # The pass a snapshot describes goes on from position_ms, so it keeps its number.
        with self.lock:
            self.passes = []
            self.forget_next_pass(state)
            segment = self.segment(state["segment_id"])
            if segment is None:
                return
            heard = self.current if self.current is not None and self.current.serial == state.get("serial") else None
            resumed = SegmentPass(state["segment_id"], state.get("item_id"), self.frame + 0.05 * OUTPUT_RATE - position_ms * FRAMES_PER_MS, position_ms,
                                  state["entry"], state["exit"], self.pick_subs(segment, state.get("subs")))
            resumed.entry = heard.entry if heard is not None else None
            resumed.stop_at_ms = state.get("stop_at")
            resumed.pass_number = state.get("pass", 1)
            resumed.is_transition = state.get("transition", False)
            resumed.plain = state.get("plain", False)
            self.passes.append(resumed)
            self.current = resumed
            self.history.append(resumed)
            if len(self.history) > 8:
                self.history.pop(0)
            self.playing = True

    def start_first(self, entry: dict, start_ms: float, from_zero: bool = False):
        segment = self.segment(entry["segment_id"])
        entry_ms = entry.get("entry", segment["entry"])
        exit_ms = entry.get("exit", segment["exit"])
        lead = 0.06 * OUTPUT_RATE
        t0 = self.frame + lead - (0 if from_zero else start_ms * FRAMES_PER_MS)
        first = SegmentPass(entry["segment_id"], entry.get("item_id"), t0, start_ms, entry_ms, exit_ms, self.pick_subs(segment))
        first.plain = entry.get("plain", False)
        first.entry = entry
        if entry.get("stop_after") is not None:
            first.stop_at_ms = entry_ms + entry["stop_after"]
        self.passes.append(first)
        self.current = None
        self.set_current(first)
        self.next_entry = UNFETCHED

    def set_current(self, segment_pass: SegmentPass):
        previous = self.current
        if previous is not None and previous.segment_id == segment_pass.segment_id and previous.item_id == segment_pass.item_id:
            segment_pass.pass_number = previous.pass_number + 1
        self.current = segment_pass
        self.history.append(segment_pass)
        if len(self.history) > 8:
            self.history.pop(0)

    # The walks: a playlist with Wwise semantics, the open segment on its own, or a selection without rules.

    def playlist_entries(self):
        # A leaf whose segment the bank lacks is skipped, and a walk that finds nothing else to play ends instead of looping forever.
        skipped = 0
        for leaf in self.walker.play_node(self.playlist["tree"]):
            if self.segment(leaf["seg"]) is not None:
                skipped = 0
                yield {"segment_id": leaf["seg"], "item_id": leaf["id"]}
                continue
            skipped += 1
            if skipped > MAX_SKIPPED_LEAVES:
                return

    def playlist_entries_after(self, item_id):
        # Walks the tree up to the item and goes on from there, or from the start without one.
        if item_id is not None:
            walk = self.playlist_entries()
            for _ in range(MAX_WALK_STEPS):
                entry = next(walk, None)
                if entry is None:
                    break
                if entry["item_id"] == item_id:
                    return walk
            self.walker = PlaylistWalker(self.rng)
        return self.playlist_entries()

    def segment_entries(self, segment_id: int):
        while True:
            yield {"segment_id": segment_id}
            if not self.loop_on:
                return

    def selection_entries(self, segment_id: int, start: float, end: float):
        while True:
            yield {"segment_id": segment_id, "entry": start, "exit": end, "plain": True}
            if not self.loop_on:
                return

    def fetch(self):
        try:
            return next(self.entries)
        except StopIteration:
            return None

    def build_next(self, previous: SegmentPass, entry: dict) -> SegmentPass:
        # The junction from the previous pass into the next one, following the rule or the transition segment first.
        segment = self.segment(entry["segment_id"])
        rule = PLAIN_RULE if entry.get("plain") else entry.get("transition_rule") or self.rule(previous.segment_id, entry["segment_id"])
        exit_frame = previous.frame_of(previous.exit_ms)
        previous.end_ms = self.content_end_of(previous) if rule["post_exit"] else previous.exit_ms
        if rule["fade_out"] > 0:
            start = exit_frame + rule["fade_out_offset"] * FRAMES_PER_MS
            previous.ramps.append((start, start + rule["fade_out"] * FRAMES_PER_MS, 1.0, 0.0, rule["curve_out"]))
        transition = self.segment(rule["trans_seg"]) if not entry.get("transition_rule") else None
        if transition is not None:
            start_ms = 0.0 if rule["trans_pre_entry"] else transition["entry"]
            bridge_pass = SegmentPass(transition["id"], None, exit_frame - transition["entry"] * FRAMES_PER_MS, start_ms,
                                      transition["entry"], transition["exit"], self.pick_subs(transition))
            bridge_pass.is_transition = True
            if rule["trans_fade_in"] > 0:
                start = bridge_pass.frame_of(transition["entry"] + rule["trans_fade_in_offset"])
                bridge_pass.ramps.append((start, start + rule["trans_fade_in"] * FRAMES_PER_MS, 0.0, 1.0, rule["trans_curve_in"]))
            self.next_entry = dict(entry, transition_rule={
                "post_exit": rule["trans_post_exit"], "fade_out": rule["trans_fade_out"], "fade_out_offset": rule["trans_fade_out_offset"],
                "curve_out": rule["trans_curve_out"], "pre_entry": rule["pre_entry"], "fade_in": rule["fade_in"],
                "fade_in_offset": rule["fade_in_offset"], "curve_in": rule["curve_in"], "trans_seg": 0})
            return bridge_pass
        entry_ms = entry.get("entry", segment["entry"])
        exit_ms = entry.get("exit", segment["exit"])
        t0 = exit_frame - entry_ms * FRAMES_PER_MS
        start_ms = max(0.0 if rule["pre_entry"] else entry_ms, (self.frame + 0.03 * OUTPUT_RATE - t0) / FRAMES_PER_MS)
        following = SegmentPass(entry["segment_id"], entry.get("item_id"), t0, start_ms, entry_ms, exit_ms, self.pick_subs(segment))
        following.plain = entry.get("plain", False)
        following.entry = entry
        if rule["fade_in"] > 0:
            start = following.frame_of(entry_ms + rule["fade_in_offset"])
            following.ramps.append((start, start + rule["fade_in"] * FRAMES_PER_MS, 0.0, 1.0, rule["curve_in"]))
        if entry.get("stop_after") is not None:
            following.stop_at_ms = entry_ms + entry["stop_after"]
        return following

    def schedule(self):
        current = self.current
        if current is None:
            return
        if self.next_entry is UNFETCHED:
            self.next_entry = self.fetch()
        if self.next_entry is not None and self.next_pass is None:
            self.next_pass = self.build_next(current, self.next_entry)
            self.passes.append(self.next_pass)
        if self.next_entry is None and not current.closed:
            current.closed = True
            closing_rule = PLAIN_RULE if current.plain else self.rule(current.segment_id, None)
            current.end_ms = self.content_end_of(current) if closing_rule["post_exit"] else current.exit_ms

    def advance(self):
        # Moves to the next pass once the output reaches the Exit of the current one, and stops at the end of the walk.
        current = self.current
        if current is None:
            return
        if current.stop_at_ms is not None and current.ms_at(self.frame) >= current.stop_at_ms:
            self.playing = False
            return
        if self.frame >= current.frame_of(current.exit_ms):
            if self.next_pass is not None:
                following = self.next_pass
                if not following.is_transition:
                    self.next_entry = UNFETCHED
                self.next_pass = None
                self.set_current(following)
            elif self.next_entry is None and self.frame >= current.frame_of(current.end_ms):
                self.playing = False

    # Rendering.

    def render(self, frames: int) -> np.ndarray:
        with self.lock:
            mix = np.zeros((frames, 2), dtype=np.float32)
            if not self.playing or self.model is None:
                self.frame += frames
                return mix
            self.schedule()
            for segment_pass in self.passes:
                self.mix_pass(segment_pass, mix, self.frame, frames)
            self.frame += frames
            self.advance()
            self.passes = [p for p in self.passes if p is self.current or p is self.next_pass or self.frame < p.frame_of(p.end_ms) + 0.1 * OUTPUT_RATE]
            return mix

    def mix_pass(self, segment_pass: SegmentPass, mix: np.ndarray, block_start: float, frames: int):
        segment = self.segment(segment_pass.segment_id)
        if segment is None:
            return
        any_solo = any(self.track_gain.get(f"solo:{track_id}") for track_id in segment["tracks"])
        block_frames = np.arange(frames, dtype=np.float64) + block_start
        envelope = None
        for ramp_start, ramp_end, from_gain, to_gain, curve in segment_pass.ramps:
            if block_start + frames <= ramp_start and from_gain == 1.0:
                continue
            fraction = (block_frames - ramp_start) / max(1.0, ramp_end - ramp_start)
            shaped = curve_values(curve, fraction)
            gain = from_gain + (to_gain - from_gain) * shaped
            envelope = gain if envelope is None else envelope * gain
        # The track's volume adds to the Volume of its segment and of the playlist; containers above them and the buses are left out.
        container_db = segment.get("preview_volume", 0.0) + (self.playlist or {}).get("preview_volume", 0.0)
        for track_id in segment["tracks"]:
            track = self.model["tracks"].get(track_id)
            if track is None:
                continue
            if self.track_gain.get(f"mute:{track_id}") or (any_solo and not self.track_gain.get(f"solo:{track_id}")):
                continue
            volume = track["vol"] if track["vol"] is not None else 0.0
            track_level = 10 ** ((self.track_gain.get(f"vol:{track_id}", volume) + container_db) / 20)
            for clip in track["clips"]:
                if clip["sub"] != segment_pass.subs.get(track_id, 0):
                    continue
                self.mix_clip(segment_pass, clip, track_level, envelope, mix, block_start, frames)

    def mix_clip(self, segment_pass: SegmentPass, clip: dict, level: float, envelope, mix: np.ndarray, block_start: float, frames: int):
        heard_start, heard_end = clip_span(clip)
        start_ms = max(heard_start, segment_pass.start_ms)
        end_ms = min(heard_end, segment_pass.end_ms)
        if end_ms <= start_ms:
            return
        first = max(int(math.ceil(segment_pass.frame_of(start_ms))), int(block_start))
        last = min(int(math.floor(segment_pass.frame_of(end_ms))), int(block_start) + frames)
        if last <= first:
            return
        audio = self.get_pcm(clip["src"])
        if audio is None:
            if clip["src"] not in self.missing_media and clip["src"] not in self.unplayable_media:
                self.missing_media.add(clip["src"])
                self.request_pcm(clip["src"])
            return
        source_first = int(round(first - segment_pass.t0 - clip["play_at"] * FRAMES_PER_MS))
        source_last = source_first + (last - first)
        available_first, available_last = max(source_first, 0), min(source_last, len(audio.frames))
        if available_last <= available_first:
            return
        samples = audio.frames[available_first:available_last].astype(np.float32) / 32768.0
        offset = first - int(block_start) + (available_first - source_first)
        count = available_last - available_first
        positions_ms = (np.arange(count, dtype=np.float64) + first + (available_first - source_first) - segment_pass.t0) / FRAMES_PER_MS
        gain = np.full(count, level, dtype=np.float64)
        if clip["fade_in"] > 0:
            gain *= curve_values(clip["curve_in"], (positions_ms - heard_start) / clip["fade_in"])
        if clip["fade_out"] > 0:
            gain *= 1 - curve_values(clip["curve_out"], 1 - (heard_end - positions_ms) / clip["fade_out"])
        volume_curve = next((entry["points"] for entry in clip.get("automations", []) if entry["type"] == VOLUME_AUTOMATION and entry["points"]), None)
        if volume_curve:
            gain *= 10 ** (automation_values(volume_curve, (positions_ms - heard_start) / 1000) / 20)
        if envelope is not None:
            gain *= envelope[offset:offset + count]
        mix[offset:offset + count] += samples * gain[:, None].astype(np.float32)

    # What the page shows.

    def snapshot(self, played_frame: float) -> dict:
        with self.lock:
            if not self.playing and self.current is None:
                return {"playing": False}
            shown = self.current
            for segment_pass in reversed(self.history):
                if segment_pass.frame_of(segment_pass.start_ms) <= played_frame:
                    shown = segment_pass
                    break
            if shown is None:
                return {"playing": self.playing}
            position = shown.ms_at(played_frame)
            pre_entry = self.next_pass is not None and self.next_pass.frame_of(self.next_pass.start_ms) <= played_frame < self.next_pass.frame_of(self.next_pass.entry_ms)
            post_exit = any(p is not shown and p is not self.next_pass and played_frame < p.frame_of(p.end_ms) and played_frame >= p.frame_of(p.exit_ms)
                            for p in self.passes)
            return {
                "playing": self.playing, "segment_id": shown.segment_id, "item_id": shown.item_id, "position": position,
                "entry": shown.entry_ms, "exit": shown.exit_ms, "pass": shown.pass_number, "transition": shown.is_transition,
                "pre_entry": pre_entry, "post_exit": post_exit, "seam": self.seam, "stop_at": shown.stop_at_ms,
                "loading": bool(self.missing_media), "subs": dict(shown.subs), "serial": shown.serial, "plain": shown.plain,
            }

    def media_arrived(self, wem_id: int):
        with self.lock:
            self.missing_media.discard(wem_id)

    def media_failed(self, wem_id: int) -> bool:
        # A WEM that can't be decoded plays as silence until the next Play, instead of being waited for; True when a clip waited for it.
        with self.lock:
            waited = wem_id in self.missing_media
            self.missing_media.discard(wem_id)
            self.unplayable_media.add(wem_id)
            return waited


class MixerDevice(QIODevice):
    # The pull side of the audio sink: every read renders the next block of the mix.

    def __init__(self, engine: PlaybackEngine):
        super().__init__()
        self.engine = engine

    def readData(self, maxlen: int) -> bytes:
        frames = max(0, maxlen // 4)
        if frames == 0:
            return b""
        mix = self.engine.render(frames)
        return (np.clip(mix, -1.0, 1.0) * 32767).astype(np.int16).tobytes()

    def writeData(self, data) -> int:
        return 0

    def bytesAvailable(self) -> int:
        return OUTPUT_RATE * 4 + super().bytesAvailable()

    def isSequential(self) -> bool:
        return True


class AudioOutputWorker(BaseWorker):
    # Keeps the audio sink and its event loop on a thread of their own, so a busy page never starves the output.
    played = pyqtSignal(float)

    def __init__(self, engine: PlaybackEngine):
        super().__init__()
        self.engine = engine

    def work(self):
        audio_format = QAudioFormat()
        audio_format.setSampleRate(OUTPUT_RATE)
        audio_format.setChannelCount(2)
        audio_format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        device = QMediaDevices.defaultAudioOutput()
        if not device.isFormatSupported(audio_format):
            logger.warning("[HIRC Editor] The audio output does not take 48 kHz stereo")
            return
        sink = QAudioSink(device, audio_format)
        sink.setBufferSize(int(OUTPUT_RATE * 4 * 0.12))
        mixer = MixerDevice(self.engine)
        mixer.open(QIODevice.OpenModeFlag.ReadOnly)
        start_frame = self.engine.frame
        sink.start(mixer)
        reporter = QTimer()
        reporter.setInterval(30)
        reporter.timeout.connect(lambda: self.played.emit(start_frame + sink.processedUSecs() * OUTPUT_RATE / 1_000_000))
        reporter.start()
        self.exec()
        reporter.stop()
        sink.stop()
        mixer.close()
