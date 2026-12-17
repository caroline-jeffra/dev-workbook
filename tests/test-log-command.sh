#!/usr/bin/env bash
# Tests for hooks/log-command.sh (UserPromptSubmit): it speaks when the prompt holds `/log` as a
# word of its own, and stays silent otherwise. It fails open on bad input.

. "$(dirname "$0")/lib.sh"

printf '\033[1mlog-command.sh\033[0m\n'

HOOK="$HOOKS/log-command.sh"

# prompt_json <prompt> — a UserPromptSubmit payload carrying the prompt.
prompt_json() { jq -cn --arg p "$1" '{hook_event_name: "UserPromptSubmit", prompt: $p}'; }

# run_prompt <prompt> — runs the hook on the payload; sets HOOK_OUT (stdout) and HOOK_RC.
run_prompt() {
  HOOK_OUT="$(prompt_json "$1" | bash "$HOOK" 2>/dev/null)"
  HOOK_RC=$?
}

speaks() { # prompt, name
  run_prompt "$1"
  assert_eq 0 "$HOOK_RC" "$2: exit 0"
  assert_contains "$HOOK_OUT" 'dev-workbook:log' "$2: tells the agent to run the log skill"
}

silent() { # prompt, name
  run_prompt "$1"
  assert_eq 0 "$HOOK_RC" "$2: exit 0"
  assert_empty "$HOOK_OUT" "$2: silent"
}

section 'It speaks when /log is a word of its own'

speaks '/log' 'alone'
speaks 'do task A, then /log, then task B' 'mid-prompt'
speaks 'finish the fix and /log' 'at the end'
speaks '/log then carry on' 'at the start'
speaks 'ok /log.' 'before a full stop'
speaks '(/log)' 'in parentheses'
speaks '"/log"' 'in double quotes'
speaks 'do A
/log
do B' 'on its own line of a multi-line prompt'
speaks 'first line
then /log, then more' 'mid-line in a multi-line prompt'
speaks 'see the block
```
code
```
and now /log' 'after a closed fenced block'

run_prompt 'do A, then /log, then B'
assert_contains "$HOOK_OUT" 'up to /log' 'the message scopes the log to the work before /log'
assert_contains "$HOOK_OUT" 'second time' 'the message says not to run twice'
assert_contains "$HOOK_OUT" 'only talking about' 'the message skips talk about the command'

section 'It stays silent otherwise'

silent 'tail /var/log/syslog' '/var/log'
silent 'open /login' '/login'
silent 'see /logs' '/logs'
silent 'read a/log' 'a/log'
silent 'use `/log` to log' '/log in backticks'
silent 'run /log/file' '/log/ path'
silent 'open /log.txt' '/log.txt'
silent 'a ./log here' './log'
silent '//log' '//log'
silent 'the /log-file' '/log-'
silent 'log the work' 'no /log'
silent 'do task A then task B' 'a prompt without /log'
silent '' 'an empty prompt'
silent 'before
```
/log
```
after' '/log inside a fenced code block'
silent 'before
~~~sh
do A, then /log
~~~
after' '/log inside a tilde fence'
silent 'text
```
/log
and the fence never closes' '/log in an unclosed fence'

section 'It fails open'

out="$(printf '' | bash "$HOOK" 2>&1)"; rc=$?
assert_eq 0 "$rc" 'no input: exit 0'
assert_empty "$out" 'no input: silent'

out="$(printf 'not json at all /log' | bash "$HOOK" 2>&1)"; rc=$?
assert_eq 0 "$rc" 'invalid JSON: exit 0'
assert_empty "$out" 'invalid JSON: silent'

out="$(printf '{"hook_event_name":"UserPromptSubmit"}' | bash "$HOOK" 2>&1)"; rc=$?
assert_eq 0 "$rc" 'no prompt key: exit 0'
assert_empty "$out" 'no prompt key: silent'

out="$(printf '{"prompt":42}' | bash "$HOOK" 2>&1)"; rc=$?
assert_eq 0 "$rc" 'a non-string prompt: exit 0'
assert_empty "$out" 'a non-string prompt: silent'

out="$(printf '{"prompt":null}' | bash "$HOOK" 2>&1)"; rc=$?
assert_eq 0 "$rc" 'a null prompt: exit 0'
assert_empty "$out" 'a null prompt: silent'

out="$(printf '[1,2]' | bash "$HOOK" 2>&1)"; rc=$?
assert_eq 0 "$rc" 'a JSON array: exit 0'
assert_empty "$out" 'a JSON array: silent'

section 'It finds a parser, or says it cannot'

# A PATH holding only the named tools, so the hook cannot find the others.
only_path() { # dir, tool...
  local dir="$1" t p; shift
  mkdir -p "$dir"
  for t in "$@"; do
    p="$(command -v "$t" 2>/dev/null)" && ln -sf "$p" "$dir/$t"
  done
}

only_path "$TEST_TMP/py-only" awk python3
if command -v python3 >/dev/null 2>&1; then
  out="$(prompt_json 'do A, then /log' | env PATH="$TEST_TMP/py-only" "$BASH" "$HOOK" 2>/dev/null)"; rc=$?
  assert_eq 0 "$rc" 'python3 only: exit 0'
  assert_contains "$out" 'dev-workbook:log' 'python3 only: still detects /log'
  out="$(prompt_json 'tail /var/log' | env PATH="$TEST_TMP/py-only" "$BASH" "$HOOK" 2>/dev/null)"
  assert_empty "$out" 'python3 only: still silent on /var/log'
fi

only_path "$TEST_TMP/no-parser" awk
out="$(printf '{"prompt":"/log"}' | env PATH="$TEST_TMP/no-parser" "$BASH" "$HOOK" 2>"$TEST_TMP/no-parser.err")"; rc=$?
assert_eq 0 "$rc" 'no parser on PATH: exit 0'
assert_empty "$out" 'no parser on PATH: silent stdout'
err="$(cat "$TEST_TMP/no-parser.err")"
assert_contains "$err" 'no JSON parser' 'no parser on PATH: stderr names the missing parser'
assert_eq 1 "$(printf '%s\n' "$err" | grep -c .)" 'no parser on PATH: exactly one stderr line'

section 'It is registered and executable'

registered="$(jq -r '.hooks.UserPromptSubmit[].hooks[].command' "$REPO_ROOT/hooks/hooks.json" 2>/dev/null)"
assert_contains "$registered" 'hooks/log-command.sh' 'hooks.json registers it under UserPromptSubmit'

mode="$(git -C "$REPO_ROOT" ls-files -s hooks/log-command.sh | cut -d' ' -f1)"
assert_eq 100755 "$mode" 'git tracks hooks/log-command.sh as executable (100755)'

finish
