# One-shot folder migrations between XXAR versions.

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

from src.system.subprocess_utils import IS_WINDOWS

RETRY_COUNT = 3
RETRY_SLEEP_SECONDS = 0.5
LOCK_STALE_SECONDS = 30 * 60


def _appdata_xxar() -> Path | None:
    if not IS_WINDOWS:
        return None
    base = os.environ.get("APPDATA")
    if not base:
        return None
    return Path(base) / "XXAR"


def _localappdata_xxar() -> Path | None:
    if not IS_WINDOWS:
        return None
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    return Path(base) / "XXAR"


_log_path: Path | None = None


def _resolve_log_path() -> Path | None:
    base = _localappdata_xxar()
    if base is None:
        return None
    log_dir = base / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return log_dir / "migration.log"


def _log(message: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [XXAR migration] {message}\n"
    try:
        sys.stderr.write(line)
    except Exception:
        pass
    if _log_path is None:
        return
    try:
        with open(_log_path, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def _has_files(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        for p in path.rglob("*"):
            if p.is_file():
                return True
    except OSError:
        pass
    return False


def _try_acquire_lock(base: Path) -> tuple[Path, int] | None:
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    lock_path = base / ".migration.lock"
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, str(os.getpid()).encode("utf-8"))
        except OSError:
            pass
        return (lock_path, fd)
    except FileExistsError:
        try:
            age = time.time() - lock_path.stat().st_mtime
        except OSError:
            return None
        if age > LOCK_STALE_SECONDS:
            _log(f"Reclaiming stale lock {lock_path} (age {age:.0f}s)")
            try:
                lock_path.unlink()
            except OSError:
                return None
            return _try_acquire_lock(base)
        _log("Another migration appears to be in progress, skipping this run")
        return None
    except OSError as e:
        _log(f"Could not acquire migration lock: {e}")
        return None


def _release_lock(lock: tuple[Path, int]) -> None:
    path, fd = lock
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        path.unlink()
    except OSError:
        pass


def _copy_one(src_file: Path, dst_file: Path) -> bool:
    last_err: Exception | None = None
    for attempt in range(RETRY_COUNT):
        try:
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src_file), str(dst_file))
            return True
        except OSError as e:
            last_err = e
            if attempt < RETRY_COUNT - 1:
                time.sleep(RETRY_SLEEP_SECONDS * (attempt + 1))
    _log(f"  failed to copy {src_file.name}: {last_err}")
    return False


def _per_file_copy(src: Path, dst: Path) -> int:
    # Copy src->dst skipping same-size files; returns failed count (0 = success).
    try:
        src_files = [p for p in src.rglob("*") if p.is_file()]
    except OSError as e:
        _log(f"  enumeration of {src} failed: {e}")
        return -1

    copied = 0
    skipped = 0
    failed = 0

    for src_file in src_files:
        try:
            rel = src_file.relative_to(src)
        except ValueError:
            failed += 1
            continue
        dst_file = dst / rel

        if dst_file.exists():
            try:
                if dst_file.stat().st_size == src_file.stat().st_size:
                    skipped += 1
                    continue
            except OSError:
                pass

        if _copy_one(src_file, dst_file):
            copied += 1
        else:
            failed += 1

    _log(f"  per-file: copied={copied} skipped={skipped} failed={failed}")
    return failed


def _migrate_dir(src: Path, dst: Path) -> None:
    if not src.exists():
        return

    _log(f"Migrating {src} -> {dst}")

    if dst.exists() and _has_files(dst):
        _log("  destination has files, resuming with per-file copy")
        if _per_file_copy(src, dst) == 0:
            try:
                shutil.rmtree(str(src))
                _log(f"  removed source {src} after successful resume")
            except OSError as e:
                _log(f"  copy ok but rmtree {src} failed: {e}")
        return

    try:
        if dst.exists():
            shutil.rmtree(str(dst))
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        _log("  atomic move ok")
        return
    except OSError as e:
        _log(f"  atomic move failed: {e} (falling back to per-file copy)")

    failed = _per_file_copy(src, dst)
    if failed == 0:
        try:
            shutil.rmtree(str(src))
            _log(f"  removed source {src} after fallback copy")
        except OSError as e:
            _log(f"  copy ok but rmtree {src} failed: {e}")
    else:
        _log(f"  leaving {src} for retry next run ({failed} files failed)")


def _delete_dir(path: Path) -> None:
    if not path.exists():
        return
    try:
        shutil.rmtree(str(path), ignore_errors=True)
        _log(f"Removed stale {path}")
    except OSError as e:
        _log(f"Could not remove {path}: {e}")


def _delete_file(path: Path) -> None:
    if not path.exists():
        return
    try:
        path.unlink()
        _log(f"Removed stale {path}")
    except OSError as e:
        _log(f"Could not remove {path}: {e}")


def _drop_wwise_tools() -> None:
    # XXAR now writes WEMs itself, so the Wwise it downloaded and its per-version project copies are dead weight.
    if IS_WINDOWS:
        local_data = _localappdata_xxar()
    else:
        local_data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "XXAR"
    if local_data is None:
        return
    for name in ("wwise", "wwise_project"):
        _delete_dir(local_data / "tools" / name)


def _read_selected_game(roaming: Path) -> str:
    settings_path = roaming / "settings.json"
    try:
        with open(settings_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        sel = data.get("selected_game")
        if isinstance(sel, str) and sel:
            return sel
    except (OSError, ValueError) as e:
        _log(f"  could not read settings.json ({e}); defaulting selected_game=zzz")
    return "zzz"


def _migrate_legacy_mod_config(legacy: Path, target: Path, game: str) -> None:
    if not legacy.exists():
        return
    if target.exists():
        _log(f"  mod_config.json: target {target} already exists, leaving legacy in place")
        return
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(legacy), str(target))
        _log(f"  moved legacy mod_config.json -> games/{game}/")
    except OSError as e:
        _log(f"  failed to move mod_config.json: {e}")


def _migrate_legacy_mod_tracker(legacy: Path, target: Path, game: str, roaming: Path) -> None:
    # Move mod_tracker.json to games/<game>/, rewriting wem_path from Local to Roaming to follow the games/ move.
    if not legacy.exists():
        return
    if target.exists():
        _log(f"  mod_tracker.json: target {target} already exists, leaving legacy in place")
        return

    try:
        with open(legacy, "r", encoding="utf-8") as f:
            tracker = json.load(f)
    except (OSError, ValueError) as e:
        _log(f"  failed to read legacy mod_tracker.json: {e}")
        return

    local_xxar = _localappdata_xxar()
    rewritten = 0
    if local_xxar is not None and isinstance(tracker, dict):
        local_games_prefix = str(local_xxar / "games")
        roaming_games_prefix = str(roaming / "games")
        for files in tracker.values():
            if not isinstance(files, dict):
                continue
            for info in files.values():
                if not isinstance(info, dict):
                    continue
                wem_path = info.get("wem_path")
                if not isinstance(wem_path, str):
                    continue
                # case-insensitive: Windows path casing varies
                if wem_path.lower().startswith(local_games_prefix.lower()):
                    info["wem_path"] = roaming_games_prefix + wem_path[len(local_games_prefix):]
                    rewritten += 1

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(tracker, f, indent=2)
    except OSError as e:
        _log(f"  failed to write target mod_tracker.json: {e}")
        return

    try:
        legacy.unlink()
    except OSError as e:
        _log(f"  wrote target mod_tracker.json but could not remove legacy {legacy}: {e}")
        return

    _log(f"  moved legacy mod_tracker.json -> games/{game}/ (rewrote {rewritten} wem_path values)")


def _migrate_legacy_mod_state(roaming: Path) -> None:
    legacy_config = roaming / "mod_config.json"
    legacy_tracker = roaming / "mod_tracker.json"
    if not legacy_config.exists() and not legacy_tracker.exists():
        return

    selected_game = _read_selected_game(roaming)
    target_dir = roaming / "games" / selected_game
    _log(f"Relocating legacy mod state to games/{selected_game}/")

    _migrate_legacy_mod_config(legacy_config, target_dir / "mod_config.json", selected_game)
    _migrate_legacy_mod_tracker(legacy_tracker, target_dir / "mod_tracker.json", selected_game, roaming)


def _write_json_atomically(path: Path, data) -> None:
    # The file is replaced only once whole, as save_settings does, which this module cannot import before the migrations.
    partial = path.with_name(path.name + ".xxar-partial")
    partial.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(partial, path)


def _with_moved_paths(value, moved_prefixes):
    # Rewrites every string that starts inside a moved folder, dictionary keys included.
    if isinstance(value, dict):
        return {_with_moved_paths(key, moved_prefixes): _with_moved_paths(item, moved_prefixes) for key, item in value.items()}
    if isinstance(value, list):
        return [_with_moved_paths(item, moved_prefixes) for item in value]
    if isinstance(value, str):
        lowered = value.lower()
        for old_prefix, new_prefix in moved_prefixes:
            old_lower = old_prefix.lower()
            if lowered.startswith(old_lower) and lowered[len(old_lower):len(old_lower) + 1] in ("", "\\", "/"):
                return new_prefix + value[len(old_prefix):]
    return value


def _rename_genshin_to_gi() -> None:
    # Genshin's game id went from genshin to gi, so its folders, its caches and its settings keys follow.
    # The paths saved inside its JSON files and the settings that point into the moved folders are rewritten too.
    if IS_WINDOWS:
        config_dir = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "XXAR"
        data_dir = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "XXAR"
    else:
        config_dir = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "XXAR"
        data_dir = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "XXAR"

    moved_prefixes = []
    for old_dir, new_dir in ((config_dir / "games" / "genshin", config_dir / "games" / "gi"), (data_dir / "state" / "genshin", data_dir / "state" / "gi")):
        if old_dir.exists():
            _migrate_dir(old_dir, new_dir)
            moved_prefixes.append((str(old_dir), str(new_dir)))

    caches = data_dir / "cache"
    for old_cache, new_cache in (
        (caches / "hirc_editor" / "genshin_library.json", caches / "hirc_editor" / "gi_library.json"),
        (caches / "hirc_editor" / "peaks" / "genshin", caches / "hirc_editor" / "peaks" / "gi"),
    ):
        if not old_cache.exists():
            continue
        if new_cache.exists() and old_cache.is_dir():
            _delete_dir(old_cache)
            continue
        if new_cache.exists():
            _delete_file(old_cache)
            continue
        try:
            old_cache.rename(new_cache)
            _log(f"Renamed cache {old_cache.name} -> {new_cache.name}")
        except OSError as e:
            _log(f"Could not rename cache {old_cache}: {e}")

    for _, new_dir in moved_prefixes:
        for json_path in Path(new_dir).rglob("*.json"):
            try:
                text = json_path.read_text(encoding="utf-8-sig")
                if "genshin" not in text.lower():
                    continue
                data = json.loads(text)
                moved = _with_moved_paths(data, moved_prefixes)
                if moved != data:
                    _write_json_atomically(json_path, moved)
                    _log(f"  rewrote the paths inside {json_path}")
            except (OSError, ValueError) as e:
                _log(f"  could not rewrite the paths inside {json_path}: {e}")

    settings_path = config_dir / "settings.json"
    if not settings_path.exists():
        return
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        _log(f"Could not read settings.json to rename the genshin keys: {e}")
        return
    if not isinstance(settings, dict):
        return
    renamed = _with_moved_paths(settings, moved_prefixes)
    if renamed.get("selected_game") == "genshin":
        renamed["selected_game"] = "gi"
    # A gi key the app already wrote wins over the genshin one it replaces.
    old_keys = [key for key in renamed if key.startswith("genshin_")]
    for old_key in old_keys:
        value = renamed.pop(old_key)
        renamed.setdefault("gi_" + old_key[len("genshin_"):], value)
    if renamed != settings:
        try:
            _write_json_atomically(settings_path, renamed)
            _log("Renamed the genshin settings to gi")
        except OSError as e:
            _log(f"Could not write settings.json with the gi keys: {e}")


def run_migrations() -> None:
    global _log_path

    _log_path = _resolve_log_path()
    _drop_wwise_tools()
    _migrate_old_layout()
    _rename_genshin_to_gi()


def _migrate_old_layout() -> None:
    appdata = _appdata_xxar()
    localappdata = _localappdata_xxar()
    if appdata is None or localappdata is None:
        return

    needs_migration = (
        (localappdata / "games").exists()
        or (appdata / "tools").exists()
        or (appdata / "temp").exists()
        or (localappdata / "XXAR").exists()
        or (localappdata / "launcher").exists()
        or (localappdata / "backup").exists()
        or (localappdata / "XXAR.lnk").exists()
        or (appdata / "mod_config.json").exists()
        or (appdata / "mod_tracker.json").exists()
    )
    if not needs_migration:
        return

    lock = _try_acquire_lock(localappdata)
    if lock is None:
        return

    try:
        # games/ : Local -> Roaming
        _migrate_dir(localappdata / "games", appdata / "games")

        # pre-0.8 top-level mod_config/tracker -> games/<active_game>/; run after games/ move so wem_paths resolve.
        _migrate_legacy_mod_state(appdata)

        # tools/ : Roaming -> Local
        _migrate_dir(appdata / "tools", localappdata / "tools")

        # temp/ : just delete the stale Roaming copy (lazy-recreated on demand).
        _delete_dir(appdata / "temp")

        # pre-0.8 Qt nested paths under %LOCALAPPDATA%\XXAR\XXAR\ (org+app both "XXAR"); only regenerable QML cache lives there.
        _delete_dir(localappdata / "XXAR")

        # backup/ -> state/ : the dir now holds only the small originals_index ledger; rename for honesty.
        _migrate_dir(localappdata / "backup", localappdata / "state")

        # launcher/ : folded into top-level cache/ + updates/. Its contents (QML cache, stale update
        # archives) all regenerate or re-download, so just drop the old tree.
        _delete_dir(localappdata / "launcher")

        # XXAR.lnk : install-root shortcut left by pre-0.9.x MSI installs; the installer no longer creates it.
        _delete_file(localappdata / "XXAR.lnk")
    finally:
        _release_lock(lock)
