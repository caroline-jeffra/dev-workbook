#!/usr/bin/env python3
"""Find groups of notes in one topic workspace that could be split off, and print one JSON object.
Writes nothing to the vault.

    workspace_split.py [--vault PATH] --workspace Projects/<Name>

A topic workspace grows by chat, so unrelated subjects pile into one. Topic workspaces have no
topics map, so the [[wikilinks]] between notes are the only grouping signal. This reads the links
between the workspace's own notes as a graph, runs label propagation over it 50 times, keeps the
edges whose two ends land in the same group in at least 90% of the runs, and reports each connected
set of kept edges that is a small, tightly linked group as a candidate for a new workspace.

Nodes are the workspace's notes except its structural root files, logs, notes of an index type and
generated notes. An edge is a wikilink in a note's prose that names exactly one other node, resolved
by path suffix as the vault's other link checks do. A link that adds no edge is counted under
`dropped`, so an empty result can be explained.

It refuses, with a one-line reason on stderr and exit 1, a --workspace outside Projects/, one that is
missing or not a workspace, a symlink, one that is not a row under the index's `## Topic workspaces`.

Everything in the result comes from synced notes, so titles are cut to one line with control
characters removed.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import vault_maintain as vm  # noqa: E402
import workspace_scan as ws_scan  # noqa: E402
from dev_workbook_paths import resolve_vault  # noqa: E402

RUNS = 50                 # label-propagation runs
SWEEPS = 100              # most sweeps in one run
THRESHOLD = 0.9           # an edge is kept when its ends share a label in this share of the runs
MIN_SIZE = 3              # fewest notes in a candidate
MAX_SHARE = 0.5           # a candidate holds at most this share of the nodes
MIN_COHESION = 0.8
MIN_WEAK_COHESION = 0.6   # below MIN_COHESION but this high: reported as `weaker`, a less clear-cut split
UNLINKED_SHOWN = 10
TITLE_CAP = 200


class Refusal(ws_scan.Refusal):
    """The split will not run, and says why in one line."""


def nfc(s: str) -> str:
    return ws_scan.nfc(s)


# --- which workspace ---------------------------------------------------------------------------

def check_topic(vault: Path, arg: str) -> Path:
    """The topic workspace folder `arg` names, or a Refusal."""
    ws = ws_scan.check_workspace(vault, arg)
    projects = ws_scan.projects_dir(vault)
    rows = {ws_scan.folded(r.workspace.split("/", 1)[1]) for r in ws_scan.topic_rows(vault)}
    if ws.parent != projects or ws_scan.folded(ws.name) not in rows:
        raise Refusal(f"{arg!r} is not a topic workspace: it has no row under `## Topic workspaces` in "
                      "Projects/WorkspaceIndex.md, and only a topic workspace can be split")
    return ws


# --- the graph ---------------------------------------------------------------------------------

def suffix_index(paths: list[str]) -> dict[str, list[str]]:
    """Each trailing part of every note path (folded, no `.md`) -> the notes it names. A link
    target names the notes whose path equals it or ends with `/` + it."""
    index: dict[str, list[str]] = {}
    for p in paths:
        parts = ws_scan.folded(p).split("/")
        for i in range(len(parts)):
            index.setdefault("/".join(parts[i:]), []).append(p)
    return index


def is_node(n: vm.Note, ws: Path, cfg: vm.Config) -> bool:
    rel = n.path.relative_to(ws)
    if len(rel.parts) == 1 and n.name in vm.ROOT_FILES:
        return False
    if n.doctype == "log" or cfg.folders.get("log", "Log") in rel.parts[:-1]:
        return False
    if n.doctype in cfg.index_types:
        return False
    return vm.GENERATED_MARKER not in n.body


def build(vault: Path, ws: Path) -> dict:
    """The workspace's nodes and edges, and what was left out."""
    ws_rel = ws.relative_to(vault).as_posix()
    cfg = vm.Config.load(ws / ".vault-config.json")
    nested = [w.relative_to(vault).as_posix() + "/" for w in vm.find_workspaces(vault)
              if w != ws and w.is_relative_to(ws)]
    notes = [n for n in vm.collect(ws, cfg)
             if not any(n.path.relative_to(vault).as_posix().startswith(w) for w in nested)]
    nodes = [n for n in notes if is_node(n, ws, cfg)]
    by_path = {n.path.relative_to(vault).with_suffix("").as_posix(): n for n in nodes}
    index = suffix_index(sorted(vm.VaultNames.scan(vault).paths))
    mine = ws_rel + "/"

    edges: set[tuple[str, str]] = set()
    dropped = {"excluded": 0, "other_workspace": 0, "ambiguous": 0, "broken": 0}
    outside: Counter = Counter()
    for src, n in by_path.items():
        for target in vm.link_targets(vm.strip_code(n.body)):
            hits = index.get(ws_scan.folded(target.strip("/")), [])
            if len(hits) > 1:
                dropped["ambiguous"] += 1
            elif not hits:
                dropped["broken"] += 1
            elif hits[0] in by_path:
                if hits[0] != src:
                    edges.add((min(src, hits[0]), max(src, hits[0])))
            elif hits[0].startswith(mine) and not any(hits[0].startswith(w) for w in nested):
                dropped["excluded"] += 1
            else:
                dropped["other_workspace"] += 1
                outside[src] += 1
    return {"workspace": ws_rel, "nodes": by_path, "edges": edges, "dropped": dropped, "outside": outside}


# --- consensus ---------------------------------------------------------------------------------

def propagate(adj: list[list[int]], seed: int) -> tuple[list[int], bool]:
    """One run of asynchronous label propagation: (a label per node, whether it settled)."""
    rng = random.Random(seed)
    label = list(range(len(adj)))
    for _ in range(SWEEPS):
        order = list(range(len(adj)))
        rng.shuffle(order)
        changed = False
        for v in order:
            if not adj[v]:
                continue
            counts = Counter(label[u] for u in adj[v])
            top = max(counts.values())
            tied = sorted(k for k, c in counts.items() if c == top)
            if label[v] in tied:
                continue
            label[v] = tied[0] if len(tied) == 1 else tied[rng.randrange(len(tied))]
            changed = True
        if not changed:
            return label, True
    return label, False


def consensus(size: int, edges: list[tuple[int, int]]) -> tuple[list[list[int]], int]:
    """The groups (connected sets of consensus edges, each sorted, ordered by first member) and how
    many runs hit the sweep cap."""
    adj: list[list[int]] = [[] for _ in range(size)]
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    agree = [0] * len(edges)
    unconverged = 0
    for seed in range(RUNS):
        label, settled = propagate(adj, seed)
        unconverged += not settled
        for i, (a, b) in enumerate(edges):
            agree[i] += label[a] == label[b]
    parent = list(range(size))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for (a, b), n in zip(edges, agree):
        if n >= THRESHOLD * RUNS - 1e-9:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    groups: dict[int, list[int]] = {}
    for v in range(size):
        groups.setdefault(find(v), []).append(v)
    return [groups[k] for k in sorted(groups)], unconverged


# --- the result --------------------------------------------------------------------------------

def split(vault: Path, workspace: str) -> dict:
    ws = check_topic(vault, workspace)
    g = build(vault, ws)
    ws_rel = g["workspace"]
    paths = sorted(g["nodes"], key=lambda p: nfc(p))              # the order every run starts from
    pos = {p: i for i, p in enumerate(paths)}
    edges = sorted((min(pos[a], pos[b]), max(pos[a], pos[b])) for a, b in g["edges"])
    groups, unconverged = consensus(len(paths), edges)
    degree = Counter(v for e in edges for v in e)

    candidates, weaker = [], []
    for members in groups:
        if len(members) < MIN_SIZE or len(members) > MAX_SHARE * len(paths):
            continue
        inside = set(members)
        internal = sum(1 for a, b in edges if a in inside and b in inside)
        external = sum(1 for a, b in edges if (a in inside) != (b in inside))
        cohesion = internal / (internal + external) if internal + external else 0.0
        if cohesion < MIN_WEAK_COHESION:
            continue
        rows = []
        for v in members:
            n = g["nodes"][paths[v]]
            title = n.meta.get("title")
            rows.append({"path": paths[v] + ".md",
                         "to": n.path.relative_to(ws).as_posix(),
                         "title": vm.one_line(title if isinstance(title, str) and title.strip() else n.name,
                                              TITLE_CAP),
                         "type": vm.one_line(n.doctype, 60)})
        group = {"notes": rows, "internal_links": internal, "external_links": external,
                 "outside_links": sum(g["outside"][paths[v]] for v in members),
                 "cohesion": round(cohesion, 2), "_key": cohesion}
        (candidates if cohesion >= MIN_COHESION else weaker).append(group)
    for found in (candidates, weaker):
        found.sort(key=lambda c: (-len(c["notes"]), -c["_key"], nfc(c["notes"][0]["path"])))
        for c in found:
            del c["_key"]
    lonely = [p for p in paths if degree[pos[p]] == 0]
    return {"workspace": vm.one_line(ws_rel), "notes": len(paths), "links": len(edges), "runs": RUNS,
            "threshold": THRESHOLD, "unconverged_runs": unconverged, "candidates": candidates,
            "weaker": weaker,
            "unlinked": {"count": len(lonely), "paths": [p + ".md" for p in lonely[:UNLINKED_SHOWN]]},
            "dropped": g["dropped"]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--vault")
    ap.add_argument("--workspace", required=True)
    a = ap.parse_args(argv)
    vault = resolve_vault(a.vault)
    if vault is None or not vault.is_dir():
        print(f"workspace_split: vault not found: {vault}", file=sys.stderr)
        return 2
    vault = Path(vault).resolve()
    try:
        result = split(vault, a.workspace)
    except ws_scan.Refusal as exc:
        print(f"dev-workbook split: {vm.one_line(exc, 300)}", file=sys.stderr)
        return 1
    except Exception as exc:                           # noqa: BLE001 - one line, never a traceback
        text = f"{type(exc).__name__}: {exc}".replace(str(vault) + "/", "").replace(str(vault), "<vault>")
        print(f"dev-workbook split: failed: {vm.one_line(text, 300)}", file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
