from src.games.game_registry import DEFAULT_GAME_ID, get_game

APP_NAME = "XXAR"
APP_VERSION = "1.1.6"
CONFIG_DIR_NAME = "XXAR"

FLATPAK_ENV_VAR = "XXAR_FLATPAK"
FLATPAK_BUILD_ENV_VAR = "XXAR_FLATPAK_BUILD"

DEBUG = False

# active game (mutable at runtime, updated by switch_active_game)

_active_game = get_game(DEFAULT_GAME_ID)

GAME_ID = _active_game.id
GAME_NAME = _active_game.display_name
GAME_SHORT = _active_game.short_label
GAME_DATA_FOLDER = _active_game.data_dir_name
GAMEBANANA_GAME_ID = _active_game.gamebanana_game_id

LOOP_POINT_MODES = _active_game.loop_point_modes

# game-specific branding (updates with active game)
APP_FULL_NAME = _active_game.app_full_name
MOD_FILE_EXT = _active_game.mod_file_ext
MOD_FILE_EXT_UPPER = _active_game.mod_file_ext_upper

DATA_SUBDIR = _active_game.build_target


def switch_active_game(game_id: str):
    import src.games.app_config as _self

    game = get_game(game_id)
    _self._active_game = game

    _self.GAME_ID = game.id
    _self.GAME_NAME = game.display_name
    _self.GAME_SHORT = game.short_label
    _self.GAME_DATA_FOLDER = game.data_dir_name
    _self.GAMEBANANA_GAME_ID = game.gamebanana_game_id
    _self.LOOP_POINT_MODES = game.loop_point_modes

    _self.APP_FULL_NAME = game.app_full_name
    _self.MOD_FILE_EXT = game.mod_file_ext
    _self.MOD_FILE_EXT_UPPER = game.mod_file_ext_upper
    _self.DATA_SUBDIR = game.build_target
