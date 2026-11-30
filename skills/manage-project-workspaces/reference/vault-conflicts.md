# When the vault contradicts these instructions

Read from [closeout.md](closeout.md) when the vault disagrees with how this skill says to write.

The vault is older than this skill and does not always match it. When they disagree, **say so in one line and keep going** — never silently pick one, and never interrogate the user over something small.

- **Two workspaces claim the same repo** → write to the one in `WorkspaceIndex.md`'s main table; mention the trial exists. (Step 1.)
- **The superseded decision has no note** → record the replacement in prose, not frontmatter, and say you did. (See [structure.md](structure.md).)
- **An existing file breaks the format this skill documents** → if you are editing that note anyway, bring it into its template; leave the rest to the `condense-vault` reconcile pass, and do not sweep the workspace mid-task.
- **The workspace predates 2.0 names** (`Progress Log.md`, `Topic Index.md`, kebab-case or spaced note names) → read the old names, write new notes with the 2.0 names, and say once that the `condense-vault` reconcile pass renames the rest. Never rename on a logging pass.
- **A note carries frontmatter this contract does not list** → leave it, do not copy it forward.
- **The workspace is `status: paused` but the user is doing work in it** → log the work and ask whether to un-pause. Do not change project status on your own initiative.

Stop and ask only when writing would **destroy or contradict** something — never merely because the vault is untidy.
