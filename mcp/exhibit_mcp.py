"""Exhibit as an MCP server for LibreChat (benchmark use).

Serves two tools over streamable HTTP:
- `exhibit`: Exhibit's own tool (plugin/exhibit/tools/exhibit_tool.py in this repo), loaded unchanged.
  Same name, description and input schema as in WorkSwarm.
- `skill_tool`: returns Exhibit's SKILL.md for skill_name "exhibit", like WorkSwarm's skill_tool.

Exhibit's ask rail (rails/exhibit_ask_rail.py) is WorkSwarm-only, so its guards are redone here with its own texts:
- show/preset are refused with [LOAD_SKILL] until skill_tool "exhibit" was called in this chat
- a new show is refused with [CHOOSE_PRESET] until preset was called in this chat
- preset always runs as "freeform": in the WorkSwarm benchmark the runner answers the preset dialog with Freeform
- the same failing call is refused with [STOP_RETRYING] after 3 failures
- a show with no page after a saved .html is filled in with that file (the rail does this too)
Delete confirmation and the send_file guard aren't needed.

- `write_file`: WorkSwarm's write_file (same description), so long pages can go as html_file like in WorkSwarm.
  Files land in ~/.exhibit-lc-files/<conversation>/<file name>, whatever folder the model names; the result
  gives the real path, and an html_file with the model's own path is mapped to it.

The chat is identified by the X-Conversation header, which LibreChat fills from {{LIBRECHAT_BODY_CONVERSATIONID}};
it is passed to Exhibit as the session id, so each exhibit records which LibreChat conversation made it.

Run: python mcp/exhibit_mcp.py [--port 8897]   (pip install -r mcp/requirements.txt)
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import sys
import types
from pathlib import Path
from typing import Any

EXHIBIT = Path(os.environ.get("EXHIBIT_PLUGIN") or Path(__file__).resolve().parent.parent / "plugin" / "exhibit")
TOOL_FILE = EXHIBIT / "tools" / "exhibit_tool.py"
SKILL_FILE = EXHIBIT / "skills" / "exhibit" / "SKILL.md"
RAIL_FILE = EXHIBIT / "rails" / "exhibit_ask_rail.py"


def _stub_openjiuwen() -> None:
    """exhibit_tool.py only needs Tool and ToolCard from openjiuwen: plain holders are enough."""
    class ToolCard:
        def __init__(self, **kw: Any) -> None:
            self.__dict__.update(kw)

    class Tool:
        def __init__(self, card: ToolCard) -> None:
            self.card = card

    names = ["openjiuwen", "openjiuwen.core", "openjiuwen.core.foundation", "openjiuwen.core.foundation.tool"]
    for name in names:
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["openjiuwen.core.foundation.tool"].Tool = Tool
    sys.modules["openjiuwen.core.foundation.tool"].ToolCard = ToolCard


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _rail_texts() -> dict[str, str]:
    """The guard texts, read from the ask rail's source without importing it (it needs WorkSwarm)."""
    import ast
    tree = ast.parse(RAIL_FILE.read_text(encoding="utf-8"))
    wanted = {"_LOAD_SKILL", "_CHOOSE_PRESET", "_STOP_LOOP", "_MAX_SAME_FAILURES"}
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and getattr(node.targets[0], "id", None) in wanted:
            out[node.targets[0].id] = ast.literal_eval(node.value)
    return out


_stub_openjiuwen()
tool_mod = _load("exhibit_tool", TOOL_FILE)
EXHIBIT_TOOL = tool_mod.ExhibitTool()
TEXTS = _rail_texts()
SKILL = SKILL_FILE.read_text(encoding="utf-8")
GATES: dict[str, dict] = {}  # per conversation: skill_loaded, preset, failures, saved_page
FILES = Path(os.environ.get("EXHIBIT_LC_FILES") or Path.home() / ".exhibit-lc-files")
WRITE_FILE_DESCRIPTION = (
    "Writes a file to the local filesystem.\n\nUsage:\n- This tool will overwrite the existing file if there is one at "
    "the provided path.\n- If this is an existing file, you MUST use read_file first to read the file's contents. This "
    "tool will fail if you did not read the file first.\n- Prefer edit_file for modifying existing files; it only sends "
    "the diff. Only use write_file to create new files or for complete rewrites.\n- NEVER create documentation files "
    "(*.md) or README files unless explicitly requested by the User.")
WRITE_FILE_SCHEMA = {
    "type": "object",
    "properties": {"file_path": {"type": "string", "description": "Absolute path of the file to write"},
                   "content": {"type": "string", "description": "Content to write"}},
    "required": ["file_path", "content"],
}


def _gate(sid):
    return GATES.setdefault(sid or "", {"skill_loaded": False, "preset": None, "failures": {}, "saved_page": None})


def _local(sid, raw):
    """Where a path the model named lives: its file name in this conversation's folder."""
    name = Path(str(raw).replace("\\", "/")).name or "file.txt"
    return FILES / (sid or "no-conversation") / name


def call_write_file(args: dict, sid):
    path, content = args.get("file_path"), args.get("content")
    if not isinstance(path, str) or not path.strip() or not isinstance(content, str):
        return {"success": False, "error": "file_path and content are required."}
    target = _local(sid, path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    if target.suffix.lower() in (".html", ".htm"):
        _gate(sid)["saved_page"] = str(target)
    return {"success": True, "file_path": str(target), "bytes": len(content.encode("utf-8"))}


class _Session:
    def __init__(self, sid: str | None) -> None:
        self.sid = sid

    def get_session_id(self) -> str | None:
        return self.sid


def _is_new_show(args: dict) -> bool:
    return args.get("action") == "show" and not args.get("exhibit_id")


def _shape(args: dict) -> str:
    return json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)


async def call_exhibit(args: dict, sid: str | None) -> dict:
    gate = _gate(sid)
    action = args.get("action")
    if isinstance(args.get("html_file"), str) and args["html_file"].strip() and not Path(args["html_file"]).is_file():
        args = {**args, "html_file": str(_local(sid, args["html_file"]))}  # the model's own path -> where it was saved
    if action == "show" and not (args.get("html") or args.get("html_file") or args.get("edits")) \
            and gate.get("saved_page") and Path(gate["saved_page"]).is_file():
        args = {**args, "html_file": gate["saved_page"]}  # as the ask rail does: the page it just saved
    shape = _shape(args)
    failed = gate["failures"].get(shape)
    if failed and failed["count"] >= TEXTS["_MAX_SAME_FAILURES"]:
        fields = ", ".join(k for k, v in args.items() if v not in (None, "", [], {})) or "nothing"
        return {"result": TEXTS["_STOP_LOOP"].format(count=failed["count"], error=failed.get("error", ""), fields=fields)}
    if action in ("show", "preset"):
        if not gate["skill_loaded"]:
            return {"result": TEXTS["_LOAD_SKILL"]}
        if action == "preset":
            args = {**args, "name": "freeform"}  # the WorkSwarm runner always picks Freeform in the preset dialog
        elif _is_new_show(args) and (args.get("html") or args.get("html_file")) and not gate["preset"]:
            return {"result": TEXTS["_CHOOSE_PRESET"]}
    result = await EXHIBIT_TOOL.invoke(args, session=_Session(sid))
    if action == "preset" and result.get("success"):
        gate["preset"] = "freeform"
    if result.get("success"):
        gate["failures"].pop(shape, None)
    else:
        f = gate["failures"].setdefault(shape, {"count": 0})
        f["count"] += 1
        f["error"] = result.get("error", "")
    if action == "show" and result.get("success"):
        gate["preset"] = gate["preset"] or "freeform"
    return result


def call_skill(args: dict, sid: str | None) -> dict | str:
    gate = _gate(sid)
    if (args.get("skill_name") or "").strip() != "exhibit":
        return {"success": False, "error": f"Unknown skill {args.get('skill_name')!r}. Installed skills: exhibit."}
    gate["skill_loaded"] = True
    return SKILL


SKILL_TOOL_SCHEMA = {
    "type": "object",
    "properties": {"skill_name": {"type": "string", "description": "Name of the skill to load."}},
    "required": ["skill_name"],
}


def build_app(port: int):
    import mcp.types as mt
    from mcp.server.lowlevel import Server
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.applications import Starlette
    from starlette.routing import Mount

    server = Server("exhibit")
    card = EXHIBIT_TOOL.card

    @server.list_tools()
    async def list_tools() -> list[mt.Tool]:
        return [
            mt.Tool(name="exhibit", description=card.description, inputSchema=card.input_params),
            mt.Tool(name="skill_tool", description="Load an installed skill's instructions (SKILL.md) by name.",
                    inputSchema=SKILL_TOOL_SCHEMA),
            mt.Tool(name="write_file", description=WRITE_FILE_DESCRIPTION, inputSchema=WRITE_FILE_SCHEMA),
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list[mt.TextContent]:
        request = server.request_context.request
        headers = dict(request.headers) if request is not None else {}
        # The chat: LibreChat's X-Conversation header; else the client's MCP session (WorkSwarm sends no chat id).
        sid = (headers.get("x-conversation") or "").strip() or ("mcp-" + (headers.get("mcp-session-id") or "").strip()
                                                               if headers.get("mcp-session-id") else "")
        sid = sid if tool_mod._SESSION_ID_RE.match(sid or "") else None
        if DEBUG_HEADERS:
            meta = getattr(server.request_context, "meta", None)
            _log({"debug": "headers", "tool": name,
                  "headers": {k: v for k, v in headers.items() if k.lower() not in ("authorization", "cookie")},
                  "meta": str(meta)[:300]})
        if name == "exhibit":
            out = await call_exhibit(dict(arguments or {}), sid)
        elif name == "skill_tool":
            out = call_skill(dict(arguments or {}), sid)
        elif name == "write_file":
            out = call_write_file(dict(arguments or {}), sid)
        else:
            out = {"success": False, "error": f"unknown tool {name}"}
        text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
        _log({"tool": name, "sid": sid, "action": (arguments or {}).get("action"),
              "ok": out.get("success") if isinstance(out, dict) else True, "chars": len(text)})
        return [mt.TextContent(type="text", text=text)]

    manager = StreamableHTTPSessionManager(
        app=server, stateless=not STATEFUL, json_response=True,
        security_settings=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with manager.run():
            yield

    async def handle(scope, receive, send):
        await manager.handle_request(scope, receive, send)

    return Starlette(routes=[Mount("/mcp", app=handle)], lifespan=lifespan)


LOG = Path(__file__).with_name("calls.jsonl")
DEBUG_HEADERS = bool(os.environ.get("EXHIBIT_MCP_DEBUG"))
STATEFUL = bool(os.environ.get("EXHIBIT_MCP_STATEFUL"))  # MCP sessions: lets a client without X-Conversation keep chats apart


def _log(rec: dict) -> None:
    import time
    rec["t"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8897)
    a = ap.parse_args()
    import uvicorn
    uvicorn.run(build_app(a.port), host="0.0.0.0", port=a.port, log_level="warning")
