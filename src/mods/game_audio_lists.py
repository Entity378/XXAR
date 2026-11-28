# The game takes a file from StreamingAssets only while audio_version gives it the tag audio_version_persist gives it.

import json
from pathlib import Path

import xxhash

from src.system.atomic_files import replaced_when_written
from src.system.logger import get_logger

logger = get_logger(__name__)

_parsed_lists = {}


def top_folder(audio_root, folder_name):
    audio_root = Path(audio_root)
    for folder in (audio_root, *audio_root.parents):
        if folder.name == folder_name:
            return folder
    return None


def _list_entries(list_path: Path) -> dict:
    try:
        stat = list_path.stat()
    except OSError:
        return {}
    version = (stat.st_mtime_ns, stat.st_size)
    cached = _parsed_lists.get(str(list_path))
    if cached and cached[0] == version:
        return cached[1]
    try:
        entries = {entry["remoteName"]: entry for entry in json.loads(list_path.read_text(encoding="utf-8")).get("files", [])}
    except Exception as e:
        logger.error(f"[Audio Lists] Failed to parse {list_path}: {e}")
        entries = {}
    _parsed_lists[str(list_path)] = (version, entries)
    return entries


def _entries_below(entries, audio_root, top):
    # A list names each file by its path from the list's own folder, so the part up to the audio root is cut off.
    prefix = Path(audio_root).relative_to(top).as_posix() + "/"
    return {name[len(prefix):]: entry for name, entry in entries.items() if name.startswith(prefix)}


def persistent_list(persistent_root, game) -> dict:
    top = top_folder(persistent_root, game.persistent_audio_subpath[0])
    return _list_entries(top / "audio_version_persist") if top else {}


def current_originals(persistent_root, game) -> dict:
    top = top_folder(persistent_root, game.persistent_audio_subpath[0])
    return _entries_below(persistent_list(persistent_root, game), persistent_root, top) if top else {}


def streaming_list_path(streaming_root, game):
    top = top_folder(streaming_root, game.game_audio_subpath[0])
    return top / "audio_version" if top else None


def streaming_entries(streaming_root, game):
    list_path = streaming_list_path(streaming_root, game)
    if list_path is None or not list_path.is_file():
        return None
    return _entries_below(_list_entries(list_path), streaming_root, list_path.parent)


def same_version(entry, other) -> bool:
    return bool(entry) and bool(other) and str(entry.get("md5")) == str(other.get("md5")) and entry.get("fileSize") == other.get("fileSize")


def register_in_streaming_list(streaming_root, persistent_root, game, entries_by_rel):
    list_path = streaming_list_path(streaming_root, game)
    data = json.loads(list_path.read_text(encoding="utf-8"))
    prefix = Path(streaming_root).relative_to(list_path.parent).as_posix() + "/"
    files = data.setdefault("files", [])
    positions = {entry.get("remoteName"): position for position, entry in enumerate(files)}
    for rel, entry in entries_by_rel.items():
        name = prefix + rel
        registered = dict(entry, remoteName=name)
        if name in positions:
            files[positions[name]] = registered
        else:
            files.append(registered)
    with replaced_when_written(list_path) as partial:
        partial.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    _parsed_lists.pop(str(list_path), None)
    persistent_top = top_folder(persistent_root, game.persistent_audio_subpath[0])
    if persistent_top is None:
        return
    # The game keeps the xxh64 of its four version files and verifies every file once they change, dropping XXAR's overlays.
    # So the new hash is recorded as the game would, or the game would verify every file at its next start.
    try:
        record = persistent_top / "base_version_hash"
        version_files = [list_path.parent / name for name in ("res_version", "silence_version", "data_version", "audio_version")]
        if record.is_file() and all(path.is_file() for path in version_files):
            version_hash = "_".join(xxh64_tag(path) for path in version_files)
            with replaced_when_written(record) as partial:
                partial.write_text(version_hash, encoding="utf-8")
    except OSError as e:
        logger.error(f"[Audio Lists] Failed to record the new hash of the version files, so the game verifies every file at its next start: {e}")


def xxh64_tag(path) -> str:
    # The tag both lists give a file: the xxh64 of its content, in decimal, in a field named "md5".
    digest = xxhash.xxh64()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(1 << 20), b""):
            digest.update(block)
    return str(digest.intdigest())
