#!/usr/bin/env python3
"""dev-workbook for the Claude desktop app: a local MCP server over stdio.

Claude Desktop starts this as a child process and speaks JSON-RPC 2.0 to it, one message per line
on stdin and stdout. Desktop chat has no plugin skills or session hooks, so the server carries what
they would: tools for the mechanical vault operations, each wrapping the `dev-workbook` CLI from the
plugin folder it ships in, and the skills' text through `guide`.

The model may ignore the server's `instructions` (the desktop app did when probed), so every tool's
description and schema carry the rules it needs.

Standard library only, and it runs on Python 3.9: Desktop launches the system python3.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "bin" / "dev-workbook"
CLI_TIMEOUT = 120
PROTOCOL = "2025-11-25"


def plugin_version() -> str:
    try:
        return json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return "0.0.0"


INSTRUCTIONS = (
    "dev-workbook keeps the user's development work in a markdown vault: a workspace per repo "
    "(Overview with Next up, a dated log, tickets, threads, decisions) plus notes. Use these tools "
    "when the user asks what's next, where they left off, to log progress or close out a session, "
    "or to capture a note. Before the first read or write, call `guide` with no arguments: it says "
    "which skill text to follow and how each step maps onto these tools. Never run git: syncing "
    "the vault is automatic."
)


class ToolError(Exception):
    """A refusal or failure the model should see as the tool's result, not a protocol error."""


def cli(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    """Run the plugin's own CLI with the interpreter running this server."""
    try:
        return subprocess.run([sys.executable, str(CLI), *args], input=stdin, capture_output=True,
                              text=True, timeout=CLI_TIMEOUT, cwd=str(ROOT))
    except subprocess.TimeoutExpired:
        raise ToolError(f"dev-workbook {args[0]} timed out after {CLI_TIMEOUT}s") from None
    except OSError as e:
        raise ToolError(f"could not run dev-workbook: {e}") from None


# ---------------------------------------------------------------- guide


def skill_files() -> list[str]:
    skills = ROOT / "skills"
    return sorted(str(p.relative_to(skills)) for p in skills.glob("*/**/*.md") if p.is_file())


def guide(args: dict) -> str:
    path = args.get("path")
    if not path:
        return "Skill files `guide` can return (pass one as `path`):\n" + "\n".join(skill_files())
    extra = ["--section", str(args["section"])] if args.get("section") else []
    r = cli("ref", str(path), *extra)
    if r.returncode != 0:
        raise ToolError(r.stderr.strip() or f"no skill file '{path}'")
    return r.stdout


# ---------------------------------------------------------------- registry

Tool = Callable[[dict], object]
TOOLS: dict[str, tuple[Tool, str, dict, list[str]]] = {
    "guide": (guide,
              "Return dev-workbook's instructions. With no arguments: how the skills map onto these "
              "tools, and the list of skill files. With `path` (e.g. "
              "'manage-project-workspaces/SKILL.md'): that file; add `section` for one `## ` section "
              "by heading prefix. Read-only.",
              {"path": {"type": "string", "description": "A skill file, relative to the skills folder."},
               "section": {"type": "string", "description": "A `## ` heading prefix to return only that section."}},
              []),
}


def tool_list() -> list[dict]:
    return [{"name": name, "description": desc,
             "inputSchema": {"type": "object", "properties": props, "required": required}}
            for name, (_fn, desc, props, required) in TOOLS.items()]


def call_tool(name: str, args: dict) -> dict:
    entry = TOOLS.get(name)
    try:
        if entry is None:
            raise ToolError(f"unknown tool '{name}'")
        out = entry[0](args if isinstance(args, dict) else {})
        body, err = (out if isinstance(out, str) else json.dumps(out, indent=1)), False
    except ToolError as e:
        body, err = str(e), True
    except Exception as e:                     # a bug must not take the server down mid-chat
        body, err = f"dev-workbook server error: {type(e).__name__}: {e}", True
    return {"content": [{"type": "text", "text": body}], "isError": err}


# ---------------------------------------------------------------- protocol


def handle(msg: dict) -> dict | None:
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:                            # a notification: never answered
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion") or PROTOCOL,
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "dev-workbook", "version": plugin_version()},
                  "instructions": INSTRUCTIONS}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tool_list()}
    elif method == "tools/call":
        result = call_tool(str(params.get("name")), params.get("arguments") or {})
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def send(msg: dict) -> None:
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def serve() -> None:
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if isinstance(msg, dict):
            out = handle(msg)
            if out is not None:
                send(out)


if __name__ == "__main__":
    serve()
