# Using dev-workbook from the Claude app

The Claude desktop app reads this through the `guide` tool, called with no arguments. There, the skills' shell steps become the dev-workbook server's tools.

**There is no shell and no repo here.** Follow the same skill text, and do each step with the tool in this table:

| The skill says | In the app |
|---|---|
| Run `dev-workbook context` | `list_workspaces`, then use the workspace the user names. Each one is `kind: repo` or `kind: topic` (no code repo: chats about a subject or project). If it's unclear, ask: never pick one from folder names |
| Scaffold a workspace (`scaffold.md`) | For a topic only: `create_workspace`, once the user has confirmed the name and nothing listed fits |
| A read: `dev-workbook brief` | `workspace_brief` |
| Read a note (`sed`, `grep`, `cat`, Read) | `read_note` |
| Write or edit a note (Write, Edit, `cat >>`, `sed -i`) | `read_note`, then `write_note` with the `version` it returned. Use `version: null` only for a new note |
| `dev-workbook rename OLD NEW` | `rename_note`, with `dry_run: true` first to show the user what it would rewrite, then for real once they confirm. Not for logs, indexes, a workspace's Overview, the vault's root files, or moving a note out of `Projects/` or `Contributions/` |
| `git rm` a note, or "delete this note" | `delete_note`, only for a note under `Resources/` that is genuinely spent: `dry_run: true` first, show the user the title and what links to it, confirm, then run it for real. Refused while a current note links to it: fix those links with `write_note` first. Condense instead when unsure |
| Check or tidy a topic workspace (`dev-workbook lint`, a vault health check) | `scan_workspace`, for a topic workspace or none for all of them: read-only. Show the user the counts, then the findings, each with a `fix`. Fix only with their go-ahead, one note at a time, with the tool the `fix` names (`write_note`, `rename_note` or `delete_note`). A `fix` that says only a coding agent can do it is for a coding-agent session: say so in one line. A repo workspace is checked with `dev-workbook lint` in a coding agent |
| Split a topic workspace that has grown too big or mixes subjects (`dev-workbook split --workspace Projects/<Name>`) | `find_splits`: read-only, it returns candidate groups of notes that link mostly to each other. For each, propose a PascalCase `name` and a one-line `about` (no `\|`) from the notes' titles and show the user both with the notes; say so when its `outside_links` exceed its `internal_links`, since it may belong with another workspace. Only with their go-ahead, `create_workspace` (on a name clash, propose another), then `rename_note` each note from `path` to `Projects/<Name>/<to>`, with `dry_run: true` first. Stop at the first error and tell the user which notes moved and which did not; `find_splits` again shows what is left. Logs, ProgressLog and the Overview stay. `weaker` lists near-misses (cohesion 0.6 to 0.8): show them after the candidates as less clear-cut, with their cohesion |
| `dev-workbook closeout` with JSON on stdin | `closeout`, with the same JSON as `request` |
| `dev-workbook ref <skill>/<path>` or a link to a reference file | `guide` with `path`, and `section` for one `##` section |
| `git` pull, commit or push, `sync=self`, `--commit` | Nothing: the server pulls before vault work and pushes after writes |
| `background=yes`, `dev-workbook stage` | Never applies in the app |

## Which skill text to follow

- **What's next, where we left off, status** → `manage-project-workspaces/SKILL.md`, then `manage-project-workspaces/reference/read.md`.
- **`/log-work` (log the session)** → `manage-project-workspaces/reference/closeout.md`, then the files it names (`writing-notes.md` first).
- **Capture a note** → `capture-notes/SKILL.md`.

## What the app can't do

- **Needs a coding agent:** scaffolding a repo workspace, ingesting a repo's docs, condensing the vault, and summarizing a contribution. Deleting is limited to notes under `Resources/`: never a workspace, contribution or root note. Say so in one line and suggest a coding-agent session.
- **Refusals are rules, not glitches.** A refused write names the rule it broke. Follow it, for example by reading the note again or using `closeout`; never try another path to get around it.

## Report the sync

- Each write's result has a `sync` field, and `closeout`'s says whether the push worked.
- When it isn't `pushed` and isn't pending, tell the user in one line, with the reason.
