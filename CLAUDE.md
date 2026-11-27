# Proje: Kripto + Forex Sinyal Botu

Kullanıcı Türkçe yazar ve çoğunlukla telefondan çalışır. **Yanıtları Türkçe, kısa ve adım adım ver.** Kod bloklarını tek tek kopyalanabilir şekilde yaz.

## Ne yapıyor
Fiyatları izliyor, sinyal değişince Telegram'dan mesaj gönderiyor. **İşlem açmıyor**, broker bağlantısı yok. Alım satım kararını kullanıcı veriyor. Kişisel yatırım tavsiyesi verme.

## Nerede çalışıyor
- **Canlı bot:** Kullanıcının Android tabletinde, **Termux** içinde 7/24 çalışıyor. Aynı tablette ayrı bir iddaa botu da var, ona dokunma.
- Güncelleme akışı: değişiklik bu repoya push edilir, kullanıcı tablette şunu çalıştırır:
  `cd ~/forex-bot && ./durdur.sh && git pull && ./baslat.sh`
  Her değişiklikten sonra kullanıcıya bu komutu hatırlat.
- Telegram bilgileri tablette `~/.forexbot.env` dosyasında durur (`TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`). **Token'ı asla repoya koyma, kullanıcıdan isteme.** Repo herkese açık.

## Kurallar
- `signal_bot.py`, `strateji.py`, `gostergeler.py` **saf Python** kalmalı (yalnızca standart kütüphane; `certifi` isteğe bağlı). Termux'ta pandas/numpy kurmak zor. Yeni bağımlılık ekleme.
- Strateji kuralları **sadece `strateji.py`'de** yaşar. Bot ve testler (`kripto_test.py`, `forex_test.py`) aynı fonksiyonları kullanır, böylece test edilen kural ile canlı kural aynı kalır.
- Test scriptleri (`backtest.py`, `kripto_test.py`, `forex_test.py`, `kaldirac_test.py`) pandas/yfinance kullanır. Bunlar tablette değil, geliştirme ortamında çalışır.
- Veri kaynağı: Yahoo Finance chart API (`query1.finance.yahoo.com/v8/finance/chart/...`), anahtar gerektirmez. Forex sembolü `EURUSD=X`, kripto sembolü `BTC-USD`.
- Kararlar yalnızca **kapanmış mumlarla** verilir (son mum atılır). Sinyal bir mum sonra uygulanır, ileriye bakma hatası olmamalı.

## Stratejiler ve test bulguları (2026-11)
- **Kripto (ana sinyal):** günlük mum, sadece long. Fiyat SMA200 üstündeyse AL; zirveden %15 düşerse veya SMA200 altına inerse ÇIK; stop sonrası eski zirve aşılınca tekrar gir. 2022–23 ve 2024–26'da BTC/ETH/SOL'ün hepsinde pozitif, düşüşleri al-tutun yaklaşık yarısı. Kriptoda **short açmak zarar ettirdi**.
- **Forex (bilgi amaçlı):** 4 saatlik mum, SMA20/50 yönü + ADX≥20 + SMA200 tarafı + MACD onayı (`FOREX_VARYANTLAR["D_adx_trend_macd"]`). SMA, ADX, MACD, ATR stop ve 3/6/12 aylık momentum varyantlarının **hiçbiri** 5 paritede 1s/4s/1g'de tutarlı avantaj göstermedi. Mesajlarda "kanıtlanmış avantajı yok" yazar. Yeni bir forex kuralı önerirken mutlaka `forex_test.py` ile (dönemlere bölerek, maliyet dahil) test et ve sonucu dürüstçe söyle. Sonucu iyi göstermek için parametre avcılığı yapma.
- **Kaldıraç (`kaldirac_test.py`, 2026-11):** Kripto 2x getiriyi ETH'de artırdı, SOL 2024–26'da azalttı, düşüşü %86'ya kadar çıkardı; 3x SOL'de, 5x üç coinde de hesabı sıfırladı. Forexte kaldıraç çoğu parite/dönemde kaybı büyüttü. Mesajlar kaldıraçsız %1 risk büyüklüğünü ve 2x/3x stop kaybını gösterir; risk hesapları `strateji.py` sonunda.

## Telegram
Komutlar: `/durum`, `/son`, `/kaldirac`, `/yardim`. Her gün 09:00'da özet gönderilir. Yalnızca `TELEGRAM_CHAT_ID`'den gelen komutlara yanıt verilir. İddaa botuyla aynı token kullanılmamalı, aksi halde `getUpdates` çakışır.

## Hızlı kontrol (geliştirme ortamında)
```bash
python signal_bot.py --durum
python signal_bot.py --test-bildirim
pip install pandas yfinance && python kripto_test.py --bol && python forex_test.py --interval 4h
```
