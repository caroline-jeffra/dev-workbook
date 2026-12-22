#!/usr/bin/env python3
"""A grouped workspace behaves as a flat one does, in every command and app tool.

Builds one vault twice, with its workspaces at `Projects/<Name>/` and at `Projects/Work/<Name>/`,
runs the same steps on both and compares what they print and the files they leave, with `Work/`
taken out. Code that assumes `Projects/<Name>/` shows up here as a difference, so a new command or
tool that takes a workspace or a note under Projects/ belongs in STEPS or TOOLS. Run directly:

    python3 tests/test-group-parity.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = str(ROOT / "bin" / "dev-workbook")
SERVER = str(ROOT / "app" / "server.py")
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
            print(f"       {detail[:1500]}")


def section(title: str) -> None:
    print(f"\n\033[1m{title}\033[0m")


TMP = Path(tempfile.mkdtemp(prefix="dev-workbook-parity.")).resolve()
CODE = TMP / "code"
ENV = {k: v for k, v in os.environ.items()
       if k not in ("DEVWB_VAULT", "OBSIDIAN_VAULT", "CLAUDE_JOB_DIR", "CLAUDE_PLUGIN_ROOT")}
ENV.update(HOME=str(TMP / "home"), XDG_CONFIG_HOME=str(TMP / "xdg"), XDG_STATE_HOME=str(TMP / "state"),
           CODE_ROOT=str(CODE), PYTHONDONTWRITEBYTECODE="1", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
(TMP / "home").mkdir()


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=ENV, check=True, capture_output=True)


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def make_vault(name: str, group: str) -> Path:
    """`group` is '' or 'Work/'. App is a repo workspace, Garden a topic one."""
    v = TMP / name
    p = v / "Projects"
    write(p / "WorkspaceIndex.md",
          "# Project Workspaces\n\n| Repo path | Workspace |\n|---|---|\n"
          f"| app | [[{group}App/Overview]] |\n\n## Topic workspaces\n\n| Workspace | About |\n|---|---|\n"
          f"| [[{group}Garden/Overview]] | The garden |\n")
    write(v / "TasksArchive.md", "# Tasks archive\n")
    for ws in ("App", "Garden"):
        d = p / group / ws
        write(d / ".vault-config.json", json.dumps({"project": ws.lower(), "topics": {}}))
        write(d / "Overview.md", f"---\ntype: overview\nstatus: active\n---\n\n# {ws}\n\n"
              "**Current focus:** the thing\n\n## Next up\n\n- [[Plan]]\n")
        write(d / "ProgressLog.md", "---\ntype: log-index\nstatus: reference\n---\n\n# Progress log\n\n"
              f"- **[[{group}{ws}/Log/2026-12-01|2026-12-01]]** — used [[SpentIndexed]]\n")
        write(d / "Log" / "2026-12-01.md", "---\ntype: log\ndate: 2026-12-01\n---\n\n# 2026-12-01\n\n"
              "- **Did:** read [[SpentLogged]]\n")
        # Shared.md is in both workspaces, so a bare link to it is ambiguous outside them.
        write(d / "Notes" / "Shared.md", "---\ntype: note\nstatus: reference\n---\n\n# Shared\n\n[[Plan]]\n")
        write(d / "Notes" / "Links.md", "---\ntype: note\nstatus: reference\n---\n\n# Links\n\n"
              f"[[Shared]] [[{group}{ws}/Notes/Shared]] [[Notes/Shared]]\n")
    write(p / group / "App" / "Threads" / "Plan.md", "---\ntype: thread\nstatus: open\n---\n\n# Plan\n\n[[Needed]]\n")
    for n in ("SpentLogged", "SpentIndexed", "Needed"):
        write(v / "Resources" / f"{n}.md", f"---\ntype: reference\n---\n\n# {n}\n")
    git(v, "init", "-q")
    git(v, "add", "-A")
    git(v, "commit", "-qm", "init")
    return v


def plain(text: str, v: Path, group: str) -> str:
    """Output with the vault's own path and its group taken out."""
    return text.replace(str(v), "<vault>").replace(group, "") if group else text.replace(str(v), "<vault>")


def closeout(archive: str) -> str:
    return json.dumps({"date": "2026-12-02", "headline": "a day", "did": ["did it"], "archive": archive})


# (arguments, stdin); `{g}` is the group prefix. Read-only commands first, then the ones that write.
STEPS: list[tuple[list[str], str | None]] = [
    (["context", "--repo", str(CODE / "app")], None),
    (["brief", "--repo", str(CODE / "app")], None),
    (["brief", "--workspace", "Projects/{g}Garden"], None),
    (["brief", "--workspace", "Projects/{g}Garden/"], None),
    (["brief", "--workspace", "Projects/{g}Nope"], None),
    (["lint"], None),
    (["scan"], None),
    (["scan", "--workspace", "Projects/{g}Garden"], None),
    (["split", "--workspace", "Projects/{g}Garden"], None),
    (["split", "--workspace", "Projects/{g}App"], None),
    (["delete", "--dry-run", "Resources/Needed.md"], None),
    (["delete", "Resources/SpentLogged.md"], None),
    (["delete", "Resources/SpentIndexed.md"], None),
    (["delete", "Projects/{g}App/Notes/Links.md"], None),
    (["closeout", "--repo", str(CODE / "app")], closeout("app work")),
    (["closeout", "--workspace", "Projects/{g}Garden"], closeout("garden work")),
    (["closeout", "--workspace", "Projects/{g}Garden"], closeout("garden work")),
    (["rename", "Projects/{g}App/Notes/Shared.md", "Projects/{g}App/Notes/Common.md"], None),
    (["qualify"], None),
    (["maintain"], None),
    (["lint"], None),
    (["scan"], None),
    (["brief", "--repo", str(CODE / "app")], None),
]

# (tool, arguments) for the desktop app's server, in one session.
TOOLS: list[tuple[str, dict]] = [
    ("list_workspaces", {}),
    ("workspace_brief", {"workspace": "Projects/{g}Garden"}),
    ("read_note", {"path": "Projects/{g}Garden/Overview.md"}),
    ("scan_workspace", {"workspace": "Projects/{g}Garden"}),
    ("scan_workspace", {"workspace": "Projects/{g}App"}),
    ("find_splits", {"workspace": "Projects/{g}Garden"}),
    ("rename_note", {"path": "Projects/{g}Garden/Overview.md", "new_path": "Projects/{g}Garden/Notes/Gone.md"}),
    ("rename_note", {"path": "Projects/{g}Garden/Notes/Shared.md", "new_path": "Projects/{g}Garden/Notes/Beds.md"}),
    ("delete_note", {"path": "Resources/SpentLogged.md", "dry_run": True}),
    ("delete_note", {"path": "Resources/Needed.md", "dry_run": True}),
    ("closeout", {"workspace": "Projects/{g}Garden", "request": json.loads(closeout("garden work"))}),
]


def run_cli(v: Path, group: str) -> list[str]:
    out = []
    for args, stdin in STEPS:
        args = [a.replace("{g}", group) for a in args]
        r = subprocess.run([sys.executable, BIN, args[0], "--vault", str(v), *args[1:]], input=stdin,
                           capture_output=True, text=True, env=ENV)
        out.append(plain(f"exit {r.returncode}\n{r.stdout}{r.stderr}", v, group))
    return out


def run_app(v: Path, group: str) -> list[str]:
    msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
             "params": {"protocolVersion": "2025-11-25", "clientInfo": {"name": "test", "version": "0"}}}]
    for i, (tool, args) in enumerate(TOOLS, 1):
        args = {k: a.replace("{g}", group) if isinstance(a, str) else a for k, a in args.items()}
        msgs.append({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": tool, "arguments": args}})
    r = subprocess.run([sys.executable, SERVER], input="".join(json.dumps(m) + "\n" for m in msgs),
                       capture_output=True, text=True, env={**ENV, "DEVWB_VAULT": str(v)}, timeout=120)
    got = {m.get("id"): m for m in map(json.loads, r.stdout.splitlines())}
    return [plain(json.dumps(got.get(i), ensure_ascii=False), v, group) for i in range(1, len(TOOLS) + 1)]


def tree(v: Path, group: str) -> dict[str, str]:
    return {plain(p.relative_to(v).as_posix(), v, group): plain(p.read_text(encoding="utf-8"), v, group)
            for p in sorted(v.rglob("*")) if p.is_file() and ".git" not in p.relative_to(v).parts}


def compare(names: list[str], flat: list[str], grouped: list[str]) -> None:
    for name, a, b in zip(names, flat, grouped):
        check(a == b, name, f"flat:    {a}\n       grouped: {b}")


def compare_trees(flat: dict[str, str], grouped: dict[str, str]) -> None:
    check(sorted(flat) == sorted(grouped), "the same files are left behind", str(sorted(set(flat) ^ set(grouped))))
    differ = [p for p in flat if p in grouped and flat[p] != grouped[p]]
    check(not differ, "with the same text", "\n".join(f"{p}\nflat: {flat[p]}\ngrouped: {grouped[p]}" for p in differ[:1]))


(CODE / "app").mkdir(parents=True)
git(CODE / "app", "init", "-q")
git(CODE / "app", "commit", "-q", "--allow-empty", "-m", "init")

section("commands")
F, G = make_vault("cli-flat", ""), make_vault("cli-grouped", "Work/")
flat, grouped = run_cli(F, ""), run_cli(G, "Work/")
compare([" ".join(a[:1] + [x.replace("{g}", "").replace(str(CODE), "<code>") for x in a[1:]]) for a, _ in STEPS],
        flat, grouped)
compare_trees(tree(F, ""), tree(G, "Work/"))
# Equal failures would also compare equal, so check the steps did their work.
check(flat[0].startswith("exit 0") and "match=path" in flat[0], "context matched the repo", flat[0])
check([o.split("\n", 1)[0] for o in flat[10:14]] == ["exit 1", "exit 0", "exit 0", "exit 1"],
      "delete refused the linked and workspace notes, and deleted the two only history links to", str(flat[10:14]))
check("created" in flat[15] and "rewrote" in flat[17], "closeout and rename wrote", flat[15] + flat[17])

section("app tools")
F, G = make_vault("app-flat", ""), make_vault("app-grouped", "Work/")
flat, grouped = run_app(F, ""), run_app(G, "Work/")
compare([f"{t} {a.get('path') or a.get('workspace') or ''}".replace("{g}", "").strip() for t, a in TOOLS], flat, grouped)
compare_trees(tree(F, ""), tree(G, "Work/"))
errors = [i for i, o in enumerate(flat) if o == "null" or '"isError": true' in o]
check(errors == [4, 6, 9], "only the refusals failed: a repo workspace, an Overview, a linked note", str([(TOOLS[i], flat[i][:300]) for i in errors]))

print(f"\n{PASS} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
