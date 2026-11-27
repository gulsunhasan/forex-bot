#!/usr/bin/env bash
# Sinyal botunu durdurur. Hem Termux hem Mac'te çalışır.
if pkill -f "signal_bot.py"; then
  echo "Sinyal botu durduruldu."
else
  echo "Çalışan sinyal botu yok."
fi
