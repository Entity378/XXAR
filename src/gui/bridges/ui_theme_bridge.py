from PyQt6.QtCore import QObject, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QGuiApplication, QPalette

from src.games.game_registry import DEFAULT_GAME_ID
from src.gui import themes
from src.settings.config_manager import load_settings, save_settings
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
            logger.warning(f"No custom theme {theme_id!r} could be read")
            return False
        settings = load_settings()
        if themes.custom_theme:
            settings[themes.CUSTOM_THEME_SETTING] = themes.custom_theme.id
        else:
            settings.pop(themes.CUSTOM_THEME_SETTING, None)
        try:
            save_settings(settings)
        except OSError as e:
            logger.error(f"Could not save the custom theme: {e}")
        self.set_theme_for_game(self._game_id)
        return True

    def set_theme_for_game(self, game_id):
        custom_theme_id = themes.custom_theme.id if themes.custom_theme else ""
        new_state = (game_id, custom_theme_id, themes.theme_colors(game_id), themes.theme_assets(game_id))
        if new_state == (self._game_id, self._custom_theme_id, self._colors, self._assets):
            return False
        self._game_id, self._custom_theme_id, self._colors, self._assets = new_state
        # Markdown and rich text take their links' color from the app palette, since they ignore an item's link color.
        link_color = QColor(self._colors["textAccent"])
        palette = QGuiApplication.palette()
        palette.setColor(QPalette.ColorRole.Link, link_color)
        QGuiApplication.setPalette(palette)
        self.themeChanged.emit()
        return True
