"""
Kripto + Forex sinyal botu (Telegram). İşlem AÇMAZ; kararı ve emri siz verirsiniz.
Ek kütüphane gerektirmez (saf Python 3.9+), Termux'ta doğrudan çalışır.

Her parite için üç vade (strateji.py; testler: vade_test.py, forex_test.py, kaldirac_test.py):
  Kripto  kısa: 4s SMA200 + %7 stop   | orta: 1g SMA50 + %10 stop | uzun: 1g SMA200 + %15 stop
          (veri: Binance → OKX → Yahoo; vadeli fonlama oranı Binance/OKX)
  Endeks  BIST100, DAX, S&P500, Nasdaq100, Dow, altın: kriptoyla aynı kurallar (risk göstergesi)
  Forex   kısa: 1s | orta: 4s | uzun: 1g — SMA20/50 + ADX + SMA200 + MACD (kanıtlanmış avantajı YOK)
Her sinyalde: oynaklığa göre kaldıraç önerisi (oto x), %1 risk pozisyon büyüklüğü, stop.
Ek: /analiz (geçmiş), /haber (Google Haberler), /siyaset (ABD siyasetçi işlem haberleri),
    /yz (Claude yapay zekâ; ANTHROPIC_API_KEY gerekir, web araması yapabilir).

Telegram komutları: /durum /detay BTC /analiz BTC /haber /siyaset /yz soru /piyasa /son
                    /kaldirac /vade /ac kisa /kapat kisa /guncelle /yardim
Her gün saat 09:00'da durum özeti gönderir.

Ortam değişkenleri (Termux'ta ~/.forexbot.env dosyasında):
  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID
  ANTHROPIC_API_KEY (isteğe bağlı, /yz için), YZ_GUNLUK=1 (günlük özete yapay zekâ yorumu ekler)

Kullanım:
  python signal_bot.py                 # sürekli çalış
  python signal_bot.py --once          # bir kez kontrol et, çık
  python signal_bot.py --durum         # anlık durum tablosu
  python signal_bot.py --detay BTC     # bir paritenin üç vadesi
  python signal_bot.py --analiz SP500  # geçmiş analiz
  python signal_bot.py --haber global  # haber başlıkları
  python signal_bot.py --chat-id-bul   # Telegram chat ID'nizi gösterir
  python signal_bot.py --test-bildirim # Telegram'a deneme mesajı
  python signal_bot.py --surum         # sürümü yazar (güncelleme kontrolünde kullanılır)
"""
from __future__ import annotations

import argparse
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # strateji.py / gostergeler.py her durumda bulunsun
import gecmis  # noqa: E402
import kaynaklar  # noqa: E402
import strateji  # noqa: E402
import yz  # noqa: E402

SURUM = "4.0"
KLASOR = Path(__file__).resolve().parent
DURUM_DOSYASI = KLASOR / "signal_state.json"
LOG_DOSYASI = KLASOR / "signals.log"

VARSAYILAN_KRIPTO = "BTC,ETH,SOL"
VARSAYILAN_FOREX = "EURUSD,GBPUSD,USDJPY"
VARSAYILAN_ENDEKS = "BIST100,DAX,SP500,NASDAQ,ALTIN"
KONTROL_SN = 15 * 60          # 15 dakikada bir veri kontrolü
OZET_SAATI = 9                # her gün 09:00 özet
RISK = 0.01                   # işlem başı risk: hesabın %1'i
RISK_TXT = f"%{RISK * 100:g}"
HATA_UYARI = 3                # bir parite art arda bu kadar hata verirse Telegram'a uyarı
FOREX_AYAR = strateji.FOREX_VARYANTLAR["D_adx_trend_macd"]
VADELER = ("kisa", "orta", "uzun")
ETIKET = {"1h": "1s", "4h": "4s", "1d": "1g"}

# Test sonuçları (vade_test.py, forex_test.py) — mesajlarda dürüstçe gösterilir
VADE_NOTU = {
    ("kripto", "kisa"): "⚠️ Test: zayıf. BTC'de 3 dilimde de zararda, ETH'de kârlı (yalnız 2 yıl veri).",
    ("kripto", "orta"): "Test: 9 dönemin 9'unda kârlı, ama düşüş %26–72'ye kadar.",
    ("kripto", "uzun"): "Test: 9 dönemin 9'unda kârlı, düşüş %18–58. Ana sinyal.",
    ("endeks", "kisa"): "⚠️ Test: karışık; 4 saatlikte endeksler çoğunlukla al-tuttan geride.",
    ("endeks", "orta"): "Test: endekslerde al-tuttan AZ kazandırdı, sadece düşüşleri azalttı. Risk göstergesi.",
    ("endeks", "uzun"): "Test: endekslerde al-tuttan AZ kazandırdı (S&P500 +%90 / al-tut +%192), düşüşü %34→%21 azalttı.",
    ("forex", "kisa"): "⚠️ Forex: bilgi amaçlı, testlerde kanıtlanmış avantajı yok.",
    ("forex", "orta"): "⚠️ Forex: bilgi amaçlı, testlerde kanıtlanmış avantajı yok.",
    ("forex", "uzun"): "⚠️ Forex: bilgi amaçlı, testlerde kanıtlanmış avantajı yok.",
}

# Ad → Yahoo sembolü
ENDEKSLER = {
    "BIST100": "XU100.IS", "BIST30": "XU030.IS", "DAX": "^GDAXI", "SP500": "^GSPC", "NASDAQ": "^NDX",
    "DOW": "^DJI", "FTSE": "^FTSE", "NIKKEI": "^N225", "ALTIN": "GC=F", "GUMUS": "SI=F", "PETROL": "BZ=F",
}

KRIPTOLAR = {"BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "AVAX", "LTC", "DOT", "LINK", "TRX"}

try:  # Mac'teki python.org kurulumunda sertifika eksik olabiliyor
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()


# ================================================================ veri

def ticker(pair: str) -> str:
    p = pair.upper().replace("/", "").replace("&", "")
    if p in ENDEKSLER:
        return ENDEKSLER[p]
    if "-" in p or p.startswith("^") or "." in p or p.endswith("=F"):
        return p
    if p in KRIPTOLAR:
        return f"{p}-USD"
    for k in KRIPTOLAR:
        if p.startswith(k) and p[len(k):] in ("USD", "USDT"):
            return f"{k}-USD"
    return f"{p}=X"


def kripto_mu(pair: str) -> bool:
    return ticker(pair).endswith("-USD")


def endeks_mi(pair: str) -> bool:
    t = ticker(pair)
    return not t.endswith("-USD") and not t.endswith("=X")


def tur(pair: str) -> str:
    return "kripto" if kripto_mu(pair) else ("endeks" if endeks_mi(pair) else "forex")


def coin_adi(pair: str) -> str:
    return ticker(pair).split("-")[0]


def http_json(url: str, data: bytes | None = None, timeout: int = 20) -> dict:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return json.load(r)


def yahoo(pair: str, interval: str, rng: str) -> list[dict]:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker(pair))}"
           f"?interval={interval}&range={rng}")
    r = http_json(url)["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    return [
        {"t": datetime.fromtimestamp(t, timezone.utc), "o": o, "h": h, "l": l, "c": c}
        for t, o, h, l, c in zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"])
        if None not in (o, h, l, c)
    ]


def dort_saatlik(saatlik: list[dict]) -> list[dict]:
    """1 saatlik -> 4 saatlik (UTC 00/04/08/...)."""
    gruplar: dict[datetime, dict] = {}
    for m in saatlik:
        k = m["t"].replace(hour=m["t"].hour - m["t"].hour % 4, minute=0, second=0, microsecond=0)
        if k not in gruplar:
            gruplar[k] = dict(m, t=k)
        else:
            g = gruplar[k]
            g["h"], g["l"], g["c"] = max(g["h"], m["h"]), min(g["l"], m["l"]), m["c"]
    return [gruplar[k] for k in sorted(gruplar)]


SURE = {"1h": timedelta(hours=1), "4h": timedelta(hours=4), "1d": timedelta(days=1)}


def kapanmis(mumlar: list[dict], interval: str) -> list[dict]:
    """Yalnızca kapanmış mumlar: başlangıcı + süresi henüz gelmemiş son mum atılır.
    (Haftasonu Cuma mumu kapanmıştır, atılmaz; böylece bir gün geride kalınmaz.)"""
    simdi = datetime.now(timezone.utc)
    return [m for m in mumlar if m["t"] + SURE[interval] <= simdi]


def mumlar_al(pair: str) -> tuple[dict[str, list[dict]], str]:
    """Her zaman dilimi için yalnızca KAPANMIŞ mumlar (son mum atılır) ve veri kaynağı."""
    if kripto_mu(pair):
        try:  # borsa verisi: Binance, olmazsa OKX
            d4, kaynak = kaynaklar.kripto_mumlar(coin_adi(pair), "4h")
            d1, _ = kaynaklar.kripto_mumlar(coin_adi(pair), "1d")
            out = {"4h": kapanmis(d4, "4h"), "1d": kapanmis(d1, "1d")}
        except Exception:
            saatlik, gunluk, kaynak = yahoo(pair, "1h", "180d"), yahoo(pair, "1d", "2y"), "Yahoo"
            out = {"4h": kapanmis(dort_saatlik(saatlik), "4h"), "1d": kapanmis(gunluk, "1d")}
    else:
        saatlik = yahoo(pair, "1h", "180d" if not endeks_mi(pair) else "730d")
        gunluk = yahoo(pair, "1d", "2y")
        out = {"1h": kapanmis(saatlik, "1h"), "4h": kapanmis(dort_saatlik(saatlik), "4h"), "1d": kapanmis(gunluk, "1d")}
        kaynak = "Yahoo"
    for k, v in out.items():
        if len(v) < 205:
            raise RuntimeError(f"{k} için yeterli veri yok ({len(v)} mum)")
    return out, kaynak


# ================================================================ analiz

def vade_analiz(pair: str, vade: str, mumlar: list[dict], interval: str) -> dict:
    if tur(pair) in ("kripto", "endeks"):
        ayar = strateji.KRIPTO_VADELER[vade]
        poz, d = strateji.kripto_pozisyonlar(mumlar, stop=ayar["stop"], sma_n=ayar["sma_n"])
        d["stop_yuzde"], d["sma_n"] = ayar["stop"], ayar["sma_n"]
        durum = {1: "LONG", 0: "NAKİT"}[poz[-1]]
        if kripto_mu(pair):
            oto_ayar, bar_yil = strateji.OTO_KALDIRAC["kripto"], strateji.BAR_YIL_KRIPTO[interval]
        else:
            oto_ayar, bar_yil = strateji.OTO_KALDIRAC["endeks"], strateji.BAR_YIL_ENDEKS[interval]
    else:
        poz, d = strateji.forex_pozisyonlar(mumlar, **FOREX_AYAR)
        durum = {1: "LONG", -1: "SHORT", 0: "NAKİT"}[poz[-1]]
        oto_ayar, bar_yil = strateji.OTO_KALDIRAC["forex"], strateji.BAR_YIL_FOREX[interval]
        if durum != "NAKİT" and d.get("atr"):  # öneri stop: 2×ATR
            yon = 1 if durum == "LONG" else -1
            d["stop"] = mumlar[-1]["c"] - yon * 2 * d["atr"]
            d["hedef"] = mumlar[-1]["c"] + yon * 3 * d["atr"]
    kapanis = [m["c"] for m in mumlar]
    return {
        "pair": pair, "vade": vade, "etiket": ETIKET[interval], "durum": durum,
        "fiyat": kapanis[-1], "zaman": mumlar[-1]["t"].strftime("%Y-%m-%d %H:%M UTC"),
        "oto": strateji.oto_kaldirac(kapanis, bar_yil, **oto_ayar),
        "oynaklik": strateji.oynaklik(kapanis, bar_yil), "oto_tavan": oto_ayar["tavan"],
        "oto_hedef": oto_ayar["hedef"], **d,
    }


def analiz(pair: str) -> dict:
    tum, kaynak = mumlar_al(pair)
    fonlama = kaynaklar.fonlama_orani(coin_adi(pair)) if kripto_mu(pair) else None
    vadeler = {}
    for v in VADELER:
        interval = (strateji.FOREX_VADELER[v] if tur(pair) == "forex" else strateji.KRIPTO_VADELER[v]["interval"])
        vadeler[v] = vade_analiz(pair, v, tum[interval], interval)
        vadeler[v]["kaynak"], vadeler[v]["fonlama"] = kaynak, fonlama
    en_yeni = max(tum.values(), key=lambda x: x[-1]["t"])
    return {"pair": pair, "fiyat": en_yeni[-1]["c"], "vadeler": vadeler, "kaynak": kaynak}


def fy(pair: str, f: float | None) -> str:
    if f is None:
        return "-"
    if tur(pair) != "forex":
        return f"{f:,.2f}" if f >= 1 else f"{f:.5f}"
    return f"{f:.3f}" if "JPY" in pair.upper() else f"{f:.5f}"


def yuzde(x: float) -> str:
    if abs(x) < 0.1:
        return f"%{x * 100:.1f}" if abs(x) >= 0.01 else f"%{x * 100:.2f}"
    return f"%{x * 100:.0f}"


IKON = {"LONG": "🟢", "SHORT": "🔴", "NAKİT": "⚪"}
EYLEM = {"LONG": "AL (LONG)", "SHORT": "SAT (SHORT)", "NAKİT": "ÇIK / NAKİTTE BEKLE"}


def kaldirac_satirlari(a: dict) -> list[str]:
    """Pozisyon varken: oto kaldıraç, %1 risk büyüklüğü, 2x/3x riski."""
    p, f, stop = a["pair"], a["fiyat"], a.get("stop")
    yon = -1 if a["durum"] == "SHORT" else 1
    sat = []
    oto, oyn = a["oto"], a.get("oynaklik")
    oyn_txt = f"oynaklık yıllık {yuzde(oyn)}, " if oyn else ""
    if oto < 1:
        sat.append(f"🎯 Bot kaldıraç önerisi: {oto:.1f}x → kaldıraç YOK, sermayenin {yuzde(oto)} kadarıyla spot"
                   f" ({oyn_txt}hedef {yuzde(a['oto_hedef'])})")
    else:
        sat.append(f"🎯 Bot kaldıraç önerisi: {oto:.1f}x ({oyn_txt}hedef {yuzde(a['oto_hedef'])},"
                   f" tavan {a['oto_tavan']:g}x)")
    if not stop:
        return sat
    mesafe = abs(f - stop) / f
    buyukluk = min(strateji.risk_pozisyonu(f, stop, RISK), oto)
    sat.append(f"💼 Temkinli (stopta en fazla hesabın {RISK_TXT}'i gider): pozisyon = sermaye × {buyukluk:.2f}"
               f" | stop {yuzde(mesafe)} uzakta")
    if oto > 1:
        lk = strateji.likidasyon_fiyati(f, oto, yon)
        sat.append(f"   {oto:.1f}x'te stopta hesap −{yuzde(min(mesafe * oto, 1))}, likidasyon ≈ {fy(p, lk)}")
    if a.get("fonlama"):
        oran, kaynak = a["fonlama"]
        satir = (f"💸 Vadeli fonlama ({kaynak}): %{oran * 100:.4f} / 8 saat ≈ yıllık %{oran * 3 * 365 * 100:.1f}"
                 f" — {'long kaldıraç öder' if oran > 0 else 'short kaldıraç öder'}")
        sat.append(satir)
    if tur(p) == "endeks":
        sat.append("   Endekste oto x testte 1x'ten iyi değildi; 2x+ Nasdaq'ta getiriyi artırdı, DAX'ta zarar ettirdi.")
    if tur(p) in ("kripto", "endeks"):
        tablo = strateji.kaldirac_tablosu(f, stop, (2, 3), yon)
        parca = []
        for t in tablo:
            lk = "stoptan ÖNCE likide!" if t["stop_once_likide"] else f"likidasyon {fy(p, t['likidasyon'])}"
            parca.append(f"{t['kaldirac']}x → stopta −{yuzde(t['stopta_kayip'])}, {lk}")
        sat.append("⚡ " + " | ".join(parca))
    return sat


def sinyal_mesaji(a: dict, test: bool = False) -> str:
    p = a["pair"]
    satirlar = [f"{'[TEST] ' if test else ''}{IKON[a['durum']]} {p} • {strateji.VADE_AD[a['vade']]}"
                f" ({a['etiket']}): {EYLEM[a['durum']]}",
                f"Fiyat: {fy(p, a['fiyat'])}"]
    if a.get("neden"):
        satirlar.append(f"Neden: {a['neden']}")
    if tur(p) in ("kripto", "endeks"):
        if a["durum"] == "LONG" and a.get("stop"):
            satirlar.append(f"İz süren stop: {fy(p, a['stop'])} (zirve {fy(p, a['zirve'])} −{yuzde(a['stop_yuzde'])})")
        elif a.get("bekle_zirve"):
            satirlar.append(f"Yeniden giriş: fiyat {fy(p, a['bekle_zirve'])} üstüne çıkarsa")
        satirlar.append(f"SMA{a['sma_n']}: {fy(p, a['sma200'])} | RSI {a['rsi']:.0f} | ADX {a['adx']:.0f}")
    else:
        if a["durum"] != "NAKİT" and a.get("stop"):
            satirlar.append(f"Öneri stop (2×ATR): {fy(p, a['stop'])} | hedef (3×ATR): {fy(p, a['hedef'])}")
        satirlar.append(f"Güç puanı: {a['puan']}/4 | ADX {a['adx']:.0f} | RSI {a['rsi']:.0f}")
    if a["durum"] != "NAKİT":
        satirlar += kaldirac_satirlari(a)
    satirlar.append(VADE_NOTU[(tur(p), a["vade"])])
    satirlar.append(f"Mum: {a['zaman']}" + (f" • Veri: {a['kaynak']}" if a.get("kaynak") else ""))
    return "\n".join(satirlar)


def durum_tablosu(sonuclar: list[dict]) -> str:
    sat = [f"📊 Durum — {datetime.now():%d.%m.%Y %H:%M}", "Kısa / Orta / Uzun vade:"]
    son_tur = None
    for a in sonuclar:
        t = tur(a["pair"])
        if t != son_tur:
            sat.append({"kripto": "— Kripto —", "endeks": "— Borsa / emtia —", "forex": "— Forex —"}[t])
            son_tur = t
        if "hata" in a:
            sat.append(f"❗ {a['pair']}: {a['hata']}")
            continue
        v = a["vadeler"]
        ikonlar = " ".join(IKON[v[x]["durum"]] for x in VADELER)
        u = v["uzun"]
        ek = ""
        if tur(a["pair"]) != "forex":
            if u["durum"] == "LONG" and u.get("stop"):
                ek = f" stop {fy(a['pair'], u['stop'])}"
            elif u.get("bekle_zirve"):
                ek = f" giriş>{fy(a['pair'], u['bekle_zirve'])}"
        oto = max((v[x]["oto"] for x in VADELER if v[x]["durum"] != "NAKİT"), default=None)
        if oto is not None:
            ek += f" {oto:.1f}x"
        sat.append(f"{ikonlar} {a['pair']:7} {fy(a['pair'], a['fiyat'])}{ek}")
    sat.append("🟢 long 🔴 short ⚪ nakit • x: bot kaldıraç önerisi")
    sat.append("Kripto uzun vade: ana sinyal • Borsa: risk göstergesi • Forex: bilgi amaçlı\nAyrıntı: /detay BTC • Geçmiş: /analiz SP500")
    return "\n".join(sat)


def detay_mesaji(a: dict) -> str:
    if "hata" in a:
        return f"❗ {a['pair']}: {a['hata']}"
    return "\n\n".join(sinyal_mesaji(a["vadeler"][v]) for v in VADELER)


# ================================================================ geçmiş analiz, haber, yapay zekâ

def analiz_mesaji(pair: str) -> str:
    pair = pair.upper().replace("/", "")
    try:
        m = kapanmis(yahoo(pair, "1d", "10y"), "1d")
    except Exception as e:
        return f"❗ {pair}: veri alınamadı ({type(e).__name__}). Örnek: /analiz BTC, /analiz SP500, /analiz EURUSD"
    if len(m) < 260:
        return f"❗ {pair}: yeterli geçmiş veri yok."
    bar_yil = {"kripto": 365, "endeks": 252, "forex": 260}[tur(pair)]
    a = gecmis.gecmis_analiz(m, bar_yil)
    f = lambda x: fy(pair, x)
    y = lambda x: f"{x * 100:+.1f}%"
    sat = [f"📈 {pair} — geçmiş analiz ({a['zaman']:%d.%m.%Y} kapanış: {f(a['fiyat'])})", "",
           "Dönem getirileri:"]
    sat.append("  " + " | ".join(f"{k} {y(v)}" for k, v in a["donem"].items()))
    sat.append("Takvim yılları:")
    sat.append("  " + " | ".join(f"{k} {y(v)}" for k, v in a["yillik"].items()))
    sat += ["",
            f"Yıllık oynaklık: %{a['oynaklik'] * 100:.0f} • 5 yılda en büyük düşüş: {y(a['maks_dusus_5y'])}",
            f"Zirveden uzaklık: {y(a['zirveden'])} • 52 hafta: {f(a['aralik_52h'][0])} – {f(a['aralik_52h'][1])}",
            f"SMA50 {f(a['sma50'])} • SMA200 {f(a['sma200'])} • RSI {a['rsi']:.0f} → "
            + ("fiyat SMA200 ÜSTÜNDE (yükseliş trendi)" if a["fiyat"] > a["sma200"] else "fiyat SMA200 ALTINDA (düşüş trendi)")]
    k = a.get("kural")
    if k:
        sat += ["", f"Uzun vade kuralı vs al-tut ({k['baslangic']:%Y}'den beri, maliyet dahil):",
                f"  Kural {y(k['kural'])} (en büyük düşüş {y(k['kural_dd'])})",
                f"  Al-tut {y(k['altut'])} (en büyük düşüş {y(k['altut_dd'])})"]
    sat += ["", "🔮 Geleceğe dair: yön tahmini YAPILMAZ. Geçmiş oynaklığa göre 1 ay sonra fiyatın",
            f"  ~%68 olasılıkla {f(a['bant_68'][0])} – {f(a['bant_68'][1])},",
            f"  ~%95 olasılıkla {f(a['bant_95'][0])} – {f(a['bant_95'][1])} aralığında olması beklenir.",
            "  Bu sadece normal dalgalanma genişliğidir; haber ve kriz anlarında aşılabilir.",
            "Geçmiş getiri geleceği garanti etmez. Yatırım tavsiyesi değildir."]
    return "\n".join(sat)


HABER_BASLIK = {"global": "🌍 Global piyasa haberleri", "turkiye": "🇹🇷 Türkiye piyasa haberleri",
                "kripto": "₿ Kripto haberleri", "forex": "💱 Forex haberleri",
                "siyaset": "🏛 ABD siyasetçi hisse işlemleri (haberler, son 14 gün)"}


def haber_mesaji(konu: str = "") -> str:
    konu = (konu or "").strip().lower().replace("ü", "u").replace("ı", "i")
    try:
        if konu:
            return kaynaklar.haber_metni(kaynaklar.konu_haberleri(konu, 8), HABER_BASLIK.get(konu, f"📰 {konu}"))
        parcalar = []
        for k in ("global", "turkiye", "kripto"):
            parcalar.append(kaynaklar.haber_metni(kaynaklar.konu_haberleri(k, 4), HABER_BASLIK[k]))
        return "\n\n".join(parcalar) + "\n\nKonu seçmek için: /haber global | turkiye | kripto | forex | siyaset | bitcoin ..."
    except Exception as e:
        return f"❗ Haberler alınamadı: {type(e).__name__}"


def siyaset_mesaji() -> str:
    metin = haber_mesaji("siyaset")
    return (metin + "\n\nNot: Kongre üyelerinin işlem bildirimleri yasal olarak 30–45 gün gecikmeli yayımlanır;"
            " ücretsiz ham veri kaynakları kapandığı için bot haber başlıklarını gösterir."
            " Ayrıntı için: /yz son kongre hisse işlemleri neler")


def yz_baglami(son_sonuc: list[dict]) -> str:
    """Yapay zekâya gönderilen bot verisi: durum tablosu + son başlıklar."""
    parca = [durum_tablosu(son_sonuc)] if son_sonuc else []
    try:
        for k in ("global", "turkiye", "kripto"):
            parca.append(kaynaklar.haber_metni(kaynaklar.konu_haberleri(k, 5), HABER_BASLIK[k]))
    except Exception:
        pass
    return "\n\n".join(parca)


PIYASA_SORUSU = ("Botun verisine ve güncel haberlere bakarak bugünkü piyasa durumunu özetle: kripto, borsalar "
                 "(BIST100, ABD, Almanya), forex ve altın. Önemli haberleri ve yaklaşan riskleri (faiz kararı, "
                 "veri açıklaması vb.) belirt. Botun sinyalleriyle haberler çelişiyorsa söyle.")


# ================================================================ bildirim

class Telegram:
    def __init__(self):
        self.token = os.environ.get("TELEGRAM_TOKEN", "").strip()
        self.chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        self.offset = 0

    @property
    def aktif(self) -> bool:
        return bool(self.token and self.chat_id)

    def _api(self, metod: str, params: dict, timeout: int = 20) -> dict:
        url = f"https://api.telegram.org/bot{self.token}/{metod}"
        return http_json(url, urllib.parse.urlencode(params).encode(), timeout=timeout)

    def gonder(self, metin: str) -> None:
        if not self.aktif:
            return
        for i in range(0, len(metin), 4000):  # Telegram sınırı 4096 karakter
            try:
                self._api("sendMessage", {"chat_id": self.chat_id, "text": metin[i:i + 4000]})
            except Exception as e:
                print(f"  Telegram gönderme hatası: {type(e).__name__}")  # URL'de token var, yazdırma

    def bekleyenleri_atla(self) -> None:
        """Açılışta eski komutları yok say (ör. /guncelle sonrası yeniden başlayınca döngüye girmesin)."""
        if not self.token:
            return
        try:
            r = self._api("getUpdates", {"offset": -1, "timeout": 0})
            if r.get("result"):
                self.offset = r["result"][-1]["update_id"] + 1
        except Exception as e:
            print(f"  Telegram okuma hatası: {type(e).__name__}")

    def komutlari_al(self, bekle: int) -> list[list[str]]:
        """Sadece TELEGRAM_CHAT_ID'den gelen komutları döndürür: [["/detay", "BTC"], ...]."""
        if not self.token:
            time.sleep(bekle)
            return []
        try:
            r = self._api("getUpdates", {"offset": self.offset, "timeout": bekle}, timeout=bekle + 15)
        except Exception as e:
            print(f"  Telegram okuma hatası: {type(e).__name__}")
            time.sleep(min(bekle, 30))
            return []
        komutlar = []
        for u in r.get("result", []):
            self.offset = u["update_id"] + 1
            msg = u.get("message") or {}
            metin = msg.get("text", "")
            if str(msg.get("chat", {}).get("id")) == self.chat_id and metin.startswith("/"):
                parca = metin.split(maxsplit=1)
                komutlar.append([parca[0].split("@")[0].lower()] + parca[1:])
        return komutlar

    def chat_id_bul(self) -> None:
        if not self.token:
            print("Önce TELEGRAM_TOKEN ayarlayın.")
            return
        r = self._api("getUpdates", {})
        idler = {(str(u["message"]["chat"]["id"]), u["message"]["chat"].get("first_name", ""))
                 for u in r.get("result", []) if "message" in u}
        if not idler:
            print("Mesaj bulunamadı. Telegram'da botunuza /start yazıp tekrar deneyin.")
        for cid, ad in idler:
            print(f"Chat ID: {cid}   ({ad})")


def mac_bildirimi(baslik: str, mesaj: str) -> None:
    if sys.platform != "darwin":
        return
    q = lambda t: json.dumps(t, ensure_ascii=False)
    subprocess.run(["osascript", "-e", f'display notification {q(mesaj)} with title {q(baslik)} sound name "Glass"'],
                   check=False)


# ================================================================ durum dosyası

def durum_oku() -> dict:
    try:
        return json.loads(DURUM_DOSYASI.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def durum_yaz(durum: dict) -> None:
    gecici = DURUM_DOSYASI.with_suffix(".tmp")  # yarım yazılmış dosya kalmasın
    gecici.write_text(json.dumps(durum, indent=2))
    os.replace(gecici, DURUM_DOSYASI)


def sessiz_vadeler() -> set[str]:
    return set(durum_oku().get("_sessiz", []))


# ================================================================ ana döngü

def hepsini_analiz_et(pairs: list[str]) -> list[dict]:
    out = []
    for p in pairs:
        try:
            out.append(analiz(p))
        except Exception as e:
            out.append({"pair": p, "hata": f"{type(e).__name__}: {str(e)[:80]}"})
    return out


HATA_SAYACI: dict[str, int] = {}


def kontrol(pairs: list[str], tg: Telegram) -> list[dict]:
    durum = durum_oku()
    sessiz = set(durum.get("_sessiz", []))
    sonuclar = hepsini_analiz_et(pairs)
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Kontrol")
    for s in sonuclar:
        if "hata" in s:
            print(f"  {s['pair']}: HATA — {s['hata']}")
            HATA_SAYACI[s["pair"]] = HATA_SAYACI.get(s["pair"], 0) + 1
            if HATA_SAYACI[s["pair"]] == HATA_UYARI:
                tg.gonder(f"❗ {s['pair']}: art arda {HATA_UYARI} kontrolde veri alınamadı.\n{s['hata']}\n"
                          "Bot çalışıyor, sorun düzelince otomatik devam eder.")
            continue
        if HATA_SAYACI.pop(s["pair"], 0) >= HATA_UYARI:
            tg.gonder(f"✅ {s['pair']}: veri yeniden alınıyor.")
        for vade, a in s["vadeler"].items():
            anahtar = f"{a['pair']}_{vade}"
            eski = durum.get(anahtar)
            yeni = eski and eski["durum"] != a["durum"] and eski["zaman"] != a["zaman"]
            print(f"  {a['pair']:7} {vade:4} {a['durum']:5} {fy(a['pair'], a['fiyat'])}{'  ← YENİ SİNYAL' if yeni else ''}")
            # İlk görüşte bildirim yok (sadece kayıt); sonra yalnızca durum değişince bildir.
            if yeni:
                metin = sinyal_mesaji(a)
                if vade not in sessiz:
                    tg.gonder(metin)
                    mac_bildirimi(metin.split("\n")[0], metin.split("\n")[1])
                with LOG_DOSYASI.open("a") as f:
                    f.write(f"{datetime.now():%Y-%m-%d %H:%M}\t{a['pair']}\t{a['durum']}\t{a['fiyat']}"
                            f"\t{a.get('neden', '')}\t{vade}\n")
            durum[anahtar] = {"durum": a["durum"], "zaman": a["zaman"]}
    durum_yaz(durum)
    return sonuclar


def son_sinyaller(n: int = 10) -> str:
    try:
        satirlar = LOG_DOSYASI.read_text().strip().splitlines()[-n:]
    except FileNotFoundError:
        satirlar = []
    if not satirlar:
        return "Henüz sinyal yok."
    out = ["🕘 Son sinyaller:"]
    for s in satirlar:
        parca = s.split("\t")
        if len(parca) >= 3:
            vade = strateji.VADE_AD.get(parca[5], "") if len(parca) >= 6 else "Uzun/orta vade (eski)"
            out.append(f"{parca[0]}  {IKON.get(parca[2], '•')} {parca[1]} {parca[2]} — {vade}")
    return "\n".join(out)


def vade_mesaji() -> str:
    sessiz = sessiz_vadeler()
    sat = ["⏱ Vadeler (bildirim durumu):"]
    for v in VADELER:
        k = strateji.KRIPTO_VADELER[v]
        sat.append(f"{'🔕' if v in sessiz else '🔔'} {strateji.VADE_AD[v]} ({v}): kripto {ETIKET[k['interval']]}"
                   f" SMA{k['sma_n']} + %{k['stop'] * 100:.0f} stop, forex {ETIKET[strateji.FOREX_VADELER[v]]}")
    sat.append("\nKapatmak: /kapat kisa   Açmak: /ac kisa")
    return "\n".join(sat)


def bildirim_ayarla(vade: str, ac: bool) -> str:
    vade = vade.lower().replace("ı", "i")
    if vade not in VADELER:
        return "Kullanım: /kapat kisa  (kisa, orta veya uzun)"
    durum = durum_oku()
    sessiz = set(durum.get("_sessiz", []))
    (sessiz.discard if ac else sessiz.add)(vade)
    durum["_sessiz"] = sorted(sessiz)
    durum_yaz(durum)
    return vade_mesaji()


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=KLASOR, capture_output=True, text=True, timeout=120)


def guncelle(tg: Telegram) -> None:
    """git pull; yeni kod çalışıyorsa botu yeniden başlatır, çalışmıyorsa eski sürüme döner."""
    tg.gonder("🔄 Güncelleme kontrol ediliyor...")
    try:
        eski = git("rev-parse", "HEAD").stdout.strip()
        r = git("pull", "--ff-only")
        if r.returncode != 0:
            tg.gonder(f"❌ git pull başarısız:\n{(r.stderr or r.stdout)[-500:]}")
            return
        yeni = git("rev-parse", "HEAD").stdout.strip()
        if yeni == eski:
            tg.gonder(f"✅ Zaten güncel (v{SURUM}).")
            return
        test = subprocess.run([sys.executable, str(KLASOR / "signal_bot.py"), "--surum"],
                              cwd=KLASOR, capture_output=True, text=True, timeout=60)
        if test.returncode != 0:
            git("reset", "--hard", eski)
            tg.gonder(f"❌ Yeni sürüm açılmadı, eski sürüme dönüldü.\n{test.stderr[-500:]}")
            return
        degisiklik = git("log", "--oneline", f"{eski}..{yeni}").stdout.strip()[:1500]
        tg.gonder(f"✅ Güncellendi: {test.stdout.strip()}\n{degisiklik}\n\nBot yeniden başlıyor...")
    except Exception as e:
        tg.gonder(f"❌ Güncelleme hatası: {type(e).__name__}: {str(e)[:200]}")
        return
    os.execv(sys.executable, [sys.executable, "-u", str(KLASOR / "signal_bot.py"), *sys.argv[1:]])


KALDIRAC_BILGI = (
    "⚡ Kaldıraç testi (kaldirac_test.py, geçmiş veri, maliyet dahil)\n\n"
    "Kripto uzun vade, BTC/ETH/SOL:\n"
    "• 1x (spot): tüm dönemlerde kârlı, maks. düşüş %18–58\n"
    "• 2x: ETH'de getiri arttı, SOL 2024–26'da azaldı; düşüş %32–86\n"
    "• 3x: SOL'de hesap sıfırlandı, BTC'de düşüş %96\n"
    "• 5x: 3 coinde de hesap sıfırlandı\n"
    "• Bot önerisi (oto): ort. 0.3–1.2x seçti, hiç likidasyon yok, düşüş\n"
    "  genelde azaldı ama getiri de bazen azaldı. Kâr artırıcı değil, risk freni.\n\n"
    "Borsa/emtia uzun vade (BIST100, DAX, S&P500, Nasdaq, altın):\n"
    "• 1x kural: hepsinde al-tuttan az kazandırdı, düşüşü azalttı\n"
    "• 2x+: Nasdaq/BIST'te getiri arttı, DAX'ta zarar; düşüş ~2 katı\n"
    "• Oto (ort. 0.6–1.0x): 1x'ten iyi değil\n\n"
    "Forex orta vade, 5 parite:\n"
    "• 1x: −%13…+%4, kanıtlanmış avantaj yok\n"
    "• 10x: çoğu paritede −%17…−%84 • 30x: −%45…−%100\n"
    "• Oto (ort. 1.1–2.2x): avantaj yok\n\n"
    "Bot kaldıraç önerisi nasıl hesaplanır: hedef oynaklık ÷ son 30 mumun\n"
    "oynaklığı. Kripto hedef %50/yıl, tavan 2x. Endeks %15, tavan 2x.\n"
    "Forex hedef %10/yıl, tavan 10x.\n"
    "İsabet oranı %20–50; %100'e yakın sistem yok. Kazanç az sayıda büyük\n"
    f"trendden gelir. Genel risk kuralı: işlem başı hesabın en fazla {RISK_TXT}'i.\n"
    "Yatırım tavsiyesi değildir."
)

YARDIM = ("🤖 Sinyal botu v" + SURUM + "\n"
          "/durum — tüm pariteler, 3 vade\n"
          "/detay BTC — bir paritenin ayrıntısı (stop, kaldıraç, risk)\n"
          "/analiz SP500 — geçmiş analiz + 1 aylık olası aralık\n"
          "/haber — global, Türkiye, kripto haberleri (/haber bitcoin)\n"
          "/siyaset — ABD siyasetçi hisse işlemleri haberleri\n"
          "/yz soru — yapay zekâya sor (web'de arar)\n"
          "/piyasa — yapay zekâ ile günün piyasa özeti\n"
          "/son — son sinyaller\n"
          "/kaldirac — kaldıraç testi ve botun x hesabı\n"
          "/vade — vadeler ve bildirim ayarı\n"
          "/kapat kisa • /ac kisa — vade bildirimini kapat/aç\n"
          "/guncelle — GitHub'dan güncelle ve yeniden başlat\n"
          "/yardim — bu mesaj\n\n"
          "Kripto uzun vade (günlük SMA200 + %15 stop) ana sinyaldir.\n"
          "Borsa/emtia risk göstergesidir, forex bilgi amaçlıdır.\n"
          "Semboller: BTC ETH SOL, BIST100 BIST30 DAX SP500 NASDAQ DOW\n"
          "FTSE NIKKEI ALTIN GUMUS PETROL, EURUSD vb. Her sinyalde bot kaldıraç önerisi (x),\n"
          "%1 risk büyüklüğü ve stop yazar.\n"
          "Bot işlem açmaz; yatırım tavsiyesi değildir.")


def komut_isle(k: list[str], pairs: list[str], tg: Telegram, son_sonuc: list[dict]) -> list[dict]:
    ad, arg = k[0], (k[1].strip() if len(k) > 1 else "")
    if ad in ("/durum", "/status"):
        son_sonuc = hepsini_analiz_et(pairs)
        tg.gonder(durum_tablosu(son_sonuc))
    elif ad == "/detay":
        pair = arg.split()[0].upper().replace("/", "") if arg else ""
        if not pair:
            tg.gonder("Kullanım: /detay BTC  (veya ETH, EURUSD ...)")
        else:
            tg.gonder(detay_mesaji(hepsini_analiz_et([pair])[0]))
    elif ad == "/analiz":
        tg.gonder(analiz_mesaji(arg) if arg else "Kullanım: /analiz BTC  (veya SP500, BIST100, EURUSD ...)")
    elif ad in ("/haber", "/haberler"):
        tg.gonder(haber_mesaji(arg))
    elif ad == "/siyaset":
        tg.gonder(siyaset_mesaji())
    elif ad in ("/yz", "/ai", "/sor"):
        if not arg:
            tg.gonder("Kullanım: /yz BIST100 için bu hafta hangi haberler önemli?")
        else:
            tg.gonder("🤖 Düşünüyorum, gerekirse web'de arıyorum (1–2 dk sürebilir)...")
            tg.gonder(yz.sor(arg, yz_baglami(son_sonuc)))
    elif ad == "/piyasa":
        tg.gonder("🤖 Piyasa özeti hazırlanıyor (1–2 dk)...")
        tg.gonder(yz.sor(PIYASA_SORUSU, yz_baglami(son_sonuc)))
    elif ad == "/son":
        tg.gonder(son_sinyaller())
    elif ad in ("/kaldirac", "/risk"):
        tg.gonder(KALDIRAC_BILGI)
    elif ad == "/vade":
        tg.gonder(vade_mesaji())
    elif ad in ("/kapat", "/ac"):
        tg.gonder(bildirim_ayarla(arg.split()[0] if arg else "", ad == "/ac"))
    elif ad == "/guncelle":
        guncelle(tg)
    else:  # /start, /yardim, /help ve bilinmeyenler
        tg.gonder(YARDIM)
    return son_sonuc


def calis(pairs: list[str], tg: Telegram) -> None:
    print(f"Sinyal botu v{SURUM} | {', '.join(pairs)} | Telegram: {'açık' if tg.aktif else 'KAPALI'}")
    tg.bekleyenleri_atla()
    son_sonuc = kontrol(pairs, tg)
    tg.gonder(f"✅ Sinyal botu v{SURUM} başladı. Yapay zekâ: {'açık' if yz.aktif() else 'kapalı'}.\n\n"
              + durum_tablosu(son_sonuc))
    son_kontrol = time.time()
    son_ozet_gunu = datetime.now().date() if datetime.now().hour >= OZET_SAATI else None
    while True:
        try:
            for k in tg.komutlari_al(bekle=50):
                son_sonuc = komut_isle(k, pairs, tg, son_sonuc)
            if time.time() - son_kontrol >= KONTROL_SN:
                son_sonuc = kontrol(pairs, tg)
                son_kontrol = time.time()
            simdi = datetime.now()
            if simdi.hour >= OZET_SAATI and son_ozet_gunu != simdi.date():
                tg.gonder("☀️ Günlük özet\n" + durum_tablosu(son_sonuc))
                tg.gonder(haber_mesaji())
                if yz.aktif() and os.environ.get("YZ_GUNLUK") == "1":
                    tg.gonder(yz.sor(PIYASA_SORUSU, yz_baglami(son_sonuc)))
                son_ozet_gunu = simdi.date()
        except KeyboardInterrupt:
            print("\nBot durduruldu.")
            break
        except Exception as e:  # internet kesintisi vb. botu öldürmesin
            print(f"  Beklenmeyen hata: {type(e).__name__}: {str(e)[:200]}")
            time.sleep(30)


def main():
    p = argparse.ArgumentParser(description="Kripto + forex sinyal botu")
    p.add_argument("--kripto", default=VARSAYILAN_KRIPTO, help="virgülle; boş bırakmak için ''")
    p.add_argument("--forex", default=VARSAYILAN_FOREX, help="virgülle; boş bırakmak için ''")
    p.add_argument("--endeks", default=VARSAYILAN_ENDEKS, help="virgülle; boş bırakmak için ''")
    p.add_argument("--analiz", metavar="SEMBOL")
    p.add_argument("--haber", nargs="?", const="", metavar="KONU")
    p.add_argument("--yz", metavar="SORU")
    p.add_argument("--once", action="store_true")
    p.add_argument("--durum", action="store_true")
    p.add_argument("--detay", metavar="PARITE")
    p.add_argument("--chat-id-bul", action="store_true")
    p.add_argument("--test-bildirim", action="store_true")
    p.add_argument("--surum", action="store_true")
    a = p.parse_args()
    pairs = [x.strip().upper() for x in f"{a.kripto},{a.endeks},{a.forex}".split(",") if x.strip()]
    tg = Telegram()

    if a.surum:
        print(f"v{SURUM}")
    elif a.chat_id_bul:
        tg.chat_id_bul()
    elif a.test_bildirim:
        ornek = {"pair": "BTC", "vade": "uzun", "etiket": "1g", "durum": "LONG", "fiyat": 60000.0,
                 "zaman": "test", "neden": "deneme mesajı", "stop": 51000.0, "zirve": 60000.0,
                 "stop_yuzde": 0.15, "sma_n": 200, "sma200": 55000.0, "rsi": 55.0, "adx": 25.0,
                 "oto": 0.8, "oynaklik": 0.62, "oto_hedef": 0.5, "oto_tavan": 2.0}
        metin = sinyal_mesaji(ornek, test=True)
        print(metin)
        if not tg.aktif:
            print("\n(Telegram kapalı: TELEGRAM_TOKEN ve TELEGRAM_CHAT_ID ayarlı değil)")
        tg.gonder(metin)
        mac_bildirimi(metin.split("\n")[0], metin.split("\n")[1])
    elif a.analiz:
        print(analiz_mesaji(a.analiz))
    elif a.haber is not None:
        print(haber_mesaji(a.haber))
    elif a.yz:
        print(yz.sor(a.yz))
    elif a.detay:
        print(detay_mesaji(hepsini_analiz_et([a.detay.upper()])[0]))
    elif a.durum:
        print(durum_tablosu(hepsini_analiz_et(pairs)))
    elif a.once:
        kontrol(pairs, tg)
    else:
        calis(pairs, tg)


if __name__ == "__main__":
    main()
