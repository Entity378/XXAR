from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from src.system.localization import translatable


@dataclass(frozen=True)
class GameDefinition:
    id: str
    build_target: str
    display_name: str
    short_label: str
    data_dir_name: str
    install_dir_name: str
    game_audio_subpath: tuple[str, ...]
    persistent_audio_subpath: tuple[str, ...]
    main_audio_subpath: tuple[str, ...] = ()
    gamebanana_game_id: Optional[int] = None
    soundbank_pck_glob: str = "*.pck"
    streamed_pck_glob: str = "*.pck"
    streamed_pck_prefix: str = "Streamed"
    soundbank_pck_prefix: str = "SoundBank"
    soundbank_pck_filter_prefix: str = "SoundBank"
    streamed_pck_filter_prefix: str = "Streamed"
    music_pck_globs: tuple[str, ...] = ()
    language_folders: tuple[tuple[str, str], ...] = ()
    audio_root_friendly_name: str = translatable("Audio")
    subfolder_sort_priority: tuple[tuple[str, int], ...] = ()
    non_language_tabs: tuple[str, ...] = ("Full", "Common")
    check_streaming_pairing: bool = False
    check_persistent_language_folders: bool = False
    merge_wem_default: bool = True
    hide_useless_pck_default: bool = True
    loop_point_patching_supported: bool = False
    loop_point_modes: tuple[str, ...] = ("auto", "manual", "disabled")
    special_audio_dirs: tuple[str, ...] = ()
    protected_pcks: frozenset = frozenset({"Patch.pck", "Hotfix.pck"})
    titlescreen_pcks: tuple[str, ...] = ("Minimum.pck",)
    app_full_name: str = ""
    mod_file_ext: str = ""
    mod_file_ext_upper: str = ""
    assets_dir: str = ""
    logo_png: str = ""
    logo_256: str = ""

    def is_protected_pck(self, pck_key: str):
        # Tracker keys may be bare names, folder-qualified ("En/Patch.pck") or full paths: match by basename.
        return Path(pck_key).name in self.protected_pcks


_ALL_GAMES: tuple[GameDefinition, ...] = (
    GameDefinition(
        id="zzz",
        build_target="ZZAR",
        display_name="Zenless Zone Zero",
        short_label="ZZZ",
        data_dir_name="ZenlessZoneZero_Data",
        install_dir_name="ZenlessZoneZero Game",
        game_audio_subpath=("StreamingAssets", "Audio", "Windows"),
        persistent_audio_subpath=("Persistent", "Audio", "Windows"),
        main_audio_subpath=("Full",),
        gamebanana_game_id=19567,
        soundbank_pck_glob="SoundBank_SFX_*.pck",
        streamed_pck_glob="Streamed_SFX_*.pck",
        streamed_pck_prefix="Streamed_SFX_",
        soundbank_pck_prefix="SoundBank_SFX_",
        soundbank_pck_filter_prefix="SoundBank_",
        streamed_pck_filter_prefix="Streamed_",
        music_pck_globs=("Streamed_SFX_*.pck",),
        language_folders=(
            ("En", translatable("English")),
            ("Jp", translatable("Japanese")),
            ("japanese(jp)", translatable("Japanese")),
            ("Kr", translatable("Korean")),
            ("Cn", translatable("Chinese")),
        ),
        audio_root_friendly_name=translatable("SFX/Music"),
        subfolder_sort_priority=(),
        non_language_tabs=("Full", "Common"),
        check_streaming_pairing=True,
        check_persistent_language_folders=True,
        merge_wem_default=True,
        hide_useless_pck_default=True,
        loop_point_patching_supported=True,
        loop_point_modes=("auto", "manual", "disabled"),
        app_full_name="Zenless Zone Zero Audio Replacer",
        mod_file_ext=".zzar",
        mod_file_ext_upper="ZZAR",
        assets_dir="ZZAR",
        logo_png="ZZAR-Logo2.png",
        logo_256="ZZAR-Logo2-256.png",
    ),
    GameDefinition(
        id="genshin",
        build_target="GIAR",
        display_name="Genshin Impact",
        short_label="GI",
        data_dir_name="GenshinImpact_Data",
        install_dir_name="Genshin Impact game",
        game_audio_subpath=("StreamingAssets", "AudioAssets"),
        persistent_audio_subpath=("Persistent", "AudioAssets"),
        gamebanana_game_id=8552,
        soundbank_pck_glob="Bank*.pck",
        streamed_pck_glob="Streamed*.pck",
        streamed_pck_prefix="Streamed",
        soundbank_pck_prefix="Bank",
        soundbank_pck_filter_prefix="Bank",
        streamed_pck_filter_prefix="Streamed",
        music_pck_globs=("Music*.pck",),
        language_folders=(
            ("English(US)", translatable("English")),
            ("Japanese", translatable("Japanese")),
            ("Korean", translatable("Korean")),
            ("Chinese", translatable("Chinese")),
        ),
        audio_root_friendly_name=translatable("SFX/Music"),
        subfolder_sort_priority=(("BeyondUGC", 1), ("MusicGame", 2)),
        non_language_tabs=("Full", "Common"),
        merge_wem_default=False,
        hide_useless_pck_default=True,
        loop_point_patching_supported=True,
        loop_point_modes=("auto", "manual", "disabled"),
        special_audio_dirs=("BeyondUGC", "MusicGame"),
        app_full_name="Genshin Impact Audio Replacer",
        mod_file_ext=".giar",
        mod_file_ext_upper="GIAR",
        assets_dir="GIAR",
        logo_png="GIAR-Logo2.png",
        logo_256="GIAR-Logo2-256.png",
    ),
    GameDefinition(
        id="hsr",
        build_target="SRAR",
        display_name="Honkai Star Rail",
        short_label="HSR",
        data_dir_name="StarRail_Data",
        install_dir_name="Star Rail Games",
        game_audio_subpath=("StreamingAssets", "Audio", "AudioPackage", "Windows"),
        persistent_audio_subpath=("Persistent", "Audio", "AudioPackage", "Windows"),
        gamebanana_game_id=18366,
        soundbank_pck_glob="Banks*.pck",
        streamed_pck_glob="Streamed*.pck",
        streamed_pck_prefix="Streamed",
        soundbank_pck_prefix="Banks",
        soundbank_pck_filter_prefix="Banks",
        streamed_pck_filter_prefix="Streamed",
        music_pck_globs=("Music*.pck",),
        language_folders=(
            ("English", translatable("English")),
            ("Japanese", translatable("Japanese")),
            ("Korean", translatable("Korean")),
            ("Chinese(PRC)", translatable("Chinese")),
            ("SFX", "SFX"),
        ),
        audio_root_friendly_name=translatable("SFX/Music"),
        subfolder_sort_priority=(("SFX", 0),),
        non_language_tabs=("Full", "Common", "SFX"),
        merge_wem_default=False,
        hide_useless_pck_default=False,
        loop_point_patching_supported=True,
        loop_point_modes=("auto", "manual", "disabled"),
        app_full_name="Honkai Star Rail Audio Replacer",
        mod_file_ext=".srar",
        mod_file_ext_upper="SRAR",
        assets_dir="SRAR",
        logo_png="SRAR-Logo2.png",
        logo_256="SRAR-Logo2-256.png",
    ),
)

DEFAULT_GAME_ID = "zzz"

_GAME_BY_ID = {game.id: game for game in _ALL_GAMES}
_DATA_DIR_TO_GAME = {game.data_dir_name: game for game in _ALL_GAMES}
_GAME_MODE_ALIASES = {
    "zzz": "zzz",
    "zzar": "zzz",
    "genshin": "genshin",
    "gi": "genshin",
    "giar": "genshin",
    "hsr": "hsr",
    "srar": "hsr",
}


def get_data_dir_to_game_id_map() -> dict[str, str]:
    return {name: game.id for name, game in _DATA_DIR_TO_GAME.items()}


def get_supported_games() -> tuple[GameDefinition, ...]:
    return _ALL_GAMES


def get_supported_game_ids() -> tuple[str, ...]:
    return tuple(game.id for game in _ALL_GAMES)


def normalize_game_mode(game_mode, default: str = DEFAULT_GAME_ID) -> str:
    key = str(game_mode or "").strip().lower()
    canonical = _GAME_MODE_ALIASES.get(key, key)
    return normalize_game_id(canonical, default=default)


def normalize_game_id(game_id, default: str = DEFAULT_GAME_ID) -> str:
    candidate = str(game_id or "").strip().lower()
    return candidate if candidate in _GAME_BY_ID else default


def get_game(game_id, default: str = DEFAULT_GAME_ID) -> GameDefinition:
    return _GAME_BY_ID[normalize_game_id(game_id, default=default)]


def get_gamebanana_game_id(game_id, default=None):
    game = get_game(game_id)
    return game.gamebanana_game_id if game.gamebanana_game_id is not None else default


def get_game_language_folders(game_id) -> dict[str, str]:
    return dict(get_game(game_id).language_folders)


def get_game_subfolder_sort_priority(game_id) -> dict[str, int]:
    return dict(get_game(game_id).subfolder_sort_priority)


def get_audio_settings_keys(game_id) -> tuple[str, str]:
    normalized = normalize_game_id(game_id)
    return (f"{normalized}_game_audio_dir", f"{normalized}_persistent_audio_dir")


def build_audio_paths(game_id, game_data_path) -> tuple[Path, Path]:
    game = get_game(game_id)
    root = Path(game_data_path)
    return (
        root.joinpath(*game.game_audio_subpath),
        root.joinpath(*game.persistent_audio_subpath),
    )


def normalize_game_data_dir(path) -> Path:
    candidate = Path(path)
    if candidate.name in _DATA_DIR_TO_GAME:
        return candidate

    # The game folder holds the data folder, and a HoYoPlay folder, like the one Steam's copy of the game ships, holds the game folder in games/.
    for game in _ALL_GAMES:
        for nested in (candidate / game.data_dir_name, candidate / "games" / game.install_dir_name / game.data_dir_name):
            if nested.exists():
                return nested

    return candidate


def is_valid_game_data_dir(path) -> bool:
    candidate = Path(path)
    if not candidate.exists():
        return False
    if candidate.name not in _DATA_DIR_TO_GAME:
        return False
    return (candidate / "StreamingAssets").exists()


def detect_game_id_from_path(path, default: Optional[str] = DEFAULT_GAME_ID):
    if not path:
        return default

    candidate = Path(path)
    if candidate.name in _DATA_DIR_TO_GAME:
        return _DATA_DIR_TO_GAME[candidate.name].id

    path_parts = set(candidate.parts)
    for game in _ALL_GAMES:
        if game.data_dir_name in path_parts:
            return game.id

    return default


def extract_game_data_dir_from_audio_path(audio_dir) -> str:
    if not audio_dir:
        return ""

    audio_path = Path(audio_dir)
    for parent in [audio_path, *audio_path.parents]:
        if parent.name in _DATA_DIR_TO_GAME:
            return str(parent)
    return str(audio_path)


def refresh_stored_audio_dirs(settings) -> bool:
    # Re-derives every stored audio folder pair from its game data folder, so a release that moves an audio root re-points them.
    # Returns whether settings changed.
    key_pairs = [get_audio_settings_keys(game.id) for game in _ALL_GAMES]
    key_pairs.append(("game_audio_dir", "persistent_audio_dir"))
    changed = False
    for audio_key, persistent_key in key_pairs:
        stored_audio_dir = settings.get(audio_key)
        if not stored_audio_dir:
            continue
        data_dir = Path(extract_game_data_dir_from_audio_path(stored_audio_dir))
        game = _DATA_DIR_TO_GAME.get(data_dir.name)
        if game is None:
            continue
        audio_dir, persistent_dir = (str(path) for path in build_audio_paths(game.id, data_dir))
        if stored_audio_dir == audio_dir and settings.get(persistent_key) == persistent_dir:
            continue
        settings[audio_key] = audio_dir
        settings[persistent_key] = persistent_dir
        changed = True
    return changed
