import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from ffmpeg_normalize import FFmpegNormalize

from src.settings.config_manager import get_tools_dir
from src.system.localization import localized
from src.system.logger import get_logger
from src.system.subprocess_utils import IS_WINDOWS
from src.system.subprocess_utils import SUBPROCESS_KWARGS as _subprocess_kwargs
from src.wwise.wem_format import riff_format
from src.wwise.wem_ptadpcm import pcm_to_ptadpcm_wem
from src.wwise.wem_vorbis import ogg_vorbis_to_wem

logger = get_logger(__name__)

# Loudness normalization never pushes the true peak above this.
TRUE_PEAK_CEILING_DBTP = -1.5

WEM_VORBIS_QUALITY = 10
# Wwise stores nothing above 48 kHz, and its Vorbis codebooks only cover mono and stereo.
WEM_MAX_SAMPLE_RATE = 48000
WEM_MAX_CHANNELS = 2


def _wem_channels_and_rate(wav_file, replaced_channels):
    # A replacement keeps the channels of the WEM it replaces, the ones the sound's 3D positioning was made for.
    # Otherwise the WAV keeps its own format within what Wwise stores, and a header that cannot be read gets 48 kHz stereo.
    with open(wav_file, "rb") as handle:
        wav_format = riff_format(handle)
    channels, sample_rate = wav_format[1:] if wav_format else (WEM_MAX_CHANNELS, WEM_MAX_SAMPLE_RATE)
    return min(replaced_channels or channels, WEM_MAX_CHANNELS), min(sample_rate, WEM_MAX_SAMPLE_RATE)


def wem_format_tag_and_channels(wem_bytes):
    wem_format = riff_format(io.BytesIO(wem_bytes))
    return wem_format[:2] if wem_format else None


class AudioConverter:

    def __init__(self):

        self.ffmpeg_path = self._find_ffmpeg()
        self.vgmstream_path = self._find_vgmstream()

    def _find_ffmpeg(self):

        if IS_WINDOWS:

            tools_root = get_tools_dir()
            possible_paths = [
                tools_root / "audio" / "ffmpeg" / "ffmpeg-master-latest-win64-gpl" / "bin" / "ffmpeg.exe",
                tools_root / "audio" / "ffmpeg" / "bin" / "ffmpeg.exe",
            ]

            for local_ffmpeg in possible_paths:
                if local_ffmpeg.exists():
                    return str(local_ffmpeg.resolve())

        ffmpeg = shutil.which('ffmpeg')
        if not ffmpeg:

            if IS_WINDOWS:
                return None

            raise RuntimeError(
                localized("FFmpeg not found! Install it via your package manager:\n  Arch:          sudo pacman -S ffmpeg\n  Ubuntu/Debian: sudo apt install ffmpeg\n  Fedora:        sudo dnf install ffmpeg")
            )
        return ffmpeg

    def _find_vgmstream(self):

        if IS_WINDOWS:

            local_vgmstream = get_tools_dir() / "audio" / "vgmstream" / "vgmstream-cli.exe"
            if local_vgmstream.exists():
                return str(local_vgmstream.resolve())

        vgmstream = shutil.which('vgmstream-cli')
        return vgmstream

    def refresh_tools(self):

        self.ffmpeg_path = self._find_ffmpeg()
        self.vgmstream_path = self._find_vgmstream()

    def wem_to_wav(self, wem_file, output_file=None):

        wem_file = Path(wem_file)
        if output_file is None:
            output_file = wem_file.with_suffix('.wav')
        else:
            output_file = Path(output_file)

        if not self.vgmstream_path and not self.ffmpeg_path:
            if IS_WINDOWS:
                raise RuntimeError(
                    localized("Audio conversion tools not found.\n\nPlease install FFmpeg and vgmstream from the Settings page.")
                )
            else:
                raise RuntimeError(
                    localized("Audio conversion tools not found.\n\nPlease install vgmstream-cli and ffmpeg:\n  Arch Linux: sudo pacman -S vgmstream ffmpeg\n  Ubuntu/Debian: sudo apt install vgmstream-cli ffmpeg")
                )

        if self.vgmstream_path:
            try:
                subprocess.run([
                    self.vgmstream_path,
                    '-o', str(output_file),
                    str(wem_file)
                ], check=True, capture_output=True, **_subprocess_kwargs)
                logger.info(f"Converted (vgmstream): {wem_file.name} -> {output_file.name}")
                return output_file
            except subprocess.CalledProcessError:
                logger.error("vgmstream failed, trying FFmpeg...")

        if self.ffmpeg_path:
            try:
                subprocess.run([
                    self.ffmpeg_path,
                    '-i', str(wem_file),
                    '-acodec', 'pcm_s16le',
                    '-ar', '48000',
                    '-y',
                    str(output_file)
                ], check=True, capture_output=True, text=True, **_subprocess_kwargs)
                logger.info(f"Converted (ffmpeg): {wem_file.name} -> {output_file.name}")
                return output_file
            except subprocess.CalledProcessError:
                pass

        if IS_WINDOWS:
            raise RuntimeError(
                localized("\n=== Failed to convert %1 ===\nWEM files require vgmstream-cli for conversion.\n\nPlease install the audio tools from the Settings page.\n", wem_file.name)
            )
        else:
            raise RuntimeError(
                localized("\n=== Failed to convert %1 ===\nWEM files use a custom Wwise audio format that requires vgmstream-cli.\n\nInstall vgmstream-cli:\n  Arch Linux (AUR): yay -S vgmstream-cli-bin\n  Ubuntu/Debian:    sudo apt install vgmstream-cli\n  Or build from:    https://github.com/vgmstream/vgmstream\n\nFFmpeg cannot decode this WEM file format.\n", wem_file.name)
            )

    def _reachable_lufs(self, input_file, target_lufs):
        # Loudnorm drops its linear mode and compresses whenever the target needs more gain than the peak ceiling allows.
        # The target is lowered here to the loudest level a plain gain can still reach.
        cmd = [
            self.ffmpeg_path, '-hide_banner', '-i', str(input_file),
            '-af', 'loudnorm=print_format=json',
            '-f', 'null', '-',
        ]
        result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **_subprocess_kwargs)
        report = result.stderr.decode('utf-8', errors='replace')
        try:
            measured = json.loads(report[report.rfind('{'):report.rfind('}') + 1])
            headroom_lufs = float(measured['input_i']) + TRUE_PEAK_CEILING_DBTP - float(measured['input_tp'])
        except (ValueError, KeyError):
            return target_lufs

        if not math.isfinite(headroom_lufs) or headroom_lufs >= target_lufs:
            return target_lufs
        logger.info(
            f"{input_file.name} peaks at {float(measured['input_tp']):.1f} dBTP: target lowered from "
            f"{target_lufs} to {headroom_lufs:.1f} LUFS to keep the normalization linear"
        )
        return headroom_lufs

    def _require_ffmpeg(self):
        if self.ffmpeg_path:
            return
        if IS_WINDOWS:
            raise RuntimeError(
                localized("FFmpeg not found.\n\nPlease install the audio tools from the Settings page.")
            )
        raise RuntimeError(
            localized("FFmpeg not found.\n\nPlease install ffmpeg:\n  Arch Linux: sudo pacman -S ffmpeg\n  Ubuntu/Debian: sudo apt install ffmpeg")
        )

    def any_to_wav(self, input_file, output_file=None, sample_rate=48000, channels=2, normalize=True, normalize_lufs=-9):

        self._require_ffmpeg()

        input_file = Path(input_file)
        tmp_generated = False
        if output_file is None:
            candidate = input_file.with_suffix('.wav')
            if candidate == input_file:
                tmp = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
                tmp.close()
                output_file = Path(tmp.name)
                tmp_generated = True
            else:
                output_file = candidate
        else:
            output_file = Path(output_file)

        wrote_output = False
        try:
            if normalize:
                # EBU R128 two-pass loudness normalization
                normalize_lufs = self._reachable_lufs(input_file, normalize_lufs)
                os.environ["FFMPEG_PATH"] = self.ffmpeg_path
                normalizer = FFmpegNormalize(
                    normalization_type="ebu",
                    target_level=normalize_lufs,
                    true_peak=TRUE_PEAK_CEILING_DBTP,
                    loudness_range_target=11.0,
                    sample_rate=sample_rate,
                    audio_channels=channels,
                    audio_codec="pcm_f32le",
                    progress=False,
                )
                normalizer.add_media_file(str(input_file), str(output_file))
                normalizer.run_normalization()
            else:
                cmd = [
                    self.ffmpeg_path, '-i', str(input_file),
                    '-acodec', 'pcm_f32le',
                    '-ar', str(sample_rate),
                    '-ac', str(channels),
                    '-y', str(output_file),
                ]
                result = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **_subprocess_kwargs)
                if result.returncode != 0:
                    stderr_msg = result.stderr.decode('utf-8', errors='replace').strip()
                    # Extract the last meaningful line from ffmpeg stderr
                    lines = [l for l in stderr_msg.splitlines() if l.strip()]
                    short_reason = lines[-1] if lines else "unknown error"
                    raise RuntimeError(localized("FFmpeg failed to convert %1: %2", input_file.name, short_reason))

            norm_msg = f" (normalized to {normalize_lufs} LUFS)" if normalize else ""
            logger.info(f"Converted: {input_file.name} -> {output_file.name}{norm_msg}")
            wrote_output = True
            return output_file
        finally:
            # Remove the auto-created temp .wav if the conversion didn't finish.
            if tmp_generated and not wrote_output:
                output_file.unlink(missing_ok=True)

    def _encoder_output(self, wav_file, output_options):
        command = [self.ffmpeg_path, '-hide_banner', '-loglevel', 'error', '-i', str(wav_file), *output_options, '-']
        result = subprocess.run(command, capture_output=True, **_subprocess_kwargs)
        if result.returncode != 0:
            lines = [line for line in result.stderr.decode('utf-8', errors='replace').splitlines() if line.strip()]
            raise RuntimeError(localized("Failed to convert %1 to .wem: %2", wav_file.name, lines[-1] if lines else result.returncode))
        return result.stdout

    def _write_wem(self, wem_bytes, wav_file, output_file):
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_bytes(wem_bytes)
        logger.info(f"Converted: {wav_file.name} -> {output_file.name}")
        return output_file

    def wav_to_wem(self, wav_file, output_file=None, replaced_channels=None):
        # libvorbis encodes at the quality Wwise used and wem_vorbis rewrites the stream as Wwise would have written it.
        self._require_ffmpeg()
        wav_file = Path(wav_file)
        output_file = Path(output_file) if output_file else wav_file.with_suffix('.wem')
        channels, sample_rate = _wem_channels_and_rate(wav_file, replaced_channels)
        ogg_data = self._encoder_output(wav_file, ['-ar', str(sample_rate), '-ac', str(channels), '-c:a', 'libvorbis', '-q:a', str(WEM_VORBIS_QUALITY), '-f', 'ogg'])
        try:
            wem_bytes = ogg_vorbis_to_wem(ogg_data)
        except (ValueError, OSError) as e:
            raise RuntimeError(localized("Failed to convert %1 to .wem: %2", wav_file.name, e))
        return self._write_wem(wem_bytes, wav_file, output_file)

    def wav_to_ptadpcm_wem(self, wav_file, output_file=None, replaced_channels=None):
        self._require_ffmpeg()
        wav_file = Path(wav_file)
        output_file = Path(output_file) if output_file else wav_file.with_suffix('.wem')
        channels, sample_rate = _wem_channels_and_rate(wav_file, replaced_channels)
        pcm_data = self._encoder_output(wav_file, ['-ar', str(sample_rate), '-ac', str(channels), '-c:a', 'pcm_s16le', '-f', 's16le'])
        samples = np.frombuffer(pcm_data, dtype='<i2').reshape(-1, channels)
        return self._write_wem(pcm_to_ptadpcm_wem(samples, sample_rate), wav_file, output_file)

    @contextmanager
    def _encoder_wav(self, input_file, normalize, normalize_lufs, replaced_channels):
        if input_file.suffix.lower() == '.wav' and not normalize:
            yield input_file
            return
        with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as tmp:
            tmp_wav = Path(tmp.name)
        try:
            channels = min(replaced_channels, WEM_MAX_CHANNELS) if replaced_channels else WEM_MAX_CHANNELS
            self.any_to_wav(input_file, tmp_wav, sample_rate=WEM_MAX_SAMPLE_RATE, channels=channels, normalize=normalize, normalize_lufs=normalize_lufs)
            yield tmp_wav
        finally:
            tmp_wav.unlink(missing_ok=True)

    def any_to_wem(self, input_file, output_file=None, normalize=False, normalize_lufs=-9, replaced_channels=None):
        input_file = Path(input_file)
        output_file = Path(output_file) if output_file else input_file.with_suffix('.wem')
        with self._encoder_wav(input_file, normalize, normalize_lufs, replaced_channels) as wav_file:
            return self.wav_to_wem(wav_file, output_file, replaced_channels)

    def any_to_ptadpcm_wem(self, input_file, output_file=None, normalize=False, normalize_lufs=-9, replaced_channels=None):
        input_file = Path(input_file)
        output_file = Path(output_file) if output_file else input_file.with_suffix('.wem')
        with self._encoder_wav(input_file, normalize, normalize_lufs, replaced_channels) as wav_file:
            return self.wav_to_ptadpcm_wem(wav_file, output_file, replaced_channels)

    def batch_convert_wem_to_wav(self, input_dir, output_dir=None):

        input_dir = Path(input_dir)
        if output_dir is None:
            output_dir = input_dir / 'wav'
        else:
            output_dir = Path(output_dir)

        output_dir.mkdir(parents=True, exist_ok=True)

        wem_files = list(input_dir.glob('*.wem'))
        converted = []

        logger.info(f"\nConverting {len(wem_files)} .wem files to .wav...")

        for i, wem_file in enumerate(wem_files):
            try:
                output_file = output_dir / wem_file.with_suffix('.wav').name
                self.wem_to_wav(wem_file, output_file)
                converted.append(output_file)
            except Exception as e:
                logger.error(f"[{i+1}/{len(wem_files)}] Error: {e}")

        logger.info(f"\nConverted {len(converted)}/{len(wem_files)} files")
        return converted

    def batch_convert_to_wav(self, input_dir, output_dir=None, pattern='*', normalize=True, normalize_lufs=-9):

        input_dir = Path(input_dir)
        if output_dir is None:
            output_dir = input_dir / 'wav'
        else:
            output_dir = Path(output_dir)

        output_dir.mkdir(parents=True, exist_ok=True)

        audio_extensions = ['.mp3', '.flac', '.ogg', '.m4a', '.aac', '.opus', '.wma']
        audio_files = []

        for ext in audio_extensions:
            audio_files.extend(input_dir.glob(f'*{ext}'))

        converted = []

        logger.info(f"\nConverting {len(audio_files)} audio files to .wav...")

        for i, audio_file in enumerate(audio_files):
            try:
                output_file = output_dir / audio_file.with_suffix('.wav').name
                self.any_to_wav(audio_file, output_file, normalize=normalize, normalize_lufs=normalize_lufs)
                converted.append(output_file)
            except Exception as e:
                logger.error(f"[{i+1}/{len(audio_files)}] Error: {e}")

        logger.info(f"\nConverted {len(converted)}/{len(audio_files)} files")
        return converted

    def batch_convert_wav_to_wem(self, input_dir, output_dir=None, normalize=False, normalize_lufs=-9):

        input_dir = Path(input_dir)
        if output_dir is None:
            output_dir = input_dir / 'wem'
        else:
            output_dir = Path(output_dir)

        output_dir.mkdir(parents=True, exist_ok=True)
        self._require_ffmpeg()

        wav_files = list(input_dir.glob('*.wav'))

        if not wav_files:
            logger.info(f"No .wav files found in {input_dir}")
            return []

        converted = []
        for wav_file in wav_files:
            wem_file = output_dir / wav_file.with_suffix('.wem').name
            try:
                self.any_to_wem(wav_file, wem_file, normalize=normalize, normalize_lufs=normalize_lufs)
                converted.append(wem_file)
            except Exception as e:
                logger.error(f"Error converting {wav_file.name}: {e}")
        return converted


def main():

    if len(sys.argv) < 2:
        logger.info("Usage: python audio_converter.py <input_file_or_dir> [output] [--mode=MODE]")
        logger.info("")
        logger.info("Modes:")
        logger.info("  wem2wav  - Convert .wem to .wav (default)")
        logger.info("  any2wav  - Convert any audio format to .wav")
        logger.info("  wav2wem  - Convert .wav to .wem")
        logger.info("")
        logger.info("Examples:")
        logger.info("  python audio_converter.py extracted/")
        logger.info("  python audio_converter.py my_audio.mp3 output.wav")
        logger.info("  python audio_converter.py music_folder/ ./wav --mode=any2wav")
        logger.info("  python audio_converter.py audio.wav --mode=wav2wem")
        logger.info("  python audio_converter.py wav_folder/ ./wem --mode=wav2wem")
        sys.exit(1)

    input_path = Path(sys.argv[1])
    output_path = sys.argv[2] if len(sys.argv) > 2 and not sys.argv[2].startswith('--') else None

    mode = 'wem2wav'
    for arg in sys.argv:
        if arg.startswith('--mode='):
            mode = arg.split('=')[1]

    converter = AudioConverter()

    try:
        if input_path.is_dir():
            if mode == 'wav2wem':
                converter.batch_convert_wav_to_wem(input_path, output_path)
            elif mode in ['any2wav', 'mp32wav']:
                converter.batch_convert_to_wav(input_path, output_path)
            else:
                converter.batch_convert_wem_to_wav(input_path, output_path)
        else:

            if mode == 'wav2wem' or input_path.suffix == '.wav':
                converter.wav_to_wem(input_path, output_path)
            elif input_path.suffix == '.wem':
                converter.wem_to_wav(input_path, output_path)
            else:
                converter.any_to_wav(input_path, output_path)
    except Exception as e:
        logger.error(f"\n[X] Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
