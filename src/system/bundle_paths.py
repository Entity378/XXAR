# Bundled resources live in different places depending on how XXAR was launched: resolve them through these helpers.

import sys
from pathlib import Path

# This branch is only reached in source mode; frozen builds set sys._MEIPASS.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def get_base_path():
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return _PROJECT_ROOT


def is_frozen() -> bool:
    return hasattr(sys, "_MEIPASS") or getattr(sys, "frozen", False)


def get_bundle_root() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def get_bundled_resources_dir() -> Path:
    root = get_bundle_root()
    if is_frozen():
        return root / "resources"
    return root / "src" / "resources"


def get_bundled_resource(*parts: str):
    # Existing path under resources/<parts...>, or None if it wasn't shipped.
    path = get_bundled_resources_dir().joinpath(*parts)
    return path if path.exists() else None
