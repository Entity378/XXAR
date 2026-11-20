from src.games.base_browser_handler import BaseBrowserHandler
from src.games.game_registry import get_game


class GIARBrowserHandler(BaseBrowserHandler):
    game_id = "genshin"

    def include_pck_file(
        self,
        pck_file,
        current_language_folder,
        merge_wem_enabled,
        hide_useless_pck_enabled,
    ):
        if pck_file.name in self.game.protected_pcks:
            return False
        return True

    @classmethod
    def is_loop_entry_applicable(cls, pck_filename, repl_info):
        name = str(pck_filename or "").lower()
        titlescreen = {
            n.lower() for n in get_game("genshin").titlescreen_pcks
        }
        if not name.startswith("music") and name not in titlescreen:
            return False
        file_type = str((repl_info or {}).get("file_type", "")).lower()
        return file_type in ("wem", "bnk")
