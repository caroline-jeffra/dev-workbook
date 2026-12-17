# Writing to the workspace

Applies to every write — the `/log-work` close-out, recording a decision or thread. If the workspace or a vault-level file is missing, read [scaffold.md](scaffold.md) first.

Read [writing-notes.md](writing-notes.md) before writing: current state versus history, writing style and length budgets, links, and the frontmatter you write. Then read only the structure.md sections the write needs, each with `sed -n '/^## <Heading>/,/^## /p' "<skill dir>/reference/structure.md"` (`<skill dir>` is this skill's base directory) rather than reading the whole file:

| Writing | `## <Heading>` to read (a prefix is enough) |
|---|---|
| A new note, or a rename | `Naming`, `Structured layout` (which folder, which type, whether a ticket earns its own note) |
| Closing a thread | `Closing a thread` |
| Superseding a decision | `Superseding` |

The rest of the contract is in [structure.md](structure.md). Read the template for each type you write, and only that one (`Overview.md`: [templates/overview.md](templates/overview.md)).

**Read only when it applies:**

| When | Read |
|---|---|
| Recording or superseding a decision, closing a thread, starting a playbook, drawing a diagram, or deleting or renaming a note | [note-types.md](note-types.md) |
| The vault disagrees with these instructions | [vault-conflicts.md](vault-conflicts.md) |
| The context line said `background=yes` | [background.md](background.md) — every vault write is staged |
| `dev-workbook closeout` is unavailable or fails | [closeout-manual.md](closeout-manual.md) |

## When to log progress

Progress logging is **not** continuous. Do not append ProgressLog entries, Decisions, thread updates, or TasksArchive rows mid-session as work happens — that noise interrupts the actual coding work. Write to the vault only on one of these two triggers:

- **The user types `/log-work`** — alone or inside a longer prompt. The `log-work` skill runs the whole close-out below at `/log-work`'s position in the message, covering the work up to that point.
- **The user asks for one specific write** — "record this decision" or "close this thread" — which makes that one write and no close-out.

"log progress", "update the vault", "wrap up" and "close out the session" no longer trigger a write: say that `/log-work` does it, and write nothing.

When `/log-work` fires, do the whole write in one pass. If the context line said `match=basename`, the workspace was found only by repo name and another checkout holds its indexed path: **confirm `workspace` with the user before the first write**, pass it to `closeout` as `--workspace <workspace>`, and on a no write nothing and treat the repo as `unmatched`. A topic workspace the user named is always passed as `--workspace`. Then, in this order: rewrite each touched ticket's `**Status:**` and `**Next:**` and `## Next up`, update threads (closing any that finished), playbooks, decisions and `TimeTracking.md` as needed, then make **one `dev-workbook closeout` call, last**, for the day's log, its ProgressLog line and the day's [[TasksArchive]] row. The JSON goes on stdin through a quoted heredoc; add `--commit` when `sync=self`:

```
dev-workbook closeout [--commit] <<'DEVWB_CLOSEOUT_JSON'
{"date": "2026-11-23", "headline": "...", "did": ["..."], "decided": [], "learned": [],
 "case_study": [], "links": [], "archive": "..."}
DEVWB_CLOSEOUT_JSON
```

`date` is the day the session **started**; `headline` is at most 12 words; `archive` is optional; pass `project` (its alias) only on a project's first archive entry. JSON-escape `"` and `\` in clauses. A second close-out the same day is the same call. Exit 3 writes nothing: on `input:` fix the JSON and rerun once; on `match=basename` confirm as above, never write by hand; otherwise, or if it is unavailable or fails, write by hand from [closeout-manual.md](closeout-manual.md).

- **`sync=self`** — the `--commit` call ends with `commit=<sha>|none|failed pushed=yes|no|no-remote`; on `commit=failed` or `pushed=no`, tell the user and leave the vault as it is.

## Step 4 — Write back (on trigger only)

This step runs only when one of the triggers in "When to log progress" above fires — `/log-work`, or the one specific write the user asked for. It is not something to do as work happens.

Golden rule: **never overwrite existing content.** Read the file, then append or edit in place. Create a file (with its header) only if it is absent. Keep each write incremental.

### Write one note per fact

- **The day's log and its ProgressLog line** — written by the `closeout` call. **No `Next:` line.** Never append a dated entry to the root `ProgressLog.md` itself — it is an index. Edit the log by hand only to fix an earlier line the day's later work made wrong.
- **Case-study flags** — reviews and interviews ask for specific examples, and the session is often the only record of the best. Before the close-out call, check the session's work against the prompts in `$DEVWB_VAULT/Contributions/CaseStudyPrompts.md` (if the vault has none, run `dev-workbook ref summarize-contribution/reference/case-study-prompts.md`; do not create the vault copy from here). For each real match, pass one `case_study` entry, which becomes the log's `- **Case study:**` line: ``<what happened, one clause> — `slug` `slug` · <success | failure | mixed>``.
  - **Tag every prompt it answers** — an incident can also be a mistake owned and an observability fix.
  - **Watch hardest for the `Commits: low` prompts**: a disagreement, pushback on scope, a mistake caught, an approach abandoned, someone unblocked. Git will not show them later; this line will.
  - **Flag failures as readily as successes**, including an AI tool (this one included) getting something wrong that the user caught. `pair` prompts want both.
  - **Do not flag routine work.** No match is the normal case. If the story's *why* needs more than a clause, put it in a decision or note and link that from the line.
  - On a second close-out the same day, merge into the existing lines. Mention a new flag in the close-out report ("flagged a case-study candidate: scope-pushback"), without asking.
  `summarize-contribution` harvests these lines into the project's case studies.
- **A ticket note** — rewrite each touched ticket's `**Status:**` and `**Next:**` so both are true today: `**Next:**` is the one planned next step, on one line. A ticket's next step lives only there, never in the log.
- **Next up** — rewrite `Overview.md`'s `## Next up` as pointers, one per ticket or thread that is next, most urgent first and with no cap: `KEY — [[ticket note]]` plus at most a 2–3 word state, or a link to the thread or playbook for non-ticket work. Add, reorder, and remove a pointer when its ticket ships or closes. When the Overview you are editing still holds task text under `## Next up`, convert those bullets to pointers and move the task text into each ticket's `**Next:**`. A bullet with no ticket note moves to the open thread or playbook that holds that work as a `- [ ]` item, and the pointer links it; if none fits, keep it as an Overview bullet and ask. **Never drop a bullet**, and never create a ticket note just to hold a `**Next:**` line.
- **A thread** — one note per thread in `Threads/`, `type: thread`. Tick `- [x]` inside it as items finish; the item text stays one line, with no "done on <date>" or outcome narrative appended. When nothing is left, or the user says it is done or abandoned, close it ([note-types.md](note-types.md)).
- **Overview** — update "current focus" when the direction of the work shifts.
- **Time tracking** — only if `TimeTracking.md` exists: measure the sittings since `tracked_through:` and update the table ([time-tracking.md](time-tracking.md)).
- **Names** — name each note by the pattern in the `Naming` section of structure.md, never by the project, the folder's type or a ticket key.

### Current-state notes are rewritten, not appended

Every note except a log is **current state** (writing-notes.md says why). When the work changes one, **rewrite it in place so it is true today**: delete finished or wrong lines, do not annotate them ("~~X~~", "update:", "now done"); git holds the history. When you touch a current-state note that already breaks its template, bring it into the template as part of the same edit.

Templates for every type, and the naming table, are in [templates.md](templates.md) and [structure.md](structure.md).

- **Never create** `Decisions.md`, `Open Threads.md`, or a dated section inside the root `ProgressLog.md`. Those are retired flat-layout files; creating them gives one workspace two contradictory sources of truth.
- **Do not hand-write `project:`, `topics:` or `tags:`.** The `vault-maintain` SessionEnd hook derives and rewrites them, and regenerates `TopicIndex.md` and `TicketsIndex.md`. Write `type`, `status`, the dates and the body. Write `topics:` explicitly only when you know the derived guess would be wrong — a hand-written list is respected.
- **Never hand-edit `TopicIndex.md` or `TicketsIndex.md`.** They are generated; edits are lost.
- **Links and prose** — by writing-notes.md: every `[[wikilink]]` is the shortest path that names exactly one note, and each type has a length budget.

## Maintaining the TasksArchive

`$DEVWB_VAULT/TasksArchive.md` is the quick-reference the user scans before a personal update meeting: **one line per working day**, condensed enough to take in at a glance months later. **Append today's row when the session is closed out**, through the `closeout` call's `archive` clause; the layout, for writing it by hand, is in [closeout-manual.md](closeout-manual.md).

Rows are **terse by design** — the archive is scanned, not read. One short clause per project touched that day, **three to four words each**, comma-separated; the detail belongs in that project's `ProgressLog`.

- Name the project when the clause needs the context (`garden-planner Phase 0 landed`), and carry a ticket number only where it *is* the shortest identifier (`ACME-1763 Laravel 13 planned`).
- Bold a genuine milestone — a release, an epic completing (`**ACME-1504 ready for review**`).
- Several projects in one day → one clause each, project named first so they stay separable.
- **No links.** A wikilink's alias pipe breaks the table row into phantom columns in viewers that ignore the `\|` escape. Project links go in the `Month's Projects` line above the table.
- Book work under the date it **started**: a session past midnight extends the row of the day it began, never a second row for one date.

Write it as a cell that renders in one line, e.g.:

```markdown
| 19 | ACME-1656 billing joins landed, garden-planner deployed |
| 12 | **ACME-1763 done — Laravel 10→13 climb complete** |
```
