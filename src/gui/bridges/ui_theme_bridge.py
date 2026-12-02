import json

from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot

from src.games.game_registry import DEFAULT_GAME_ID, normalize_game_id
from src.gui import themes
from src.settings.config_manager import get_settings_file, load_settings
from src.system.logger import get_logger

logger = get_logger(__name__)


class UIThemeBridge(QObject):
    themeChanged = pyqtSignal()

    def __init__(self, game_id=DEFAULT_GAME_ID, parent=None):
        super().__init__(parent)
        self._game_id = ""
        self._custom_theme_id = ""
        self._colors = {}
        self._assets = {}
        self.set_theme_for_game(game_id)

    @pyqtProperty(str, notify=themeChanged)
    def gameId(self):
        return self._game_id

    @pyqtProperty(str, notify=themeChanged)
    def customTheme(self):
        return self._custom_theme_id

    @pyqtProperty("QVariant", notify=themeChanged)
    def colors(self):
        return self._colors

    @pyqtProperty("QVariant", notify=themeChanged)
    def assets(self):
        return self._assets

    @pyqtSlot(str)
    def setThemeForGame(self, game_id):
        self.set_theme_for_game(game_id)

    @pyqtSlot(str, result=bool)
    def setCustomTheme(self, theme_id):
        if not themes.set_custom_theme(theme_id):
            logger.warning(f"[Theme] No custom theme {theme_id!r} could be read")
            return False
        settings = load_settings()
        if themes.custom_theme:
            settings[themes.CUSTOM_THEME_SETTING] = themes.custom_theme.id
        else:
            settings.pop(themes.CUSTOM_THEME_SETTING, None)
        try:
            settings_file = get_settings_file()
            settings_file.parent.mkdir(parents=True, exist_ok=True)
            with open(settings_file, "w") as f:
                json.dump(settings, f, indent=2)
        except OSError as e:
            logger.error(f"[Theme] Could not save the custom theme: {e}")
        self.set_theme_for_game(self._game_id)
        return True

    def set_theme_for_game(self, game_id):
        normalized = normalize_game_id(game_id)
        custom_theme_id = themes.custom_theme.id if themes.custom_theme else ""
        new_state = (normalized, custom_theme_id, themes.theme_colors(normalized), themes.theme_assets(normalized))
        if new_state == (self._game_id, self._custom_theme_id, self._colors, self._assets):
            return False
        self._game_id, self._custom_theme_id, self._colors, self._assets = new_state
        self.themeChanged.emit()
        return True
