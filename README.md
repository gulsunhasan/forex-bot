# Kripto + Forex Sinyal Botu

Fiyatları izler, sinyal değişince **Telegram'dan** haber verir. **İşlem açmaz**, alım satım kararı sizindir. Yatırım tavsiyesi değildir.

| | Strateji | Zaman dilimi | Durum |
|---|---|---|---|
| **Kripto** (BTC, ETH, SOL) | Fiyat SMA200 üstündeyse AL, zirveden %15 düşerse veya SMA200 altına inerse ÇIK. Short yok. | Günlük | **Ana sinyal**: 2022–23 ve 2024–26 testlerinde 3 coinde de pozitif |
| **Forex** (EURUSD, GBPUSD, USDJPY) | SMA20/50 yönü + ADX>20 + SMA200 + MACD onayı, güç puanı 0–4 | 4 saatlik | **Bilgi amaçlı**: testlerde kanıtlanmış avantajı yok |

Telegram komutları: `/durum` · `/son` · `/kaldirac` · `/yardim`. Her gün saat 09:00'da özet gönderir.

### Kaldıraç ve risk
Her sinyalde: kaldıraçsız pozisyon büyüklüğü (hesabın %1'i riske), 2x/3x'te stopta hesap kaybı ve yaklaşık likidasyon fiyatı. Forexte %1 risk için gereken pozisyon büyüklüğü.

`kaldirac_test.py` sonucu (geçmiş veri, maliyet dahil):

| | 1x | 2x | 3x | 5x |
|---|---|---|---|---|
| Kripto (BTC/ETH/SOL) | tüm dönemlerde pozitif, düşüş %18–58 | ETH'de getiri arttı, SOL 2024–26'da azaldı; düşüş %32–86 | SOL'de hesap sıfırlandı | 3 coinde de hesap sıfırlandı |

Forex 1x: −%13…+%4 (avantaj yok). 10x: çoğu paritede −%17…−%84. 30x: −%45…−%100.
İsabet oranı %20–50; **%100'e yakın başarı oranı olan sistem yok.**

---

## Tablete kurulum (Termux)

### 1. Gerekli paketler
```bash
pkg update -y && pkg install -y python git procps
```

### 2. Botu indirin
```bash
cd ~ && git clone https://github.com/gulsunhasan/forex-bot.git forex-bot && cd forex-bot && chmod +x *.sh
```

### 3. Telegram botu
1. Telegram'da **@BotFather** → `/newbot` → isim verin → **token**'ı kopyalayın.
   (İddaa botunun Telegram botunu da kullanabilirsiniz; ama iki program aynı token ile komut dinlerse komutlar karışır. **Ayrı bot önerilir.**)
2. Yeni botunuzu açıp **/start** yazın.
3. Token'ı tablette kaydedin (TOKEN yerine kendi token'ınızı yapıştırın):
```bash
echo 'export TELEGRAM_TOKEN="TOKEN"' > ~/.forexbot.env && chmod 600 ~/.forexbot.env
```
4. Chat ID'nizi bulun:
```bash
cd ~/forex-bot && . ~/.forexbot.env && python signal_bot.py --chat-id-bul
```
5. Çıkan numarayı kaydedin (NUMARA yerine):
```bash
echo 'export TELEGRAM_CHAT_ID="NUMARA"' >> ~/.forexbot.env
```
6. Deneme mesajı:
```bash
cd ~/forex-bot && . ~/.forexbot.env && python signal_bot.py --test-bildirim
```

### 4. Başlatın
```bash
cd ~/forex-bot && ./baslat.sh
```
Telegram'a "✅ Sinyal botu başladı" mesajı gelir. Durdurmak için `./durdur.sh`. (Bu iki betik Mac'te de çalışır.)

### 5. Güncelleme
```bash
cd ~/forex-bot && ./durdur.sh && git pull && ./baslat.sh
```

### Tablet yeniden başlayınca otomatik açılsın (isteğe bağlı)
**Termux:Boot** uygulamasını (F-Droid) kurup bir kez açın, sonra:
```bash
mkdir -p ~/.termux/boot && printf '#!/data/data/com.termux/files/usr/bin/sh\ntermux-wake-lock\n~/forex-bot/baslat.sh\n' > ~/.termux/boot/forex-bot && chmod +x ~/.termux/boot/forex-bot
```
Android ayarlarında Termux için **pil optimizasyonunu kapatın**, yoksa sistem botu öldürebilir.

---

## Dosyalar
- `signal_bot.py`: bot (saf Python, ek kütüphane yok)
- `strateji.py`: kurallar (bot ve testler aynı dosyayı kullanır)
- `gostergeler.py`: SMA, EMA, RSI, MACD, ATR, ADX
- `kripto_test.py`, `forex_test.py`, `backtest.py`: geçmiş testler (Mac'te; pandas/yfinance gerekir)
- `baslat.sh`, `durdur.sh`: Termux başlat/durdur
