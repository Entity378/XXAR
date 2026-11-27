import math

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QImage, QPainterPath, QPen, QPolygonF
from PyQt6.QtQml import qmlRegisterType
from PyQt6.QtQuick import QQuickPaintedItem

from src.gui.bridges.hirc_audio_media import MEDIA, PEAK_STEP_MS
from src.gui.bridges.hirc_editor_model import curve_values, fmt_short, fmt_time
from src.system.localization import localized

CLIP_BAR_HEIGHT = 18
UNHEARD_SUBTRACK_OPACITY = 0.35
TRIMMED_LINE = QColor("#7a7d85")
QUIET_WAVE = QColor("#4a4d55")
LABEL_COLOR = QColor("#8d8e93")


def repainting_property(name: str, kind, notify):
    # A QML property that repaints its item whenever the value changes.
    attribute = "_" + name

    def getter(self):
        return getattr(self, attribute)

    def setter(self, value):
        if kind is QColor:
            value = QColor(value)
        if getattr(self, attribute) != value:
            setattr(self, attribute, value)
            self.changed.emit()
            self.update()

    return pyqtProperty(kind, fget=getter, fset=setter, notify=notify)


class WaveformLane(QQuickPaintedItem):
    # Paints the clips of one track for the part of the lane in view: box, waveform, trimmed parts and fades.
    # The QML lane puts it under the clip bars and handles, and moves it with the scroll so it always covers the view.
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._clips = []
        self._viewStartMs = 0.0
        self._pixelsPerSecond = 6.0
        self._subCount = 1
        self._audibleSub = -1
        self._accent = QColor("#34c27a")
        self._muted = False
        self._revision = 0
        self.label_font = QFont("Alatsi")
        self.label_font.setPixelSize(10)

    def _get_clips(self):
        return self._clips

    def _set_clips(self, value):
        value = value.toVariant() if hasattr(value, "toVariant") else value
        self._clips = [dict(clip) for clip in value or []]
        self.changed.emit()
        self.update()

    clips = pyqtProperty("QVariantList", fget=_get_clips, fset=_set_clips, notify=changed)
    viewStartMs = repainting_property("viewStartMs", float, changed)
    pixelsPerSecond = repainting_property("pixelsPerSecond", float, changed)
    subCount = repainting_property("subCount", int, changed)
    audibleSub = repainting_property("audibleSub", int, changed)
    accent = repainting_property("accent", QColor, changed)
    muted = repainting_property("muted", bool, changed)
    revision = repainting_property("revision", int, changed)

    def x_of(self, ms: float) -> float:
        return (ms - self._viewStartMs) / 1000 * self._pixelsPerSecond

    def paint(self, painter):
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            return
        base_opacity = 0.4 if self._muted else 1.0
        row_height = (height - 12) / max(1, self._subCount)
        for clip in self._clips:
            top = 6 + clip["sub"] * row_height
            box = QRectF(self.x_of(clip["play_at"]), top, max(4.0, clip["src_dur"] / 1000 * self._pixelsPerSecond), max(1.0, row_height - 4))
            if box.right() < 0 or box.left() > width:
                continue
            # A subtrack the player doesn't play stays dim, so the lit row is the one heard.
            heard = self._audibleSub == -1 or clip["sub"] == self._audibleSub
            painter.setOpacity(base_opacity * (1.0 if heard else UNHEARD_SUBTRACK_OPACITY))
            self.paint_clip(painter, clip, box, width)

    def paint_clip(self, painter, clip: dict, box: QRectF, width: float):
        path = QPainterPath()
        path.addRoundedRect(box, 6, 6)
        painter.save()
        painter.setClipPath(path)
        painter.fillRect(box, QColor("#17191c"))
        wave_top = box.top() + CLIP_BAR_HEIGHT
        wave_height = box.height() - CLIP_BAR_HEIGHT
        if wave_height >= 2:
            self.paint_wave(painter, clip, box, wave_top, wave_height, width)
            self.paint_fades(painter, clip, box, wave_top, wave_height)
        self.paint_trimmed(painter, clip, box)
        painter.restore()
        painter.setPen(QPen(QColor("#2a2d33"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)

    def paint_wave(self, painter, clip: dict, box: QRectF, wave_top: float, wave_height: float, width: float):
        x_start, x_end = max(0, math.floor(box.left())), min(math.ceil(width), math.ceil(box.right()))
        columns = x_end - x_start
        if columns <= 0:
            return
        image_height = max(1, int(wave_height))
        pixels = np.zeros((image_height, columns, 4), dtype=np.uint8)
        ms_per_pixel = 1000 / self._pixelsPerSecond
        column_ms = (np.arange(x_start, x_end) + 0.5 - box.left()) * ms_per_pixel
        peaks = MEDIA.get_peaks(clip["src"])
        channel_height = image_height / 2
        rows = np.arange(image_height)[:, None]
        audible = (column_ms >= clip["begin_trim"]) & (column_ms <= clip["src_dur"] + clip["end_trim"])
        loud = np.array([self._accent.blue(), self._accent.green(), self._accent.red(), 255], dtype=np.uint8)
        quiet = np.array([QUIET_WAVE.blue(), QUIET_WAVE.green(), QUIET_WAVE.red(), 255], dtype=np.uint8)
        for channel in range(2):
            middle = channel_height * channel + channel_height / 2
            if peaks is None:
                amplitude = np.zeros(columns)
            else:
                levels = peaks[min(channel, len(peaks) - 1)]
                first = np.clip(np.floor((column_ms - ms_per_pixel / 2) / PEAK_STEP_MS).astype(np.int64), 0, max(0, len(levels) - 1))
                last = np.clip(np.floor((column_ms + ms_per_pixel / 2) / PEAK_STEP_MS).astype(np.int64) + 1, 1, len(levels))
                if ms_per_pixel <= PEAK_STEP_MS or len(levels) == 0:
                    amplitude = levels[first] if len(levels) else np.zeros(columns)
                else:
                    # The last column takes the peaks up to its own end, not to the end of the WEM as reduceat would.
                    cumulative_max = np.maximum.reduceat(levels[:last[-1]], first) if len(first) else np.zeros(0)
                    amplitude = np.where(last > first, cumulative_max, 0.0)
                amplitude = np.where((column_ms < 0) | (column_ms > clip["src_dur"]), 0.0, amplitude)
            half = np.maximum(1.0, amplitude * (channel_height / 2 - 3))
            mask = (rows >= middle - half[None, :]) & (rows <= middle + half[None, :])
            pixels[mask & audible[None, :]] = loud
            pixels[mask & ~audible[None, :]] = quiet
        image = QImage(pixels.data, columns, image_height, columns * 4, QImage.Format.Format_ARGB32)
        painter.drawImage(QPointF(x_start, wave_top), image)
        painter.fillRect(QRectF(x_start, wave_top + channel_height - 0.5, columns, 1), QColor(0, 0, 0, 128))
        for channel in range(2):
            painter.fillRect(QRectF(x_start, wave_top + channel_height * channel + channel_height / 2, columns, 1), QColor(255, 255, 255, 13))

    def paint_fades(self, painter, clip: dict, box: QRectF, wave_top: float, wave_height: float):
        scale = self._pixelsPerSecond / 1000
        start = box.left() + clip["begin_trim"] * scale
        end = box.left() + (clip["src_dur"] + clip["end_trim"]) * scale
        if clip["fade_in"] > 0:
            self.paint_fade(painter, start, start + clip["fade_in"] * scale, clip["curve_in"], True, wave_top, wave_height)
        if clip["fade_out"] > 0:
            self.paint_fade(painter, end - clip["fade_out"] * scale, end, clip["curve_out"], False, wave_top, wave_height)

    def paint_fade(self, painter, x0: float, x1: float, curve: int, rising: bool, wave_top: float, wave_height: float):
        if x1 - x0 < 1:
            return
        fractions = np.linspace(0.0, 1.0, max(2, int(x1 - x0)) + 1)
        gains = curve_values(curve, fractions) if rising else 1 - curve_values(curve, fractions)
        points = [QPointF(x0 + (x1 - x0) * fraction, wave_top + (1 - gain) * wave_height) for fraction, gain in zip(fractions, gains)]
        shade = QPolygonF([QPointF(x0, wave_top)] + points + [QPointF(x1, wave_top)])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 140))
        painter.drawPolygon(shade)
        painter.setPen(QPen(QColor(255, 255, 255, 217), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF(points))

    def paint_trimmed(self, painter, clip: dict, box: QRectF):
        scale = self._pixelsPerSecond / 1000
        left_width = clip["begin_trim"] * scale
        right_start = (clip["src_dur"] + clip["end_trim"]) * scale
        regions = []
        if left_width >= 1:
            regions.append((QRectF(box.left(), box.top(), left_width, box.height()), clip["begin_trim"], box.left() + left_width))
        if box.width() - right_start >= 1:
            regions.append((QRectF(box.left() + right_start, box.top(), box.width() - right_start, box.height()), -clip["end_trim"], box.left() + right_start))
        for region, trimmed_ms, edge_x in regions:
            painter.save()
            painter.setClipRect(region, Qt.ClipOperation.IntersectClip)
            painter.setPen(QPen(QColor(255, 255, 255, 15), 3.5))
            x = region.left() - region.height()
            while x < region.right() + region.height():
                painter.drawLine(QPointF(x, region.bottom()), QPointF(x + region.height(), region.top()))
                x += 10
            painter.restore()
            dash = QPen(TRIMMED_LINE, 1, Qt.PenStyle.DashLine)
            painter.setPen(dash)
            painter.drawLine(QPointF(edge_x - 0.5, region.top()), QPointF(edge_x - 0.5, region.bottom()))
            if region.width() >= 80:
                painter.setFont(self.label_font)
                painter.setPen(LABEL_COLOR)
                painter.drawText(QRectF(region.left() + 6, region.top() + 3, region.width() - 8, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                                 localized("trimmed %1", fmt_short(trimmed_ms)))


class TimeRuler(QQuickPaintedItem):
    # The time or bar ruler over the lanes, painted for the part in view with the Entry and Exit markers under it.
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._viewStartMs = 0.0
        self._pixelsPerSecond = 6.0
        self._barsMode = False
        self._entryMs = 0.0
        self._exitMs = 0.0
        self._beatMs = 500.0
        self._beatsPerBar = 4
        self._accent = QColor("#34c27a")
        self.font = QFont("Alatsi")
        self.font.setPixelSize(11)

    viewStartMs = repainting_property("viewStartMs", float, changed)
    pixelsPerSecond = repainting_property("pixelsPerSecond", float, changed)
    barsMode = repainting_property("barsMode", bool, changed)
    entryMs = repainting_property("entryMs", float, changed)
    exitMs = repainting_property("exitMs", float, changed)
    beatMs = repainting_property("beatMs", float, changed)
    beatsPerBar = repainting_property("beatsPerBar", int, changed)
    accent = repainting_property("accent", QColor, changed)

    def x_of(self, ms: float) -> float:
        return (ms - self._viewStartMs) / 1000 * self._pixelsPerSecond

    def paint(self, painter):
        width, height = self.width(), self.height()
        end_ms = self._viewStartMs + width / self._pixelsPerSecond * 1000
        painter.setFont(self.font)
        if self._barsMode:
            bar = self._beatMs * max(1, self._beatsPerBar)
            bar_pixels = bar / 1000 * self._pixelsPerSecond
            every = max(1, math.ceil(46 / max(bar_pixels, 0.01)))
            first = math.floor((self._entryMs - self._viewStartMs) / bar)
            index = -first
            ms = self._entryMs - first * bar
            while ms <= end_ms:
                x = round(self.x_of(ms)) + 0.5
                labelled = index % every == 0
                painter.fillRect(QRectF(x, 12 if labelled else 20, 1, height), QColor("#c9cacd") if labelled else QColor("#4a4c52"))
                if labelled:
                    painter.setPen(QColor("#c9cacd"))
                    painter.drawText(QPointF(x + 3, 13), str(index + 1))
                if self._beatMs / 1000 * self._pixelsPerSecond > 7:
                    for beat in range(1, self._beatsPerBar):
                        painter.fillRect(QRectF(round(self.x_of(ms + beat * self._beatMs)), 24, 1, 6), QColor("#34363b"))
                ms += bar
                index += 1
        else:
            steps = [100, 250, 500, 1000, 2000, 5000, 10000, 15000, 30000, 60000]
            major = next((step for step in steps if step / 1000 * self._pixelsPerSecond >= 70), 60000)
            minor = major / 5
            ms = math.ceil(self._viewStartMs / minor) * minor
            while ms <= end_ms:
                x = round(self.x_of(ms)) + 0.5
                is_major = round(ms) % major == 0
                painter.fillRect(QRectF(x, 12 if is_major else 22, 1, height), QColor("#c9cacd") if is_major else QColor("#45474d"))
                if is_major:
                    text = fmt_time(ms)
                    if major < 1000:
                        text = text.replace("0:", "", 1) if text.lstrip("−").startswith("0:") else text
                    elif text.endswith(".000"):
                        text = text[:-4]
                    painter.setPen(QColor("#c9cacd"))
                    painter.drawText(QPointF(x + 3, 13), text)
                ms += minor
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self._accent))
        for marker_ms in (self._entryMs, self._exitMs):
            x = self.x_of(marker_ms)
            painter.drawPolygon(QPolygonF([QPointF(x - 5, height), QPointF(x + 5, height), QPointF(x, height - 6)]))


def register_timeline_types():
    # The HIRC Editor's QML imports these painted items as HircTimeline, so they are registered before any QML loads.
    qmlRegisterType(WaveformLane, "HircTimeline", 1, 0, "WaveformLane")
    qmlRegisterType(TimeRuler, "HircTimeline", 1, 0, "TimeRuler")
