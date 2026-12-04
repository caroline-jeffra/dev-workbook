#!/usr/bin/env python3
"""Tests for scripts/build_mcpb.py — the Claude Desktop extension (.mcpb) built from this repo.

Builds into a temp folder, then checks the zip the way Desktop reads it: manifest.json at the root
with the required fields, an entry point that exists, and a bundled server that starts and serves
its tools from the extracted folder alone. Run directly:

    python3 tests/test-build-mcpb.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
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


TMP = Path(tempfile.mkdtemp(prefix="dev-workbook-mcpb."))
version = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]

print("\n\033[1mbuild\033[0m")
r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_mcpb.py"), "--out", str(TMP)],
                   capture_output=True, text=True)
bundle = TMP / f"dev-workbook-{version}.mcpb"
check(r.returncode == 0 and bundle.is_file(), "it builds dev-workbook-<version>.mcpb", r.stderr)
check(r.stdout.strip() == str(bundle), "it prints the bundle's path, and nothing else", r.stdout)

z = zipfile.ZipFile(bundle)
names = set(z.namelist())
m = json.loads(z.read("manifest.json"))
check({"manifest_version", "name", "version", "description", "author", "server"} <= set(m)
      and m["author"].get("name"), "manifest.json at the root has every required field", str(sorted(m)))
check(m["version"] == version and m["name"] == "dev-workbook", "it carries the plugin's name and version")
srv = m["server"]
check(srv["type"] == "python" and srv["entry_point"] in names
      and srv["mcp_config"]["args"] == ["${__dirname}/" + srv["entry_point"]],
      "the python entry point exists and is what mcp_config runs", str(srv))
check({t["name"] for t in m.get("tools", [])} >= {"guide", "list_workspaces", "workspace_brief", "read_note",
                                                   "write_note", "closeout"}, "the manifest lists the server's tools")
check(m.get("compatibility", {}).get("runtimes", {}).get("python") == ">=3.9", "it asks for Python 3.9 or newer")
for need in ("bin/dev-workbook", "hooks/session-end.sh", "hooks/vault_spool.py", "hooks/vault_lock.py", "scripts/workspace_closeout.py",
             "skills/manage-project-workspaces/reference/app-surface.md", ".claude-plugin/plugin.json", "LICENSE"):
    check(need in names, f"it bundles {need}")
check(not any("__pycache__" in n or n.endswith((".pyc", ".DS_Store")) or n.startswith(("tests/", "docs/", ".git/"))
              for n in names), "no caches, tests, private docs or git data", str(sorted(names))[:300])
info = z.getinfo("bin/dev-workbook")
check((info.external_attr >> 16) & 0o111, "executables keep their execute bit")

again = TMP / "again"
again.mkdir()
subprocess.run([sys.executable, str(ROOT / "scripts" / "build_mcpb.py"), "--out", str(again)], check=True,
               capture_output=True)
check((again / bundle.name).read_bytes() == bundle.read_bytes(), "the build is reproducible byte for byte")

print("\n\033[1mthe bundled server runs on its own\033[0m")
ext = TMP / "installed"
z.extractall(ext)
msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "guide", "arguments": {}}}]
env = {k: v for k, v in os.environ.items() if k not in ("DEVWB_VAULT", "CLAUDE_PLUGIN_ROOT")}
p = subprocess.run([sys.executable, str(ext / srv["entry_point"])], input="".join(json.dumps(x) + "\n" for x in msgs),
                   capture_output=True, text=True, env={**env, "HOME": str(TMP / "home")}, timeout=60)
out = [json.loads(line) for line in p.stdout.splitlines()]
check(len(out) == 2 and out[0]["result"]["serverInfo"]["version"] == version
      and "Using dev-workbook from the Claude app" in out[1]["result"]["content"][0]["text"],
      "the extracted server starts and serves the guide", p.stderr or p.stdout[:300])

print(f"\n{PASS} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
