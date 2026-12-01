# Proje: Kripto + Forex Sinyal Botu

Kullanıcı Türkçe yazar ve çoğunlukla telefondan çalışır. **Yanıtları Türkçe, kısa ve adım adım ver.** Kod bloklarını tek tek kopyalanabilir şekilde yaz.

## Ne yapıyor
Fiyatları izliyor, sinyal değişince Telegram'dan mesaj gönderiyor. **İşlem açmıyor**, broker bağlantısı yok. Alım satım kararını kullanıcı veriyor. Kişisel yatırım tavsiyesi verme.

## Nerede çalışıyor
- **Canlı bot:** Kullanıcının Android tabletinde, **Termux** içinde 7/24 çalışıyor. Aynı tablette ayrı bir iddaa botu da var, ona dokunma.
- Güncelleme akışı: değişiklik bu repoya push edilir, kullanıcı tablette şunu çalıştırır:
  `cd ~/forex-bot && ./durdur.sh && git pull && ./baslat.sh`
  ya da Telegram'dan `/guncelle` (git pull + `--surum` ile açılış testi, başarısızsa eski commit'e döner, sonra `os.execv` ile yeniden başlar). Her değişiklikten sonra kullanıcıya bunu hatırlat. `baslat.sh` bekçi döngüsüyle çalışır (çökerse 30 sn sonra yeniden açar); `durdur.sh` ikisini birden kapatır.
- Telegram bilgileri tablette `~/.forexbot.env` dosyasında durur (`TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`). **Token'ı asla repoya koyma, kullanıcıdan isteme.** Repo herkese açık.

## Kurallar
- `signal_bot.py`, `strateji.py`, `gostergeler.py`, `kaynaklar.py`, `gecmis.py`, `yz.py`, `kasa.py`, `karne.py`, `evren.py`, `islem_plani.py` **saf Python** kalmalı (yalnızca standart kütüphane; `certifi` isteğe bağlı). Termux'ta pandas/numpy kurmak zor. Yeni bağımlılık ekleme.
- Strateji kuralları **sadece `strateji.py`'de** yaşar. Bot ve testler (`kripto_test.py`, `forex_test.py`) aynı fonksiyonları kullanır, böylece test edilen kural ile canlı kural aynı kalır.
- Test scriptleri (`backtest.py`, `kripto_test.py`, `forex_test.py`, `kaldirac_test.py`, `vade_test.py`) pandas/yfinance kullanır. Bunlar tablette değil, geliştirme ortamında çalışır.
- Veri kaynağı: kripto Binance → OKX → Yahoo (`kaynaklar.py`); borsa/forex Yahoo chart API, anahtar gerektirmez. Sembol eşlemesi `signal_bot.ENDEKSLER` (BIST100→`XU100.IS`, SP500→`^GSPC` ...). Haberler Google Haberler RSS. ABD Kongre işlem verisinin ücretsiz kaynakları (house/senate-stock-watcher S3) 2026-11'de 403 veriyordu; `/siyaset` haber başlıklarıyla çalışır.
- Yapay zekâ sağlayıcı sırası: `ANTHROPIC_API_KEY` → Claude, `XAI_API_KEY` → Grok (Responses API `/v1/responses`, `grok-4.7`, web_search + x_search araçları; kullanıcı iddaa botunda da Grok kullanıyor), `GEMINI_API_KEY` → Gemini ücretsiz katman (generateContent, `gemini-flash-latest`, 404'te `gemini-3.5-flash-lite`; web araması yok), hiçbiri → `otomatik_yorum()` kural tabanlı. Telegram `/yzsec` seçimi durum dosyasında `_yz`. Kullanıcı terminal kullanmakta zorlanıyor: anahtarlar Telegram `/anahtar` akışıyla eklenir (sıradaki düz mesaj anahtar sayılır, regex ile doğrulanır, `~/.forexbot.env`'e yazılır, mesaj silinir, deneme yapılır). Kullanıcı ücretsiz istiyor.
- Yapay zekâ: `yz.py`, Claude API'ye urllib ile ham HTTP (proje kuralı gereği SDK yok), `claude-opus-5-5`, `fallbacks: "default"`, web_search aracı. Anahtar tablette `ANTHROPIC_API_KEY`; kullanıcıdan isteme. Sistem istemi kişisel tavsiye vermemeyi ve test bulgularını içerir; bulgular değişirse güncelle.
- Kararlar yalnızca **kapanmış mumlarla** verilir (`kapanmis()`: başlangıç + süre henüz dolmamış mum atılır). Sinyal bir mum sonra uygulanır, ileriye bakma hatası olmamalı.

## Stratejiler ve test bulguları (2026-11)
- **Kripto (ana sinyal):** günlük mum, sadece long. Fiyat SMA200 üstündeyse AL; zirveden %15 düşerse veya SMA200 altına inerse ÇIK; stop sonrası eski zirve aşılınca tekrar gir. 2022–23 ve 2024–26'da BTC/ETH/SOL'ün hepsinde pozitif, düşüşleri al-tutun yaklaşık yarısı. Kriptoda **short açmak zarar ettirdi**.
- **Forex (bilgi amaçlı):** 4 saatlik mum, SMA20/50 yönü + ADX≥20 + SMA200 tarafı + MACD onayı (`FOREX_VARYANTLAR["D_adx_trend_macd"]`). SMA, ADX, MACD, ATR stop ve 3/6/12 aylık momentum varyantlarının **hiçbiri** 5 paritede 1s/4s/1g'de tutarlı avantaj göstermedi. Mesajlarda "kanıtlanmış avantajı yok" yazar. Yeni bir forex kuralı önerirken mutlaka `forex_test.py` ile (dönemlere bölerek, maliyet dahil) test et ve sonucu dürüstçe söyle. Sonucu iyi göstermek için parametre avcılığı yapma.
- **Vadeler (`strateji.KRIPTO_VADELER`, `vade_test.py`):** kısa 4s SMA200+%7, orta 1g SMA50+%10, uzun 1g SMA200+%15 (parametreler test öncesi seçildi). Orta ve uzun 9/9 dönem kârlı; kısa zayıf (BTC'de zararda). Forex vadeleri 1s/4s/1g aynı kural, avantaj yok. Mesajlardaki `VADE_NOTU` metinleri bu sonuçlardan; kural değişirse güncelle.
- **Borsa/emtia:** kripto kurallarıyla aynı (long-only). Test: tüm endekslerde al-tuttan az kazandırdı, düşüşü azalttı → mesajlarda "risk göstergesi". Oto kaldıraç (hedef %15, tavan 2x) 1x'ten iyi değildi.
- **Geniş tarama (`evren.py`, 2026-11):** Binance get-products etiketleriyle (bStocks/stablecoin/tCommodities hariç, ≥1M$ hacim) ~130 coin + BIST 50, ABD 52, DAX 40, forex 15. Günlük özet 09:00 (`gunluk_genis_ozet`, durum `_genis`). Test: altcoin 10/15 kârlı (düşüş %55–100), BIST 14/14 ve ABD 12/14 kârlı ama 0/28 al-tutu geçti (seçim yanlılığı: bugünün büyükleri). `ticker()` sırası: endeks → Yahoo biçimi → kripto → forex (iki FX kodu) → BIST → DAX → ABD → Binance → ABD varsayımı. `/izle` ile ana listeye ekleme (`_izle`).
- **Yeni kural adayları (`yeni_kural_test.py`, 2026-12):** A trend+short (uzun kuralın aynası), B 20/10 Donchian long+short (SMA200 filtreli), C aynısı 4s; 9 coin, 3 dönem, maliyet+fonlama. Hiçbiri tutarlı değil (A yalnız ETH'de her dönem kârlı; B 2024–26'da çoğu coinde zararda; C neredeyse her yerde zararda) → bota EKLENMEDİ. 10x/20x/50x: tüm coin/kural/dönemlerde likidasyon. Kullanıcı 20x/50x istiyor: `/kaldirac BTC 20` hesaplayıcısı (likidasyon fiyatı, son 1 yılda kaç gün o kadar hareket) var, sinyal yok. yfinance 2026-12'de Yahoo'dan veri çekemiyordu; yeni test botun `yahoo()` fonksiyonunu kullanır.
- **İşlem planı (`islem_plani.py`, `/plan`, `/firsat`):** kullanıcı yüksek kaldıraçlı (20x) işlemler için giriş/TP/SL istiyor. Bot yön öngöremez; plan, kullanıcının $ hedef/zararını fiyat seviyesine çevirir (komisyon %0.05/işlem dahil), 1s grafik kontrolü (SMA20/50 yön göstergesi — kanıtlanmış avantaj yok), ve son ~1000 saatte aynı TP/SL'nin önce hangisine değdiğini sayar (aynı mumda ikisi = SL). Grafik quickchart.io URL'si ile `sendPhoto`. Örnek: ETH 20x 5000$ +100/−50$ LONG geçmiş isabet %21 kâr / %76 stop (negatif beklenti) — dürüstçe gösterilir.
- **Oto kaldıraç (`strateji.OTO_KALDIRAC`):** hedef oynaklık / son 30 mum oynaklığı; kripto %50 tavan 2x, forex %10 tavan 10x. Testte kriptoda ort. 0,3–1,2x, likidasyon yok, düşüş azaldı ama getiri bazen azaldı: risk freni, kâr artırıcı değil.
- **Kaldıraç (`kaldirac_test.py`, 2026-11):** Kripto 2x getiriyi ETH'de artırdı, SOL 2024–26'da azalttı, düşüşü %86'ya kadar çıkardı; 3x SOL'de, 5x üç coinde de hesabı sıfırladı. Forexte kaldıraç çoğu parite/dönemde kaybı büyüttü. Mesajlar kaldıraçsız %1 risk büyüklüğünü ve 2x/3x stop kaybını gösterir; risk hesapları `strateji.py` sonunda.

## Telegram
Komutlar: `/durum`, `/detay BTC`, `/analiz SP500`, `/haber [konu]`, `/siyaset`, `/yz soru`, `/piyasa`, `/son`, `/kaldirac`, `/vade`, `/kapat kisa`, `/ac kisa`, `/guncelle`, `/yardim`. Durum anahtarları `PARITE_vade`; `_sessiz` listesi sessiz vadeleri tutar. `_alarmlar` fiyat alarmlarını tutar. Kullanıcının kendi işlemleri `islemler.json` (gitignore; `/yedek` ile Telegram'a dosya, pazar otomatik; `/geriyukle` belge açıklamasıyla). Menüler: `ANA_KLAVYE` (kalıcı alt tuşlar, `BUTON_KOMUT` metni komuta çevirir), `satir_dugmeler()` ile inline düğmeler (callback_data = komut metni, ≤64 bayt), `MENU_KOMUTLARI` → setMyCommands. Argümansız komutlar seçenek düğmesi gösterir. Sinyal dili: yeni sinyalde `SINYAL_BASLIK` (AL SİNYALİ / SAT-ÇIK SİNYALİ) + `ne_yapmali()`; durumda `DURUM_AD`. Karne: `karne.py` (canlı = signals.log, geçmiş = `islemler_cikar`). Komutlar `/sinyal`, `/karne [gecmis]`, `/rapor` (pazar otomatik), `/yzkur`. Yeni komutlar: `/tara`, `/nakit`, `/al`, `/sat`, `/kasa`, `/islemler`, `/islemsil`, `/alarm`, `/alarmlar`, `/alarmsil`, `/yedek`, `/geriyukle`, `/saglik`. Bot yine işlem AÇMAZ; `/al` sadece kayıttır. Her gün 09:00'da özet gönderilir. Yalnızca `TELEGRAM_CHAT_ID`'den gelen komutlara yanıt verilir. İddaa botuyla aynı token kullanılmamalı, aksi halde `getUpdates` çakışır.

## Hızlı kontrol (geliştirme ortamında)
```bash
python signal_bot.py --durum
python signal_bot.py --test-bildirim
pip install pandas yfinance && python kripto_test.py --bol && python forex_test.py --interval 4h
```
