# Steam's copy of a HoYoverse game ships its own HoYoPlay, which installs the game under games/ of the game's Steam folder.

import shlex
import sys
from pathlib import Path


def steam_folders() -> list[Path]:
    if sys.platform != "win32":
        home = Path.home()
        return [home / ".steam/steam", home / ".local/share/Steam", home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"]
    import winreg
    folders = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as steam_key:
            folders.append(Path(winreg.QueryValueEx(steam_key, "SteamPath")[0]))
    except OSError:
        pass
    return folders + [Path("C:/Program Files (x86)/Steam")]


def steam_libraries() -> list[Path]:
    libraries = []
    for steam_folder in steam_folders():
        candidates = [steam_folder]
        listing = steam_folder / "steamapps" / "libraryfolders.vdf"
        if listing.is_file():
            # Each line of the listing is a quoted key and value with its backslashes doubled, which shlex reads as a shell would.
            for line in listing.read_text(encoding="utf-8", errors="replace").splitlines():
                words = shlex.split(line)
                if len(words) == 2 and words[0] == "path":
                    candidates.append(Path(words[1]))
        for library in candidates:
            if library not in libraries and (library / "steamapps").is_dir():
                libraries.append(library)
    return libraries


def steam_game_data_dirs(install_dir_name, data_dir_name) -> list[Path]:
    found = []
    for library in steam_libraries():
        common = library / "steamapps" / "common"
        if not common.is_dir():
            continue
        for steam_game_folder in sorted(common.iterdir()):
            data_dir = steam_game_folder / "games" / install_dir_name / data_dir_name
            if (data_dir / "StreamingAssets").is_dir():
                found.append(data_dir)
    return found
