import itertools
import math
import random
import threading
from collections import deque

import numpy as np
from PyQt6.QtCore import QIODevice, QTimer, pyqtSignal
from PyQt6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

from src.gui.bridges.base_worker import BaseWorker
from src.gui.bridges.hirc_audio_media import OUTPUT_RATE
from src.gui.bridges.hirc_editor_model import PLAIN_RULE, SILENT_GAIN, PlaylistWalker, curve_values, rule_for, sub_count
from src.system.logger import get_logger
from src.wwise.hirc_objects import TRACK_TYPE_RANDOM_STEP, TRACK_TYPE_SEQUENCE_STEP, TRACK_TYPE_SWITCH
from src.wwise.hirc_music_bnk import VOLUME_AUTOMATION, clip_span, tree_leaves

logger = get_logger(__name__)

FRAMES_PER_MS = OUTPUT_RATE / 1000
UNFETCHED = object()
GAME_PICK = -1
MAX_SKIPPED_LEAVES = 1000
MAX_WALK_STEPS = 10000
PASS_HISTORY_LENGTH = 8


class SegmentPass:
    serials = itertools.count(1)

    def __init__(self, segment_id: int, item_id, origin_frame: float, start_ms: float, entry_ms: float, exit_ms: float, subs: dict):
        self.serial = next(SegmentPass.serials)
        self.plain = False
        self.step = None
        self.segment_id = segment_id
        self.item_id = item_id
        self.origin_frame = origin_frame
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
        # The fade-out this pass's rule put on the pass before it, which goes too when this pass is dropped.
        self.fade_out_ramp = None

    def frame_of(self, ms: float) -> float:
        return self.origin_frame + ms * FRAMES_PER_MS

    def ms_at(self, frame: float) -> float:
        return (frame - self.origin_frame) / FRAMES_PER_MS


class PlaybackEngine:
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
        self.history = deque(maxlen=PASS_HISTORY_LENGTH)
        self.current = None
        self.next_step = UNFETCHED
        self.next_pass = None
        self.steps = None
        self.frame = 0
        self.playing = False
        # The walk played to its end by itself, as Stop and Pause end nothing.
        self.ended = False
        self.track_gain = {}
        self.playback_volume = 1.0
        self.sub_choice = {}
        self.loop_on = True
        self.seam = False
        self.mode = "segment"
        self.missing_media = set()
        self.unplayable_media = set()

    def set_model(self, model: dict, playlist: dict):
        with self.lock:
            edited_tree = self.playlist is not None and playlist is not None and playlist["tree"] != self.playlist["tree"]
            self.model = model
            self.playlist = playlist
            if not edited_tree or self.mode != "playlist" or self.current is None:
                return
            # The walk goes on over the edited tree after the item playing, so the edit is heard from the next step on.
            # A next pass that already sounds stays and the walk goes on after it, while one still silent is built again from the new walk.
            sounding = self.next_pass is not None and self.frame >= self.next_pass.frame_of(self.next_pass.start_ms)
            if not sounding:
                if self.next_pass is not None:
                    self.passes.remove(self.next_pass)
                    if self.next_pass.fade_out_ramp in self.current.ramps:
                        self.current.ramps.remove(self.next_pass.fade_out_ramp)
                self.next_pass = None
                # A transition that plays keeps the destination it leads to, while the edit left that segment in.
                kept_destination = self.current.is_transition and isinstance(self.next_step, dict) and self.segment(self.next_step["segment_id"]) is not None
                if not kept_destination:
                    self.next_step = UNFETCHED
            leaf_ids = {leaf["id"] for leaf in tree_leaves(self.playlist["tree"])}
            anchors = ([self.next_step.get("item_id")] if isinstance(self.next_step, dict) else []) + [self.current.item_id]
            self.walker = PlaylistWalker(self.rng)
            self.steps = self.playlist_steps_after(next((item_id for item_id in anchors if item_id in leaf_ids), None))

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
        if self.playlist:
            return rule_for(self.playlist, from_segment, to_segment)
        return dict(PLAIN_RULE, pre_entry=True, post_exit=True)

    def content_end_of(self, segment_pass: SegmentPass) -> float:
        # A pass whose segment an edit took out of the playlist ends at its Exit.
        segment = self.segment(segment_pass.segment_id)
        if segment is None:
            return segment_pass.exit_ms
        end = segment["exit"]
        for track_id in segment["tracks"]:
            track = self.model["tracks"].get(track_id)
            for clip in (track["clips"] if track else []):
                if clip["sub"] == segment_pass.subs.get(track_id, 0):
                    end = max(end, clip_span(clip)[1])
        return end

    def pick_subs(self, segment: dict, kept: dict = None) -> dict:
        # Left to the game, a pass keeps the subtrack it already had, so seeking and pausing never change it.
        # Random picks any subtrack, Sequence the next one, Switch the one of its group's default state, and Normal its first.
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
                count = sub_count(track)
                if track["type"] == TRACK_TYPE_RANDOM_STEP:
                    subs[track_id] = self.rng.randrange(count)
                elif track["type"] == TRACK_TYPE_SEQUENCE_STEP:
                    self.sequence_step[track_id] = (self.sequence_step.get(track_id, -1) + 1) % count
                    subs[track_id] = self.sequence_step[track_id]
                elif track["type"] == TRACK_TYPE_SWITCH:
                    subs[track_id] = track.get("default_sub", 0)
                else:
                    subs[track_id] = 0
        return subs

    def reset(self):
        # Every Play tries again the WEMs that could not play, since a conversion may have finished since.
        self.passes = []
        self.history = deque(maxlen=PASS_HISTORY_LENGTH)
        self.current = None
        self.next_step = UNFETCHED
        self.next_pass = None
        self.ended = False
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
                self.steps = self.playlist_steps()
                first = self.fetch()
                if first is None:
                    return False
                first_segment = self.segment(first["segment_id"])
                opening_rule = self.rule(None, first["segment_id"])
                # The music starts with the segment at 0: with Play pre-entry off the part before the Entry stays silent.
                self.start_first(first, 0.0 if opening_rule["pre_entry"] else first_segment["entry"], from_zero=True)
            elif selection:
                start, end = selection
                self.steps = self.selection_steps(segment_id, start, end)
                # A cursor inside the selection is where it starts, since Stop leaves the cursor where the music stopped.
                self.start_first(self.fetch(), cursor_ms if start <= cursor_ms < end else start)
            else:
                self.steps = self.segment_steps(segment_id)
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
            self.steps = iter([{"segment_id": segment_id, "stop_after": 4000.0}])
            self.start_first({"segment_id": segment_id}, max(0.0, segment["exit"] - 4000))
            self.playing = True
            return True

    def stop(self):
        with self.lock:
            self.playing = False
            self.reset()

    def set_loop(self, on: bool):
        # The pass playing takes the change at once, while a playlist follows its own loop counts.
        with self.lock:
            changed = on != self.loop_on
            self.loop_on = on
            if not changed or self.mode != "segment" or self.seam or self.current is None or not self.playing:
                return
            if on:
                self.reopen_walk(self.current)
            else:
                self.end_walk_after(self.current)

    def end_walk_after(self, current: SegmentPass):
        # Without the loop the walk ends with the pass playing, unless the next pass already sounds.
        following = self.next_pass
        if current.is_transition or (following is not None and self.frame >= following.frame_of(following.start_ms)):
            return
        if following is not None:
            self.passes.remove(following)
            if following.fade_out_ramp in current.ramps:
                current.ramps.remove(following.fade_out_ramp)
            self.next_pass = None
        self.next_step = None

    def reopen_walk(self, current: SegmentPass):
        # With the loop on again a walk that ended goes on after the pass playing, while its Exit is still ahead.
        if self.next_step is not None or self.frame >= current.frame_of(current.exit_ms):
            return
        if current.plain:
            self.steps = self.selection_steps(current.segment_id, current.entry_ms, current.exit_ms)
        else:
            self.steps = self.segment_steps(current.segment_id)
        current.closed = False
        current.end_ms = current.exit_ms
        self.next_step = UNFETCHED

    def pause(self, played_frame: float):
        with self.lock:
            state = self.snapshot(played_frame)
            self.forget_next_pass(state)
            self.playing = False
            self.passes = []
            return state

    def forget_next_pass(self, state: dict):
        # Play builds the next pass again, and the walk keeps the step it had taken.
        # The pass heard can lag behind the mix by the sink's buffer: the entries of the passes after it then play again, their transitions built again.
        heard = next((segment_pass for segment_pass in self.history if segment_pass.serial == state.get("serial")), None)
        later = [segment_pass for segment_pass in self.history if heard is not None and segment_pass.serial > heard.serial]
        if later:
            queued = [segment_pass.step for segment_pass in later if segment_pass.step is not None]
            if isinstance(self.next_step, dict):
                queued.append(self.next_step)
            steps = [dict(step, transition_rule=None) for step in queued]
            if steps:
                self.next_step = steps[0]
                self.steps = itertools.chain(steps[1:], self.steps)
        if heard is not None:
            self.current = heard
            kept = [segment_pass for segment_pass in self.history if segment_pass.serial <= heard.serial]
            self.history = deque(kept, maxlen=PASS_HISTORY_LENGTH)
        self.next_pass = None

    def skip_to_next(self):
        with self.lock:
            following = self.fetch() if self.next_step is UNFETCHED else self.next_step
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
            resumed.step = heard.step if heard is not None else None
            resumed.stop_at_ms = state.get("stop_at")
            resumed.pass_number = state.get("pass", 1)
            resumed.is_transition = state.get("transition", False)
            resumed.plain = state.get("plain", False)
            self.passes.append(resumed)
            self.current = resumed
            # The passes it cuts off are no longer shown, so the cursor goes to the new position at once, while the sink plays out what it holds.
            self.history = deque([resumed], maxlen=PASS_HISTORY_LENGTH)
            self.playing = True

    def start_first(self, step: dict, start_ms: float, from_zero: bool = False):
        segment = self.segment(step["segment_id"])
        entry_ms = step.get("entry", segment["entry"])
        exit_ms = step.get("exit", segment["exit"])
        lead = 0.06 * OUTPUT_RATE
        origin_frame = self.frame + lead - (0 if from_zero else start_ms * FRAMES_PER_MS)
        first = SegmentPass(step["segment_id"], step.get("item_id"), origin_frame, start_ms, entry_ms, exit_ms, self.pick_subs(segment))
        first.plain = step.get("plain", False)
        first.step = step
        if step.get("stop_after") is not None:
            first.stop_at_ms = entry_ms + step["stop_after"]
        self.passes.append(first)
        self.current = None
        self.set_current(first)
        self.next_step = UNFETCHED

    def set_current(self, segment_pass: SegmentPass):
        previous = self.current
        if previous is not None and previous.segment_id == segment_pass.segment_id and previous.item_id == segment_pass.item_id:
            segment_pass.pass_number = previous.pass_number + 1
        self.current = segment_pass
        self.history.append(segment_pass)

    def playlist_steps(self):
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

    def playlist_steps_after(self, item_id):
        if item_id is not None:
            walk = self.playlist_steps()
            for _ in range(MAX_WALK_STEPS):
                step = next(walk, None)
                if step is None:
                    break
                if step["item_id"] == item_id:
                    return walk
            self.walker = PlaylistWalker(self.rng)
        return self.playlist_steps()

    def segment_steps(self, segment_id: int):
        while True:
            yield {"segment_id": segment_id}
            if not self.loop_on:
                return

    def selection_steps(self, segment_id: int, start: float, end: float):
        while True:
            yield {"segment_id": segment_id, "entry": start, "exit": end, "plain": True}
            if not self.loop_on:
                return

    def fetch(self):
        return next(self.steps, None)

    def build_next(self, previous: SegmentPass, step: dict) -> SegmentPass:
        segment = self.segment(step["segment_id"])
        if step.get("plain"):
            rule = PLAIN_RULE
        else:
            rule = step.get("transition_rule") or self.rule(previous.segment_id, step["segment_id"])
        exit_frame = previous.frame_of(previous.exit_ms)
        previous.end_ms = self.content_end_of(previous) if rule["post_exit"] else previous.exit_ms
        fade_out_ramp = None
        if rule["fade_out"] > 0:
            start = exit_frame + rule["fade_out_offset"] * FRAMES_PER_MS
            fade_out_ramp = (start, start + rule["fade_out"] * FRAMES_PER_MS, 1.0, 0.0, rule["curve_out"])
            previous.ramps.append(fade_out_ramp)
        transition = self.segment(rule["trans_seg"]) if not step.get("transition_rule") else None
        if transition is not None:
            start_ms = 0.0 if rule["trans_pre_entry"] else transition["entry"]
            bridge_pass = SegmentPass(transition["id"], None, exit_frame - transition["entry"] * FRAMES_PER_MS, start_ms,
                                      transition["entry"], transition["exit"], self.pick_subs(transition))
            bridge_pass.is_transition = True
            if rule["trans_fade_in"] > 0:
                start = bridge_pass.frame_of(transition["entry"] + rule["trans_fade_in_offset"])
                bridge_pass.ramps.append((start, start + rule["trans_fade_in"] * FRAMES_PER_MS, 0.0, 1.0, rule["trans_curve_in"]))
            self.next_step = dict(step, transition_rule={
                "post_exit": rule["trans_post_exit"], "fade_out": rule["trans_fade_out"], "fade_out_offset": rule["trans_fade_out_offset"],
                "curve_out": rule["trans_curve_out"], "pre_entry": rule["pre_entry"], "fade_in": rule["fade_in"],
                "fade_in_offset": rule["fade_in_offset"], "curve_in": rule["curve_in"], "trans_seg": 0})
            bridge_pass.fade_out_ramp = fade_out_ramp
            return bridge_pass
        entry_ms = step.get("entry", segment["entry"])
        exit_ms = step.get("exit", segment["exit"])
        origin_frame = exit_frame - entry_ms * FRAMES_PER_MS
        start_ms = max(0.0 if rule["pre_entry"] else entry_ms, (self.frame + 0.03 * OUTPUT_RATE - origin_frame) / FRAMES_PER_MS)
        following = SegmentPass(step["segment_id"], step.get("item_id"), origin_frame, start_ms, entry_ms, exit_ms, self.pick_subs(segment))
        following.plain = step.get("plain", False)
        following.step = step
        if rule["fade_in"] > 0:
            start = following.frame_of(entry_ms + rule["fade_in_offset"])
            following.ramps.append((start, start + rule["fade_in"] * FRAMES_PER_MS, 0.0, 1.0, rule["curve_in"]))
        if step.get("stop_after") is not None:
            following.stop_at_ms = entry_ms + step["stop_after"]
        following.fade_out_ramp = fade_out_ramp
        return following

    def schedule(self):
        current = self.current
        if current is None:
            return
        if self.next_step is UNFETCHED:
            self.next_step = self.fetch()
        if self.next_step is not None and self.next_pass is None:
            self.next_pass = self.build_next(current, self.next_step)
            self.passes.append(self.next_pass)
        if self.next_step is None and not current.closed:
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
            self.ended = True
            return
        if self.frame >= current.frame_of(current.exit_ms):
            if self.next_pass is not None:
                following = self.next_pass
                if not following.is_transition:
                    self.next_step = UNFETCHED
                self.next_pass = None
                self.set_current(following)
            elif self.next_step is None and self.frame >= current.frame_of(current.end_ms):
                self.playing = False
                self.ended = True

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
            self.passes = [segment_pass for segment_pass in self.passes if segment_pass is self.current or segment_pass is self.next_pass or self.frame < segment_pass.frame_of(segment_pass.end_ms) + 0.1 * OUTPUT_RATE]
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
        first = max(math.ceil(segment_pass.frame_of(start_ms)), int(block_start))
        last = min(math.floor(segment_pass.frame_of(end_ms)), int(block_start) + frames)
        if last <= first:
            return
        audio = self.get_pcm(clip["src"])
        if audio is None:
            if clip["src"] not in self.missing_media and clip["src"] not in self.unplayable_media:
                self.missing_media.add(clip["src"])
                self.request_pcm(clip["src"])
            return
        source_first = round(first - segment_pass.origin_frame - clip["play_at"] * FRAMES_PER_MS)
        count = last - first
        offset = first - int(block_start)
        # A clip longer than its WEM plays it again from the start.
        source_frames = np.arange(source_first, source_first + count) % round(clip["src_dur"] * FRAMES_PER_MS)
        decoded = source_frames < len(audio.frames)
        samples = np.zeros((count, 2), dtype=np.float32)
        samples[decoded] = audio.frames[source_frames[decoded]] / 32768.0
        positions_ms = (np.arange(count, dtype=np.float64) + first - segment_pass.origin_frame) / FRAMES_PER_MS
        gain = np.full(count, level, dtype=np.float64)
        if clip["fade_in"] > 0:
            gain *= curve_values(clip["curve_in"], (positions_ms - heard_start) / clip["fade_in"])
        if clip["fade_out"] > 0:
            gain *= 1 - curve_values(clip["curve_out"], 1 - (heard_end - positions_ms) / clip["fade_out"])
        volume_curve = next((automation["points"] for automation in clip.get("automations", []) if automation["type"] == VOLUME_AUTOMATION and automation["points"]), None)
        if volume_curve:
            seconds = (positions_ms - heard_start) / 1000
            values = np.full(len(seconds), float(volume_curve[0][1]))
            for (start, start_value, curve), (end, end_value, _) in zip(volume_curve, volume_curve[1:]):
                inside = (seconds >= start) & (seconds < end)
                if end > start and inside.any():
                    values[inside] = start_value + (end_value - start_value) * curve_values(curve, (seconds[inside] - start) / (end - start))
            values[seconds >= volume_curve[-1][0]] = volume_curve[-1][1]
            gain *= np.where(values <= 0, np.maximum(1 + values, 0), 1 / np.maximum(1 - values, SILENT_GAIN))
        if envelope is not None:
            gain *= envelope[offset:offset + count]
        mix[offset:offset + count] += samples * gain[:, None].astype(np.float32)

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
            audible = self.playing
            if self.ended:
                # The walk has ended: what the sink still holds plays on, and the position stops where the music does.
                end_ms = shown.stop_at_ms if shown.stop_at_ms is not None else shown.end_ms
                audible = position < end_ms
                position = min(position, end_ms)
            pre_entry = self.next_pass is not None and self.next_pass.frame_of(self.next_pass.start_ms) <= played_frame < self.next_pass.frame_of(self.next_pass.entry_ms)
            post_exit = any(segment_pass is not shown and segment_pass is not self.next_pass and played_frame < segment_pass.frame_of(segment_pass.end_ms) and played_frame >= segment_pass.frame_of(segment_pass.exit_ms)
                            for segment_pass in self.passes)
            return {
                "playing": audible, "segment_id": shown.segment_id, "item_id": shown.item_id, "position": position,
                "entry": shown.entry_ms, "exit": shown.exit_ms, "pass": shown.pass_number, "transition": shown.is_transition,
                "pre_entry": pre_entry, "post_exit": post_exit, "seam": self.seam, "stop_at": shown.stop_at_ms,
                "loading": bool(self.missing_media), "subs": dict(shown.subs), "serial": shown.serial, "plain": shown.plain,
            }

    def media_arrived(self, wem_id: int):
        with self.lock:
            self.missing_media.discard(wem_id)

    def media_failed(self, wem_id: int) -> bool:
        # A WEM that can't be decoded plays as silence until the next Play, instead of being waited for.
        with self.lock:
            waited = wem_id in self.missing_media
            self.missing_media.discard(wem_id)
            self.unplayable_media.add(wem_id)
            return waited


class MixerDevice(QIODevice):
    def __init__(self, engine: PlaybackEngine):
        super().__init__()
        self.engine = engine

    def readData(self, maxlen: int) -> bytes:
        frames = max(0, maxlen // 4)
        if frames == 0:
            return b""
        mix = self.engine.render(frames) * self.engine.playback_volume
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
    failed = pyqtSignal()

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
            logger.warning("The audio output does not take 48 kHz stereo")
            self.failed.emit()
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
