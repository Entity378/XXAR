from src.games.game_registry import DEFAULT_GAME_ID, get_game

APP_NAME = "XXAR"
APP_VERSION = "1.2.4"
CONFIG_DIR_NAME = "XXAR"

FLATPAK_ENV_VAR = "XXAR_FLATPAK"
FLATPAK_BUILD_ENV_VAR = "XXAR_FLATPAK_BUILD"

DEBUG = False

# The active game, which switch_active_game changes at runtime.

_active_game = get_game(DEFAULT_GAME_ID)

GAME_ID = _active_game.id
GAME_NAME = _active_game.display_name
GAME_SHORT = _active_game.short_label
GAME_DATA_FOLDER = _active_game.data_dir_name
GAMEBANANA_GAME_ID = _active_game.gamebanana_game_id

# Game-specific branding, which follows the active game.
APP_FULL_NAME = _active_game.app_full_name
APP_SHORT_NAME = _active_game.app_short_name
MOD_FILE_EXT = _active_game.mod_file_ext


def switch_active_game(game_id: str):
    global _active_game, GAME_ID, GAME_NAME, GAME_SHORT, GAME_DATA_FOLDER, GAMEBANANA_GAME_ID
    global APP_FULL_NAME, APP_SHORT_NAME, MOD_FILE_EXT

    game = get_game(game_id)
    _active_game = game

    GAME_ID = game.id
    GAME_NAME = game.display_name
    GAME_SHORT = game.short_label
    GAME_DATA_FOLDER = game.data_dir_name
    GAMEBANANA_GAME_ID = game.gamebanana_game_id

    APP_FULL_NAME = game.app_full_name
    APP_SHORT_NAME = game.app_short_name
    MOD_FILE_EXT = game.mod_file_ext
