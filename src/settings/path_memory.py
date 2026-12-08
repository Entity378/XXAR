from pathlib import Path

from src.settings.config_manager import load_settings, save_settings
from src.system.logger import get_logger

logger = get_logger(__name__)

_SETTINGS_KEY = "last_dirs"


def get_last_dir(key, fallback=None):
    if not key:
        return fallback or str(Path.home())
    last_dirs = load_settings().get(_SETTINGS_KEY, {})
    if not isinstance(last_dirs, dict):
        last_dirs = {}
    last = last_dirs.get(key, "")
    if last and Path(last).is_dir():
        return last
    return fallback or str(Path.home())


def save_last_dir(key, path):
    if not key or not path:
        return
    try:
        p = Path(path)
        directory = str(p if p.is_dir() else p.parent)
    except Exception:
        return
    settings = load_settings()
    last_dirs = settings.get(_SETTINGS_KEY, {})
    if not isinstance(last_dirs, dict):
        last_dirs = {}
    last_dirs[key] = directory
    settings[_SETTINGS_KEY] = last_dirs
    try:
        save_settings(settings)
    except OSError as e:
        logger.error(f"[PathMemory] Warning: Failed to write settings: {e}")
