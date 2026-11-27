#!/usr/bin/env bash
# Sinyal botunu arka planda başlatır. Hem Termux (tablet) hem Mac'te çalışır.
# Telegram bilgileri ~/.forexbot.env dosyasından okunur.

cd "$(dirname "$0")" || exit 1
[ -f ~/.forexbot.env ] && . ~/.forexbot.env

if [ -z "$TELEGRAM_TOKEN" ] || [ -z "$TELEGRAM_CHAT_ID" ]; then
  echo "UYARI: ~/.forexbot.env içinde TELEGRAM_TOKEN veya TELEGRAM_CHAT_ID yok, Telegram kapalı çalışacak."
fi

if pgrep -f "signal_bot.py" >/dev/null; then
  echo "Sinyal botu zaten çalışıyor. Yeniden başlatmak için: ./durdur.sh && ./baslat.sh"
  exit 0
fi

# Python seç: proje sanal ortamı > python3 > python
if [ -x .venv/bin/python ]; then PY=.venv/bin/python
elif command -v python3 >/dev/null; then PY=python3
else PY=python; fi

# Log dosyası 1 MB'ı geçtiyse son 2000 satırı tut
if [ -f bot_cikti.log ] && [ "$(wc -c < bot_cikti.log)" -gt 1000000 ]; then
  tail -n 2000 bot_cikti.log > bot_cikti.log.tmp && mv bot_cikti.log.tmp bot_cikti.log
fi

# Bekçi döngüsü: bot herhangi bir nedenle kapanırsa 30 sn sonra yeniden başlar (7/24).
# ./durdur.sh hem döngüyü hem botu kapatır.
BEKCI="while true; do \"$PY\" -u signal_bot.py; echo \"[\$(date)] bot kapandi, 30 sn sonra yeniden baslatiliyor\"; sleep 30; done"

if command -v termux-wake-lock >/dev/null; then
  termux-wake-lock                                   # Android uyutmasın
  nohup sh -c "$BEKCI" >> bot_cikti.log 2>&1 &
elif command -v caffeinate >/dev/null; then
  nohup caffeinate -i sh -c "$BEKCI" >> bot_cikti.log 2>&1 &   # Mac uyumasın
else
  nohup sh -c "$BEKCI" >> bot_cikti.log 2>&1 &
fi

sleep 3
if pgrep -f "signal_bot.py" >/dev/null; then
  echo "✅ Sinyal botu başladı. Telegram'a 'bot başladı' mesajı gelmeli."
  echo "   Çıktıyı görmek için: tail -f bot_cikti.log"
else
  echo "❌ Bot başlamadı. Son çıktı:"
  tail -20 bot_cikti.log
fi
