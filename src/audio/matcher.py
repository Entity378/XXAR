import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from src.audio import constellation
from src.system.logger import get_logger

logger = get_logger(__name__)


def _hz_to_mel(hz):
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _mel_to_hz(mel):
    return 700.0 * (10.0 ** (mel / 2595.0) - 1.0)


def _mel_filterbank(sample_rate, n_fft, n_mels=40):
    low_mel = _hz_to_mel(0)
    high_mel = _hz_to_mel(sample_rate / 2)
    mel_points = np.linspace(low_mel, high_mel, n_mels + 2)
    hz_points = _mel_to_hz(mel_points)

    bin_points = np.floor((n_fft + 1) * hz_points / sample_rate).astype(int)
    n_bins = n_fft // 2 + 1
    filterbank = np.zeros((n_mels, n_bins))

    for i in range(n_mels):
        left = bin_points[i]
        center = bin_points[i + 1]
        right = bin_points[i + 2]

        for j in range(left, center):
            if j < n_bins and center != left:
                filterbank[i, j] = (j - left) / (center - left)
        for j in range(center, right):
            if j < n_bins and right != center:
                filterbank[i, j] = (right - j) / (right - center)

    return filterbank


DEFAULT_WEIGHTS = {
    "mfcc":     0.30,
    "chroma":   0.15,
    "contrast": 0.10,
    "centroid": 0.10,
    "energy":   0.05,
    "zcr":      0.05,
    "rolloff":  0.10,
    "flatness": 0.05,
    "onset":    0.10,
}


class AudioMatcher:
    def __init__(self, ffmpeg_path, vgmstream_path, fingerprint_database=None):
        self.ffmpeg_path = ffmpeg_path
        self.vgmstream_path = vgmstream_path
        self.fingerprint_database = fingerprint_database

    def extract_fingerprint(self, audio_path, sample_rate=48000):
        audio_path = Path(audio_path)
        if audio_path.suffix.lower() == ".wem":
            audio_data = constellation.decode_wem_bytes(
                self.ffmpeg_path, audio_path.read_bytes(), self.vgmstream_path,
                sample_rate=sample_rate,
            )
        else:
            audio_data = constellation.decode_file(self.ffmpeg_path, audio_path, sample_rate=sample_rate)
        if audio_data is None or len(audio_data) == 0:
            return None
        return self._build_fingerprint(audio_data, sample_rate)

    def extract_fingerprint_from_bytes(self, wem_bytes, sample_rate=48000):
        audio_data = constellation.decode_wem_bytes(
            self.ffmpeg_path, wem_bytes, self.vgmstream_path, sample_rate=sample_rate,
        )
        if audio_data is None or len(audio_data) == 0:
            return None
        return self._build_fingerprint(audio_data, sample_rate)

    def _build_fingerprint(self, audio_data, sample_rate):
        if len(audio_data) < sample_rate * 0.1:
            return None

        n_fft = 4096
        hop = 2048

        if len(audio_data) < n_fft:
            n_fft = max(256, len(audio_data) // 4)
            hop = n_fft // 4

        f, t, spectrogram = constellation.magnitude_spectrogram(audio_data, sample_rate, n_fft, hop)

        power = spectrogram ** 2

        fingerprint = {
            "mfcc": self._extract_mfcc(power, sample_rate, n_fft),
            "spectral_centroid": self._spectral_centroid(f, power),
            "energy": self._energy_profile(audio_data),
            "chroma": self._extract_chroma(f, power),
            "spectral_contrast": self._spectral_contrast(power, n_bands=6),
            "zero_crossing_rate": self._zero_crossing_rate(audio_data),
            "spectral_rolloff": self._spectral_rolloff(f, power),
            "spectral_flatness": self._spectral_flatness(power),
            "onset_strength": self._onset_strength(power),
            "duration": len(audio_data) / sample_rate,
            "sample_rate": sample_rate
        }

        return fingerprint

    def _extract_mfcc(self, power_spectrogram, sample_rate, n_fft, n_mfcc=13, n_mels=40):
        filterbank = _mel_filterbank(sample_rate, n_fft, n_mels)

        mel_spec = filterbank @ power_spectrogram
        mel_spec = np.log(mel_spec + 1e-10)

        angles = np.pi / n_mels * np.outer(np.arange(n_mfcc), np.arange(n_mels) + 0.5)
        dct_basis = np.sqrt(2 / n_mels) * np.cos(angles)
        dct_basis[0] /= np.sqrt(2)
        mfcc = dct_basis @ mel_spec

        mfcc_mean = np.mean(mfcc, axis=1)
        mfcc_std = np.std(mfcc, axis=1)

        return {"mean": mfcc_mean.tolist(), "std": mfcc_std.tolist()}

    def _spectral_centroid(self, f, power_spectrogram):
        centroid = np.sum(f[:, np.newaxis] * power_spectrogram, axis=0) / (np.sum(power_spectrogram, axis=0) + 1e-10)

        return {
            "mean": float(np.mean(centroid)),
            "std": float(np.std(centroid))
        }

    def _energy_profile(self, audio_data):
        chunk_size = 2048
        chunks = [audio_data[i:i+chunk_size] for i in range(0, len(audio_data), chunk_size)]
        energy = [np.sqrt(np.mean(chunk**2)) for chunk in chunks if len(chunk) > 0]

        return {
            "mean": float(np.mean(energy)),
            "std": float(np.std(energy)),
            "max": float(np.max(energy))
        }

    def _extract_chroma(self, f, power_spectrogram):
        chroma = np.zeros(12)
        for i, freq in enumerate(f):
            if 40.0 <= freq <= 4000.0:
                try:
                    pitch_class = round(12 * np.log2(freq / 440.0)) % 12
                    chroma[pitch_class] += np.mean(power_spectrogram[i, :])
                except (ValueError, OverflowError):
                    continue

        total = np.sum(chroma)
        if total > 0:
            chroma = chroma / total

        return chroma.tolist()

    def _spectral_contrast(self, power_spectrogram, n_bands=6):
        n_freq = power_spectrogram.shape[0]
        band_size = max(1, n_freq // n_bands)
        contrasts = []

        for i in range(n_bands):
            band_start = i * band_size
            band_end = min((i + 1) * band_size, n_freq)
            band_power = power_spectrogram[band_start:band_end, :]

            if band_power.size == 0:
                contrasts.append(0.0)
                continue

            peak = np.percentile(band_power, 90, axis=0)
            valley = np.percentile(band_power, 10, axis=0)
            contrast = np.mean(np.log10(peak + 1e-10) - np.log10(valley + 1e-10))
            contrasts.append(float(contrast))

        return contrasts

    def _zero_crossing_rate(self, audio_data):
        zero_crossings = np.sum(np.abs(np.diff(np.sign(audio_data)))) / 2
        zero_crossing_rate = zero_crossings / len(audio_data)
        return float(zero_crossing_rate)

    def _spectral_rolloff(self, f, power_spectrogram, rolloff_percent=0.85):
        total_energy = np.sum(power_spectrogram, axis=0)
        cumulative = np.cumsum(power_spectrogram, axis=0)
        threshold = rolloff_percent * total_energy

        rolloff_idx = np.argmax(cumulative >= threshold[np.newaxis, :], axis=0)
        rolloff_freq = f[np.clip(rolloff_idx, 0, len(f) - 1)]

        return {
            "mean": float(np.mean(rolloff_freq)),
            "std": float(np.std(rolloff_freq))
        }

    def _spectral_flatness(self, power_spectrogram):
        geo_mean = np.exp(np.mean(np.log(power_spectrogram + 1e-10), axis=0))
        arith_mean = np.mean(power_spectrogram, axis=0) + 1e-10
        flatness = geo_mean / arith_mean

        return {
            "mean": float(np.mean(flatness)),
            "std": float(np.std(flatness))
        }

    def _onset_strength(self, power_spectrogram):
        log_spec = np.log(power_spectrogram + 1e-10)

        diff = np.diff(log_spec, axis=1)
        diff = np.maximum(0, diff)

        onset = np.mean(diff, axis=0)

        if len(onset) == 0:
            return {"mean": 0.0, "std": 0.0, "max": 0.0}

        return {
            "mean": float(np.mean(onset)),
            "std": float(np.std(onset)),
            "max": float(np.max(onset))
        }

    def compare_fingerprints(self, first_fingerprint, second_fingerprint, weights=None):
        if first_fingerprint is None or second_fingerprint is None:
            return 0.0

        w = weights if weights is not None else DEFAULT_WEIGHTS

        mfcc1 = np.array(first_fingerprint["mfcc"]["mean"])
        mfcc2 = np.array(second_fingerprint["mfcc"]["mean"])
        mfcc_cos = self._cosine_similarity(mfcc1, mfcc2)
        mfcc_std1 = np.array(first_fingerprint["mfcc"]["std"])
        mfcc_std2 = np.array(second_fingerprint["mfcc"]["std"])
        mfcc_std_cos = self._cosine_similarity(mfcc_std1, mfcc_std2)
        mfcc_score = 100 * (0.7 * max(0, mfcc_cos) + 0.3 * max(0, mfcc_std_cos))

        chroma1 = np.array(first_fingerprint["chroma"])
        chroma2 = np.array(second_fingerprint["chroma"])
        chroma_cos = self._cosine_similarity(chroma1, chroma2)
        chroma_score = 100 * max(0, chroma_cos)

        contrast1 = np.array(first_fingerprint["spectral_contrast"])
        contrast2 = np.array(second_fingerprint["spectral_contrast"])
        contrast_cos = self._cosine_similarity(contrast1, contrast2)
        contrast_score = 100 * max(0, contrast_cos)

        centroid_diff = abs(first_fingerprint["spectral_centroid"]["mean"] - second_fingerprint["spectral_centroid"]["mean"])
        max_centroid = max(first_fingerprint["spectral_centroid"]["mean"], second_fingerprint["spectral_centroid"]["mean"], 1.0)
        centroid_score = 100 * np.exp(-centroid_diff / (max_centroid * 0.3))

        energy_mean_diff = abs(first_fingerprint["energy"]["mean"] - second_fingerprint["energy"]["mean"])
        max_energy = max(first_fingerprint["energy"]["mean"], second_fingerprint["energy"]["mean"], 0.001)
        energy_score = 100 * np.exp(-energy_mean_diff / (max_energy * 0.5))

        zcr_diff = abs(first_fingerprint["zero_crossing_rate"] - second_fingerprint["zero_crossing_rate"])
        max_zcr = max(first_fingerprint["zero_crossing_rate"], second_fingerprint["zero_crossing_rate"], 0.001)
        zcr_score = 100 * np.exp(-zcr_diff / (max_zcr * 0.5))

        rolloff_diff = abs(first_fingerprint["spectral_rolloff"]["mean"] - second_fingerprint["spectral_rolloff"]["mean"])
        max_rolloff = max(first_fingerprint["spectral_rolloff"]["mean"], second_fingerprint["spectral_rolloff"]["mean"], 1.0)
        rolloff_score = 100 * np.exp(-rolloff_diff / (max_rolloff * 0.3))

        flatness_diff = abs(first_fingerprint["spectral_flatness"]["mean"] - second_fingerprint["spectral_flatness"]["mean"])
        flatness_score = 100 * np.exp(-flatness_diff / 0.15)

        onset1 = first_fingerprint.get("onset_strength", {"mean": 0, "std": 0})
        onset2 = second_fingerprint.get("onset_strength", {"mean": 0, "std": 0})
        onset_mean_diff = abs(onset1["mean"] - onset2["mean"])
        max_onset = max(onset1["mean"], onset2["mean"], 0.001)
        onset_score = 100 * np.exp(-onset_mean_diff / (max_onset * 0.5))

        total_score = (
            w["mfcc"]     * mfcc_score
            + w["chroma"]   * chroma_score
            + w["contrast"] * contrast_score
            + w["centroid"] * centroid_score
            + w["energy"]   * energy_score
            + w["zcr"]      * zcr_score
            + w["rolloff"]  * rolloff_score
            + w["flatness"] * flatness_score
            + w["onset"]    * onset_score
        )

        dur1 = first_fingerprint["duration"]
        dur2 = second_fingerprint["duration"]
        if max(dur1, dur2) > 0:
            duration_ratio = min(dur1, dur2) / max(dur1, dur2)
        else:
            duration_ratio = 1.0

        if duration_ratio < 0.3:
            total_score *= 0.4
        elif duration_ratio < 0.5:
            total_score *= 0.6
        elif duration_ratio < 0.7:
            total_score *= 0.85

        return total_score

    @staticmethod
    def _cosine_similarity(a, b):
        norm_a = np.linalg.norm(a)
        norm_b = np.linalg.norm(b)
        if norm_a < 1e-10 or norm_b < 1e-10:
            return 0.0
        return float(np.dot(a, b) / (norm_a * norm_b))

    def _process_candidate(self, recording_fp, wem_bytes, file_info):
        try:
            candidate_fp = None
            if self.fingerprint_database:
                candidate_fp = self.fingerprint_database.get_fingerprint(wem_bytes)

            if candidate_fp is None:
                candidate_fp = self.extract_fingerprint_from_bytes(wem_bytes)
                if candidate_fp is None:
                    return None

                if self.fingerprint_database:
                    try:
                        self.fingerprint_database.add_fingerprint(wem_bytes, candidate_fp)
                    except Exception as e:
                        logger.error(f"Failed to cache fingerprint: {e}")

            score = self.compare_fingerprints(recording_fp, candidate_fp)
            return (score, file_info)
        except Exception as e:
            logger.error(f"Error processing {file_info.get('id', '?')}: {e}")
            return None

    def find_matches(self, recording_fp, candidate_files, top_n=10, progress_callback=None, cancel_event=None, max_workers=None):
        total = len(candidate_files)
        if total == 0:
            return []

        if max_workers is None:
            max_workers = min(os.cpu_count() or 4, 8)

        matches = []
        completed = 0
        progress_lock = threading.Lock()

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {}
            for wem_bytes, file_info in candidate_files:
                if cancel_event and cancel_event.is_set():
                    break
                future = executor.submit(self._process_candidate, recording_fp, wem_bytes, file_info)
                futures[future] = file_info

            for future in as_completed(futures):
                if cancel_event and cancel_event.is_set():
                    for f in futures:
                        f.cancel()
                    break

                with progress_lock:
                    completed += 1
                    if progress_callback:
                        progress_callback(completed, total)

                result = future.result()
                if result is not None:
                    matches.append(result)

        matches.sort(key=lambda x: x[0], reverse=True)

        return matches[:top_n]
