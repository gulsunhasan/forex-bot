#!/data/data/com.termux/files/usr/bin/bash
# Sinyal botunu arka planda başlatır (Termux).
# Telegram bilgileri ~/.forexbot.env dosyasından okunur.

cd "$(dirname "$0")" || exit 1
[ -f ~/.forexbot.env ] && . ~/.forexbot.env

if [ -z "$TELEGRAM_TOKEN" ] || [ -z "$TELEGRAM_CHAT_ID" ]; then
  echo "UYARI: ~/.forexbot.env içinde TELEGRAM_TOKEN veya TELEGRAM_CHAT_ID yok, Telegram kapalı çalışacak."
fi

command -v termux-wake-lock >/dev/null && termux-wake-lock   # Android uyutmasın

if pgrep -f "signal_bot.py" >/dev/null; then
  echo "Sinyal botu zaten çalışıyor. Yeniden başlatmak için: ./durdur.sh && ./baslat.sh"
  exit 0
fi

nohup python -u signal_bot.py >> bot_cikti.log 2>&1 &
sleep 3
if pgrep -f "signal_bot.py" >/dev/null; then
  echo "✅ Sinyal botu başladı. Telegram'a 'bot başladı' mesajı gelmeli."
  echo "   Çıktıyı görmek için: tail -f bot_cikti.log"
else
  echo "❌ Bot başlamadı. Son çıktı:"
  tail -20 bot_cikti.log
fi
