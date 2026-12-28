import hashlib
import json
import os
import shutil
import threading
from pathlib import Path

from src.games.game_registry import get_game
from src.mods.game_audio_lists import current_originals, register_in_streaming_list, same_version, streaming_entries, xxh64_tag
from src.mods.override_pck_patcher import restore_override_pck_backups
from src.mods.replacement_keys import replacement_wem_id
from src.settings.config_manager import get_game_audio_dirs, get_game_state_dir
from src.system.filesystem_errors import exists_or_raise
from src.system.localization import localized
from src.system.logger import get_logger
from src.wwise.pck_indexer import PCKIndexer

logger = get_logger(__name__)

originals_moved = threading.Event()

_INDEX_FILE = "originals_index.json"
_MANIFEST_GLOB = "*pkg_version"
_MANIFEST_WALK_UP = 8


def _md5(path):
    with open(path, "rb") as f:
        digest = hashlib.file_digest(f, "md5")
    return digest.hexdigest()


def parse_hash_sidecar(name):
    # "External0_826a...da.hash" -> ("External0.pck", "826a...da").
    if not name.endswith(".hash"):
        return None
    stem = name[:-5]
    parts = stem.rsplit("_", 1)
    if len(parts) != 2:
        return None
    pck_stem, md5_part = parts
    md5_part = md5_part.lower()
    if len(md5_part) != 32:
        return None
    try:
        int(md5_part, 16)
    except ValueError:
        return None
    return (f"{pck_stem}.pck", md5_part)


def scan_sidecars(folder):
    # {pck_name: original_md5} from the *.hash sidecars in a single folder.
    out = {}
    try:
        for h in folder.glob("*.hash"):
            parsed = parse_hash_sidecar(h.name)
            if parsed:
                out[parsed[0]] = parsed[1]
    except OSError:
        pass
    return out


def _sidecars_for_pck(folder, pck_name):
    # The <stem>_<md5>.hash files describing pck_name inside folder.
    out = []
    try:
        for h in folder.glob(f"{Path(pck_name).stem}_*.hash"):
            parsed = parse_hash_sidecar(h.name)
            if parsed and parsed[0] == pck_name:
                out.append(h)
    except OSError:
        pass
    return out


def reunite_sidecars(s_folder, p_folder, pck_name):
    # Move the pck's .hash next to its StreamingAssets copy, or drop it when one is already there.
    moved = 0
    for h in _sidecars_for_pck(p_folder, pck_name):
        try:
            if _sidecars_for_pck(s_folder, pck_name):
                h.unlink()
            else:
                shutil.move(str(h), str(s_folder / h.name))
            moved += 1
        except OSError as e:
            logger.error(f"Failed to relocate sidecar {h.name}: {e}")
    return moved


def load_manifest_md5s(streaming_root: Path):
    # {rel_pck_path: (md5, size)} from the manifests found walking up to the game root.
    d = streaming_root
    for _ in range(_MANIFEST_WALK_UP):
        if d.parent == d:
            break
        d = d.parent
        manifests = sorted(d.glob(_MANIFEST_GLOB))
        if not manifests:
            continue
        try:
            prefix = streaming_root.relative_to(d).as_posix() + "/"
        except ValueError:
            return {}
        entries = {}
        for mf in manifests:
            try:
                lines = mf.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                name = str(entry.get("remoteName", ""))
                if not name.lower().endswith(".pck") or not name.startswith(prefix):
                    continue
                md5_val = str(entry.get("md5", "")).lower()
                if len(md5_val) != 32:
                    continue
                try:
                    size_val = int(entry.get("fileSize", -1))
                except (TypeError, ValueError):
                    size_val = -1
                entries[name[len(prefix):]] = (md5_val, size_val)
        if entries:
            logger.info(f"Loaded {len(entries)} pck hash(es) "
                f"from {len(manifests)} manifest(s) in {d}")
        return entries
    return {}


def _entry_target_ids(entries):
    # The integer ids a set of replacements targets, for candidate disambiguation.
    ids = {replacement_wem_id(key, replacement) for key, replacement in (entries or {}).items()}
    ids.discard(None)
    return ids


def _candidate_contains(candidate, target_ids):
    try:
        indexer = PCKIndexer(str(candidate))
        indexer.build_index()
        return any(entry["id"] in target_ids for entry in indexer.get_file_list())
    except Exception:
        return False


def locate_source_pck(streaming_root: Path, pck_name: str, entries=None):
    direct = streaming_root / pck_name
    if exists_or_raise(direct):
        return direct
    # A stale full-path key has nothing to search for relatively.
    if Path(pck_name).is_absolute():
        return None
    candidates = sorted(streaming_root.rglob(pck_name), key=lambda pck: (len(pck.parts), pck))
    if not candidates:
        return None
    if len(candidates) > 1:
        target_ids = _entry_target_ids(entries)
        if target_ids:
            for candidate in candidates:
                if _candidate_contains(candidate, target_ids):
                    return candidate
    return candidates[0]


def canonical_pck_key(streaming_root: Path, pck_name: str, entries=None):
    # The path under the audio root of the pck a key names, so every spelling of one pck (its bare name or a path from any folder above it) gives one key.
    # A key no file has stays as it is.
    source = locate_source_pck(streaming_root, pck_name, entries)
    if source is None or not source.is_relative_to(streaming_root):
        return pck_name
    return source.relative_to(streaming_root).as_posix()


def locate_pck_paths(streaming_root: Path, persistent_root: Path, pck_name: str, entries=None):
    source = locate_source_pck(streaming_root, pck_name, entries)
    if source is None:
        return None, None
    if source == streaming_root / pck_name:
        return source, persistent_root / pck_name
    return source, persistent_root / source.relative_to(streaming_root)


class _DigestCache:
    # Losing the cache only costs rehashing.

    def __init__(self, backup_root: Path):
        self.backup_root = backup_root
        self.path = self.backup_root / _INDEX_FILE
        self.files = {}
        self.dirty = False
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("schema") == 2:
                self.files = data.get("files", {})
        except Exception:
            pass

    def md5(self, path, key, file_stat=None):
        return self._cached(path, key, file_stat, "md5", _md5)

    def xxh64(self, path, key, file_stat=None):
        return self._cached(path, key, file_stat, "xxh64", xxh64_tag)

    def _cached(self, path, key, file_stat, digest_name, compute):
        file_stat = file_stat or path.stat()
        entry = self.files.get(key)
        if not entry or entry.get("size") != file_stat.st_size or entry.get("mtime") != int(file_stat.st_mtime):
            entry = self.files[key] = {"size": file_stat.st_size, "mtime": int(file_stat.st_mtime)}
        if digest_name not in entry:
            entry[digest_name] = compute(path)
            self.dirty = True
        return entry[digest_name]

    def move(self, old_key, new_key):
        # A rename keeps the size and the mtime, so the digests follow the file without a rehash.
        if old_key in self.files:
            self.files[new_key] = self.files.pop(old_key)
            self.dirty = True

    def save(self):
        if not self.dirty:
            return
        try:
            self.backup_root.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps({"schema": 2, "files": self.files}, indent=2),
                encoding="utf-8",
            )
            self.dirty = False
        except Exception as e:
            logger.error(f"Failed to save md5 cache: {e}")


def _matches_listed(path, listed, cache, cache_key):
    # The size comes first, so a file of another size is never hashed.
    if not path.is_file():
        return False
    file_stat = path.stat()
    return file_stat.st_size == listed.get("fileSize") and cache.xxh64(path, cache_key, file_stat) == str(listed.get("md5"))


def _matches_md5(path, original_md5, expected_size, cache, cache_key):
    # A sidecar gives no size, so then the md5 alone decides.
    if not path.is_file():
        return False
    file_stat = path.stat()
    if expected_size >= 0 and file_stat.st_size != expected_size:
        return False
    return cache.md5(path, cache_key, file_stat) == original_md5


def _promote(pck, s_path, relative_path, cache, stats, keep, status_callback):
    # StreamingAssets and Persistent share the data folder, so the pck and its .hash files move in one rename each, with no copy.
    # A pck that cannot move stays where the game put it, and cleanup keeps it.
    outcome = "updated" if s_path.is_file() else "promoted"
    try:
        s_path.parent.mkdir(parents=True, exist_ok=True)
        if s_path.exists():
            s_path.chmod(0o644)
        os.replace(pck, s_path)
    except OSError as e:
        keep.add(relative_path)
        logger.error(f"Failed to move {relative_path} into StreamingAssets: {e}")
        return
    try:
        sidecars = _sidecars_for_pck(pck.parent, pck.name)
        if sidecars:
            names = {h.name for h in sidecars}
            for stale in _sidecars_for_pck(s_path.parent, s_path.name):
                if stale.name not in names:
                    stale.unlink(missing_ok=True)
            for h in sidecars:
                os.replace(h, s_path.parent / h.name)
    except OSError as e:
        logger.error(f"Failed to move the .hash files of {relative_path}: {e}")
    cache.move(f"persistent/{relative_path}", f"streaming/{relative_path}")
    stats[outcome] += 1
    originals_moved.set()
    logger.info(f"Moved the original {relative_path} into StreamingAssets")
    if status_callback:
        status_callback(localized("Secured original: %1", relative_path))


def _count_kept_mod(stats, s_path, relative_path, status_callback):
    stats["kept_mod"] += 1
    if not s_path.is_file():
        stats["orphan"] += 1
        if status_callback:
            status_callback(localized("Warning: no original for modded %1", relative_path))


def written_overlays_path(game_id):
    return get_game_state_dir(game_id) / "written_overlays.json"


def load_written_overlays(game_id):
    try:
        return set(json.loads(written_overlays_path(game_id).read_text(encoding="utf-8")))
    except Exception:
        return set()


def overlays_left_in_game(game_id):
    _, persistent_root = get_game_audio_dirs(game_id)
    overlays_left = set()
    if persistent_root is None:
        return overlays_left
    for relative_path in load_written_overlays(game_id):
        overlay = persistent_root / relative_path
        if os.path.isfile(overlay) and not _sidecars_for_pck(overlay.parent, overlay.name):
            overlays_left.add(relative_path)
    return overlays_left


def _save_written_overlays(game_id, overlay_rels):
    try:
        written_overlays_path(game_id).write_text(json.dumps(sorted(overlay_rels), indent=2), encoding="utf-8")
    except Exception as e:
        logger.error(f"Failed to save the written overlays list: {e}")


def record_written_overlays(game_id, persistent_root: Path, written_paths):
    # Pcks XXAR rewrote outside the replacements (loop/volume and HIRC bank patches), so cleanup wipes them even without ground truth.
    game = get_game(game_id)
    overlay_rels = load_written_overlays(game_id)
    added = False
    for written_path in written_paths or ():
        written_path = Path(written_path)
        if game.is_protected_pck(written_path.name):
            continue
        try:
            overlay_rels.add(written_path.relative_to(persistent_root).as_posix())
            added = True
        except ValueError:
            continue
    if added:
        _save_written_overlays(game_id, overlay_rels)


def streaming_holds_original(streaming_root: Path, relative_path, originals, streaming_list):
    # A file the game's own list describes counts only once audio_version names it, or the game would download it again.
    if not (streaming_root / relative_path).is_file():
        return False
    listed = originals.get(relative_path)
    return listed is None or (streaming_list is not None and same_version(streaming_list.get(relative_path), listed))


def _register_streaming_originals(game, streaming_root, persistent_root, originals, streaming_list, cache):
    # A file of another version keeps its entry, and the game goes on with its own copy in Persistent.
    unnamed = {relative_path: listed for relative_path, listed in originals.items()
               if not game.is_protected_pck(Path(relative_path).name) and not same_version(streaming_list.get(relative_path), listed)}
    registered = {relative_path: listed for relative_path, listed in unnamed.items() if _matches_listed(streaming_root / relative_path, listed, cache, f"streaming/{relative_path}")}
    if not registered:
        return 0
    try:
        register_in_streaming_list(streaming_root, persistent_root, game, registered)
    except (OSError, ValueError) as e:
        logger.error(f"Failed to name {len(registered)} original(s) in audio_version: {e}")
        return 0
    logger.info(f"Named {len(registered)} StreamingAssets original(s) in audio_version")
    return len(registered)


def _ground_truth(manifest, sidecar_cache, pck, relative_path):
    # (original_md5, expected_size); size < 0 = unknown (sidecars carry no size).
    entry = manifest.get(relative_path)
    if entry:
        return entry
    folder = pck.parent
    if folder not in sidecar_cache:
        sidecar_cache[folder] = scan_sidecars(folder)
    md5_val = sidecar_cache[folder].get(pck.name)
    if md5_val:
        return (md5_val, -1)
    return (None, -1)


def promote_originals(game_id, streaming_root: Path, persistent_root: Path, modded_keys, status_callback=None, manifest=None, progress_callback=None):
    # Returns (stats, keep); rels in keep must never be deleted by cleanup.
    stats = {"promoted": 0, "updated": 0, "kept_mod": 0, "orphan": 0, "conflict": 0, "registered": 0}
    keep = set()
    if not persistent_root.is_dir():
        return stats, keep

    game = get_game(game_id)
    # Pck keys come in both shapes: folder-qualified keys match the rel, bare keys match the name.
    modded_rels = set()
    modded_basenames = set()
    for key in (modded_keys or ()):
        key = str(key)
        (modded_rels if "/" in key else modded_basenames).add(key)
    cache = _DigestCache(get_game_state_dir(game_id))
    if manifest is None:
        manifest = load_manifest_md5s(streaming_root)
    sidecar_cache = {}
    originals = current_originals(persistent_root, game)
    streaming_list = streaming_entries(streaming_root, game)

    pcks = list(persistent_root.rglob("*.pck"))
    for position, pck in enumerate(pcks):
        if progress_callback:
            progress_callback(position, len(pcks))
        if game.is_protected_pck(pck.name):
            continue
        try:
            relative_path = pck.relative_to(persistent_root).as_posix()
            file_stat = pck.stat()
        except (ValueError, OSError):
            continue
        s_path = streaming_root / relative_path

        listed = originals.get(relative_path)
        if listed:
            # Without audio_version the game would not look for it there, so it then stays where the game put it.
            if not _matches_listed(pck, listed, cache, f"persistent/{relative_path}"):
                _count_kept_mod(stats, s_path, relative_path, status_callback)
            elif streaming_list is None:
                keep.add(relative_path)
            elif not _matches_listed(s_path, listed, cache, f"streaming/{relative_path}"):
                _promote(pck, s_path, relative_path, cache, stats, keep, status_callback)
            continue

        original_md5, expected_size = _ground_truth(manifest, sidecar_cache, pck, relative_path)
        if original_md5:
            if not _matches_md5(pck, original_md5, expected_size, cache, f"persistent/{relative_path}"):
                _count_kept_mod(stats, s_path, relative_path, status_callback)
            elif not _matches_md5(s_path, original_md5, expected_size, cache, f"streaming/{relative_path}"):
                _promote(pck, s_path, relative_path, cache, stats, keep, status_callback)
            continue

        if relative_path in modded_rels or pck.name in modded_basenames:
            _count_kept_mod(stats, s_path, relative_path, status_callback)
            continue
        if manifest:
            # A non-empty manifest lists every original under this root: an unlisted pck is not game data.
            # Never adopt it into StreamingAssets; the misplaced-copy sweep handles our own leftovers.
            keep.add(relative_path)
            stats["conflict"] += 1
            logger.warning(f"{relative_path} has no manifest entry; not promoting")
            continue
        if not s_path.is_file():
            # Without ground truth a pck only fills a gap in StreamingAssets, never replaces a file there.
            _promote(pck, s_path, relative_path, cache, stats, keep, status_callback)
            continue
        try:
            s_st = s_path.stat()
            same = (s_st.st_size == file_stat.st_size
                    and cache.md5(s_path, f"streaming/{relative_path}", s_st)
                    == cache.md5(pck, f"persistent/{relative_path}", file_stat))
        except OSError:
            same = False
        if not same:
            stats["conflict"] += 1
            keep.add(relative_path)
            logger.warning(f"{relative_path} differs from StreamingAssets "
                f"and has no ground truth; leaving both in place")

    if streaming_list is not None:
        stats["registered"] = _register_streaming_originals(game, streaming_root, persistent_root, originals, streaming_list, cache)
    cache.save()
    return stats, keep


def cleanup_persistent_overlay(game_id, streaming_root, persistent_root: Path, modded_keys, status_callback=None, progress_callback=None):
    # Sweep misplaced copies -> promote -> wipe overlay where the fallback exists -> restore protected backups -> drop what the game no longer has.
    streaming_root = Path(streaming_root)
    result = {"promoted": 0, "updated": 0, "kept_mod": 0, "orphan": 0, "conflict": 0, "registered": 0,
              "deleted": 0, "kept": 0, "sidecars_moved": 0, "override_restored": 0}
    if not persistent_root.is_dir():
        return result

    manifest = load_manifest_md5s(streaming_root)
    written_overlays = load_written_overlays(game_id)
    stats, keep = promote_originals(
        game_id, streaming_root, persistent_root, set(modded_keys or ()) | written_overlays, status_callback, manifest, progress_callback
    )
    result.update(stats)

    game = get_game(game_id)
    originals = current_originals(persistent_root, game)
    streaming_list = streaming_entries(streaming_root, game)
    for pck in persistent_root.rglob("*.pck"):
        if game.is_protected_pck(pck.name):
            continue
        try:
            relative_path = pck.relative_to(persistent_root).as_posix()
        except ValueError:
            continue
        if relative_path in keep or not streaming_holds_original(streaming_root, relative_path, originals, streaming_list):
            result["kept"] += 1
            continue
        try:
            pck.chmod(0o644)
            pck.unlink()
            result["deleted"] += 1
        except Exception as e:
            logger.error(f"Failed to delete {relative_path}: {e}")
            continue
        result["sidecars_moved"] += reunite_sidecars((streaming_root / relative_path).parent, pck.parent, pck.name)

    if written_overlays:
        _save_written_overlays(game_id, {relative_path for relative_path in written_overlays if (persistent_root / relative_path).is_file()})

    try:
        result["override_restored"] = restore_override_pck_backups(persistent_root, get_game(game_id))
    except Exception as e:
        logger.error(f"Failed to restore override backups: {e}")

    listed_md5_by_path = {}
    for list_path in persistent_root.glob("AudioV_*.bytes"):
        if list_path.stem != f"AudioV_{_md5(list_path)}":
            continue
        for line in list_path.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            listed_md5_by_path[entry["Path"]] = entry["Md5"]
    same_version = all(listed_md5_by_path.get(path) == original_md5 for path, (original_md5, _) in manifest.items())
    if manifest and same_version:
        listed_folders = {Path(path).parent for path in listed_md5_by_path}
        for folder in listed_folders:
            for pck_name in scan_sidecars(streaming_root / folder):
                outdated_pck = streaming_root / folder / pck_name
                relative_path = outdated_pck.relative_to(streaming_root).as_posix()
                if relative_path in listed_md5_by_path:
                    continue
                outdated_pck.unlink(missing_ok=True)
                for sidecar in _sidecars_for_pck(outdated_pck.parent, pck_name):
                    sidecar.unlink()
                originals_moved.set()
                logger.info(f"Removed {relative_path}, which the game no longer has")

    return result
