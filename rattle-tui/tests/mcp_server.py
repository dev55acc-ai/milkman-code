"""A tiny MCP server on stdin and stdout, for the checks with the real milkman."""

import json
import sys

for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    reply = {"jsonrpc": "2.0", "id": m["id"]}
    if m["method"] == "initialize":
        reply["result"] = {
            "protocolVersion": m["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "demo", "version": "1", "title": "Demo Tools"},
        }
    elif m["method"] == "tools/list":
        reply["result"] = {"tools": [{"name": "echo", "description": "say it back", "inputSchema": {"type": "object"}}]}
    elif m["method"] == "ping":
        reply["result"] = {}
    else:
        reply["error"] = {"code": -32601, "message": "no such method"}
    print(json.dumps(reply), flush=True)
