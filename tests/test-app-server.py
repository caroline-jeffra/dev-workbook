#!/usr/bin/env python3
"""Tests for app/server.py — the MCP server that brings dev-workbook to the Claude desktop app.

Each case starts the server as Claude Desktop does — a child process speaking newline-delimited
JSON-RPC on stdin/stdout — against a temp vault, with HOME, XDG_* and DEVWB_VAULT controlled so the
real machine never leaks in. DEVWB_TEST_PYTHON picks the interpreter (Desktop runs the system
python3, 3.9 on macOS). Run directly:

    python3 tests/test-app-server.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "app" / "server.py"
PY = os.environ.get("DEVWB_TEST_PYTHON") or sys.executable

PASS = 0
FAIL: list[str] = []


def check(cond: bool, name: str, detail: str = "") -> None:
    global PASS
    if cond:
        PASS += 1
        print(f"  \033[32mok\033[0m   {name}")
    else:
        FAIL.append(name)
        print(f"  \033[31mFAIL\033[0m {name}")
        if detail:
            print(f"       {detail[:600]}")


def section(title: str) -> None:
    print(f"\n\033[1m{title}\033[0m")


TMP = Path(tempfile.mkdtemp(prefix="dev-workbook-app."))
HOME = TMP / "home"
HOME.mkdir()
BASE_ENV = {k: v for k, v in os.environ.items()
            if k not in ("DEVWB_VAULT", "OBSIDIAN_VAULT", "CODE_ROOT", "CLAUDE_JOB_DIR", "CLAUDE_PLUGIN_ROOT")}
BASE_ENV.update(HOME=str(HOME), XDG_CONFIG_HOME=str(TMP / "xdg"), XDG_STATE_HOME=str(TMP / "state"),
                GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")


def req(mid: int | None, method: str, params: dict | None = None) -> dict:
    msg: dict = {"jsonrpc": "2.0", "method": method}
    if mid is not None:
        msg["id"] = mid
    if params is not None:
        msg["params"] = params
    return msg


def call(mid: int, tool: str, **args: object) -> dict:
    return req(mid, "tools/call", {"name": tool, "arguments": args})


INIT = req(0, "initialize", {"protocolVersion": "2025-11-25", "clientInfo": {"name": "test", "version": "0"}})


def session(msgs: list[dict], env: dict | None = None, timeout: float = 60) -> dict:
    """Run one server over a whole conversation; return {id: response} (and '_stderr')."""
    proc = subprocess.run([PY, str(SERVER)], input="".join(json.dumps(m) + "\n" for m in msgs),
                          capture_output=True, text=True, env={**BASE_ENV, **(env or {})}, timeout=timeout)
    out: dict = {"_stderr": proc.stderr, "_rc": proc.returncode}
    for line in proc.stdout.splitlines():
        msg = json.loads(line)
        out[msg.get("id")] = msg
    return out


def text(resp: dict) -> str:
    return resp["result"]["content"][0]["text"]


def payload(resp: dict) -> dict:
    return json.loads(text(resp))


# ---------------------------------------------------------------- protocol

section("protocol")
r = session([INIT, req(None, "notifications/initialized"), req(1, "tools/list"), req(2, "ping"),
             req(3, "no/such"), call(4, "no_such_tool")])
init = r[0]["result"]
check(init["protocolVersion"] == "2025-11-25", "initialize echoes the client's protocol version", str(init))
check(init["serverInfo"]["name"] == "dev-workbook" and init["serverInfo"]["version"]
      == json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"],
      "serverInfo names dev-workbook at the plugin's version", str(init["serverInfo"]))
check("tools" in init["capabilities"] and "guide" in init.get("instructions", ""),
      "it offers tools, and its instructions name the guide tool")
tools = {t["name"]: t for t in r[1]["result"]["tools"]}
check("guide" in tools and all(t["description"] and t["inputSchema"]["type"] == "object" for t in tools.values()),
      "tools/list describes every tool with an object schema", str(list(tools)))
check(r[2]["result"] == {}, "ping answers")
check(r[3]["error"]["code"] == -32601, "an unknown method is a JSON-RPC error", str(r[3]))
check(r[4]["result"]["isError"] is True and "no_such_tool" in text(r[4]), "an unknown tool is a tool error")
check(None not in r, "notifications get no reply")

proc = subprocess.run([PY, str(SERVER)], input="{bad json\n" + json.dumps(req(1, "ping")) + "\n",
                      capture_output=True, text=True, env=BASE_ENV, timeout=30)
check('"id": 1' in proc.stdout and proc.returncode == 0, "a malformed line is skipped, never a crash", proc.stderr)

# ---------------------------------------------------------------- guide

section("guide")
r = session([INIT, call(1, "guide", path="manage-project-workspaces/SKILL.md"),
             call(2, "guide", path="manage-project-workspaces/reference/closeout.md", section="When to log"),
             call(3, "guide", path="../README.md"), call(4, "guide", path="nope/SKILL.md"),
             call(5, "guide")])
check(text(r[1]).startswith("---") and "Managing project workspaces" in text(r[1]), "guide returns a skill file")
check(text(r[2]).startswith("## When to log progress") and "## Step 4" not in text(r[2]),
      "guide returns one ## section", text(r[2])[:200])
check(r[3]["result"]["isError"] and r[4]["result"]["isError"], "guide refuses paths outside skills/ and missing files")
check("manage-project-workspaces/SKILL.md" in text(r[5]), "guide with no path lists what it can serve", text(r[5])[:300])

print(f"\n{PASS} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
