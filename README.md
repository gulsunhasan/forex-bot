# Kripto + Forex Sinyal Botu

Fiyatları izler, sinyal değişince **Telegram'dan** haber verir. **İşlem açmaz**, alım satım kararı sizindir. Yatırım tavsiyesi değildir.

Her parite için **kısa / orta / uzun vade** sinyali, ve her sinyalde **botun kaldıraç önerisi (x)**, stop ve %1 risk pozisyon büyüklüğü.

| Vade | Kripto (BTC, ETH, SOL), sadece long | Test sonucu | Forex (EURUSD, GBPUSD, USDJPY) |
|---|---|---|---|
| Kısa | 4 saatlik, SMA200 + %7 stop | zayıf: BTC'de zararda, ETH'de kârlı (2 yıl veri) | 1 saatlik |
| Orta | günlük, SMA50 + %10 stop | 9 dönemin 9'unda kârlı, düşüş %26–72 | 4 saatlik |
| Uzun | günlük, SMA200 + %15 stop (**ana sinyal**) | 9 dönemin 9'unda kârlı, düşüş %18–58 | günlük |

Forex kuralı (SMA20/50 + ADX + SMA200 + MACD) tüm vadelerde **bilgi amaçlıdır**; testlerde kanıtlanmış avantajı yok.

**Borsa / emtia** (BIST100, DAX, S&P500, Nasdaq100, altın; ayrıca BIST30, DOW, FTSE, NIKKEI, GUMUS, PETROL): kriptoyla aynı kurallar. Test (`vade_test.py --semboller ...`): **hepsinde al-tuttan az kazandırdı**, sadece düşüşleri azalttı (ör. S&P500 uzun vade +%90 / al-tut +%192, düşüş %21 / %34). Bu yüzden **risk göstergesi** olarak sunulur.

**Veri:** kripto Binance → OKX → Yahoo; borsa ve forex Yahoo. Kripto sinyallerinde vadeli **fonlama oranı** (Binance/OKX) gösterilir.

### Bot kaç x diyor?
`hedef oynaklık ÷ son 30 mumun oynaklığı`. Kripto: hedef yıllık %50, tavan 2x. Forex: hedef %10, tavan 10x. 1x'in altı çıkarsa "kaldıraç yok, sermayenin şu kadarıyla spot" der.

`kaldirac_test.py` sonucu (geçmiş veri, maliyet ve likidasyon dahil):

| Kripto uzun vade | 1x | 2x | 3x | 5x | oto |
|---|---|---|---|---|---|
| BTC/ETH/SOL | hepsi kârlı, düşüş %18–58 | ETH'de arttı, SOL 2024–26'da azaldı; düşüş %32–86 | SOL'de hesap sıfırlandı | 3 coinde de sıfırlandı | ort. 0,3–1,2x, likidasyon yok, düşüş genelde azaldı, getiri bazen azaldı |

Forex 1x: −%13…+%4. 10x: çoğu paritede −%17…−%84. 30x: −%45…−%100. Oto: avantaj yok.

**Short ve 20x/50x denendi mi?** Evet (`yeni_kural_test.py`): düşüş trendinde short ve 20 günlük kırılım (long+short) kuralları hiçbir zaman tutarlı olmadı; 10x/20x/50x'te 9 coinin hepsinde, her dönemde hesap sıfırlandı. Bu yüzden bot düşüş trendinde "🔻 bekle" der ve yüksek kaldıraç için sinyal değil hesaplayıcı sunar.
İsabet oranı %20–50; **%100'e yakın başarı oranı olan sistem yok.** Oto kaldıraç kâr artırıcı değil, risk frenidir.

### Geniş tarama (tüm coinler ve hisseler)
- **Binance:** hacmi 1 milyon $ üstündeki tüm USDT coinleri (hisse tokenları, stabil ve emtia tokenları hariç; ⚠️ = Binance risk izlemesi)
- **BIST** (50 büyük hisse), **ABD** (52), **Almanya** (DAX 40), **forex** (15 çift; `evren.py`)
- Her sabah 09:00 tek mesaj: hangi sembolde yeni AL / SAT sinyali oluştu. Anında: `/tara` → grup seç.
- `/izle THYAO` sembolü ana listeye ekler (15 dakikada bir izlenir, sinyal anında gelir).
- Test (bugünün büyükleri, iyimser): altcoin 10/15 kârlı ama düşüş %55–100; BIST 14/14 ve ABD 12/14 kârlı ama **hiçbiri al-tutu geçmedi**. Hisselerde kural risk göstergesidir.

### Telegram komutları
Yazmana gerek yok: alttaki **kalıcı düğmeler** (Durum, Detay, Analiz, Haber, Tara, Siyaset, Yapay zekâ, Piyasa özeti, Kasa, Alarmlar, Sağlık, Diğer) ve mesaj altındaki **seçmeli düğmeler** (sembol, haber konusu, hazır yapay zekâ soruları, alarm seviyeleri ±%5/±%10, silme) var. Telegram'ın *Menü* düğmesinde de bütün komutlar listelenir.

| Komut | Ne yapar |
|---|---|
| `/durum` | tüm pariteler, 3 vade |
| `/detay BTC` | bir paritenin ayrıntısı: stop, kaldıraç, risk |
| `/son` | son sinyaller |
| `/analiz SP500` | geçmiş: dönem/yıl getirileri, düşüş, oynaklık, kural vs al-tut, 1 aylık istatistiksel aralık (yön tahmini değil) |
| `/haber`, `/haber bitcoin` | Google Haberler: global, Türkiye, kripto, forex veya serbest konu |
| `/siyaset` | ABD siyasetçi hisse işlemi haberleri (ücretsiz ham veri kalmadı; bildirimler 30–45 gün gecikmeli) |
| `/yz soru`, `/piyasa` | Claude yapay zekâ: bot verisi + haberlerle yanıt, gerekirse web'de arar. **Düz yazmak da olur:** başında `/` olmayan her mesaj yapay zekâya sorulur (anahtar/token gibi görünen mesajlar gönderilmez) |
| `/uzman EURUSD` | **uzman analizi** (profesyonel top-down): günlük/4s/1s trend ve yapı (HH/HL), destek-direnç bölgeleri, dünün yüksek/düşük, pivot, Fibonacci, mum formasyonu, RSI uyumsuzluğu, ekonomik takvim (ForexFactory), seans; uyum puanı ve senaryo (giriş, ATR'li yapı stopu, iki hedef, R:R, geçersizlik). Testte forexte avantaj yok (`uzman_test.py`) |
| `/uzman tara`, `/uzmankarne` | tüm forex çiftleri + büyük coinlerde senaryo taraması; takip edilen senaryoların canlı karnesi (bot saatte bir kontrol eder, yeni senaryo ve sonuç bildirir; `/uzmanbildirim` ile kapatılır) |
| 🏦 Kurumsal veri (uzman analizinde) | **COT raporu** (ABD CFTC, haftalık): euro, sterlin, yen, AUD, CAD, CHF, NZD, dolar endeksi, S&P 500, Nasdaq, altın, gümüş, petrol, CME Bitcoin/Ether'de fonların net pozisyonu, haftalık değişimi ve 1 yıllık aralıktaki yeri; kriptoda **Binance vadeli** hesap long/short oranı, büyük hesaplar, açık pozisyon değişimi (`kurumsal.py`) |
| `/arastir dax` (🔬 Araştırma) | **piyasa araştırması**: DAX 40, BIST 50, ABD büyükleri, 15 forex çifti veya Binance'in 40 büyük coininin hepsini uzman analizinden geçirir; uyum, göreceli güç (endeks/BTC karşısında), ADX ve R:R ile puanlar, en iyi 🟢 LONG ve 🟣 SHORT adaylarını giriş-stop-hedefle verir (stop ≥%15 olan aşırı oynaklar elenir) |
| `/plan ETH 5000 20 100 50` | **işlem planı**: pozisyon $, kaldıraç, hedef kâr $, en fazla zarar $ → giriş, kâr al, stop, likidasyon (komisyon dahil), grafik resmi, destek/direnç, son ~40 günde aynı planın kaç kez önce kâra / önce stopa ulaştığı. Düğmelerle yön, kaldıraç, hedef, pozisyon değişir |
| `/firsat` | Binance'te günün en çok yükselen / en zayıf coinleri; dokununca işlem planı |
| `/sinyal` | net tablo: her sembol için 🟢 AL/TUT veya ⚪ BEKLE (ana sinyal = uzun vade) |
| `/karne` | canlı sinyal karnesi (botun gönderdiği sinyallerin sonucu) + geçmiş karne düğmesi |
| `/rapor` | haftalık rapor: 7 günlük değişim, haftanın sinyalleri, karne, kasa (pazar otomatik) |
| `/yzkur` | ücretsiz yapay zekâ (Gemini) kurulumu |
| `/kaldirac`, `/kaldirac BTC 20` | kaldıraç testi özeti; 2x–50x hesaplayıcı: likidasyon fiyatı, kaç % ters harekette hesap sıfırlanır, son 1 yılda bu kaç gün oldu |
| `/tara` | 21 sembolde (coinler, endeksler, emtia) uzun vade trend taraması |
| `/nakit 10000 USD` | kendi başlangıç sermayen |
| `/al BTC 0.01 60000 [2x]`, `/sat ...` | kendi yaptığın işlemi kaydet (fiyat yazmazsan anlık fiyat). Bot işlem **açmaz** |
| `/kasa`, `/islemler`, `/islemsil NO` | pozisyonlar, açık/gerçekleşen kâr-zarar, botun sinyaliyle uyum |
| `/alarm BTC 65000`, `/alarmlar`, `/alarmsil NO` | fiyat alarmı (2 dakikada bir kontrol) |
| `/yedek` | işlemler, alarmlar ve durum dosya olarak Telegram'a gelir (pazar günleri otomatik). Geri yüklemek için dosyayı açıklamaya `/geriyukle` yazıp bota gönder |
| `/binance` | Binance pozisyonların **salt okunur**: K/Z, likidasyon, kuralın stopu. Bağlamak için `/anahtar binance` (sadece *Enable Reading* izinli anahtar; bot emir vermez). `/binance sil` bağlantıyı kaldırır |
| `/saglik` | çalışma süresi, son kontrol, veri kaynakları, hatalar, Telegram, disk, pil (Termux:API varsa) |
| `/vade`, `/kapat kisa`, `/ac kisa` | vade bildirimlerini aç/kapat |
| `/iddaadosya` | aynı tabletteki iddaa botunun dosyalarını zip olarak Telegram'a yollar (yalnızca okur; token/anahtarlar gizlenir) |
| `/aksam`, `/aksamozet ac\|kapat` | 🌙 akşam özeti (her gün 21:00): bugün gelen sinyaller, açık işlemlerin kâr/zararı ve stop durumu, sanal portföy. Yalnızca sana gelir |
| `/akillimod ac\|kapat` | 🧠 akıllı mod (varsayılan açık): kuralın o coin/paritede geçmişte zarar ettirdiği sinyaller yine gelir ama sessiz (telefon çalmaz) ve başında 🔕 yazar |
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

### 3. Telegram botu (sihirbaz, en kolay yol)
1. Telegram'da **@BotFather** → `/newbot` → isim verin → **token**'ı kopyalayın.
   **Herkes kendi botunu oluşturmalı.** Aynı token iki cihazda çalışırsa komutlar karışır (iddaa botununkini de kullanmayın).
2. Sihirbazı çalıştırın; token'ı sorar, sizden bota `/start` yazmanızı ister, chat ID'yi kendisi bulur, `~/.forexbot.env`'e yazar ve deneme mesajı yollar:
```bash
cd ~/forex-bot && python kurulum.py
```

<details><summary>Elle kurulum (sihirbaz çalışmazsa)</summary>

```bash
echo 'export TELEGRAM_TOKEN="TOKEN"' > ~/.forexbot.env && chmod 600 ~/.forexbot.env
cd ~/forex-bot && . ~/.forexbot.env && python signal_bot.py --chat-id-bul
echo 'export TELEGRAM_CHAT_ID="NUMARA"' >> ~/.forexbot.env
```
</details>

### Arkadaşın senin botunu kullansın (misafir, kurulum yok)
Arkadaşın Telegram'da botunu bulup `/start` yazar → sana **✅ Onayla / ❌ Reddet** sorulur. Onaylarsan sinyalleri, fırsatları, analizleri, grafikleri ve haberleri görür; yeni sinyaller ve sabah özeti ona da gelir. **Kasanı, işlemlerini, Binance'ini, anahtarlarını ve ayarları göremez**, ücretli yapay zekâyı kullanamaz. Liste ve çıkarma: ☰ Menü → 👥 Misafirler (`/misafirler`). Botun adresi de orada yazar.

### Botu başka birine vermek (kendi kopyası)
Bot yalnızca `TELEGRAM_CHAT_ID`'deki kişiye cevap verir; başkası sizin botunuza yazarsa **cevap gelmez** (güvenlik: kasa, Binance, işlemler kişiseldir). O kişi kendi telefonuna/tabletine kurmalı:
1. Termux kur → yukarıdaki 1. ve 2. adım (paketler + `git clone`).
2. Kendi botunu @BotFather'dan oluştur → `python kurulum.py`.
3. `./baslat.sh`. Yapay zekâ için Telegram'da `/anahtar` (Gemini ücretsiz).

### Yapay zekâ (isteğe bağlı)
**En kolay yol:** Telegram'da `/anahtar` (☰ Menü → 🔑 YZ anahtarı) → Grok / Gemini / Claude seç → anahtarı yapıştır. Bot anahtarı `~/.forexbot.env` dosyasına yazar, mesajını siler, dener ve seçer. Terminal gerekmez.

Anahtar yoksa bot **kural tabanlı otomatik yorum** yazar (ücretsiz). Daha iyi yorum için:
- **Ücretsiz:** Google Gemini. aistudio.google.com/apikey → Create API key (kart istemez). Tablette:
  `echo 'export GEMINI_API_KEY="ANAHTAR"' >> ~/.forexbot.env`. Ücretsiz katmanda web araması yok, gönderilen metin Google'ın ürün geliştirmesinde kullanılabilir.
- **Ücretli:** Grok (xAI, web + X/Twitter araması): console.x.ai → API key, `echo 'export XAI_API_KEY="ANAHTAR"' >> ~/.forexbot.env`. Varsayılan model `grok-4.7` (`GROK_MODEL` ile değişir).
- **Ücretli:** Claude (aşağıda), web araması yapar.
- Birden fazla anahtar varsa Telegram'dan `/yzsec` ile seçilir; seçim yoksa sıra Claude → Grok → Gemini.

#### Claude (ücretli)
console.anthropic.com → API Keys'ten anahtar alın, tablette kaydedin (ANAHTAR yerine):
```bash
echo 'export ANTHROPIC_API_KEY="ANAHTAR"' >> ~/.forexbot.env
```
Her `/yz` ve `/piyasa` sorusu ücretlidir (model + web araması). Günlük özete yapay zekâ yorumu eklemek için `echo 'export YZ_GUNLUK=1' >> ~/.forexbot.env`. Model `YZ_MODEL` ile değiştirilebilir (varsayılan `claude-opus-5-5`).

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
- `kaynaklar.py`: Binance/OKX mumları, fonlama oranı, Google Haberler RSS
- `gecmis.py`: geçmiş analiz (`/analiz`)
- `yz.py`: Claude API bağlantısı (ham HTTP, ek paket yok)
- `evren.py`: geniş tarama listeleri (BIST, ABD, DAX, forex) ve Binance coin listesi
- `uzman.py`: uzman analizi (yapı, seviyeler, pivot, Fibonacci, mum, takvim, senaryo)
- `islem_plani.py`: işlem planı hesapları, geçmiş isabet, grafik (quickchart.io)
- `kasa.py`: kendi işlem kayıtların ve kâr/zarar (`islemler.json`, repoya girmez)
- `gostergeler.py`: SMA, EMA, RSI, MACD, ATR, ADX
- `kripto_test.py`, `forex_test.py`, `vade_test.py`, `kaldirac_test.py`, `backtest.py`: geçmiş testler (Mac'te; pandas/yfinance gerekir)
- `baslat.sh`, `durdur.sh`: Termux başlat/durdur

## BIST listesi
`evren.BIST_TUM` Borsa İstanbul'da işlem gören tüm hisseleri tutar (2026-12, İş Yatırım listesi, Yahoo'da `.IS` ile doğrulandı). Yeni halka arzlar ve kod değişiklikleri (ör. KOZAL → TRALT) için listeyi elle güncelleyin; 210 günden az verisi olan hisseler taramada otomatik atlanır. Günlük işlem hacmi düşük (💧) hisse ve coinler taramada görünür ama fırsat listesine alınmaz.
