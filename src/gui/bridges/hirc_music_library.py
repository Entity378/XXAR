import json
import re
from fnmatch import fnmatch
from pathlib import Path

from src.audio.sound_database import SoundDatabase
from src.games.game_registry import get_game
from src.gui.bridges.hirc_editor_model import BankDraft
from src.mods.original_id_index import get_original_id_index
from src.settings.config_manager import get_cache_dir, get_game_audio_dirs, get_game_sound_database_file
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.bnk_indexer import BNKIndexer
from src.wwise.music_bank import has_music_objects, parse_music_bank
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)

LIBRARY_CACHE_VERSION = 4


def natural_pck_key(name: str) -> list:
    return [int(chunk) if chunk.isdigit() else chunk.lower() for chunk in re.split(r"(\d+)", name)]


def list_game_pcks(game_id: str, streaming_root: Path) -> list:
    # The protected overrides never take an edit, so their banks stay out of the library.
    if streaming_root is None or not streaming_root.exists():
        return []
    game = get_game(game_id)
    pcks = [pck_path for pck_path in streaming_root.rglob("*.pck") if not game.is_protected_pck(pck_path.name)]
    return sorted(pcks, key=lambda pck_path: natural_pck_key(pck_path.relative_to(streaming_root).as_posix()))


def load_sound_names(game_id: str) -> dict:
    names = {}
    try:
        database = SoundDatabase(db_path=get_game_sound_database_file(game_id))
        database.ensure_loaded()
        for info in database.database.values():
            name = info.get("name")
            if not name:
                continue
            for file_id in info.get("file_ids") or []:
                try:
                    names[int(file_id)] = name
                except (TypeError, ValueError):
                    continue
    except Exception as e:
        logger.warning(f"[HIRC Editor] Sound names not loaded: {e}")
    return names


def embedded_media(content: bytes) -> list:
    # The WEMs a bnk carries in its DATA chunk, as (id, offset in the bnk, size).
    index = BNKIndexer(content)
    entries = index.parse_didx()
    return [(entry["wem_id"], index.data_offset + entry["offset"], entry["size"]) for entry in entries] if index.data_offset else []


def read_bank_bytes(pck_path: str, offset: int, size: int) -> bytes:
    with open(pck_path, "rb") as pck_file:
        pck_file.seek(offset)
        return pck_file.read(size)


def attach_source_info(draft: BankDraft, names: dict, media_index: dict):
    for model in (draft.orig, draft.cur):
        for source_id, source in model["sources"].items():
            source["name"] = names.get(source_id, "")
            location = media_index.get(source_id)
            source["pck"] = location["pck"] if location else ""


def bank_summary(draft: BankDraft, pck_path: str, offset: int, size: int) -> dict:
    return {
        "key": draft.key, "pck": draft.pck, "pck_path": pck_path, "bnk": draft.bnk, "offset": offset, "size": size,
        "playlists": draft.playlist_entries(),
        "switches": [{"id": switch["id"], "total": switch["total"], "kids": switch["kids"], "path": switch["path"]}
                     for switch in draft.cur["switches"].values()],
    }


def list_music_pcks(game_id: str, streaming_root: Path, pcks: list) -> list:
    # The pcks a new WEM can go into: the game's media pcks, never its bank pcks.
    game = get_game(game_id)
    found = []
    for pck_path in pcks:
        name = pck_path.name
        if fnmatch(name, game.soundbank_pck_glob):
            continue
        if game.music_pck_globs and not any(fnmatch(name, pattern) for pattern in game.music_pck_globs):
            continue
        found.append({"name": pck_path.relative_to(streaming_root).as_posix()})
    return found


def library_cache_file(game_id: str) -> Path:
    return get_cache_dir() / "hirc_editor" / f"{game_id}_library.json"


def pck_fingerprint(pcks: list) -> list:
    fingerprint = []
    for pck_path in pcks:
        stat = pck_path.stat()
        fingerprint.append([str(pck_path), stat.st_size, stat.st_mtime_ns])
    return fingerprint


def load_cached_library(game_id: str, fingerprint: list, names_count: int):
    try:
        with open(library_cache_file(game_id), "r", encoding="utf-8") as cache_file:
            cached = json.load(cache_file)
    except (OSError, ValueError):
        return None
    if cached.get("version") != LIBRARY_CACHE_VERSION or cached.get("fingerprint") != fingerprint or cached.get("names_count") != names_count:
        return None
    cached["media_index"] = {int(wem_id): location for wem_id, location in cached["media_index"].items()}
    cached["original_ids"] = set(cached["original_ids"])
    return cached


def save_cached_library(game_id: str, library: dict):
    cache_file = library_cache_file(game_id)
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        data = dict(library, original_ids=sorted(library["original_ids"]),
                    media_index={str(wem_id): location for wem_id, location in library["media_index"].items()})
        with open(cache_file, "w", encoding="utf-8") as cache_handle:
            json.dump(data, cache_handle)
    except OSError as e:
        logger.warning(f"[HIRC Editor] Library cache not saved: {e}")


def scan_music_library(game_id: str, is_cancelled, report) -> dict:
    # Every music bnk of the game with its playlists, plus where each music WEM lives for playback.
    # A pck that changed since the last scan invalidates the cache, so a game update is picked up.
    streaming_root, _ = get_game_audio_dirs(game_id)
    pcks = list_game_pcks(game_id, streaming_root)
    names = load_sound_names(game_id)
    fingerprint = pck_fingerprint(pcks)
    cached = load_cached_library(game_id, fingerprint, len(names))
    if cached is not None:
        report(localized("Loaded %1 music banks from the cache.", len(cached["summaries"])))
        return dict(cached, names=names)
    summaries, music_source_ids, media_entries = [], set(), []
    for pck_number, pck_path in enumerate(pcks, 1):
        if is_cancelled():
            return {}
        pck_name = pck_path.relative_to(streaming_root).as_posix()
        try:
            index = PCKIndexer(str(pck_path)).build_index()
        except Exception as e:
            logger.warning(f"[HIRC Editor] Skipping {pck_name}: {e}")
            continue
        for entry in (index.get("sounds") or []) + (index.get("externals") or []):
            media_entries.append((int(entry["id"]), pck_name, str(pck_path), entry["offset"], entry["size"]))
        with open(pck_path, "rb") as pck_file:
            for bank_entry in index.get("banks") or []:
                pck_file.seek(bank_entry["offset"])
                content = pck_file.read(bank_entry["size"])
                if not has_music_objects(content):
                    continue
                model, _ = parse_music_bank(content)
                draft = BankDraft(f"{pck_name}:{bank_entry['id']}", pck_name, bank_entry["id"], model)
                attach_source_info(draft, names, {})
                if draft.cur["playlists"]:
                    summaries.append(bank_summary(draft, str(pck_path), bank_entry["offset"], bank_entry["size"]))
                music_source_ids.update(draft.orig["sources"])
                for wem_id, data_offset, size in embedded_media(content):
                    media_entries.append((wem_id, pck_name, str(pck_path), bank_entry["offset"] + data_offset, size))
        if pck_number % 10 == 0 or pck_number == len(pcks):
            report(localized("Scanned %1/%2 pcks, %3 banks with music...", pck_number, len(pcks), len(summaries)))
    media_index = {}
    for wem_id, pck_name, pck_path, offset, size in media_entries:
        if wem_id not in music_source_ids:
            continue
        # A bnk often carries only a prefetch of a streamed WEM, so the largest copy is the whole file.
        current = media_index.get(wem_id)
        if current is None or size > current["size"]:
            media_index[wem_id] = {"pck": pck_name, "path": pck_path, "offset": offset, "size": size}
    library = {
        "version": LIBRARY_CACHE_VERSION, "fingerprint": fingerprint, "names_count": len(names), "summaries": summaries,
        "media_index": media_index, "original_ids": get_original_id_index(streaming_root) if streaming_root else set(),
        "music_pcks": list_music_pcks(game_id, streaming_root, pcks) if streaming_root else [],
    }
    save_cached_library(game_id, library)
    return dict(library, names=names)


def load_bank_draft(summary: dict, names: dict, media_index: dict) -> BankDraft:
    model, _ = parse_music_bank(read_bank_bytes(summary["pck_path"], summary["offset"], summary["size"]))
    draft = BankDraft(summary["key"], summary["pck"], summary["bnk"], model)
    attach_source_info(draft, names, media_index)
    return draft
