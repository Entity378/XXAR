import io
import math
import subprocess
import threading
import wave
from collections import OrderedDict
from pathlib import Path

import numpy as np

from src.audio.converter import AudioConverter
from src.settings.config_manager import get_cache_dir, get_temp_dir
from src.system.logger import get_logger
from src.system.subprocess_utils import SUBPROCESS_KWARGS

logger = get_logger(__name__)

PEAK_STEP_MS = 10
OUTPUT_RATE = 48000
PCM_CACHE_BYTES = 512 * 1024 * 1024
PEAK_CACHE_BYTES = 64 * 1024 * 1024


def wave_needs_samples(pixels_per_second: float) -> bool:
    return pixels_per_second * PEAK_STEP_MS > 1000


class DecodedAudio:
    # Interleaved 16-bit PCM of one WEM, always two channels so every clip mixes the same way.

    def __init__(self, frames: np.ndarray, sample_rate: int):
        self.frames = frames
        self.sample_rate = sample_rate

    @property
    def length_ms(self) -> float:
        return len(self.frames) * 1000 / self.sample_rate


class MediaStore:
    def __init__(self):
        self.game_id = ""
        self.media_index = {}
        self.added_wem_dir = None
        self.peaks = OrderedDict()
        self.peak_bytes = 0
        self.pcm = OrderedDict()
        self.pcm_bytes = 0
        self.lock = threading.Lock()
        self.converter = None
        self.failed = set()

    def configure(self, game_id: str, media_index: dict, added_wem_dir: Path):
        with self.lock:
            self.game_id = game_id
            self.media_index = media_index
            self.added_wem_dir = added_wem_dir
            self.peaks.clear()
            self.peak_bytes = 0
            self.pcm.clear()
            self.pcm_bytes = 0
            self.failed = set()

    def added_wem(self, wem_id: int):
        wem_path = self.added_wem_dir / f"{wem_id}.wem" if self.added_wem_dir else None
        return wem_path if wem_path is not None and wem_path.exists() else None

    def forget(self, wem_id: int):
        with self.lock:
            if wem_id in self.peaks:
                self.peak_bytes -= self.peaks.pop(wem_id).nbytes
            if wem_id in self.pcm:
                self.pcm_bytes -= self.pcm.pop(wem_id).frames.nbytes
            self.failed.discard(wem_id)

    def peaks_file(self, wem_id: int, location: dict) -> Path:
        return get_cache_dir() / "hirc_editor" / "peaks" / self.game_id / f"{wem_id}_{location['size']}.npy"

    def get_peaks(self, wem_id: int):
        with self.lock:
            peaks = self.peaks.get(wem_id)
            if peaks is not None:
                self.peaks.move_to_end(wem_id)
            return peaks

    def remember_peaks(self, wem_id: int, peaks):
        with self.lock:
            if wem_id in self.peaks:
                self.peak_bytes -= self.peaks.pop(wem_id).nbytes
            self.peaks[wem_id] = peaks
            self.peak_bytes += peaks.nbytes
            while self.peak_bytes > PEAK_CACHE_BYTES and len(self.peaks) > 1:
                _, dropped = self.peaks.popitem(last=False)
                self.peak_bytes -= dropped.nbytes

    def get_pcm(self, wem_id: int):
        with self.lock:
            audio = self.pcm.get(wem_id)
            if audio is not None:
                self.pcm.move_to_end(wem_id)
            return audio

    def needs_work(self, wem_id: int, want_pcm: bool) -> bool:
        if wem_id in self.failed:
            return False
        if wem_id not in self.media_index and self.added_wem(wem_id) is None:
            return False
        if want_pcm:
            return wem_id not in self.pcm
        return wem_id not in self.peaks

    def load_cached_peaks(self, wem_id: int) -> bool:
        location = self.media_index.get(wem_id)
        if location is None:
            return False
        peaks_path = self.peaks_file(wem_id, location)
        if not peaks_path.exists():
            return False
        try:
            peaks = np.load(peaks_path)
        except (OSError, ValueError):
            return False
        # Older builds kept one level per block instead of its lowest and highest sample, so their file is decoded again and rewritten.
        if peaks.ndim != 3:
            return False
        self.remember_peaks(wem_id, peaks)
        return True

    def read_wem(self, wem_id: int) -> bytes:
        added = self.added_wem(wem_id)
        if added is not None:
            return added.read_bytes()
        location = self.media_index[wem_id]
        with open(location["path"], "rb") as pck_file:
            pck_file.seek(location["offset"])
            return pck_file.read(location["size"])

    def decode(self, wem_id: int) -> DecodedAudio:
        if self.converter is None:
            self.converter = AudioConverter()
        added = self.added_wem(wem_id)
        if added is not None:
            return self.decode_wem_file(added)
        wem_bytes = self.read_wem(wem_id)
        temp_dir = Path(get_temp_dir()) / "hirc_editor"
        temp_dir.mkdir(parents=True, exist_ok=True)
        wem_path = temp_dir / f"{wem_id}_{threading.get_ident()}.wem"
        wem_path.write_bytes(wem_bytes)
        try:
            return self.decode_wem_file(wem_path)
        finally:
            wem_path.unlink(missing_ok=True)

    def decode_wem_file(self, wem_path: Path) -> DecodedAudio:
        if not self.converter.vgmstream_path:
            raise RuntimeError("vgmstream is not installed")
        # vgmstream would loop a WEM with loop points twice and fade it, so -i plays it once as stored.
        result = subprocess.run([self.converter.vgmstream_path, "-i", "-p", str(wem_path)], capture_output=True, check=True, **SUBPROCESS_KWARGS)
        wav_bytes = result.stdout
        with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
            channels, sample_width, sample_rate = wav_file.getnchannels(), wav_file.getsampwidth(), wav_file.getframerate()
            raw = wav_file.readframes(wav_file.getnframes())
        if sample_width != 2:
            raise ValueError(f"unsupported sample width {sample_width}")
        samples = np.frombuffer(raw, dtype=np.int16).reshape(-1, channels)
        if channels == 1:
            samples = np.repeat(samples, 2, axis=1)
        elif channels > 2:
            samples = samples[:, :2]
        if sample_rate != OUTPUT_RATE:
            command = [self.converter.ffmpeg_path, "-f", "s16le", "-ar", str(sample_rate), "-ac", "2", "-i", "-", "-ar", str(OUTPUT_RATE), "-f", "s16le", "-"]
            resampled = subprocess.run(command, input=samples.tobytes(), capture_output=True, check=True, **SUBPROCESS_KWARGS)
            samples = np.frombuffer(resampled.stdout, dtype=np.int16).reshape(-1, 2)
            sample_rate = OUTPUT_RATE
        return DecodedAudio(np.ascontiguousarray(samples), sample_rate)

    def process(self, wem_id: int, want_pcm: bool) -> bool:
        if not want_pcm and self.load_cached_peaks(wem_id):
            return True
        try:
            audio = self.decode(wem_id)
        except Exception as e:
            logger.warning(f"WEM {wem_id} not decoded: {e}")
            self.failed.add(wem_id)
            return False
        step = max(1, round(audio.sample_rate * PEAK_STEP_MS / 1000))
        count = math.ceil(len(audio.frames) / step)
        padded = np.zeros((count * step, 2), dtype=np.int16)
        padded[:len(audio.frames)] = audio.frames
        blocks = padded.reshape(count, step, 2)
        # Each block keeps its lowest and its highest sample, so the waveform shows the shape of the signal as the samples drawn closer in do.
        lowest = blocks.min(axis=1).T / 32768.0
        highest = blocks.max(axis=1).T / 32768.0
        peaks = np.stack([lowest, highest], axis=1).astype(np.float32)
        self.remember_peaks(wem_id, peaks)
        location = self.media_index.get(wem_id)
        if location is not None:
            peaks_path = self.peaks_file(wem_id, location)
            try:
                peaks_path.parent.mkdir(parents=True, exist_ok=True)
                np.save(peaks_path, peaks)
            except OSError:
                pass
        with self.lock:
            if wem_id in self.pcm:
                self.pcm_bytes -= self.pcm.pop(wem_id).frames.nbytes
            self.pcm[wem_id] = audio
            self.pcm_bytes += audio.frames.nbytes
            while self.pcm_bytes > PCM_CACHE_BYTES and len(self.pcm) > 1:
                _, dropped = self.pcm.popitem(last=False)
                self.pcm_bytes -= dropped.frames.nbytes
        return True


MEDIA = MediaStore()
