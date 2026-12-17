#!/usr/bin/env python3
"""Build the Claude Desktop extension: dist/dev-workbook-<version>.mcpb.

    python3 scripts/build_mcpb.py [--out DIR]

An .mcpb is a zip with manifest.json at its root (https://github.com/modelcontextprotocol/mcpb,
MANIFEST.md, manifest_version 0.3). This one holds the app server and the parts of the plugin it
runs: the CLI, the hooks it syncs with, the scripts and the skills it serves through `guide`. The
server needs nothing beyond the standard library, so there is no lib/ or venv.

The zip is reproducible: entries are sorted and stamped with a fixed date, so the same tree builds
the same bytes. Prints the bundle's path.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INCLUDE = ("app", "bin", "hooks", "scripts", "skills", ".claude-plugin/plugin.json", "LICENSE")
SKIP_PARTS = {"__pycache__", ".DS_Store"}
STAMP = (2026, 1, 1, 0, 0, 0)
ENTRY = "app/server.py"


def files() -> list[Path]:
    out = []
    for item in INCLUDE:
        p = ROOT / item
        for f in ([p] if p.is_file() else sorted(p.rglob("*"))):
            rel = f.relative_to(ROOT)
            if f.is_file() and not f.is_symlink() and not (SKIP_PARTS & set(rel.parts)) and f.suffix != ".pyc":
                out.append(f)
    return sorted(out, key=lambda f: f.relative_to(ROOT).as_posix())


def tools() -> list[dict]:
    """The server's own tool list, so the manifest can't drift from it."""
    code = ("import json, importlib.util as u; s=u.spec_from_file_location('server', %r); m=u.module_from_spec(s);"
            "s.loader.exec_module(m); print(json.dumps([{'name': t['name'], 'description': t['description']}"
            " for t in m.tool_list()]))" % str(ROOT / ENTRY))
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def manifest(version: str, description: str) -> dict:
    return {
        "manifest_version": "0.3",
        "name": "dev-workbook",
        "display_name": "dev-workbook",
        "version": version,
        "description": description,
        "long_description": "Read status, log a session when you type /log-work, and capture notes in your "
                            "dev-workbook vault from Claude Desktop. The vault is pulled before work and committed and "
                            "pushed after writes. The vault path comes from ~/.config/dev-workbook/vault.",
        "author": {"name": "caroline-jeffra"},
        "repository": {"type": "git", "url": "https://github.com/caroline-jeffra/dev-workbook"},
        "license": "MIT",
        "server": {
            "type": "python",
            "entry_point": ENTRY,
            "mcp_config": {"command": "python3", "args": ["${__dirname}/" + ENTRY], "env": {}},
        },
        "tools": tools(),
        "tools_generated": False,
        "compatibility": {"platforms": ["darwin", "linux"], "runtimes": {"python": ">=3.9"}},
    }


def build(out_dir: Path) -> Path:
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    bundle = out_dir / f"dev-workbook-{plugin['version']}.mcpb"
    entries = [("manifest.json", (json.dumps(manifest(plugin["version"], plugin["description"]), indent=2) + "\n").encode(), 0o644)]
    for f in files():
        mode = 0o755 if f.stat().st_mode & 0o111 else 0o644
        entries.append((f.relative_to(ROOT).as_posix(), f.read_bytes(), mode))
    tmp = bundle.with_suffix(".mcpb.tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data, mode in entries:
            info = zipfile.ZipInfo(name, STAMP)
            info.external_attr = (0o100000 | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    tmp.replace(bundle)
    return bundle


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Build the dev-workbook Claude Desktop extension.")
    ap.add_argument("--out", default=str(ROOT / "dist"), help="output folder (default: dist/)")
    print(build(Path(ap.parse_args(argv).out)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
