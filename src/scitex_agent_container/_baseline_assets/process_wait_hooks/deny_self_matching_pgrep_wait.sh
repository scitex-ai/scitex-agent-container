#!/bin/bash
# PreToolUse guard for Bash wait loops that make `pgrep -f` match their own
# `bash -c` command line. The Python sibling owns parsing and diagnostics.
#
# This runs on every Bash call of every agent, and starting Python costs far
# more than finding out whether Python has anything to look at. So the shell
# finds that out itself. It is not the judge: it leaves only if the input
# cannot be refused, and in any doubt Python decides.

set -u

# Could Python refuse this input? It refuses only a command that holds the
# words `pgrep` and `while` or `until`. The whole input is searched, not only
# the command, and quotes and backslashes between the letters are skipped,
# because p"g"rep and p\grep are the same word.
can_be_refused() {
    # Only bash 5 is tested (macOS ships 3.2, which has no `read -N`).
    ((BASH_VERSINFO[0] >= 5)) || return 0
    local LC_ALL=C TMOUT=0 q="[\"'\\\\]*"
    # Status 0 means there is more to read; Python gets the rest from stdin.
    IFS= read -r -N 1048576 INPUT && return 0
    # Not a JSON object, or letters written as \u0070.
    [[ "$INPUT" == '{'*'}' || "$INPUT" == '{'*'}'$'\n' ]] || return 0
    [[ "$INPUT" == *'\u'* ]] && return 0
    local pgrep="p${q}g${q}r${q}e${q}p"
    local loop="w${q}h${q}i${q}l${q}e|u${q}n${q}t${q}i${q}l"
    [[ "$INPUT" =~ $pgrep && "$INPUT" =~ $loop ]]
}

INPUT=""
can_be_refused || exit 0

THIS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CORE="$THIS_DIR/self_matching_pgrep_wait.py"

# Fail open if an incomplete deployment omitted the decision engine. A broken
# hook must not disable every Bash tool call.
[[ -f "$CORE" ]] || exit 0
command -v python3 >/dev/null 2>&1 || exit 0

{
    printf '%s' "$INPUT"
    cat
} | python3 "$CORE"

# EOF
