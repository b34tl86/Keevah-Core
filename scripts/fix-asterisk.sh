#!/usr/bin/env bash
# Adds what Keevah's warm transfers and meetings need to an Asterisk you set up yourself.
#
# Keevah's updates never edit extensions.conf or manager.conf by hand-made installs, so after an update a new part
# of the dialplan can be missing (a conference call then rings nobody). This adds only what is missing, keeps a
# dated copy of every file it changes, reloads Asterisk and checks the result. Safe to run again at any time.
#
#   sudo bash scripts/fix-asterisk.sh           fix what is missing
#   sudo bash scripts/fix-asterisk.sh --check   only say what is missing, change nothing
#
# AST_ETC (default /etc/asterisk) is where Asterisk's files are.
set -Eeuo pipefail

APP_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
AST_ETC=${AST_ETC:-/etc/asterisk}
EXAMPLE=$APP_DIR/asterisk/extensions.conf.example
EXTENSIONS=$AST_ETC/extensions.conf
MANAGER=$AST_ETC/manager.conf
STAMP=$(date +%Y%m%d-%H%M%S)
CHECK_ONLY=no
[ "${1:-}" = "--check" ] && CHECK_ONLY=yes

if [ -t 1 ]; then GRN=$'\033[32m' YEL=$'\033[33m' RED=$'\033[31m' R=$'\033[0m'; else GRN='' YEL='' RED='' R=''; fi
ok() { printf '  %s✓%s %s\n' "$GRN" "$R" "$1"; }
todo() { printf '  %s•%s %s\n' "$YEL" "$R" "$1"; }
fail() { printf '  %s✗ %s%s\n' "$RED" "$1" "$R" >&2; exit 1; }

CHANGED=no       # a file was changed (or, with --check, would be)
PROBLEMS=0       # something this script cannot fix by itself

# A context's lines, from its [heading] to the next heading or the end of the file, without trailing empty lines.
context_of() {
    awk -v name="[$1]" '$0 == name {on = 1} on && $0 != name && /^\[/ {exit} on' "$2" \
        | awk '{lines[NR] = $0} END {n = NR; while (n > 0 && lines[n] == "") n--; for (i = 1; i <= n; i++) print lines[i]}'
}
has_context() { grep -qxF "[$1]" "$2" 2>/dev/null; }
backup() { cp -p "$1" "$1.keevah-$STAMP"; }

[ -f "$EXAMPLE" ] || fail "Can't find $EXAMPLE. Run this from Keevah's folder: sudo bash scripts/fix-asterisk.sh"
[ -f "$EXTENSIONS" ] || fail "Can't find $EXTENSIONS. If Asterisk's files are somewhere else, run: sudo AST_ETC=/that/folder bash scripts/fix-asterisk.sh"
if [ "$CHECK_ONLY" = no ] && [ ! -w "$EXTENSIONS" ]; then fail "Run this with sudo: sudo bash scripts/fix-asterisk.sh"; fi

printf '\nChecking Asterisk in %s\n\n' "$AST_ETC"

# 1. The dialplan sections Keevah's calls use. Added at the end of extensions.conf, only when missing.
ensure_context() {
    local name=$1 what=$2 block
    block=$(context_of "$name" "$EXAMPLE")
    [ -n "$block" ] || fail "The example file has no [$name]. Update Keevah first."
    if has_context "$name" "$EXTENSIONS"; then
        ok "[$name] is there ($what)"
        return 0
    fi
    CHANGED=yes
    if [ "$CHECK_ONLY" = yes ]; then todo "[$name] is missing ($what)"; return 0; fi
    backup "$EXTENSIONS"
    printf '\n; Added by Keevah (scripts/fix-asterisk.sh) on %s\n%s\n' "$(date +%F)" "$block" >>"$EXTENSIONS"
    ok "[$name] added ($what)"
}
ensure_context keevah-consult "warm transfers"
ensure_context keevah-meeting "conference calls"

# An older copy of [keevah-meeting] (before Keeva could take notes) works for calls but cannot be fixed by adding.
if has_context keevah-meeting "$EXTENSIONS" && [ "$CHECK_ONLY" = no -o "$CHANGED" = no ]; then
    meeting=$(context_of keevah-meeting "$EXTENSIONS")
    if ! grep -q '^exten => keeva,1' <<<"$meeting" || ! grep -q 'meeting-notice' <<<"$meeting"; then
        todo "Your [keevah-meeting] is an older copy: Keeva can't take notes in it. Replace it with the one in asterisk/extensions.conf.example."
        PROBLEMS=$((PROBLEMS + 1))
    fi
fi

# 2. Keevah's manager user needs "reporting" in its write line to see who is in a meeting room.
if [ -f "$MANAGER" ]; then
    if awk '/^\[/ {in_keevah = ($0 == "[keevah]")} in_keevah && /^write[ \t]*=/ && /call/ && /originate/ && /system/ && /reporting/ {found = 1} END {exit !found}' "$MANAGER"; then
        ok "manager.conf lets Keevah see meeting rooms"
    elif ! awk '/^\[/ {in_keevah = ($0 == "[keevah]")} in_keevah && /^write[ \t]*=/ {found = 1} END {exit !found}' "$MANAGER"; then
        todo "manager.conf has no [keevah] user with a write line. Copy it from asterisk/manager.conf.example."
        PROBLEMS=$((PROBLEMS + 1))
    else
        CHANGED=yes
        if [ "$CHECK_ONLY" = yes ]; then
            todo "manager.conf: Keevah's user can't see meeting rooms (needs reporting)"
        else
            backup "$MANAGER"
            tmp=$(mktemp)
            awk '/^\[/ {in_keevah = ($0 == "[keevah]")}
                 in_keevah && /^write[ \t]*=/ {
                     sub(/[ \t]+$/, "")
                     n = split("call originate system reporting", need, " ")
                     for (i = 1; i <= n; i++) if (index($0, need[i]) == 0) $0 = $0 "," need[i]
                 } {print}' "$MANAGER" >"$tmp"
            cat "$tmp" >"$MANAGER"
            rm -f "$tmp"
            ok "manager.conf: Keevah's user can now see meeting rooms and run transfers"
        fi
    fi
else
    todo "No $MANAGER found. Copy it from asterisk/manager.conf.example."
    PROBLEMS=$((PROBLEMS + 1))
fi

# 3. Asterisk needs its ConfBridge module for a meeting's room.
if command -v asterisk >/dev/null 2>&1 && asterisk -rx "core show version" >/dev/null 2>&1; then
    if asterisk -rx "module show like confbridge" 2>/dev/null | grep -q 'app_confbridge.*Running'; then
        ok "Asterisk's ConfBridge is running"
    elif [ "$CHECK_ONLY" = yes ]; then
        todo "Asterisk's ConfBridge (app_confbridge) isn't running"
    elif asterisk -rx "module load app_confbridge.so" 2>/dev/null | grep -qi 'loaded'; then
        ok "Asterisk's ConfBridge loaded"
    else
        todo "Asterisk's ConfBridge (app_confbridge) won't load. Install Asterisk's standard modules package."
        PROBLEMS=$((PROBLEMS + 1))
    fi

    # 4. Tell Asterisk, then check it understood.
    if [ "$CHECK_ONLY" = no ] && [ "$CHANGED" = yes ]; then
        asterisk -rx "dialplan reload" >/dev/null 2>&1 || true
        asterisk -rx "manager reload" >/dev/null 2>&1 || true
        if asterisk -rx "dialplan show keevah-meeting" 2>/dev/null | grep -q 'no existence'; then
            todo "Asterisk reloaded but still doesn't show [keevah-meeting]. Check $EXTENSIONS for errors: asterisk -rx \"dialplan reload\""
            PROBLEMS=$((PROBLEMS + 1))
        else
            ok "Asterisk reloaded and shows [keevah-meeting]"
        fi
    fi
else
    todo "Can't reach Asterisk from here (is it running? did you use sudo?), so nothing was reloaded or checked."
    PROBLEMS=$((PROBLEMS + 1))
fi

printf '\n'
if [ "$PROBLEMS" -gt 0 ]; then
    printf '%sDone, but %s thing(s) above still need you.%s\n' "$YEL" "$PROBLEMS" "$R"
    exit 2
elif [ "$CHECK_ONLY" = yes ] && [ "$CHANGED" = yes ]; then
    printf 'Something is missing. Run it again without --check to fix it.\n'
    exit 1
elif [ "$CHANGED" = yes ]; then
    printf '%sFixed. Try the conference call again.%s Copies of the old files are next to them, ending .keevah-%s\n' "$GRN" "$R" "$STAMP"
else
    printf '%sNothing to fix: everything Keevah needs is already there.%s\n' "$GRN" "$R"
fi
