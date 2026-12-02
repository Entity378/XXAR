import json
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtGui import QColor

import src.games.app_config as app_config
from src.games.game_registry import normalize_game_id
from src.settings.config_manager import get_config_dir
from src.system.logger import get_logger

logger = get_logger(__name__)

ASSETS_DIR = Path(__file__).resolve().parent / "qml" / "assets"
SHARED_FOLDER = "shared"
THEMES_FOLDER = "themes"
THEME_FILE = "theme.json"
CUSTOM_THEME_SETTING = "custom_theme"
LOGO_FILE = "logo-256.png"


DEFAULT_PALETTE = {
    "window": "#131416",
    "frame": "#3c3d3f",
    "page": "#252525",
    "panel": "#333333",
    "field": "#1a1a1a",
    "inset": "#2a2a2a",
    "card": "#666666",
    "thumbnail": "#444444",
    # Only a light theme reads it. Also, the hover on field, which has to be lighter than this lightest background.
    "fieldHover": "#ffffff",
    "text": "#ffffff",
    "textBody": "#cccccc",
    "textLabel": "#aaaaaa",
    "textDescription": "#888888",
    "textSecondary": "#666666",
    "textPlaceholder": "#555555",
    "textOnAccent": "#000000",
    "textOnCard": "#000000",
    "border": "#3c3d3f",
    "borderStrong": "#555555",
    "borderSubtle": "#2b2d31",
    "button": "#555555",
    "buttonHover": "#666666",
    "buttonPressed": "#444444",
    "buttonDisabled": "#3c3d3f",
    "accentDisabled": "#808080",
    "selection": "#3c3d3f",
    # Each game sets its own accents.
    "accent": "#d8fa00",
    "accentLight": "#e8ff33",
    "accentDark": "#a8c800",
    "danger": "#e91a1a",
    "warning": "#ffd166",
    "notice": "#ffaa00",
    "success": "#a2ff22",
    "link": "#4a9eff",
    "shadow": "#000000",
    "editorPanel": "#1c1d20",
    "editorButton": "#23252a",
    "editorText": "#8d8e93",
}

GAME_THEMES = {
    "zzz": {"accent": "#d8fa00", "accentLight": "#e8ff33", "accentDark": "#a8c800"},
    "genshin": {"accent": "#34c27a", "accentLight": "#6fe3a5", "accentDark": "#238a58"},
    "hsr": {"accent": "#3f9ec3", "accentLight": "#62b8d8", "accentDark": "#2d7a99"},
}


@dataclass(frozen=True)
class MixedColor:
    first: str
    second: str
    amount: float


# Each color of Theme.qml as the palette color it takes or a mix of two, and a pair as its source on a dark palette, then on a light one.
# A palette is light when its window is brighter than its text, and there the hovers go toward field instead of the dark text.
ROLE_COLORS = {
    "window": "window",
    "windowHover": (MixedColor("window", "text", 0.03), MixedColor("window", "field", 0.3)),
    "browserRowHover": (MixedColor("window", "text", 0.065), MixedColor("window", "field", 0.6)),
    "frame": "frame",
    "page": "page",
    "panel": "panel",
    "panelHover": (MixedColor("panel", "text", 0.025), MixedColor("panel", "field", 0.3)),
    "panelPressed": MixedColor("panel", "shadow", 0.17),
    "field": "field",
    "inset": "inset",
    "fieldHover": ("inset", "fieldHover"),
    "optionSelected": "selection",
    "card": "card",
    "cardHover": (MixedColor("card", "text", 0.05), MixedColor("card", "field", 0.2)),
    "cardPressed": MixedColor("card", "shadow", 0.1),
    "thumbnail": "thumbnail",
    "chooserRow": "inset",
    "chooserRowHover": "selection",
    "navPill": MixedColor("button", "buttonHover", 0.33),
    "tooltip": ("borderSubtle", "field"),
    "shadow": "shadow",
    "editorPanel": "editorPanel",
    "editorButton": ("editorButton", MixedColor("editorPanel", "field", 0.6)),
    "divider": "borderSubtle",
    "editorBorder": MixedColor("borderSubtle", "border", 0.9),
    "lane": MixedColor("window", "shadow", 0.19),
    "editorButtonHover": MixedColor("editorButton", "text", 0.06),
    "editorRowHover": MixedColor("editorPanel", "editorButton", 0.44),
    "timelineZero": MixedColor("editorText", "textLabel", 0.46),
    "flagCustom": MixedColor("editorButton", "editorText", 0.23),
    "marker": "text",
    "waveBox": MixedColor("window", "editorPanel", 0.55),
    "waveBorder": "borderSubtle",
    "waveQuiet": MixedColor("editorButton", "editorText", 0.38),
    "waveTrimmed": MixedColor("editorText", "editorButton", 0.16),
    "rulerText": MixedColor("textBody", "editorText", 0.06),
    "rulerTick": MixedColor("editorButton", "editorText", 0.37),
    "rulerSubtick": MixedColor("editorButton", "editorText", 0.32),
    "rulerBeat": MixedColor("editorButton", "editorText", 0.16),
    "border": "border",
    "borderStrong": "borderStrong",
    "checkboxBorder": "textDescription",
    "button": "button",
    "buttonHover": "buttonHover",
    "buttonPressed": "buttonPressed",
    "buttonDisabled": "buttonDisabled",
    "buttonBusy": "accentDisabled",
    "secondaryButton": "buttonDisabled",
    "controlOff": "button",
    "switchKnob": ("text", "field"),
    "stepInactive": "border",
    "scrollHandle": "button",
    "track": "inset",
    "modEnabled": "success",
    "modEnabledPressed": MixedColor("success", "shadow", 0.19),
    "modDisabledHover": (MixedColor("accentDisabled", "text", 0.2), MixedColor("accentDisabled", "field", 0.2)),
    "modDisabledPressed": MixedColor("accentDisabled", "shadow", 0.2),
    "debugButton": "danger",
    "debugButtonHover": (MixedColor("danger", "text", 0.2), MixedColor("danger", "field", 0.2)),
    "debugButtonPressed": MixedColor("danger", "shadow", 0.2),
    "badge": "danger",
    "accent": "accent",
    "accentLight": "accentLight",
    "accentDark": "accentDark",
    "danger": "danger",
    "warning": "warning",
    "accentDisabled": "accentDisabled",
    "accentDisabledHover": (MixedColor("accentDisabled", "text", 0.1), MixedColor("accentDisabled", "field", 0.1)),
    "accentDisabledPressed": MixedColor("accentDisabled", "shadow", 0.1),
    "notice": "notice",
    "noticeText": MixedColor("notice", "textLabel", 0.6),
    "noticeBox": MixedColor("page", "notice", 0.07),
    "warningBox": MixedColor("field", "notice", 0.12),
    "error": MixedColor("danger", "text", 0.31),
    "errorText": MixedColor("danger", "textBody", 0.65),
    "errorBox": MixedColor("field", "danger", 0.08),
    "scoreHigh": MixedColor("success", "shadow", 0.56),
    "scoreMedium": MixedColor("notice", "danger", 0.3),
    "scoreLow": MixedColor("notice", "danger", 0.57),
    "scorePoor": MixedColor("danger", "shadow", 0.21),
    "text": "text",
    "textBody": "textBody",
    "textLabel": "textLabel",
    "textNote": MixedColor("textDescription", "textLabel", 0.5),
    "textDescription": "textDescription",
    "textMuted": "editorText",
    "textSecondary": "textSecondary",
    "textFaint": MixedColor("editorButton", "editorText", 0.55),
    "textPlaceholder": "textPlaceholder",
    "textHint": MixedColor("textBody", "text", 0.25),
    "textPill": MixedColor("textBody", "text", 0.33),
    "link": "link",
    "textAccent": ("accentLight", "accentDark"),
    "textOnAccent": "textOnAccent",
    "textOnColor": ("text", "field"),
    "textOnCardMuted": MixedColor("textOnCard", "card", 0.29),
    "textOnCard": "textOnCard",
    "textButtonDisabled": "inset",
    "chatPanelTop": (MixedColor("window", "shadow", 1.0), "window"),
    "chatPanelBottom": (MixedColor("field", "page", 0.41), "panel"),
    "bubble": ("text", "field"),
    "bubbleText": (MixedColor("textSecondary", "shadow", 0.24), "text"),
}


@dataclass(frozen=True)
class CustomTheme:
    id: str
    folder: Path
    palette: dict
    roles: dict


custom_theme = None


def set_custom_theme(theme_id: str) -> bool:
    # An empty id turns the custom theme off, and an id no custom theme has changes nothing, like one whose folder was removed.
    global custom_theme
    if not theme_id:
        custom_theme = None
        return True
    theme = load_custom_theme(theme_id)
    if theme is None:
        return False
    custom_theme = theme
    return True


def custom_theme_folders() -> dict:
    # A custom theme is a folder holding a theme.json, among the app's or the user's, which win on the same id.
    folders = {}
    for themes_dir in (ASSETS_DIR / THEMES_FOLDER, get_config_dir() / THEMES_FOLDER):
        for theme_file in sorted(themes_dir.glob(f"*/{THEME_FILE}")):
            folders[theme_file.parent.name.lower()] = theme_file.parent
    return folders


def load_custom_theme(theme_id: str):
    folder = custom_theme_folders().get(theme_id.lower())
    if folder is None:
        return None
    theme_file = folder / THEME_FILE
    try:
        content = json.loads(theme_file.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        logger.warning(f"[Theme] Could not read {theme_file}: {e}")
        return None
    if not isinstance(content, dict) or not all(isinstance(content.get(section, {}), dict) for section in ("palette", "roles")):
        logger.warning(f"[Theme] {theme_file} is not an object whose palette and roles are objects")
        return None
    palette = known_colors(theme_file, content.get("palette", {}), DEFAULT_PALETTE)
    roles = known_colors(theme_file, content.get("roles", {}), ROLE_COLORS)
    return CustomTheme(theme_id.lower(), folder, palette, roles)


def known_colors(theme_file: Path, colors: dict, names) -> dict:
    # A color the app has no such name for, or that Qt cannot read, is left out of the theme.
    known = {name: color for name, color in colors.items() if name in names and isinstance(color, str) and QColor.isValidColorName(color)}
    if len(known) < len(colors):
        logger.warning(f"[Theme] {theme_file} leaves out {', '.join(sorted(set(colors) - set(known)))}")
    return known


def theme_colors(game_id) -> dict:
    palette = {**DEFAULT_PALETTE, **GAME_THEMES[normalize_game_id(game_id)]}
    if custom_theme:
        palette.update(custom_theme.palette)
    light = is_light_palette(palette)
    colors = {}
    for role, source in ROLE_COLORS.items():
        if isinstance(source, tuple):
            source = source[1] if light else source[0]
        colors[role] = palette_color(palette, source)
    if custom_theme:
        colors.update(custom_theme.roles)
    return colors


def palette_color(palette: dict, source) -> str:
    if isinstance(source, MixedColor):
        return mixed_color(palette[source.first], palette[source.second], source.amount)
    return palette[source]


def is_light_palette(palette: dict) -> bool:
    return brightness(palette["window"]) > brightness(palette["text"])


def brightness(color: str) -> float:
    _, red, green, blue = color_channels(color)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def color_channels(color: str) -> tuple:
    qt_color = QColor(color)
    return qt_color.alpha(), qt_color.red(), qt_color.green(), qt_color.blue()


def mixed_color(first: str, second: str, amount: float) -> str:
    # The two colors mixed channel by channel with the first one's alpha, so a translucent shadow still darkens like black.
    first_channels, second_channels = color_channels(first), color_channels(second)
    red, green, blue = (round(start + (end - start) * amount) for start, end in zip(first_channels[1:], second_channels[1:]))
    if first_channels[0] == 255:
        return f"#{red:02x}{green:02x}{blue:02x}"
    return f"#{first_channels[0]:02x}{red:02x}{green:02x}{blue:02x}"


def theme_assets(game_id) -> dict:
    folders = [ASSETS_DIR / SHARED_FOLDER, ASSETS_DIR / THEMES_FOLDER / normalize_game_id(game_id)]
    if custom_theme:
        folders.append(custom_theme.folder)
    assets = {}
    for folder in folders:
        for path in sorted(folder.glob("*")):
            if path.is_file() and path.name != THEME_FILE:
                # The app's files load relative to the QML files, and a user's theme's from where they are.
                assets[path.name] = f"../assets/{path.relative_to(ASSETS_DIR).as_posix()}" if path.is_relative_to(ASSETS_DIR) else path.absolute().as_uri()
    return assets


def asset_path(file_name: str) -> str:
    return theme_assets(app_config.GAME_ID).get(file_name, f"../assets/{SHARED_FOLDER}/{file_name}")


def game_asset_path(game_id, file_name: str) -> str:
    return f"../assets/{THEMES_FOLDER}/{normalize_game_id(game_id)}/{file_name}"
