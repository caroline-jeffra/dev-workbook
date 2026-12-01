## Topic workspace (no code repo)

A topic workspace has the same layout as a repo workspace ([scaffold.md](../scaffold.md)). Two things differ: its index row, and its Overview.

**Index row:** under its own section of `Projects/WorkspaceIndex.md`, below the repo table. Add the section with the first topic workspace. Repo matching never reads it.

```markdown
## Topic workspaces

| Workspace | About |
|-----------|-------|
| [[HomeRenovation/Overview]] | Kitchen and bathroom work |
```

**Overview:** `**About:**` stands where a repo has its path, and there is no Trackers section unless one is used. Rewrite it in place on every close-out, as for any Overview ([overview.md](overview.md)).

```markdown
---
type: overview
status: active
---

# <Readable name>

**About:** <one line: what the workspace is for>

**Current focus:** <one line>

## Next up

## What this is

<What the topic or project is, and why the user keeps coming back to it.>

## Map

- [[<Workspace>/ProgressLog|ProgressLog]] · [[<Workspace>/TopicIndex|TopicIndex]] · [[<Workspace>/DecisionsIndex|DecisionsIndex]] · [[<Workspace>/ThreadsIndex|ThreadsIndex]]
```
