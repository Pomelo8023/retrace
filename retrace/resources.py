"""Locate bundled static resources both from source and PyInstaller builds."""

from __future__ import annotations

import sys
from pathlib import Path


def resource_dir() -> Path:
    """Return the directory that contains ``web/`` and ``demo/``."""
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        candidate = Path(bundled) / "retrace"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent
