#!/usr/bin/env bash
# One command to put the bot on a Linux server.
#
#   bash install.sh            install everything and start the bot as a service
#   DRY_RUN=1 bash install.sh  show exactly what it would do, change nothing
#
# It installs the Python packages, writes a systemd service that starts the bot again by itself after a
# crash or a server reboot, and starts it. It never invents a token: it reads .env next to this script.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="${SERVICE_NAME:-om-bot}"
RUN_USER="${RUN_USER:-$(id -un)}"
PY="${PYTHON:-python3}"
VENV="$DIR/.venv"
UNIT_DIR="${UNIT_DIR:-/etc/systemd/system}"
UNIT="$UNIT_DIR/$SERVICE_NAME.service"
DRY="${DRY_RUN:-0}"
say() { printf '%s\n' "$*"; }
run() { if [ "$DRY" = "1" ]; then printf '[dry] %s\n' "$*"; else "$@"; fi; }
need_root() {
  if [ "$DRY" = "1" ]; then return 0; fi
  if [ "$(id -u)" -eq 0 ]; then SUDO=""; elif command -v sudo >/dev/null 2>&1; then SUDO="sudo"; else
    say "لازم تشغّل الأمر ده بصلاحية المدير (root) أو يكون sudo متاح، لأنه بيكتب خدمة في systemd."; exit 1; fi
}

say "== فحص المتطلبات =="
command -v "$PY" >/dev/null 2>&1 || { say "مش لاقي $PY. ثبّت بايثون 3 أولاً."; exit 1; }
if [ ! -f "$DIR/.env" ]; then
  say "مفيش ملف .env جنب السكربت."
  say "اعمله الأول بالأسطر دي (بالقيم بتاعتك) وبعدين شغّل الأمر تاني:"
  say "  TELEGRAM_TOKEN=توكن-البوت"
  say "  OWNER_ID=رقم-حسابك"
  say "  GEMINI_API_KEY=مفتاح-جوجل"
  exit 1
fi
if ! grep -q '^TELEGRAM_TOKEN=' "$DIR/.env"; then
  say "ملف .env مفيهوش TELEGRAM_TOKEN. البوت مش هيقدر يشتغل من غيره."; exit 1
fi

say "== تجهيز بايثون =="
if [ ! -d "$VENV" ]; then run "$PY" -m venv "$VENV"; fi
run "$VENV/bin/pip" install --quiet --upgrade pip
if [ -f "$DIR/requirements.txt" ]; then run "$VENV/bin/pip" install --quiet -r "$DIR/requirements.txt"; fi
run mkdir -p "$DIR/logs"

say "== كتابة الخدمة =="
UNIT_TEXT="[Unit]
Description=Academic research bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$RUN_USER
WorkingDirectory=$DIR
EnvironmentFile=$DIR/.env
ExecStart=$VENV/bin/python -u $DIR/bot.py
Restart=always
RestartSec=5
StandardOutput=append:$DIR/logs/bot.log
StandardError=append:$DIR/logs/bot.log

[Install]
WantedBy=multi-user.target"
if [ "$DRY" = "1" ]; then
  say "--- $UNIT ---"
  say "$UNIT_TEXT"
else
  need_root
  printf '%s\n' "$UNIT_TEXT" | $SUDO tee "$UNIT" >/dev/null
fi
run ${SUDO:-} systemctl daemon-reload
run ${SUDO:-} systemctl enable --now "$SERVICE_NAME"

if [ "$DRY" = "1" ]; then
  say "== خلص (تجربة بدون تنفيذ) =="
else
  sleep 3
  if ${SUDO:-} systemctl is-active --quiet "$SERVICE_NAME"; then
    say "✅ البوت شغال كخدمة اسمها $SERVICE_NAME، وهيرجع لوحده بعد أي ريستارت."
    say "   الحالة: systemctl status $SERVICE_NAME"
    say "   السجل:  tail -f $DIR/logs/bot.log"
  else
    say "❌ الخدمة ما اشتغلتش. شوف السبب بـ: journalctl -u $SERVICE_NAME -n 50"
    exit 1
  fi
fi
