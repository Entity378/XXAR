# Game files are written next to their target and replace it only once complete, since a cut write left a truncated pck.

import os
import shutil
import time
from contextlib import contextmanager
from pathlib import Path

from src.system.logger import get_logger

logger = get_logger(__name__)

# The suffix does not end in .pck, so neither the game nor XXAR's pck scans ever pick up a half-written file.
PARTIAL_SUFFIX = ".xxar-partial"
REPLACE_ATTEMPTS = 10
REPLACE_RETRY_SECONDS = 0.1


def partial_path(path) -> Path:
    path = Path(path)
    return path.with_name(path.name + PARTIAL_SUFFIX)


@contextmanager
def replaced_when_written(path):
    try:
        yield partial_path(path)
        replace_with_partial(path)
    finally:
        discard_partial(path)


def copy_file_atomically(source, target):
    with replaced_when_written(target) as partial:
        shutil.copy2(source, partial)


def remove_partial_files(root) -> int:
    root = Path(root)
    return sum(_remove(partial) for partial in root.rglob(f"*{PARTIAL_SUFFIX}"))


def replace_with_partial(path):
    # Windows refuses to replace a read-only file, and a reader such as an antivirus scan can hold the new file for a moment.
    path = Path(path)
    partial = partial_path(path)
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            if path.exists():
                path.chmod(0o644)
            os.replace(partial, path)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(REPLACE_RETRY_SECONDS)


def when_free(action, *args, **kwargs):
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            return action(*args, **kwargs)
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(REPLACE_RETRY_SECONDS)


def discard_partial(path) -> bool:
    return _remove(partial_path(path))


def _remove(path) -> bool:
    try:
        path.chmod(0o644)
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError as error:
        logger.warning(f"Could not remove {path}: {error}")
        return False
