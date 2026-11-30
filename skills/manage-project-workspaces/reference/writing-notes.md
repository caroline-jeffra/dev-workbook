# Writing a note

Read for every vault write. A new note or a rename also needs "Structured layout" and "Naming notes" in [structure.md](structure.md); the rest of the contract is there too.

## Two kinds of note: current state and history

**Every note is either true now, or a record of a day. Never both.** Mixing the two is what turns a workspace unreadable: a thread that narrates when each box was ticked, a log whose `Next:` line was overtaken a week ago, an overview that still names last month's focus.

| Kind | Types | Rule |
| --- | --- | --- |
| **Current state** | overview, thread, playbook, decision, convention, research, note, ticket, epic, diagram | **Rewrite in place** so the note is true today. No dated history inside — git keeps that. Remove what is finished or wrong; do not annotate it. |
| **History** | log | **Append-only and backward-looking.** Records what happened that day. Never carries `Next:` or any other forward-looking line. |

**"What's next" lives at two levels, each owned by one place.** A ticket's next step lives in its own note, on the `**Next:**` line under `**Status:**`. The `## Next up` section of `Overview.md` owns the ordering: pointers to the tickets and threads that are next, most urgent first, with no cap. A ticket with no note of its own (a checkbox in a thread) is pointed at through that thread. Nothing else states next work — not logs, which never carry `Next:`, not research, not decisions.

## Writing style

Every note is written for **someone scanning for one fact**, not someone reading start to finish.

- **Answer first.** The first line under any heading is the answer; setup comes after, if at all, and so does reasoning.
- **Bullets and `**Key:** value` pairs over paragraphs.** A paragraph is at most three short sentences. Never stack `**Key:**` lines directly under each other: CommonMark viewers join them into one paragraph. Make each a list item, or separate them with a blank line.
- **Outcome, not process.** Write what is true or what was decided, never the story of getting there — never "first I tried X, then Y". Dead ends earn one bullet in a log's `Learned`, not a narrative.
- **One fact, one place.** Link the specific note that owns a fact instead of restating it — `[[FrameworkIsFastapiOverDjango]]`, never `[[DecisionsIndex|the decisions]]`.
- **No stale pointers.** Remove references to finished, superseded or deleted things from current-state notes rather than annotating them ("~~old plan~~", "now done", "see update below").
- **No commit SHAs, step numbers or session narration** in current-state notes. Link a PR if the provenance matters.
- **One continuous line per block** — no hard line breaks inside a paragraph, bullet or blockquote. Viewers soft-wrap.
- **Bold only the load-bearing claim.** If everything is bold, nothing is.

### Length budgets

Body words, excluding frontmatter and fenced code. The `vault-maintain` lint flags notes over budget; the fix is to cut, link out, or split — never to raise the budget for one note.

| Type | Budget |
| --- | --- |
| log | 150 |
| decision, convention | 150 |
| overview | 200 |
| ticket | 250 |
| thread | 300 |
| playbook, research, note, epic | no budget — but research must open with a `## TL;DR` and a playbook must follow its template |

Templates for every type are in [templates.md](templates.md), one file per type under `templates/`.

## Links

**Write the shortest path that names exactly one note** — why, and how to repair a link, is in "Linking between notes" in [structure.md](structure.md).

- **A uniquely-named note → link it bare.** `[[UseTokenBucketOverFixedWindow]]`. This is the normal case: names are unique within a workspace and rarely repeat across them. A bare link is readable and survives the workspace being renamed or moved.
- **A name another workspace also uses → prefix it with the workspace.** `[[Orchard/CompletedItems]]`. Check with `find "$DEVWB_VAULT/Projects" -name '<Name>.md'` when a name is generic.
- **A per-workspace structural file → always prefix it with the workspace**, even from inside that workspace. `[[Juniper/Overview]]`, `[[Juniper/ProgressLog]]`, `[[Juniper/DecisionsIndex]]`. These names — `Overview`, `ProgressLog`, `TopicIndex`, `TicketsIndex`, `ThreadsIndex`, `DecisionsIndex`, `TimeTracking` — exist once per workspace **by design**, so a bare link to one is ambiguous across the vault.
- **A log day → prefix it with the workspace's `Log/` path when the date is not unique**, and show the date: `[[Juniper/Log/2026-10-04|2026-10-04]]`. Several workspaces often log the same day. The `vault-maintain` lint reports a bare one as `ambiguous-link`.
- **Inside a table cell → never alias.** Write `[[Juniper/Log/2026-10-04]]`, not `[[…|2026-10-04]]`: the alias pipe splits the row into phantom columns in any viewer that ignores the `\|` escape. The lint reports one as `table-alias`.

## Frontmatter

`project`, `topics` and `tags` are written for you — see "Frontmatter contract" in [structure.md](structure.md).

### Fields you write

| Field | Required | Values | Notes |
| --- | --- | --- | --- |
| `type` | yes | the folder's `type:` ("Structured layout" in [structure.md](structure.md)) | Must match the folder |
| `status` | yes, except `log` | see the status values below | |
| `decided` | decisions | `YYYY-MM-DD` | The date the decision was made |
| `closed` | closed threads | `YYYY-MM-DD` | The date the thread was closed |
| `date` | logs | `YYYY-MM-DD` | Must equal the filename |
| `tickets` | when relevant | `[ACME-1234, ACME-5678]` | Every ticket the note concerns |
| `superseded_by` | superseded decisions | the superseding note's name | See "Superseding a decision" in [structure.md](structure.md) |
| `supersedes` | superseding decisions | the superseded note's name | |

### Status values

These are the only legal values. A value outside this list lands the note in no index and matches no query.

| `status` | Use on | Means |
| --- | --- | --- |
| `active` | decision, convention, thread, playbook | In force / being worked |
| `superseded` | decision | Replaced — no longer true |
| `open` | thread | Has unfinished items, not currently being worked |
| `done` | thread, playbook | Everything finished |
| `shipped` | ticket | Merged and released — the terminal state of a healthy ticket note, which is kept, not deleted |
| `reference` | note, research, playbook | Durable material, no lifecycle (a playbook you re-run, like a setup guide) |
| `paused` | overview, thread | Deliberately stopped |
| `trial` | meta | An experiment being evaluated, not yet adopted |
