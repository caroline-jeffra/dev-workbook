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
import time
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


def settle(vault: Path) -> None:
    """Run maintenance so the vault has no stale indexes or frontmatter."""
    subprocess.run([PY, CLI, "maintain", "--vault", str(vault)], capture_output=True, check=True)


def make_vault(root: Path, index: str = INDEX, settled: bool = True) -> Path:
    v = root / "vault"
    write(v / "Projects" / "WorkspaceIndex.md", index)
    make_workspace(v, "RepoWs")
    make_workspace(v, "Kitchen", {
        "Notes/bad_name.md": "# Bad\n\nbody\n",
        "Notes/LinksOut.md": "# Links\n\nSee [[Overview]] and [[ProgressLog]].\n",
    })
    make_workspace(v, "Talks", {"Notes/Fine.md": "# Fine\n\nbody\n"})
    if settled:
        settle(v)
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
    mine = rendered([f for f in kitchen["findings"] if f["code"] not in ws_scan.FIRST])
    pointer = " (scripts/qualify_links.py does this)"
    check(mine == [l.replace(pointer, "") for l in lint_lines] and bool(mine),
          "the scan's findings equal lint's lines for the workspace, less the ambiguous-link pointer",
          f"{mine}\n{lint_lines}")
    check(all(pointer not in l for l in mine), "no finding points at qualify_links.py")
    long_detail = "[[" + "x" * 500 + "]]"
    make_workspace(v, "Talks", {"Notes/Long.md": f"# Long\n\n{long_detail}\n"})
    settle(v)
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

    # -----------------------------------------------------------------------------------------
    section("Guards")
    v3 = make_vault(tmp / "c")
    write(v3 / "Projects" / "Kitchen" / ".vault-config.json", "{not json")
    res = scan(v3)
    kit = group(res, "Projects/Kitchen")["findings"]
    check([f["code"] for f in kit] == ["error"], "a broken .vault-config.json yields an error finding", str(kit))
    check(group(res, "Projects/Talks")["total"] == 0 and group(res, "Projects/Talks")["findings"] == [],
          "the other workspaces still report")

    v4 = make_vault(tmp / "d")
    make_workspace(v4, "Third")
    write(v4 / "Projects" / "WorkspaceIndex.md", INDEX + "| [[Projects/Third/Overview]] | Third |\n")
    real_lint, real_budget, real_slice = ws_scan.lint_workspace, ws_scan.BUDGET, ws_scan.slice_for

    def slow(vault, ws, names, all_ws):
        if ws.name == "Kitchen":
            time.sleep(10)
        return real_lint(vault, ws, names, all_ws)

    ws_scan.lint_workspace, ws_scan.BUDGET = slow, 0.5
    ws_scan.slice_for = lambda remaining, left: remaining      # the running workspace takes it all
    try:
        t0 = time.monotonic()
        res = ws_scan.scan(v4.resolve())
        took = time.monotonic() - t0
    finally:
        ws_scan.lint_workspace, ws_scan.BUDGET, ws_scan.slice_for = real_lint, real_budget, real_slice
    by = {g["workspace"]: g["findings"] for g in res["workspaces"]}
    check(took < 5 and [f["code"] for f in by["Projects/Kitchen"]] == ["error"]
          and "ran out" in by["Projects/Kitchen"][0]["detail"],
          "a forced overrun yields an error for the running workspace", str(by["Projects/Kitchen"]))
    check(all([f["code"] for f in by[w]] == ["error"] and "not scanned" in by[w][0]["detail"]
              for w in ("Projects/Talks", "Projects/Third")),
          "and an error for every workspace not reached", str(by))

    # Caps, ordering and counts.
    v5 = tmp / "e" / "vault"
    rows = ""
    for n in range(5):
        make_workspace(v5, f"Ws{n}", {f"Notes/bad_{i}.md": "# B\n\nx\n" for i in range(60)})
        rows += f"| [[Projects/Ws{n}/Overview]] | About {n} |\n"
    write(v5 / "Projects" / "WorkspaceIndex.md", "# I\n\n## Topic workspaces\n\n| W | A |\n|---|---|\n" + rows)
    settle(v5)
    write(v5 / "Projects" / "Ws4" / ".vault-config.json", "{broken")
    res = scan(v5)
    shown = [g["shown"] for g in res["workspaces"]]
    check(res["workspaces"][0]["workspace"] == "Projects/Ws4" and res["workspaces"][0]["findings"][0]["code"] == "error",
          "workspaces with upkeep findings come first", str([g["workspace"] for g in res["workspaces"]]))
    check(all(g["shown"] <= 50 for g in res["workspaces"]) and res["shown"] == sum(shown) == 200 and shown == [1, 50, 50, 50, 49],
          "each workspace shows at most 50 and the total follows", str(shown))
    check(res["total"] == 1 + 4 * 60 and all(g["total"] == len(g["findings"]) or g["total"] > g["shown"] for g in res["workspaces"]),
          "total counts what was left out", str((res["total"], shown)))
    big = tmp / "f" / "vault"
    rows = ""
    for n in range(5):
        make_workspace(big, f"Ws{n}", {f"Notes/bad_{i}.md": "# B\n\nx\n" for i in range(60)})
        rows += f"| [[Projects/Ws{n}/Overview]] | About {n} |\n"
    write(big / "Projects" / "WorkspaceIndex.md", "# I\n\n## Topic workspaces\n\n| W | A |\n|---|---|\n" + rows)
    settle(big)
    res = scan(big)
    check(res["shown"] == 200 and res["total"] == 300 and [g["shown"] for g in res["workspaces"]] == [50, 50, 50, 50, 0],
          "the whole result shows at most 200", str((res["shown"], res["total"], [g["shown"] for g in res["workspaces"]])))

    # Output is data: control characters never reach the result, and the path says it was changed.
    v6 = make_vault(tmp / "g")
    write(v6 / "Projects" / "Talks" / "Notes" / "Bad\x07\nName.md", "# B\n\nx\n")
    r = cli("scan", "--workspace", "Projects/Talks", vault=v6)
    res = json.loads(r.stdout)
    hit = [f for f in res["workspaces"][0]["findings"] if "Name.md" in f["path"]]
    check(bool(hit) and all(c.isprintable() for f in hit for c in f["path"] + f["detail"]) and hit[0].get("path_changed") is True,
          "a note named with control characters comes out on one line, marked as changed", str(hit))
    check(all("path_changed" not in f for g in scan(v6)["workspaces"] for f in g["findings"] if "Name.md" not in f["path"]),
          "other paths are not marked")

    # Nothing changes: not the files, not git's view of them.
    v7 = make_vault(tmp / "h")
    for args in (("init", "-q"), ("add", "-A"), ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x")):
        subprocess.run(["git", "-C", str(v7), *args], check=True, capture_output=True)
    snap = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in v7.rglob("*") if p.is_file() and ".git" not in p.parts}
    status = subprocess.run(["git", "-C", str(v7), "status", "--porcelain"], capture_output=True, text=True).stdout
    scan(v7)
    after = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in v7.rglob("*") if p.is_file() and ".git" not in p.parts}
    status2 = subprocess.run(["git", "-C", str(v7), "status", "--porcelain"], capture_output=True, text=True).stdout
    check(snap == after and status == status2 == "", "the vault tree and git status are unchanged after a scan")

    # Size: a 1,500-note vault scans every topic without touching the budget.
    v8 = tmp / "i" / "vault"
    rows = ""
    for n in range(4):
        make_workspace(v8, f"Big{n}", {f"Notes/Note{n}x{i}.md": f"# Note {i}\n\nSee [[Note{n}x{(i + 1) % 375}]].\n" for i in range(375)})
        rows += f"| [[Projects/Big{n}/Overview]] | About {n} |\n"
    write(v8 / "Projects" / "WorkspaceIndex.md", "# I\n\n## Topic workspaces\n\n| W | A |\n|---|---|\n" + rows)
    t0 = time.monotonic()
    res = scan(v8)
    took = time.monotonic() - t0
    check(len(res["workspaces"]) == 4 and not any(f["code"] == "error" for g in res["workspaces"] for f in g["findings"])
          and took < ws_scan.BUDGET / 3, "a 1,500-note vault scans all topics inside the budget", f"{took:.1f}s")

    # -----------------------------------------------------------------------------------------
    section("Index checks")

    INDEX_CODES = {"topic-row-missing-folder", "no-index-row", "topic-row-no-about", "unreadable-row", "no-index"}

    def index_codes(res: dict) -> list[tuple[str, str]]:
        return sorted((g["workspace"], f["code"]) for g in res["workspaces"] for f in g["findings"]
                      if f["code"] in INDEX_CODES)

    v9 = make_vault(tmp / "j")
    check(index_codes(scan(v9)) == [], "a consistent index has no index findings", str(index_codes(scan(v9))))
    write(v9 / "Projects" / "WorkspaceIndex.md", INDEX + "".join(
        f"| [[Projects/{n}/Overview]] | about |\n" for n in ("Gone", "Linked", "NoConf", "NoOverview")))
    (tmp / "j" / "elsewhere").mkdir()
    (v9 / "Projects" / "Linked").symlink_to(tmp / "j" / "elsewhere")
    (v9 / "Projects" / "NoConf").mkdir()
    write(v9 / "Projects" / "NoConf" / "Overview.md", "# x\n")
    make_workspace(v9, "NoOverview")
    (v9 / "Projects" / "NoOverview" / "Overview.md").unlink()
    res = scan(v9)
    missing = {g["workspace"]: f["detail"] for g in res["workspaces"]
               for f in g["findings"] if f["code"] == "topic-row-missing-folder"}
    check(set(missing) == {"Projects/Gone", "Projects/Linked", "Projects/NoConf", "Projects/NoOverview"},
          "topic-row-missing-folder: no folder, a symlinked folder, no config, no Overview", str(missing))
    check(all("line " in d for d in missing.values()), "and each quotes the row's line number")

    v10 = make_vault(tmp / "k")
    make_workspace(v10, "Spare")
    make_workspace(v10, "Cafe\u0301")                                     # NFD on disk
    make_workspace(v10, "Shouty")
    write(v10 / "Projects" / "WorkspaceIndex.md", INDEX + "| [[Projects/shouty/Overview]] | about |\n"
          + "| [[Projects/Caf\u00e9/Overview]] | about |\n")
    codes = index_codes(scan(v10))
    check(codes == [("Projects/Spare", "no-index-row")],
          "no-index-row: a workspace no row names, but not one a differently cased or NFD row names", str(codes))
    write(v10 / "Projects" / "WorkspaceIndex.md", INDEX.replace("| Kitchen renovation |", "| Kitchen renovation |\n| [[Projects/RepoWs/Overview]] |  |")
          .replace("| Conference talks |", "|"))
    res = scan(v10)
    kinds = sorted(c for _w, c in index_codes(res))
    check("topic-row-no-about" in kinds, "topic-row-no-about for an empty About cell", str(kinds))

    v11 = make_vault(tmp / "l", INDEX + "\n## Notes\n\n| a | b |\n|--|--|\n| nothing here | x |\n")
    res = scan(v11)
    bad = [f for g in res["workspaces"] for f in g["findings"] if f["code"] == "unreadable-row"]
    check(len(bad) == 1 and "line 18" in bad[0]["detail"], "unreadable-row quotes the row's line number", str(bad))

    v12 = make_vault(tmp / "m")
    (v12 / "Projects" / "WorkspaceIndex.md").unlink()
    res = scan(v12)
    nos = [f for g in res["workspaces"] for f in g["findings"] if f["code"] == "no-index"]
    check(len(nos) == 1 and not [1 for g in res["workspaces"] for f in g["findings"] if f["code"] == "no-index-row"],
          "no-index once for a vault without an index, not one finding per workspace", str(res))
    write(v12 / "Projects" / "_index.md", INDEX)
    check(index_codes(scan(v12)) == [], "the legacy index name is read")
    v13 = make_vault(tmp / "n", "# Workspace Index\n\n| Repo path | Workspace |\n|---|---|\n| `a` | [[Projects/RepoWs/Overview]] |\n"
                     "| `b` | [[Projects/Kitchen/Overview]] |\n| `c` | [[Projects/Talks/Overview]] |\n")
    res = scan(v13)
    check(res["workspaces"] == [] and res["total"] == 0, "an index without a topic section means no topic workspaces", str(res))

    v14 = make_vault(tmp / "o")
    make_workspace(v14, "Spare")
    write(v14 / "Projects" / "WorkspaceIndex.md", INDEX + "| [[Projects/Gone/Overview]] |  |\n| nothing |\n")
    one = scan(v14, "--workspace", "Projects/Spare")
    check(index_codes(one) == [("Projects/Spare", "no-index-row")], "--workspace limits index findings to that workspace",
          str(index_codes(one)))
    allres = scan(v14)
    check(len(index_codes(allres)) > 2, "while the full scan reports the others", str(index_codes(allres)))

    # -----------------------------------------------------------------------------------------
    section("Freshness")

    def fresh_codes(res: dict, ws: str) -> list[tuple[str, str]]:
        return sorted((f["path"], f["code"]) for g in res["workspaces"] if g["workspace"] == ws
                      for f in g["findings"] if f["code"].startswith(("stale-", "index-", "unmaintainable")))

    v15 = make_vault(tmp / "p", settled=False)
    write(v15 / "Projects" / "Talks" / "Notes" / "Odd.md", "---\ntype: note\nnested:\n  a: 1\n---\n\n# Odd\n")
    write(v15 / "Projects" / "Talks" / "ThreadsIndex.md", "mine\n")
    (v15 / "Projects" / "Talks" / "TicketsIndex.md").symlink_to(tmp / "p" / "nowhere")
    snap = {p: p.read_bytes() for p in v15.rglob("*") if p.is_file()}
    res = scan(v15)
    talks = fresh_codes(res, "Projects/Talks")
    check(("Projects/Talks/Notes/Fine.md", "stale-meta") in talks and ("Projects/Talks/TopicIndex.md", "stale-index") in talks,
          "stale-meta and stale-index", str(talks))
    check(("Projects/Talks/ThreadsIndex.md", "index-blocked") in talks
          and ("Projects/Talks/TicketsIndex.md", "index-blocked") in talks,
          "index-blocked for a hand-written index and a symlinked one", str(talks))
    check(("Projects/Talks/Notes/Odd.md", "unmaintainable-meta") in talks, "unmaintainable-meta", str(talks))
    check({p: p.read_bytes() for p in v15.rglob("*") if p.is_file()} == snap, "files are unchanged after the scan")
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        v16 = make_vault(tmp / "q", settled=False)
        os.chmod(v16 / "Projects" / "Talks", 0o555)
        try:
            blocked = fresh_codes(scan(v16), "Projects/Talks")
        finally:
            os.chmod(v16 / "Projects" / "Talks", 0o755)
        check(("Projects/Talks/TopicIndex.md", "index-blocked") in blocked, "index-blocked for an index it cannot write",
              str(blocked))

    v17 = make_vault(tmp / "r")
    subprocess.run([PY, CLI, "maintain", "--vault", str(v17)], capture_output=True, check=True)
    res = scan(v17)
    check(all(not fresh_codes(res, g["workspace"]) for g in res["workspaces"]) and "note" not in res,
          "a workspace maintenance has just refreshed reports no freshness findings",
          str([fresh_codes(res, g["workspace"]) for g in res["workspaces"]]))

    v18 = make_vault(tmp / "s")
    write(v18 / "Projects" / ".dev-workbook-version", "99.0.0\n")
    res = scan(v18)
    check(all(not fresh_codes(res, g["workspace"]) for g in res["workspaces"]) and "99.0.0" in res.get("note", ""),
          "a vault recording a newer plugin version has no freshness findings and says why", str(res.get("note")))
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
