#!/usr/bin/env python3
"""Check topic workspaces' health and print one JSON object; writes nothing to the vault.

    workspace_scan.py [--vault PATH] [--workspace Projects/<Name>]

With no --workspace it scans every workspace in WorkspaceIndex.md's `## Topic workspaces` table;
with one it scans that workspace. For each scanned workspace it reports the lint findings for the
workspace's own notes (the same codes and details `dev-workbook lint` prints, as `path`, `code` and
`detail`), and the index findings about it.

It refuses, with a one-line reason on stderr and exit 1, a --workspace outside Projects/, one that
is missing or not a workspace, a symlink, under an unmanaged folder or outside the vault, and a
vault whose Projects/ folder is a symlink.

Everything in the result comes from synced notes, so every string is cut to one line with control
characters removed.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import vault_maintain as vm  # noqa: E402
import vault_settings  # noqa: E402
import workspace_context as wc  # noqa: E402
from dev_workbook_paths import resolve_vault  # noqa: E402

BUDGET = 90.0             # the whole scan, under the app's 120 s timeout for a CLI call
PER_WORKSPACE = 50        # findings shown for one workspace
TOTAL = 200               # findings shown in all
# Codes that come first: what the scan itself found about the workspace's upkeep, ahead of the
# note-format findings lint reports.
FIRST = {"stale-index", "stale-meta", "index-blocked", "unmaintainable-meta", "topic-row-missing-folder",
         "no-index-row", "topic-row-no-about", "unreadable-row", "no-index", "error"}
LINE_CAP = 400            # `dev-workbook lint` cuts each printed line to this many characters
POINTER = " (scripts/qualify_links.py does this)"


class Refusal(Exception):
    """The scan will not run, and says why in one line."""


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def folded(s: str) -> str:
    return nfc(s).casefold()


def finding(path: str, code: str, detail: str) -> dict:
    """One finding, every string on one line. The rendered `path: code — detail` line is cut as
    lint cuts it, so a long detail is shortened, never the path or code."""
    if code == "ambiguous-link":
        detail = detail.replace(POINTER, "")
    line = vm.one_line(vm.render_finding(path, code, detail), LINE_CAP)
    prefix = len(path) + len(code) + len(": ") + len(" — ")
    out = {"path": vm.one_line(path), "code": vm.one_line(code), "detail": line[prefix:]}
    if out["path"] != path:
        out["path_changed"] = True
    return out


# --- which workspaces --------------------------------------------------------------------------

def projects_dir(vault: Path) -> Path:
    projects = vault / "Projects"
    if projects.is_symlink():
        raise Refusal("the vault's Projects/ folder is a symlink")
    return projects


def workspace_folders(projects: Path) -> dict[str, str]:
    """Direct children of Projects/ that hold .vault-config.json, by NFC-casefolded name, as they
    are spelled on disk. A symlinked folder is not one."""
    found: dict[str, str] = {}
    try:
        entries = sorted(projects.iterdir())
    except OSError:
        return found
    for p in entries:
        if p.name.startswith(".") or p.is_symlink() or not p.is_dir():
            continue
        if (p / ".vault-config.json").is_file():
            found.setdefault(folded(p.name), p.name)
    return found


def topic_rows(vault: Path) -> list[wc.IndexRow]:
    rel, text = wc.read_index(vault)
    if rel is None:
        return []
    return [r for r in wc.index_rows(text) if r.section == "topic" and r.workspace]


def check_workspace(vault: Path, arg: str) -> Path:
    """The workspace folder `arg` names, or a Refusal."""
    p = Path(arg)
    if not arg or p.is_absolute() or any(part in ("", ".", "..") or part.startswith(".") for part in p.parts):
        raise Refusal(f"not a path inside the vault: {arg!r}")
    if len(p.parts) < 2 or nfc(p.parts[0]) != "Projects":
        raise Refusal(f"{arg!r} is outside Projects/: only a workspace under Projects/ can be scanned")
    projects = projects_dir(vault)
    cur = vault
    for part in p.parts:
        cur = cur / part
        if cur.is_symlink():
            raise Refusal(f"{arg!r} goes through a symlink")
    if any(folded(u) == folded(p.parts[0]) for u in vault_settings.unmanaged(vault)):
        raise Refusal(f"{arg!r} is under an unmanaged folder, which dev-workbook never changes")
    # The on-disk spelling, part by part: a name that differs only in letter case or Unicode form
    # is not this folder.
    cur = projects
    for part in p.parts[1:]:
        try:
            names = {nfc(c.name) for c in cur.iterdir()}
        except OSError:
            names = set()
        if nfc(part) not in names:
            raise Refusal(f"no such workspace: {arg!r}")
        cur = cur / next(c.name for c in cur.iterdir() if nfc(c.name) == nfc(part))
    try:
        if not cur.resolve().is_relative_to(vault.resolve()):
            raise Refusal(f"{arg!r} is outside the vault")
    except OSError:
        raise Refusal(f"no such workspace: {arg!r}")
    if not cur.is_dir() or not (cur / ".vault-config.json").is_file():
        raise Refusal(f"{arg!r} is not a workspace: it has no .vault-config.json")
    return cur


# --- index findings ----------------------------------------------------------------------------

INDEX_GROUP = "(index)"   # findings about the index as a whole, not about one workspace


def folder_problem(projects: Path, name: str) -> str | None:
    """Why a topic row's folder cannot be a workspace, or None when it can."""
    entry = None
    try:
        entry = next((c for c in sorted(projects.iterdir()) if folded(c.name) == folded(name)), None)
    except OSError:
        pass
    if entry is None or (not entry.is_symlink() and not entry.is_dir()):
        return "its folder does not exist"
    if entry.is_symlink():
        return "its folder is a symlink"
    if not (entry / ".vault-config.json").is_file():
        return "its folder has no .vault-config.json"
    overview = entry / "Overview.md"
    if overview.is_symlink() or not overview.is_file():
        return "its folder has no Overview.md"
    return None


def index_findings(vault: Path, projects: Path) -> list[tuple[str, dict]]:
    """(workspace the finding is about, finding) for the WorkspaceIndex.md checks: each topic row
    against its folder, each workspace folder against the rows. The workspace is `(index)` for a
    finding about the index as a whole."""
    rel, text = wc.read_index(vault)
    if rel is None:
        return [(INDEX_GROUP, finding("Projects/", "no-index", "there is no Projects/WorkspaceIndex.md"))]
    rows = wc.index_rows(text)
    out: list[tuple[str, dict]] = []
    folders = workspace_folders(projects)
    named = {folded(r.workspace.split("/", 1)[1]) for r in rows if r.workspace}

    def about(name: str) -> str:
        return "Projects/" + folders.get(folded(name), name)

    for r in rows:
        if r.unreadable:
            out.append((INDEX_GROUP, finding(rel, "unreadable-row", f"line {r.line}: the row names no workspace "
                                             "(it needs a [[Projects/<Name>/Overview]] link)")))
        if r.section != "topic" or not r.workspace:
            continue
        name = r.workspace.split("/", 1)[1]
        problem = folder_problem(projects, name)
        if problem:
            out.append((about(name), finding(rel, "topic-row-missing-folder",
                                             f"line {r.line}: the row for Projects/{name} cannot be used: {problem}")))
        if len(r.cells) < 2 or not r.cells[1]:
            out.append((about(name), finding(rel, "topic-row-no-about",
                                             f"line {r.line}: the row for Projects/{name} has no About text")))
    for key, name in folders.items():
        if key not in named:
            out.append((about(name), finding(rel, "no-index-row",
                                             f"Projects/{name} is a workspace folder with no row in {rel}")))
    return out


# --- lint findings -----------------------------------------------------------------------------

def lint_workspace(vault: Path, ws: Path, names: vm.VaultNames, all_ws: list[Path]) -> list[dict]:
    """The lint findings for the workspace's own notes, then those about its folder. A note inside
    a workspace nested in this one belongs to the nested workspace."""
    cfg = vm.Config.load(ws / ".vault-config.json")
    nested = [w for w in all_ws if w != ws and w.is_relative_to(ws)]
    notes = [n for n in vm.collect(ws, cfg) if not any(n.path.is_relative_to(w) for w in nested)]
    found = vm.lint_findings(ws, cfg, notes, names, vault)
    found += vm.workspace_folder_findings(vault, [ws])
    return [finding(*f) for f in found]


# --- freshness findings ------------------------------------------------------------------------

INDEX_FILES = ("TopicIndex.md", "TicketsIndex.md", "ThreadsIndex.md", "DecisionsIndex.md")


def freshness(vault: Path, ws: Path, names: vm.VaultNames, all_ws: list[Path]) -> list[dict]:
    """What maintenance would rewrite or refuse in this workspace right now, found by running it dry."""
    nested = [w for w in all_ws if w != ws and w.is_relative_to(ws)]
    sink = vm.DryRun()
    vm.maintain(ws, names, vault, sink)
    out = []
    for path, kind, message in sink.events:
        rel = path.relative_to(vault).as_posix()
        if path.parent == ws and path.name in INDEX_FILES:
            if kind == "would-write":
                out.append(finding(rel, "stale-index", "out of date: regenerated at the next sync or session end"))
            elif kind in ("refused", "error"):
                out.append(finding(rel, "index-blocked", message.replace(f"vault-maintain: {ws.name}: ", "", 1)))
        elif not any(path.is_relative_to(w) for w in nested):
            if kind == "would-write":
                out.append(finding(rel, "stale-meta", "derived frontmatter is out of date: rewritten at the next sync "
                                   "or session end"))
            elif kind == "skipped":
                out.append(finding(rel, "unmaintainable-meta", "frontmatter uses YAML maintenance cannot rewrite "
                                   "safely (nested keys, block scalars or comments), so the note is left unmaintained"))
    return out


# --- the scan ----------------------------------------------------------------------------------

def timer_available() -> bool:
    return hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread()


def slice_for(remaining: float, left: int) -> float:
    """What one workspace may take: an even share of what is left, so a slow one cannot starve the
    rest, and what a quick one leaves over goes to those after it."""
    return remaining / left


def error(ws_rel: str, detail: str) -> dict:
    return finding(f"{ws_rel}/", "error", detail)


def order(findings: list[dict]) -> list[dict]:
    return sorted(findings, key=lambda f: f["code"] not in FIRST)      # stable


def limit(groups: list[dict]) -> tuple[list[dict], int, int]:
    """Order, cap and count: workspaces with upkeep findings first, each showing at most PER_WORKSPACE
    findings, the whole result at most TOTAL. `total` and `shown` say what was left out."""
    for g in groups:
        g["findings"] = order(g["findings"])
    groups = sorted(groups, key=lambda g: not any(f["code"] in FIRST for f in g["findings"]))
    room, total = TOTAL, 0
    for g in groups:
        g["total"] = len(g["findings"])
        total += g["total"]
        g["findings"] = g["findings"][:min(PER_WORKSPACE, room)]
        g["shown"] = len(g["findings"])
        room -= g["shown"]
    return groups, total, TOTAL - room


def scan(vault: Path, workspace: str | None = None) -> dict:
    projects = projects_dir(vault)
    if workspace is not None:
        targets = [check_workspace(vault, workspace)]
    else:
        folders = workspace_folders(projects)
        targets, seen = [], set()
        for row in topic_rows(vault):
            key = folded(row.workspace.split("/", 1)[1])
            if key in folders and key not in seen:
                seen.add(key)
                targets.append(projects / folders[key])
    notes: list[str] = []
    timed = timer_available()
    if not timed:
        notes.append("This scan has no time limit here: no interval timer is available, so a slow "
                     "vault can take as long as it takes.")
    deadline = time.monotonic() + BUDGET
    groups: list[dict] = []
    names = all_ws = None
    mine = vm.own_version()
    newer = vm.newer_recorded(vault, mine)
    if newer:
        notes.append(f"The vault records plugin version {newer}, newer than this one ({mine}), so generated "
                     "indexes and derived frontmatter are not checked: only a newer plugin may rewrite them.")
    for i, ws in enumerate(targets):
        rel = ws.relative_to(vault).as_posix()
        remaining = deadline - time.monotonic()
        if timed and remaining <= 0:
            groups.append({"workspace": rel, "findings": [error(
                rel, f"not scanned: the scan's {BUDGET:g} s time budget ran out before it reached this workspace")]})
            continue
        try:
            with vm.time_limit(slice_for(remaining, len(targets) - i) if timed else 1e9):
                if names is None:
                    names, all_ws = vm.VaultNames.scan(vault), vm.find_workspaces(vault)
                found = lint_workspace(vault, ws, names, all_ws)
                if not newer:
                    found += freshness(vault, ws, names, all_ws)
        except vm.Overrun:
            found = [error(rel, "scan stopped: this workspace ran out of its share of the time budget")]
        except Exception as exc:                       # noqa: BLE001 - one workspace must not hide the rest
            found = [error(rel, f"{type(exc).__name__}: {exc}")]
        groups.append({"workspace": rel, "findings": found})
    index = index_findings(vault, projects)
    if workspace is not None:
        mine = folded(targets[0].name) if targets[0].parent == projects else None
        index = [(w, f) for w, f in index if mine and folded(w.split("/", 1)[-1]) == mine]
    by_name = {g["workspace"]: g for g in groups}
    for w, f in index:
        if w not in by_name:
            by_name[w] = {"workspace": w, "findings": []}
            groups.append(by_name[w])
        by_name[w]["findings"].append(f)
    groups, total, shown = limit(groups)
    out = {"vault": str(vault), "scope": "all" if workspace is None else targets[0].relative_to(vault).as_posix(),
           "total": total, "shown": shown, "workspaces": groups}
    if notes:
        out["note"] = " ".join(notes)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--vault")
    ap.add_argument("--workspace")
    a = ap.parse_args(argv)
    vault = resolve_vault(a.vault)
    if vault is None or not vault.is_dir():
        print(f"workspace_scan: vault not found: {vault}", file=sys.stderr)
        return 2
    vault = Path(vault).resolve()
    try:
        result = scan(vault, a.workspace)
    except Refusal as exc:
        print(f"dev-workbook scan: {vm.one_line(exc, 300)}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
