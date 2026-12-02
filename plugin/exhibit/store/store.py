"""Exhibit storage: which backend keeps the exhibits, and what every backend provides.

BACKEND picks it:
    "local"   store_local.py: files under ~/.exhibit (EXHIBIT_HOME)
    "remote"  store_remote.py: the database API (not written yet)

Both backends define every function in FUNCTIONS with the same parameters (a test checks), so the tool
and the rail work with either. This module puts the chosen backend's functions here, so callers use
store.load_meta(...) and never see which backend it is. What every backend shares comes from here and is
handed to the backend as it loads: ToolFailure, EXHIBIT_ID_RE, MAX_DATA_BYTES and LOCK.

The tool and the rail load this file by path once per process (see _load_store in exhibit_tool.py), so
they share one copy, lock included. Standard library only.
"""

from __future__ import annotations

import importlib.util
import re
import threading
from pathlib import Path
from types import ModuleType

BACKEND = "local"

# The functions every backend provides.
FUNCTIONS = (
    # exhibit records (meta.json)
    "exists", "load_meta", "save_meta", "save_new_exhibit", "list_metas", "ids_with_code", "code_in_use",
    "delete_exhibit",
    # versions
    "load_exhibit_html", "save_new_exhibit_html", "version_head",
    # saved data
    "load_exhibit_data", "save_new_data", "data_changed",
    # outlines
    "load_exhibit_outline", "save_new_exhibit_outline",
    # gallery pictures
    "load_exhibit_thumbnail", "update_exhibit_thumbnail",
    # gallery state (gallery.json)
    "load_gallery", "save_gallery",
)

# Held around every read-change-write of stored data (the tool's _store_lock).
LOCK = threading.RLock()

EXHIBIT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_DATA_BYTES = 1_000_000  # saved data per exhibit


class ToolFailure(Exception):
    """A failure the exhibit tool reports to the agent: an error_code and a message."""

    def __init__(self, error_code: str, error: str) -> None:
        super().__init__(error)
        self.error_code = error_code
        self.error = error


def load_backend(name: str) -> ModuleType:
    """A backend module (store_<name>.py), with what it shares from this module."""
    spec = importlib.util.spec_from_file_location(f"{__name__}_{name}", Path(__file__).resolve().parent / f"store_{name}.py")
    module = importlib.util.module_from_spec(spec)
    module.__dict__.update(ToolFailure=ToolFailure, EXHIBIT_ID_RE=EXHIBIT_ID_RE, MAX_DATA_BYTES=MAX_DATA_BYTES, LOCK=LOCK)
    spec.loader.exec_module(module)
    return module


backend = load_backend(BACKEND)
globals().update({name: getattr(backend, name) for name in FUNCTIONS})
