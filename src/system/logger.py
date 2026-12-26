from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

_LOG_FORMAT = "%(asctime)s.%(msecs)03d [%(levelname)s] %(name)s: %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logging(log_dir: Path, level: str | int | None = None) -> None:
    if level is None:
        level = os.environ.get("XXAR_LOG_LEVEL", "INFO").upper()
    if isinstance(level, str):
        level = getattr(logging, level, logging.INFO)

    root = logging.getLogger("xxar")
    root.setLevel(level)
    root.propagate = False

    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)

    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "xxar.log"
        file_handler = RotatingFileHandler(
            str(log_file), maxBytes=5 * 1024 * 1024, backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except Exception as e:
        # Fall back to stderr-only if the log dir is unwritable.
        if sys.stderr:
            sys.stderr.write(f"[xxar.logger] file handler setup failed: {e}\n")

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    root.addHandler(stream_handler)


def get_logger(name: str) -> logging.Logger:
    if name == "__main__" or not name:
        return logging.getLogger("xxar")
    return logging.getLogger(f"xxar.{name}")
