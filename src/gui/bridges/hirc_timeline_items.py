import math

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PyQt6.QtQml import qmlRegisterType
from PyQt6.QtQuick import QQuickPaintedItem

import src.games.app_config as app_config
from src.gui import themes
from src.gui.bridges.hirc_audio_media import MEDIA, PEAK_STEP_MS, wave_needs_samples
from src.gui.bridges.hirc_editor_model import curve_values, fmt_short, fmt_time
from src.system.localization import localized

CLIP_BAR_HEIGHT = 18
UNHEARD_SUBTRACK_OPACITY = 0.35
# Shapes are cut this far outside the view, so their rounded corners stay out of sight and no coordinate outgrows what the painter can place.
VIEW_MARGIN = 16
SAMPLE_DOT_SPACING = 8
RULER_LABEL_WIDTH = 100


def theme_color(colors: dict, name: str, alpha: int = 255) -> QColor:
    color = QColor(colors[name])
    color.setAlpha(round(color.alpha() * alpha / 255))
    return color


def column_extremes(lowest: np.ndarray, highest: np.ndarray, edges: np.ndarray):
    low = np.zeros(len(edges) - 1)
    high = np.zeros(len(edges) - 1)
    count = len(lowest)
    columns = np.flatnonzero((edges[1:] > 0) & (edges[:-1] < count))
    if not len(columns):
        return low, high
    first = np.clip(np.floor(edges[columns]).astype(np.int64), 0, count - 1)
    stop = min(count, max(int(first[-1]) + 1, math.ceil(edges[columns[-1] + 1])))
    low[columns] = np.minimum.reduceat(lowest[:stop], first)
    high[columns] = np.maximum.reduceat(highest[:stop], first)
    return low, high


def sample_extremes(samples: np.ndarray, edges: np.ndarray):
    low, high = column_extremes(samples, samples, edges)
    # A column also takes the last sample before it, so the trace runs on from column to column without gaps.
    previous = samples[np.clip(np.floor(edges[:-1]).astype(np.int64) - 1, 0, len(samples) - 1)]
    inside = (edges[1:] > 0) & (edges[:-1] < len(samples))
    low = np.where(inside, np.minimum(low, previous), 0)
    high = np.where(inside, np.maximum(high, previous), 0)
    return low / 32768.0, high / 32768.0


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
        # At this size Alatsi's kerning hides a decimal point under the 9 after it.
        self.label_font.setKerning(False)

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
        scale = self._pixelsPerSecond / 1000
        for clip in self._clips:
            wem_left = (clip["play_at"] - self._viewStartMs) * scale
            wem_width = clip["src_dur"] * scale
            audible_left = wem_left + clip["begin_trim"] * scale
            audible_right = wem_left + wem_width + clip["end_trim"] * scale
            clip_left = min(wem_left, audible_left)
            clip_right = max(wem_left + max(4.0, wem_width), audible_right)
            if clip_right < 0 or clip_left > width:
                continue
            shown_left = max(clip_left, -VIEW_MARGIN)
            shown_right = min(clip_right, width + VIEW_MARGIN)
            box = QRectF(shown_left, 6 + clip["sub"] * row_height, shown_right - shown_left, max(1.0, row_height - 4))
            heard = self._audibleSub == -1 or clip["sub"] == self._audibleSub
            painter.setOpacity(base_opacity * (1.0 if heard else UNHEARD_SUBTRACK_OPACITY))
            path = QPainterPath()
            path.addRoundedRect(box, 6, 6)
            painter.save()
            painter.setClipPath(path)
            painter.fillRect(box, theme_color(self._colors, "waveBox"))
            wave_top = box.top() + CLIP_BAR_HEIGHT
            wave_height = box.height() - CLIP_BAR_HEIGHT
            if wave_height >= 2:
                # A clip longer than its WEM plays it again from the start, so the waveform is drawn once a pass.
                first_pass = last_pass = 0
                if wem_width >= 1:
                    first_pass = math.floor((max(clip_left, 0) - wem_left) / wem_width)
                    last_pass = math.floor((min(clip_right, width) - wem_left) / wem_width)
                for wem_pass in range(first_pass, last_pass + 1):
                    pass_left = wem_left + wem_pass * wem_width
                    pass_box = box.intersected(QRectF(pass_left, box.top(), max(4.0, wem_width), box.height()))
                    if pass_box.width() < 1:
                        continue
                    passed_ms = wem_pass * clip["src_dur"]
                    pass_clip = dict(clip, begin_trim=clip["begin_trim"] - passed_ms, end_trim=clip["end_trim"] - passed_ms)
                    self.paint_wave(painter, pass_clip, pass_left, pass_box, wave_top, wave_height, width)
                    if pass_left - clip_left >= 1:
                        painter.fillRect(QRectF(pass_left, wave_top, 1, wave_height), theme_color(self._colors, "waveBorder"))
                if clip["fade_in"] > 0:
                    self.paint_fade(painter, audible_left, audible_left + clip["fade_in"] * scale, clip["curve_in"], True, wave_top, wave_height, width)
                if clip["fade_out"] > 0:
                    self.paint_fade(painter, audible_right - clip["fade_out"] * scale, audible_right, clip["curve_out"], False, wave_top, wave_height, width)
            if audible_left - clip_left >= 1:
                self.paint_trimmed(painter, clip_left, audible_left, audible_left, box, clip["begin_trim"], width)
            if clip_right - audible_right >= 1:
                self.paint_trimmed(painter, audible_right, clip_right, audible_right, box, -clip["end_trim"], width)
            painter.restore()
            painter.setPen(QPen(theme_color(self._colors, "waveBorder"), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)

    def paint_trimmed(self, painter, region_left: float, region_right: float, edge_x: float, box: QRectF, trimmed_ms: float, width: float):
        shown_left = max(region_left, -VIEW_MARGIN)
        shown_right = min(region_right, width + VIEW_MARGIN)
        if shown_right <= shown_left:
            return
        region = QRectF(shown_left, box.top(), shown_right - shown_left, box.height())
        painter.save()
        painter.setClipRect(region, Qt.ClipOperation.IntersectClip)
        painter.setPen(QPen(theme_color(self._colors, "text", 15), 3.5))
        # The stripes keep their place on the clip, so they scroll with it where the view cuts the region.
        x = region_left + math.floor((shown_left - region_left) / 10) * 10 - region.height()
        while x < region.right() + region.height():
            painter.drawLine(QPointF(x, region.bottom()), QPointF(x + region.height(), region.top()))
            x += 10
        painter.restore()
        if -VIEW_MARGIN <= edge_x <= width + VIEW_MARGIN:
            painter.setPen(QPen(theme_color(self._colors, "waveTrimmed"), 1, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(edge_x - 0.5, region.top()), QPointF(edge_x - 0.5, region.bottom()))
        if region_right - region_left < 80:
            return
        text = localized("trimmed %1", fmt_short(trimmed_ms))
        painter.setFont(self.label_font)
        label_left = region_left + 6
        label_width = painter.fontMetrics().horizontalAdvance(text) + 2
        if label_left + label_width < 0 or label_left > width:
            return
        painter.setPen(theme_color(self._colors, "textMuted"))
        painter.drawText(QRectF(label_left, region.top() + 3, label_width, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, text)

    def paint_wave(self, painter, clip: dict, clip_left: float, box: QRectF, wave_top: float, wave_height: float, width: float):
        x_start, x_end = max(0, math.floor(box.left())), min(math.ceil(width), math.ceil(box.right()))
        if x_end <= x_start:
            return
        channel_height = max(1, int(wave_height)) / 2
        audio = MEDIA.get_pcm(clip["src"])
        if audio is not None and wave_needs_samples(self._pixelsPerSecond):
            pixels_per_sample = self._pixelsPerSecond / audio.sample_rate
            if pixels_per_sample > 1:
                self.paint_trace(painter, clip, clip_left, audio, wave_top, channel_height, x_start, x_end)
            else:
                edges = (np.arange(x_start, x_end + 1) - clip_left) / pixels_per_sample
                levels = [sample_extremes(audio.frames[:, channel], edges) for channel in range(2)]
                self.paint_columns(painter, clip, clip_left, levels, wave_top, channel_height, x_start, x_end)
        else:
            peaks = MEDIA.get_peaks(clip["src"])
            edges = (np.arange(x_start, x_end + 1) - clip_left) * 1000 / self._pixelsPerSecond / PEAK_STEP_MS
            silence = (np.zeros(x_end - x_start), np.zeros(x_end - x_start))
            if peaks is None:
                levels = [silence, silence]
            else:
                levels = [column_extremes(peaks[channel][0], peaks[channel][1], edges) for channel in range(2)]
            self.paint_columns(painter, clip, clip_left, levels, wave_top, channel_height, x_start, x_end)
        painter.fillRect(QRectF(x_start, wave_top + channel_height - 0.5, x_end - x_start, 1), theme_color(self._colors, "shadow", 128))
        for channel in range(2):
            painter.fillRect(QRectF(x_start, wave_top + channel_height * channel + channel_height / 2, x_end - x_start, 1), theme_color(self._colors, "text", 13))

    def paint_columns(self, painter, clip: dict, clip_left: float, levels: list, wave_top: float, channel_height: float, x_start: int, x_end: int):
        columns = x_end - x_start
        image_height = round(channel_height * 2)
        column_ms = (np.arange(x_start, x_end) + 0.5 - clip_left) * 1000 / self._pixelsPerSecond
        audible = (column_ms >= clip["begin_trim"]) & (column_ms <= clip["src_dur"] + clip["end_trim"])
        accent, quiet_wave = theme_color(self._colors, "accent"), theme_color(self._colors, "waveQuiet")
        loud = np.array([accent.blue(), accent.green(), accent.red(), 255], dtype=np.uint8)
        quiet = np.array([quiet_wave.blue(), quiet_wave.green(), quiet_wave.red(), 255], dtype=np.uint8)
        pixels = np.zeros((image_height, columns, 4), dtype=np.uint8)
        rows = np.arange(image_height)[:, None]
        reach = max(0.0, channel_height / 2 - 3)
        for channel, (low, high) in enumerate(levels):
            middle = channel_height * channel + channel_height / 2
            top = middle - high * reach
            bottom = middle - low * reach
            center = (top + bottom) / 2
            half = np.maximum((bottom - top) / 2, 1.0)
            mask = (rows >= center - half) & (rows <= center + half)
            pixels[mask & audible[None, :]] = loud
            pixels[mask & ~audible[None, :]] = quiet
        image = QImage(pixels.data, columns, image_height, columns * 4, QImage.Format.Format_ARGB32)
        painter.drawImage(QPointF(x_start, wave_top), image)

    def paint_trace(self, painter, clip: dict, clip_left: float, audio, wave_top: float, channel_height: float, x_start: int, x_end: int):
        pixels_per_sample = self._pixelsPerSecond / audio.sample_rate
        first = max(0, math.floor((x_start - clip_left) / pixels_per_sample) - 1)
        last = min(len(audio.frames) - 1, math.ceil((x_end - clip_left) / pixels_per_sample) + 1)
        if last < first:
            return
        xs = clip_left + np.arange(first, last + 1) * pixels_per_sample
        reach = max(0.0, channel_height / 2 - 3)
        scale = self._pixelsPerSecond / 1000
        audible_left = clip_left + clip["begin_trim"] * scale
        audible_right = clip_left + (clip["src_dur"] + clip["end_trim"]) * scale
        spans = [("waveQuiet", -math.inf, audible_left), ("accent", audible_left, audible_right), ("waveQuiet", audible_right, math.inf)]
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for channel in range(2):
            middle = wave_top + channel_height * channel + channel_height / 2
            ys = middle - audio.frames[first:last + 1, channel] / 32768.0 * reach
            points = [QPointF(x, y) for x, y in zip(xs, ys)]
            for color_name, span_left, span_right in spans:
                left = max(span_left, x_start - VIEW_MARGIN)
                right = min(span_right, x_end + VIEW_MARGIN)
                if right <= left:
                    continue
                color = theme_color(self._colors, color_name)
                painter.save()
                painter.setClipRect(QRectF(left, wave_top, right - left, channel_height * 2), Qt.ClipOperation.IntersectClip)
                painter.setPen(QPen(color, 1.5))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolyline(QPolygonF(points))
                if pixels_per_sample >= SAMPLE_DOT_SPACING:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(color)
                    for point in points:
                        painter.drawEllipse(point, 2, 2)
                painter.restore()
        painter.restore()

    def paint_fade(self, painter, left: float, right: float, curve: int, rising: bool, wave_top: float, wave_height: float, width: float):
        if right - left < 1:
            return
        shown_left = max(left, -VIEW_MARGIN)
        shown_right = min(right, width + VIEW_MARGIN)
        if shown_right <= shown_left:
            return
        xs = np.linspace(shown_left, shown_right, max(2, int(shown_right - shown_left)) + 1)
        fractions = (xs - left) / (right - left)
        gains = curve_values(curve, fractions) if rising else 1 - curve_values(curve, fractions)
        points = [QPointF(x, wave_top + (1 - gain) * wave_height) for x, gain in zip(xs, gains)]
        shade = QPolygonF([QPointF(shown_left, wave_top)] + points + [QPointF(shown_right, wave_top)])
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
        # At this size Alatsi's kerning hides a decimal point under the 9 after it.
        self.font.setKerning(False)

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
                if x > -RULER_LABEL_WIDTH:
                    painter.fillRect(QRectF(x, 12 if labelled else 20, 1, height), text_color if labelled else tick_color)
                    if labelled:
                        painter.setPen(text_color)
                        painter.drawText(QPointF(x + 3, 13), str(index + 1))
                if self._beatMs / 1000 * self._pixelsPerSecond > 7:
                    for beat in range(1, self._beatsPerBar):
                        beat_x = round(self.x_of(ms + beat * self._beatMs))
                        if 0 <= beat_x <= width:
                            painter.fillRect(QRectF(beat_x, 24, 1, 6), theme_color(self._colors, "rulerBeat"))
                ms += bar
                index += 1
        else:
            steps = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 250, 500, 1000, 2000, 5000, 10000, 15000, 30000, 60000]
            major = next((step for step in steps if step / 1000 * self._pixelsPerSecond >= 70), 60000)
            minor = major / 5
            decimals = next(digits for digits in range(3) if abs(major * 10 ** digits - round(major * 10 ** digits)) < 1e-6)
            for tick in range(math.ceil(self._viewStartMs / minor), math.floor(end_ms / minor) + 1):
                ms = tick * minor
                x = round(self.x_of(ms)) + 0.5
                is_major = tick % 5 == 0
                painter.fillRect(QRectF(x, 12 if is_major else 22, 1, height), text_color if is_major else theme_color(self._colors, "rulerSubtick"))
                if not is_major:
                    continue
                if major < 1:
                    whole_ms, fraction = divmod(round(abs(ms) * 10 ** decimals), 10 ** decimals)
                    sign = "−" if ms < 0 else ""
                    text = f"{sign}{fmt_time(whole_ms)}{fraction:0{decimals}d}"
                else:
                    text = fmt_time(ms)
                if major < 1000:
                    text = text.replace("0:", "", 1) if text.lstrip("−").startswith("0:") else text
                elif text.endswith(".000"):
                    text = text[:-4]
                painter.setPen(text_color)
                painter.drawText(QPointF(x + 3, 13), text)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(theme_color(self._colors, "accent")))
        for marker_ms in (self._entryMs, self._exitMs):
            x = self.x_of(marker_ms)
            if -RULER_LABEL_WIDTH < x < width + RULER_LABEL_WIDTH:
                painter.drawPolygon(QPolygonF([QPointF(x - 5, height), QPointF(x + 5, height), QPointF(x, height - 6)]))


def register_timeline_types():
    # The HIRC Editor's QML imports these painted items as HircTimeline, so they are registered before any QML loads.
    qmlRegisterType(WaveformLane, "HircTimeline", 1, 0, "WaveformLane")
    qmlRegisterType(TimeRuler, "HircTimeline", 1, 0, "TimeRuler")
