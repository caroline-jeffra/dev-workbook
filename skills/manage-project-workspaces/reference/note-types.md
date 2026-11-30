# Less frequent writes

Read from [closeout.md](closeout.md) when a write records or supersedes a decision, closes a thread, starts a playbook, draws a diagram, or deletes or renames a note. Everything in closeout.md still applies.

- **A decision** — a **new note** in `Decisions/`, named for the decision as a PascalCase claim, with `type: decision`, `status: active`, `decided: YYYY-MM-DD`, and `tickets:`. Never append to a `Decisions.md` — in this layout that file does not exist and must not be created.
- **Superseding a decision** — when the new decision replaces an old one, **edit the old note**: set `status: superseded`, add `superseded_by:`, and put a `> [!warning]` callout under its heading. Add the matching `supersedes:` and `> [!note]` callout on the new one. Skipping this is the failure this layout exists to prevent: both notes then read as current.
- **Closing a thread** — when nothing is left, or the user says the thread is done or abandoned, **close it**: move its decisions, durable knowledge and leftover items to their own notes, then reduce it to the closing stub (`status: done`, `closed:`, Goal / Outcome / Moved to). See "Closing a thread" in [structure.md](structure.md).
- **A playbook** — an ordered procedure goes in `Playbooks/` as `<Area><Subject>.md` (no suffix), `type: playbook`. While it is being executed it is the tracker: tick its steps in place and do not open a thread that repeats them.
- **Diagrams** — when the user asks for a diagram, or a note would be clearer with one, write it to `Diagrams/<Area><Subject>.md` as a Mermaid note and embed it where it's needed. When the Excalidraw plugin is in the vault and the user wants a drawing they can edit, write `Diagrams/<Area><Subject>.excalidraw.md` instead. Read an existing drawing through its `## Text Elements`; never rewrite one the user has edited. Formats: [integrations.md](integrations.md).

**Removing something? Remove its references too.** When a decision is superseded, a thread closes or a note is deleted or renamed, grep the workspace for links and mentions of it and fix every current-state note still pointing at it. Logs are history and keep their links.
