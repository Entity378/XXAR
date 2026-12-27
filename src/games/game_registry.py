import os
from dataclasses import dataclass
from pathlib import Path

from src.system.localization import translatable


@dataclass(frozen=True)
class GameDefinition:
    id: str
    display_name: str
    short_label: str
    data_dir_name: str
    install_dir_name: str
    game_audio_subpath: tuple[str, ...]
    persistent_audio_subpath: tuple[str, ...]
    main_audio_subpath: tuple[str, ...] = ()
    gamebanana_game_id: int | None = None
    soundbank_pck_glob: str = "*.pck"
    streamed_pck_glob: str = "*.pck"
    streamed_pck_prefix: str = "Streamed"
    soundbank_pck_prefix: str = "SoundBank"
    soundbank_pck_filter_prefix: str = "SoundBank"
    streamed_pck_filter_prefix: str = "Streamed"
    music_pck_globs: tuple[str, ...] = ()
    language_folders: tuple[tuple[str, str], ...] = ()
    subfolder_sort_priority: tuple[tuple[str, int], ...] = ()
    non_language_tabs: tuple[str, ...] = ("Full",)
    check_streaming_pairing: bool = False
    merge_wem_default: bool = True
    hide_useless_pck_default: bool = True
    hide_useless_pck_supported: bool = True
    special_audio_dirs: tuple[str, ...] = ()
    protected_pcks: frozenset = frozenset({"Patch.pck", "Hotfix.pck"})
    titlescreen_pcks: tuple[str, ...] = ("Minimum.pck",)
    app_full_name: str = ""
    app_short_name: str = ""
    mod_file_ext: str = ""

    def is_protected_pck(self, pck_key: str):
        # Pck keys may be bare names, folder-qualified ("En/Patch.pck") or full paths: match by basename.
        return Path(pck_key).name in self.protected_pcks


_ALL_GAMES: tuple[GameDefinition, ...] = (
    GameDefinition(
        id="zzz",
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
        check_streaming_pairing=True,
        app_full_name="Zenless Zone Zero Audio Replacer",
        app_short_name="ZZAR",
        mod_file_ext=".zzar",
    ),
    GameDefinition(
        id="gi",
        display_name="Genshin Impact",
        short_label="GI",
        data_dir_name="GenshinImpact_Data",
        install_dir_name="Genshin Impact game",
        game_audio_subpath=("StreamingAssets", "AudioAssets"),
        persistent_audio_subpath=("Persistent", "AudioAssets"),
        gamebanana_game_id=8552,
        soundbank_pck_glob="Bank*.pck",
        streamed_pck_glob="Streamed*.pck",
        soundbank_pck_prefix="Bank",
        soundbank_pck_filter_prefix="Bank",
        music_pck_globs=("Music*.pck",),
        language_folders=(
            ("English(US)", translatable("English")),
            ("Japanese", translatable("Japanese")),
            ("Korean", translatable("Korean")),
            ("Chinese", translatable("Chinese")),
        ),
        subfolder_sort_priority=(("BeyondUGC", 1), ("MusicGame", 2)),
        merge_wem_default=False,
        # No pck in GI's language folders starts with Bank, so hiding the others would empty them.
        hide_useless_pck_supported=False,
        special_audio_dirs=("BeyondUGC", "MusicGame"),
        app_full_name="Genshin Impact Audio Replacer",
        app_short_name="GIAR",
        mod_file_ext=".giar",
    ),
    GameDefinition(
        id="hsr",
        display_name="Honkai Star Rail",
        short_label="HSR",
        data_dir_name="StarRail_Data",
        install_dir_name="Star Rail Games",
        game_audio_subpath=("StreamingAssets", "Audio", "AudioPackage", "Windows"),
        persistent_audio_subpath=("Persistent", "Audio", "AudioPackage", "Windows"),
        gamebanana_game_id=18366,
        soundbank_pck_glob="Banks*.pck",
        streamed_pck_glob="Streamed*.pck",
        soundbank_pck_prefix="Banks",
        soundbank_pck_filter_prefix="Banks",
        music_pck_globs=("Music*.pck",),
        language_folders=(
            ("English", translatable("English")),
            ("Japanese", translatable("Japanese")),
            ("Korean", translatable("Korean")),
            ("Chinese(PRC)", translatable("Chinese")),
            ("SFX", "SFX"),
        ),
        subfolder_sort_priority=(("SFX", 0),),
        non_language_tabs=("Full", "SFX"),
        merge_wem_default=False,
        hide_useless_pck_default=False,
        app_full_name="Honkai Star Rail Audio Replacer",
        app_short_name="SRAR",
        mod_file_ext=".srar",
    ),
)

DEFAULT_GAME_ID = "zzz"


def _game_with_data_dir(folder_name):
    return next((game for game in _ALL_GAMES if game.data_dir_name == folder_name), None)


def get_supported_games() -> tuple[GameDefinition, ...]:
    return _ALL_GAMES


def get_game(game_id) -> GameDefinition:
    for game in _ALL_GAMES:
        if game.id == game_id:
            return game
    raise KeyError(f"Unknown game id: {game_id}")


def get_audio_settings_keys(game_id) -> tuple[str, str]:
    return (f"{game_id}_game_audio_dir", f"{game_id}_persistent_audio_dir")


def build_audio_paths(game_id, game_data_path) -> tuple[Path, Path]:
    game = get_game(game_id)
    root = Path(game_data_path)
    return (
        root.joinpath(*game.game_audio_subpath),
        root.joinpath(*game.persistent_audio_subpath),
    )


def normalize_game_data_dir(path) -> Path:
    candidate = Path(path)
    if _game_with_data_dir(candidate.name) is not None:
        return candidate

    # The game folder holds the data folder, and a HoYoPlay folder, like the one Steam's copy of the game ships, holds the game folder in games/.
    for game in _ALL_GAMES:
        for nested in (candidate / game.data_dir_name, candidate / "games" / game.install_dir_name / game.data_dir_name):
            if nested.exists():
                return nested

    return candidate


def is_valid_game_data_dir(path) -> bool:
    candidate = Path(path)
    if not os.path.isdir(candidate):
        return False
    if _game_with_data_dir(candidate.name) is None:
        return False
    return os.path.isdir(candidate / "StreamingAssets")


def detect_game_id_from_path(path, default: str | None = DEFAULT_GAME_ID):
    if not path:
        return default

    candidate = Path(path)
    game = _game_with_data_dir(candidate.name)
    if game is not None:
        return game.id

    path_parts = set(candidate.parts)
    for game in _ALL_GAMES:
        if game.data_dir_name in path_parts:
            return game.id

    return default


def find_game_data_dir(audio_dir) -> str:
    if not audio_dir:
        return ""

    audio_path = Path(audio_dir)
    for parent in [audio_path, *audio_path.parents]:
        if _game_with_data_dir(parent.name) is not None:
            return str(parent)
    return str(audio_path)


def stored_audio_dirs(settings, game_id) -> tuple[str, str]:
    audio_key, persistent_key = get_audio_settings_keys(game_id)
    if settings.get(audio_key):
        return settings[audio_key], settings.get(persistent_key, "")
    single_game_audio_dir = settings.get("game_audio_dir", "")
    if detect_game_id_from_path(single_game_audio_dir, default=None) == game_id:
        return single_game_audio_dir, settings.get("persistent_audio_dir", "")
    return "", ""


def is_data_dir_of_game(game_id, path) -> bool:
    data_dir = normalize_game_data_dir(path)
    return is_valid_game_data_dir(data_dir) and data_dir.name == get_game(game_id).data_dir_name


def refresh_stored_audio_dirs(settings) -> bool:
    # Re-derives every stored audio folder pair from its game data folder, so a release that moves an audio root re-points them.
    # Returns whether settings changed.
    key_pairs = [(*get_audio_settings_keys(game.id), game.id) for game in _ALL_GAMES]
    key_pairs.append(("game_audio_dir", "persistent_audio_dir", settings.get("selected_game")))
    changed = False
    for audio_key, persistent_key, owner_id in key_pairs:
        stored_audio_dir = settings.get(audio_key)
        if not stored_audio_dir:
            continue
        data_dir = Path(find_game_data_dir(stored_audio_dir))
        game = _game_with_data_dir(data_dir.name)
        if game is None:
            continue
        audio_dir, persistent_dir = (str(path) for path in build_audio_paths(game.id, data_dir))
        if owner_id and game.id != owner_id:
            audio_dir, persistent_dir = "", ""
        if stored_audio_dir == audio_dir and settings.get(persistent_key) == persistent_dir:
            continue
        settings[audio_key] = audio_dir
        settings[persistent_key] = persistent_dir
        changed = True
    return changed
