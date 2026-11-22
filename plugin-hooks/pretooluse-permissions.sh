#!/usr/bin/env bash
set -eo pipefail
# hooks.json blocks the Bash call when this hook fails (onFailure: block): an exit other than 0,
# output that does not parse, or a run past the hook's time limit refuses the call.

# PreToolUse permissions hook for Claude Code
#
# Auto-approves Bash commands where every sub-command matches a pattern
# in permissions.allow. Handles compound commands (&&, ||, |, ;, &) by
# splitting and validating each part independently.
#
# Security note: This hook bypasses Claude Code's undocumented "write
# safety" check for file-modifying commands (mkdir, touch, cp, mv).
# Commands in the allow list will auto-approve without the secondary
# prompt. If you don't want a command auto-approved, remove it from
# permissions.allow.
#
# Behavior:
#   - Only processes Bash tool calls; other tools pass through
#   - Loads patterns from ~/.claude/settings.json, .claude/settings.json,
#     and .claude/settings.local.json with jq. Without jq, or when that read
#     fails, it reads the command with python3 (from the event text when
#     python3 is absent or cannot read it), runs the gh read-guard and the
#     git output-flag guard, and approves nothing
#   - Falls through (no output) for unrecognized or unparseable commands, and
#     for a command over MATCH_MAX (4,096) characters: the allow patterns are
#     matched against shorter ones only
#   - Returns "deny" for the gh read-guard shapes (a granted gh read that would
#     read the environment or reach a host other than github.com), for a git
#     output flag the decider reads (--output on any verb, or -o on diff, log,
#     show, format-patch, archive and bundle), and for a command that matched
#     either trigger but the guard could not check (its error, an unknown exit
#     code, no python3, or a command python3 could not read) — that is refused,
#     not approved by the allow patterns. Every other command is "allow" or
#     silent pass-through
#   - Debug log: ${CLAUDNA_STATE_DIR:-~/.claudna}/hooks/permissions.log,
#     readable by the user alone
#
# Compound-command splitting scope:
#   Handled (split + each part validated independently):
#     &&   ||   |   ;   &   (lone & = background operator, splits like ;)
#     $'...'    ANSI-C words: a backslash escapes the next character, so \' stays inside the word
#
#   `&` stays literal inside a redirection (2>&1, >&, <&, &>) — there it is
#   fd-duplication, not a control operator, so it is not a split point.
#
#   NOT handled (detected early and falls through — user gets a permission prompt):
#     $( )       command substitution
#     ` `        backtick command substitution
#     <( ) >( )  process substitution
#     <<  <<<    here-docs and here-strings
#     { ; }      brace groups (not detected — falls through via match failure)
#     nested quoting edge cases beyond single, double and $'...' quote tracking
#     an unquoted $$'  bash reads the PID then a plain quote, zsh an ANSI-C string; prompts
#     a gh sub-command in which an expansion can form or change an option
#                word ($'..', ${X-..}, {a,b}, --j${Z}q); see gh_option_expansion

# The log holds whole command lines: it lives in clauDNA's state directory,
# and every file the hook creates is readable by the user alone.
# shellcheck source=lib/state-dir.sh
. "${BASH_SOURCE[0]%/*}/lib/state-dir.sh"
LOG_DIR=""
LOG=""
MAX_LOG_SIZE=1048576  # 1MB
umask 077

# ─── Helpers ──────────────────────────────────────────────────────────

log() {
    [[ -n "$LOG_DIR" ]] || return 0
    [[ -d "$LOG_DIR" ]] || mkdir -p -m 700 "$LOG_DIR" 2>/dev/null || return 0
    if [[ -f "$LOG" ]]; then
        local size
        size=$(wc -c < "$LOG" 2>/dev/null) || size=0
        if (( ${size:-0} > MAX_LOG_SIZE )); then
            mv "$LOG" "$LOG.old" 2>/dev/null || true
        fi
    fi
    printf '%s %s\n' "$(date '+%H:%M:%S')" "$*" >> "$LOG" 2>/dev/null || true
}

# The text of a JSON string that holds $1: each backslash, double quote and control character is
# escaped, so the decision approve() and deny() print parses as JSON whatever its reason holds.
json_text() {
    local s="$1" bs=\\ dq=\" i hex ch code
    s=${s//"$bs"/"$bs$bs"}
    s=${s//"$dq"/"$bs$dq"}
    for (( i = 1; i < 32; i++ )); do
        printf -v hex '%02x' "$i"
        printf -v ch %b "\\x$hex"
        case $s in
            *"$ch"*) ;;
            *) continue ;;
        esac
        printf -v code '\\u%04x' "$i"
        s=${s//"$ch"/"$code"}
    done
    printf '%s' "$s"
}

approve() {
    local reason="${1:-all sub-commands match allow patterns}"
    printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"allow","permissionDecisionReason":"%s"}}\n' "$(json_text "$reason")"
    log "ALLOW: $COMMAND ($reason)"
    exit 0
}

# A hook "deny" overrides a settings allow rule and a skill's allowed-tools, so it
# is the one way to close a leak that rides inside an already-granted command.
deny() {
    local reason="${1:-blocked by policy}"
    printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":"%s"}}\n' "$(json_text "$reason")"
    log "DENY: $COMMAND ($reason)"
    exit 0
}

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# The event's Bash command as a shell assignment, or `exit 0` for another tool, read without jq:
# with python3, and from the event text when python3 is absent or its read fails. The text read
# decodes JSON's escapes in two passes: sed takes the backslash off each escaped quote (in valid
# JSON a backslash just before a quote is always that quote's escape), then printf's %b reads the
# backslash escapes left to right, so an escaped backslash stays one. Only the guards' triggers
# read that text: the read also sets READ_EXACT=false, and each guard refuses what its trigger
# matches rather than hand the decider a command python3 did not read.
read_event_without_jq() {
    local out re c q
    if command -v python3 &>/dev/null && out="$(printf '%s' "$INPUT" | python3 -I -c '
import json, shlex, sys
sys.stdout.reconfigure(errors="surrogateescape")
e = json.loads(sys.stdin.buffer.read().decode("utf-8", "surrogateescape"))
c = (e.get("tool_input") or {}).get("command") if e.get("tool_name") == "Bash" else None
print("COMMAND=" + shlex.quote(c) if isinstance(c, str) and c else "exit 0")' 2>/dev/null)"; then
        printf '%s\n' "$out"
        return
    fi
    re='"tool_name"[[:space:]]*:[[:space:]]*"Bash"'
    [[ $INPUT =~ $re ]] || { echo "exit 0"; return; }
    re='"command"[[:space:]]*:[[:space:]]*"(([^"\\]|\\.)*)"'
    [[ $INPUT =~ $re ]] || { echo "exit 0"; return; }
    c=${BASH_REMATCH[1]}
    # Without sed a quote keeps its backslash, which the trigger drops with the quote.
    if q="$(printf '%s' "$c" | sed 's/\\"/"/g')"; then c=$q; fi
    printf -v c '%b' "$c"
    [[ -n "$c" ]] || { echo "exit 0"; return; }
    printf 'COMMAND=%q\nREAD_EXACT=false\n' "$c"
}

# ─── Parse input + load patterns (single jq call) ────────────────────
# jq reads the command and the allow patterns together. The gh read-guard and the git output-flag
# guard below need only the command, so without jq, or when the jq call fails (a settings file that
# is not valid JSON), read_event_without_jq reads it and both guards still run; no allow pattern is
# loaded then, so the hook approves nothing.

INPUT=$(cat)
SESSION_ID=""
if command -v jq &>/dev/null; then
    SESSION_ID=$(printf '%s' "$INPUT" | claudna_event_session_id 2>/dev/null) || SESSION_ID=""
fi
case "$SESSION_ID" in SID|SESSION_ID|native-sid|native-session-id|CLAUDE_SESSION_ID) SESSION_ID="" ;; esac
SESSION_DIR="$(claudna_session_dir "$SESSION_ID")"
if [[ -n "$SESSION_DIR" ]]; then
    LOG_DIR="$SESSION_DIR/hooks"
    LOG="$LOG_DIR/permissions.log"
fi

COMMAND=""
HAS_BARE=false
SPECS=()
JQ_RESULT=""
READ_EXACT=true   # false when the command came from the event text (read_event_without_jq)
command -v jq &>/dev/null && JQ_RESULT="$(
  { printf '%s\n' "$INPUT"
    cat "$HOME/.claude/settings.json" 2>/dev/null || echo '{}'
    cat ".claude/settings.json" 2>/dev/null || echo '{}'
    cat ".claude/settings.local.json" 2>/dev/null || echo '{}'
  } | jq -s -r '
    .[0] as $input |
    ($input.tool_name // "") as $tool |
    ($input.tool_input.command // "") as $cmd |
    if $tool != "Bash" or $cmd == "" then "exit 0"
    else
      (.[1].permissions.allow? // []) as $user |
      ((.[2].permissions.allow? // []) + (.[3].permissions.allow? // [])) as $proj |
      ([$user[] | select(. == "Bash")] | length > 0) as $has_bare |
      ([$user[] | select(startswith("Bash(")) |
        ltrimstr("Bash(") | rtrimstr(")")]) as $user_specs |
      ([$proj[] | select(startswith("Bash(")) |
        ltrimstr("Bash(") | rtrimstr(")") |
        select((contains("*") or contains("?") or contains("[")) | not)]) as $proj_specs |
      (($user_specs + $proj_specs) | unique) as $specs |
      "COMMAND=" + ($cmd | @sh) +
      "\nHAS_BARE=" + (if $has_bare then "true" else "false" end) +
      "\nSPECS=(" + ([$specs[] | @sh] | join(" ")) + ")"
    end
  ' 2>/dev/null
)" || JQ_RESULT=""

[[ -n "$JQ_RESULT" ]] || JQ_RESULT="$(read_event_without_jq)"
eval "$JQ_RESULT"

# ─── gh read-guard → deny before any approve ──────────────────────────
# A pre-approved `gh` READ verb can move an environment-resident token off the box,
# or reach a host other than github.com, through its own flags: `--jq env.X` prints
# a secret, `-R host/owner/repo` and a URL positional send the request (and any
# --search text) to a named host, `--web` opens one. This denies exactly those
# shapes and nothing else — the fleet's `--json`/`--jq '.field'` reads pass through.
# It runs before the bare-Bash and allow-pattern approvals, because a hook "deny"
# is the only decision that overrides an allow grant. Zero-fork prefilter: python3
# is spawned only for a command that names `gh` alongside one of the trigger flags, a
# GH_HOST=/GH_REPO= assignment (`=` or `+=`: both put the value in the child's environment), or
# a $'...' or $"..." string (read after this block).
# A verb that takes a repository (gh repo view|clone|fork ...) is read when a word
# after it has two slashes: HOST/OWNER/REPO names its host like -R does.
# The shell removes quotes and backslashes before gh runs, so a flag spelled --j"q" or
# -\q is the flag. The prefilter reads the command without them; the decider gets the
# real text. Parameter expansions only, no fork, except for one tr on bash 3.2.
NL=$'\n'
NOQ=${COMMAND//\\\\/}      # bash pairs backslashes from the left: an escaped one continues no line
NOQ=${NOQ//\\"$NL"/}       # bash joins a backslash-newline before it splits words
if (( BASH_VERSINFO[0] < 4 )); then
    # bash 3.2 (/bin/bash on macOS) takes time that grows at least with the square of the text's
    # length to strip it with a pattern, bracket or literal, and tr reads the text once. LC_ALL=C:
    # BSD tr refuses a byte that is not a character in the locale. The dot keeps a trailing newline,
    # which $( ) drops.
    NOQ=$(printf '%s.' "$NOQ" | LC_ALL=C tr -d "\"'\\\\")
    NOQ=${NOQ%.}
else
    # Bash 4 and later: three literal patterns, one for each character.
    NOQ=${NOQ//\"/}
    NOQ=${NOQ//\'/}
    NOQ=${NOQ//\\/}
fi

# Run the guards' decider on the command; $1 names the guard in a refusal. It exits 0 to allow
# and 10 to deny. errexit-safe: an assignment that inherits exit 10 would end the hook here. The
# command goes in on stdin: an argv entry is capped (ARG_MAX; 128 KiB per argument on Linux), and a
# failed spawn must not read as "allow". Any other exit (a guard error, an unknown code) means the
# guard did not answer. A hook deny is the only decision that overrides an allow grant, so a command
# that matched a trigger and could not be checked is refused here, never handed to the allow
# patterns that would approve it unseen. So is one with no python3 to check it, and one whose
# event python3 could not read.
run_guard() {
    local rc=0 reason
    command -v python3 &>/dev/null || deny "the $1 needs python3 and it is not available"
    if [[ $READ_EXACT == false ]]; then
        # python3 is here but could not read the event, so the command is the event text's: refuse
        # what the trigger matched, as with no python3, rather than hand the decider text python3
        # did not read.
        deny "the $1 could not read this command (python3 could not read the event)"
    fi
    reason="$(printf '%s' "$COMMAND" | python3 -B "$HOOK_DIR/gh-guard-decide.py" 2>/dev/null)" || rc=$?
    case "$rc" in
        0) : ;; # this shape is clear; fall through to normal matching
        10) deny "$reason" ;;
        *) deny "the $1 could not check this command (exit $rc)" ;;
    esac
}

case "$NOQ" in
    *gh*)
        case "$NOQ" in
            *--jq*|*--template*|*--repo*|*--web*|*--hostname*|*GH_HOST=*|*GH_REPO=*|*GH_HOST+=*|*GH_REPO+=*|*GH_HOST\[*|*GH_REPO\[*|*[[:space:]]-q*|*[[:space:]]-t*|*[[:space:]]-R*|*[[:space:]]-w*|*[[:space:]]-[[:alnum:]]*[qtRw]*|*"://"*|*@*:*|*gh[[:space:]]*repo[[:space:]]*/*/*|*gh[[:space:]]*label[[:space:]]*/*/*|*gh[[:space:]]*ext*/*/*|*gh[[:space:]]*skill*/*/*) run_guard "gh read-guard" ;;
        esac
        ;;
esac

# A $'...' or $"..." string: bash drops its $, decodes a $'...' string's backslash escapes and joins
# the value to the text around it, so such a string can spell `gh` or a flag that the text above does
# not show. The decider reads each one the way bash does, so a command that holds one goes to it.
# bash joins a backslash-newline before it reads a string, so `$\` at the end of a line and a quote at
# the start of the next open one too: the trigger reads the text with its continuations joined, its
# backslashes paired from the left as for NOQ above.
DQ=${COMMAND//\\\\/}
DQ=${DQ//\\"$NL"/}
case "$DQ" in
    *\$\'*|*\$\"*) run_guard "gh read-guard" ;;
esac

# ─── git output guard → deny before any approve ───────────────────────
# Denies, under any grant, the output flags the decider reads in a git command: --output (or a
# leading part of that name, or --output-directory) on any verb, and -o on diff, log, show,
# format-patch, archive and bundle. gh-guard-decide.py also reads an option word the shell would form
# from an expansion, a brace list or a glob, in the forms its parser handles. This zero-fork
# prefilter spawns it only for a
# git command whose text, without quotes and backslashes, has --ou, a word that starts -o, a
# short-option cluster with an o on format-patch or archive, or a dash-word beside an expansion or a
# glob. (The patterns spell the command word gi[t], and the guard's name avoids it, so the hooks'
# census of their own git reads does not take these lines for one.)
case "$NOQ" in
    *gi[t]*)
        case "$NOQ" in
            *--ou*|*[[:space:]]-o*) run_guard "output-flag guard" ;;
            *format-patch*|*archive*)
                case "$NOQ" in
                    *[[:space:]]-[[:alnum:]]*o*) run_guard "output-flag guard" ;;
                esac
                ;;
        esac
        case "$NOQ" in
            *[[:space:]]-*)
                case "$NOQ" in
                    *\$*|*\{*|*\**|*\?*|*\[*) run_guard "output-flag guard" ;;
                esac
                ;;
        esac
        ;;
esac

# ─── Bare "Bash" in allow list → approve all ──────────────────────────

if $HAS_BARE; then
    approve "bare Bash in allow list"
fi

# ─── No patterns loaded → fall through ────────────────────────────────

if [[ ${#SPECS[@]} -eq 0 ]]; then
    log "PASS: $COMMAND (no allow patterns)"
    exit 0
fi

# ─── A long command → fall through ────────────────────────────────────
# The matching below reads a command one character at a time, in time that grows with the square of
# its length, and a run past the hook's time limit refuses the call. So a command over MATCH_MAX
# characters gets the permission prompt at once, unmatched; the guards above have read it already.

MATCH_MAX=4096
if (( ${#COMMAND} > MATCH_MAX )); then
    log "PASS: $COMMAND (over $MATCH_MAX characters, prompt kept)"
    exit 0
fi

# ─── Detect unparseable constructs → fall through ─────────────────────

case "$COMMAND" in
    *'<<'*|*'$('*|*'`'*|*'<('*|*'>('*)
        log "PASS: $COMMAND (unparseable construct)"
        exit 0
        ;;
esac

# ─── Split command on shell operators (quote-aware) ───────────────────

split_commands() {
    local cmd="$1"
    local len=${#cmd}
    local i=0 char
    local sq=false dq=false ansi=false
    local current=""

    while (( i < len )); do
        char="${cmd:i:1}"

        if $sq; then
            # $'...' (ANSI-C quoting) is a single-quote form in which a backslash
            # escapes the next character, so \' does not end the string.
            if $ansi && [[ "$char" == "\\" ]] && (( i + 1 < len )); then
                current+="$char${cmd:i+1:1}"
                i=$((i + 2)); continue
            fi
            [[ "$char" == "'" ]] && { sq=false; ansi=false; }
            current+="$char"
        elif $dq; then
            if [[ "$char" == "\\" ]] && (( i + 1 < len )); then
                current+="$char${cmd:i+1:1}"
                i=$((i + 2)); continue
            fi
            [[ "$char" == '"' ]] && dq=false
            current+="$char"
        else
            case "$char" in
                "'") sq=true; current+="$char" ;;
                '"') dq=true; current+="$char" ;;
                '$')
                    if [[ "${cmd:i+1:1}" == "'" ]]; then
                        sq=true; ansi=true; current+="$char'"
                        i=$((i + 2)); continue
                    fi
                    # $$'...': bash reads the PID and then a plain quote, zsh an ANSI-C string.
                    # No parse is right for both, so this prompts.
                    [[ "${cmd:i+1:2}" == "\$'" ]] && return 1
                    current+="$char"
                    ;;
                "\\")
                    if (( i + 1 < len )); then
                        current+="$char${cmd:i+1:1}"
                        i=$((i + 2)); continue
                    fi
                    current+="$char"
                    ;;
                "&")
                    # && → logical-AND separator (both sides run in sequence)
                    if [[ "${cmd:i+1:1}" == "&" ]]; then
                        printf '%s\n' "$current"
                        current=""
                        i=$((i + 2)); continue
                    fi
                    # Keep & literal inside a redirection — 2>&1 / >& / <&
                    # (preceded by > or <), and &> / &>> (followed by >).
                    if { (( i > 0 )) && [[ "${cmd:i-1:1}" == ">" || "${cmd:i-1:1}" == "<" ]]; } \
                       || [[ "${cmd:i+1:1}" == ">" ]]; then
                        current+="$char"
                    else
                        # Lone & is the background control operator: the command
                        # before it runs AND execution continues to what follows,
                        # so it separates exactly like ; — each side must match
                        # on its own or the whole command prompts.
                        printf '%s\n' "$current"
                        current=""
                    fi
                    ;;
                "|")
                    if [[ "${cmd:i+1:1}" == "|" ]]; then
                        printf '%s\n' "$current"
                        current=""
                        i=$((i + 2)); continue
                    fi
                    printf '%s\n' "$current"
                    current=""
                    ;;
                ";")
                    printf '%s\n' "$current"
                    current=""
                    ;;
                *) current+="$char" ;;
            esac
        fi
        i=$((i + 1))
    done

    if $sq || $dq; then
        return 1
    fi

    [[ -n "$current" ]] && printf '%s\n' "$current"
    return 0
}

# ─── Pattern matching ─────────────────────────────────────────────────

matches_any() {
    local cmd="$1"
    shift
    local spec
    for spec in "$@"; do
        # shellcheck disable=SC2254  # glob matching is intentional
        case "$cmd" in
            $spec) return 0 ;;
        esac
    done
    return 1
}

# ─── An expansion that can form a gh option → fall through ────────────
# The shell expands a word before gh reads it: `$'--jq'`, `${X---jq}`,
# `--j${Z}q` and `{--jq,x}` all reach gh as --jq, while the gh guard above reads
# the unexpanded text. Approving such a command here would put it past Claude
# Code's own permission check, so a gh sub-command is not approved when an
# expansion in it can form or change an option word:
#   - ANSI-C or locale quoting, $'...' or $"...";
#   - a ${...} whose operator puts text from the command into the word
#     (${X-..}, ${X:=..}, ${X+..}, ${X/../..}, ${X@..}); a strip, a substring or
#     an index only reads the variable, like $X;
#   - a brace expansion, {a,b} or {a..b} (gh's own {owner}/{repo} is plain text);
#   - a parameter expansion or an unquoted glob inside a word that starts with a
#     dash once every expansion in it is taken as empty (--j${Z}q, $X--jq, -?),
#     or an unquoted glob that starts a word.
# A word that is only a parameter, $N or "$N", stays approved: its value comes
# from the environment, not from the command text (an assignment is a separate
# sub-command, and no allow pattern matches one).
# gh is the command word: first, after any VAR=value prefixes, or after a wrapper
# the gh guard also looks through. An echo that mentions gh is not a gh command.
is_gh_command() {
    local -a w
    local k=0 x s=$1
    # One tr below bash 4, as for NOQ above. If tr fails, the sub-command is read as a gh one, so the
    # check after this one still reads it.
    if (( BASH_VERSINFO[0] < 4 )); then
        s=$(printf '%s' "$s" | LC_ALL=C tr -d "\"'\\\\") || return 0
    else
        s=${s//[\"\'\\]/}
    fi
    read -ra w <<< "$s"
    while [[ "${w[k]:-}" == [A-Za-z_]*=* ]]; do k=$((k + 1)); done
    case "${w[k]:-}" in
        gh|*/gh) return 0 ;;
        command|builtin|exec|nohup|nice|stdbuf|time|env|xargs|timeout|sudo|doas) ;;
        *) return 1 ;;
    esac
    for x in "${w[@]:k+1}"; do
        [[ "$x" == gh || "$x" == */gh ]] && return 0
    done
    return 1
}

gh_option_expansion() {
    local s="$1" n=${#1} i=0 c nx body
    local sq=false dq=false exp=false first=""
    while (( i < n )); do
        c="${s:i:1}"
        if $sq; then                                # single quotes: all literal
            if [[ "$c" == "'" ]]; then
                sq=false
            elif [[ -z "$first" ]]; then
                first="$c"
            fi
            i=$((i + 1)); continue
        fi
        if ! $dq && [[ "$c" == [[:space:]] ]]; then # a word ends
            if $exp && [[ "$first" == "-" ]]; then return 0; fi
            exp=false; first=""
            i=$((i + 1)); continue
        fi
        case "$c" in
            \\)                                     # an escaped character is literal
                [[ -z "$first" ]] && first="${s:i+1:1}"
                i=$((i + 2)); continue ;;
            "'")
                if ! $dq; then sq=true; i=$((i + 1)); continue; fi ;;
            '"')
                if $dq; then dq=false; else dq=true; fi
                i=$((i + 1)); continue ;;
            '$')
                nx="${s:i+1:1}"
                case "$nx" in
                    "'"|'"')
                        $dq || return 0 ;;          # $'...' and $"..."
                    '{')
                        body="${s:i+2}"; body="${body%%\}*}"
                        [[ "$body" == *[-=+/@]* ]] && return 0
                        exp=true; i=$((i + 3 + ${#body})); continue ;;
                    '('|'[')
                        return 0 ;;
                    [A-Za-z_])
                        exp=true; i=$((i + 2))
                        while [[ "${s:i:1}" == [A-Za-z0-9_] ]]; do i=$((i + 1)); done
                        continue ;;
                    [0-9]|'@'|'*'|'#'|'?'|'$'|'!'|'-')
                        exp=true; i=$((i + 2)); continue ;;
                esac ;;
            '*'|'?'|'[')
                if ! $dq; then                      # an unquoted glob
                    [[ -z "$first" ]] && return 0
                    exp=true; i=$((i + 1)); continue
                fi ;;
            '{')
                if ! $dq; then                      # {a,b} and {a..b}; {owner} is text
                    body="${s:i+1}"; body="${body%%\}*}"
                    if [[ "$body" != "${s:i+1}" && ( "$body" == *,* || "$body" == *..* ) ]]; then
                        return 0
                    fi
                fi ;;
        esac
        [[ -z "$first" ]] && first="$c"
        i=$((i + 1))
    done
    $exp && [[ "$first" == "-" ]]
}

# ─── Write-redirection guard ──────────────────────────────────────────
# A prefix rule like `Bash(git *)` glob-matches the whole sub-command, so
# `git log > ~/.bashrc` matches `git *` and would auto-approve a write to a
# path the rule never meant to cover. A redirection is not a split point, so
# it rides inside the sub-command. Force a prompt on any output redirection to
# a file, even on a prefix match. fd-duplications (2>&1, >&2) and the std
# devices are not writable files a rule needs to cover, and stay auto-approvable.
has_write_redirection() {
    local s
    # POSIX token boundary: BSD sed does not recognize GNU's \>. Requiring
    # whitespace/end also keeps /dev/null.backup and other suffixes guarded.
    s="$(printf '%s' "$1" | sed -E '
        s/[0-9]*[<>]&([0-9]+-?|-)([[:space:]]|$)/\2/g
        s/[0-9]*>>?[[:space:]]*\/dev\/(null|stdout|stderr)([[:space:]]|$)/\2/g
    ')"
    [[ "$s" == *'>'* ]]
}

# ─── Main logic ───────────────────────────────────────────────────────

SPLIT_OUTPUT=$(split_commands "$COMMAND") || {
    log "PASS: $COMMAND (unparseable quoting)"
    exit 0
}

SUBCMDS=()
while IFS= read -r line; do
    read -r trimmed <<< "$line"
    [[ -n "$trimmed" ]] && SUBCMDS+=("$trimmed")
done <<< "$SPLIT_OUTPUT"

if [[ ${#SUBCMDS[@]} -eq 0 ]]; then
    log "PASS: $COMMAND (empty after split)"
    exit 0
fi

for sub in "${SUBCMDS[@]}"; do
    if has_write_redirection "$sub"; then
        log "PASS: $COMMAND (write redirection, prompt kept: $sub)"
        exit 0
    fi
    if is_gh_command "$sub" && gh_option_expansion "$sub"; then
        log "PASS: $COMMAND (an expansion can form a gh option, prompt kept: $sub)"
        exit 0
    fi
    if ! matches_any "$sub" "${SPECS[@]}"; then
        log "PASS: $COMMAND (no match for: $sub)"
        exit 0
    fi
done

if [[ ${#SUBCMDS[@]} -eq 1 ]]; then
    approve "matches allow pattern"
else
    approve "all ${#SUBCMDS[@]} sub-commands match allow patterns"
fi
