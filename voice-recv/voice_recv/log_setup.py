"""Stdlib logging config. JSON-ish single-line format that's grep-friendly."""

from __future__ import annotations

import logging
import sys


_FORMAT = "%(asctime)s %(levelname)-5s %(name)s | %(message)s"
_DATEFMT = "%Y-%m-%dT%H:%M:%S"


def setup(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(_FORMAT, datefmt=_DATEFMT))

    root = logging.getLogger()
    root.setLevel(level.upper())
    # Avoid double-handlers on uvicorn reload / repeated setup.
    root.handlers.clear()
    root.addHandler(handler)

    # Uvicorn installs its own handlers; align them with ours.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        log = logging.getLogger(name)
        log.handlers.clear()
        log.propagate = True
