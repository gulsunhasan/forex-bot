#!/usr/bin/env bash
# Sinyal botunu (ve onu yeniden başlatan bekçi döngüsünü) durdurur. Termux ve Mac'te çalışır.
if pgrep -f "signal_bot.py" >/dev/null; then
  pkill -f "while true; do .*signal_bot.py"   # önce bekçi, yoksa botu yeniden açar
  pkill -f "signal_bot.py"
  sleep 1
  pkill -9 -f "signal_bot.py" 2>/dev/null
  echo "Sinyal botu durduruldu."
else
  echo "Çalışan sinyal botu yok."
fi
