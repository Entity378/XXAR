import hashlib
import json
import re
from fnmatch import fnmatch
from pathlib import Path

from src.audio.sound_tags import SoundTags
from src.games.game_registry import get_game
from src.gui.bridges.hirc_editor_model import BankDraft, bank_key
from src.gui.bridges.hirc_switch_model import switch_extras
from src.mods.hirc_music_index import read_hirc_chunk
from src.mods.original_id_index import build_override_id_index, get_original_id_index
from src.mods.patch_target_resolver import override_bank_locations
from src.settings.config_manager import get_cache_dir, get_game_audio_dirs, get_game_sound_database_file
from src.system.atomic_files import replaced_when_written
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.bnk_indexer import BNKIndexer
from src.wwise.hirc_bank_edits import INIT_BANK_ID, patched_with_override, stmg_state_group_ids
from src.wwise.hirc_codec import HircLayoutError
from src.wwise.hirc_objects import HIRC_TYPE_ACTION, HIRC_TYPE_EVENT, HIRC_TYPE_MUSIC_SWITCH, HIRC_TYPE_STATE, bank_version, read_hirc_object
from src.wwise.hirc_music_bank import MUSIC_OBJECT_TYPES, has_music_objects, iter_hirc_objects, parse_music_bank
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)

LIBRARY_CACHE_VERSION = 17
# The objects a music object points to, which Wwise compiles into the same banks: its states' values, its attenuation and its effects.
COPIED_TYPES = set(MUSIC_OBJECT_TYPES) | {HIRC_TYPE_STATE, 0x0E, 0x10, 0x11}


def list_game_pcks(game_id: str, streaming_root: Path) -> list:
    # StreamingAssets keeps only stubs of the protected overrides, so the library reads their banks from Persistent.
    if streaming_root is None or not streaming_root.exists():
        return []
    game = get_game(game_id)
    pcks = [pck_path for pck_path in streaming_root.rglob("*.pck") if not game.is_protected_pck(pck_path.name)]
    return sorted(pcks, key=lambda pck_path: [int(chunk) if chunk.isdecimal() else chunk.lower()
                                              for chunk in re.split(r"(\d+)", pck_path.relative_to(streaming_root).as_posix())])


def load_sound_names(game_id: str) -> dict:
    names = {}
    try:
        sound_tags = SoundTags(path=get_game_sound_database_file(game_id))
        sound_tags.ensure_loaded()
        for info in sound_tags.database.values():
            name = info.get("name")
            if not name:
                continue
            for file_id in info.get("file_ids") or []:
                try:
                    names[int(file_id)] = name
                except (TypeError, ValueError):
                    continue
    except Exception as e:
        logger.warning(f"Sound names not loaded: {e}")
    return names


def embedded_media(bnk_bytes: bytes) -> list:
    index = BNKIndexer(bnk_bytes)
    entries = index.parse_didx()
    if not index.data_offset:
        return []
    return [(entry["wem_id"], index.data_offset + entry["offset"], entry["size"]) for entry in entries]


def read_bank_bytes(pck_path: str, offset: int, size: int) -> bytes:
    with open(pck_path, "rb") as pck_file:
        pck_file.seek(offset)
        return pck_file.read(size)


def attach_source_info(bank: BankDraft, names: dict, media_index: dict):
    for model in (bank.orig, bank.cur):
        for source_id, source in model["sources"].items():
            source["name"] = names.get(source_id, "")
            location = media_index.get(source_id)
            source["pck"] = location["pck"] if location else ""


def bank_summary(bank: BankDraft, layouts: dict, pck_path: str, offset: int, size: int) -> dict:
    # The layouts keep the children of playlists only, and the model names the segments each switch holds.
    held = {child_id for layout in layouts.values() if "children" in layout for child_id in layout["children"]}
    held |= {segment_id for switch in bank.cur["switches"].values() for segment_id in switch["segments"]}
    switches = []
    for switch in bank.cur["switches"].values():
        switches.append({"id": switch["id"], "total": switch["total"], "kids": switch["kids"], "path": switch["path"], "segments": switch["segments"],
                         "search": f"{switch['id']}"})
    # A segment several switches hold is listed once.
    segment_ids, seen = [], set()
    for switch in switches:
        for segment_id in switch["segments"]:
            if segment_id not in seen:
                seen.add(segment_id)
                segment_ids.append(segment_id)
    segment_ids += [segment_id for segment_id in bank.cur["segments"] if segment_id not in held]
    return {
        "key": bank.key, "pck": bank.pck, "pck_path": pck_path, "bnk": bank.bnk, "offset": offset, "size": size,
        "playlists": bank.playlist_entries(), "switches": switches, "copies": [],
        "segments": [{"id": segment_id, "name": bank.seg_label(segment_id), "top": segment_id not in held,
                      "search": bank.segment_search_text(segment_id)} for segment_id in segment_ids],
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


def collect_music_objects(bnk_bytes: bytes, key: str, object_banks: dict, event_actions: list) -> str:
    # Wwise compiles an object into every bank that needs it, so the library keeps where each copy is, and an edit reaches all of them.
    # An action starts with its id, its type and its target, so the events that start the music are found without reading the rest.
    digest = hashlib.sha1()
    actions, event_spans = {}, []
    for object_type, object_id, data_start, data_end in iter_hirc_objects(bnk_bytes):
        if object_type in COPIED_TYPES:
            object_banks.setdefault(object_id, []).append(key)
        if object_type in MUSIC_OBJECT_TYPES:
            digest.update(bnk_bytes[data_start - 5:data_end])
        elif object_type == HIRC_TYPE_EVENT:
            event_spans.append((data_start, data_end))
        elif object_type == HIRC_TYPE_ACTION and data_start + 10 <= data_end:
            actions[object_id] = (int.from_bytes(bnk_bytes[data_start + 4:data_start + 6], "little"), int.from_bytes(bnk_bytes[data_start + 6:data_start + 10], "little"))
    if event_spans:
        try:
            version = bank_version(bnk_bytes)
            for data_start, data_end in event_spans:
                event = read_hirc_object(HIRC_TYPE_EVENT, version, bnk_bytes, data_start, data_end)
                event_actions.extend([key, event["id"], *actions[action_id]] for action_id in event["action_ids"] if action_id in actions)
        except HircLayoutError as e:
            logger.warning(f"Events of {key} not read: {e}")
    return digest.hexdigest()


def library_cache_file(game_id: str) -> Path:
    return get_cache_dir() / "hirc_editor" / f"{game_id}_library.json"


def save_patched_bank(game_id: str, key: str, bnk_bytes: bytes) -> str:
    file_name = key.replace("/", "_").replace(":", "_") + ".bnk"
    path = get_cache_dir() / "hirc_editor" / f"{game_id}_banks" / file_name
    path.parent.mkdir(parents=True, exist_ok=True)
    with replaced_when_written(path) as partial_path:
        partial_path.write_bytes(bnk_bytes)
    return str(path)


def load_cached_library(game_id: str, fingerprint: list, names_count: int):
    try:
        with open(library_cache_file(game_id), "r", encoding="utf-8") as cache_file:
            cached = json.load(cache_file)
    except (OSError, ValueError):
        return None
    if cached.get("version") != LIBRARY_CACHE_VERSION or cached.get("fingerprint") != fingerprint or cached.get("names_count") != names_count:
        return None
    # The patched banks sit in the cache folder, which can be emptied apart from the library file.
    stored_paths = {entry["pck_path"] for entry in cached["bank_entries"].values()}
    if cached["init_bank"]:
        stored_paths.add(cached["init_bank"]["pck_path"])
    if not all(Path(path).exists() for path in stored_paths):
        return None
    cached["media_index"] = {int(wem_id): location for wem_id, location in cached["media_index"].items()}
    cached["original_ids"] = set(cached["original_ids"])
    cached["object_banks"] = {int(object_id): keys for object_id, keys in cached["object_banks"].items()}
    cached["event_banks"] = {int(event_id): keys for event_id, keys in cached["event_banks"].items()}
    return cached


def save_cached_library(game_id: str, library: dict):
    cache_file = library_cache_file(game_id)
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        data = dict(library, original_ids=sorted(library["original_ids"]),
                    media_index={str(wem_id): location for wem_id, location in library["media_index"].items()},
                    object_banks={str(object_id): keys for object_id, keys in library["object_banks"].items()},
                    event_banks={str(event_id): keys for event_id, keys in library["event_banks"].items()})
        with open(cache_file, "w", encoding="utf-8") as cache_handle:
            json.dump(data, cache_handle)
    except OSError as e:
        logger.warning(f"Library cache not saved: {e}")


def scan_music_library(game_id: str, is_cancelled, report) -> dict:
    # A pck that changed since the last scan invalidates the cache, so a game update is picked up.
    streaming_root, persistent_root = get_game_audio_dirs(game_id)
    pcks = list_game_pcks(game_id, streaming_root)
    names = load_sound_names(game_id)
    # The game plays a bank a Patch.pck or Hotfix.pck holds from there, and an Apply patches the copy in the bank's pck with that one.
    # So the editor reads the bank as the Apply writes it.
    game = get_game(game_id)
    # The banks are found in the pristine copy and read from the live override, where an Apply only nulls ids in the tables.
    # So they sit at the same offsets, and the live file never goes away as a backup does when an Apply restores it.
    override_locations = override_bank_locations(persistent_root, game)
    override_paths = sorted({Path(location["path"]) for location in override_locations.values()})
    fingerprint = []
    for path in pcks + override_paths:
        stat = path.stat()
        fingerprint.append([str(path), stat.st_size, stat.st_mtime_ns])
    cached = load_cached_library(game_id, fingerprint, len(names))
    if cached is not None:
        report(localized("Loaded %1 music banks from the cache.", len(cached["summaries"])))
        return dict(cached, names=names)
    summaries, music_source_ids, media_entries = [], set(), []
    object_banks, event_actions, bank_entries, init_bank = {}, [], {}, None
    event_banks, init_keys, init_state_groups = {}, [], []
    summary_by_signature = {}

    def add_bank(pck_name, bnk_id, bnk_bytes, bank_path, bank_offset, bank_size):
        nonlocal init_bank, init_state_groups
        key = bank_key(pck_name, bnk_id)
        if bnk_id == INIT_BANK_ID and init_bank is None:
            init_bank = {"pck": pck_name, "pck_path": bank_path, "offset": bank_offset, "size": bank_size}
        if bnk_id == INIT_BANK_ID:
            init_keys.append(key)
            init_state_groups = init_state_groups or stmg_state_group_ids(bnk_bytes)
        for object_type, object_id, _, _ in iter_hirc_objects(bnk_bytes):
            if object_type == HIRC_TYPE_EVENT:
                event_banks.setdefault(object_id, []).append(key)
        if not has_music_objects(bnk_bytes):
            return
        bank_entries[key] = {"pck": pck_name, "pck_path": bank_path, "bnk": bnk_id, "offset": bank_offset, "size": bank_size}
        signature = collect_music_objects(bnk_bytes, key, object_banks, event_actions)
        model, layouts = parse_music_bank(bnk_bytes)
        bank = BankDraft(key, pck_name, bnk_id, model)
        attach_source_info(bank, names, {})
        music_source_ids.update(bank.orig["sources"])
        for wem_id, data_offset, size in embedded_media(bnk_bytes):
            media_entries.append((wem_id, pck_name, bank_path, bank_offset + data_offset, size))
        # A bank whose music is the same as an earlier one's is that bank's copy: the list shows it once and an edit goes to both.
        if signature in summary_by_signature:
            summary_by_signature[signature]["copies"].append(key)
            return
        summary = bank_summary(bank, layouts, bank_path, bank_offset, bank_size)
        if summary["playlists"] or summary["switches"] or summary["segments"]:
            summary_by_signature[signature] = summary
            summaries.append(summary)

    streaming_banks = set()
    for pck_number, pck_path in enumerate(pcks, 1):
        if is_cancelled():
            return {}
        pck_name = pck_path.relative_to(streaming_root).as_posix()
        try:
            index = PCKIndexer(str(pck_path)).build_index()
        except Exception as e:
            logger.warning(f"Skipping {pck_name}: {e}")
            continue
        for entry in (index.get("sounds") or []) + (index.get("externals") or []):
            media_entries.append((int(entry["id"]), pck_name, str(pck_path), entry["offset"], entry["size"]))
        folder = Path(pck_name).parent.as_posix()
        with open(pck_path, "rb") as pck_file:
            for bank_entry in index.get("banks") or []:
                bnk_id = bank_entry["id"]
                streaming_banks.add((folder, bnk_id))
                bank_path, bank_offset, bank_size = str(pck_path), bank_entry["offset"], bank_entry["size"]
                pck_file.seek(bank_offset)
                bnk_bytes = pck_file.read(bank_size)
                location = override_locations.get((folder, bnk_id))
                if location:
                    override_bytes = read_bank_bytes(location["override"], location["offset"], location["size"])
                    bnk_bytes = patched_with_override(bnk_bytes, override_bytes)
                    # The patched bank exists nowhere in the game files, so one the editor reads again later is kept in its cache.
                    if bnk_id == INIT_BANK_ID or has_music_objects(bnk_bytes):
                        bank_path = save_patched_bank(game_id, bank_key(pck_name, bnk_id), bnk_bytes)
                        bank_offset, bank_size = 0, len(bnk_bytes)
                add_bank(pck_name, bnk_id, bnk_bytes, bank_path, bank_offset, bank_size)
        if pck_number % 10 == 0 or pck_number == len(pcks):
            report(localized("Scanned %1/%2 pcks, %3 banks with music...", pck_number, len(pcks), len(summaries)))
    # A bank only a Patch.pck or Hotfix.pck holds is edited under that override, as mods of WEMs name it, and an Apply hosts it in a SoundBank pck of its folder.
    for (folder, bnk_id), location in sorted(override_locations.items()):
        if (folder, bnk_id) in streaming_banks:
            continue
        with open(location["override"], "rb") as override_file:
            hirc_chunk = read_hirc_chunk(override_file, location["offset"], location["size"])
        has_events = any(object_type == HIRC_TYPE_EVENT for object_type, _, _, _ in iter_hirc_objects(hirc_chunk))
        if bnk_id != INIT_BANK_ID and not has_music_objects(hirc_chunk) and not has_events:
            continue
        override_name = Path(location["override"]).relative_to(persistent_root).as_posix()
        bnk_bytes = read_bank_bytes(location["override"], location["offset"], location["size"])
        add_bank(override_name, bnk_id, bnk_bytes, location["override"], location["offset"], location["size"])
    media_index = {}
    for wem_id, pck_name, pck_path, offset, size in media_entries:
        if wem_id not in music_source_ids:
            continue
        # A bnk often carries only a prefetch of a streamed WEM, so the largest copy is the whole file.
        current = media_index.get(wem_id)
        if current is None or size > current["size"]:
            media_index[wem_id] = {"pck": pck_name, "path": pck_path, "offset": offset, "size": size}
    # An id only Patch.pck or Hotfix.pck holds is the game's too, so the editor never takes it for a new WEM.
    original_ids = set()
    if streaming_root:
        original_ids = get_original_id_index(streaming_root) | build_override_id_index(persistent_root, game)
    library = {
        "version": LIBRARY_CACHE_VERSION, "fingerprint": fingerprint, "names_count": len(names), "summaries": summaries,
        "media_index": media_index, "original_ids": original_ids,
        "music_pcks": list_music_pcks(game_id, streaming_root, pcks) if streaming_root else [],
        "object_banks": object_banks, "bank_entries": bank_entries, "init_bank": init_bank,
        "event_banks": event_banks, "init_banks": init_keys, "init_state_groups": init_state_groups,
        "event_actions": [row for row in event_actions if row[3] in object_banks],
    }
    save_cached_library(game_id, library)
    return dict(library, names=names)


def load_bank_draft(summary: dict, names: dict, media_index: dict) -> BankDraft:
    # The draft keeps the bank's bytes and layouts, so an object can be written as Apply will write it, and each switch in the editor's shape.
    bnk_bytes = read_bank_bytes(summary["pck_path"], summary["offset"], summary["size"])
    model, layouts = parse_music_bank(bnk_bytes)
    version = bank_version(bnk_bytes)
    for object_type, object_id, data_start, data_end in iter_hirc_objects(bnk_bytes):
        if object_type == HIRC_TYPE_MUSIC_SWITCH and object_id in model["switches"]:
            model["switches"][object_id].update(switch_extras(read_hirc_object(object_type, version, bnk_bytes, data_start, data_end)))
    bank = BankDraft(summary["key"], summary["pck"], summary["bnk"], model)
    bank.layouts = layouts
    bank.version = version
    bank.copies = list(summary.get("copies") or [])
    attach_source_info(bank, names, media_index)
    return bank
