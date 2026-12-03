#!/usr/bin/env python3
"""Tests for scripts/workspace_scan.py and `dev-workbook scan` — topic workspace health, read-only.

    python3 tests/test-workspace-scan.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "hooks"))

import workspace_scan as ws_scan  # noqa: E402

CLI = str(ROOT / "bin" / "dev-workbook")
PY = os.environ.get("DEVWB_TEST_PYTHON", sys.executable)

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
            print(f"       {detail}")


def section(t: str) -> None:
    print(f"\n\033[1m{t}\033[0m")


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def cli(*args: str, vault: Path | None = None) -> subprocess.CompletedProcess:
    cmd = [PY, CLI, *args]
    if vault is not None:
        cmd += ["--vault", str(vault)]
    env = {**os.environ, "DEVWB_VAULT": ""}
    return subprocess.run(cmd, capture_output=True, text=True, env=env)


def scan(vault: Path, *args: str) -> dict:
    r = cli("scan", *args, vault=vault)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def config(project: str) -> str:
    return json.dumps({"project": project, "topics": {}})


INDEX = """# Workspace Index

| Repo path | Workspace |
|---|---|
| `~/code/app` | [[Projects/RepoWs/Overview]] |

## Topic workspaces

| Workspace | About |
|---|---|
| [[Projects/Kitchen/Overview]] | Kitchen renovation |
| [[Projects/Talks/Overview]] | Conference talks |
"""


def make_workspace(vault: Path, name: str, notes: dict[str, str] | None = None) -> Path:
    ws = vault / "Projects" / name
    write(ws / ".vault-config.json", config(name.lower()))
    write(ws / "Overview.md", f"# {name}\n\n## Current focus\n\nx\n")
    write(ws / "ProgressLog.md", f"# {name} progress\n\n- 2026-01-01: started\n")
    for rel, text in (notes or {}).items():
        write(ws / rel, text)
    return ws


def make_vault(root: Path, index: str = INDEX) -> Path:
    v = root / "vault"
    write(v / "Projects" / "WorkspaceIndex.md", index)
    make_workspace(v, "RepoWs")
    make_workspace(v, "Kitchen", {
        "Notes/bad_name.md": "# Bad\n\nbody\n",
        "Notes/LinksOut.md": "# Links\n\nSee [[Overview]] and [[ProgressLog]].\n",
    })
    make_workspace(v, "Talks", {"Notes/Fine.md": "# Fine\n\nbody\n"})
    return v


def lines_for(vault: Path, prefix: str) -> list[str]:
    r = cli("lint", vault=vault)
    return [l for l in r.stdout.splitlines() if l.startswith(prefix)]


def rendered(findings: list[dict]) -> list[str]:
    return [f"{f['path']}: {f['code']} — {f['detail']}" for f in findings]


def group(result: dict, name: str) -> dict:
    return next(g for g in result["workspaces"] if g["workspace"] == name)


tmp = Path(tempfile.mkdtemp(prefix="dev-workbook-scan."))
try:
    # -----------------------------------------------------------------------------------------
    section("Scanning topic workspaces")
    v = make_vault(tmp / "a")
    before = {p: p.read_bytes() for p in v.rglob("*") if p.is_file()}
    res = scan(v)
    names = [g["workspace"] for g in res["workspaces"]]
    check(names == ["Projects/Kitchen", "Projects/Talks"], "no --workspace scans every topic row, not repo rows", str(names))
    kitchen = group(res, "Projects/Kitchen")
    codes = {f["code"] for f in kitchen["findings"]}
    check("bad-name" in codes and "ambiguous-link" in codes, "lint findings are reported", str(kitchen["findings"]))
    one = scan(v, "--workspace", "Projects/Talks")
    check([g["workspace"] for g in one["workspaces"]] == ["Projects/Talks"], "--workspace scans that workspace only")
    check({p: p.read_bytes() for p in v.rglob("*") if p.is_file()} == before, "a scan writes nothing")
    r = cli("scan", "--help", vault=v)
    check(r.returncode == 0 and "workspace" in r.stdout, "dev-workbook scan --help exits 0", r.stderr)

    # -----------------------------------------------------------------------------------------
    section("Parity with dev-workbook lint")
    lint_lines = lines_for(v, "Projects/Kitchen/")
    mine = rendered(kitchen["findings"])
    pointer = " (scripts/qualify_links.py does this)"
    check(mine == [l.replace(pointer, "") for l in lint_lines] and bool(mine),
          "the scan's findings equal lint's lines for the workspace, less the ambiguous-link pointer",
          f"{mine}\n{lint_lines}")
    check(all(pointer not in l for l in mine), "no finding points at qualify_links.py")
    long_detail = "[[" + "x" * 500 + "]]"
    make_workspace(v, "Talks", {"Notes/Long.md": f"# Long\n\n{long_detail}\n"})
    talks = group(scan(v), "Projects/Talks")["findings"]
    expected = [l for l in lines_for(v, "Projects/Talks/")]
    check(rendered(talks) == expected and any(len(l) == 400 for l in expected),
          "a long line is cut exactly as lint cuts it", str([len(l) for l in expected]))

    # -----------------------------------------------------------------------------------------
    section("Nested workspaces")
    make_workspace(v, "Kitchen")
    inner = v / "Projects" / "Kitchen" / "Sub"
    write(inner / ".vault-config.json", config("sub"))
    write(inner / "Notes" / "inner_bad.md", "# Inner\n\nbody\n")
    outer = group(scan(v), "Projects/Kitchen")["findings"]
    check(not any("inner_bad" in f["path"] for f in outer), "a nested workspace's notes are not the outer's")
    nested = scan(v, "--workspace", "Projects/Kitchen/Sub")
    check(any("inner_bad" in f["path"] for f in nested["workspaces"][0]["findings"]),
          "they are reported under the nested workspace")

    # -----------------------------------------------------------------------------------------
    section("Refusals")
    outside = tmp / "outside"
    write(outside / ".vault-config.json", config("o"))
    (v / "Projects" / "Linked").symlink_to(outside)
    (v / "Elsewhere").mkdir()
    write(v / "Elsewhere" / ".vault-config.json", config("e"))
    (v / "Projects" / "Empty").mkdir()
    cases = {
        "outside Projects": "Elsewhere",
        "a missing workspace": "Projects/Nope",
        "an unstructured folder": "Projects/Empty",
        "a symlinked workspace": "Projects/Linked",
        "a path that leaves the vault": "Projects/../Elsewhere",
        "an absolute path": str(outside),
    }
    for label, arg in cases.items():
        r = cli("scan", "--workspace", arg, vault=v)
        check(r.returncode == 1 and r.stdout == "" and len(r.stderr.strip().splitlines()) == 1,
              f"refuses {label}", f"{r.returncode} {r.stdout!r} {r.stderr!r}")
    # `Projects` can never be listed as unmanaged, so the refusal is a guard: force it.
    real_unmanaged = ws_scan.vault_settings.unmanaged
    ws_scan.vault_settings.unmanaged = lambda _v: ("projects",)
    try:
        ws_scan.check_workspace(v.resolve(), "Projects/Talks")
        refused = ""
    except ws_scan.Refusal as exc:
        refused = str(exc)
    finally:
        ws_scan.vault_settings.unmanaged = real_unmanaged
    check("unmanaged" in refused, "refuses a workspace under an unmanaged folder", refused)
    v2 = make_vault(tmp / "b")
    moved = tmp / "b" / "realprojects"
    (v2 / "Projects").rename(moved)
    (v2 / "Projects").symlink_to(moved)
    for args in ((), ("--workspace", "Projects/Kitchen")):
        r = cli("scan", *args, vault=v2)
        check(r.returncode == 1 and "symlink" in r.stderr, f"refuses a symlinked Projects/ ({' '.join(args) or 'all'})",
              r.stderr)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
if not FAIL:
    print(f"\033[32m{PASS} passed\033[0m")
    sys.exit(0)
print(f"\033[31m{len(FAIL)} failed\033[0m, {PASS} passed")
for n in FAIL:
    print(f"  - {n}")
sys.exit(1)
