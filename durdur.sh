#!/data/data/com.termux/files/usr/bin/bash
# Sinyal botunu durdurur.
if pkill -f "signal_bot.py"; then
  echo "Sinyal botu durduruldu."
else
  echo "Çalışan sinyal botu yok."
fi
