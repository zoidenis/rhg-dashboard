"""Unicorn's way to RHG Work: the tools of its MCP server (rhg-work/mcp.py), called as the person who is asking.

The person's own Pulse session goes with every call, so RHG Work answers with what that person may see there. Unicorn has
no access of its own: without a session (the morning run, investigations) there are no RHG Work tools. A tool that would
change something only prepares it; the person confirms in RHG Work. Off until WORK_URL is set.
"""
import json
import urllib.error
import urllib.request

import config

WORK_URL = config.get("WORK_URL", "").rstrip("/")
_READ_FIRST = "RHG Work (tasks, requests, routines of RHG). "


def _rpc(session, method, params):
    req = urllib.request.Request(WORK_URL + "/mcp", method="POST", data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "X-Service-Token": config.SERVICE_TOKEN, "X-Session-Token": session})
    with urllib.request.urlopen(req, timeout=30) as r:
        return (json.loads(r.read() or b"{}") or {}).get("result") or {}


def specs(user, session):
    """The tools for this person, as Unicorn's own specs; none when RHG Work is off, not theirs or does not answer."""
    if not WORK_URL or not session or "work.use" not in (user.get("permissions") or []):
        return []
    try:
        return [{"name": "work_" + t["name"], "tower": "work", "need": "work.use", "description": _READ_FIRST + t["description"], "input_schema": t["inputSchema"]}
                for t in _rpc(session, "tools/list", {}).get("tools") or []]
    except (urllib.error.URLError, OSError, ValueError):
        return []


def call(session, name, args):
    try:
        r = _rpc(session, "tools/call", {"name": name.removeprefix("work_"), "arguments": args})
    except (urllib.error.URLError, OSError, ValueError):
        return {"available": False, "error": "RHG Work could not be reached."}
    out = r.get("structuredContent") or {}
    return {"available": False, **out} if r.get("isError") else out
