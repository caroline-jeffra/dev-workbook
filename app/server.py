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

import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "hooks"), str(ROOT / "scripts")]

import dev_workbook_paths as paths  # noqa: E402
import vault_spool  # noqa: E402
import workspace_context  # noqa: E402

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


# ---------------------------------------------------------------- reading


def vault() -> Path:
    """The vault, or a "not available here" refusal (a cloud session, or no vault configured)."""
    v = Path(os.path.abspath(paths.resolve_vault(None)))
    if not v.is_dir():
        raise ToolError(f"dev-workbook is not available here: no vault at {v}. Set it in "
                        "~/.config/dev-workbook/vault on the computer this app runs on.")
    return v


def version_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def note_path(v: Path, rel: object) -> tuple[str, Path]:
    """(normalised vault-relative path, file path) of a note the tools may touch; ToolError if not."""
    if not isinstance(rel, str) or not rel.strip():
        raise ToolError("`path` must be a vault-relative path, e.g. 'Projects/Alpha/Overview.md'")
    p = PurePosixPath(rel.strip().replace("\\", "/"))
    if p.is_absolute() or any(part in ("", ".", "..") for part in p.parts):
        raise ToolError(f"'{rel}' is not a vault-relative path (no leading /, no . or ..)")
    if p.parts[0].casefold() == ".git":
        raise ToolError("the vault's .git folder is off limits")
    if p.suffix != ".md":
        raise ToolError(f"'{rel}' is not a note: only .md files")
    target = vault_spool.inside(v, str(p))
    if target is None:
        raise ToolError(f"'{rel}' goes through a symlink or outside the vault")
    return str(p), target


def overview_status(v: Path, workspace: str) -> str | None:
    target = vault_spool.inside(v, f"{workspace}/Overview.md")
    try:
        lines = target.read_text(encoding="utf-8").splitlines() if target else []
    except OSError:
        return None
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("status:"):
            return line.split(":", 1)[1].strip() or None
    return None


def list_workspaces(_args: dict) -> dict:
    v = vault()
    _rel, text = workspace_context.read_index(v)
    main, trial, _notes, unread = workspace_context.parse_index(text)
    rows = [{"workspace": r.workspace, "repo": r.path, "status": overview_status(v, r.workspace)} for r in main]
    rows += [{"workspace": r.workspace, "repo": r.path, "status": overview_status(v, r.workspace), "trial": True}
             for r in trial]
    out = {"vault": str(v), "server_version": plugin_version(), "workspaces": rows}
    if unread:
        out["warning"] = "the index has rows this server could not read; ask the user before assuming a workspace is missing"
    return out


def workspace_brief(args: dict) -> str:
    v = vault()
    ws = args.get("workspace")
    if not isinstance(ws, str) or not ws:
        raise ToolError("`workspace` is required, e.g. 'Projects/Alpha' (from list_workspaces)")
    r = cli("brief", "--vault", str(v), "--workspace", ws)
    first = r.stdout.split("\n", 1)[0]
    err = first_line_value(first, "error")
    if r.returncode != 0 or (err and err != "-"):
        raise ToolError(f"no brief for '{ws}': {err or r.stderr.strip()}")
    return r.stdout


def first_line_value(line: str, key: str) -> str | None:
    """One value from a CLI key=value line, where a value with spaces is JSON-quoted."""

    try:
        for tok in shlex.split(line):
            k, _, val = tok.partition("=")
            if k == key:
                return val
    except ValueError:
        return None
    return None


def read_note(args: dict) -> dict:
    v = vault()
    rel, target = note_path(v, args.get("path"))
    try:
        data = target.read_bytes()
    except FileNotFoundError:
        raise ToolError(f"no note '{rel}'") from None
    except OSError as e:
        raise ToolError(f"could not read '{rel}': {e.strerror}") from None
    return {"path": rel, "version": version_of(data), "text": data.decode("utf-8", errors="replace")}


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
    "list_workspaces": (list_workspaces,
                        "List the vault's project workspaces from its WorkspaceIndex: each one's "
                        "`workspace` (pass it to the other tools), repo path and status. The index is "
                        "the only way to choose a workspace: never pick one by browsing folders. Read-only.",
                        {}, []),
    "workspace_brief": (workspace_brief,
                        "Everything a status read needs for one workspace, in one call: current focus, "
                        "Next up, open threads, recent progress, the latest log and how current it is. "
                        "Use it for 'what's next' and 'where did we leave off'. Summarise it for the "
                        "user; don't paste it. Read-only.",
                        {"workspace": {"type": "string", "description": "'Projects/<Name>', from list_workspaces."}},
                        ["workspace"]),
    "read_note": (read_note,
                  "Read one vault note. Returns its `text` and `version`; pass that `version` to "
                  "write_note to change the note. Summarise notes for the user; don't paste them. Read-only.",
                  {"path": {"type": "string", "description": "Vault-relative, ending in .md, e.g. 'Projects/Alpha/Overview.md'."}},
                  ["path"]),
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
