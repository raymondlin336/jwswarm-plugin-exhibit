# Exhibit MCP server

Exhibit 0.4.4 as an MCP server, for chat apps other than WorkSwarm (tested with LibreChat). Loads `plugin/exhibit/tools/exhibit_tool.py` and the skill unchanged.

Tools: `exhibit` (same name, description and inputs as the plugin), `skill_tool` (returns the Exhibit skill), `write_file` (WorkSwarm's description; files go to `~/.exhibit-lc-files/<chat>/`).

The ask rail's checks are redone in the server, with the rail's own texts:

- show/preset refused until the skill is loaded in this chat
- a new show refused until preset was called
- preset always resolves to freeform (no dialog outside WorkSwarm)
- 3 identical failures, then stop
- a show with no page after a saved .html uses that file

Not available: the view dialog, the delete dialog, the viewer card in chat. The page opens in Exhibit's own browser viewer.

## Run

```
pip install -r mcp/requirements.txt
python mcp/exhibit_mcp.py --port 8897
```

Env: `EXHIBIT_NO_BROWSER=1` (don't open pages), `EXHIBIT_MCP_STATEFUL=1` (MCP sessions, for clients that send no chat id), `EXHIBIT_MCP_DEBUG=1` (log request headers to `calls.jsonl`).

## Chat id

Each chat's exhibits and checks are kept apart by the `X-Conversation` header; without it, by the MCP session (stateful mode).

## LibreChat

```yaml
mcpSettings:
  allowedAddresses:
    - 'host.docker.internal:8897'
mcpServers:
  exhibit:
    type: streamable-http
    url: 'http://host.docker.internal:8897/mcp/'
    headers:
      X-Conversation: '{{LIBRECHAT_BODY_CONVERSATIONID}}'
    timeout: 600000
endpoints:
  agents:
    recursionLimit: 150   # default 50 cuts off long Exhibit chats
```

Turn it on per chat (ephemeralAgent `mcp: ["exhibit"]`); leave Artifacts off.

## Benchmark

ArtifactsBench N001–N020, DeepSeek V4 Flash, "Use Exhibits.": 56.5 vs LibreChat Artifacts 52.1 and WorkSwarm + Exhibit 0.4.4 52.5 (one run each). Without `write_file`, 7/20 chats failed to send the page.
