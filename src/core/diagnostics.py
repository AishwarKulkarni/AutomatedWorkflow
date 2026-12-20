"""Privacy-safe local diagnostics for feature and task transitions."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path


def configure_debug_logging(data_dir: Path, *, console: bool = False) -> Path:
    """Write bounded debug logs locally and optionally mirror them to the terminal."""
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "notch-debug.log"
    logger = logging.getLogger("notch")
    logger.setLevel(logging.DEBUG)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s %(threadName)s %(name)s %(message)s"
    )
    if not any(isinstance(item, RotatingFileHandler) for item in logger.handlers):
        handler = RotatingFileHandler(path, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    if console and not any(item.name == "notch-console" for item in logger.handlers):
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(formatter)
        stream.set_name("notch-console")
        logger.addHandler(stream)
    logger.propagate = False
    return path


def event(area: str, event_name: str, **fields: str | int | bool) -> None:
    """Call with fixed event names and non-content metadata only."""
    details = " ".join(f"{key}={value}" for key, value in fields.items())
    logging.getLogger(f"notch.{area}").debug("%s %s", event_name, details)
