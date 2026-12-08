import math

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QImage, QPainterPath, QPen, QPolygonF
from PyQt6.QtQml import qmlRegisterType
from PyQt6.QtQuick import QQuickPaintedItem

import src.games.app_config as app_config
from src.gui import themes
from src.gui.bridges.hirc_audio_media import MEDIA, PEAK_STEP_MS
from src.gui.bridges.hirc_editor_model import curve_values, fmt_short, fmt_time
from src.system.localization import localized

CLIP_BAR_HEIGHT = 18
UNHEARD_SUBTRACK_OPACITY = 0.35


def theme_color(colors: dict, name: str, alpha: int = 255) -> QColor:
    color = QColor(colors[name])
    color.setAlpha(round(color.alpha() * alpha / 255))
    return color


def repainting_property(name: str, kind, notify):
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
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._clips = []
        self._viewStartMs = 0.0
        self._pixelsPerSecond = 6.0
        self._subCount = 1
        self._audibleSub = -1
        self._colors = themes.theme_colors(app_config.GAME_ID)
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
    colors = repainting_property("colors", "QVariantMap", changed)
    muted = repainting_property("muted", bool, changed)
    revision = repainting_property("revision", int, changed)

    def paint(self, painter):
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            return
        base_opacity = 0.4 if self._muted else 1.0
        row_height = (height - 12) / max(1, self._subCount)
        for clip in self._clips:
            top = 6 + clip["sub"] * row_height
            box = QRectF((clip["play_at"] - self._viewStartMs) / 1000 * self._pixelsPerSecond, top, max(4.0, clip["src_dur"] / 1000 * self._pixelsPerSecond),
                         max(1.0, row_height - 4))
            if box.right() < 0 or box.left() > width:
                continue
            heard = self._audibleSub == -1 or clip["sub"] == self._audibleSub
            painter.setOpacity(base_opacity * (1.0 if heard else UNHEARD_SUBTRACK_OPACITY))
            path = QPainterPath()
            path.addRoundedRect(box, 6, 6)
            painter.save()
            painter.setClipPath(path)
            painter.fillRect(box, theme_color(self._colors, "waveBox"))
            wave_top = box.top() + CLIP_BAR_HEIGHT
            wave_height = box.height() - CLIP_BAR_HEIGHT
            scale = self._pixelsPerSecond / 1000
            if wave_height >= 2:
                self.paint_wave(painter, clip, box, wave_top, wave_height, width)
                start = box.left() + clip["begin_trim"] * scale
                end = box.left() + (clip["src_dur"] + clip["end_trim"]) * scale
                if clip["fade_in"] > 0:
                    self.paint_fade(painter, start, start + clip["fade_in"] * scale, clip["curve_in"], True, wave_top, wave_height)
                if clip["fade_out"] > 0:
                    self.paint_fade(painter, end - clip["fade_out"] * scale, end, clip["curve_out"], False, wave_top, wave_height)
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
                painter.setPen(QPen(theme_color(self._colors, "text", 15), 3.5))
                x = region.left() - region.height()
                while x < region.right() + region.height():
                    painter.drawLine(QPointF(x, region.bottom()), QPointF(x + region.height(), region.top()))
                    x += 10
                painter.restore()
                dash = QPen(theme_color(self._colors, "waveTrimmed"), 1, Qt.PenStyle.DashLine)
                painter.setPen(dash)
                painter.drawLine(QPointF(edge_x - 0.5, region.top()), QPointF(edge_x - 0.5, region.bottom()))
                if region.width() >= 80:
                    painter.setFont(self.label_font)
                    painter.setPen(theme_color(self._colors, "textMuted"))
                    painter.drawText(QRectF(region.left() + 6, region.top() + 3, region.width() - 8, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                                     localized("trimmed %1", fmt_short(trimmed_ms)))
            painter.restore()
            painter.setPen(QPen(theme_color(self._colors, "waveBorder"), 1))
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
        accent, quiet_wave = theme_color(self._colors, "accent"), theme_color(self._colors, "waveQuiet")
        loud = np.array([accent.blue(), accent.green(), accent.red(), 255], dtype=np.uint8)
        quiet = np.array([quiet_wave.blue(), quiet_wave.green(), quiet_wave.red(), 255], dtype=np.uint8)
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
        painter.fillRect(QRectF(x_start, wave_top + channel_height - 0.5, columns, 1), theme_color(self._colors, "shadow", 128))
        for channel in range(2):
            painter.fillRect(QRectF(x_start, wave_top + channel_height * channel + channel_height / 2, columns, 1), theme_color(self._colors, "text", 13))

    def paint_fade(self, painter, left: float, right: float, curve: int, rising: bool, wave_top: float, wave_height: float):
        if right - left < 1:
            return
        fractions = np.linspace(0.0, 1.0, max(2, int(right - left)) + 1)
        gains = curve_values(curve, fractions) if rising else 1 - curve_values(curve, fractions)
        points = [QPointF(left + (right - left) * fraction, wave_top + (1 - gain) * wave_height) for fraction, gain in zip(fractions, gains)]
        shade = QPolygonF([QPointF(left, wave_top)] + points + [QPointF(right, wave_top)])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme_color(self._colors, "shadow", 140))
        painter.drawPolygon(shade)
        painter.setPen(QPen(theme_color(self._colors, "text", 217), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(QPolygonF(points))


class TimeRuler(QQuickPaintedItem):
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
        self._colors = themes.theme_colors(app_config.GAME_ID)
        self.font = QFont("Alatsi")
        self.font.setPixelSize(11)

    viewStartMs = repainting_property("viewStartMs", float, changed)
    pixelsPerSecond = repainting_property("pixelsPerSecond", float, changed)
    barsMode = repainting_property("barsMode", bool, changed)
    entryMs = repainting_property("entryMs", float, changed)
    exitMs = repainting_property("exitMs", float, changed)
    beatMs = repainting_property("beatMs", float, changed)
    beatsPerBar = repainting_property("beatsPerBar", int, changed)
    colors = repainting_property("colors", "QVariantMap", changed)

    def x_of(self, ms: float) -> float:
        return (ms - self._viewStartMs) / 1000 * self._pixelsPerSecond

    def paint(self, painter):
        width, height = self.width(), self.height()
        end_ms = self._viewStartMs + width / self._pixelsPerSecond * 1000
        painter.setFont(self.font)
        text_color, tick_color = theme_color(self._colors, "rulerText"), theme_color(self._colors, "rulerTick")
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
                painter.fillRect(QRectF(x, 12 if labelled else 20, 1, height), text_color if labelled else tick_color)
                if labelled:
                    painter.setPen(text_color)
                    painter.drawText(QPointF(x + 3, 13), str(index + 1))
                if self._beatMs / 1000 * self._pixelsPerSecond > 7:
                    for beat in range(1, self._beatsPerBar):
                        painter.fillRect(QRectF(round(self.x_of(ms + beat * self._beatMs)), 24, 1, 6), theme_color(self._colors, "rulerBeat"))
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
                painter.fillRect(QRectF(x, 12 if is_major else 22, 1, height), text_color if is_major else theme_color(self._colors, "rulerSubtick"))
                if is_major:
                    text = fmt_time(ms)
                    if major < 1000:
                        text = text.replace("0:", "", 1) if text.lstrip("−").startswith("0:") else text
                    elif text.endswith(".000"):
                        text = text[:-4]
                    painter.setPen(text_color)
                    painter.drawText(QPointF(x + 3, 13), text)
                ms += minor
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(theme_color(self._colors, "accent")))
        for marker_ms in (self._entryMs, self._exitMs):
            x = self.x_of(marker_ms)
            painter.drawPolygon(QPolygonF([QPointF(x - 5, height), QPointF(x + 5, height), QPointF(x, height - 6)]))


def register_timeline_types():
    # The HIRC Editor's QML imports these painted items as HircTimeline, so they are registered before any QML loads.
    qmlRegisterType(WaveformLane, "HircTimeline", 1, 0, "WaveformLane")
    qmlRegisterType(TimeRuler, "HircTimeline", 1, 0, "TimeRuler")
