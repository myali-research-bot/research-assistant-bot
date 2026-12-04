#!/usr/bin/env bash
# One command to update the bot on the server, and it proves the bot came back.
#
#   bash update.sh            pull the newest version, install what changed, restart, confirm it is running
#   DRY_RUN=1 bash update.sh  show what it would do, change nothing
#
# If the bot does not come back it exits with an error and prints the log, so a silent dead bot cannot happen.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="${SERVICE_NAME:-om-bot}"
VENV="$DIR/.venv"
DRY="${DRY_RUN:-0}"
WAIT_SECONDS="${WAIT_SECONDS:-30}"
say() { printf '%s\n' "$*"; }
run() { if [ "$DRY" = "1" ]; then printf '[dry] %s\n' "$*"; else "$@"; fi; }

cd "$DIR"
[ -d .git ] || { say "المجلد ده مش نسخة git، فمفيش تحديث تلقائي."; exit 1; }
[ -x "$VENV/bin/pip" ] || { say "مفيش بيئة بايثون هنا. شغّل install.sh الأول."; exit 1; }
if [ "$DRY" != "1" ]; then
  if [ "$(id -u)" -eq 0 ]; then SUDO=""; elif command -v sudo >/dev/null 2>&1; then SUDO="sudo"; else
    say "لازم صلاحية المدير (أو sudo) عشان نعمل ريستارت للخدمة."; exit 1; fi
fi

say "== جلب آخر نسخة =="
BEFORE="$(git rev-parse HEAD)"
run git fetch --quiet origin main
if [ "$DRY" != "1" ]; then
  git merge --ff-only --quiet origin/main
  AFTER="$(git rev-parse HEAD)"
  if ! git diff --quiet "$BEFORE" "$AFTER" -- requirements.txt; then
    say "== مكتبات اتغيرت: بتتثبت =="
    "$VENV/bin/pip" install --quiet -r requirements.txt
  else
    say "المكتبات زي ما هي."
  fi
  if [ "$BEFORE" = "$AFTER" ]; then say "مفيش نسخة جديدة، البوت زي ما هو."; else say "من $BEFORE إلى $AFTER"; fi
else
  run git merge --ff-only --quiet origin/main
fi

say "== إعادة التشغيل =="
run ${SUDO:-} systemctl restart "$SERVICE_NAME"

if [ "$DRY" = "1" ]; then say "== خلص (تجربة بدون تنفيذ) =="; exit 0; fi

say "== التأكد إن البوت رجع =="
for _ in $(seq 1 "$WAIT_SECONDS"); do
  if ${SUDO:-} systemctl is-active --quiet "$SERVICE_NAME"; then
    say "✅ البوت رجع وشغال على آخر نسخة."
    exit 0
  fi
  sleep 1
done
say "❌ البوت ما رجعش خلال $WAIT_SECONDS ثانية. آخر السجل:"
${SUDO:-} journalctl -u "$SERVICE_NAME" -n 30 --no-pager || true
exit 1
