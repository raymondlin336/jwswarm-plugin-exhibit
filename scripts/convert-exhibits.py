"""Convert exhibits from the older storage layout to the current one, backing each one up first.

    python scripts/convert-exhibits.py --newest 5          the 5 most recently changed old-layout exhibits
    python scripts/convert-exhibits.py <id> [<id> ...]     these exhibits
    --home <folder>                                        another store (default EXHIBIT_HOME, else ~/.exhibit)

Older layout (exhibits/<id>/):  meta.json with a "versions" list, v<n>.html, outline-v<n>.json
Current layout:                 meta.json without "versions", versions/<n>/page.html, meta.json, outline.json
data.json and the gallery pictures stay where they are. Each exhibit is copied to
<home>/backup-old-layout/<id>/ before it's changed. gallery.json is made once from tabs.json and ui.json
(both left in place). Exhibits left in the older layout don't show in the plugin until converted.
"""

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

VERSION_FILE = re.compile(r"^v(\d+)\.html$")


def old_layout(folder: Path) -> bool:
    return (folder / "meta.json").is_file() and not (folder / "versions").exists()


def convert(folder: Path, backup_root: Path) -> str:
    backup = backup_root / folder.name
    if backup.exists():
        return f"skipped {folder.name}: a backup already exists at {backup}"
    shutil.copytree(folder, backup)
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    records = {v["version"]: v for v in meta.get("versions") or [] if isinstance(v, dict) and "version" in v}
    numbers = sorted(int(m.group(1)) for p in folder.iterdir() if (m := VERSION_FILE.match(p.name)))
    for n in numbers:
        target = folder / "versions" / str(n)
        target.mkdir(parents=True)
        (folder / f"v{n}.html").rename(target / "page.html")
        (target / "meta.json").write_text(json.dumps({**records.get(n, {}), "version": n}, indent=1), encoding="utf-8")
        outline = folder / f"outline-v{n}.json"
        if outline.exists():
            outline.rename(target / "outline.json")
    meta.pop("versions", None)
    (folder / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return f"converted {folder.name}: {len(numbers)} version{'s' if len(numbers) != 1 else ''}"


def make_gallery(home: Path) -> str | None:
    if (home / "gallery.json").exists():
        return None
    read = lambda name: json.loads((home / name).read_text(encoding="utf-8")) if (home / name).is_file() else None
    tabs, ui = read("tabs.json"), read("ui.json") or {}
    gallery = {"pinned": ui.get("pinned") or [], "open": tabs if isinstance(tabs, list) else [],
               "panel_collapsed": bool(ui.get("panel_collapsed"))}
    (home / "gallery.json").write_text(json.dumps(gallery), encoding="utf-8")
    return "made gallery.json from tabs.json and ui.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ids", nargs="*", help="exhibit ids to convert")
    parser.add_argument("--newest", type=int, help="convert this many of the most recently changed old-layout exhibits")
    parser.add_argument("--home", help="the store's folder (default EXHIBIT_HOME, else ~/.exhibit)")
    args = parser.parse_args()
    home = Path(args.home or os.environ.get("EXHIBIT_HOME") or Path.home() / ".exhibit")
    root = home / "exhibits"
    if not root.is_dir():
        print(f"No exhibits at {root}")
        return 1
    if args.newest:
        old = [f for f in root.iterdir() if old_layout(f)]
        old.sort(key=lambda f: (f / "meta.json").stat().st_mtime, reverse=True)
        folders = old[:args.newest]
    elif args.ids:
        folders = [root / i for i in args.ids]
    else:
        parser.error("give exhibit ids or --newest N")
    backup_root = home / "backup-old-layout"
    for folder in folders:
        if not old_layout(folder):
            print(f"skipped {folder.name}: not an exhibit in the older layout")
            continue
        print(convert(folder, backup_root))
    note = make_gallery(home)
    if note:
        print(note)
    return 0


if __name__ == "__main__":
    sys.exit(main())
