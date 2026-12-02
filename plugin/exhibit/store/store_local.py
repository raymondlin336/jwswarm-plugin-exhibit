"""Exhibit storage, local backend: files under EXHIBIT_HOME (default ~/.exhibit). Picked in store.py.

Only plain reads and writes live here. The rules (ids, titles, version numbers, page checks) stay in the
tool. store_remote.py has the same functions for the database API.

    exhibits/<id>/meta.json                 the exhibit's record: id, title, summary, view, created, updated, chat
    exhibits/<id>/data.json                 what the page saved (window.exhibit, Edit data), shared by all versions
    exhibits/<id>/picture-v<n>-<light|dark>-<build>.png   gallery pictures; build is a hash of the plugin build
    exhibits/<id>/versions/<n>/page.html    each version's page
    exhibits/<id>/versions/<n>/meta.json    the version's record: number, created, chat, kind
    exhibits/<id>/versions/<n>/outline.json the version's slides and pages, with the build that laid it out
    gallery.json                            pinned exhibits, the exhibits open in the rail, the collapsed panel

A version folder is created once and never replaced. An exhibit folder without versions/ is in the older
layout (v<n>.html, outline-v<n>.json and the versions list in meta.json) and is left out until
scripts/convert-exhibits.py converts it.

ToolFailure, EXHIBIT_ID_RE, MAX_DATA_BYTES and LOCK are given by store.py when it loads this file.
Standard library only.
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- files


def _home() -> Path:
    return Path(os.environ.get("EXHIBIT_HOME") or (Path.home() / ".exhibit"))


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _exhibits_root() -> Path:
    return _home() / "exhibits"


def _exhibit_dir(exhibit_id: Any) -> Path:
    if not isinstance(exhibit_id, str) or not EXHIBIT_ID_RE.match(exhibit_id):
        raise ToolFailure("invalid_exhibit_id", "exhibit_id must be an id returned by the exhibit tool.")
    return _exhibits_root() / exhibit_id


def _version_dir(exhibit_id: str, version: int) -> Path:
    return _exhibit_dir(exhibit_id) / "versions" / str(version)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- exhibit records (meta.json)


def _is_exhibit(folder: Path) -> bool:
    return (folder / "meta.json").is_file() and (folder / "versions").is_dir()


def exists(exhibit_id: Any) -> bool:
    """Whether there is an exhibit with this id."""
    return (isinstance(exhibit_id, str) and EXHIBIT_ID_RE.match(exhibit_id) is not None
            and _is_exhibit(_exhibits_root() / exhibit_id))


def _versions(folder: Path) -> list[dict[str, Any]]:
    """The records of an exhibit's versions, oldest first."""
    found = []
    try:
        names = [p.name for p in (folder / "versions").iterdir() if p.name.isdigit()]
    except OSError:
        return []
    for number in sorted(int(n) for n in names):
        record = _read_json(folder / "versions" / str(number) / "meta.json")
        if isinstance(record, dict):
            found.append({**record, "version": number})
    return found


def _with_versions(folder: Path, meta: Any) -> dict[str, Any] | None:
    if not isinstance(meta, dict):
        return None
    return {**meta, "versions": _versions(folder)}


def load_meta(exhibit_id: Any) -> dict[str, Any]:
    """The exhibit's record, with "versions": its versions' records, oldest first."""
    folder = _exhibit_dir(exhibit_id)
    meta = _with_versions(folder, _read_json(folder / "meta.json")) if _is_exhibit(folder) else None
    if meta is None:
        raise ToolFailure("exhibit_not_found", f"No exhibit with id {exhibit_id}. To make a new exhibit, leave exhibit_id out; "
                          "the tool creates the id. To find an existing one, use action list.")
    return meta


def save_meta(meta: dict[str, Any]) -> None:
    """Save the exhibit's own record. Its "versions" aren't kept here: each version keeps its own record."""
    _atomic_write(_exhibit_dir(meta["id"]) / "meta.json",
                  json.dumps({k: v for k, v in meta.items() if k != "versions"}, indent=1))


def save_new_exhibit(meta: dict[str, Any], page: str) -> None:
    """Store a new exhibit: its first version (page and record), then its own record, so a record never lacks
    its page."""
    save_new_exhibit_html(meta["id"], 1, page, meta["versions"][0])
    save_meta(meta)


def list_metas() -> list[dict[str, Any]]:
    """Every exhibit's record (with its versions), newest created first. Unreadable records are skipped."""
    root = _exhibits_root()
    exhibits = []
    if root.is_dir():
        for folder in root.iterdir():
            if _is_exhibit(folder):
                meta = _with_versions(folder, _read_json(folder / "meta.json"))
                if meta is not None:
                    exhibits.append(meta)
    exhibits.sort(key=lambda m: m.get("created", ""), reverse=True)  # newest first
    return exhibits


def ids_with_code(code: str) -> list[str]:
    """Ids of the exhibits whose id ends in this short code, most recently changed first.

    New codes are unique; more than one match only happens with exhibits made before 0.2.2.
    """
    root = _exhibits_root()
    found = [f for f in root.glob(f"*-{code.lower()}") if _is_exhibit(f)] if root.is_dir() else []
    found.sort(key=lambda f: (f / "meta.json").stat().st_mtime, reverse=True)
    return [f.name for f in found]


def code_in_use(code: str) -> bool:
    """Whether any exhibit folder (even one without a record) ends in this short code."""
    root = _exhibits_root()
    return root.is_dir() and any(root.glob(f"*-{code}"))


def delete_exhibit(exhibit_id: str) -> None:
    """Remove the exhibit and everything kept for it."""
    shutil.rmtree(_exhibit_dir(exhibit_id))


# ---------------------------------------------------------------- versions (versions/<n>/)


def load_exhibit_html(exhibit_id: str, version: int) -> str:
    return (_version_dir(exhibit_id, version) / "page.html").read_text(encoding="utf-8")


def save_new_exhibit_html(exhibit_id: str, version: int, page: str, record: dict[str, Any]) -> None:
    """Create a version: its folder, page and record. Refused (FileExistsError) if the version exists:
    a version is never replaced."""
    folder = _version_dir(exhibit_id, version)
    folder.parent.mkdir(parents=True, exist_ok=True)
    folder.mkdir()
    _atomic_write(folder / "page.html", page)
    _atomic_write(folder / "meta.json", json.dumps({**record, "version": version}, indent=1))


def version_head(exhibit_id: str, version: int, size: int) -> tuple[float, str]:
    """When a version's page was written and its first size bytes, for reading tags near the top without
    loading the whole page. Raises OSError if there's no such page."""
    path = _version_dir(exhibit_id, version) / "page.html"
    stamp = path.stat().st_mtime
    with open(path, "rb") as handle:
        return stamp, handle.read(size).decode("utf-8", "ignore")


# ---------------------------------------------------------------- saved data (data.json)


def load_exhibit_data(exhibit_id: str) -> dict[str, Any]:
    try:
        return json.loads((_exhibit_dir(exhibit_id) / "data.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def save_new_data(exhibit_id: str, op: Any, key: Any = None, value: Any = None) -> dict[str, Any]:
    """Change the saved data: set a key's value, delete a key, or clear it all (op set, delete or clear).
    Returns the data as saved. Nothing is saved if the data would be over MAX_DATA_BYTES."""
    with LOCK:
        data = load_exhibit_data(exhibit_id)
        if op == "set":
            data[key] = value
        elif op == "delete":
            data.pop(key, None)
        elif op == "clear":
            data = {}
        else:
            raise ToolFailure("invalid_input", "op must be set, delete or clear.")
        text = json.dumps(data, ensure_ascii=False)
        if len(text.encode("utf-8")) > MAX_DATA_BYTES:
            raise ToolFailure("too_large", "Saved data for this exhibit would be over 1 MB.")
        _atomic_write(_exhibit_dir(exhibit_id) / "data.json", text)
        return data


def data_changed(exhibit_id: str) -> float | None:
    """When the saved data last changed (a timestamp), or None if nothing was ever saved."""
    try:
        return (_exhibit_dir(exhibit_id) / "data.json").stat().st_mtime
    except OSError:
        return None


# ---------------------------------------------------------------- outlines (versions/<n>/outline.json)


def load_exhibit_outline(exhibit_id: str, version: int) -> Any:
    """The stored {"build", "outline"} of a version as saved, or None if there's none or it can't be read."""
    return _read_json(_version_dir(exhibit_id, version) / "outline.json")


def save_new_exhibit_outline(exhibit_id: str, version: int, record: dict[str, Any]) -> None:
    (_version_dir(exhibit_id, version) / "outline.json").write_text(json.dumps(record), encoding="utf-8")


# ---------------------------------------------------------------- gallery pictures (picture-v<n>-*.png)


def _pictures(exhibit_id: str, version: int, dark: bool) -> list[Path]:
    return list(_exhibit_dir(exhibit_id).glob(f"picture-v{version}-{'dark' if dark else 'light'}-*.png"))


def load_exhibit_thumbnail(exhibit_id: str, version: int, dark: bool) -> dict[str, Any] | None:
    """The newest picture kept of a version in a colour scheme, whatever build made it:
    {"png": bytes, "build": the build that made it, "made": when (a timestamp)}, or None if there's none."""
    kept = []
    for path in _pictures(exhibit_id, version, dark):
        try:
            kept.append((path.stat().st_mtime, path))
        except OSError:
            pass
    if not kept:
        return None
    made, path = max(kept)
    try:
        png = path.read_bytes()
    except OSError:
        return None
    return {"png": png, "build": path.stem.rsplit("-", 1)[-1], "made": made}


def update_exhibit_thumbnail(exhibit_id: str, version: int, dark: bool, build: str, png: bytes) -> None:
    """Keep a new picture of a version in a colour scheme, made by this build, in place of the older ones
    (removed after it's written: an older one may be on show until then)."""
    path = _exhibit_dir(exhibit_id) / f"picture-v{version}-{'dark' if dark else 'light'}-{build}.png"
    _atomic_write_bytes(path, png)
    for old in _pictures(exhibit_id, version, dark):
        if old != path:
            try:
                old.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------- gallery state (gallery.json)


def load_gallery() -> dict[str, Any]:
    """{"pinned": [...], "open": [...], "panel_collapsed": bool} as stored (the tool checks the ids), {} if none."""
    state = _read_json(_home() / "gallery.json")
    return state if isinstance(state, dict) else {}


def save_gallery(state: dict[str, Any]) -> None:
    _atomic_write(_home() / "gallery.json", json.dumps(state))
