#!/usr/bin/env bash
# UserPromptSubmit hook: when the prompt holds `/log` as a word of its own, anywhere in it, tell
# the agent to run the log skill. Claude Code expands a slash command only at the very start of a
# prompt, so a `/log` in the middle ("do A, then /log, then B") is plain text unless this points
# it out. Plain stdout is added to the model's context by UserPromptSubmit.
#
# `/log` matches only with a non-word, non-path character on each side, and not a backtick:
# `/var/log`, `/login`, `/logs`, `a/log`, `key=/log` and `/log` in backticks are silent, and so
# is a fenced code block (stripped before matching). Matching is byte-wise (LC_ALL=C), so a
# non-ASCII letter beside `/log` counts as a separator on every machine. The prompt is read with
# jq, falling back to python3 or python 3; with none of them, or no awk, one line goes to stderr
# (shown only in Claude Code's debug output) and the hook exits 0.
#
# Fails open on every path: bad, empty or prompt-less input exits 0 with no output.

set -u
export LC_ALL=C

# The builtin read, not cat: nothing outside bash is needed before the parser check.
input=""
IFS= read -r -d '' input || true
# Cheap exit for the common case, before any parsing: a JSON string holding `/log` holds `log`
# whether or not the slash is escaped (`\/log`).
case "$input" in *log*) ;; *) exit 0 ;; esac

missing() { printf 'dev-workbook log-command: %s on PATH; /log is not detected\n' "$1" >&2; exit 0; }

prompt=""
if command -v jq >/dev/null 2>&1; then
  prompt="$(printf '%s' "$input" | jq -r '.prompt | select(type == "string")' 2>/dev/null)" || exit 0
else
  py=""
  for cand in python3 python; do
    if command -v "$cand" >/dev/null 2>&1 \
      && "$cand" -c 'import sys; sys.exit(sys.version_info[0] < 3)' >/dev/null 2>&1; then
      py="$cand"; break
    fi
  done
  [ -n "$py" ] || missing 'no JSON parser (jq, python3 or python 3)'
  # Bytes in, bytes out: independent of the locale, and a lone surrogate cannot stop the write.
  prompt="$(printf '%s' "$input" | "$py" -c '
import json, sys
try:
    p = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
except Exception:
    sys.exit(0)
if isinstance(p, dict) and isinstance(p.get("prompt"), str):
    sys.stdout.buffer.write(p["prompt"].encode("utf-8", "surrogatepass"))
' 2>/dev/null)" || exit 0
fi
case "$prompt" in *'/log'*) ;; *) exit 0 ;; esac

command -v awk >/dev/null 2>&1 || missing 'no awk'

# Drop fenced code blocks, as CommonMark reads them: an opening fence is 3+ backticks or tildes
# indented at most 3 spaces (a backtick fence's info string holds no backtick, so a one-line
# "```npm test```" is inline code, not a fence); it closes at a line of 3+ of the same character,
# at least as many, with nothing after them. An unclosed fence runs to the end of the prompt.
prompt="$(printf '%s\n' "$prompt" | awk '
  function scan(line,   i) {
    fc = ""; fn = 0; frest = ""
    i = 1
    while (i <= 4 && substr(line, i, 1) == " ") i++
    if (i > 4) return 0
    fc = substr(line, i, 1)
    if (fc != "`" && fc != "~") return 0
    while (substr(line, i + fn, 1) == fc) fn++
    if (fn < 3) return 0
    frest = substr(line, i + fn)
    return 1
  }
  { line = $0; sub(/\r$/, "", line) }
  !open {
    if (scan(line) && !(fc == "`" && index(frest, "`"))) { open = 1; oc = fc; on = fn; next }
    print; next
  }
  { if (scan(line) && fc == oc && fn >= on && frest ~ /^[ \t]*$/) open = 0; next }
' 2>/dev/null)" || exit 0

# Before: start of prompt or a char that is not a word, path, `=` or backtick character. After:
# the end, or a char that is not a word, path, dash or backtick character; a dot ends it only when
# no word or path follows ("/log." yes, "/log.txt" and "/log./x" no).
before='(^|[^[:alnum:]_/.`~=-])'
after='($|[^[:alnum:]_/.`~-]|\.($|[^[:alnum:]_/.~-]))'
re="${before}/log${after}"
[[ $prompt =~ $re ]] || exit 0

printf '%s\n' \
  "The prompt contains /log as a word of its own. Run the dev-workbook:log skill (the log skill) at that point in the message: cover the work done up to /log, not what comes after it, and carry on with the rest of the message when it is done. Do not run it when the user is only talking about the /log command itself, and do not run it a second time if the skill is already loaded for this /log."
exit 0
