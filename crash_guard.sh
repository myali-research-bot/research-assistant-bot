#!/usr/bin/env bash
# crash_guard.sh — a bot that dies on start must be noticed, once, and the guard must never be the reason it stops.
#
# The loop calls it three ways:
#   crash_guard.sh pull                      prints "yes" unless a rollback froze the pull for this run
#   crash_guard.sh note <rc> <started> <sha>  after every run: counts fast failures in a row, alerts once, remembers
#                                             the last sha that stayed up
#   crash_guard.sh reset <sha>                rolls back to that sha, and only when CRASH_ROLLBACK=1
#
# Every failure inside this script is swallowed on purpose: a guard that stops the bot is worse than no guard.
set +e
STATE=${CRASH_STATE:-/tmp/crash_guard}
mkdir -p "$STATE" 2>/dev/null
FAILS="$STATE/fails"; ALERTED="$STATE/alerted"; GOOD="$STATE/good"; FROZEN="$STATE/frozen"
FAST=60            # a run shorter than this never really started
TRIP=3             # this many in a row is a crash loop

num() { cat "$1" 2>/dev/null | tr -dc '0-9'; }
say() { printf '%s\n' "$1"; }

alert() {          # one message per incident, never one per cycle
  [ "$(num "$ALERTED")" = "1" ] && return 0
  echo 1 > "$ALERTED" 2>/dev/null
  # the same two names the bot itself reads (bot.py: TELEGRAM_TOKEN, OWNER_ID) and the same base, in the same order
  if [ -z "${TELEGRAM_TOKEN:-}" ] || [ -z "${OWNER_ID:-}" ]; then
    echo "[crash_guard] cannot alert: TELEGRAM_TOKEN/OWNER_ID missing. The alert was: $1" >&2
    return 0
  fi
  api="${TG_BASE:-https://api.telegram.org}"
  code=$(${CRASH_CURL:-curl} -s -o /dev/null -w '%{http_code}' -m 10 "$api/bot${TELEGRAM_TOKEN}/sendMessage" \
      --data-urlencode "chat_id=${OWNER_ID}" --data-urlencode "text=$1" 2>/dev/null)
  case "$code" in
    200) ;;
    *) echo "[crash_guard] alert not delivered (http ${code:-none}). The alert was: $1" >&2 ;;
  esac
  return 0
}

case "${1:-}" in
  pull)
    if [ "$(num "$FROZEN")" = "1" ]; then say no; else say yes; fi
    ;;
  note)
    rc=$(printf '%s' "${2:-0}" | tr -dc '0-9'); rc=${rc:-0}
    started=$(printf '%s' "${3:-0}" | tr -dc '0-9'); started=${started:-0}
    sha=${4:-?}
    now=$(date +%s 2>/dev/null); now=${now:-0}
    elapsed=$(( now - started ))
    if [ "$rc" = "0" ] || [ "$elapsed" -ge "$FAST" ]; then
      echo 0 > "$FAILS" 2>/dev/null; echo 0 > "$ALERTED" 2>/dev/null; echo "$sha" > "$GOOD" 2>/dev/null
    else
      f=$(( $(num "$FAILS") + 1 )); echo "$f" > "$FAILS" 2>/dev/null
      if [ "$f" -ge "$TRIP" ]; then
        last=$(cat "$GOOD" 2>/dev/null); last=${last:-غير معروف}
        alert "البوت بيموت عند بداية التشغيل: ${f} مرات ورا بعض على ${sha}. آخر نسخة عاشت: ${last}."
        if [ "${CRASH_ROLLBACK:-0}" = "1" ] && [ -n "$(cat "$GOOD" 2>/dev/null)" ]; then
          bash "$0" reset "$(cat "$GOOD" 2>/dev/null)" >/dev/null 2>&1
        fi
      fi
    fi
    ;;
  reset)
    [ "${CRASH_ROLLBACK:-0}" = "1" ] || { say "rollback off"; exit 0; }
    target=${2:-}
    [ -n "$target" ] || exit 0
    if git reset --hard "$target" >/dev/null 2>&1; then echo 1 > "$FROZEN" 2>/dev/null; say "reset to $target"
    else say "reset failed"; fi
    ;;
esac
exit 0
