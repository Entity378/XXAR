import sys
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from src.gui.bridges.base_worker import BaseWorker, WorkerRegistry
from src.system.logger import get_logger

logger = get_logger(__name__)

project_root = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(project_root))
sys.path.insert(0, str(project_root / "src"))

from src.audio.converter import AudioConverter, free_path
from src.system.localization import localized


class ConversionWorker(BaseWorker):
    progress = pyqtSignal(str)
    # Named conversionDone (not finished) so it never shadows QThread.finished.
    conversionDone = pyqtSignal(bool, str)

    def __init__(self, mode, input_path, output_path, sample_rate, normalize=True, normalize_lufs=-9):
        super().__init__()
        self.mode = mode
        self.input_path = input_path
        self.output_path = output_path
        self.sample_rate = sample_rate
        self.normalize = normalize
        self.normalize_lufs = normalize_lufs
        self.converter = None

    def work(self):
        try:
            self.converter = AudioConverter()
            input_p = Path(self.input_path)
            output_p = Path(self.output_path) if self.output_path else None

            if self.mode == 0:
                if input_p.is_dir():
                    self.progress.emit(localized("Converting WEM files in directory..."))
                    result = self.converter.batch_wem_to_wav(
                        str(input_p), str(output_p) if output_p else None
                    )
                    converted_count = len(result)
                    if converted_count == 1:
                        self.conversionDone.emit(True, localized("Converted 1 WEM file to WAV"))
                    else:
                        self.conversionDone.emit(True, localized("Converted %1 WEM files to WAV", converted_count))
                else:
                    self.progress.emit(localized("Converting %1...", input_p.name))
                    output_file = self._single_output(input_p, output_p, ".wav")
                    result = self.converter.wem_to_wav(str(input_p), output_file)
                    self.conversionDone.emit(True, localized("Converted to: %1", result))

            elif self.mode == 1:
                if input_p.is_dir():
                    self.progress.emit(localized("Converting audio files in directory..."))
                    result = self.converter.batch_any_to_wav(
                        str(input_p), str(output_p) if output_p else None,
                        normalize=self.normalize, normalize_lufs=self.normalize_lufs
                    )
                    converted_count = len(result)
                    if converted_count == 1:
                        self.conversionDone.emit(True, localized("Converted 1 file to WAV"))
                    else:
                        self.conversionDone.emit(True, localized("Converted %1 files to WAV", converted_count))
                else:
                    self.progress.emit(localized("Converting %1...", input_p.name))
                    output_file = self._single_output(input_p, output_p, ".wav")
                    result = self.converter.any_to_wav(
                        str(input_p), output_file, sample_rate=self.sample_rate,
                        normalize=self.normalize, normalize_lufs=self.normalize_lufs
                    )
                    self.conversionDone.emit(True, localized("Converted to: %1", result))

            else:
                if input_p.is_dir():
                    self.progress.emit(localized("Converting WAV files to WEM..."))
                    result = self.converter.batch_wav_to_vorbis_wem(
                        str(input_p), str(output_p) if output_p else None,
                        normalize=self.normalize, normalize_lufs=self.normalize_lufs
                    )
                    converted_count = len(result)
                    if converted_count == 1:
                        self.conversionDone.emit(True, localized("Converted 1 WAV file to WEM"))
                    else:
                        self.conversionDone.emit(True, localized("Converted %1 WAV files to WEM", converted_count))
                else:
                    self.progress.emit(localized("Converting %1...", input_p.name))
                    output_file = self._single_output(input_p, output_p, ".wem")
                    result = self.converter.any_to_vorbis_wem(
                        str(input_p), output_file,
                        normalize=self.normalize, normalize_lufs=self.normalize_lufs
                    )
                    self.conversionDone.emit(True, localized("Converted to: %1", result))

        except Exception as e:
            error_msg = str(e)
            self.conversionDone.emit(False, localized("Conversion failed:\n%1", error_msg))

    def _single_output(self, input_p, output_p, suffix):
        if not output_p:
            output_p = input_p.with_suffix(suffix)
        elif output_p.is_dir():
            output_p = output_p / input_p.with_suffix(suffix).name
        return str(free_path(output_p))


class AudioConversionBridge(QObject):
    inputPathSelected = pyqtSignal(str)
    outputPathSelected = pyqtSignal(str)
    conversionStarted = pyqtSignal()
    conversionFinished = pyqtSignal()
    logMessage = pyqtSignal(str)
    errorOccurred = pyqtSignal(str, str)
    conversionSuccess = pyqtSignal(str, str)
    conversionErrorDialog = pyqtSignal(str, str)

    def __init__(self):
        super().__init__()
        self._workers = WorkerRegistry("audio_conversion")

    @pyqtSlot(int, str, str, int, bool, int)
    def convertAudio(self, mode, input_path, output_path, sample_rate, normalize, lufs=-9):
        logger.info(f"Starting conversion - Mode: {mode}, Input: {input_path}")

        if not input_path:
            self.errorOccurred.emit(localized("Error"), localized("Please select an input file or directory"))
            return

        if not Path(input_path).exists():
            self.errorOccurred.emit(localized("Error"), localized("Input path does not exist:\n%1", input_path))
            return

        if self._workers.is_running("convert"):
            self.errorOccurred.emit(localized("Busy"), localized("A conversion is already in progress."))
            return

        self.conversionStarted.emit()
        self.logMessage.emit(localized("Input: %1", input_path))
        self.logMessage.emit(localized("Output: %1", output_path or localized("Auto (same as input)")))
        self.logMessage.emit(localized("Mode: %1", ["WEM -> WAV", "Audio -> WAV", "WAV -> WEM"][mode]))
        self.logMessage.emit(localized("Normalize: %1", localized("On (%1 LUFS)", lufs) if normalize else localized("Off")))
        self.logMessage.emit(localized("Starting conversion...\n"))

        worker = ConversionWorker(mode, input_path, output_path, sample_rate, normalize, lufs)
        worker.progress.connect(self._on_progress)
        worker.conversionDone.connect(self._onFinished)
        self._workers.start("convert", worker)

    def _on_progress(self, message):
        logger.info(message)
        self.logMessage.emit(message)

    def _onFinished(self, success, message):
        logger.info(f"Finished - Success: {success}, Message: {message}")
        self.logMessage.emit("\n" + message)
        self.conversionFinished.emit()

        if success:
            self.conversionSuccess.emit(localized("Conversion Complete"), message)
        else:
            self.conversionErrorDialog.emit(localized("Conversion Error"), message)
