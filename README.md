# Kripto + Forex Sinyal Botu

Fiyatları izler, sinyal değişince **Telegram'dan** haber verir. **İşlem açmaz**, alım satım kararı sizindir. Yatırım tavsiyesi değildir.

Her parite için **kısa / orta / uzun vade** sinyali, ve her sinyalde **botun kaldıraç önerisi (x)**, stop ve %1 risk pozisyon büyüklüğü.

| Vade | Kripto (BTC, ETH, SOL), sadece long | Test sonucu | Forex (EURUSD, GBPUSD, USDJPY) |
|---|---|---|---|
| Kısa | 4 saatlik, SMA200 + %7 stop | zayıf: BTC'de zararda, ETH'de kârlı (2 yıl veri) | 1 saatlik |
| Orta | günlük, SMA50 + %10 stop | 9 dönemin 9'unda kârlı, düşüş %26–72 | 4 saatlik |
| Uzun | günlük, SMA200 + %15 stop (**ana sinyal**) | 9 dönemin 9'unda kârlı, düşüş %18–58 | günlük |

Forex kuralı (SMA20/50 + ADX + SMA200 + MACD) tüm vadelerde **bilgi amaçlıdır**; testlerde kanıtlanmış avantajı yok.

### Bot kaç x diyor?
`hedef oynaklık ÷ son 30 mumun oynaklığı`. Kripto: hedef yıllık %50, tavan 2x. Forex: hedef %10, tavan 10x. 1x'in altı çıkarsa "kaldıraç yok, sermayenin şu kadarıyla spot" der.

`kaldirac_test.py` sonucu (geçmiş veri, maliyet ve likidasyon dahil):

| Kripto uzun vade | 1x | 2x | 3x | 5x | oto |
|---|---|---|---|---|---|
| BTC/ETH/SOL | hepsi kârlı, düşüş %18–58 | ETH'de arttı, SOL 2024–26'da azaldı; düşüş %32–86 | SOL'de hesap sıfırlandı | 3 coinde de sıfırlandı | ort. 0,3–1,2x, likidasyon yok, düşüş genelde azaldı, getiri bazen azaldı |

Forex 1x: −%13…+%4. 10x: çoğu paritede −%17…−%84. 30x: −%45…−%100. Oto: avantaj yok.
İsabet oranı %20–50; **%100'e yakın başarı oranı olan sistem yok.** Oto kaldıraç kâr artırıcı değil, risk frenidir.

### Telegram komutları
| Komut | Ne yapar |
|---|---|
| `/durum` | tüm pariteler, 3 vade |
| `/detay BTC` | bir paritenin ayrıntısı: stop, kaldıraç, risk |
| `/son` | son sinyaller |
| `/kaldirac` | kaldıraç testi özeti |
| `/vade`, `/kapat kisa`, `/ac kisa` | vade bildirimlerini aç/kapat |
| `/guncelle` | GitHub'dan günceller, yeni kod açılmazsa eski sürüme döner, botu yeniden başlatır |

Her gün saat 09:00'da özet gönderir. Bot çökerse `baslat.sh` içindeki bekçi 30 sn sonra yeniden başlatır.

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
Telegram'dan `/guncelle` yazın. Ya da tablette:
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
- `kripto_test.py`, `forex_test.py`, `vade_test.py`, `kaldirac_test.py`, `backtest.py`: geçmiş testler (Mac'te; pandas/yfinance gerekir)
- `baslat.sh`, `durdur.sh`: Termux başlat/durdur
