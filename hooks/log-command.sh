#!/usr/bin/env bash
# UserPromptSubmit hook: when the prompt holds `/log` as a word of its own, anywhere in it, tell
# the agent to run the log skill. Claude Code expands a slash command only at the very start of a
# prompt, so a `/log` in the middle ("do A, then /log, then B") is plain text unless this points
# it out. Plain stdout is added to the model's context by UserPromptSubmit.
#
# `/log` matches only with a non-word, non-path character on each side, and not a backtick:
# `/var/log`, `/login`, `/logs`, `a/log` and `/log` in backticks are silent, and so is a fenced
# code block (stripped before matching). The prompt is read with jq, falling back to python3 or
# python; with none of them one line goes to stderr and the hook exits 0.
#
# Fails open on every path: bad, empty or prompt-less input exits 0 with no output.

set -u

prompt=""
if command -v jq >/dev/null 2>&1; then
  prompt="$(jq -r '.prompt | select(type == "string")' 2>/dev/null)" || exit 0
else
  py=""
  for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1; then py="$cand"; break; fi
  done
  if [ -z "$py" ]; then
    printf 'dev-workbook log-command: no JSON parser (jq, python3 or python) on PATH; /log is not detected\n' >&2
    exit 0
  fi
  prompt="$("$py" -c '
import json, sys
try:
    p = json.load(sys.stdin).get("prompt")
except Exception:
    sys.exit(0)
if isinstance(p, str):
    sys.stdout.write(p)
' 2>/dev/null)" || exit 0
fi
[ -n "$prompt" ] || exit 0

# Drop fenced code blocks (``` or ~~~ at the start of a line, up to the closing fence).
prompt="$(printf '%s\n' "$prompt" | awk '
  /^[ \t]*(```|~~~)/ { fenced = !fenced; next }
  !fenced { print }
' 2>/dev/null)" || exit 0

# Before: start of prompt or a char that is not a word, path or backtick character. After: the end,
# or a char that is not a word, path, dash or backtick character; a dot ends it only when no word
# follows ("/log." yes, "/log.txt" no).
before='(^|[^[:alnum:]_/.`~-])'
after='($|[^[:alnum:]_/.`~-]|\.($|[^[:alnum:]_]))'
re="${before}/log${after}"
[[ $prompt =~ $re ]] || exit 0

printf '%s\n' \
  "The prompt contains /log as a word of its own. Run the dev-workbook:log skill (the log skill) at that point in the message: cover the work done up to /log, not what comes after it, and carry on with the rest of the message when it is done. Do not run it when the user is only talking about the /log command itself, and do not run it a second time if the skill is already loaded for this /log."
exit 0
