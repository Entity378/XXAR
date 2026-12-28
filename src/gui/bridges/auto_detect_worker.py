import os
from pathlib import Path

from PyQt6.QtCore import pyqtSignal

from src.games.steam_libraries import steam_game_data_dirs
from src.gui.bridges.base_worker import BaseWorker
from src.system.logger import get_logger
from src.system.subprocess_utils import IS_WINDOWS

logger = get_logger(__name__)


class AutoDetectWorker(BaseWorker):
    found = pyqtSignal(str)
    notFound = pyqtSignal()

    def __init__(self, install_dir_name, data_dir_name):
        super().__init__()
        self._install_dir = install_dir_name
        self._data_dir = data_dir_name

    def work(self):
        # Any failure resolves to notFound so the UI's isAutoDetecting flag is always cleared.
        try:
            self._run_detect()
        except Exception:
            logger.exception("Auto-detect failed")
            self.notFound.emit()

    def _run_detect(self):
        install_dir = self._install_dir
        data_dir = self._data_dir
        install_subdirs = [
            f"Program Files/HoYoPlay/games/{install_dir}",
            f"Program Files (x86)/HoYoPlay/games/{install_dir}",
        ]
        home_subdir = f"Games/{install_dir}"

        if IS_WINDOWS:
            search_paths = (
                [Path(f"{drive}:/{subdir}") for drive in "CDEFGH" for subdir in install_subdirs]
                + [Path.home() / home_subdir]
            )

            for base_path in search_paths:
                game_data_dir = base_path / data_dir
                # Unlike Path.exists, isdir takes a drive locked by BitLocker as one without the game.
                if os.path.isdir(game_data_dir / "StreamingAssets"):
                    self.found.emit(str(game_data_dir))
                    return
        else:
            # Iterate every known Wine prefix (manual, Steam Proton, Lutris, Bottles, Heroic).
            # `find /` is slow and can't see the host FS from a Flatpak sandbox.
            logger.info(f"Scanning Wine prefixes for {data_dir}...")

            home = Path.home()
            drive_c_candidates: list[Path] = []

            for wine_root in (home / ".wine", Path(os.environ.get("WINEPREFIX") or "/dev/null")):
                drive_c = wine_root / "drive_c"
                if drive_c.is_dir():
                    drive_c_candidates.append(drive_c)

            steam_compatdata_roots = [
                home / ".steam" / "steam" / "steamapps" / "compatdata",
                home / ".local" / "share" / "Steam" / "steamapps" / "compatdata",
                home / ".var" / "app" / "com.valvesoftware.Steam"
                     / ".local" / "share" / "Steam" / "steamapps" / "compatdata",
            ]
            for compatdata in steam_compatdata_roots:
                if compatdata.is_dir():
                    for app_dir in compatdata.iterdir():
                        drive_c = app_dir / "pfx" / "drive_c"
                        if drive_c.is_dir():
                            drive_c_candidates.append(drive_c)

            # Lutris: each game has its own prefix at ~/Games/<name>/drive_c.
            lutris_games = home / "Games"
            if lutris_games.is_dir():
                for game_dir in lutris_games.iterdir():
                    drive_c = game_dir / "drive_c"
                    if drive_c.is_dir():
                        drive_c_candidates.append(drive_c)

            bottles_roots = [
                home / ".local" / "share" / "bottles" / "bottles",
                home / ".var" / "app" / "com.usebottles.bottles"
                     / "data" / "bottles" / "bottles",
            ]
            for bottles_root in bottles_roots:
                if bottles_root.is_dir():
                    for bottle in bottles_root.iterdir():
                        drive_c = bottle / "drive_c"
                        if drive_c.is_dir():
                            drive_c_candidates.append(drive_c)

            heroic_prefix_roots = [
                home / "Games" / "Heroic" / "Prefixes",
                home / ".var" / "app" / "com.heroicgameslauncher.hgl"
                     / "config" / "heroic" / "tools" / "wine",
            ]
            for heroic_root in heroic_prefix_roots:
                if heroic_root.is_dir():
                    for drive_c in heroic_root.rglob("drive_c"):
                        if drive_c.is_dir():
                            drive_c_candidates.append(drive_c)

            for drive_c in drive_c_candidates:
                for subdir in install_subdirs:
                    game_data_dir = drive_c / subdir / data_dir
                    if game_data_dir.exists() and (game_data_dir / "StreamingAssets").exists():
                        logger.info(f"Found game install at: {game_data_dir}")
                        self.found.emit(str(game_data_dir))
                        return

            logger.info(
                f"No game install found in {len(drive_c_candidates)} Wine prefixes"
            )

        for game_data_dir in steam_game_data_dirs(install_dir, data_dir):
            logger.info(f"Found the Steam install at: {game_data_dir}")
            self.found.emit(str(game_data_dir))
            return

        self.notFound.emit()
