# The ids already in a game's original StreamingAssets pcks, indexed once per StreamingAssets root.
# An add mod must use a new id, so the app rejects a collision at creation and reallocates one at apply.

import threading
from pathlib import Path

from src.mods import patch_backup
from src.mods.patch_target_resolver import find_patch_pck_sources
from src.system.logger import get_logger
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)

_cache = {}
_lock = threading.Lock()

# Reallocations start at a high range unlikely to clash with real ids.
# We verify against the used set regardless.
_REALLOC_BASE = 0xF0000000


def build_original_id_index(streaming_root: Path) -> set:
    ids = set()
    if not streaming_root or not streaming_root.exists():
        return ids
    for pck in streaming_root.rglob("*.pck"):
        try:
            data = PCKIndexer(str(pck)).build_index()
        except Exception as e:
            logger.warning(f"Skipping {pck.name}: {e}")
            continue
        for section in ("sounds", "externals", "banks"):
            for entry in (data.get(section) or []):
                try:
                    ids.add(int(entry["id"]))
                except (KeyError, TypeError, ValueError):
                    pass
    return ids


def get_original_id_index(streaming_root: Path, refresh=False) -> set:
    # Cached per StreamingAssets root. Safe to call from any thread.
    if not streaming_root:
        return set()
    key = str(streaming_root)
    if not refresh:
        with _lock:
            cached = _cache.get(key)
        if cached is not None:
            # Copy so a caller mutating the result can't corrupt the shared cache.
            return set(cached)
    built = build_original_id_index(streaming_root)
    with _lock:
        _cache[key] = built
    logger.info(f"Indexed {len(built)} original ids under {key}")
    return set(built)


def build_override_id_index(persistent_root: Path, game) -> set:
    # The ids of what Patch.pck and Hotfix.pck hold, read in their pristine copies, since the game holds those too when no StreamingAssets pck does.
    override_ids = set()
    for live_path, _ in find_patch_pck_sources(persistent_root, game):
        read_path = patch_backup.pristine_path(live_path, persistent_root, game)
        try:
            override_index = PCKIndexer(read_path).build_index()
        except Exception as e:
            logger.warning(f"Skipping {Path(read_path).name}: {e}")
            continue
        for section in ("sounds", "externals", "banks"):
            override_ids.update(entry["id"] for entry in override_index.get(section) or [])
    return override_ids


def clear_cache(streaming_root=None):
    with _lock:
        if streaming_root is None:
            _cache.clear()
        else:
            _cache.pop(str(streaming_root), None)


def allocate_free_ids(colliding_ids, used_ids) -> dict:
    # Map each colliding id -> a fresh id present neither in `used_ids` nor in the new allocations.
    rename = {}
    used = {int(x) for x in used_ids}
    candidate = _REALLOC_BASE
    for old in colliding_ids:
        while candidate in used:
            candidate += 1
            if candidate > 0xFFFFFFFF:
                candidate = 1
        rename[old] = candidate
        used.add(candidate)
        candidate = candidate + 1 if candidate < 0xFFFFFFFF else 1
    return rename
