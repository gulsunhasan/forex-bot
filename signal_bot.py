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
import binance_hesap  # noqa: E402
import evren  # noqa: E402
import gecmis  # noqa: E402
import piyasa_arastirma  # noqa: E402
import islem_plani  # noqa: E402
import karne  # noqa: E402
import kurumsal  # noqa: E402
import kasa  # noqa: E402
import kaynaklar  # noqa: E402
import strateji  # noqa: E402
import grafik  # noqa: E402
import portfoy  # noqa: E402
import duyarlilik  # noqa: E402
import threading
import uzman  # noqa: E402
import yz  # noqa: E402

SURUM = "10.6"
KLASOR = Path(__file__).resolve().parent
DURUM_DOSYASI = KLASOR / "signal_state.json"
LOG_DOSYASI = KLASOR / "signals.log"

VARSAYILAN_KRIPTO = "BTC,ETH,SOL"
VARSAYILAN_FOREX = "EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD,USDCHF,USDTRY,EURTRY"
VARSAYILAN_ENDEKS = "BIST100,DAX,SP500,NASDAQ,ALTIN"
KONTROL_SN = 15 * 60          # 15 dakikada bir veri kontrolü
OZET_SAATI = 9                # her gün 09:00 özet
AKSAM_SAATI = 21              # her gün 21:00 akşam özeti (yalnızca sahibe; /aksamozet ile aç/kapat)
RISK = 0.01                   # işlem başı risk: hesabın %1'i
RISK_TXT = f"%{RISK * 100:g}"
UZMAN_SN = 60 * 60            # uzman alarmı ve senaryo takibi saatte bir
SENARYO_OMRU_GUN = 7          # senaryo bu kadar günde hedef/stop görmezse kapanır
ALARM_SN = 2 * 60             # fiyat alarmları 2 dakikada bir kontrol edilir
YEDEK_GUNU = 6                # her pazar (0=pzt) günlük özetle birlikte otomatik yedek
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
    ("endeks", "orta"): "Test: endeks ve büyük hisselerde kârlı ama al-tuttan AZ kazandırdı (0/28); düşüşü azalttı. Risk göstergesi.",
    ("endeks", "uzun"): "Test: endeks ve büyük hisselerde al-tuttan AZ kazandırdı (S&P500 +%90 / al-tut +%192); düşüşü azalttı.",
    ("forex", "kisa"): "⚠️ Forex: bilgi amaçlı, testlerde kanıtlanmış avantajı yok.",
    ("forex", "orta"): "⚠️ Forex: bilgi amaçlı, testlerde kanıtlanmış avantajı yok.",
    ("forex", "uzun"): "⚠️ Forex: bilgi amaçlı, testlerde kanıtlanmış avantajı yok.",
}

# Ad → Yahoo sembolü
ENDEKSLER = {
    "BIST100": "XU100.IS", "BIST30": "XU030.IS", "DAX": "^GDAXI", "SP500": "^GSPC", "NASDAQ": "^NDX",
    "DOW": "^DJI", "FTSE": "^FTSE", "NIKKEI": "^N225", "ALTIN": "GC=F", "GUMUS": "SI=F", "PETROL": "BZ=F",
}

TEST_EDILEN_COINLER = {"BTC", "ETH", "SOL"}
KRIPTOLAR = {"BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "AVAX", "LTC", "DOT", "LINK", "TRX"}

try:  # Mac'teki python.org kurulumunda sertifika eksik olabiliyor
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()


# ================================================================ veri

BIST_SET, ABD_SET = set(evren.BIST_TUM), set(evren.ABD)
ALMANYA_SET = {x.split(".")[0] for x in evren.ALMANYA}
BINANCE_SET: set[str] = set()  # geniş taramada güncellenir


def ticker(pair: str) -> str:
    """Kullanıcının yazdığı sembol → Yahoo sembolü (kripto 'XXX-USD', forex 'XXXYYY=X', BIST '.IS')."""
    p = pair.upper().replace("/", "").replace("&", "").strip()
    if p in ENDEKSLER:
        return ENDEKSLER[p]
    if "-" in p or p.startswith("^") or "." in p or "=" in p:
        return p
    if p.endswith("USDT") and p[:-4] in (KRIPTOLAR | BINANCE_SET):
        return f"{p[:-4]}-USD"
    if p in KRIPTOLAR:
        return f"{p}-USD"
    if len(p) == 6 and p[:3] in evren.FX_KODLAR and p[3:] in evren.FX_KODLAR:
        return f"{p}=X"
    if p in BIST_SET:
        return f"{p}.IS"
    if p in ALMANYA_SET:
        return f"{p}.DE"
    if p in ABD_SET:
        return p
    if p in BINANCE_SET:
        return f"{p}-USD"
    return p  # bilinmeyen: ABD hissesi gibi dene


def kripto_mu(pair: str) -> bool:
    return ticker(pair).endswith("-USD")


def endeks_mi(pair: str) -> bool:
    """Borsa endeksi, hisse veya emtia (kripto ve forex dışı her şey)."""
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
    hacim = q.get("volume") or [None] * len(r["timestamp"])
    return [
        {"t": datetime.fromtimestamp(t, timezone.utc), "o": o, "h": h, "l": l, "c": c, "v": v or 0}
        for t, o, h, l, c, v in zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"], hacim)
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

def _bar_sayisi(poz: list[int]) -> int:
    """Son pozisyon kaç mumdur değişmeden sürüyor (günlükte = gün)."""
    for i in range(1, len(poz)):
        if poz[-1 - i] != poz[-1]:
            return i
    return len(poz)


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
        "oto_hedef": oto_ayar["hedef"], "gun": _bar_sayisi(poz), **d,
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
        return kasa.sayi(f)
    return f"{f:.3f}" if "JPY" in pair.upper() else f"{f:.5f}"


def yuzde(x: float) -> str:
    if abs(x) < 0.1:
        return f"%{x * 100:.1f}" if abs(x) >= 0.01 else f"%{x * 100:.2f}"
    return f"%{x * 100:.0f}"


# Renkler (trafik ışığı): 🟢 AL / tut • 🔴 SAT (elindekini sat, çık) • 🟡 BEKLE (alım yok) • 🟣 SHORT (sadece forex)
IKON = {"LONG": "🟢", "SHORT": "🟣", "NAKİT": "🟡"}
EYLEM = {"LONG": "AL", "SHORT": "SHORT (düşüşe oyna)", "NAKİT": "BEKLE"}
# Yeni sinyal (durum değişti) başlıkları — karışıklık olmasın diye tek ve net eylem
SINYAL_BASLIK = {"LONG": "🟢 AL SİNYALİ ⬆️", "SHORT": "🟣 SHORT SİNYALİ ⬇️", "NAKİT": "🔴 SAT SİNYALİ ⬇️ (elindeyse sat, nakde geç)"}
# Mevcut durum (değişiklik yok)
DURUM_AD = {"LONG": "🟢 ALIMDA — tut", "SHORT": "🟣 SHORT'TA — tut", "NAKİT": "🟡 BEKLE — alım yok"}


def ne_yapmali(a: dict, yeni: bool) -> str:
    """Kurala göre yapılacak tek şey (kişisel tavsiye değil, kuralın söylediği)."""
    d = a["durum"]
    if yeni:
        return {"LONG": "👉 Kurala göre: AL. Stop seviyesini not et.",
                "SHORT": "👉 Kurala göre: SHORT aç (sadece forex). Stop seviyesini not et.",
                "NAKİT": "👉 Kurala göre: elindeyse SAT / pozisyonu KAPAT, yeni alım yapma."}[d]
    return {"LONG": "👉 Kurala göre: elindeyse TUT, stop altına inerse çık.",
            "SHORT": "👉 Kurala göre: short'u TUT, stop üstüne çıkarsa kapat.",
            "NAKİT": "👉 Kurala göre: BEKLE, alım yok."}[d]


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


def sinyal_mesaji(a: dict, test: bool = False, yeni: bool = False) -> str:
    p = a["pair"]
    vade = f"{strateji.VADE_AD[a['vade']]} ({a['etiket']})"
    if yeni:
        ust = f"{SINYAL_BASLIK[a['durum']]} — {p}\n{vade}"
    else:
        ust = f"{p} • {vade}: {DURUM_AD[a['durum']]}"
    satirlar = [f"{'[TEST] ' if test else ''}{ust}", f"Fiyat: {fy(p, a['fiyat'])}", ne_yapmali(a, yeni)]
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
    if kripto_mu(p) and coin_adi(p) not in TEST_EDILEN_COINLER and a["vade"] != "kisa":
        satirlar.append("⚠️ Bu coin için test YOK. Altcoin testinde 10/15 kârlı ama düşüşler %55–100.")
    else:
        satirlar.append(VADE_NOTU[(tur(p), a["vade"])])
    if yeni and not test:
        basari = gecmis_basari_satiri(a)
        if basari:
            satirlar.append(basari)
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
    sat.append("🟢 al/tut • 🟡 bekle • 🟣 short (forex) • x: bot kaldıraç önerisi")
    sat.append("Kripto uzun vade: ana sinyal • Borsa: risk göstergesi • Forex: bilgi amaçlı\nAyrıntı: /detay BTC • Geçmiş: /analiz SP500")
    return "\n".join(sat)


def detay_mesaji(a: dict) -> str:
    if "hata" in a:
        return f"❗ {a['pair']}: {a['hata']}"
    return "\n\n".join(sinyal_mesaji(a["vadeler"][v]) for v in VADELER)


# ================================================================ sağlık, kasa, alarm, yedek, tarama

SAGLIK: dict = {"baslangic": datetime.now(), "son_kontrol": None, "kontrol_sure": 0.0, "kontrol_sayisi": 0,
                "son_hatalar": {}, "kaynaklar": {}, "tg_son_ok": None, "tg_hata": 0}


def _sure(td) -> str:
    sn = int(td.total_seconds())
    g, sn = divmod(sn, 86400)
    sa, sn = divmod(sn, 3600)
    return (f"{g}g " if g else "") + f"{sa}s {sn // 60}dk"


def saglik_mesaji() -> str:
    import shutil
    simdi = datetime.now()
    sat = [f"🩺 Sağlık durumu — v{SURUM}"]
    sat.append(f"Çalışma süresi: {_sure(simdi - SAGLIK['baslangic'])}")
    sk = SAGLIK["son_kontrol"]
    if sk:
        gecikme = simdi - sk
        uyari = " ⚠️ GECİKMİŞ" if gecikme.total_seconds() > 3 * KONTROL_SN else ""
        sat.append(f"Son kontrol: {_sure(gecikme)} önce ({SAGLIK['kontrol_sure']:.0f} sn sürdü,"
                   f" toplam {SAGLIK['kontrol_sayisi']}){uyari}")
    else:
        sat.append("Son kontrol: henüz yok")
    hatalar = SAGLIK["son_hatalar"]
    toplam = len(hatalar) + len(SAGLIK["kaynaklar"])
    sat.append(f"Veri: {toplam - len(hatalar)}/{toplam} sembol OK" + (" ✅" if not hatalar else " ⚠️"))
    for p_, h in hatalar.items():
        sat.append(f"   ❗ {p_}: {h[:60]}")
    kaynak_say: dict[str, int] = {}
    for k in SAGLIK["kaynaklar"].values():
        kaynak_say[k] = kaynak_say.get(k, 0) + 1
    if kaynak_say:
        sat.append("Kaynaklar: " + ", ".join(f"{k} {v}" for k, v in sorted(kaynak_say.items())))
    tg_ok = SAGLIK["tg_son_ok"]
    sat.append(f"Telegram: son başarılı gönderim {_sure(simdi - tg_ok) + ' önce' if tg_ok else '-'}"
               f", hata {SAGLIK['tg_hata']}")
    sat.append(f"Yapay zekâ: {yz_adi()}")
    try:
        bos = shutil.disk_usage(KLASOR).free / 1e9
        log = sum(f.stat().st_size for f in KLASOR.glob("*.log")) / 1e6
        sat.append(f"Disk: {bos:.1f} GB boş • log dosyaları {log:.1f} MB")
    except OSError:
        pass
    try:  # Termux:API kuruluysa pil bilgisi
        r = subprocess.run(["termux-battery-status"], capture_output=True, text=True, timeout=8)
        if r.returncode == 0:
            b = json.loads(r.stdout)
            sat.append(f"Pil: %{b.get('percentage')} • {b.get('status', '').lower()} • {b.get('temperature', 0):.0f}°C"
                       + (" ⚠️ şarja takın" if b.get("percentage", 100) < 20 and b.get("plugged") == "UNPLUGGED" else ""))
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    try:
        commit = git("log", "-1", "--format=%h %cd", "--date=format:%d.%m %H:%M").stdout.strip()
        sat.append(f"Kod: {commit}")
    except Exception:
        pass
    k = kasa.yukle()
    sat.append(f"Kayıtlar: {len(k['islemler'])} işlem, {len(durum_oku().get('_alarmlar', []))} alarm")
    return "\n".join(sat)


def fiyat_bilgi(pair: str) -> tuple[float, str] | None:
    """Anlık fiyat ve para birimi (kripto: Binance/OKX USD, diğerleri Yahoo)."""
    try:
        if kripto_mu(pair):
            try:
                m, _ = kaynaklar.kripto_mumlar(coin_adi(pair), "1h")
                return m[-1]["c"], "USD"
            except Exception:
                pass
        url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker(pair))}"
               f"?interval=1d&range=5d")
        meta = http_json(url)["chart"]["result"][0]["meta"]
        return float(meta["regularMarketPrice"]), meta.get("currency") or "USD"
    except Exception:
        return None


def uzun_vade_durumu(son_sonuc: list[dict]):
    harita = {s["pair"]: s["vadeler"]["uzun"]["durum"] for s in son_sonuc if "hata" not in s}
    return lambda sembol: harita.get(sembol)


def islem_komutu(yon: str, arg: str) -> str:
    """/al BTC 0.01 [60000] [2x] — fiyat yazılmazsa anlık fiyat kullanılır."""
    parca = arg.replace(",", ".").split()
    if len(parca) < 2:
        return (f"Kullanım: /{yon} BTC 0.01 60000  (fiyat yazmazsan anlık fiyat)\n"
                f"Kaldıraçlı: /{yon} BTC 0.01 60000 2x\nBot işlem AÇMAZ; bu sadece senin işleminin kaydıdır.")
    sembol = parca[0].upper().replace("/", "")
    try:
        miktar = float(parca[1])
        kaldirac = 1.0
        fiyat = None
        for x in parca[2:]:
            if x.lower().endswith("x"):
                kaldirac = float(x[:-1])
            else:
                fiyat = float(x)
    except ValueError:
        return "❗ Sayıları kontrol et. Örnek: /al BTC 0.01 60000"
    bilgi = fiyat_bilgi(sembol)
    para = bilgi[1] if bilgi else "USD"
    if fiyat is None:
        if not bilgi:
            return f"❗ {sembol} için anlık fiyat alınamadı; fiyatı yaz: /{yon} {sembol} {parca[1]} FİYAT"
        fiyat = bilgi[0]
    try:
        k = kasa.islem_ekle(yon, sembol, miktar, fiyat, para, kaldirac)
    except ValueError:
        return "❗ Miktar, fiyat ve kaldıraç 0'dan büyük olmalı."
    kald = f" {kaldirac:g}x" if kaldirac != 1 else ""
    return (f"✅ Kaydedildi #{k['no']}: {yon.upper()} {sembol} {miktar:g} @ {kasa.sayi(fiyat)} {para}{kald}\n"
            "Kasa: /kasa • Geri al: /islemsil " + str(k["no"]))


def nakit_komutu(arg: str) -> str:
    parca = arg.replace(",", ".").split()
    try:
        tutar = float(parca[0])
    except (IndexError, ValueError):
        return "Kullanım: /nakit 10000 USD  (başlangıç sermayesi; para birimi: USD, TRY, EUR)"
    para = parca[1].upper() if len(parca) > 1 else "USD"
    kasa.nakit_ayarla(tutar, para)
    return f"✅ {para} sermayesi {kasa.sayi(tutar)} olarak ayarlandı. /kasa"


def alarm_komutu(arg: str) -> str:
    parca = arg.replace(",", ".").split()
    if len(parca) < 2:
        return "Kullanım: /alarm BTC 65000  (fiyat bu seviyeyi geçince haber verir)\nListe: /alarmlar"
    sembol = parca[0].upper().replace("/", "")
    try:
        hedef = float(parca[1])
    except ValueError:
        return "❗ Fiyatı kontrol et. Örnek: /alarm BTC 65000"
    bilgi = fiyat_bilgi(sembol)
    if not bilgi:
        return f"❗ {sembol} için fiyat alınamadı."
    durum = durum_oku()
    liste = durum.setdefault("_alarmlar", [])
    no = max((a["no"] for a in liste), default=0) + 1
    yon = "yukari" if hedef > bilgi[0] else "asagi"
    liste.append({"no": no, "sembol": sembol, "hedef": hedef, "yon": yon,
                  "kurulus": datetime.now().strftime("%d.%m %H:%M")})
    durum_yaz(durum)
    return (f"⏰ Alarm #{no}: {sembol} {'≥' if yon == 'yukari' else '≤'} {kasa.sayi(hedef)}"
            f" (şu an {kasa.sayi(bilgi[0])} {bilgi[1]})")


def alarm_listesi() -> str:
    liste = durum_oku().get("_alarmlar", [])
    if not liste:
        return "Kurulu alarm yok. Örnek: /alarm BTC 65000"
    return "⏰ Alarmlar:\n" + "\n".join(
        f"#{a['no']} {a['sembol']} {'≥' if a['yon'] == 'yukari' else '≤'} {kasa.sayi(a['hedef'])} ({a['kurulus']})"
        for a in liste) + "\nSil: /alarmsil NO"


def alarm_sil(arg: str) -> str:
    try:
        no = int(arg.split()[0].lstrip("#"))
    except (IndexError, ValueError):
        return "Kullanım: /alarmsil 1"
    durum = durum_oku()
    once = len(durum.get("_alarmlar", []))
    durum["_alarmlar"] = [a for a in durum.get("_alarmlar", []) if a["no"] != no]
    durum_yaz(durum)
    return f"🗑 Alarm #{no} silindi." if len(durum["_alarmlar"]) < once else f"#{no} numaralı alarm yok."


def alarmlari_kontrol(tg: Telegram) -> None:
    durum = durum_oku()
    liste = durum.get("_alarmlar", [])
    if not liste:
        return
    fiyatlar = {s: fiyat_bilgi(s) for s in {a["sembol"] for a in liste}}
    kalan = []
    for a in liste:
        b = fiyatlar.get(a["sembol"])
        if b and ((a["yon"] == "yukari" and b[0] >= a["hedef"]) or (a["yon"] == "asagi" and b[0] <= a["hedef"])):
            tg.gonder(f"⏰ ALARM #{a['no']}: {a['sembol']} {kasa.sayi(b[0])} {b[1]} "
                      f"({'≥' if a['yon'] == 'yukari' else '≤'} {kasa.sayi(a['hedef'])})",
                      satir_dugmeler([("🧠 Analiz", f"/uzman {a['sembol']}"), ("⚡ Plan", f"/plan {a['sembol']}"),
                                      ("🔍 Detay", f"/detay {a['sembol']}")]))
            try:
                grafik_gonder(tg, a["sembol"], "uzun")
            except Exception:
                pass
        else:
            kalan.append(a)
    if len(kalan) != len(liste):
        durum = durum_oku()  # arada değişmiş olabilir
        tetiklenen = {a["no"] for a in liste} - {a["no"] for a in kalan}
        durum["_alarmlar"] = [a for a in durum.get("_alarmlar", []) if a["no"] not in tetiklenen]
        durum_yaz(durum)


def yedek_al(tg: Telegram, otomatik: bool = False) -> str:
    veri = {"tur": "forexbot_yedek", "surum": SURUM, "tarih": datetime.now().isoformat(timespec="seconds"),
            "islemler": kasa.yukle(), "durum": durum_oku()}
    ad = f"forexbot_yedek_{datetime.now():%Y%m%d_%H%M}.json"
    icerik = json.dumps(veri, indent=1, ensure_ascii=False).encode()
    (KLASOR / "yedek_son.json").write_bytes(icerik)  # tablette de son kopya kalsın
    ok = tg.dosya_gonder(ad, icerik, ("🗄 Haftalık otomatik yedek. " if otomatik else "🗄 Yedek. ")
                         + "Geri yüklemek için bu dosyayı açıklamaya /geriyukle yazarak bota gönder.")
    return "✅ Yedek gönderildi." if ok else "❗ Yedek Telegram'a gönderilemedi (tablette yedek_son.json kaydedildi)."


def geri_yukle(tg: Telegram, file_id: str) -> str:
    try:
        veri = json.loads(tg.dosya_indir(file_id))
        if veri.get("tur") != "forexbot_yedek" or not isinstance(veri.get("islemler", {}).get("islemler"), list):
            return "❗ Bu bir bot yedeği değil."
        for dosya in (kasa.DOSYA, DURUM_DOSYASI):  # mevcut hâli .bak olarak sakla
            if dosya.exists():
                dosya.with_suffix(".bak").write_bytes(dosya.read_bytes())
        kasa.kaydet(veri["islemler"])
        durum_yaz(veri.get("durum", {}))
        return (f"✅ Geri yüklendi ({veri.get('tarih', '?')}): {len(veri['islemler']['islemler'])} işlem, "
                f"{len(veri.get('durum', {}).get('_alarmlar', []))} alarm. Önceki hâli .bak dosyalarında.")
    except Exception as e:
        return f"❗ Geri yükleme başarısız: {type(e).__name__}"


TARA_LISTESI = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "AVAX", "LINK", "LTC",
                "BIST100", "BIST30", "DAX", "SP500", "NASDAQ", "DOW", "FTSE", "NIKKEI", "ALTIN", "GUMUS", "PETROL"]


def tarama_mesaji() -> str:
    """Geniş listede uzun vade kuralının durumu ve 3 aylık değişim."""
    satirlar = []
    for p_ in TARA_LISTESI:
        try:
            tum, _ = mumlar_al(p_)
            a = vade_analiz(p_, "uzun", tum["1d"], "1d")
            eski = gecmis._gecmis_fiyat(tum["1d"], 91)
            degisim = tum["1d"][-1]["c"] / eski - 1 if eski else 0.0
            uzaklik = a["fiyat"] / a["sma200"] - 1 if a.get("sma200") else 0.0
            satirlar.append((a["durum"] == "LONG", degisim, p_, a, uzaklik))
        except Exception:
            satirlar.append((False, -9, p_, None, 0))
    satirlar.sort(key=lambda x: (x[0], x[1]), reverse=True)
    sat = ["🔎 Tarama — uzun vade kuralı (günlük SMA200 + %15 stop)", "Trendde olanlar (3 aylık değişime göre):"]
    for long_, deg, p_, a, uz in satirlar:
        if a is None:
            sat.append(f"❗ {p_}: veri yok")
            continue
        ek = f" stop {fy(p_, a['stop'])}" if a.get("stop") else ""
        sat.append(f"{IKON[a['durum']]} {p_:8} 3ay {deg * 100:+.0f}% • SMA200'e {uz * 100:+.0f}%{ek}")
    ilk_nakit = next((i for i, x in enumerate(sat) if x.startswith("🟡")), None)
    if ilk_nakit:
        sat.insert(ilk_nakit, "Trend dışı (nakit):")
    sat += ["", "⚠️ Kural yalnızca BTC/ETH/SOL ve büyük endekslerde test edildi; diğer coinlerde test YOK.",
            "Endekslerde kural al-tuttan az kazandırdı. Geçmiş güç gelecek garantisi değildir."]
    return "\n".join(sat)


# ================================================================ geniş tarama (tüm coinler, hisseler, forex)

def _tek_tarama(sembol: str, kripto: bool) -> dict | None:
    """Bir sembol için günlük orta + uzun vade durumu. Veri yetersizse None."""
    try:
        if kripto:
            m = kapanmis(kaynaklar.binance_mumlar(sembol, "1d"), "1d")
        else:
            m = kapanmis(yahoo(sembol, "1d", "2y"), "1d")
        if len(m) < 210:
            return None
        son20 = m[-20:]
        ciro = sum(x.get("qv", x["c"] * x.get("v", 0)) for x in son20) / len(son20)  # günlük ortalama işlem hacmi (para)
        sonuc = {"fiyat": m[-1]["c"], "zaman": m[-1]["t"].strftime("%Y-%m-%d"), "sembol": sembol, "kripto": kripto,
                 "ciro": ciro}
        for v in ("orta", "uzun"):
            if sembol.endswith("=X"):
                poz, d = strateji.forex_pozisyonlar(m, **FOREX_AYAR)
                durum = {1: "LONG", -1: "SHORT", 0: "NAKİT"}[poz[-1]]
            else:
                a = strateji.KRIPTO_VADELER[v]
                poz, d = strateji.kripto_pozisyonlar(m, stop=a["stop"], sma_n=a["sma_n"])
                durum = {1: "LONG", 0: "NAKİT"}[poz[-1]]
            sonuc[v] = durum
            sonuc[f"{v}_d"] = {"stop": d.get("stop"), "sma": d.get("sma200"), "bekle_zirve": d.get("bekle_zirve"),
                               "neden": d.get("neden", ""), "rsi": d.get("rsi"), "adx": d.get("adx"),
                               "gun": _bar_sayisi(poz)}
            if v == "uzun":
                sonuc["stop"] = d.get("stop")
        eski = gecmis._gecmis_fiyat(m, 91)
        sonuc["degisim"] = m[-1]["c"] / eski - 1 if eski else 0.0
        return sonuc
    except Exception:
        return None


def genis_tara(grup: str) -> dict[str, dict]:
    """grup: kripto | bist | abd | almanya | forex. {gösterilen ad: sonuç}."""
    from concurrent.futures import ThreadPoolExecutor
    if grup == "kripto":
        coinler = evren.binance_coinler(min_hacim=0)  # Binance'te USDT ile işlem gören TÜM coinler
        BINANCE_SET.update(c for c, _ in coinler)
        isler = [(c, c, True, izl) for c, izl in coinler]
    else:
        liste = evren.GRUPLAR[grup][1]
        isler = []
        for x in liste:
            yh = f"{x}.IS" if grup == "bist" else f"{x}=X" if grup == "forex" else x
            isler.append((x.replace(".DE", ""), yh, False, False))
    out = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for (ad, _, _, izl), sonuc in zip(isler, ex.map(lambda i: _tek_tarama(i[1], i[2]), isler)):
            if sonuc:
                sonuc["izlemede"] = izl
                sonuc["dusuk_hacim"] = sonuc.get("ciro", 0) < MIN_CIRO.get(grup, 0)
                out[ad] = sonuc
    TARAMA_DOGRULAMA[grup] = {"liste": len(isler), "analiz": len(out),
                             "dusuk_hacim": sum(1 for v in out.values() if v["dusuk_hacim"]),
                             "zaman": datetime.now().strftime("%d.%m %H:%M")}
    return out


# Günlük ortalama işlem hacmi bunun altındaysa 💧 düşük hacim: taramada görünür, fırsat/elit listesine girmez.
MIN_CIRO = {"kripto": 1_000_000, "bist": 20_000_000, "abd": 20_000_000, "almanya": 5_000_000}  # USDT / TL / $ / €
TARAMA_DOGRULAMA: dict[str, dict] = {}


GRUP_AD = {"kripto": "₿ Binance coinleri", **{k: v[0] for k, v in evren.GRUPLAR.items()}}
GRUP_NOT = {
    "kripto": "Altcoin testi: 10/15 kârlı ama düşüşler %55–100; küçük coinlerde test YOK. ⚠️ = Binance risk izlemesinde.",
    "bist": "Test: büyük BIST hisselerinde kural kârlı ama 0/14 al-tutu geçti. Risk göstergesi.",
    "abd": "Test: büyük ABD hisselerinde kural 12/14 kârlı ama 0/14 al-tutu geçti. Risk göstergesi.",
    "almanya": "DAX endeksinde kural al-tuttan az kazandırdı; tek hisselerde test yok. Risk göstergesi.",
    "forex": "Forex kuralında kanıtlanmış avantaj YOK. Bilgi amaçlı.",
}


def genis_tarama_mesaji(grup: str, sonuc: dict[str, dict], ust: str = "") -> str:
    etiket = IKON
    trend = sorted(((k, v) for k, v in sonuc.items() if v["uzun"] != "NAKİT"), key=lambda x: -x[1]["degisim"])
    orta = sorted(((k, v) for k, v in sonuc.items() if v["uzun"] == "NAKİT" and v["orta"] != "NAKİT"),
                  key=lambda x: -x[1]["degisim"])
    sat = [ust or f"🔎 {GRUP_AD[grup]} — {len(sonuc)} sembol", ""]
    dg = TARAMA_DOGRULAMA.get(grup)
    if dg:
        sat.insert(1, f"✔️ Doğrulama: listede {dg['liste']} • analiz edilen {dg['analiz']} "
                      f"(kalanı yeni/veri yok, 210 günden az) • 💧 düşük hacim {dg['dusuk_hacim']}")
    sat.append(f"Uzun vade sinyalde ({len(trend)}):")
    trend.sort(key=lambda kv: (kv[1].get("dusuk_hacim", False), -kv[1]["degisim"]))
    for k, v in trend[:40]:
        ek = f" stop {kasa.sayi(v['stop'])}" if v.get("stop") else ""
        sat.append(f"{etiket[v['uzun']]} {k}{' ⚠️' if v.get('izlemede') else ''}{' 💧' if v.get('dusuk_hacim') else ''}"
                   f" 3ay {v['degisim'] * 100:+.0f}%{ek}")
    if len(trend) > 40:
        sat.append(f"(+{len(trend) - 40} sembol daha; 💧 düşük hacimliler sonda)")
    if not trend:
        sat.append("  yok")
    if orta:
        sat += ["", f"Sadece orta vade sinyalde ({len(orta)}): " + ", ".join(
            f"{etiket[v['orta']]}{k}" for k, v in orta[:40])]
    sat += ["", f"🟡 Bekle (alım yok): {len(sonuc) - len(trend) - len(orta)} sembol", GRUP_NOT[grup],
            "💧 = günlük işlem hacmi düşük: fiyatı kolay oynar, fırsat listesine alınmaz."]
    return "\n".join(sat)


def gunluk_genis_ozet(tg: Telegram, gonder: bool = True) -> str:
    """Günde bir: tüm grupları tara, dünkü sonuca göre yeni AL / SAT sinyallerini tek mesajda gönder."""
    durum = durum_oku()
    onceki = durum.get("_genis", {})
    yeni_kayit = {}
    sat = [f"🌐 Geniş tarama günlük özeti — {datetime.now():%d.%m.%Y}"]
    toplam_degisim = 0
    tum = {}
    for grup in ("kripto", "bist", "abd", "almanya", "forex"):
        try:
            sonuc = genis_tara(grup)
            if grup != "forex":
                tum[grup] = sonuc
        except Exception as e:
            sat.append(f"\n{GRUP_AD[grup]}: alınamadı ({type(e).__name__})")
            continue
        eski = onceki.get(grup, {})
        yeni_kayit[grup] = {k: {"orta": v["orta"], "uzun": v["uzun"]} for k, v in sonuc.items()}
        al, sat_ = [], []
        for k, v in sonuc.items():
            e = eski.get(k)
            if not e:
                continue
            for vade in ("uzun", "orta"):
                if e[vade] != v[vade]:
                    hedef = al if v[vade] == "LONG" else sat_  # NAKİT (çık) ve SHORT → SAT
                    hedef.append(f"{k}{'(o)' if vade == 'orta' else ''}{' ⚠️' if v.get('izlemede') else ''}")
        trendde = sum(1 for v in sonuc.values() if v["uzun"] != "NAKİT")
        sat.append(f"\n{GRUP_AD[grup]}: {trendde}/{len(sonuc)} uzun vade sinyalde")
        if al:
            sat.append("  🟢 AL: " + ", ".join(al))
        if sat_:
            sat.append("  🔴 SAT/ÇIK: " + ", ".join(sat_))
        toplam_degisim += len(al) + len(sat_)
    if not onceki:
        sat.append("\n(İlk tarama: yarından itibaren değişen sinyaller burada listelenecek.)")
    elif not toplam_degisim:
        sat.append("\nBugün yeni sinyal yok.")
    sat += ["(o) = orta vade • diğerleri uzun vade • ⚠️ Binance risk izlemesi",
            "Hisselerde kural risk göstergesi, forex bilgi amaçlı. Liste: 🔎 Tara"]
    durum = durum_oku()
    durum["_genis"] = yeni_kayit
    durum["_genis_zaman"] = datetime.now().isoformat(timespec="minutes")
    durum_yaz(durum)
    if tum:  # sabah özeti ve /canli tum aynı taramayı yeniden yapmasın
        _TUM_ONBELLEK.update(zaman=time.time(), sonuc=tum)
    metin = "\n".join(sat)
    _SON_GENIS["metin"] = metin
    if gonder:
        tg.gonder(metin)
    return metin


def izle_komutu(arg: str, ekle: bool) -> str:
    durum = durum_oku()
    liste = durum.setdefault("_izle", [])
    if not arg:
        return ("👁 Ana listeye eklenenler: " + (", ".join(liste) if liste else "yok") +
                "\nEklemek: /izle THYAO  •  Çıkarmak: /izlemeden THYAO")
    sembol = arg.split()[0].upper().replace("/", "")
    if not ekle:
        if sembol in liste:
            liste.remove(sembol)
            durum_yaz(durum)
            return f"🗑 {sembol} ana listeden çıkarıldı."
        return f"{sembol} listede yok."
    if sembol in liste:
        return f"{sembol} zaten listede."
    a = hepsini_analiz_et([sembol])[0]
    if "hata" in a:
        return f"❗ {sembol} için veri alınamadı ({a['hata'][:60]}). Yazımı kontrol et (BIST: THYAO, ABD: AAPL, coin: PEPE)."
    liste.append(sembol)
    durum_yaz(durum)
    return f"✅ {sembol} ana listeye eklendi; 15 dakikada bir izlenecek, sinyal değişince mesaj gelir.\n\n" + detay_mesaji(a).split("\n\n")[-1]


def binance_listesini_yukle() -> None:
    """Coin adlarının (PEPE, SUI ...) tanınması için Binance listesini yükler."""
    try:
        BINANCE_SET.update(c for c, _ in evren.binance_coinler(min_hacim=0))
    except Exception as e:
        print(f"  Binance listesi alınamadı: {type(e).__name__}")


def aktif_pairs(pairs: list[str]) -> list[str]:
    return list(dict.fromkeys(pairs + durum_oku().get("_izle", [])))


# ================================================================ kaldıraç hesaplayıcı (20x / 50x dahil)

KALDIRAC_TEST_NOTU = {
    # yeni_kural_test.py + kaldirac_test.py (2026-12, 9 coin, 4 kural, 2019–26 dönemleri)
    3: "Testte bazı coin/dönemlerde kâr, bazılarında −%90+ ve likidasyon.",
    5: "Testte coinlerin çoğunda en az bir dönemde hesap sıfırlandı.",
    10: "Testte neredeyse her coin ve kuralda hesap sıfırlandı.",
    20: "Testte 9 coinin, 4 kuralın ve tüm dönemlerin hepsinde hesap sıfırlandı.",
    50: "Testte hepsinde sıfırlandı; birkaç dönemdeki büyük kâr şanstı, sonraki dönem sıfırlandı.",
}


def kaldirac_hesap_mesaji(sembol: str, x: float) -> str:
    sembol = sembol.upper().replace("/", "")
    try:
        if kripto_mu(sembol):
            m = kapanmis(kaynaklar.binance_mumlar(coin_adi(sembol), "1d", limit=400), "1d")
        else:
            m = kapanmis(yahoo(sembol, "1d", "2y"), "1d")
    except Exception as e:
        return f"❗ {sembol}: veri alınamadı ({type(e).__name__})."
    son_yil = m[-365:] if kripto_mu(sembol) else m[-252:]
    f = m[-1]["c"]
    esik = max(1 / x - strateji.BAKIM_TEMINATI, 0.001)  # bu kadar ters hareket = likidasyon
    long_gun = sum(1 for a, b in zip(son_yil, son_yil[1:]) if b["l"] / a["c"] - 1 <= -esik)
    short_gun = sum(1 for a, b in zip(son_yil, son_yil[1:]) if b["h"] / a["c"] - 1 >= esik)
    gun_hareket = sorted(abs(b["c"] / a["c"] - 1) for a, b in zip(son_yil, son_yil[1:]))
    medyan = gun_hareket[len(gun_hareket) // 2]
    lk_long = strateji.likidasyon_fiyati(f, x, 1)
    lk_short = strateji.likidasyon_fiyati(f, x, -1)
    teminat_100 = 100.0
    sat = [f"⚡ {sembol} — {x:g}x kaldıraç hesabı (fiyat {fy(sembol, f)})", "",
           f"Fiyat sana karşı %{esik * 100:.1f} giderse hesap SIFIRLANIR (likidasyon).",
           f"  LONG likidasyon ≈ {fy(sembol, lk_long)} • SHORT likidasyon ≈ {fy(sembol, lk_short)}",
           f"Bu coinin/sembolün tipik günlük hareketi: %{medyan * 100:.1f}",
           f"Son 1 yılda gün içinde bu kadar düşüş: {long_gun} gün • yükseliş: {short_gun} gün",
           "",
           f"100$ teminatla: pozisyon {teminat_100 * x:,.0f}$. Fiyat %1 lehine → +{x:g}$, %1 aleyhine → −{x:g}$.",
           f"Vadeli fonlama ve komisyon da {x:g} kat: işlem başı ~%{0.05 * x:.1f} komisyon (giriş+çıkış ~%{0.1 * x:.1f})."]
    if lk_long and x > 1:
        stop_max = esik * 0.5
        sat.append(f"Likidasyondan önce çıkmak için stop en fazla %{stop_max * 100:.1f} uzakta olmalı; "
                   "bu mesafe normal günlük dalgalanmanın içinde kalır.")
    yakin = min((k for k in KALDIRAC_TEST_NOTU if k >= x), default=50)
    sat += ["", "📉 " + KALDIRAC_TEST_NOTU[yakin] if x > 1 else "1x: likidasyon yok (spot).",
            f"Botun bu sembol için kaldıraç tavanı {format(oto_tavan_al(sembol), 'g')}x; bugünkü önerisi "
            f"/detay {sembol} → 🎯 satırında (genelde 1x'in altında).",
            "Bot işlem açmaz; yatırım tavsiyesi değildir."]
    return "\n".join(sat)


def oto_tavan_al(sembol: str) -> float:
    return strateji.OTO_KALDIRAC[tur(sembol)]["tavan"]


# ================================================================ işlem planı ve günün hareketlileri

def plan_ayarlari(arg: str) -> tuple[str, dict, int | None]:
    """'/plan ETH 5000 20 100 50 long teminat' → (sembol, ayarlar, yön). Eksikler son kullanılandan."""
    parca = arg.replace(",", ".").split()
    sembol = parca[0].upper().replace("/", "") if parca else ""
    ayar = dict(islem_plani.VARSAYILAN, **durum_oku().get("_plan", {}))
    sayilar, yon = [], None
    for x in parca[1:]:
        xl = x.lower().rstrip("x$")
        if xl in ("long", "al", "buy"):
            yon = 1
        elif xl in ("short", "sat", "sell"):
            yon = -1
        elif xl == "teminat":
            ayar["teminat_mi"] = True
        else:
            try:
                sayilar.append(float(xl))
            except ValueError:
                pass
    for anahtar, deger in zip(("pozisyon", "kaldirac", "hedef", "zarar"), sayilar):
        ayar[anahtar] = deger
    if len(sayilar) >= 3 and len(sayilar) < 4:
        ayar["zarar"] = ayar["hedef"] / 2  # zarar yazılmadıysa hedefin yarısı (1:2 risk/ödül)
    return sembol, ayar, yon


def plan_mesaji(arg: str) -> tuple[str, str | None, dict | None]:
    sembol, ayar, yon_secim = plan_ayarlari(arg)
    if not sembol:
        return ("Kullanım: /plan ETH 5000 20 100 50\n(sembol, pozisyon $, kaldıraç, hedef kâr $, en fazla zarar $)\n"
                "Yön yazmazsan grafik göstergesine göre seçilir: /plan ETH 5000 20 100 50 short", None, None)
    try:
        if kripto_mu(sembol):
            saatlik = kapanmis(kaynaklar.binance_mumlar(coin_adi(sembol), "1h", limit=1000), "1h")
        else:
            saatlik = kapanmis(yahoo(sembol, "1h", "60d"), "1h")
    except Exception as e:
        return (f"❗ {sembol}: veri alınamadı ({type(e).__name__}).", None, None)
    if len(saatlik) < 100:
        return (f"❗ {sembol}: yeterli saatlik veri yok.", None, None)
    pozisyon = ayar["pozisyon"] * (ayar["kaldirac"] if ayar.get("teminat_mi") else 1)
    gk = islem_plani.grafik_kontrol(saatlik)
    yon = yon_secim or gk["yon"]
    try:
        anlik = fiyat_bilgi(sembol)
        fiyat = anlik[0] if anlik else saatlik[-1]["c"]
    except Exception:
        fiyat = saatlik[-1]["c"]
    pl = islem_plani.plan_hesapla(fiyat, yon, pozisyon, ayar["kaldirac"], ayar["hedef"], ayar["zarar"])
    gi = islem_plani.gecmis_isabet(saatlik, yon, pl["tp_hareket"], pl["sl_hareket"])
    ters = islem_plani.gecmis_isabet(saatlik, -yon, pl["tp_hareket"], pl["sl_hareket"])
    ev = gi["tp"] * pl["hedef"] - gi["sl"] * pl["zarar"]
    ev_ters = ters["tp"] * pl["hedef"] - ters["sl"] * pl["zarar"]
    yad = "LONG (al)" if yon == 1 else "SHORT (sat)"
    f = lambda x: fy(sembol, x)
    sat = [f"⚡ {sembol} — işlem planı: {yad}, {pl['kaldirac']:g}x", f"Giriş (şu an): {f(fiyat)}",
           f"Pozisyon {pozisyon:,.0f}$ • teminat {pl['teminat']:,.0f}$ • komisyon ~{pl['komisyon']:,.2f}$", "",
           f"🎯 Kâr al:  {f(pl['tp'])} ({yon * pl['tp_hareket'] * 100:+.2f}%) → +{pl['hedef']:,.0f}$ net",
           f"🛑 Stop:    {f(pl['sl'])} ({-yon * pl['sl_hareket'] * 100:+.2f}%) → −{pl['zarar']:,.0f}$ net",
           f"💀 Likidasyon: {f(pl['liq'])} ({-yon * pl['liq_hareket'] * 100:+.2f}%)"]
    if not pl["sl_once_liq"]:
        sat.append("❗ Stop likidasyondan SONRA geliyor: stop çalışmadan hesap sıfırlanır. Kaldıracı düşür.")
    sat += ["", "📈 Grafik kontrolü (1 saatlik):",
            f"• Son 24 saat {gk['degisim_24s'] * 100:+.1f}% • RSI {gk['rsi']:.0f}"
            + (" (aşırı alım)" if gk["rsi"] > 70 else " (aşırı satım)" if gk["rsi"] < 30 else ""),
            f"• Kısa vade yön göstergesi (SMA20/50): {'↑ yukarı' if gk['yon'] == 1 else '↓ aşağı'}"
            + ("" if yon_secim is None else f" • sen {yad} seçtin"),
            f"• 48 saatlik destek {f(gk['destek'])} • direnç {f(gk['direnc'])}",
            f"• Saatlik ortalama hareket %{gk['atr_yuzde'] * 100:.2f}"]
    if yon == 1 and pl["tp"] > gk["direnc"] or yon == -1 and pl["tp"] < gk["destek"]:
        sat.append("⚠️ Kâr al seviyesi 48 saatlik aralığın dışında: ulaşması zor olabilir.")
    if pl["sl_hareket"] < gk["atr_yuzde"] * 1.5:
        sat.append("⚠️ Stop normal saatlik dalgalanmaya çok yakın: gürültüde tetiklenebilir.")
    sat += ["", f"📊 Geçmiş isabet ({gi['n']} saatlik giriş, son ~{gi['n'] // 24} gün, {gi['ufuk']} saat içinde):",
            f"• {yad}: önce kâr %{gi['tp'] * 100:.0f} • önce stop %{gi['sl'] * 100:.0f} • hiçbiri %{gi['hic'] * 100:.0f}",
            f"  → işlem başı ortalama {ev:+,.1f}$",
            f"• Ters yön: önce kâr %{ters['tp'] * 100:.0f} • önce stop %{ters['sl'] * 100:.0f} → {ev_ters:+,.1f}$",
            "", "Bot fiyatı öngöremez; yön göstergesinin testte kanıtlanmış avantajı yok. Geçmiş isabet",
            "geleceği garanti etmez. Bot işlem açmaz; yatırım tavsiyesi değildir."]
    d = durum_oku()
    d["_plan"] = {k: ayar[k] for k in ("pozisyon", "kaldirac", "hedef", "zarar")}
    durum_yaz(d)
    taban = f"/plan {sembol} {ayar['pozisyon']:g} {{k}} {ayar['hedef']:g} {ayar['zarar']:g} {'long' if yon == 1 else 'short'}"
    dugme = satir_dugmeler(
        [("🔄 " + ("SHORT" if yon == 1 else "LONG") + " planı",
          f"/plan {sembol} {ayar['pozisyon']:g} {ayar['kaldirac']:g} {ayar['hedef']:g} {ayar['zarar']:g} {'short' if yon == 1 else 'long'}")]
        + [(f"{k}x", taban.format(k=k)) for k in (5, 10, 20, 50)]
        + [(f"hedef {h}$", f"/plan {sembol} {ayar['pozisyon']:g} {ayar['kaldirac']:g} {h} {h / 2:g} {'long' if yon == 1 else 'short'}")
           for h in (50, 100, 200)]
        + [(f"poz {p_:,}$", f"/plan {sembol} {p_} {ayar['kaldirac']:g} {ayar['hedef']:g} {ayar['zarar']:g} {'long' if yon == 1 else 'short'}")
           for p_ in (1000, 5000, 10000)], 4)
    url = islem_plani.grafik_url(saatlik, pl, f"{sembol} {yad} {pl['kaldirac']:g}x — TP {f(pl['tp'])} / SL {f(pl['sl'])}")
    return "\n".join(sat), url, dugme


def firsat_mesaji() -> tuple[str, dict | None]:
    try:
        veri = None
        for host in ("https://api.binance.com", "https://data-api.binance.vision"):
            try:
                veri = http_json(f"{host}/api/v3/ticker/24hr", timeout=30)
                break
            except Exception:
                continue
        temiz = {c for c, _ in evren.binance_coinler(min_hacim=5_000_000)}
    except Exception as e:
        return (f"❗ Binance verisi alınamadı ({type(e).__name__}).", None)
    liste = [(float(t["priceChangePercent"]), t["symbol"][:-4]) for t in (veri or [])
             if t["symbol"].endswith("USDT") and t["symbol"][:-4] in temiz]
    liste.sort(reverse=True)
    yukselen, dusen = liste[:8], liste[-8:][::-1]
    sat = ["🔥 Günün hareketlileri (Binance, 24 saat, hacmi 5M$ üstü)", "", "📈 En çok yükselen:"]
    sat += [f"  {c:8} {d:+.1f}%" for d, c in yukselen]
    sat += ["", "📉 En zayıflar:"] + [f"  {c:8} {d:+.1f}%" for d, c in dusen]
    sat += ["", "Dün çok yükselen bugün de yükselir diye bir kural yok; testlerde kısa vade yön kuralları",
            "kârlı çıkmadı. Bir coine dokun: işlem planı (TP/SL, kaldıraç, geçmiş isabet)."]
    dugme = satir_dugmeler([(f"{c} {d:+.0f}%", f"/plan {c}") for d, c in yukselen[:4] + dusen[:4]], 4)
    return "\n".join(sat), dugme


# ================================================================ uzman analizi (top-down)

UZMAN_TEST = {  # uzman_test.py, 2026-12: günlük trend eğilimi, maliyet dahil, iki yarı
    "forex": "Test: forexte bu yöntem 5 çiftin çoğunda zararda (10 yarının 3'ü pozitif). Kanıtlanmış avantaj YOK.",
    "kripto": "Test: BTC/ETH/SOL'de her iki dönemde kârlı, XRP'de −%95. Coin'e göre çok değişiyor.",
    "endeks": "Test: hisse/endekslerde trend yöntemleri al-tuttan az kazandırdı; risk göstergesi olarak kullan.",
}


def _para_birimleri(sembol: str) -> set[str]:
    t = ticker(sembol)
    if t.endswith("=X"):
        return {t[:3], t[3:6]}
    if t.endswith(".IS"):
        return {"USD", "TRY"}
    if t.endswith(".DE") or t in ("^GDAXI",):
        return {"EUR", "USD"}
    if t in ("^FTSE",):
        return {"GBP", "USD"}
    if t in ("^N225",):
        return {"JPY", "USD"}
    return {"USD"}


def uzman_mumlari(sembol: str) -> tuple[list[dict], list[dict], list[dict]]:
    """(günlük, 4 saat, 1 saat) kapanmış mumlar."""
    tum, _ = mumlar_al(sembol)
    if "1h" in tum:
        saatlik = tum["1h"]
    elif kripto_mu(sembol):
        saatlik = kapanmis(kaynaklar.binance_mumlar(coin_adi(sembol), "1h", limit=1000), "1h")
    else:
        saatlik = kapanmis(yahoo(sembol, "1h", "60d"), "1h")
    return tum["1d"], tum["4h"], saatlik


def uzman_verisi(sembol: str) -> tuple[dict, list[dict]]:
    gunluk, dort, saatlik = uzman_mumlari(sembol)
    return uzman.analiz(gunluk, dort, saatlik), dort


def kurumsal_satirlari(sembol: str) -> list[str]:
    """COT (CFTC) fon pozisyonları + kripto için Binance vadeli kalabalık verisi. Hata olursa boş."""
    out = []
    try:
        for kod in kurumsal.sembol_cot_kodlari(ticker(sembol), sembol):
            c = kurumsal.cot(kod)
            if c:
                out.append(kurumsal.cot_yorum(c))
        if kripto_mu(sembol):
            p_ = kurumsal.binance_pozisyon(coin_adi(sembol))
            if p_:
                try:
                    m = kapanmis(kaynaklar.binance_mumlar(coin_adi(sembol), "1h", limit=30), "1h")
                    deg = m[-1]["c"] / m[-25]["c"] - 1 if len(m) > 25 else None
                except Exception:
                    deg = None
                out += kurumsal.binance_yorum(p_, deg)
    except Exception:
        pass
    return out


def uzman_mesaji(sembol: str, sonuc: dict | None = None) -> tuple[str, dict | None]:
    """sonuc verilirse analiz ve 4s mumları içine yazılır (grafik ve senaryo kaydı için)."""
    sembol = sembol.upper().replace("/", "")
    try:
        a, dort = uzman_verisi(sembol)
        if sonuc is not None:
            sonuc["a"], sonuc["dort"] = a, dort
    except Exception as e:
        return (f"❗ {sembol}: analiz için veri alınamadı ({type(e).__name__}).", None)
    f = lambda x: fy(sembol, x)
    ok = {1: "⬆️ yükseliş", -1: "⬇️ düşüş", 0: "↔️ yatay/kararsız"}
    tg_, t4, t1 = a["gunluk"], a["dort"], a["saatlik"]
    sat = [f"🧠 {sembol} — uzman analizi (yukarıdan aşağıya)", f"Fiyat: {f(a['fiyat'])} • {uzman.seans()}", "",
           "1️⃣ Zaman dilimleri:",
           f"• Günlük (ana trend): {ok[tg_['yon']]} • {tg_['yapi']} • ADX {tg_['adx']:.0f}",
           f"• 4 saat (yapı): {ok[t4['yon']]} • {t4['yapi']}",
           f"• 1 saat (zamanlama): {ok[t1['yon']]} • RSI {t1['rsi']:.0f}",
           f"• Fiyat günlük SMA200'ün {'ÜSTÜNDE' if tg_['sma200'] and a['fiyat'] > tg_['sma200'] else 'ALTINDA'}"
           f" ({f(tg_['sma200'])})", "",
           "2️⃣ Kilit seviyeler (4s bölgeler, dokunma sayısı):"]
    sat.append("• Direnç: " + (", ".join(f"{f(p_)} ({n}x)" for p_, n in a["direnc"]) or "yakında yok"))
    sat.append("• Destek: " + (", ".join(f"{f(p_)} ({n}x)" for p_, n in a["destek"]) or "yakında yok"))
    pv, fb = a["pivot"], a["fib"]
    sat += [f"• Dün: yüksek {f(pv['dun_yuksek'])} / düşük {f(pv['dun_dusuk'])}",
            f"• Pivot {f(pv['P'])} • R1 {f(pv['R1'])} • S1 {f(pv['S1'])}",
            f"• Fibonacci ({fb['yon']} salınım {f(fb['lo'])}–{f(fb['hi'])}): 38.2% {f(fb['382'])} • 50% {f(fb['500'])}"
            f" • 61.8% {f(fb['618'])}",
            f"• Yuvarlak rakam: {f(a['yuvarlak'])}", "", "3️⃣ Mum ve momentum:"]
    sat.append(f"• Son 4s mum: {a['mum4'] or 'belirgin formasyon yok'} • Son günlük: {a['mum1g'] or 'belirgin yok'}")
    if a["uyumsuzluk"]:
        sat.append(f"• {a['uyumsuzluk']}")
    olaylar = uzman.takvim(_para_birimleri(sembol))
    sat += ["", "4️⃣ Haber takvimi (48 saat, " + "/".join(sorted(_para_birimleri(sembol))) + "):"]
    if olaylar:
        for e in olaylar[:6]:
            z = e["zaman"].astimezone().strftime("%d.%m %H:%M")
            sat.append(f"• {'🔴' if e['impact'] == 'High' else '🟠'} {z} {e['country']} {e['title']}"
                       + (f" (beklenti {e['forecast']})" if e.get("forecast") else ""))
        if any(e["impact"] == "High" for e in olaylar):
            sat.append("  ⚠️ Yüksek etkili veri öncesi/sonrası sert hareket ve stop kayması olabilir.")
    else:
        sat.append("• Önemli veri yok (ya da takvim alınamadı)")
    kur = kurumsal_satirlari(sembol)
    if kur:
        sat += ["", "🏦 Büyük oyuncular ve kalabalık:"] + [f"• {x}" for x in kur]
    sat += ["", f"5️⃣ Sonuç: uyum puanı {a['uyum']:+d} (günlük×2 + 4s + 1s) → {ok[a['egilim']]} eğilim"]
    kald = durum_oku().get("_plan", {}).get("kaldirac", 10)
    dugmeler = []
    sira = ["long", "short"] if a["egilim"] >= 0 else ["short", "long"]  # ana senaryo önce
    for anahtar in sira:
        sc = a["senaryolar"][anahtar]
        yad = "LONG" if anahtar == "long" else "SHORT"
        renk = "🟢" if anahtar == "long" else "🟣"
        if sc["aktif"]:
            kosul = "ANA SENARYO • zaman dilimleri uyumlu, giriş ŞİMDİ"
        elif sc["tetik"]:
            kosul = f"bekleyen • {f(sc['tetik'])} {'üstünde' if anahtar == 'long' else 'altında'} 4s kapanış olursa"
        else:
            kosul = "bekleyen • yakında tetik seviyesi yok"
        sat += ["", f"{renk} {yad} senaryosu — {kosul}",
                f"   Giriş {f(sc['giris'])} • Stop {f(sc['stop'])} (%{sc['risk_yuzde'] * 100:.2f})",
                f"   Hedef 1 {f(sc['hedef1'])} (1:{sc['rr1']:.1f}) • Hedef 2 {f(sc['hedef2'])} (1:{sc['rr2']:.1f})"]
        if sc["risk_yuzde"] > 0:
            dugmeler.append((f"⚡ {renk} {yad} planı (100$ risk)",
                             f"/plan {sembol} {100 / sc['risk_yuzde']:.0f} {kald:g} {100 * sc['rr2']:.0f} 100 {anahtar}"))
    sat += ["", "📌 Yönetim: Hedef 1'de yarısını kapat, stopu girişe çek; kalanı Hedef 2'ye.",
            "   Bekleyen senaryoda tetik kapanışı gelmeden girme. İşlem başı hesabın %1–2'si riske."]
    if not a["senaryo"]:
        sat.append("   Zaman dilimleri uyumsuz → profesyonel yaklaşım: tetik seviyelerinden birinin kırılmasını bekle.")
    if a["senaryo"]:
        dugmeler.append(("📌 Ana senaryoyu takip et", f"/takip {sembol}"))
    dugmeler += [("🤖 Yapay zekâ yorumu", f"/uzmanyz {sembol}"), ("🔄 Yenile", f"/uzman {sembol}")]
    dugme = satir_dugmeler(dugmeler, 2)
    sat += ["", UZMAN_TEST[tur(sembol)], "Bot işlem açmaz; yatırım tavsiyesi değildir."]
    return "\n".join(sat), dugme


ARASTIRMA_GRUPLARI = {
    "almanya": ("🇩🇪 DAX 40 hisseleri", "DAX"), "bist": ("🇹🇷 BIST hisseleri", "BIST100"),
    "abd": ("🇺🇸 ABD büyük hisseler", "S&P500"), "kripto": ("₿ Binance büyük coinler (40)", "BTC"),
    "forex": ("💱 Forex çiftleri", None),
}


def arastirma_sembolleri(grup: str) -> list[str]:
    if grup == "kripto":
        coinler = evren.binance_coinler()
        BINANCE_SET.update(c for c, _ in coinler)
        return [c for c, _ in coinler[:40]]
    if grup == "bist":  # uzman araştırması sembol başına 3 veri çeker: en likit BIST 50 ile sınırlı
        return list(evren.BIST)
    return list(evren.GRUPLAR[grup][1])


def arastirma_mesaji(grup: str) -> tuple[str, dict | None]:
    ad, kiyas_ad = ARASTIRMA_GRUPLARI[grup]
    semboller = arastirma_sembolleri(grup)
    sonuc = piyasa_arastirma.arastir(semboller, uzman_mumlari, piyasa_arastirma.KIYAS[grup])
    longlar, shortlar = piyasa_arastirma.en_iyiler(sonuc)
    gor = lambda s_: s_.replace(".DE", "")
    sat = [f"🔬 Piyasa araştırması — {ad}", f"{len(sonuc)}/{len(semboller)} sembol uzman analizinden geçti "
           f"(günlük→4s→1s uyum, {'göreceli güç: ' + kiyas_ad + ' karşısında, ' if kiyas_ad else ''}ADX, R:R).", ""]

    def satirlar(lst, anahtar):
        renk, yad = ("🟢", "LONG") if anahtar == "long" else ("🟣", "SHORT")
        out = [f"{renk} EN İYİ {yad} ADAYLARI:"]
        if not lst:
            out.append("   yok (eşiği geçen aday çıkmadı)")
        for x in lst:
            sc = x["a"]["senaryolar"][anahtar]
            sym = x["sembol"]
            rs = f" • {kiyas_ad} karşısında {x['rs'] * 100:+.0f}%" if kiyas_ad else f" • 3 ay {x['getiri3a'] * 100:+.0f}%"
            ne_zaman = "şimdi" if sc["aktif"] or not sc["tetik"] else f"{fy(sym, sc['tetik'])} {'üstü' if anahtar == 'long' else 'altı'} kapanışta"
            out += [f"{renk} {gor(sym)} — puan {x[anahtar + '_puan']:.1f} • uyum {x['a']['uyum']:+d}{rs}",
                    f"   Giriş {fy(sym, sc['giris'])} ({ne_zaman}) • Stop {fy(sym, sc['stop'])} • "
                    f"H1 {fy(sym, sc['hedef1'])} (1:{sc['rr1']:.1f}) • H2 {fy(sym, sc['hedef2'])}"]
        return out

    sat += satirlar(longlar, "long") + [""] + satirlar(shortlar, "short")
    if grup == "bist":
        sat += ["", "ℹ️ BIST'te açığa satış çoğu bireysel yatırımcı için kısıtlı: 🟣 listesini 'zayıf, uzak dur' diye oku."]
    trendde = sum(1 for x in sonuc if x["a"]["gunluk"]["yon"] == 1)
    sat += ["", f"Genel tablo: {trendde}/{len(sonuc)} sembol günlükte yükselişte.",
            "Puan = uyum + göreceli güç + trend gücü + R:R. Bu sıralamanın kanıtlanmış avantajı yok;",
            "hisselerde trend kuralları al-tuttan az kazandırdı, forexte uzman yöntemi 10 dönemin 3'ünde kârlı.",
            "Ayrıntı ve grafik için adaya dokun. Bot işlem açmaz; yatırım tavsiyesi değildir."]
    secim = [(f"🟢 {gor(x['sembol'])}", f"/uzman {x['sembol']}") for x in longlar] + \
            [(f"🟣 {gor(x['sembol'])}", f"/uzman {x['sembol']}") for x in shortlar]
    return "\n".join(sat), (satir_dugmeler(secim, 3) if secim else None)


UZMAN_TARAMA_COIN = ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "AVAX", "LINK", "SUI"]


def uzman_tarama(pairs: list[str]) -> list[tuple[str, dict]]:
    from concurrent.futures import ThreadPoolExecutor
    semboller = list(dict.fromkeys(pairs + evren.FOREX + UZMAN_TARAMA_COIN))

    def tek(sym):
        try:
            return sym, uzman_verisi(sym)[0]
        except Exception:
            return sym, None
    with ThreadPoolExecutor(max_workers=6) as ex:
        return [(s_, a) for s_, a in ex.map(tek, semboller) if a]


def uzman_tarama_mesaji(sonuc: list[tuple[str, dict]]) -> tuple[str, dict | None]:
    senaryolu = sorted([x for x in sonuc if x[1]["senaryo"]], key=lambda x: -abs(x[1]["uyum"]))
    sat = [f"🧠 Uzman taraması — {len(sonuc)} sembol, {len(senaryolu)} senaryo", ""]
    for sym, a in senaryolu:
        sc = a["senaryo"]
        sat.append(f"{'🟢 LONG ' if sc['yon'] == 1 else '🟣 SHORT'} {sym:7} uyum {a['uyum']:+d} • stop {fy(sym, sc['stop'])}"
                   f" • H1 {fy(sym, sc['hedef1'])} (1:{sc['rr1']:.1f})")
    if not senaryolu:
        sat.append("Hiçbir sembolde zaman dilimleri uyumlu değil → profesyonel cevap: bekle.")
    kararsiz = [sym for sym, a in sonuc if not a["senaryo"]]
    sat += ["", f"🟡 Uyumsuz/kararsız ({len(kararsiz)}): " + ", ".join(kararsiz[:30]),
            "Forexte yöntemin kanıtlanmış avantajı yok; senaryo bir harita, garanti değil. Ayrıntı için dokun."]
    dugme = satir_dugmeler([(f"{'🟢' if a['senaryo']['yon'] == 1 else '🟣'} {sym}", f"/uzman {sym}")
                            for sym, a in senaryolu[:12]], 3) if senaryolu else None
    return "\n".join(sat), dugme


def senaryo_kaydet(sembol: str, a: dict, kaynak: str) -> dict | None:
    """Açık senaryo yoksa kaydeder; aynı sembol+yönde açık varsa None."""
    sc = a.get("senaryo")
    if not sc:
        return None
    durum = durum_oku()
    liste = durum.setdefault("_senaryolar", [])
    if any(x["sembol"] == sembol and x["yon"] == sc["yon"] and x["durum"] == "acik" for x in liste):
        return None
    kayit = {"no": max((x["no"] for x in liste), default=0) + 1, "sembol": sembol, "yon": sc["yon"],
             "giris": sc["giris"], "stop": sc["stop"], "hedef1": sc["hedef1"], "hedef2": sc["hedef2"],
             "rr1": round(sc["rr1"], 2), "uyum": a["uyum"], "kaynak": kaynak,
             "acilis": datetime.now(timezone.utc).isoformat(timespec="minutes"), "durum": "acik"}
    liste.append(kayit)
    durum_yaz(durum)
    return kayit


def senaryolari_kontrol(tg: Telegram) -> None:
    """Açık senaryoların saatlik mumlarına bakar: önce stop mu (−1R) hedef 1 mi (+rr1 R)? Bildirir."""
    liste = durum_oku().get("_senaryolar", [])
    kapananlar = {}
    for x in liste:
        if x["durum"] != "acik":
            continue
        try:
            acilis = datetime.fromisoformat(x["acilis"])
            if kripto_mu(x["sembol"]):
                m = kapanmis(kaynaklar.binance_mumlar(coin_adi(x["sembol"]), "1h", limit=200), "1h")
            else:
                m = kapanmis(yahoo(x["sembol"], "1h", "1mo"), "1h")
        except Exception:
            continue
        sonuc = None
        for mm in m:
            if mm["t"] <= acilis:
                continue
            stop_oldu = mm["l"] <= x["stop"] if x["yon"] == 1 else mm["h"] >= x["stop"]
            hedef_oldu = mm["h"] >= x["hedef1"] if x["yon"] == 1 else mm["l"] <= x["hedef1"]
            if stop_oldu:  # aynı mumda ikisi = stop (temkinli)
                sonuc = ("stop", -1.0)
                break
            if hedef_oldu:
                sonuc = ("hedef", x["rr1"])
                break
        if not sonuc and m and datetime.now(timezone.utc) - acilis > timedelta(days=SENARYO_OMRU_GUN):
            risk = abs(x["giris"] - x["stop"])
            sonuc = ("sure", round(x["yon"] * (m[-1]["c"] - x["giris"]) / risk, 2) if risk else 0.0)
        if sonuc:
            kapananlar[x["no"]] = sonuc
            ikon = {"hedef": "🎯", "stop": "🛑", "sure": "⌛"}[sonuc[0]]
            ad = {"hedef": "Hedef 1'e ulaştı", "stop": "stop oldu",
                  "sure": f"{SENARYO_OMRU_GUN} günde sonuçlanmadı, kapandı"}[sonuc[0]]
            tg.gonder(f"{ikon} Senaryo #{x['no']} {x['sembol']} {'LONG' if x['yon'] == 1 else 'SHORT'}: {ad} ({sonuc[1]:+.1f}R)\n"
                      "Uzman karnesi: /uzmankarne")
    if kapananlar:
        d = durum_oku()  # arada başka kayıt eklenmiş olabilir: güncel listeye işle
        for x in d.get("_senaryolar", []):
            if x["no"] in kapananlar:
                x.update(durum=kapananlar[x["no"]][0], r=kapananlar[x["no"]][1],
                         kapanis=datetime.now(timezone.utc).isoformat(timespec="minutes"))
        durum_yaz(d)


def uzman_karne_mesaji() -> str:
    liste = durum_oku().get("_senaryolar", [])
    if not liste:
        return ("📋 Uzman karnesi boş. Senaryolar 📌 Takip et düğmesiyle ya da saatlik otomatik uzman alarmıyla eklenir;\n"
                "bot her birini izleyip Hedef 1 (+R) veya stop (−1R) olunca kaydeder.")
    kapali = [x for x in liste if x["durum"] != "acik"]
    acik = [x for x in liste if x["durum"] == "acik"]
    sat = ["📋 Uzman karnesi (canlı, maliyet hariç, R = riske edilen birim)"]
    if kapali:
        kazanan = [x for x in kapali if x["r"] > 0]
        toplam = sum(x["r"] for x in kapali)
        sat.append(f"Kapanan {len(kapali)} • isabet %{len(kazanan) / len(kapali) * 100:.0f} • toplam {toplam:+.1f}R"
                   f" • işlem başı {toplam / len(kapali):+.2f}R")
        sat.append(f"(Her işleme 100$ riskle girseydin: toplam {toplam * 100:+,.0f}$)")
        for x in kapali[-8:]:
            sat.append(f"  {'✅' if x['r'] > 0 else '❌'} #{x['no']} {x['sembol']} {'L' if x['yon'] == 1 else 'S'} {x['r']:+.1f}R ({x['durum']})")
    if acik:
        sat.append(f"\nAçık {len(acik)}:")
        for x in acik[-8:]:
            sat.append(f"  ⏳ #{x['no']} {x['sembol']} {'LONG' if x['yon'] == 1 else 'SHORT'} giriş {fy(x['sembol'], x['giris'])}"
                       f" • stop {fy(x['sembol'], x['stop'])} • H1 {fy(x['sembol'], x['hedef1'])}")
    sat.append("\nAz sayıda işlemle karne yanıltıcı olabilir; en az 30–50 senaryo sonra anlam kazanır.")
    return "\n".join(sat)


def uzman_alarm(tg: Telegram, pairs: list[str]) -> None:
    """Saatlik: ana listede yeni senaryo oluştuysa (eğilim 0 → ±1) bildir ve takibe al. İlk görüşte bildirmez."""
    durum = durum_oku()
    if durum.get("_uzman_bildirim", True) is False:
        return
    onceki = durum.get("_uzman_egilim", {})
    yeni_egilim = {}
    for sym in pairs:
        try:
            a, _ = uzman_verisi(sym)
        except Exception:
            continue
        yeni_egilim[sym] = a["egilim"]
        if a["egilim"] and sym in onceki and onceki[sym] != a["egilim"]:
            kayit = senaryo_kaydet(sym, a, "otomatik")
            if kayit:
                sc = a["senaryo"]
                tg.gonder(f"🧠 Yeni uzman senaryosu #{kayit['no']}: {sym} {'🟢 LONG' if sc['yon'] == 1 else '🟣 SHORT'}"
                          f" (uyum {a['uyum']:+d})\nGiriş {fy(sym, sc['giris'])} • stop {fy(sym, sc['stop'])} • "
                          f"H1 {fy(sym, sc['hedef1'])} (1:{sc['rr1']:.1f})\nTakipte; sonuç gelince haber veririm.",
                          satir_dugmeler([("🧠 Ayrıntı + grafik", f"/uzman {sym}")]))
    d = durum_oku()
    d["_uzman_egilim"] = {**onceki, **yeni_egilim}
    durum_yaz(d)


KALDIRACLAR = (1, 2, 3, 5, 10, 20, 100)
_TUM_ONBELLEK: dict = {"zaman": 0.0, "sonuc": {}}
_SON_GENIS: dict = {"metin": ""}


# ================================================================ kasaya göre işlem büyüklüğü

KASA_RISK = 0.01  # işlem başına kasanın %1'i (testlerde kullanılan kaldıraçsız risk büyüklüğü)


def kasa_sermaye() -> tuple[float, str] | None:
    """/nakit ile girilen sermaye (önce USD)."""
    try:
        nakit = kasa.yukle().get("nakit", {})
    except Exception:
        return None
    for para in ("USD", "USDT", "EUR", "TRY"):
        if nakit.get(para):
            return float(nakit[para]), para
    return next(((float(v), k) for k, v in nakit.items() if v), None)


def boyut_satiri(fiyat: float, stop: float) -> str:
    """Kasanın %1'i riskte: kaldıraçsız ne kadar girilir, stopta ne kaybedilir."""
    risk = (fiyat - stop) / fiyat if fiyat else 0
    km = kasa_sermaye()
    if risk <= 0:
        return ""
    if not km:
        return "💵 Ne kadar gireyim? Kasanı bir kez gir (örn. /nakit 1000 USD), her fırsatta hesaplarım."
    sermaye, para = km
    tutar = min(sermaye * KASA_RISK / risk, sermaye)
    kayip = tutar * risk
    return (f"💵 Kasan {kasa.sayi(sermaye)} {para} → bu işleme en çok {kasa.sayi(tutar)} {para} gir (kaldıraçsız); "
            f"stopta kaybın ~{kasa.sayi(kayip)} {para} (kasanın %{kayip / sermaye * 100:.1f}'i)")


# ================================================================ kısa mesaj + "Devamı" düğmesi

_DEVAM: dict[str, str] = {}
_MISAFIR_ADAY: dict[str, str] = {}
_BOT_ADI: dict = {}


def bot_adresi(tg) -> str:
    if "ad" not in _BOT_ADI:
        try:
            _BOT_ADI["ad"] = tg._api("getMe", {})["result"].get("username", "")
        except Exception:
            return "(bot adı alınamadı)"
    return f"t.me/{_BOT_ADI['ad']}"


def kisa_gonder(tg, metin: str, dugme: dict | None = None, sinir: int = 1100) -> None:
    """Uzun mesajın ilk bölümünü gönderir; kalanı 📄 Devamı düğmesiyle (kullanıcı uzun mesajları sevmiyor)."""
    if len(metin) <= sinir * 1.4 or (dugme and "keyboard" in dugme):
        tg.gonder(metin, dugme)
        return
    kes = metin.rfind("\n\n", 0, sinir)
    if kes < sinir * 0.4:
        kes = metin.rfind("\n", 0, sinir)
    if kes <= 0:
        kes = sinir
    bas, kalan = metin[:kes].rstrip(), metin[kes:].strip()
    no = str(int(time.time() * 1000) % 10 ** 9)
    _DEVAM[no] = kalan
    for eski in list(_DEVAM)[:-40]:
        _DEVAM.pop(eski, None)
    yeni = {"inline_keyboard": [[{"text": "📄 Devamı (ayrıntı)", "callback_data": f"/devam {no}"}]]
            + [list(r) for r in (dugme or {}).get("inline_keyboard", [])]}
    tg.gonder(bas, yeni)

_SON_CANLI_GRAFIK: list = []  # [(gösterilen ad, sembol, kripto mu, vade)]


def kaldirac_blogu(fiyat: float, stop: float) -> list[str]:
    """1x–100x: stop çalışırsa hesabın ne kadarı gider, likidasyon stoptan önce mi?"""
    risk = (fiyat - stop) / fiyat
    parca = []
    for k in KALDIRACLAR:
        likide = (1 / k - strateji.BAKIM_TEMINATI) if k > 1 else None
        if likide is not None and likide <= risk:
            parca.append(f"{k}x ☠️likide(−%{likide * 100:.1f}'de)")
        else:
            parca.append(f"{k}x −%{min(risk * k, 1) * 100:.0f}")
    en_fazla = 0.02 / risk if risk > 0 else 0
    sat = [f"⚖️ Kaldıraç → stopta HESABIN ne kadarı gider (stop fiyatın %{risk * 100:.1f} altında):",
           "   " + " • ".join(parca[:4]), "   " + " • ".join(parca[4:])]
    if en_fazla >= 1:
        sat.append(f"   🛡 Hesabın en fazla %2'sini riske atmak için: en çok {en_fazla:.1f}x")
    else:
        sat.append(f"   🛡 Hesabın en fazla %2'si: kaldıraçsız, sermayenin %{en_fazla * 100:.0f}'i ile al")
    return sat


def tum_piyasa_tara(zorla: bool = False) -> dict[str, dict]:
    """Tüm Binance coinleri + BIST/ABD/Almanya hisseleri (günlük kural). 3 saat önbellek."""
    if not zorla and time.time() - _TUM_ONBELLEK["zaman"] < 3 * 3600 and _TUM_ONBELLEK["sonuc"]:
        return _TUM_ONBELLEK["sonuc"]
    sonuc = {}
    for grup in ("kripto", "bist", "abd", "almanya"):
        try:
            sonuc[grup] = genis_tara(grup)
        except Exception as e:
            print(f"  tarama hatası {grup}: {type(e).__name__}")
    _TUM_ONBELLEK.update(zaman=time.time(), sonuc=sonuc)
    return sonuc


def _test_notu(ad: str, grup: str) -> str:
    if grup == "kripto":
        return ("✅ test edilmiş coin" if coin_adi(ad) in TEST_EDILEN_COINLER
                else "⚠️ bu coinde test yok (altcoin testi: 10/15 kârlı, düşüşler %55–100)")
    return "ℹ️ hisse/endeks: kural düşüşü azaltır ama al-tutu geçemedi (risk göstergesi)"


def _adaylar(son_sonuc: list[dict], tum: dict[str, dict] | None) -> list[dict]:
    out, gorulen = [], set()
    for s_ in son_sonuc:
        if "hata" in s_ or tur(s_["pair"]) == "forex":
            continue
        for vade in ("uzun", "orta"):
            a = s_["vadeler"][vade]
            grup = "kripto" if kripto_mu(s_["pair"]) else "endeks"
            out.append({"ad": s_["pair"], "vade": vade, "durum": a["durum"], "fiyat": s_["fiyat"], "stop": a.get("stop"),
                        "sma": a.get("sma200"), "bekle_zirve": a.get("bekle_zirve"), "neden": a.get("neden", ""),
                        "rsi": a.get("rsi"), "adx": a.get("adx"), "gun": a.get("gun"), "etiket": a["etiket"],
                        "grup": grup, "listede": True, "sembol": s_["pair"], "kripto": None, "izlemede": False})
            gorulen.add(coin_adi(s_["pair"]) if kripto_mu(s_["pair"]) else s_["pair"])
    for grup, liste in (tum or {}).items():
        for ad, v in liste.items():
            if ad in gorulen:
                continue
            for vade in ("uzun", "orta"):
                d = v.get(f"{vade}_d") or {}
                out.append({"ad": ad, "vade": vade, "durum": v[vade], "fiyat": v["fiyat"], "stop": d.get("stop"),
                            "sma": d.get("sma"), "bekle_zirve": d.get("bekle_zirve"), "neden": d.get("neden", ""),
                            "rsi": d.get("rsi"), "adx": d.get("adx"), "gun": d.get("gun"), "etiket": "1g",
                            "grup": grup, "listede": False, "sembol": v.get("sembol", ad), "kripto": v.get("kripto"),
                            "izlemede": v.get("izlemede", False) or v.get("dusuk_hacim", False)})
    return out


def _firsat_blogu(x: dict) -> list[str]:
    ad, f, stop, sma = x["ad"], x["fiyat"], x["stop"], x["sma"]
    ayar = strateji.KRIPTO_VADELER[x["vade"]]
    fx = lambda y: fy(ad, y) if x["listede"] else kasa.sayi(y)
    risk = (f - stop) / f
    gun = x.get("gun")
    ne_zaman = (f"AL {gun} gün önce geldi" if gun is not None and gun < 400 else "uzun süredir alımda")
    sat = [f"{'🆕 ' if gun is not None and gun <= 3 else ''}🟢 {ad}{' ⚠️riskli' if x['izlemede'] else ''} — "
           f"{strateji.VADE_AD[x['vade']]} ({x['etiket']}) • {ne_zaman}"]
    if sma:
        uz = f / sma - 1
        if uz > ayar["stop"] * 0.6:
            sat.append(f"   ⚠️ Fiyat ortalamanın %{uz * 100:.0f} üstünde: geç kalınmış olabilir, "
                       f"daha ucuz bölge {fx(max(sma, stop))} – {fx(f)}")
        else:
            sat.append(f"   ✅ Fiyat ortalamaya yakın (%{uz * 100:.0f} üstünde): alım için makul bölge")
    sat += ["✅ LONG TALİMATI",
            f"  1️⃣ AL (long aç): ~{fx(f)}",
            f"  2️⃣ STOP koy: {fx(stop)} (−%{risk * 100:.1f}) → buraya inerse SAT, zarar kes",
            f"  3️⃣ Stopu her gün yukarı taşı (zirve −%{ayar['stop'] * 100:.0f}). Örn. fiyat {fx(f * 1.2)} olursa stop {fx(f * 1.2 * (1 - ayar['stop']))}",
            f"  4️⃣ 🔴 SAT sinyali gelince kapat" + ("" if x["listede"] else " (bildirim için 👁 İzle'ye bas)"),
            f"  🎯 İsteğe bağlı ilk kâr al (2R): {fx(f + 2 * (f - stop))} (+%{2 * risk * 100:.1f}) — test edilmedi"]
    if boyut_satiri(f, stop):
        sat.append("  " + boyut_satiri(f, stop))
    sat += kaldirac_blogu(f, stop)
    bilgi = []
    if x.get("neden"):
        bilgi.append(x["neden"])
    if x.get("rsi") is not None:
        bilgi.append(f"RSI {x['rsi']:.0f}" + (" aşırı alım" if x["rsi"] > 70 else ""))
    if x.get("adx") is not None:
        bilgi.append(f"ADX {x['adx']:.0f}" + (" güçlü trend" if x["adx"] >= 25 else " zayıf trend"))
    sat.append("📝 " + " • ".join(bilgi))
    sat.append("   " + _test_notu(ad, x["grup"]))
    return sat


def canli_firsat_mesaji(son_sonuc: list[dict], tum: dict[str, dict] | None = None) -> tuple[str, dict | None]:
    """Kuralın şu an AL dediği semboller: net LONG talimatı, stop, kaldıraç tablosu.
    Alımda olmayanlar için AL gelecek seviye. tum verilirse tüm coin/hisse taraması da eklenir."""
    global _SON_CANLI_GRAFIK
    simdi = datetime.now()
    adaylar = _adaylar(son_sonuc, tum)
    alimda = [x for x in adaylar if x["durum"] == "LONG" and x["stop"] and x["fiyat"] > x["stop"]]
    # Aynı sembolün iki vadesi alımdaysa daha sık işlem yapan orta vadeyi değil, uzun vadeyi (ana sinyal) öne al
    alimda.sort(key=lambda x: ((x["gun"] if x["gun"] is not None else 999) > 5, not x["listede"],
                               x["vade"] != "uzun", x["gun"] if x["gun"] is not None else 999))
    bekleyen = []
    for x in adaylar:
        if x["durum"] == "NAKİT" and x["sma"]:
            giris = max(x["sma"], x["bekle_zirve"] or 0)
            if giris > x["fiyat"]:
                bekleyen.append((giris / x["fiyat"] - 1, x, giris))
    bekleyen.sort(key=lambda t: t[0])
    kapsam = (f"ana liste + {sum(len(v) for v in tum.values())} coin/hisse" if tum else "ana liste")
    sat = [f"🎯 CANLI FIRSATLAR — {simdi:%d.%m %H:%M} ({kapsam})",
           "Kurala göre: nereden AL, nerede SAT (stop), kaldıraçla ne riske girersin.", ""]
    gosterilen = alimda[:8] if tum else alimda[:6]
    if gosterilen:
        sat.append(f"🟢 KURAL ŞU AN ALIMDA: {len(alimda)} fırsat" + (f" (ilk {len(gosterilen)} ayrıntılı)" if len(alimda) > len(gosterilen) else ""))
        for x in gosterilen:
            sat += [""] + _firsat_blogu(x)
        kalan = alimda[len(gosterilen):]
        if kalan:
            sat += ["", "Diğer alımdakiler: " + ", ".join(f"{x['ad']}({x['vade'][0]})" for x in kalan[:40])]
    else:
        sat.append("🟡 Şu an kuralın AL dediği sembol yok. Beklemek de bir karardır.")
    if bekleyen:
        sat += ["", "🟡 YAKINDA AL GELEBİLECEKLER (bu seviyenin üstünde günlük kapanış → AL):"]
        for uzak, x, giris in bekleyen[:8]:
            fx = fy(x["ad"], giris) if x["listede"] else kasa.sayi(giris)
            sat.append(f"• {x['ad']} {strateji.VADE_AD[x['vade']].lower()}: {fx} (%{uzak * 100:.1f} uzakta)")
    sat += ["", "ℹ️ NASIL OKUNUR",
            "🟢 AL = long aç • 🔴 SAT = stop seviyesi, altına inerse kapat • 💰 kâr: stop yükseldikçe korunur",
            "☠️ likide = stop çalışmadan hesap sıfırlanır. Testlerde 5x ve üstü coinlerde hesabı sıfırladı;",
            "10x+ her coin/dönemde likide oldu. 20x/100x bu kuralla uyumlu değil.",
            "Uzun vade ana sinyal • kripto testinde orta ve uzun vade tüm dönemlerde kârlıydı, ama işlemlerin",
            "çoğu küçük zararla kapanır; kazancı birkaç büyük trend getirir. Bot işlem açmaz; tavsiye değildir."]
    _SON_CANLI_GRAFIK = [(x["ad"], x["sembol"], x["kripto"], x["vade"]) for x in gosterilen[:2]] or \
                        [(x["ad"], x["sembol"], x["kripto"], x["vade"]) for _, x, _ in bekleyen[:1]]
    secenek = []
    for x in gosterilen[:4]:
        tam = x["ad"] if x["listede"] or x["kripto"] else x["sembol"]  # BAS → BAS.DE, TAVHL → TAVHL.IS
        secenek.append((f"📈 {x['ad']} grafik", f"/grafik {tam} {x['vade']}"))
        secenek.append((f"👁 {x['ad']} izle", f"/izle {tam}") if not x["listede"] else (f"⚡ {x['ad']} planı", f"/plan {x['ad']}"))
    if not tum:
        secenek.append(("🌐 Tüm coin + hisseleri tara", "/canli tum"))
    return "\n".join(sat), (satir_dugmeler(secenek, 2) if secenek else None)


def grafik_gonder(tg, ad: str, vade: str = "uzun", sembol: str | None = None, kripto: bool | None = None) -> bool:
    """Kural grafiği (mum + ortalama + geçmiş AL/SAT + seviyeler) gönderir."""
    try:
        if kripto is None:
            m = mumlar_al(ad)[0]["1d"]
        elif kripto:
            m = kapanmis(kaynaklar.binance_mumlar(sembol or ad, "1d"), "1d")
        else:
            m = kapanmis(yahoo(sembol or ad, "1d", "2y"), "1d")
    except Exception as e:
        tg.gonder(f"❗ {ad}: grafik verisi alınamadı ({type(e).__name__}).")
        return False
    ayar = strateji.KRIPTO_VADELER[vade]
    baslik = f"{ad} — {strateji.VADE_AD[vade]} (günlük) • kural: SMA{ayar['sma_n']} + %{ayar['stop'] * 100:.0f} iz süren stop"
    r = grafik.kural_grafigi(m, baslik, ayar["stop"], ayar["sma_n"], gun=150)
    url = grafik.url_olustur(r["ayar"])
    sv = r["seviye"]
    f = lambda y: kasa.sayi(y)
    if sv["durum"] == "LONG":
        alt = f"🟢 {ad} ALIMDA • AL ~{f(sv['fiyat'])} • 🔴 STOP {f(sv['stop'])} • 🎯 2R {f(sv['hedef'])}"
    else:
        alt = f"🟡 {ad} BEKLE • fiyat {f(sv['fiyat'])} • AL için {f(sv.get('giris') or 0)} üstünde günlük kapanış"
    alt += "\n▲ yeşil = kuralın geçmiş AL sinyalleri • ▼ kırmızı = SAT sinyalleri"
    if not url or not tg.foto_gonder(url, alt):
        tg.gonder(alt + "\n(grafik şu an çizilemedi)")
        return False
    return True


def en_iyi_firsatlar(son_sonuc: list[dict], tum: dict | None, adet: int = 3) -> list[dict]:
    """Kuralın alımda olduğu, geç kalınmamış (ortalamaya yakın), stopu %15 içinde olan; taze AL önce, sembol başına bir."""
    secilen, gorulen = [], set()
    adaylar = [x for x in _adaylar(son_sonuc, tum)
               if x["durum"] == "LONG" and x["stop"] and x["fiyat"] > x["stop"]
               and (x["fiyat"] - x["stop"]) / x["fiyat"] <= 0.15 and not x["izlemede"]
               and (not x["sma"] or x["fiyat"] / x["sma"] - 1 <= strateji.KRIPTO_VADELER[x["vade"]]["stop"] * 0.6)]
    adaylar.sort(key=lambda x: ((x["gun"] if x["gun"] is not None else 999) > 5, x["vade"] != "uzun",
                                not x["listede"], x["gun"] if x["gun"] is not None else 999))
    for x in adaylar:
        if x["ad"] not in gorulen:
            gorulen.add(x["ad"])
            secilen.append(x)
        if len(secilen) >= adet:
            break
    return secilen


def sabah_ozeti(tg, son_sonuc: list[dict], yayin: bool = True) -> None:
    """Her sabah TEK mesaj: piyasa havası + günün en iyi 3 fırsatı (grafikli); gerisi düğmelerde."""
    try:
        gunluk_genis_ozet(tg, gonder=False)  # yeni sinyalleri kaydeder, tüm piyasa önbelleğini doldurur
    except Exception as e:
        print(f"  geniş özet hatası: {type(e).__name__}")
    tum = _TUM_ONBELLEK["sonuc"] or None
    sat = [f"☀️ Günaydın — {datetime.now():%d.%m.%Y}", ""]
    uzunlar = [s_["vadeler"]["uzun"]["durum"] for s_ in son_sonuc if "hata" not in s_]
    sat.append(f"🚦 Listende: {uzunlar.count('LONG')} 🟢 AL/TUT • {uzunlar.count('NAKİT')} 🟡 BEKLE"
               + (f" • {uzunlar.count('SHORT')} 🟣 SHORT" if uzunlar.count("SHORT") else ""))
    for parca in (lambda: bot_portfoy_ozet(son_sonuc), duyarlilik.kisa_ozet,
                  lambda: portfoy.kisa_ozet(sanal_fiyatlar(son_sonuc))):
        try:
            x = parca()
            if x:
                sat.append(x)
        except Exception:
            pass
    yeni = _SON_GENIS["metin"]
    if yeni:
        n = yeni.count("🟢 AL:") + yeni.count("🔴 SAT/ÇIK:")
        sat.append("🌐 Tüm piyasada yeni sinyal var → 🌐 Yeni sinyaller" if n else "🌐 Tüm piyasada bugün yeni sinyal yok")
    secilen = en_iyi_firsatlar(son_sonuc, tum)
    sat += ["", "🎯 BUGÜNÜN EN İYİ 3 FIRSATI (kurala göre alımda, geç kalınmamış)"]
    if not secilen:
        sat.append("🟡 Bugün uygun fırsat yok. Beklemek de bir karardır.")
    for i, x in enumerate(secilen, 1):
        f, st = x["fiyat"], x["stop"]
        fx = (lambda y, ad=x["ad"]: fy(ad, y)) if x["listede"] else kasa.sayi
        gun = x.get("gun")
        test = ("" if x["grup"] != "kripto" or coin_adi(x["ad"]) in TEST_EDILEN_COINLER else " • ⚠️ test edilmemiş coin")
        sat.append(f"{i}. 🟢 {x['ad']} — {strateji.VADE_AD[x['vade']].lower()}"
                   + (f" • 🆕 AL {gun} gün önce" if gun is not None and gun <= 5 else "") + test)
        sat.append(f"   AL ~{fx(f)} • 🔴 STOP {fx(st)} (−%{(f - st) / f * 100:.1f}) • 🎯 2R {fx(f + 2 * (f - st))}")
        if kasa_sermaye():
            sat.append("   " + boyut_satiri(f, st))
    if secilen and not kasa_sermaye():
        sat += ["", boyut_satiri(secilen[0]["fiyat"], secilen[0]["stop"])]
    sat += ["", "⚠️ 10x ve üstü kaldıraç bu stoplarla stoptan önce likide olur. Bot işlem açmaz; tavsiye değildir."]
    secenek = [("📊 Durum", "/durum"), ("📰 Haberler", "/haber"), ("🌐 Yeni sinyaller", "/yenisinyaller"),
               ("🎯 Tüm fırsatlar", "/canli tum"), ("🛑 Stoplarım", "/stop"), ("📒 Sanal portföy", "/sanal")]
    for x in secilen:
        tam = x["ad"] if x["listede"] or x["kripto"] else x["sembol"]
        secenek.append((f"⚡ {x['ad']} planı", f"/plan {x['ad']}") if x["listede"] or x["kripto"]
                       else (f"👁 {x['ad']} izle", f"/izle {tam}"))
    metin = "\n".join(sat)

    def yolla():
        dugme = [d for d in secenek if not (tg.misafir_mi and d[1].split()[0] not in MISAFIR_KOMUTLAR)]
        tg.gonder(metin, satir_dugmeler(dugme, 3))
        for x in secilen:
            grafik_gonder(tg, x["ad"], x["vade"], x["sembol"], x["kripto"])
    tg.herkese(yolla, "sabah") if yayin else yolla()


def aksam_ozeti_metni(son_sonuc: list[dict], simdi: datetime | None = None) -> str:
    """Akşam özeti: bugün gelen sinyaller, açık işlemlerin durumu, sanal portföy. Yalnızca sahibe (kişisel veri)."""
    simdi = simdi or datetime.now()
    sat = [f"🌙 Akşam özeti — {simdi:%d.%m.%Y}", ""]
    gece = simdi.replace(hour=0, minute=0, second=0, microsecond=0)
    bugun = [k for k in karne.log_oku(LOG_DOSYASI, gun=1) if k["zaman"] >= gece]
    if bugun:
        sat.append(f"📡 Bugün {len(bugun)} yeni sinyal geldi:")
        for k in bugun[-10:]:
            vade = strateji.VADE_AD.get(k["vade"], k["vade"]).lower()
            sat.append(f"   {IKON.get(k['durum'], '•')} {k['zaman']:%H:%M} {k['pair']} {vade}: "
                       f"{EYLEM.get(k['durum'], k['durum'])} @ {fy(k['pair'], k['fiyat'])}")
        if len(bugun) > 10:
            sat.append(f"   … ve {len(bugun) - 10} sinyal daha (/son)")
    else:
        sat.append("📡 Bugün yeni sinyal gelmedi. Sakin bir gün.")
    sat.append("")
    try:
        durumlar = stop_durumlari(son_sonuc)
    except Exception as e:
        print(f"  akşam özeti stop hatası: {type(e).__name__}")
        durumlar = None
    if durumlar is None:
        sat.append("💼 Açık işlemler: veri alınamadı (/stop ile tekrar dene).")
    elif not durumlar:
        sat.append("💼 Açık işlemin yok. İşleme girince kaydet: /al BTC 0.01 60000")
    else:
        ikon = {"tamam": "🟢", "yakin": "⚠️", "altinda": "🔴", "cik": "🔴"}
        sat.append(f"💼 Açık işlemlerin ({len(durumlar)}):")
        for d_ in durumlar:
            if d_.get("hata"):
                sat.append(f"   ❗ {d_['sembol']}: veri alınamadı")
                continue
            f, ort, k = d_["fiyat"], d_["ort"], d_["kaldirac"]
            kz = f" {(f / ort - 1) * k * 100:+.1f}%" if ort else ""
            dolar = f" ({d_['kz']:+,.2f}$)" if d_.get("kz") is not None else ""
            sat.append(f"   {ikon.get(d_['seviye'], '•')} {d_['sembol']} şimdi {fy(d_['sembol'], f)}{kz}{dolar}")
        if any(d_.get("seviye") in ("yakin", "altinda", "cik") for d_ in durumlar if not d_.get("hata")):
            sat.append("   ⚠️ Stopa yakın ya da stopun altında işlem var → /stop")
    try:
        sp = portfoy.kisa_ozet(sanal_fiyatlar(son_sonuc))
        if sp:
            sat += ["", sp]
    except Exception:
        pass
    sat += ["", "Yarın 09:00'da sabah özeti gelecek. İyi geceler. 🌙",
            "Kapatmak için: /aksamozet kapat"]
    return "\n".join(sat)


AKSAM_DUGMELER = [("🛑 Stoplarım", "/stop"), ("📒 Sanal portföy", "/sanal"), ("🕘 Son sinyaller", "/son"),
                  ("📋 Karne", "/karne"), ("📊 Durum", "/durum")]


def aksam_acik_mi() -> bool:
    return not durum_oku().get("_aksam_kapali")


# ================================================================ net sinyal, karne, rapor, otomatik yorum

def sinyal_tablosu(son_sonuc: list[dict]) -> str:
    """Tek bakışta: her sembol için ana (uzun vade) ve orta vade kuralının söylediği."""
    kayitlar = karne.log_oku(LOG_DOSYASI)
    son_degisim = {}
    for k in kayitlar:
        son_degisim[(k["pair"], k["vade"])] = k["zaman"]
    sat = [f"🚦 Sinyaller — {datetime.now():%d.%m %H:%M}", "Ana sinyal = uzun vade • (orta vade)", ""]
    etiket = {"LONG": "🟢 AL / TUT", "SHORT": "🟣 SHORT", "NAKİT": "🟡 BEKLE"}
    for s_ in son_sonuc:
        if "hata" in s_:
            sat.append(f"❗ {s_['pair']}: veri yok")
            continue
        u, o = s_["vadeler"]["uzun"], s_["vadeler"]["orta"]
        z = son_degisim.get((s_["pair"], "uzun"))
        ek = f" • {z:%d.%m}'den beri" if z else ""
        if u["durum"] == "NAKİT" and tur(s_["pair"]) != "forex" and u.get("sma200"):
            uzak = s_["fiyat"] / u["sma200"] - 1
            if uzak < 0:
                ek += f" • 🔻 düşüş trendi, ortalamanın %{-uzak * 100:.0f} altında"
            elif u.get("bekle_zirve"):
                ek += f" • yeniden giriş > {fy(s_['pair'], u['bekle_zirve'])}"
        orta = "" if o["durum"] == u["durum"] else f" ({etiket[o['durum']].split()[0]} orta)"
        sat.append(f"{etiket[u['durum']]:12} {s_['pair']}{orta}{ek}")
    sat += ["", "🟢 AL/TUT: kural alımda • 🟡 BEKLE: alım yok, elindeyse kural sat der • 🔴 SAT: yeni çıkış sinyali",
            "🔻 Düşüş trendinde kural alım yapmaz; testte short eklemek çoğu coinde zarar ettirdi.",
            "Forex bilgi amaçlı • Borsa risk göstergesi • Ayrıntı: 🔍 Detay"]
    return "\n".join(sat)


def canli_karne_mesaji(son_sonuc: list[dict]) -> str:
    guncel = {s_["pair"]: s_["fiyat"] for s_ in son_sonuc if "hata" not in s_}
    islemler = karne.canli_islemler(karne.log_oku(LOG_DOSYASI), guncel)
    if not islemler:
        return ("📋 Canlı karne: henüz tamamlanmış sinyal yok.\n"
                "Bot gönderdiği her AL/SAT sinyalini kaydeder; karne zamanla dolar.")
    sat = ["📋 Canlı sinyal karnesi (botun gerçekten gönderdiği sinyaller)"]
    for vade in ("uzun", "orta", "kisa", "eski"):
        lst = [x for x in islemler if x["vade"] == vade]
        if not lst:
            continue
        o = karne.ozet(lst)
        isabet = f"%{o['isabet'] * 100:.0f}" if o["isabet"] is not None else "-"
        sat.append(f"\n{strateji.VADE_AD.get(vade, 'Eski kayıtlar')}: {o['sayi']} kapanan, {o['acik']} açık"
                   f" • isabet {isabet} • toplam {karne.yuzde(o['toplam'])}")
        for x in lst[-5:]:
            durum = "açık" if x["cikis_t"] is None else f"{x['cikis_t']:%d.%m}"
            sat.append(f"  {'✅' if x['getiri'] > 0 else '❌'} {x['pair']} {'L' if x['yon'] == 1 else 'S'}"
                       f" {x['giris_t']:%d.%m}→{durum} {karne.yuzde(x['getiri'])}")
    sat.append("\nMaliyet ve kaldıraç hariç. Geçmiş sonuç geleceği garanti etmez.")
    return "\n".join(sat)


_GECMIS_ONBELLEK: dict = {}  # (sembol, vade) -> (zaman, özet); 6 saat
GECMIS_ONBELLEK_SN = 6 * 3600


def gecmis_ozet(p_: str, vade: str) -> dict:
    """Kuralın bu sembol ve vadede son veride ürettiği işlemlerin özeti (karne.ozet; maliyet hariç)."""
    anahtar = (p_, vade)
    kayit = _GECMIS_ONBELLEK.get(anahtar)
    if kayit and time.time() - kayit[0] < GECMIS_ONBELLEK_SN:
        return kayit[1]
    tum, _ = mumlar_al(p_)
    interval = strateji.FOREX_VADELER[vade] if tur(p_) == "forex" else strateji.KRIPTO_VADELER[vade]["interval"]
    m = tum[interval]
    if tur(p_) == "forex":
        poz, _ = strateji.forex_pozisyonlar(m, **FOREX_AYAR)
    else:
        ayar = strateji.KRIPTO_VADELER[vade]
        poz, _ = strateji.kripto_pozisyonlar(m, stop=ayar["stop"], sma_n=ayar["sma_n"])
    o = karne.ozet(karne.islemler_cikar(m, poz))
    _GECMIS_ONBELLEK[anahtar] = (time.time(), o)
    return o


def gecmis_zararda(a: dict) -> bool:
    """Akıllı mod için: kural bu sembol+vadede geçmişte en az 5 işlemde toplamda zarar ettiyse True.
    Veri alınamazsa False (emin değilsek sinyali susturmayız)."""
    try:
        o = gecmis_ozet(a["pair"], a["vade"])
    except Exception:
        return False
    return o["sayi"] >= 5 and o["toplam"] <= 0


def akilli_mod_acik() -> bool:
    return not durum_oku().get("_akilli_kapali")


AKILLI_SESSIZ_BASLIK = "🔕 Sessiz sinyal: bu kural burada geçmişte zararda, bildirim çalmadı."


def gecmis_basari_satiri(a: dict) -> str | None:
    """Yeni sinyalin altına: bu kural bu sembolde geçmişte ne yaptı. Veri alınamazsa None."""
    try:
        o = gecmis_ozet(a["pair"], a["vade"])
    except Exception as e:
        print(f"  geçmiş başarı alınamadı {a.get('pair')} {a.get('vade')}: {type(e).__name__}")
        return None
    if not o["sayi"]:
        return "📚 Geçmiş: bu kural bu sembolde son veride hiç işlem üretmedi."
    isabet = f"%{o['isabet'] * 100:.0f}"
    if o["sayi"] < 5:
        yorum = "⚪ az işlem, şans payı yüksek"
    elif o["toplam"] > 0:
        yorum = "✅ kârlı"
    else:
        yorum = "⚠️ zararda, bu sinyale temkinli yaklaş"
    return (f"📚 Geçmiş: bu kural {a['pair']} {strateji.VADE_AD[a['vade']].lower()}de {o['sayi']} işlem • "
            f"isabet {isabet} • toplam {karne.yuzde(o['toplam'])} → {yorum} (maliyet hariç, garanti değil)")


def gecmis_karne_mesaji(pairs: list[str]) -> str:
    sat = ["📚 Geçmiş karne — kuralların son veride ürettiği işlemler (maliyet hariç)",
           "Sembol: işlem • isabet • ort. kazanç / kayıp • toplam", ""]
    for vade in ("uzun", "orta"):
        sat.append(f"— {strateji.VADE_AD[vade]} —")
        for p_ in pairs:
            try:
                o = gecmis_ozet(p_, vade)
                isabet = f"%{o['isabet'] * 100:.0f}" if o["isabet"] is not None else "-"
                sat.append(f"{p_:8} {o['sayi']:>2} işlem • {isabet} • {karne.yuzde(o['ort_kazanc'])} / "
                           f"{karne.yuzde(o['ort_kayip'])} • {karne.yuzde(o['toplam'])}")
            except Exception:
                sat.append(f"{p_:8} veri yok")
        sat.append("")
    sat.append(f"Dönem: kripto ~{1000 - 200} gün, diğerleri ~1.2 yıl (ilk 200 mum ısınma). "
               "Kısa dönem; uzun testler: kripto_test/vade_test.")
    return "\n".join(sat)


def haftalik_rapor(pairs: list[str], son_sonuc: list[dict]) -> str:
    sat = [f"🗓 Haftalık rapor — {datetime.now():%d.%m.%Y}", "", "Piyasalar (7 gün):"]
    degisim = []
    for p_ in pairs:
        try:
            m = kapanmis(yahoo(p_, "1d", "1mo"), "1d")
            eski = gecmis._gecmis_fiyat(m, 7)
            if eski:
                degisim.append((m[-1]["c"] / eski - 1, p_))
        except Exception:
            pass
    for d, p_ in sorted(degisim, reverse=True):
        sat.append(f"  {'🟢' if d >= 0 else '🔴'} {p_:8} {d * 100:+.1f}%")
    hafta = karne.log_oku(LOG_DOSYASI, gun=7)
    sat += ["", f"Bu hafta {len(hafta)} sinyal:"]
    for k in hafta[-12:]:
        sat.append(f"  {k['zaman']:%d.%m} {IKON.get(k['durum'], '•')} {k['pair']} {k['durum']} — "
                   f"{strateji.VADE_AD.get(k['vade'], k['vade'])}")
    guncel = {s_["pair"]: s_["fiyat"] for s_ in son_sonuc if "hata" not in s_}
    o = karne.ozet(karne.canli_islemler(karne.log_oku(LOG_DOSYASI), guncel))
    if o["sayi"] or o["acik"]:
        isabet = f"%{o['isabet'] * 100:.0f}" if o["isabet"] is not None else "-"
        sat += ["", f"Canlı karne (tümü): {o['sayi']} kapanan, {o['acik']} açık, isabet {isabet},"
                    f" toplam {karne.yuzde(o['toplam'])}"]
    k = kasa.yukle()
    if k["islemler"]:
        poz, gerc = kasa.pozisyonlar(k["islemler"])
        sat += ["", f"Kasan: {len(poz)} açık pozisyon, gerçekleşen K/Z "
                    + ", ".join(f"{v:+,.2f} {para}" for para, v in gerc.items()) + " • ayrıntı: 💼 Kasa"]
    try:
        sp = portfoy.kisa_ozet(sanal_fiyatlar(son_sonuc))
        if sp:
            sat += ["", sp + " • ayrıntı: /sanal"]
    except Exception:
        pass
    trendde = [s_["pair"] for s_ in son_sonuc if "hata" not in s_ and s_["vadeler"]["uzun"]["durum"] == "LONG"]
    sat += ["", f"Uzun vade trendde: {', '.join(trendde) if trendde else 'hiçbiri'}",
            f"Bot sağlığı: {SAGLIK['kontrol_sayisi']} kontrol, şu an {len(SAGLIK['son_hatalar'])} veri hatası.",
            "Yatırım tavsiyesi değildir."]
    return "\n".join(sat)


def otomatik_yorum(son_sonuc: list[dict], soru: str = "") -> str:
    """Anahtar gerektirmeyen, kural tabanlı piyasa yorumu (yapay zekâ kapalıyken)."""
    gecerli = [s_ for s_ in son_sonuc if "hata" not in s_]
    sat = ["🧮 Otomatik yorum (yapay zekâ kapalı, kural tabanlı)", ""]
    for t, ad in (("kripto", "Kripto"), ("endeks", "Borsa/emtia"), ("forex", "Forex")):
        grup = [s_ for s_ in gecerli if tur(s_["pair"]) == t]
        if not grup:
            continue
        uzun = [s_["pair"] for s_ in grup if s_["vadeler"]["uzun"]["durum"] != "NAKİT"]
        kisa = [s_["pair"] for s_ in grup if s_["vadeler"]["kisa"]["durum"] != "NAKİT"]
        if t == "forex":  # forexte long/short iki yön de olur; "güçlü/zayıf" anlamsız
            yonler = [f"{s_['pair']} {s_['vadeler']['uzun']['durum']}" for s_ in grup if s_["vadeler"]["uzun"]["durum"] != "NAKİT"]
            sat.append(f"• Forex (bilgi amaçlı): uzun vade yönleri: {', '.join(yonler) or 'sinyal yok'}.")
            continue
        genel = ("güçlü" if len(uzun) > len(grup) / 2 else "zayıf" if not uzun else "karışık")
        sat.append(f"• {ad}: genel görünüm {genel}. Uzun vadede pozisyonda: {', '.join(uzun) or 'yok'}."
                   + (f" Kısa vadede hareket: {', '.join(kisa)}." if kisa else ""))
    uzak = []
    for s_ in gecerli:
        u = s_["vadeler"]["uzun"]
        if u.get("sma200"):
            uzak.append((s_["fiyat"] / u["sma200"] - 1, s_["pair"]))
    if uzak:
        uzak.sort()
        sat.append(f"• Ortalamaya (SMA200) göre en zayıf: {uzak[0][1]} {uzak[0][0] * 100:+.0f}%,"
                   f" en güçlü: {uzak[-1][1]} {uzak[-1][0] * 100:+.0f}%.")
    son24 = karne.log_oku(LOG_DOSYASI, gun=1)
    sat.append(f"• Son 24 saatte {len(son24)} yeni sinyal" + (": " + ", ".join(
        f"{k['pair']} {k['durum']}" for k in son24[-6:]) if son24 else "."))
    try:
        h = kaynaklar.konu_haberleri("global", 3) + kaynaklar.konu_haberleri("turkiye", 2)
        sat += ["", "Öne çıkan başlıklar:"] + [f"• {x['baslik']} ({x['kaynak']})" for x in h]
    except Exception:
        pass
    sat += ["", "Kurallara göre: trend dışındaki piyasalarda alım yok; trenddekilerde stop seviyelerini izle.",
            "Yatırım tavsiyesi değildir.",
            "Daha akıllı yorum için yapay zekâ anahtarı ekle: /anahtar"]
    return "\n".join(sat)


def yz_tercih() -> str | None:
    return durum_oku().get("_yz") or os.environ.get("YZ_SAGLAYICI") or None


def yz_adi() -> str:
    return yz.saglayici_adi(yz_tercih())


def yz_secim_mesaji(arg: str) -> tuple[str, dict | None]:
    mevcut = yz.mevcutlar()
    if arg:
        secim = arg.split()[0].lower()
        if secim not in mevcut:
            return (f"❗ {secim} için anahtar yok. Eklemek için: /anahtar", None)
        durum = durum_oku()
        durum["_yz"] = secim
        durum_yaz(durum)
        return (f"✅ Yapay zekâ: {yz.AD[secim]}", None)
    sat = [f"🤖 Şu an: {yz_adi()}", "", "Anahtarı olanlar:"]
    sat += [f"• {yz.AD[m]}" for m in mevcut] or ["• yok — kural tabanlı yorum kullanılıyor (ücretsiz)"]
    sat.append("\nAnahtar eklemek için: 🔑 /anahtar")
    return ("\n".join(sat), satir_dugmeler([(yz.AD[m].split(" (")[0], f"/yzsec {m}") for m in mevcut], 3)
            if mevcut else None)


ENV_DOSYASI = Path.home() / ".forexbot.env"
ANAHTAR_DEGISKEN = {"grok": "XAI_API_KEY", "gemini": "GEMINI_API_KEY", "claude": "ANTHROPIC_API_KEY"}
BEKLEYEN_ANAHTAR: dict = {}  # {"saglayici": ..., "zaman": ...} — sıradaki düz mesaj anahtar kabul edilir


def env_yaz(degerler: dict[str, str | None]) -> None:
    """~/.forexbot.env içine yazar (eski satırı değiştirir; None = siler) ve çalışan bota hemen yükler."""
    try:
        satirlar = ENV_DOSYASI.read_text().splitlines()
    except FileNotFoundError:
        satirlar = []
    satirlar = [x for x in satirlar if not any(x.strip().startswith(f"export {d}=") for d in degerler)]
    for degisken, deger in degerler.items():
        if deger is None:
            os.environ.pop(degisken, None)
        else:
            satirlar.append(f'export {degisken}="{deger}"')
            os.environ[degisken] = deger
    ENV_DOSYASI.write_text("\n".join(satirlar) + "\n")
    os.chmod(ENV_DOSYASI, 0o600)


def anahtar_kaydet(saglayici: str, anahtar: str) -> None:
    env_yaz({ANAHTAR_DEGISKEN[saglayici]: anahtar})


def anahtar_bekleniyor() -> bool:
    """/anahtar akışı sıradaki düz mesajı anahtar olarak mı bekliyor (10 dk içinde)?"""
    return bool(BEKLEYEN_ANAHTAR.get("saglayici")) and time.time() - BEKLEYEN_ANAHTAR.get("zaman", 0) <= 600


def anahtara_benziyor(metin: str) -> bool:
    """Boşluksuz uzun karakter dizisi (API anahtarı / token gibi): yapay zekâya gönderilmez."""
    import re
    return bool(re.fullmatch(r"[A-Za-z0-9_\-\.:]{20,300}", metin.strip().strip('"').strip("'")))


def duz_metin_komutu(k: list[str]) -> list[str]:
    """Sahibin düz mesajı: anahtar bekleniyorsa anahtar akışına, değilse /yz sorusuna çevrilir."""
    if k[0] != "__metin" or anahtar_bekleniyor() or len(k) < 2:
        return k
    if anahtara_benziyor(k[1]):
        return ["__anahtar_uyari"]
    return ["/yz", k[1]]


def anahtar_metni_isle(tg: Telegram, metin: str, message_id: str) -> None:
    import re
    sag = BEKLEYEN_ANAHTAR.pop("saglayici", None)
    if not sag or time.time() - BEKLEYEN_ANAHTAR.pop("zaman", 0) > 600:
        BEKLEYEN_ANAHTAR.clear()
        return  # beklenen bir anahtar yoksa düz mesajları yok say
    silindi = tg.mesaj_sil(message_id)  # anahtar sohbette kalmasın
    anahtar = metin.strip().strip('"').strip("'")
    if sag == "binance":
        binance_anahtar_isle(tg, anahtar, silindi)
        return
    if not re.fullmatch(r"[A-Za-z0-9_\-\.]{20,300}", anahtar):
        tg.gonder("❗ Bu bir API anahtarına benzemiyor (boşluk veya özel karakter var). "
                  "Tekrar denemek için: /anahtar")
        return
    anahtar_kaydet(sag, anahtar)
    durum = durum_oku()
    durum["_yz"] = sag
    durum_yaz(durum)
    tg.gonder(f"🔑 {yz.AD[sag]} anahtarı kaydedildi" + (" ve mesajın silindi." if silindi else
              ". ⚠️ Mesajını sohbetten kendin sil.") + "\nDeneniyor...")
    cevap = yz.sor("Çalışıyor musun? Tek kısa cümleyle Türkçe yanıt ver.", tercih=sag, timeout=90)
    if cevap and not any(x in cevap for x in ("geçersiz", "hata", "ulaşılamadı", "kredi yok")):
        tg.gonder(f"✅ {yz.AD[sag]} çalışıyor ve seçildi.\n{cevap}\n\nDene: 🤖 Yapay zekâ düğmesi")
    else:
        tg.gonder(f"❗ Anahtar kaydedildi ama deneme başarısız:\n{cevap}\nYeniden denemek için: /anahtar")


def anahtar_menusu(arg: str) -> tuple[str, dict | None]:
    sec = arg.split()[0].lower() if arg else ""
    if sec == "binance":
        return binance_baglan_menusu()
    if sec in ANAHTAR_DEGISKEN:
        BEKLEYEN_ANAHTAR.update(saglayici=sec, zaman=time.time())
        nereden = {"grok": "console.x.ai → API Keys", "gemini": "aistudio.google.com/apikey → Create API key (ücretsiz)",
                   "claude": "console.anthropic.com → API Keys"}[sec]
        return (f"🔑 {yz.AD[sec]}\nAnahtarı al: {nereden}\n\n"
                "Şimdi anahtarı kopyalayıp BURAYA yapıştır ve gönder (10 dakika içinde).\n"
                "Bot anahtarı kaydeder, mesajını sohbetten siler ve dener.", None)
    mevcut = yz.mevcutlar()
    sat = ["🔑 Hangi yapay zekânın anahtarını ekleyeceksin?", ""]
    for k in ("grok", "gemini", "claude"):
        sat.append(f"{'✅' if k in mevcut else '➕'} {yz.AD[k]}")
    sat.append(f"{'✅' if binance_hesap.bagli_mi() else '➕'} Binance (salt okunur, pozisyonları okur)")
    sat.append("\nAnahtar yalnızca tablette ~/.forexbot.env dosyasına yazılır, GitHub'a gitmez.")
    return ("\n".join(sat), satir_dugmeler([("Grok", "/anahtar grok"), ("Gemini 🆓", "/anahtar gemini"),
                                            ("Claude", "/anahtar claude"), ("🔗 Binance", "/anahtar binance")], 3))


def yz_yanit(soru: str, son_sonuc: list[dict]) -> str:
    cevap = yz.sor(soru, yz_baglami(son_sonuc), tercih=yz_tercih())
    if cevap is None:
        return otomatik_yorum(son_sonuc, soru)
    bas = cevap[:80].lower()
    if any(k in bas for k in ("hatası", "yoğun", "sınırı", "ulaşılamadı", "geçersiz", "yanıtlamadı", "boş yanıt")):
        # Yapay zekâ şu an yanıt veremedi: hata notu + botun kendi kural tabanlı yorumu
        return cevap + "\n\n" + otomatik_yorum(son_sonuc, soru)
    return cevap


# ================================================================ geçmiş analiz, haber, yapay zekâ

def analiz_mesaji(pair: str, veri: dict | None = None) -> str:
    pair = pair.upper().replace("/", "")
    try:
        m = kapanmis(yahoo(pair, "1d", "10y"), "1d")
    except Exception as e:
        return f"❗ {pair}: veri alınamadı ({type(e).__name__}). Örnek: /analiz BTC, /analiz SP500, /analiz EURUSD"
    if len(m) < 260:
        return f"❗ {pair}: yeterli geçmiş veri yok."
    bar_yil = {"kripto": 365, "endeks": 252, "forex": 260}[tur(pair)]
    a = gecmis.gecmis_analiz(m, bar_yil)
    if veri is not None:
        veri.update(m=m, a=a)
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


# ================================================================ sanal portföy, stop hatırlatıcı, taze AL, duyarlılık

TAZE_SAATLER = (8, 12, 16, 20)   # tüm piyasada yeni AL taraması (09:00 geniş özetine ek)
STOP_YAKIN = 0.03             # fiyat stopa %3'ten yakınsa uyar
_TAZE_KILIT = threading.Lock()


def sanal_sinyaller(son_sonuc: list[dict]) -> list[dict]:
    out = []
    for s_ in son_sonuc:
        if "hata" in s_ or tur(s_["pair"]) == "forex":
            continue
        for vade in ("orta", "uzun"):
            a = s_["vadeler"][vade]
            out.append({"sembol": s_["pair"], "vade": vade, "durum": a["durum"], "fiyat": s_["fiyat"],
                        "stop": a.get("stop"), "gun": a.get("gun")})
    return out


def sanal_guncelle(tg, son_sonuc: list[dict]) -> None:
    try:
        olaylar = portfoy.guncelle(sanal_sinyaller(son_sonuc))
    except Exception as e:
        print(f"  sanal portföy hatası: {type(e).__name__}")
        return
    if olaylar:
        tg.gonder("📒 Sanal portföy (gerçek para yok)\n" + "\n".join(olaylar) + "\nAyrıntı: /sanal")


def sanal_fiyatlar(son_sonuc: list[dict]) -> dict[str, float]:
    return {s_["pair"]: s_["fiyat"] for s_ in son_sonuc if "hata" not in s_}


def _acik_longlar() -> dict[str, dict]:
    poz, _ = kasa.pozisyonlar(kasa.yukle()["islemler"])
    return {k: v for k, v in poz.items() if v["miktar"] > 0}


KAYNAK_AD = {"kasa": "", "binance-vadeli": " (Binance vadeli)", "binance-spot": " (Binance spot)"}
SPOT_KUCUK = 10.0             # bundan küçük ($) spot bakiyeler stop listesinde gösterilmez
_ANALIZ_ONBELLEK: dict = {}   # sembol -> (zaman, analiz | None)


def _analiz_onbellekli(sembol: str, harita: dict) -> dict | None:
    """son_sonuc'ta yoksa analiz eder; başarılıyı 5 dk, başarısızı 6 saat saklar."""
    if sembol in harita:
        return harita[sembol]
    z, a = _ANALIZ_ONBELLEK.get(sembol, (0, None))
    if time.time() - z < (300 if a else 6 * 3600):
        return a
    try:
        a = analiz(sembol)
        if "vadeler" not in a:
            a = None
    except Exception:
        a = None
    _ANALIZ_ONBELLEK[sembol] = (time.time(), a)
    return a


def _izlenen_longlar() -> list[dict]:
    """Kasa kayıtlı LONG'lar + (bağlıysa) Binance'teki gerçek LONG'lar."""
    binance = []
    if binance_hesap.bagli_mi():
        try:
            binance = binance_hesap.long_pozisyonlar()
        except Exception as e:
            print(f"  binance okuma hatası: {type(e).__name__}")
    b_semboller = {x["sembol"] for x in binance}  # aynı sembol iki kaynakta varsa Binance esas
    return [{"sembol": s, **p, "kaynak": "kasa"} for s, p in _acik_longlar().items() if s not in b_semboller] + binance


def stop_durumlari(son_sonuc: list[dict]) -> list[dict]:
    """Kasadaki ve Binance'teki açık LONG'lar için kuralın güncel stopları ve uyarı seviyesi."""
    longlar = _izlenen_longlar()
    if not longlar:
        return []
    harita = {s_["pair"]: s_ for s_ in son_sonuc if "hata" not in s_}
    out = []
    for p in longlar:
        sembol, kaynak = p["sembol"], p["kaynak"]
        anahtar = sembol if kaynak == "kasa" else f"{sembol}|{kaynak}"
        a = _analiz_onbellekli(sembol, harita)
        if a is None:
            if kaynak != "binance-spot":  # spotta analiz edilemeyen küçük/garip varlıkları sessizce atla
                out.append({"hata": True, "anahtar": anahtar, **p})
            continue
        if tur(sembol) == "forex":
            continue
        u, o = a["vadeler"]["uzun"], a["vadeler"]["orta"]
        f = p.get("mark") or a["fiyat"]  # vadelide Binance'in işaret fiyatı daha taze
        if kaynak == "binance-spot" and f * p["miktar"] < SPOT_KUCUK:
            continue
        stoplar = [x["stop"] for x in (u, o) if x["durum"] == "LONG" and x.get("stop")]
        aktif_stop = max(stoplar) if stoplar else None
        seviye = "tamam"
        if u["durum"] != "LONG" and o["durum"] != "LONG":
            seviye = "cik"
        elif aktif_stop and f <= aktif_stop:
            seviye = "altinda"
        elif aktif_stop and (f - aktif_stop) / f <= STOP_YAKIN:
            seviye = "yakin"
        k = p.get("kaldirac") or 1.0
        liq = p.get("liq") or (strateji.likidasyon_fiyati(p["ort"], k) if k > 1 and p.get("ort") else None)
        out.append({"sembol": sembol, "fiyat": f, "ort": p.get("ort"), "miktar": p["miktar"], "kaldirac": k,
                    "uzun": u, "orta": o, "stop": aktif_stop, "seviye": seviye, "liq": liq,
                    "kaynak": kaynak, "kz": p.get("kz"), "anahtar": anahtar})
    return out


def stop_mesaji(son_sonuc: list[dict]) -> str:
    durumlar = stop_durumlari(son_sonuc)
    hatalar = binance_hesap.hesap_ozeti()["hatalar"] if binance_hesap.bagli_mi() else {}
    hata_sat = [f"❗ Binance {ad}: {m}" for ad, m in hatalar.items()]
    if not durumlar:
        return "\n".join(["🛑 Stop hatırlatıcı: açık LONG işlemin yok.",
                          "İşleme girince kaydet, bot her gün stopunu hatırlatsın: /al BTC 0.01 60000 (kaldıraçlıysa sonuna 5x)",
                          ("Binance bağlı: açık LONG pozisyon görünmüyor." if binance_hesap.bagli_mi() else
                           "Ya da Binance'i salt okunur bağla, pozisyonların otomatik okunsun: /binance")] + hata_sat)
    sat = [f"🛑 STOPLARIM — {datetime.now():%d.%m %H:%M}", "Açık LONG işlemlerin için kuralın güncel stopları:", ""]
    ikon = {"tamam": "🟢", "yakin": "⚠️", "altinda": "🔴", "cik": "🔴"}
    for d_ in durumlar:
        etiket = KAYNAK_AD.get(d_.get("kaynak", "kasa"), "")
        if d_.get("hata"):
            sat.append(f"❗ {d_['sembol']}{etiket}: veri alınamadı")
            continue
        f, ort, k = d_["fiyat"], d_["ort"], d_["kaldirac"]
        fx = lambda y: fy(d_["sembol"], y)
        if ort:
            kz = (f / ort - 1) * k
            dolar = f", {d_['kz']:+,.2f}$" if d_.get("kz") is not None else ""
            sat.append(f"{ikon[d_['seviye']]} {d_['sembol']}{etiket} • giriş {fx(ort)} → şimdi {fx(f)} ({kz * 100:+.1f}%"
                       + (f", {k:g}x" if k > 1 else "") + dolar + ")")
        else:
            sat.append(f"{ikon[d_['seviye']]} {d_['sembol']}{etiket} • {d_['miktar']:g} adet ≈ {f * d_['miktar']:,.0f}$ "
                       f"• şimdi {fx(f)} (giriş fiyatı bilinmiyor)")
        for vade in ("uzun", "orta"):
            v = d_[vade]
            if v["durum"] == "LONG" and v.get("stop"):
                sat.append(f"   {strateji.VADE_AD[vade]}: STOP {fx(v['stop'])} (fiyatın %{(f - v['stop']) / f * 100:.1f} altı)")
            else:
                sat.append(f"   {strateji.VADE_AD[vade]}: kural ÇIK / BEKLE diyor")
        if d_["seviye"] == "cik":
            sat.append("   🔴 Kural iki vadede de ÇIK diyor: kurala göre bu LONG'u kapat.")
        elif d_["seviye"] == "altinda":
            sat.append("   🔴 Fiyat stopun altında: kurala göre SAT (zararı büyütme).")
        elif d_["seviye"] == "yakin":
            sat.append(f"   ⚠️ Fiyat stopa %{STOP_YAKIN * 100:.0f}'ten yakın: stop emrin borsada duruyor mu kontrol et.")
        else:
            sat.append("   👉 Borsadaki stop emrini en yakın stopa (yukarıdaki en yüksek) taşı.")
        if d_["liq"]:
            once = d_["stop"] and d_["liq"] >= d_["stop"]
            sat.append(f"   💀 Likidasyon ≈ {fx(d_['liq'])}" + (" — STOPTAN ÖNCE geliyor, kaldıracı düşür!" if once else ""))
    sat += ["", "Stop kuralı: zirveden orta vade %10, uzun vade %15 aşağısı; fiyat yükseldikçe yükselir, asla inmez."]
    if any(d_.get("kaynak") == "kasa" for d_ in durumlar):
        sat.append("Kayıtlı işlemi kapattıysan kaydet: /sat BTC 0.01 65000")
    if any(d_.get("kaynak", "").startswith("binance") for d_ in durumlar):
        sat.append("Binance pozisyonları otomatik okunur (salt okunur). Bot emir vermez; stop emrini Binance'te kendin koy.")
    return "\n".join(sat + hata_sat)


def stop_uyarilari(tg, son_sonuc: list[dict]) -> None:
    """Fiyat stopa yaklaşınca / altına inince / kural ÇIK deyince (günde bir kez her seviye) uyarır."""
    try:
        durumlar = [d_ for d_ in stop_durumlari(son_sonuc) if not d_.get("hata") and d_["seviye"] != "tamam"]
    except Exception as e:
        print(f"  stop uyarı hatası: {type(e).__name__}")
        return
    if not durumlar:
        return
    bugun = datetime.now().strftime("%Y-%m-%d")
    d = durum_oku()
    gonderilen = d.get("_stop_uyari", {})
    yeni = [x for x in durumlar if gonderilen.get(x["anahtar"]) != f"{bugun}|{x['seviye']}"]
    for x in yeni:
        gonderilen[x["anahtar"]] = f"{bugun}|{x['seviye']}"
    d["_stop_uyari"] = gonderilen
    durum_yaz(d)
    for x in yeni:
        fx = lambda y: fy(x["sembol"], y)
        ad = f"{x['sembol']} LONG{KAYNAK_AD.get(x['kaynak'], '')}"
        kapat = ("Kapattıysan kaydet: /sat" if x["kaynak"] == "kasa" else
                 "Bot emir vermez: kapatmak istersen Binance'te kendin kapat.")
        if x["seviye"] == "cik":
            tg.gonder(f"🔴 SAT — {ad}\nKural iki vadede de ÇIK diyor. Fiyat {fx(x['fiyat'])}.\n"
                      f"Kurala göre pozisyonu kapat. {kapat}")
        elif x["seviye"] == "altinda":
            tg.gonder(f"🔴 STOP ALTINDA — {ad}\nFiyat {fx(x['fiyat'])}, stop {fx(x['stop'])}.\n"
                      f"Kurala göre SAT. {kapat}")
        else:
            tg.gonder(f"⚠️ STOPA YAKIN — {ad}\nFiyat {fx(x['fiyat'])}, stop {fx(x['stop'])} "
                      f"(%{(x['fiyat'] - x['stop']) / x['fiyat'] * 100:.1f} kaldı). Stop emrin borsada duruyor mu?")


KAR_KADEMELERI = (0.10, 0.20, 0.30, 0.50, 1.00)  # fiyat girişin bu kadar üstüne çıkınca bir kez haber ver


def kar_uyarilari(tg, son_sonuc: list[dict]) -> None:
    """Açık LONG kâra geçtikçe (+%10, +%20 ...) bir kez: kâr ne kadar, stop nerede, kilitlenen kâr."""
    try:
        durumlar = [x for x in stop_durumlari(son_sonuc) if not x.get("hata") and x.get("ort") and x["seviye"] == "tamam"]
    except Exception as e:
        print(f"  kâr uyarı hatası: {type(e).__name__}")
        return
    if not durumlar:
        return
    d = durum_oku()
    kayit = d.get("_kar_uyari", {})
    mesajlar = []
    for x in durumlar:
        kar = x["fiyat"] / x["ort"] - 1
        kademe = max((k for k in KAR_KADEMELERI if kar >= k), default=0)
        anahtar = f"{x['anahtar']}|{x['ort']:.6g}"  # yeni pozisyon (farklı giriş) baştan başlar
        if kademe <= kayit.get(anahtar, 0):
            continue
        kayit[anahtar] = kademe
        fx = lambda y, s_=x["sembol"]: fy(s_, y)
        k = x.get("kaldirac") or 1.0
        sat = [f"🎯 KÂRDASIN +%{kar * 100:.0f} — {x['sembol']} LONG{KAYNAK_AD.get(x['kaynak'], '')}"
               + (f" ({k:g}x → teminatta +%{kar * k * 100:.0f})" if k > 1 else ""),
               f"Giriş {fx(x['ort'])} → şimdi {fx(x['fiyat'])}"]
        if x.get("stop"):
            kilit = x["stop"] / x["ort"] - 1
            sat.append(f"🔴 Kuralın stopu {fx(x['stop'])}: " + (f"stop çalışsa bile +%{kilit * 100:.1f} kâr kalır ✅" if kilit > 0
                       else f"stop çalışırsa −%{-kilit * 100:.1f} (henüz başa baş değil)"))
        sat.append("Kural: trend sürdükçe tut, stopu her gün yukarı taşı. İstersen bir kısmını burada sat (test edilmedi).")
        mesajlar.append("\n".join(sat))
    d = durum_oku()
    d["_kar_uyari"] = {**d.get("_kar_uyari", {}), **kayit}
    durum_yaz(d)
    for m in mesajlar:
        tg.gonder(m)


# ================================================================ Binance (salt okunur)

BINANCE_NASIL = (
    "Binance anahtarı nasıl oluşturulur (SADECE OKUMA):\n"
    "1) Binance uygulaması → Profil → Hesap → API Yönetimi → API Oluştur\n"
    "2) 'Sistem tarafından oluşturulan' (System generated) seç, bir isim ver (ör. sinyalbot)\n"
    "3) İzinlerde YALNIZCA 'Enable Reading' (Okumayı etkinleştir) açık kalsın.\n"
    "   ❌ Spot & Marjin işlem, ❌ Vadeli, ❌ Para çekme, ❌ Transfer: hepsi KAPALI.\n"
    "4) API Key ve Secret Key'i kopyala (Secret bir kez gösterilir).")


def binance_baglan_menusu() -> tuple[str, dict | None]:
    BEKLEYEN_ANAHTAR.clear()
    BEKLEYEN_ANAHTAR.update(saglayici="binance", asama="key", zaman=time.time())
    return ("🔗 Binance salt okunur bağlantı\n\n" + BINANCE_NASIL + "\n\n"
            "Şimdi önce API KEY'i buraya yapıştır ve gönder (10 dakika içinde).\n"
            "Bot mesajını sohbetten siler, sonra Secret Key'i ister.\n\n"
            "Bot bu anahtarla yalnızca bakiyeni ve pozisyonlarını OKUR. Emir vermez, para hareket ettirmez. "
            "Anahtarda işlem/çekim izni varsa bot onu kullanmaz ve siler.", None)


def binance_anahtar_isle(tg: Telegram, anahtar: str, silindi: bool) -> None:
    import re
    asama = BEKLEYEN_ANAHTAR.pop("asama", "key")
    gecici_key = BEKLEYEN_ANAHTAR.pop("gecici_key", None)
    BEKLEYEN_ANAHTAR.clear()
    sil_notu = "" if silindi else " ⚠️ Mesajını sohbetten kendin sil."
    if not re.fullmatch(r"[A-Za-z0-9]{50,100}", anahtar):
        tg.gonder("❗ Bu bir Binance anahtarına benzemiyor (64 harf/rakam olmalı)." + sil_notu +
                  "\nTekrar denemek için: /anahtar binance")
        return
    if asama == "key":
        BEKLEYEN_ANAHTAR.update(saglayici="binance", asama="secret", gecici_key=anahtar, zaman=time.time())
        tg.gonder("✅ API Key alındı" + (" ve mesajın silindi." if silindi else "." + sil_notu) +
                  "\nŞimdi SECRET KEY'i yapıştır ve gönder.")
        return
    if not gecici_key or anahtar == gecici_key:
        tg.gonder("❗ Secret Key, API Key ile aynı olamaz. Baştan başla: /anahtar binance")
        return
    env_yaz({"BINANCE_API_KEY": gecici_key, "BINANCE_API_SECRET": anahtar})
    binance_hesap.onbellek_temizle()
    tg.gonder("🔑 Binance anahtarı kaydedildi" + (" ve mesajın silindi." if silindi else "." + sil_notu) +
              "\nİzinler kontrol ediliyor...")
    try:
        iz = binance_hesap.izinler()
    except Exception as e:
        kod = getattr(e, "kod", None)
        if kod in (-2015, -2014, -1022, -2008):
            env_yaz({"BINANCE_API_KEY": None, "BINANCE_API_SECRET": None})
            tg.gonder(f"❗ Anahtar çalışmadı: {binance_hesap.hata_aciklama(e)}\nAnahtar silindi. "
                      "Kopyalarken eksik/fazla karakter olmasın. Yeniden: /anahtar binance")
        else:
            tg.gonder(f"⚠️ Şu an denenemedi: {binance_hesap.hata_aciklama(e)}\n"
                      "Anahtar kayıtlı kaldı; birazdan /binance yaz.")
        return
    tehlike = binance_hesap.tehlikeli_izinler(iz)
    if tehlike:
        env_yaz({"BINANCE_API_KEY": None, "BINANCE_API_SECRET": None})
        tg.gonder("⛔ BU ANAHTARDA FAZLA İZİN VAR: " + ", ".join(tehlike) + ".\n"
                  "Bot bu anahtarı KULLANMAYACAK ve dosyadan sildi.\n\n"
                  "Yapman gereken:\n1) Binance → API Yönetimi → bu anahtarı SİL.\n"
                  "2) Yeni anahtar oluştur, YALNIZCA 'Enable Reading' açık olsun.\n"
                  "3) Sonra tekrar: /anahtar binance")
        return
    if not iz.get("enableReading"):
        env_yaz({"BINANCE_API_KEY": None, "BINANCE_API_SECRET": None})
        tg.gonder("❗ Anahtarda 'Enable Reading' izni kapalı, bot okuyamaz. Anahtar silindi.\n"
                  "Okuma izni açık yeni anahtar oluştur: /anahtar binance")
        return
    tg.gonder("✅ Binance bağlandı: anahtar SADECE OKUMA izinli." +
              ("" if iz.get("ipRestrict") else "\n(İstersen Binance'te IP kısıtlaması da ekleyebilirsin; tablette IP değişirse bağlantı kopar.)"))
    metin, dugme = binance_mesaji([])
    tg.gonder(metin, dugme)


def binance_mesaji(son_sonuc: list[dict]) -> tuple[str, dict | None]:
    """Binance pozisyonları, gerçekleşmemiş K/Z, likidasyon ve kuralın stopu (salt okunur)."""
    if not binance_hesap.bagli_mi():
        return ("🔗 Binance bağlı değil.\n\nBağlarsan bot açık pozisyonlarını otomatik okur, /stop hatırlatıcısı "
                "/al kaydı olmadan da çalışır.\n\n" + BINANCE_NASIL,
                satir_dugmeler([("🔗 Binance bağla", "/anahtar binance")], 1))
    oz = binance_hesap.hesap_ozeti(zorla=True)
    harita = {s_["pair"]: s_ for s_ in son_sonuc if "hata" not in s_}
    sat = [f"🔗 BINANCE — {datetime.now():%d.%m %H:%M} (salt okunur)", ""]

    def kural(sembol: str, f: float) -> list[str]:
        a = _analiz_onbellekli(sembol, harita)
        if a is None or tur(sembol) == "forex":
            return ["   🛑 Kural stopu: veri yok"]
        u, o = a["vadeler"]["uzun"], a["vadeler"]["orta"]
        stoplar = [x["stop"] for x in (u, o) if x["durum"] == "LONG" and x.get("stop")]
        if not stoplar:
            return ["   🔴 Kural iki vadede de ÇIK / BEKLE diyor (LONG için uygun değil)"]
        s = max(stoplar)
        return [f"   🛑 Kural stopu {fy(sembol, s)} (fiyatın %{(f - s) / f * 100:.1f} altı)"
                + (" 🔴 ALTINDA" if f <= s else (" ⚠️ yakın" if (f - s) / f <= STOP_YAKIN else ""))]

    if oz["vadeli"]:
        sat.append("📌 Vadeli (USDⓈ-M) pozisyonlar:")
        toplam = 0.0
        for p in oz["vadeli"]:
            fx = lambda y: fy(p["sembol"], y)
            uzun = p["yon"] == "LONG"
            k = p["kaldirac"] or 1.0
            toplam += p["kz"]
            yuzde = ((p["mark"] / p["giris"] - 1) * (1 if uzun else -1) * k * 100) if p["giris"] else 0.0
            sat.append(f"{'🟢' if uzun else '🟣'} {p['sembol']} {p['yon']} {k:g}x • {p['miktar']:g} adet")
            sat.append(f"   giriş {fx(p['giris'])} → şimdi {fx(p['mark'])} • K/Z {p['kz']:+,.2f}$ ({yuzde:+.1f}%)")
            if p["liq"]:
                uzak = abs(p["mark"] - p["liq"]) / p["mark"] * 100 if p["mark"] else 0
                sat.append(f"   💀 Likidasyon {fx(p['liq'])} (fiyatın %{uzak:.1f} {'altı' if uzun else 'üstü'})")
            if uzun:
                kl = kural(p["sembol"], p["mark"])
                sat += kl
                a = _analiz_onbellekli(p["sembol"], harita)
                if a and p["liq"] and tur(p["sembol"]) != "forex":
                    st = [x["stop"] for x in (a["vadeler"]["uzun"], a["vadeler"]["orta"]) if x["durum"] == "LONG" and x.get("stop")]
                    if st and p["liq"] >= max(st):
                        sat.append("   ☠️ Likidasyon kuralın stopundan ÖNCE geliyor: bu kaldıraç kurala göre fazla.")
            else:
                sat.append("   ℹ️ Kriptoda kuralın SHORT'u yok (testte zarar ettirdi); stopunu kendin belirle.")
        sat += [f"   Toplam gerçekleşmemiş K/Z: {toplam:+,.2f}$", ""]
    elif "vadeli" not in oz["hatalar"]:
        sat += ["📌 Vadeli: açık pozisyon yok.", ""]

    stabil = [b for b in oz["spot"] if b["varlik"].upper() in binance_hesap.STABIL]
    diger = [b for b in oz["spot"] if b["varlik"].upper() not in binance_hesap.STABIL and not b["varlik"].upper().startswith("LD")]
    if oz["spot"]:
        sat.append("💰 Spot bakiyeler:")
        if stabil:
            sat.append("   💵 " + " • ".join(f"{b['toplam']:,.2f} {b['varlik']}" for b in stabil))
        kucuk = 0
        for b in diger:
            a = _analiz_onbellekli(b["varlik"].upper(), harita)
            if a is None:
                kucuk += 1
                continue
            f = a["fiyat"]
            if f * b["toplam"] < SPOT_KUCUK:
                kucuk += 1
                continue
            sat.append(f"🟢 {b['varlik']} • {b['toplam']:g} adet ≈ {f * b['toplam']:,.0f}$ (şimdi {fy(b['varlik'], f)})"
                       + (f", {b['kilitli']:g} emirde" if b["kilitli"] else ""))
            sat += kural(b["varlik"].upper(), f)
        if kucuk:
            sat.append(f"   (+{kucuk} küçük/analiz edilemeyen bakiye gösterilmedi)")
        sat.append("")
    elif "spot" not in oz["hatalar"]:
        sat += ["💰 Spot: bakiye yok.", ""]

    for ad, m in oz["hatalar"].items():
        sat.append(f"❗ {'Vadeli' if ad == 'vadeli' else 'Spot'} okunamadı: {m}")
    sat += ["Bot yalnızca OKUR: emir vermez, para hareket ettirmez. Stop emrini Binance'te kendin koy.",
            "Stop uyarıları her 15 dakikada bu pozisyonlar için de çalışır (/stop).",
            "Bağlantıyı kaldırmak için: /binance sil"]
    return "\n".join(sat), satir_dugmeler([("🛑 Stoplarım", "/stop"), ("🔄 Yenile", "/binance")], 2)


# ================================================================ 💼 bot portföyü, 📅 akıllı haftalık alım, 💰 fonlama
# para_test.py (2026-12): bot portföyü 3/3 dönem kârlı (düşüş −%22…−30), akıllı DCA 12/12 düz DCA'dan iyi,
# fonlama arbitrajı filtreli 15/15 pozitif (son dönem yılda ~%4–6). Rotasyon ve forex rotasyonu eklenmedi.

BOT_PORTFOY = ("BTC", "ETH", "SOL")


def _uzun(son_sonuc: list[dict], pair: str) -> dict | None:
    for s_ in son_sonuc:
        if s_.get("pair") == pair and "hata" not in s_:
            return {**s_["vadeler"]["uzun"], "fiyat": s_["fiyat"]}
    return None


def bot_portfoy_ozet(son_sonuc: list[dict]) -> str:
    """Sabah özeti için tek satır."""
    parca, coin = [], 0
    for k in BOT_PORTFOY:
        u = _uzun(son_sonuc, k)
        if u:
            parca.append(f"{k} {'🟢' if u['durum'] == 'LONG' else '🟡'}")
            coin += u["durum"] == "LONG"
    if not parca:
        return ""
    canli = bot_portfoy_canli()
    return (f"💼 Bot portföyü: {' '.join(parca)} → %{coin * 100 // len(parca)} coin, %{100 - coin * 100 // len(parca)} nakit"
            + (f" • {canli.split(': ', 1)[1]}" if canli else "") + " (/botportfoy)")


def bot_portfoy_mesaji(son_sonuc: list[dict]) -> str:
    km = kasa_sermaye()
    sermaye, para = km if km else (None, "USD")
    pay = sermaye / len(BOT_PORTFOY) if sermaye else None
    sat = [f"💼 BOT PORTFÖYÜ — {datetime.now():%d.%m %H:%M}",
           "Sermayeni 3'e böl: BTC, ETH, SOL. Her parça uzun vade kuralıyla (SMA200 + %15 iz süren stop) yönetilir.",
           ""]
    coinde = 0.0
    for k in BOT_PORTFOY:
        u = _uzun(son_sonuc, k)
        if not u:
            sat.append(f"❗ {k}: veri alınamadı")
            continue
        tutar = f"{kasa.sayi(pay)} {para}" if pay else "1/3"
        if u["durum"] == "LONG":
            coinde += 1
            sat.append(f"🟢 {k}: TUT / AL — {tutar} • fiyat {fy(k, u['fiyat'])}"
                       + (f" • 🔴 STOP {fy(k, u['stop'])} (−%{(u['fiyat'] - u['stop']) / u['fiyat'] * 100:.1f})" if u.get("stop") else ""))
            sat.append(f"   Stopu her gün yukarı taşı; 🔴 SAT sinyali gelince bu parçayı sat, nakde geç.")
        else:
            giris = max(u.get("sma200") or 0, u.get("bekle_zirve") or 0)
            sat.append(f"🟡 {k}: NAKİTTE BEKLE — {tutar} nakit • fiyat {fy(k, u['fiyat'])}"
                       + (f" • AL: günlük kapanış {fy(k, giris)} üstünde (%{(giris / u['fiyat'] - 1) * 100:.1f} uzakta)" if giris else ""))
    n = len(BOT_PORTFOY)
    sat += ["", f"Şu an: %{coinde * 100 / n:.0f} coin • %{100 - coinde * 100 / n:.0f} nakit"
            + ("" if sermaye else " • tutarları görmek için kasanı gir: /nakit 1000 USD"),
            bot_portfoy_canli() or "📈 Canlı takip bir sonraki kontrolde başlar.",
            "", "📊 Test (para_test.py, maliyet dahil, kapanış fiyatıyla yaklaşık):",
            "   2019–21: +%732 (düşüş −%25) • al-tut +%1828 (−%65)",
            "   2022–23: +%78 (−%22) • al-tut −%31 (−%77)",
            "   2024–26: +%52 (−%30) • al-tut −%10 (−%62)",
            "3/3 dönem kârlı; büyük boğada al-tutun gerisinde kalır, düşüşte korur. Kaldıraçsız. Geçmiş geleceği garanti etmez.",
            "SAT/AL değişince zaten bildirim gelir (BTC/ETH/SOL listende)."]
    return "\n".join(sat)


DCA_VARSAYILAN = {"acik": True, "tutar": 100.0, "varliklar": ["BTC", "ETH"], "gun": 0}
GUN_AD = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]


def dca_ayar() -> dict:
    return {**DCA_VARSAYILAN, **durum_oku().get("_dca", {})}


def dca_carpan(oran: float) -> tuple[float, str]:
    """para_test.py ile aynı çarpanlar (test öncesi sabit)."""
    if oran < 0.8:
        return 2.0, "çok ucuz bölge"
    if oran < 1.0:
        return 1.5, "ortalamanın altında"
    if oran < 1.5:
        return 1.0, "normal"
    if oran < 2.0:
        return 0.5, "pahalı"
    return 0.25, "çok pahalı"


def dca_mesaji(son_sonuc: list[dict]) -> str:
    ay = dca_ayar()
    km = kasa_sermaye()
    para = km[1] if km else "USD"
    temel = ay["tutar"] / max(len(ay["varliklar"]), 1)
    sat = [f"📅 HAFTALIK AKILLI ALIM — {datetime.now():%d.%m.%Y}",
           f"Haftalık bütçe {kasa.sayi(ay['tutar'])} {para} • ucuzken daha çok, pahalıyken daha az al", ""]
    toplam = 0.0
    for v in ay["varliklar"]:
        u = _uzun(son_sonuc, v)
        if not u or not u.get("sma200"):
            sat.append(f"❗ {v}: veri yok (listende olmalı: /izle {v})")
            continue
        oran = u["fiyat"] / u["sma200"]
        c, ad = dca_carpan(oran)
        tutar = temel * c
        toplam += tutar
        sat.append(f"• {v}: {kasa.sayi(tutar)} {para} AL ({c:g}x — {ad}: fiyat ortalamanın %{abs(oran - 1) * 100:.0f} {'altında' if oran < 1 else 'üstünde'})")
    sat += ["", f"Bu hafta toplam: {kasa.sayi(toplam)} {para}",
            "Kaldıraçsız spot alım; satma yok, uzun vadeli biriktirme.",
            "📊 Test: 12/12 varlık-dönemde düz haftalık alımdan iyi; kriptoda ortalama maliyet %2–23, SP500/BIST'te %1–2 düşük.",
            f"Ayar: /dca 250 (bütçe) • /dca varlik BTC ETH SP500 • /dca gun cuma • /dca kapat • hatırlatma: her {GUN_AD[ay['gun']]} 09:00"]
    if not ay["acik"]:
        sat.append("🔕 Haftalık hatırlatma KAPALI (/dca ac)")
    return "\n".join(sat)


def dca_komutu(arg: str, son_sonuc: list[dict]) -> str:
    parca = arg.replace(",", ".").split()
    if not parca:
        return dca_mesaji(son_sonuc)
    d = durum_oku()
    ay = {**DCA_VARSAYILAN, **d.get("_dca", {})}
    ilk = parca[0].lower()
    if ilk in ("kapat", "ac", "aç"):
        ay["acik"] = ilk != "kapat"
    elif ilk in ("varlik", "varlık") and len(parca) > 1:
        ay["varliklar"] = [x.upper() for x in parca[1:6]]
    elif ilk == "gun" and len(parca) > 1:
        bul = [i for i, g_ in enumerate(GUN_AD) if g_.lower().startswith(parca[1].lower()[:3])]
        if not bul:
            return "Gün: pazartesi, salı, çarşamba, perşembe, cuma, cumartesi, pazar"
        ay["gun"] = bul[0]
    else:
        try:
            ay["tutar"] = max(float(parca[0]), 1.0)
        except ValueError:
            return "Kullanım: /dca • /dca 250 • /dca varlik BTC ETH SP500 • /dca gun cuma • /dca kapat|ac"
    d = durum_oku()
    d["_dca"] = ay
    durum_yaz(d)
    return "✅ Kaydedildi.\n\n" + dca_mesaji(son_sonuc)


FONLAMA_MIN_HACIM = 50_000_000  # vadeli 24s hacim (USDT); az işlem görenlerde fonlama yanıltıcı ve kayma yüksek


def fonlama_adaylari(adet: int = 8) -> list[dict]:
    """En yüksek fonlamalı, yeterli hacimli ve spotta olan coinler; 7 günlük ortalama ile."""
    base = "https://fapi.binance.com/fapi/v1"
    endeks = kaynaklar._json(f"{base}/premiumIndex")
    hacim = {t["symbol"]: float(t.get("quoteVolume", 0)) for t in kaynaklar._json(f"{base}/ticker/24hr")}
    try:
        aralik = {x["symbol"]: int(x.get("fundingIntervalHours") or 8) for x in kaynaklar._json(f"{base}/fundingInfo")}
    except Exception:
        aralik = {}
    spot = BINANCE_SET or {c for c, _ in evren.binance_coinler(min_hacim=0)}
    adaylar = sorted(((float(x["lastFundingRate"]), x["symbol"][:-4], x["symbol"]) for x in endeks
                      if x["symbol"].endswith("USDT") and hacim.get(x["symbol"], 0) >= FONLAMA_MIN_HACIM
                      and (not spot or x["symbol"][:-4] in spot)), reverse=True)
    out = []
    for oran, coin, sym in adaylar[:20]:
        try:
            gecmis = kaynaklar._json(f"{base}/fundingRate?symbol={sym}&limit=42")
        except Exception:
            continue
        saat = aralik.get(sym, 8)
        gunde = 24 / saat
        son7 = [float(g_["fundingRate"]) for g_ in gecmis[-int(7 * gunde):]]
        if not son7:
            continue
        ort = sum(son7) / len(son7)
        out.append({"coin": coin, "oran": oran, "saat": saat, "ort8": ort * 8 / saat, "yillik": ort * gunde * 365,
                    "hacim": hacim[sym], "ac": ort * 8 / saat > 0.0001})
        if len(out) >= adet:
            break
    return out


def fonlama_mesaji(adet: int = 8) -> str:
    try:
        liste = fonlama_adaylari(adet)
    except Exception as e:
        return f"❗ Binance vadeli verisi alınamadı ({type(e).__name__}). Biraz sonra tekrar dene."
    sat = [f"💰 FONLAMA TARAYICISI — {datetime.now():%d.%m %H:%M}",
           "Yöntem: spotta AL + vadelide aynı miktar SHORT (1x). Fiyat yönü önemsiz; fonlamayı toplarsın.",
           "Filtre (test edilen): son 7 gün ortalaması > %0.01/8s ise AÇ, ortalama < 0 olursa KAPAT.", ""]
    for x in liste:
        sat.append(f"{'🟢 AÇ' if x['ac'] else '⚪ bekle'} {x['coin']}: şimdi %{x['oran'] * 100:.3f}/{x['saat']}s • "
                   f"7g ort %{x['ort8'] * 100:.3f}/8s • yıllık ~%{x['yillik'] * 100:.0f} • hacim {x['hacim'] / 1e6:,.0f}M$")
    if not liste:
        sat.append("Şu an uygun coin yok.")
    sat += ["", "📊 Test (para_test.py): filtreli yöntem BTC/ETH/SOL/XRP/DOGE'de 15/15 dönem pozitif;",
            "   2024–26 yılda ~%4–6, 2019–21 %23–35. Yüksek oranlar genelde birkaç gün sürer, sonra düşer.",
            "⚠️ Riskler: paran tek borsada • ani yükselişte short tarafında teminat gerekir (1x, yedek teminat tut)",
            "   • fonlama negatife dönebilir • giriş+çıkış maliyeti ~%0.3 (kısa süreli işlem kârı yer).",
            "🔔 Bir coin AÇ seviyesine gelince otomatik haber verilir (aynı coin en çok 3 günde bir).",
            "Bot işlem açmaz; tavsiye değildir."]
    return "\n".join(sat)


# ================================================================ 💎 fırsat karnesi (elit gerçekten iyi mi?)
# Canlı bildirilen her 💎/🟢 fırsat kaydedilir. Saatlik 1s mumlarla: tetik (gerekiyorsa) → önce stop (−1R) mu,
# hedef 1 (+R/Ö) mi? Aynı mumda ikisi = stop (temkinli). Tetiklenmeyen 7, açık kalan 14 günde kapanır.

FIRSAT_TETIK_GUN, FIRSAT_OMUR_GUN = 7, 14
_FIRSAT_TAKIP_KILIT = threading.Lock()


def firsat_kaydet(d: dict) -> None:
    a = d.get("a")
    if not a:
        return
    L = a["senaryolar"]["long"]
    kayit = {"sembol": d["sym"], "ad": d["x"]["ad"], "sinif": "elit" if d["elit"] else "firsat", "puan": d["puan"],
             "giris": L["giris"], "stop": L["stop"], "hedef": L["hedef1"], "rr": round(L["rr1"], 2),
             "tetik": not (L["aktif"] or abs(L["giris"] / a["fiyat"] - 1) < 0.002),
             "acilis": datetime.now(timezone.utc).isoformat(timespec="minutes"), "durum": "bekliyor"}
    kayit["durum"] = "bekliyor" if kayit["tetik"] else "acik"
    if not kayit["tetik"]:
        kayit["giris_zaman"] = kayit["acilis"]
    durum = durum_oku()
    liste = durum.setdefault("_firsat_takip", [])
    liste.append(kayit)
    durum["_firsat_takip"] = liste[-400:]
    durum_yaz(durum)


def _saatlik(sembol: str) -> list[dict]:
    if kripto_mu(sembol):
        return kapanmis(kaynaklar.binance_mumlar(coin_adi(sembol), "1h", limit=400), "1h")
    return kapanmis(yahoo(sembol, "1h", "1mo"), "1h")


def firsat_takip_kontrol(tg) -> None:
    if not _FIRSAT_TAKIP_KILIT.acquire(blocking=False):
        return
    try:
        liste = durum_oku().get("_firsat_takip", [])
        guncel, mesaj = {}, []
        simdi = datetime.now(timezone.utc)
        for i, x in enumerate(liste):
            if x["durum"] not in ("bekliyor", "acik"):
                continue
            try:
                m = _saatlik(x["sembol"])
            except Exception:
                continue
            y = dict(x)
            acilis = datetime.fromisoformat(x["acilis"])
            for mm in m:
                if mm["t"] <= acilis:
                    continue
                if y["durum"] == "bekliyor":
                    if mm["h"] >= y["giris"]:
                        y["durum"], y["giris_zaman"] = "acik", mm["t"].isoformat(timespec="minutes")
                    else:
                        continue
                if mm["l"] <= y["stop"]:
                    y["durum"], y["r"] = "stop", -1.0
                    break
                if mm["h"] >= y["hedef"]:
                    y["durum"], y["r"] = "hedef", y["rr"]
                    break
            if y["durum"] == "bekliyor" and simdi - acilis > timedelta(days=FIRSAT_TETIK_GUN):
                y["durum"] = "tetiklenmedi"
            elif y["durum"] == "acik" and simdi - acilis > timedelta(days=FIRSAT_OMUR_GUN) and m:
                risk = y["giris"] - y["stop"]
                y["durum"], y["r"] = "sure", round((m[-1]["c"] - y["giris"]) / risk, 2) if risk > 0 else 0.0
            if y["durum"] != x["durum"]:
                y["kapanis"] = simdi.isoformat(timespec="minutes")
                guncel[i] = y
                if y["durum"] in ("hedef", "stop", "sure"):
                    ikon = {"hedef": "🎯", "stop": "🛑", "sure": "⌛"}[y["durum"]]
                    mesaj.append(f"{ikon} {'💎' if y['sinif'] == 'elit' else '🟢'} {y['ad']}: "
                                 + {"hedef": "hedef 1'e ulaştı", "stop": "stop oldu", "sure": "14 günde sonuçlanmadı"}[y["durum"]]
                                 + f" ({y['r']:+.1f}R)")
        if guncel:
            d = durum_oku()
            yeni = d.get("_firsat_takip", [])
            for i, y in guncel.items():  # aynı kayıt (sembol + açılış) güncel listede bulunur
                for j, z in enumerate(yeni):
                    if z["sembol"] == y["sembol"] and z["acilis"] == y["acilis"]:
                        yeni[j] = y
            d["_firsat_takip"] = yeni
            durum_yaz(d)
        if mesaj:
            tg.gonder("📋 Fırsat sonuçları\n" + "\n".join(mesaj) + "\nKarne: /firsatkarne")
    except Exception as e:
        print(f"  fırsat takip hatası: {type(e).__name__}: {str(e)[:120]}")
    finally:
        _FIRSAT_TAKIP_KILIT.release()


def firsat_karne_mesaji() -> str:
    liste = durum_oku().get("_firsat_takip", [])
    sat = ["📋 FIRSAT KARNESİ — canlı bildirilen 💎 elit ve 🟢 fırsatların gerçek sonucu", ""]
    for sinif, ad in (("elit", "💎 Elit"), ("firsat", "🟢 Fırsat")):
        k = [x for x in liste if x["sinif"] == sinif]
        kapanan = [x for x in k if x["durum"] in ("hedef", "stop", "sure")]
        acik = sum(1 for x in k if x["durum"] == "acik")
        bekl = sum(1 for x in k if x["durum"] == "bekliyor")
        if not kapanan:
            sat.append(f"{ad}: {len(k)} kayıt • {acik} açık • {bekl} tetik bekliyor • henüz sonuçlanan yok")
            continue
        hedef = sum(1 for x in kapanan if x["durum"] == "hedef")
        top_r = sum(x.get("r", 0) for x in kapanan)
        sat.append(f"{ad}: {len(kapanan)} sonuçlandı • 🎯 {hedef} hedef (%{hedef * 100 / len(kapanan):.0f}) • "
                   f"toplam {top_r:+.1f}R • işlem başı {top_r / len(kapanan):+.2f}R • {acik} açık, {bekl} bekliyor")
    son = [x for x in liste if x["durum"] in ("hedef", "stop", "sure")][-8:]
    if son:
        sat += ["", "Son sonuçlananlar:"]
        for x in reversed(son):
            sat.append(f"  {'💎' if x['sinif'] == 'elit' else '🟢'} {x['ad']} "
                       f"{ {'hedef': '🎯', 'stop': '🛑', 'sure': '⌛'}[x['durum']] } {x.get('r', 0):+.1f}R ({x['acilis'][:10]})")
    sat += ["", "R = riske göre kazanç (1R = stopta kaybedilen). İşlem başı > 0 ise yöntem kazandırıyor demektir.",
            "Anlamlı sonuç için en az 30 sonuçlanmış işlem gerekir; az örnekte şans payı büyüktür."]
    return "\n".join(sat)


# ================================================================ ⏰ önemli veri öncesi uyarı

TAKVIM_PARALAR = {"USD", "EUR", "GBP", "JPY", "TRY", "CNY", "All"}
TAKVIM_DK = 30


def takvim_uyarisi(tg) -> None:
    """Yüksek etkili veri (faiz, enflasyon, istihdam...) açıklanmadan ~30 dk önce bir kez."""
    try:
        olaylar = [e for e in uzman.takvim(TAKVIM_PARALAR, saat=1) if e.get("impact") == "High"]
    except Exception:
        return
    simdi = datetime.now(timezone.utc)
    yakin = [e for e in olaylar if timedelta(0) <= e["zaman"] - simdi <= timedelta(minutes=TAKVIM_DK + 5)]
    if not yakin:
        return
    d = durum_oku()
    gorulen = d.get("_takvim_uyari", [])
    yeni = [e for e in yakin if f"{e['title']}|{e['date']}" not in gorulen]
    if not yeni:
        return
    d["_takvim_uyari"] = (gorulen + [f"{e['title']}|{e['date']}" for e in yeni])[-200:]
    durum_yaz(d)
    sat = ["⏰ ÖNEMLİ VERİ GELİYOR"]
    for e in yeni:
        dk = int((e["zaman"] - simdi).total_seconds() // 60)
        tahmin = f" • beklenti {e['forecast']}" if e.get("forecast") else ""
        onceki = f" • önceki {e['previous']}" if e.get("previous") else ""
        sat.append(f"🔴 {e['zaman'].astimezone():%H:%M} ({dk} dk sonra) {e['country']}: {e['title']}{tahmin}{onceki}")
    sat += ["Fiyat sert oynayabilir, spread açılabilir: kaldıraçlı/vadeli işlemde stoplarını kontrol et,",
            "yeni işlemi verinin ardından açmak daha güvenli. Etkilenen: " + ", ".join(sorted({e["country"] for e in yeni}))]
    tg.herkese(lambda m="\n".join(sat): tg.gonder(m), "haber")


# ================================================================ 💰 fonlama alarmı

FONLAMA_ALARM_GUN = 3  # aynı coin için en fazla 3 günde bir


def fonlama_alarmi(tg) -> None:
    try:
        adaylar = [x for x in fonlama_adaylari() if x["ac"]]
    except Exception:
        return
    if not adaylar:
        return
    d = durum_oku()
    kayit = d.get("_fonlama_uyari", {})
    sinir = (datetime.now() - timedelta(days=FONLAMA_ALARM_GUN)).isoformat()
    yeni = [x for x in adaylar if kayit.get(x["coin"], "") < sinir]
    if not yeni:
        return
    for x in yeni:
        kayit[x["coin"]] = datetime.now().isoformat(timespec="minutes")
    d["_fonlama_uyari"] = kayit
    durum_yaz(d)
    sat = ["💰 FONLAMA FIRSATI (spot AL + vadeli SHORT, 1x)"]
    for x in yeni[:6]:
        sat.append(f"🟢 {x['coin']}: 7g ort %{x['ort8'] * 100:.3f}/8s • yıllık ~%{x['yillik'] * 100:.0f} • hacim {x['hacim'] / 1e6:,.0f}M$")
    sat += ["Ortalama 0'ın altına inerse kapat. Riskler ve ayrıntı: /fonlama • tavsiye değildir"]
    tg.gonder("\n".join(sat))


# ================================================================ 📈 bot portföyü canlı takip

def bot_portfoy_guncelle(son_sonuc: list[dict]) -> None:
    """Her parça (1/3) LONG iken fiyatla değişir; durum değişiminde %0.1 maliyet. Başlangıç = ilk çalıştırma."""
    simdi = {}
    for k in BOT_PORTFOY:
        u = _uzun(son_sonuc, k)
        if not u:
            return
        simdi[k] = (u["durum"] == "LONG", u["fiyat"])
    d = durum_oku()
    bp = d.get("_botportfoy")
    if not bp:
        bp = {"baslangic": datetime.now().strftime("%d.%m.%Y"), "parca": {k: 1 / len(BOT_PORTFOY) for k in BOT_PORTFOY},
              "son": {k: [v[0], v[1]] for k, v in simdi.items()}, "islem": 0}
    else:
        for k, (long_, fiyat) in simdi.items():
            eski_long, eski_fiyat = bp["son"].get(k, [long_, fiyat])
            if eski_long and eski_fiyat:
                bp["parca"][k] *= fiyat / eski_fiyat
            if long_ != eski_long:
                bp["parca"][k] *= 0.999
                bp["islem"] += 1
            bp["son"][k] = [long_, fiyat]
    bp["guncel"] = datetime.now().isoformat(timespec="minutes")
    d = durum_oku()
    d["_botportfoy"] = bp
    durum_yaz(d)


def bot_portfoy_canli() -> str:
    bp = durum_oku().get("_botportfoy")
    if not bp:
        return ""
    toplam = sum(bp["parca"].values())
    return f"📈 Canlı takip ({bp['baslangic']}'den beri): {yuzde_metni(toplam - 1)} • {bp['islem']} işlem"


def yuzde_metni(x: float) -> str:
    return f"{'+' if x >= 0 else '−'}%{abs(x) * 100:.1f}"


# ================================================================ 🇹🇷 hisse haberleri (KAP başlıkları)
# KAP'ın herkese açık belgelenmiş API'si yok; Google Haberler'de "<KOD> KAP" araması kullanılır.

KAP_SN = 2 * 3600


def kap_hisseleri() -> list[str]:
    kodlar = set()
    for k in _acik_longlar():
        if ticker(k).endswith(".IS"):
            kodlar.add(ticker(k)[:-3])
    for k in durum_oku().get("_izle", []):
        if ticker(k).endswith(".IS"):
            kodlar.add(ticker(k)[:-3])
    return sorted(kodlar)


def kap_haberleri(tg) -> None:
    kodlar = kap_hisseleri()
    if not kodlar or not 8 <= datetime.now().hour <= 22:
        return
    d = durum_oku()
    gorulen = d.get("_kap_gorulen", [])
    ilk = not d.get("_kap_basladi")  # ilk turda eski haberleri yığma, yalnızca kaydet
    yeni = []
    for kod in kodlar[:15]:
        try:
            liste = kaynaklar.haberler(f"{kod} KAP", adet=5)
        except Exception:
            continue
        for h in liste:
            anahtar = h["baslik"].lower()[:80]
            if anahtar in gorulen or kod not in h["baslik"].upper():
                continue
            if h["zaman"] and datetime.now(timezone.utc) - h["zaman"] > timedelta(days=2):
                continue
            gorulen.append(anahtar)
            yeni.append((kod, h))
    d = durum_oku()
    d["_kap_gorulen"] = gorulen[-500:]
    d["_kap_basladi"] = True
    durum_yaz(d)
    if ilk or not yeni:
        return
    sat = ["🇹🇷 HİSSELERİNLE İLGİLİ YENİ HABER / KAP"]
    for kod, h in yeni[:8]:
        z = h["zaman"].astimezone().strftime("%d.%m %H:%M") if h["zaman"] else ""
        sat += [f"• {kod}: {h['baslik']} ({h['kaynak']} {z})", f"  {h['link']}"]
    sat.append("Kaynak: Google Haberler'de '<kod> KAP' araması (KAP'ın açık API'si yok). Takip: kasandaki ve /izle'deki BIST hisseleri.")
    tg.gonder("\n".join(sat))


# ================================================================ 💎 elit / 🟢 fırsat (kural + uzman analizi)

KIYAS_GRUP = {"kripto": "BTC", "bist": "XU100.IS", "abd": "^GSPC", "almanya": "^GDAXI"}
FIRSAT_GUN = 5          # kural AL'ı en çok kaç gün önce gelmiş olsun (taze)
ELIT_PUAN = 4           # 5 ölçütten en az 4'ü (uyum ve R/Ö zorunlu)
FIRSAT_FOTO_SINIR = 3   # bir bildirimde en çok kaç 🟢 fırsat fotoğrafı (elitlerin hepsi, en çok 5)
FIRSAT_NOTU = ("Elit = daha çok ölçüt aynı yönde. Bu sınıflama test edilmedi; daha yüksek kazanç garantisi değildir. "
               "Bot işlem açmaz, tavsiye değildir.")


def taze_adaylar(son_sonuc: list[dict], tum: dict | None, gun_sinir: int = FIRSAT_GUN) -> list[dict]:
    """Kuralın son günlerde AL verdiği, geç kalınmamış, stopu %15 içinde semboller (sembol başına bir, uzun vade önce)."""
    secilen, gorulen = [], set()
    adaylar = [x for x in _adaylar(son_sonuc, tum)
               if x["durum"] == "LONG" and x["stop"] and x["fiyat"] > x["stop"] and x["gun"] is not None
               and x["gun"] <= gun_sinir and (x["fiyat"] - x["stop"]) / x["fiyat"] <= 0.15 and not x["izlemede"]
               and (not x["sma"] or x["fiyat"] / x["sma"] - 1 <= strateji.KRIPTO_VADELER[x["vade"]]["stop"] * 0.6)]
    adaylar.sort(key=lambda x: (x["vade"] != "uzun", x["gun"]))
    for x in adaylar:
        if x["sembol"] not in gorulen:
            gorulen.add(x["sembol"])
            secilen.append(x)
    return secilen


_KIYAS_ONBELLEK: dict = {"zaman": 0.0, "deger": {}}


def _kiyas_getirileri() -> dict[str, float]:
    if time.time() - _KIYAS_ONBELLEK["zaman"] < 3 * 3600 and _KIYAS_ONBELLEK["deger"]:
        return _KIYAS_ONBELLEK["deger"]
    out = {}
    for grup, sym in KIYAS_GRUP.items():
        try:
            out[grup] = piyasa_arastirma.getiri(uzman_mumlari(sym)[0])
        except Exception:
            pass
    if out:
        _KIYAS_ONBELLEK.update(zaman=time.time(), deger=out)
    return out


def firsat_degerlendir(x: dict, kiyas: dict[str, float]) -> dict:
    """Kural adayını uzman analizinden geçirip 5 ölçütle puanlar; 💎 elit ya da 🟢 fırsat."""
    sym = x["ad"] if x["listede"] or x["kripto"] else x["sembol"]
    grup = x["grup"]
    if grup == "kripto" and not x["listede"]:
        BINANCE_SET.add(x["ad"])  # coin olarak tanınsın (hisse sanılıp Yahoo'ya gitmesin)
    sonuc = {"x": x, "sym": sym, "a": None, "dort": None, "olcut": [], "puan": 0, "elit": False}
    try:
        gunluk, dort, saatlik = uzman_mumlari(sym)
        if len(gunluk) < 210 or len(dort) < 210 or len(saatlik) < 60:
            return sonuc
        a = uzman.analiz(gunluk, dort, saatlik)
    except Exception:
        return sonuc
    L = a["senaryolar"]["long"]
    adx = a["gunluk"].get("adx") or 0
    rsi = x.get("rsi")
    rs = piyasa_arastirma.getiri(gunluk) - kiyas[grup] if grup in kiyas else None
    kiyas_ad = {"kripto": "BTC", "bist": "BIST100", "abd": "S&P500", "almanya": "DAX"}.get(grup, "piyasa")
    olcut = [(f"Günlük + 4s trend yukarı (uyum {a['uyum']:+d})", a["uyum"] >= 3),
             (f"Risk/ödül 1:{L['rr1']:.1f}", L["rr1"] >= 1.5),
             (f"Trend gücü ADX {adx:.0f}", adx >= 25),
             ((f"{kiyas_ad}'den güçlü (3 ay {rs * 100:+.0f}%)" if rs is not None else "Göreceli güç ölçülemedi"),
              rs is not None and rs > 0),
             ((f"RSI {rsi:.0f}" + (" aşırı alım" if rsi >= 70 else "")) if rsi is not None else "RSI yok",
              rsi is not None and rsi < 70)]
    puan = sum(ok for _, ok in olcut)
    sonuc.update(a=a, dort=dort, olcut=olcut, puan=puan,
                 elit=puan >= ELIT_PUAN and olcut[0][1] and olcut[1][1])
    return sonuc


def firsat_kart(d: dict) -> tuple[str, str | None, dict]:
    """(foto açıklaması, grafik URL'si, düğmeler)."""
    x, a = d["x"], d["a"]
    fx = (lambda y: fy(x["ad"], y)) if x["listede"] else kasa.sayi
    f, st = x["fiyat"], x["stop"]
    test = ("" if x["grup"] != "kripto" or coin_adi(x["ad"]) in TEST_EDILEN_COINLER else " • ⚠️ test edilmemiş coin")
    bas = "💎 ELİT FIRSAT" if d["elit"] else "🟢 FIRSAT"
    sat = [f"{bas} — {x['ad']} ⭐ {d['puan']}/5{test}",
           f"Kural AL {x['gun']} gün önce verdi ({strateji.VADE_AD[x['vade']].lower()})"]
    url = None
    plan_giris, plan_stop = f, st
    if a:
        L = a["senaryolar"]["long"]
        g, ls = L["giris"], L["stop"]
        plan_giris, plan_stop = g, ls
        giris_metin = (f"🟢 AL ~{fx(g)} (şimdi)" if L["aktif"] or abs(g / a["fiyat"] - 1) < 0.002
                       else f"🟢 AL: 4s mum {fx(g)} üstünde kapanırsa (şimdi {fx(a['fiyat'])})")
        sat += ["📋 İŞLEM PLANI (uzman, 4s yapı)",
                giris_metin,
                f"🔴 STOP {fx(ls)} (−%{(g - ls) / g * 100:.1f})",
                f"🎯 HEDEF 1: {fx(L['hedef1'])} (+%{(L['hedef1'] / g - 1) * 100:.1f}) • "
                f"HEDEF 2: {fx(L['hedef2'])} (+%{(L['hedef2'] / g - 1) * 100:.1f}) • R/Ö 1:{L['rr1']:.1f}",
                f"📈 Uzun tutacaksan: kuralın stopu {fx(st)} (−%{(f - st) / f * 100:.1f}, test edilmiş), her gün yukarı taşı",
                " ".join(("✅" if ok else "❌") + " " + ad for ad, ok in d["olcut"])]
        cizim = dict(a)
        cizim["senaryo"] = {**L, "risk_yuzde": L.get("risk_yuzde", 0)}
        try:
            url = uzman.mum_grafigi(d["dort"], cizim, f"{x['ad']} 4s — {'💎 elit' if d['elit'] else 'fırsat'} {d['puan']}/5")
        except Exception:
            url = None
    else:
        sat += [f"🟢 AL ~{fx(f)} • 🔴 STOP {fx(st)} (−%{(f - st) / f * 100:.1f}, kuralın stopu)",
                f"🎯 2R hedef: {fx(f + 2 * (f - st))} • uzman analizi için veri yetersiz"]
    f, st = plan_giris, plan_stop
    b = boyut_satiri(f, st)
    if b:
        sat.append(b)
    risk = (f - st) / f if f else 0
    if risk > 0:
        k_max = int(1 / (risk + strateji.BAKIM_TEMINATI))
        sat.append(f"⚖️ Likidasyon sınırı ~{k_max}x (öneri değil): üstünde stop çalışmadan hesap sıfırlanır"
                   if k_max >= 1 else "⚖️ Bu stop çok uzak: kaldıraç kullanma")
    sat.append("⚠️ Tavsiye değildir • bot işlem açmaz")
    dugme = [("🧠 Tam analiz", f"/uzman {d['sym']}"), ("⚡ Plan", f"/plan {d['sym']}")]
    if not x["listede"]:
        dugme.append(("👁 İzle", f"/izle {d['sym']}"))
    return "\n".join(sat), url, satir_dugmeler(dugme, 3)


def firsat_gonder(tg, d: dict) -> None:
    metin, url, dugme = firsat_kart(d)
    if tg.misafir_mi:
        dugme = {"inline_keyboard": [[b for b in r if b["callback_data"].split()[0] in MISAFIR_KOMUTLAR]
                                     for r in dugme["inline_keyboard"]]}
    if not url or not tg.foto_gonder(url, metin, dugme):
        tg.gonder(metin, dugme)


def firsatlari_degerlendir(son_sonuc: list[dict], tum: dict | None) -> list[dict]:
    from concurrent.futures import ThreadPoolExecutor
    adaylar = taze_adaylar(son_sonuc, tum)[:25]
    if not adaylar:
        return []
    kiyas = _kiyas_getirileri()
    with ThreadPoolExecutor(max_workers=8) as ex:
        sonuc = list(ex.map(lambda x: firsat_degerlendir(x, kiyas), adaylar))
    sonuc.sort(key=lambda d: (not d["elit"], -d["puan"], d["x"]["gun"]))
    return sonuc


def firsat_ozet_mesaji(sonuc: list[dict], baslik: str) -> str:
    elit = [d for d in sonuc if d["elit"]]
    diger = [d for d in sonuc if not d["elit"]]
    sat = [baslik, f"💎 {len(elit)} elit • 🟢 {len(diger)} fırsat (kural son {FIRSAT_GUN} günde AL verdi)"]
    if not sonuc:
        sat.append("🟡 Şu an kriterlere uyan fırsat yok. Beklemek de bir karardır.")
    for d in sonuc[:12]:
        sat.append(f"{'💎' if d['elit'] else '🟢'} {d['x']['ad']} ⭐{d['puan']}/5 • AL ~{kasa.sayi(d['x']['fiyat'])}")
    if len(sonuc) > 12:
        sat.append(f"(+{len(sonuc) - 12} daha)")
    sat.append(FIRSAT_NOTU)
    return "\n".join(sat)


def elit_komutu(tg, son_sonuc: list[dict]) -> None:
    """/elit: şimdi değerlendir, özet + en iyi kartlar fotoğraflı."""
    if time.time() - _TUM_ONBELLEK["zaman"] >= 3 * 3600:
        tg.gonder("⏳ Tüm piyasa taranıyor ve fırsatlar uzman analizinden geçiriliyor (1–3 dk)...")
    else:
        tg.gonder("⏳ Fırsatlar uzman analizinden geçiriliyor (~1 dk)...")
    sonuc = firsatlari_degerlendir(son_sonuc, tum_piyasa_tara())
    tg.gonder(firsat_ozet_mesaji(sonuc, f"💎 FIRSATLAR — {datetime.now():%d.%m %H:%M}"))
    elit = [d for d in sonuc if d["elit"]][:5]
    for d in elit + [d for d in sonuc if not d["elit"]][:FIRSAT_FOTO_SINIR]:
        firsat_gonder(tg, d)


def firsat_bildirimi(tg, tum: dict) -> None:
    """Canlı bildirim: yeni fırsat ve fırsattan elite yükselen her sembol bir kez, fotoğraflı (misafirlere de)."""
    sonuc = firsatlari_degerlendir([], tum)
    d_ = durum_oku()
    kayit = d_.get("_firsat_bildirim")
    ilk = kayit is None
    kayit = {k: v for k, v in (kayit or {}).items() if v.get("zaman", "") >= (datetime.now() - timedelta(days=10)).isoformat()}
    yeni = []
    for d in sonuc:
        anahtar = f"{d['x']['sembol']}|{d['x']['vade']}"
        eski = kayit.get(anahtar, {}).get("sinif")
        sinif = "elit" if d["elit"] else "firsat"
        if eski == sinif or eski == "elit":
            continue
        kayit[anahtar] = {"sinif": sinif, "zaman": datetime.now().isoformat(timespec="minutes")}
        if not ilk or d["elit"]:  # ilk çalıştırmada yalnızca elitler (eski fırsatları yığma)
            yeni.append((d, eski == "firsat"))
            try:
                firsat_kaydet(d)
            except Exception as e:
                print(f"  fırsat kayıt hatası: {type(e).__name__}")
    d_ = durum_oku()
    d_["_firsat_bildirim"] = kayit
    durum_yaz(d_)
    if not yeni:
        return
    elit = [(d, y) for d, y in yeni if d["elit"]][:5]
    diger = [(d, y) for d, y in yeni if not d["elit"]]
    gosterilen = elit + diger[:FIRSAT_FOTO_SINIR]
    for grup_konu in ("kripto", "endeks"):
        secim = [(d, y) for d, y in gosterilen if (d["x"]["grup"] == "kripto") == (grup_konu == "kripto")]
        if not secim:
            continue

        def yolla(secim=secim):
            ust = [f"🔔 CANLI FIRSAT — {datetime.now():%d.%m %H:%M}"]
            for d, yukseldi in secim:
                ust.append(f"{'💎' if d['elit'] else '🟢'} {d['x']['ad']} ⭐{d['puan']}/5"
                           + (" • fırsattan ELİTE yükseldi ⬆️" if yukseldi else ""))
            kalan = [d for d, _ in diger[FIRSAT_FOTO_SINIR:] if (d["x"]["grup"] == "kripto") == (grup_konu == "kripto")]
            if kalan:
                ust.append("Diğer yeni fırsatlar: " + ", ".join(d["x"]["ad"] for d in kalan[:15]) + " • hepsi: /elit")
            ust.append(FIRSAT_NOTU)
            tg.gonder("\n".join(ust))
            for d, _ in secim:
                firsat_gonder(tg, d)
        tg.herkese(yolla, grup_konu)


def taze_al_kontrol(tg) -> None:
    """Tüm piyasayı tarar; son taramadan beri AL'a dönenleri bildirir (ilk tarama sessiz)."""
    if not _TAZE_KILIT.acquire(blocking=False):
        return
    try:
        sonuc = tum_piyasa_tara(zorla=True)
        yeni_durum = {g_: {ad: {"orta": v["orta"], "uzun": v["uzun"]} for ad, v in liste.items()}
                      for g_, liste in sonuc.items()}
        d = durum_oku()
        onceki = d.get("_taze", {})
        d["_taze"] = yeni_durum
        durum_yaz(d)
        firsat_bildirimi(tg, sonuc)
    except Exception as e:
        print(f"  taze AL hatası: {type(e).__name__}: {str(e)[:120]}")
    finally:
        _TAZE_KILIT.release()


def duyarlilik_mesaji() -> str:
    vix = None
    try:
        vix = yahoo("^VIX", "1d", "1mo")[-1]["c"]
    except Exception:
        pass
    return duyarlilik.mesaj(vix)


HABER_GRUPLARI = {
    "investing": ("📊 Investing.com (Türkçe)", ["inv_tr_ekonomi", "inv_tr_doviz", "inv_tr_kripto", "inv_tr_borsa"]),
    "kripto": ("₿ Kripto (Investing, CoinDesk, Cointelegraph)", ["inv_tr_kripto", "inv_kripto", "coindesk", "cointelegraph"]),
    "forex": ("💱 Döviz / forex (Investing)", ["inv_tr_doviz", "inv_forex"]),
    "abd": ("🇺🇸 ABD piyasaları (CNBC, Investing)", ["cnbc", "inv_ekonomi", "inv_borsa"]),
    "turkiye": ("🇹🇷 Türkiye (AA Ekonomi, Investing TR)", ["aa_ekonomi", "inv_tr_ekonomi", "inv_tr_borsa"]),
}
HABER_SN = 20 * 60  # haber nabzı sıklığı
TUM_AKISLAR = list(kaynaklar.RSS_AKISLARI)


def rss_haber_metni(grup: str, adet: int = 6, link: bool = False) -> str:
    baslik, kodlar = HABER_GRUPLARI[grup]
    liste = kaynaklar.coklu_haber(kodlar, adet, saat=48)
    if not liste:
        return f"{baslik}\nHaber alınamadı."
    sat = [baslik]
    for h in liste:
        z = h["zaman"].astimezone().strftime("%d.%m %H:%M") if h["zaman"] else ""
        sat.append(f"{'⚡' if kaynaklar.onemli_mi(h['baslik']) else '•'} {h['baslik']} ({h['kaynak']}, {z})")
        if link and h["link"]:
            sat.append(f"  {h['link']}")
    return "\n".join(sat)


def haber_nabzi(tg) -> None:
    """Önemli başlıkları (Fed, faiz, enflasyon, SEC, ETF, hack, savaş...) yeni çıktıkça gönderir."""
    d_ = durum_oku()
    if not d_.get("_haber_nabzi", True) or not 8 <= datetime.now().hour <= 23:
        return
    gorulen = d_.get("_haber_gorulen", [])
    ilk = not gorulen
    yeni = []
    for h in kaynaklar.coklu_haber(TUM_AKISLAR, 80, saat=3):
        anahtar = h["baslik"].lower()[:70]
        if anahtar in gorulen or not kaynaklar.onemli_mi(h["baslik"]):
            continue
        gorulen.append(anahtar)
        yeni.append(h)
    d_ = durum_oku()
    d_["_haber_gorulen"] = gorulen[-400:]
    durum_yaz(d_)
    if ilk or not yeni:  # ilk çalıştırmada eski haberleri yığma
        return
    resimli = [h for h in yeni[:5] if h.get("resim")]
    yazili = [h for h in yeni[:5] if not h.get("resim")]
    ogeler = []
    for h in resimli:
        z = h["zaman"].astimezone().strftime("%H:%M") if h["zaman"] else ""
        ogeler.append((h["resim"], f"⚡ {h['baslik']}\n{h['kaynak']} • {z}\n{h['link']}"))
    sat = []
    if yazili or len(yeni) > 5:
        sat = ["⚡ ÖNEMLİ HABER"]
        for h in yazili:
            z = h["zaman"].astimezone().strftime("%H:%M") if h["zaman"] else ""
            sat += [f"• {h['baslik']} ({h['kaynak']} {z})", f"  {h['link']}"]
        if len(yeni) > 5:
            sat.append(f"(+{len(yeni) - 5} haber daha: /haber)")

    def yolla():
        if ogeler and not tg.album_gonder(ogeler):
            tg.gonder("\n".join(["⚡ ÖNEMLİ HABER"] + [c for _, c in ogeler]))
        if sat:
            tg.gonder("\n".join(sat))
    tg.herkese(yolla, "haber")


def resimli_haberler(tg, grup: str = "", adet: int = 6) -> int:
    """Haberleri kapak resmiyle albüm olarak gönderir (Investing, CoinDesk, Cointelegraph, MarketWatch)."""
    kodlar = HABER_GRUPLARI[grup][1] if grup in HABER_GRUPLARI else ["inv_tr_ekonomi", "inv_tr_kripto", "inv_tr_doviz", "coindesk", "marketwatch"]
    try:
        liste = [h for h in kaynaklar.coklu_haber(kodlar, 30, saat=48) if h.get("resim")][:adet]
    except Exception:
        return 0
    ogeler = []
    for h in liste:
        z = h["zaman"].astimezone().strftime("%d.%m %H:%M") if h["zaman"] else ""
        ogeler.append((h["resim"], f"{'⚡ ' if kaynaklar.onemli_mi(h['baslik']) else '📰 '}{h['baslik']}\n"
                                   f"{h['kaynak']} • {z}\n{h['link']}"))
    return tg.album_gonder(ogeler)


def sembol_eylem_dugmeleri(sym: str, haric: str = "") -> dict:
    secenek = [("🧠 Uzman analizi", f"/uzman {sym}"), ("⚡ İşlem planı", f"/plan {sym}"),
               ("📈 Geçmiş analiz", f"/analiz {sym}"), ("🔍 Detay", f"/detay {sym}"),
               ("⏰ Alarm kur", f"/alarm {sym}"), ("👁 Listeme ekle", f"/izle {sym}")]
    return satir_dugmeler([x for x in secenek if not x[1].startswith(haric)] if haric else secenek, 2)


def detay_grafigi(tg, pair: str) -> None:
    """Detay için grafik: kripto/borsa → kural grafiği (geçmiş AL/SAT oklarıyla); forex → uzman mum grafiği."""
    try:
        if tur(pair) == "forex":
            a, dort = uzman_verisi(pair)
            url = uzman.mum_grafigi(dort, a, f"{pair} 4 saatlik — seviyeler ve senaryo")
            if url:
                tg.foto_gonder(url, f"{pair} 4 saatlik grafik")
        else:
            grafik_gonder(tg, pair)
    except Exception as e:
        print(f"  detay grafiği hatası: {type(e).__name__}")


# İddaa botu aynı tablette ayrı klasörde çalışır. Bu bot ona DOKUNMAZ; yalnızca dosyalarını okuyup
# sahibe zip olarak yollar (kullanıcı tablete gitmeden kodu ve kupon geçmişini paylaşabilsin diye).
IDDAA_KLASOR = Path(os.environ.get("IDDAA_KLASOR", str(Path.home() / "bot")))
IDDAA_ATLA = {"__pycache__", "cache", ".git"}
IDDAA_UZANTI = {".py", ".json", ".txt", ".sh", ".csv", ".md", ".log"}
IDDAA_DOSYA_SINIR = 5_000_000      # dosya başına
IDDAA_TOPLAM_SINIR = 40_000_000    # Telegram belge sınırı 50 MB
# Paylaşılan pakette token/anahtar kalmasın: Telegram token, Google/xAI/Anthropic/OpenAI anahtarı biçimleri
GIZLI_DESENLER = (r"\d{8,10}:[A-Za-z0-9_\-]{30,}", r"AIza[0-9A-Za-z_\-]{30,}", r"xai-[0-9A-Za-z]{20,}",
                  r"sk-ant-[0-9A-Za-z_\-]{20,}", r"sk-[0-9A-Za-z_\-]{20,}")


def gizlileri_ort(metin: str) -> tuple[str, int]:
    import re
    toplam = 0
    for desen in GIZLI_DESENLER:
        metin, n = re.subn(desen, "GIZLENDI", metin)
        toplam += n
    return metin, toplam


def iddaa_paketi(klasor: Path = None) -> tuple[bytes, str, str] | None:
    """İddaa botu klasörünü zip'ler (metin dosyaları, büyük/önbellek dosyaları hariç, anahtarlar gizlenmiş).
    Döner: (zip baytları, dosya adı, özet) ya da klasör yoksa None."""
    import io
    import zipfile
    klasor = klasor or IDDAA_KLASOR
    if not klasor.is_dir():
        return None
    tampon, eklenen, atlanan, gizlenen, toplam = io.BytesIO(), 0, 0, 0, 0
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_DEFLATED) as z:
        for yol in sorted(klasor.rglob("*")):
            goreli = yol.relative_to(klasor)
            if not yol.is_file() or any(p in IDDAA_ATLA for p in goreli.parts):
                continue
            if yol.suffix.lower() not in IDDAA_UZANTI or yol.stat().st_size > IDDAA_DOSYA_SINIR \
                    or toplam + yol.stat().st_size > IDDAA_TOPLAM_SINIR:
                atlanan += 1
                continue
            try:
                metin, n = gizlileri_ort(yol.read_text(errors="replace"))
            except OSError:
                atlanan += 1
                continue
            gizlenen += n
            veri = metin.encode()
            toplam += len(veri)
            z.writestr(str(goreli), veri)
            eklenen += 1
    ozet = (f"🎲 İddaa botu dosyaları: {eklenen} dosya"
            + (f", {atlanan} dosya atlandı (büyük ya da metin değil)" if atlanan else "")
            + (f", {gizlenen} anahtar/token GİZLENDİ" if gizlenen else "")
            + ".\nBu dosyayı Claude sohbetine ekleyebilirsin. İddaa botuna dokunulmadı.")
    return tampon.getvalue(), f"iddaa_bot_{datetime.now():%Y%m%d_%H%M}.zip", ozet


def kod_paketi() -> tuple[bytes, str] | None:
    """Git'te izlenen dosyalardan zip (gizli/kişisel dosyalar, .env, durum dosyaları girmez)."""
    r_ = subprocess.run(["git", "archive", "--format=zip", "--prefix=forex-bot/", "HEAD"], cwd=KLASOR,
                        capture_output=True, timeout=60)
    if r_.returncode != 0 or not r_.stdout:
        return None
    surum = git("log", "-1", "--format=%h").stdout.strip()
    return r_.stdout, f"forex-bot_v{SURUM}_{surum}.zip"


KOD_ACIKLAMA = ("📦 Botun tüm kodu (gizli anahtarlar ve kişisel kayıtlar YOK).\n\n"
                "EN KOLAY YOL (Termux'ta tek komut, dosya indirmeye gerek yok):\n"
                "cd ~ && git clone https://github.com/gulsunhasan/forex-bot.git forex-bot\n\n"
                "Bu zip'i kullanmak istersen: dosyayı indir, Termux'ta\n"
                "termux-setup-storage (bir kez, izin ver)\n"
                "cd ~ && unzip -o ~/storage/downloads/forex-bot_*.zip\n"
                "Sonra: cd ~/forex-bot && chmod +x *.sh && ./baslat.sh")


def haber_mesaji(konu: str = "") -> str:
    konu = (konu or "").strip().lower().replace("ü", "u").replace("ı", "i")
    try:
        if konu in HABER_GRUPLARI:
            return rss_haber_metni(konu, 10, link=True)
        if konu:
            return kaynaklar.haber_metni(kaynaklar.konu_haberleri(konu, 8), HABER_BASLIK.get(konu, f"📰 {konu}"))
        parcalar = [rss_haber_metni(g_, 4) for g_ in ("investing", "kripto", "abd", "turkiye")]
        return ("\n\n".join(parcalar) + "\n\n⚡ = piyasayı oynatabilecek haber\n"
                "Konu: /haber investing | kripto | forex | abd | turkiye | siyaset | bitcoin ...")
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


# ================================================================ menüler ve düğmeler

# Alt tuşlar (kalıcı klavye): metin → komut
BUTON_KOMUT = {
    "🚦 Sinyaller": "/sinyal", "📊 Durum": "/durum", "🔍 Detay": "/detay", "📈 Analiz": "/analiz",
    "🔎 Tara": "/tara", "📰 Haber": "/haber", "🏛 Siyaset": "/siyaset", "🤖 Yapay zekâ": "/yz",
    "🌍 Piyasa özeti": "/piyasa", "📋 Karne": "/karne", "🗓 Rapor": "/rapor", "💼 Kasa": "/kasa",
    "⏰ Alarmlar": "/alarmlar", "🩺 Sağlık": "/saglik", "☰ Diğer": "/menu",
    "⚡ İşlem planı": "/plan", "🔥 Fırsatlar": "/firsat", "🎯 Canlı fırsat": "/canli", "📈 Grafik": "/grafik", "📒 Sanal portföy": "/sanal", "🛑 Stoplarım": "/stop", "🔗 Binance": "/binance", "🌡 Duyarlılık": "/duyarlilik", "🆕 Taze AL": "/taze", "🌐 Tüm piyasa": "/canli tum", "🧠 Uzman analizi": "/uzman", "🔬 Araştırma": "/arastir",
}
BUTON_KOMUT.update({"🎯 Fırsatlar": "/firsatlar", "🧠 Analiz": "/uzman", "💼 Kasam": "/kasa", "☰ Menü": "/menu"})
# Sade alt tuşlar (kullanıcı kalabalık buldu): 6 ana düğme, gerisi ☰ Menü içinde. Eski düğme metinleri BUTON_KOMUT'ta kalır.
ANA_KLAVYE = {"keyboard": [["🎯 Fırsatlar", "🧠 Analiz", "⚡ İşlem planı"], ["📰 Haber", "💼 Kasam", "☰ Menü"]],
              "resize_keyboard": True, "is_persistent": True}

MENU_KOMUTLARI = [
    ("menu", "Ana menü ve düğmeler"), ("misafirler", "Misafirler: arkadaşların botu kullansın"), ("elit", "💎 Elit ve 🟢 fırsatlar, fotoğraflı"), ("botportfoy", "Bot portföyü: BTC/ETH/SOL kurala göre"), ("dca", "Haftalık akıllı alım"), ("fonlama", "Fonlama arbitrajı tarayıcısı"), ("firsatkarne", "Elit/fırsat karnesi"), ("takvim", "Önemli veri takvimi"), ("firsatlar", "Fırsatlar: tüm tarama seçenekleri"), ("sabah", "Sabah özeti: günün en iyi 3 fırsatı"), ("aksam", "Akşam özeti: bugünün sinyalleri, açık işlemler"), ("akillimod", "Akıllı mod: geçmişte kaybettiren sinyaller sessiz"), ("kod", "Botun kodunu zip olarak indir (Termux kurulumu)"), ("canli", "Canlı fırsat: nereden al, nereden sat, kaldıraç"), ("grafik", "Kural grafiği: mum, AL/SAT, stop"), ("sanal", "Sanal portföy: sinyaller sanal parayla"), ("stop", "Stoplarım: LONG işlemlerin stopları"), ("duyarlilik", "Korku/Açgözlülük, BTC hakimiyeti, fonlama"), ("taze", "Tüm piyasada yeni AL sinyalleri"), ("habernabzi", "Önemli haber bildirimi aç/kapat"), ("arastir", "Piyasa araştırması: DAX/BIST/ABD/forex/coin en iyi adaylar"), ("uzman", "Uzman analizi: trend, seviyeler, takvim, senaryo"),
    ("plan", "İşlem planı: TP, SL, kaldıraç"), ("uzmankarne", "Uzman senaryoları karnesi"),
    ("uzmanbildirim", "Otomatik uzman alarmı aç/kapat"),
    ("firsat", "Günün en çok yükselen/düşen coinleri"), ("sinyal", "Net AL / BEKLE tablosu"), ("karne", "Sinyal karnesi"),
    ("rapor", "Haftalık rapor"), ("durum", "Tüm piyasalar, 3 vade"), ("detay", "Bir sembolün ayrıntısı"),
    ("analiz", "Geçmiş analiz"), ("tara", "Tarama: coinler, BIST, ABD, Almanya, forex"),
    ("izle", "Sembolü ana listeye ekle"), ("izlenenler", "Eklenen semboller"), ("haber", "Haberler"),
    ("siyaset", "ABD siyasetçi işlemleri"), ("yz", "Yapay zekâya sor"), ("piyasa", "Yapay zekâ piyasa özeti"),
    ("kasa", "Kasam, kâr/zarar"), ("islemler", "İşlem kayıtlarım"), ("alarmlar", "Fiyat alarmları"),
    ("alarm", "Alarm kur"), ("son", "Son sinyaller"), ("kaldirac", "Kaldıraç hesabı (20x, 50x)"), ("vade", "Vade bildirimleri"),
    ("binance", "Binance pozisyonlarım (salt okunur)"), ("anahtar", "Yapay zekâ / Binance anahtarı ekle"), ("yzsec", "Yapay zekâ seç"), ("yedek", "Yedek al"), ("saglik", "Bot sağlık durumu"), ("guncelle", "Botu güncelle"), ("yardim", "Yardım"),
]

YZ_HAZIR = {
    "1": "Bugün piyasalarda neler oluyor? Kripto, borsalar ve altın için kısa özet ver.",
    "2": "Son kripto haberlerini yorumla: BTC, ETH, SOL için önemli gelişmeler neler?",
    "3": "ABD Kongre üyelerinin son açıklanan hisse işlemleri neler? Öne çıkan alımlar ve satımlar.",
    "4": "BIST100 ve Türkiye ekonomisi için bu hafta önemli haberler ve riskler neler?",
    "5": "Bu hafta takvimde önemli ekonomik veri ve faiz kararları neler, piyasaları nasıl etkileyebilir?",
    "6": "Botun şu anki sinyalleri ve haberler birbiriyle uyumlu mu? Çelişen yerleri anlat.",
}
YZ_HAZIR_AD = {"1": "🌍 Bugün piyasalar", "2": "₿ Kripto haberleri", "3": "🏛 Kongre işlemleri",
               "4": "🇹🇷 BIST ve Türkiye", "5": "📅 Haftanın takvimi", "6": "⚖️ Sinyal–haber uyumu"}


def satir_dugmeler(secenekler: list[tuple[str, str]], sutun: int = 3) -> dict:
    """[(etiket, callback komutu)] → mesaj altı seçmeli düğmeler."""
    satirlar = [secenekler[i:i + sutun] for i in range(0, len(secenekler), sutun)]
    return {"inline_keyboard": [[{"text": e, "callback_data": k[:64]} for e, k in sat] for sat in satirlar]}


def sembol_dugmeleri(komut: str, pairs: list[str]) -> dict:
    liste = list(dict.fromkeys(pairs + [x for x in ("BIST30", "DOW", "GUMUS", "PETROL") if x not in pairs]))
    return satir_dugmeler([(x, f"{komut} {x}") for x in liste], 4)


MISAFIR_KLAVYE = {"keyboard": [["🎯 Fırsatlar", "🧠 Analiz", "⚡ İşlem planı"], ["📰 Haber", "🚦 Sinyaller", "☰ Menü"]],
                  "resize_keyboard": True, "is_persistent": True}

FIRSAT_DUGMELER = satir_dugmeler([
    ("💎 Elit + fırsatlar (analizli, fotoğraflı)", "/elit"),
    ("💼 Bot portföyü (test: 3/3 dönem kârlı)", "/botportfoy"),
    ("📅 Haftalık akıllı alım", "/dca"), ("💰 Fonlama arbitrajı", "/fonlama"),
    ("📋 Fırsat karnesi (elit gerçekten iyi mi?)", "/firsatkarne"),
    ("🎯 Canlı fırsat (listem)", "/canli"), ("🌐 Tüm piyasa", "/canli tum"), ("🆕 Taze AL", "/taze"),
    ("🔬 Borsa araştır (DAX/BIST/ABD)", "/arastir"), ("🧠 Uzman taraması", "/uzman tara"), ("🔥 Günün hareketlileri", "/firsat"),
    ("🔎 Coin tara", "/tara"), ("☀️ Sabah özeti (en iyi 3)", "/sabah"), ("🌙 Akşam özeti", "/aksam")], 1)

MISAFIR_MENU = satir_dugmeler([
    ("🚦 Sinyaller", "/sinyal"), ("📊 Durum", "/durum"), ("🔍 Detay", "/detay"),
    ("📈 Grafik", "/grafik"), ("🌡 Duyarlılık", "/duyarlilik"), ("☀️ Sabah özeti", "/sabah"),
    ("📋 Karne", "/karne"), ("🕘 Son sinyaller", "/son"), ("⚡ Kaldıraç hesabı", "/kaldirac"),
    ("📒 Sanal portföy", "/sanal"), ("🏛 Siyaset", "/siyaset"), ("🔔 Bildirimlerim", "/bildirimlerim"),
    ("💼 Bot portföyü", "/botportfoy"), ("📅 Haftalık alım", "/dca"), ("💰 Fonlama", "/fonlama"),
    ("📋 Fırsat karnesi", "/firsatkarne"), ("🗓 Veri takvimi", "/takvim"), ("❓ Yardım", "/yardim")], 3)

DIGER_DUGMELER = satir_dugmeler([
    ("🚦 Sinyaller", "/sinyal"), ("📊 Durum", "/durum"), ("🔍 Detay", "/detay"),
    ("📈 Grafik", "/grafik"), ("🌍 Piyasa özeti", "/piyasa"), ("🌡 Duyarlılık", "/duyarlilik"),
    ("🛑 Stoplarım", "/stop"), ("📒 Sanal portföy", "/sanal"), ("🧾 İşlemlerim", "/islemler"),
    ("📋 Karne", "/karne"), ("🗓 Rapor", "/rapor"), ("🕘 Son sinyaller", "/son"),
    ("⏰ Alarmlar", "/alarmlar"), ("➕ Alarm kur", "/alarm"), ("⚡ Kaldıraç hesabı", "/kaldirac"),
    ("🤖 Yapay zekâ", "/yz"), ("🏛 Siyaset", "/siyaset"), ("🔗 Binance", "/binance"),
    ("💵 Sermaye gir", "/nakit"), ("⏱ Vade bildirimleri", "/vade"), ("🩺 Sağlık", "/saglik"),
    ("🗄 Yedek al", "/yedek"), ("🔄 Güncelle", "/guncelle"), ("📦 Kodu indir", "/kod"),
    ("🎲 İddaa dosyaları", "/iddaadosya"), ("🧠 Akıllı mod", "/akillimod"), ("🤖 YZ seç", "/yzsec"), ("🔑 YZ anahtarı", "/anahtar"), ("👥 Misafirler", "/misafirler"), ("📜 Tüm komutlar", "/komutlar"), ("❓ Yardım", "/yardim")], 3)


# ================================================================ misafirler

# Misafir = sahibin onayladığı başka Telegram hesabı. Sinyal/analiz/fırsat/haber görür; sahibin kasası,
# işlemleri, Binance'i, anahtarları, ayarları ve ücretli yapay zekâsı KAPALI (kişisel ve güvenlik).
MISAFIR_KOMUTLAR = {
    "/start", "/yardim", "/help", "/menu", "/firsatlar", "/durum", "/status", "/detay", "/analiz", "/uzman", "/teknik",
    "/arastir", "/araştır", "/arastirma", "/canli", "/canlı", "/canlifirsat", "/grafik", "/chart", "/plan", "/firsat",
    "/fırsat", "/tara", "/taze", "/haber", "/haberler", "/siyaset", "/duyarlilik", "/sinyal", "/karne", "/son",
    "/kaldirac", "/uzmankarne", "/bildirimlerim", "/devam", "/elit", "/botportfoy", "/dca", "/fonlama", "/firsatkarne", "/takvim", "/sabah", "/gunaydin", "/yenisinyaller", "/genis", "/sanal", "/kod",
}


MISAFIR_KONULAR = {"kripto": "🪙 Kripto sinyalleri", "endeks": "📈 Borsa/endeks sinyalleri", "forex": "💱 Forex sinyalleri",
                   "sabah": "☀️ Sabah özeti", "haber": "⚡ Önemli haberler"}
MISAFIR_VARSAYILAN = {"kripto": True, "endeks": True, "forex": True, "sabah": True, "haber": False}


def misafir_istiyor(bilgi: dict, konu: str) -> bool:
    return bilgi.get("ayar", {}).get(konu, MISAFIR_VARSAYILAN.get(konu, True))


def misafir_ayar_mesaji(cid: str) -> tuple[str, dict]:
    bilgi = misafirler().get(cid, {})
    satir = [(f"{'✅' if misafir_istiyor(bilgi, k) else '⬜'} {ad}", f"/bildirimlerim {k}") for k, ad in MISAFIR_KONULAR.items()]
    return ("🔔 Otomatik gelecek bildirimler (dokunarak aç/kapat):", satir_dugmeler(satir, 1))


def misafirler() -> dict:
    return durum_oku().get("_misafirler", {})


def misafir_kaydet(cid: str, bilgi: dict | None) -> None:
    durum = durum_oku()
    liste = durum.setdefault("_misafirler", {})
    if bilgi is None:
        liste.pop(cid, None)
    else:
        liste[cid] = bilgi
    durum_yaz(durum)


# ================================================================ bildirim

class Telegram:
    def __init__(self):
        self.token = os.environ.get("TELEGRAM_TOKEN", "").strip()
        self.sahip = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        self.offset = 0
        self._yerel = threading.local()  # misafire cevap verirken hedef sohbet (yalnızca o iş parçacığında)
        self.istek_bildirilen: set[str] = set()

    @property
    def chat_id(self) -> str:
        return getattr(self._yerel, "hedef", None) or self.sahip

    @property
    def misafir_mi(self) -> bool:
        return self.chat_id != self.sahip

    def hedefle(self, cid: str | None) -> None:
        self._yerel.hedef = cid

    def herkese(self, fn, konu: str | None = None) -> None:
        """fn() önce sahibe, sonra konuyu (kripto/endeks/forex/haber/sabah) isteyen her misafire gönderir."""
        fn()
        for cid, bilgi in misafirler().items():
            if konu and not misafir_istiyor(bilgi, konu):
                continue
            self.hedefle(cid)
            try:
                fn()
            except Exception as e:
                print(f"  misafir gönderim hatası: {type(e).__name__}")
            finally:
                self.hedefle(None)

    @property
    def aktif(self) -> bool:
        return bool(self.token and self.sahip)

    def _api(self, metod: str, params: dict, timeout: int = 20) -> dict:
        url = f"https://api.telegram.org/bot{self.token}/{metod}"
        return http_json(url, urllib.parse.urlencode(params).encode(), timeout=timeout)

    def gonder(self, metin: str, klavye: dict | None = None, sessiz: bool = False) -> None:
        """klavye: reply_markup (alt tuşlar veya mesaj altı seçmeli düğmeler); son parçaya eklenir.
        sessiz: mesaj gelir ama telefon çalmaz/titreşmez (disable_notification)."""
        if not self.aktif:
            return
        parcalar = [metin[i:i + 4000] for i in range(0, len(metin), 4000)] or [""]  # Telegram sınırı 4096
        for n, parca in enumerate(parcalar):
            params = {"chat_id": self.chat_id, "text": parca}
            if sessiz:
                params["disable_notification"] = "true"
            if klavye and n == len(parcalar) - 1:
                params["reply_markup"] = json.dumps(klavye, ensure_ascii=False)
            try:
                self._api("sendMessage", params)
                SAGLIK["tg_son_ok"] = datetime.now()
            except Exception as e:
                SAGLIK["tg_hata"] += 1
                print(f"  Telegram gönderme hatası: {type(e).__name__}")  # URL'de token var, yazdırma

    def dosya_gonder(self, ad: str, icerik: bytes, aciklama: str = "", tur: str = "application/json") -> bool:
        """sendDocument (multipart, standart kütüphane ile)."""
        if not self.aktif:
            return False
        sinir = f"----forexbot{int(time.time() * 1000)}"
        parca = []
        for k, v in (("chat_id", self.chat_id), ("caption", aciklama)):
            parca.append(f'--{sinir}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        parca.append(f'--{sinir}\r\nContent-Disposition: form-data; name="document"; filename="{ad}"\r\n'
                     f"Content-Type: {tur}\r\n\r\n".encode() + icerik + b"\r\n")
        parca.append(f"--{sinir}--\r\n".encode())
        req = urllib.request.Request(f"https://api.telegram.org/bot{self.token}/sendDocument", data=b"".join(parca),
                                     headers={"Content-Type": f"multipart/form-data; boundary={sinir}"})
        try:
            with urllib.request.urlopen(req, timeout=60, context=SSL_CTX) as r:
                return json.load(r).get("ok", False)
        except Exception as e:
            print(f"  Telegram dosya hatası: {type(e).__name__}")
            return False

    def album_gonder(self, ogeler: list[tuple[str, str]]) -> int:
        """Resim albümü (sendMediaGroup, en fazla 10). Olmazsa tek tek gönderir. Gönderilen sayısı."""
        ogeler = [(u, c[:1000]) for u, c in ogeler if u][:10]
        if not self.aktif or not ogeler:
            return 0
        if len(ogeler) >= 2:
            try:
                medya = [{"type": "photo", "media": u, "caption": c} for u, c in ogeler]
                if self._api("sendMediaGroup", {"chat_id": self.chat_id, "media": json.dumps(medya, ensure_ascii=False)},
                             timeout=60).get("ok"):
                    return len(ogeler)
            except Exception as e:
                print(f"  Telegram albüm hatası: {type(e).__name__}")
        return sum(1 for u, c in ogeler if self.foto_gonder(u, c))  # bozuk resim albümü düşürmesin

    def dosya_indir(self, file_id: str, maks: int = 1_000_000) -> bytes:
        bilgi = self._api("getFile", {"file_id": file_id})["result"]
        if bilgi.get("file_size", 0) > maks:
            raise ValueError("dosya çok büyük")
        req = urllib.request.Request(f"https://api.telegram.org/file/bot{self.token}/{bilgi['file_path']}")
        with urllib.request.urlopen(req, timeout=60, context=SSL_CTX) as r:
            return r.read(maks + 1)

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
            cq = u.get("callback_query")
            if cq:  # mesaj altı seçmeli düğmeye basıldı
                cq_id = str((cq.get("message") or {}).get("chat", {}).get("id"))
                if cq_id != self.sahip and cq_id in misafirler():
                    try:
                        self._api("answerCallbackQuery", {"callback_query_id": cq["id"]})
                    except Exception:
                        pass
                    veri = cq.get("data", "")
                    if veri.startswith("/"):
                        parca = veri.split(maxsplit=1)
                        komutlar.append(["__misafir", cq_id, parca[0].lower()] + parca[1:])
                    continue
                if cq_id == self.sahip:
                    try:
                        self._api("answerCallbackQuery", {"callback_query_id": cq["id"]})
                    except Exception:
                        pass
                    veri = cq.get("data", "")
                    if veri.startswith("/"):
                        parca = veri.split(maxsplit=1)
                        komutlar.append([parca[0].lower()] + parca[1:])
                continue
            msg = u.get("message") or {}
            metin = BUTON_KOMUT.get(msg.get("text", "").strip(), msg.get("text", ""))
            gonderen = str(msg.get("chat", {}).get("id"))
            if gonderen != self.sahip:
                if msg.get("chat", {}).get("type") != "private" or not gonderen or gonderen == "None":
                    continue
                if gonderen in misafirler():
                    if metin.startswith("/"):
                        parca = metin.split(maxsplit=1)
                        komutlar.append(["__misafir", gonderen, parca[0].split("@")[0].lower()] + parca[1:])
                    elif metin.strip():
                        komutlar.append(["__misafir", gonderen, "/yardim"])
                elif gonderen not in self.istek_bildirilen:  # tanımadığımız kişi: sahibe onay isteği
                    self.istek_bildirilen.add(gonderen)
                    c = msg.get("chat", {})
                    ad = (c.get("first_name", "") + " " + c.get("last_name", "")).strip() or "?"
                    if c.get("username"):
                        ad += f" (@{c['username']})"
                    komutlar.append(["__istek", gonderen, ad])
                continue
            if msg.get("document") and (msg.get("caption") or "").strip().lower().startswith("/geriyukle"):
                komutlar.append(["/geriyukle", msg["document"]["file_id"]])
                continue
            if metin.startswith("/"):
                parca = metin.split(maxsplit=1)
                komutlar.append([parca[0].split("@")[0].lower()] + parca[1:])
            elif metin.strip():
                komutlar.append(["__metin", metin.strip(), str(msg.get("message_id", ""))])
        return komutlar

    def foto_gonder(self, url: str, aciklama: str = "", klavye: dict | None = None) -> bool:
        if not self.aktif:
            return False
        try:
            params = {"chat_id": self.chat_id, "photo": url, "caption": aciklama[:1000]}
            if klavye:
                params["reply_markup"] = json.dumps(klavye, ensure_ascii=False)
            return self._api("sendPhoto", params, timeout=40).get("ok", False)
        except Exception as e:
            print(f"  Telegram foto hatası: {type(e).__name__}")
            return False

    def mesaj_sil(self, message_id: str) -> bool:
        try:
            return self._api("deleteMessage", {"chat_id": self.chat_id, "message_id": message_id}).get("ok", False)
        except Exception:
            return False

    def menu_kur(self) -> None:
        """Telegram'ın 'Menü' düğmesine komut listesini yükler."""
        if not self.token:
            return
        try:
            self._api("setMyCommands", {"commands": json.dumps(
                [{"command": k, "description": a} for k, a in MENU_KOMUTLARI], ensure_ascii=False)})
        except Exception as e:
            print(f"  Menü kurulamadı: {type(e).__name__}")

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
    # yarım yazılmış dosya kalmasın; iş parçacığı başına ayrı geçici dosya (aynı anda yazan iki iş çakışmasın)
    gecici = DURUM_DOSYASI.with_suffix(f".{threading.get_ident()}.tmp")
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
    bas = time.time()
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
                metin = sinyal_mesaji(a, yeni=True)
                # Akıllı mod: geçmişte zarar ettiren sinyal yine gelir ama sessiz (telefon çalmaz) ve işaretli.
                kotu = akilli_mod_acik() and gecmis_zararda(a)
                if kotu:
                    metin = AKILLI_SESSIZ_BASLIK + "\n" + metin
                if vade not in sessiz:
                    tg.herkese(lambda m=metin, k=kotu: tg.gonder(m, sessiz=k), tur(a["pair"]))
                    if not kotu:
                        mac_bildirimi(metin.split("\n")[0], metin.split("\n")[1])
                with LOG_DOSYASI.open("a") as f:
                    f.write(f"{datetime.now():%Y-%m-%d %H:%M}\t{a['pair']}\t{a['durum']}\t{a['fiyat']}"
                            f"\t{a.get('neden', '')}\t{vade}\n")
            durum[anahtar] = {"durum": a["durum"], "zaman": a["zaman"]}
    durum_yaz(durum)
    SAGLIK["son_kontrol"], SAGLIK["kontrol_sure"] = datetime.now(), time.time() - bas
    SAGLIK["kontrol_sayisi"] += 1
    SAGLIK["son_hatalar"] = {s["pair"]: s["hata"] for s in sonuclar if "hata" in s}
    SAGLIK["kaynaklar"] = {s["pair"]: s.get("kaynak", "") for s in sonuclar if "hata" not in s}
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
    "• 10x / 20x / 50x: 9 coin, 4 kural, tüm dönemlerde hesap sıfırlandı\n"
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

KISA_YARDIM = ("🤖 Sinyal botu v" + SURUM + " — nasıl kullanılır?\n\n"
               "🎯 Fırsatlar → kurala göre şu an alınabilecekler: AL • STOP • hedef • ne kadar gir\n"
               "🧠 Analiz → bir sembolün uzman analizi + grafik (yaz: /uzman BTC)\n"
               "⚡ İşlem planı → kaldıraçla kâr al / zarar kes seviyeleri (yaz: /plan ETH)\n"
               "📰 Haber → resimli son haberler\n"
               "💼 Kasam → kendi işlemlerin ve kâr/zarar\n"
               "☰ Menü → diğer her şey (sinyaller, grafik, alarm, Binance, misafirler, ayarlar)\n\n"
               "Otomatik gelenler: yeni AL/SAT sinyali, 09:00 sabah özeti, stop/kâr uyarıları, önemli haberler.\n"
               "Tüm komut listesi: /komutlar\n"
               "⚠️ Bot işlem açmaz, yatırım tavsiyesi değildir.")

YARDIM = ("🤖 Sinyal botu v" + SURUM + "\n"
          "/durum — tüm pariteler, 3 vade\n"
          "/detay BTC — bir paritenin ayrıntısı (stop, kaldıraç, risk)\n"
          "/analiz SP500 — geçmiş analiz + 1 aylık olası aralık\n"
          "/haber — global, Türkiye, kripto haberleri (/haber bitcoin)\n"
          "/siyaset — ABD siyasetçi hisse işlemleri haberleri\n"
          "/yz soru — yapay zekâya sor (web'de arar)\n"
          "/piyasa — yapay zekâ ile günün piyasa özeti\n"
          "/uzman EURUSD — uzman analizi: günlük/4s/1s trend, destek-direnç, pivot,\n"
          "   Fibonacci, mum formasyonu, haber takvimi, senaryo (giriş/stop/hedef) + mum grafiği\n"
          "/uzman tara — forex + coinler + listende senaryo olanlar\n"
          "/arastir dax — piyasa araştırması: DAX 40 / BIST / ABD / forex / coinlerin hepsini\n"
          "   analiz edip en iyi 🟢 LONG ve 🟣 SHORT adaylarını giriş-stop-hedefle verir\n"
          "/uzmankarne — takip edilen senaryoların sonucu (saatte bir kontrol, otomatik alarm)\n"
          "/plan ETH 5000 20 100 50 — işlem planı: giriş, kâr al, stop, likidasyon,\n"
          "   grafik ve geçmiş isabet (pozisyon $, kaldıraç, hedef kâr $, en fazla zarar $)\n"
          "/canli — canlı fırsat: AL, STOP, kaldıraç 1x–100x • /canli tum — tüm coin ve hisseler\n"
          "/grafik ETH — kural grafiği (mum, ortalama, geçmiş AL/SAT, stop)\n"
          "/habernabzi — önemli haber bildirimleri (Investing.com, CoinDesk, CNBC...)\n"
          "/sanal — sanal portföy: bot sinyallerine sanal parayla girer/çıkar, kaldıraç karşılaştırması\n"
          "/stop — kayıtlı ve Binance'teki LONG işlemlerinin güncel stopları (her sabah + stopa yaklaşınca uyarı)\n"
          "/binance — Binance pozisyonların (salt okunur): K/Z, likidasyon, kuralın stopu • /binance sil\n"
          "/duyarlilik — Korku/Açgözlülük, BTC hakimiyeti, fonlama, VIX\n"
          "/taze — tüm piyasada yeni AL'a dönenler (otomatik: 12, 16, 20)\n"
          "/firsat — günün en çok yükselen/düşen coinleri\n"
          "/sinyal — net AL / BEKLE tablosu\n"
          "/karne — sinyal karnesi (canlı + geçmiş)\n"
          "/rapor — haftalık rapor (pazar günleri otomatik)\n"
          "/anahtar — yapay zekâ anahtarını Telegram'dan ekle\n"
          "/yzsec — kullanılacak yapay zekâyı seç\n"
          "/son — son sinyaller\n"
          "/tara — tarama: tüm Binance coinleri, BIST, ABD, Almanya, forex\n"
          "/izle THYAO — sembolü ana listeye ekle (15 dk'da bir izlenir)\n"
          "/izlemeden THYAO • /izlenenler\n"
          "Her sabah 09:00: tüm coin ve hisselerde yeni AL/SAT özeti\n\n"
          "💼 Kendi işlemlerin (bot işlem açmaz):\n"
          "/nakit 10000 USD — başlangıç sermayesi\n"
          "/al BTC 0.01 60000 [2x] • /sat BTC 0.01 65000\n"
          "/kasa — pozisyonlar, kâr/zarar • /islemler • /islemsil NO\n"
          "/alarm BTC 65000 • /alarmlar • /alarmsil NO\n"
          "/yedek — kayıtları dosya olarak gönder (pazar günleri otomatik)\n"
          "/geriyukle — yedek dosyasını açıklamaya bunu yazarak gönder\n"
          "/saglik — bot sağlık durumu\n\n"
          "/kaldirac BTC 20 — 20x/50x dahil kaldıraç hesabı, likidasyon fiyatı\n"
          "/vade — vadeler ve bildirim ayarı\n"
          "/kapat kisa • /ac kisa — vade bildirimini kapat/aç\n"
          "/guncelle — GitHub'dan güncelle ve yeniden başlat\n"
          "/yardim — bu mesaj\n\n"
          "Kripto uzun vade (günlük SMA200 + %15 stop) ana sinyaldir.\n"
          "Borsa/emtia risk göstergesidir, forex bilgi amaçlıdır.\n"
          "Semboller: BTC ETH PEPE (tüm Binance), THYAO GARAN (BIST), AAPL NVDA (ABD),\n"
          "SAP SIE (DAX), BIST100 DAX SP500 NASDAQ ALTIN, EURUSD USDTRY vb. Her sinyalde bot kaldıraç önerisi (x),\n"
          "%1 risk büyüklüğü ve stop yazar.\n"
          "Bot işlem açmaz; yatırım tavsiyesi değildir.")


# Dakikalar süren taramalar ayrı iş parçacığında: bu sırada diğer düğmeler hemen cevap verir.
YAVAS_KOMUTLAR = {"/canli", "/canlı", "/canlifirsat", "/arastir", "/araştır", "/arastirma", "/tara", "/taze",
                  "/sabah", "/gunaydin", "/uzman", "/teknik", "/rapor", "/piyasa", "/yz", "/kaldirac", "/firsat",
                  "/fırsat", "/plan", "/haber", "/haberler", "/siyaset", "/analiz", "/detay", "/grafik", "/chart"}
_ARKA_SINIR = threading.BoundedSemaphore(3)


def yavas_mi(k: list[str]) -> bool:
    """Argümanlı tarama/analiz komutları (argümansızlar yalnızca seçenek düğmesi gösterir) + her zaman uzun sürenler."""
    ic = k[2:] if k[0] == "__misafir" else k
    if not ic:
        return False
    if ic[0] in ("/aksam", "/akşam", "/elit", "/fonlama", "/botportfoy", "/dca", "/canli", "/canlı", "/canlifirsat", "/sabah", "/gunaydin", "/rapor", "/firsat", "/fırsat", "/taze", "/haber", "/haberler", "/siyaset", "/piyasa"):
        return True
    return ic[0] in YAVAS_KOMUTLAR and len(ic) > 1


def arka_planda(k: list[str], pairs: list[str], tg, son_sonuc: list[dict]) -> None:
    if not _ARKA_SINIR.acquire(blocking=False):
        hedef = k[1] if k[0] == "__misafir" else None
        tg.hedefle(hedef)
        tg.gonder("⏳ Şu an 3 uzun işlem çalışıyor. Biri bitince tekrar dene.")
        tg.hedefle(None)
        return

    def calis_():
        try:
            komut_isle(k, pairs, tg, son_sonuc)
        except Exception as e:
            print(f"  arka plan komut hatası {k[:3]}: {type(e).__name__}: {str(e)[:150]}")
            try:
                tg.gonder(f"❗ İşlem tamamlanamadı ({type(e).__name__}). Tekrar dene.")
            except Exception:
                pass
        finally:
            tg.hedefle(None)
            _ARKA_SINIR.release()
    threading.Thread(target=calis_, daemon=True).start()


def misafir_komutu(k: list[str], pairs: list[str], tg: Telegram, son_sonuc: list[dict]) -> list[dict]:
    """["__misafir", cid, komut, arg?]: izinli komutu misafirin sohbetine cevaplar."""
    cid, ic = k[1], k[2:]
    if cid not in misafirler():
        return son_sonuc
    tg.hedefle(cid)
    try:
        ad, arg = ic[0], (ic[1].strip() if len(ic) > 1 else "")
        if ad not in MISAFIR_KOMUTLAR or (ad == "/sanal" and arg):
            tg.gonder("🔒 Bu özellik yalnızca bot sahibine açık. ☰ Menü'den diğerlerini kullanabilirsin.", MISAFIR_KLAVYE)
            return son_sonuc
        if ad == "/bildirimlerim":
            if arg in MISAFIR_KONULAR:
                bilgi = misafirler().get(cid, {})
                ayar = {**MISAFIR_VARSAYILAN, **bilgi.get("ayar", {})}
                ayar[arg] = not ayar[arg]
                misafir_kaydet(cid, {**bilgi, "ayar": ayar})
            tg.gonder(*misafir_ayar_mesaji(cid))
            return son_sonuc
        if ad in ("/start", "/yardim", "/help"):
            tg.gonder("🤖 Sinyal botu — misafir erişimi\n\n"
                      "🎯 Fırsatlar: kurala göre alımdaki coin/hisseler, AL • STOP • hedef\n"
                      "🧠 Analiz: uzman analizi + grafik (örn. /uzman BTC)\n"
                      "⚡ İşlem planı: kaldıraç, kâr al, zarar kes (örn. /plan ETH)\n"
                      "📰 Haber • 🚦 Sinyaller • ☰ Menü\n\n"
                      "Yeni sinyaller ve sabah özeti sana da otomatik gelir. Ayarla: 🔔 /bildirimlerim\n"
                      "⚠️ Bot işlem açmaz, yatırım tavsiyesi değildir. 10x+ kaldıraç testlerde hesabı sıfırladı.",
                      MISAFIR_KLAVYE)
            return son_sonuc
        return komut_isle(ic, pairs, tg, son_sonuc)
    finally:
        tg.hedefle(None)


def komut_isle(k: list[str], pairs: list[str], tg: Telegram, son_sonuc: list[dict]) -> list[dict]:
    if k[0] == "__misafir":
        return misafir_komutu(k, pairs, tg, son_sonuc)
    ad, arg = k[0], (k[1].strip() if len(k) > 1 else "")
    if ad != "__metin" and not tg.misafir_mi:
        BEKLEYEN_ANAHTAR.clear()  # başka bir komut gelirse anahtar bekleme iptal
    if ad in ("/durum", "/status"):
        son_sonuc = hepsini_analiz_et(pairs)
        tg.gonder(durum_tablosu(son_sonuc))
    elif ad == "/detay":
        pair = arg.split()[0].upper().replace("/", "") if arg else ""
        if not pair:
            tg.gonder("🔍 Hangi sembolün ayrıntısı?", sembol_dugmeleri("/detay", pairs))
        else:
            detay_grafigi(tg, pair)
            kisa_gonder(tg, detay_mesaji(hepsini_analiz_et([pair])[0]), sembol_eylem_dugmeleri(pair, "/detay"))
    elif ad == "/analiz":
        if arg:
            sym = arg.split()[0].upper()
            veri: dict = {}
            metin = analiz_mesaji(sym, veri)
            if veri.get("a"):
                aa = veri["a"]
                url = uzman.analiz_grafigi(veri["m"], f"{sym} — 1 yıllık grafik ve 1 aylık olası aralık",
                                           aa["bant_68"], aa["bant_95"])
                if url:
                    tg.foto_gonder(url, f"{sym}: siyah kapanış • turuncu SMA50 • mavi SMA200 • sağda 1 aylık istatistiksel aralık")
            kisa_gonder(tg, metin, sembol_eylem_dugmeleri(sym, "/analiz"))
        else:
            tg.gonder("📈 Hangi sembolün geçmiş analizi?", sembol_dugmeleri("/analiz", pairs))
    elif ad in ("/haber", "/haberler"):
        konu_ = (arg or "").strip().lower()
        if not konu_ or konu_ in HABER_GRUPLARI:
            resimli_haberler(tg, konu_)
        tg.gonder(haber_mesaji(arg), satir_dugmeler([
            ("🌍 Global", "/haber global"), ("🇹🇷 Türkiye", "/haber turkiye"), ("₿ Kripto", "/haber kripto"),
            ("💱 Forex", "/haber forex"), ("🏛 Siyaset", "/haber siyaset"), ("🥇 Altın", "/haber altın fiyatı")]))
    elif ad in ("/kod", "/indir"):
        paket = kod_paketi()
        if not paket:
            tg.gonder("❗ Kod paketi oluşturulamadı.\n\n" + KOD_ACIKLAMA)
        elif not tg.dosya_gonder(paket[1], paket[0], KOD_ACIKLAMA[:1000], "application/zip"):
            tg.gonder("❗ Dosya gönderilemedi.\n\n" + KOD_ACIKLAMA)
    elif ad in ("/iddaadosya", "/iddaa"):
        paket = iddaa_paketi()
        if not paket:
            tg.gonder(f"❗ İddaa botu klasörü bulunamadı ({IDDAA_KLASOR}).")
        elif not tg.dosya_gonder(paket[1], paket[0], paket[2][:1000], "application/zip"):
            tg.gonder("❗ Dosya gönderilemedi (internet ya da boyut). Tekrar dene.")
    elif ad == "/siyaset":
        tg.gonder(siyaset_mesaji())
    elif ad in ("/yz", "/ai", "/sor"):
        if arg in YZ_HAZIR:
            arg = YZ_HAZIR[arg]
        if not arg:
            tg.gonder(f"🤖 Yapay zekâ: {yz_adi()}. Bir soru seç ya da yaz: /yz sorunuz",
                      satir_dugmeler([(YZ_HAZIR_AD[k], f"/yz {k}") for k in YZ_HAZIR], 2))
        else:
            tg.gonder(f"🤖 Düşünüyorum ({yz_adi()})...")
            tg.gonder(yz_yanit(arg, son_sonuc))
    elif ad == "/piyasa":
        tg.gonder(f"🤖 Piyasa özeti hazırlanıyor ({yz_adi()})...")
        tg.gonder(yz_yanit(PIYASA_SORUSU, son_sonuc))
    elif ad == "/son":
        tg.gonder(son_sinyaller())
    elif ad in ("/kaldirac", "/risk"):
        parca = arg.replace("x", " ").replace("X", " ").split()
        if len(parca) >= 2:
            try:
                tg.gonder(kaldirac_hesap_mesaji(parca[0], float(parca[1])))
            except ValueError:
                tg.gonder("Kullanım: /kaldirac BTC 20")
        elif len(parca) == 1:
            tg.gonder(f"⚡ {parca[0].upper()} için kaç x?", satir_dugmeler(
                [(f"{k}x", f"/kaldirac {parca[0].upper()} {k}") for k in (2, 3, 5, 10, 20, 50)], 3))
        else:
            tg.gonder(KALDIRAC_BILGI + "\n\n🧮 Hesaplayıcı: sembol seç ya da yaz: /kaldirac BTC 20",
                      sembol_dugmeleri("/kaldirac", pairs))
    elif ad == "/vade":
        sessiz = sessiz_vadeler()
        tg.gonder(vade_mesaji(), satir_dugmeler(
            [((f"🔔 {strateji.VADE_AD[v]} aç" if v in sessiz else f"🔕 {strateji.VADE_AD[v]} kapat"),
              (f"/ac {v}" if v in sessiz else f"/kapat {v}")) for v in VADELER], 1))
    elif ad in ("/kapat", "/ac"):
        if arg:
            tg.gonder(bildirim_ayarla(arg.split()[0], ad == "/ac"))
        else:
            tg.gonder("Hangi vade?", satir_dugmeler([(strateji.VADE_AD[v], f"{ad} {v}") for v in VADELER]))
    elif ad == "/menu":
        tg.gonder("☰ Menü:", MISAFIR_MENU if tg.misafir_mi else DIGER_DUGMELER)
    elif ad == "__istek":
        cid, kim = k[1], k[2] if len(k) > 2 else "?"
        tg.gonder(f"👤 {kim} botu kullanmak istiyor.\nOnaylarsan sinyalleri, fırsatları, analizleri ve haberleri görür; "
                  "kasanı, işlemlerini, Binance'ini ve anahtarlarını GÖREMEZ.",
                  satir_dugmeler([("✅ Onayla", f"/misafir_onay {cid}"), ("❌ Reddet", f"/misafir_red {cid}")], 2))
        _MISAFIR_ADAY[cid] = kim
    elif ad == "/misafir_onay" and arg:
        cid = arg.split()[0]
        kim = _MISAFIR_ADAY.get(cid, misafirler().get(cid, {}).get("ad", cid))
        misafir_kaydet(cid, {"ad": kim, "zaman": datetime.now().isoformat(timespec="minutes")})
        tg.gonder(f"✅ {kim} misafir olarak eklendi. Çıkarmak için: 👥 Misafirler")
        tg.hedefle(cid)
        try:
            komut_isle(["__misafir", cid, "/start"], pairs, tg, son_sonuc)
        finally:
            tg.hedefle(None)
    elif ad == "/misafir_red" and arg:
        cid = arg.split()[0]
        tg.gonder(f"❌ {_MISAFIR_ADAY.pop(cid, cid)} reddedildi. Tekrar yazarsa bot yeniden başlayana kadar sana sormaz.")
    elif ad == "/misafir_sil" and arg:
        cid = arg.split()[0]
        kim = misafirler().get(cid, {}).get("ad", cid)
        misafir_kaydet(cid, None)
        tg.istek_bildirilen.add(cid)
        tg.gonder(f"🗑 {kim} çıkarıldı; artık bota erişemez.")
    elif ad == "/misafirler":
        liste = misafirler()
        if not liste:
            tg.gonder("👥 Misafir yok.\nArkadaşın Telegram'da botunu bulup /start yazsın; sana onay sorulur.\n"
                      f"Botunun adresi: {bot_adresi(tg)}")
        else:
            tg.gonder("👥 Misafirler (sinyal/analiz/haber görür; kasa, işlem, Binance, anahtar, ayar ve ücretli YZ kapalı):\n"
                      + "\n".join(f"• {v.get('ad', c)} — {v.get('zaman', '')[:10]}" for c, v in liste.items())
                      + f"\n\nYeni misafir: botuna /start yazsın → {bot_adresi(tg)}",
                      satir_dugmeler([(f"🗑 {v.get('ad', c)[:20]} çıkar", f"/misafir_sil {c}") for c, v in liste.items()], 1))
    elif ad == "/devam":
        metin_ = _DEVAM.get(arg.strip())
        if metin_:
            tg.gonder(metin_)
        else:
            tg.gonder("Bu ayrıntının süresi doldu (bot yeniden başladı). Komutu tekrar çalıştır.")
    elif ad in ("/yenisinyaller", "/genis"):
        tg.gonder(_SON_GENIS["metin"] or "Bugünkü geniş tarama henüz yok. Şimdi taramak için: /tara hepsi")
    elif ad in ("/botportfoy", "/botportföy", "/portfoybot"):
        if not son_sonuc:
            son_sonuc = hepsini_analiz_et(pairs)
        tg.gonder(bot_portfoy_mesaji(son_sonuc))
    elif ad in ("/dca", "/haftalik", "/haftalık"):
        if tg.misafir_mi and arg:
            tg.gonder("🔒 Ayarları yalnızca bot sahibi değiştirebilir.")
        else:
            if not son_sonuc:
                son_sonuc = hepsini_analiz_et(pairs)
            tg.gonder(dca_komutu(arg, son_sonuc) if not tg.misafir_mi else dca_mesaji(son_sonuc))
    elif ad in ("/firsatkarne", "/elitkarne"):
        tg.gonder(firsat_karne_mesaji())
    elif ad in ("/takvim", "/veri"):
        olay = uzman.takvim(TAKVIM_PARALAR, saat=72)
        tg.gonder("🗓 Önümüzdeki 3 gün önemli veriler (🔴 yüksek, 🟠 orta etki)\n" + ("\n".join(
            f"{'🔴' if e['impact'] == 'High' else '🟠'} {e['zaman'].astimezone():%a %d.%m %H:%M} {e['country']}: {e['title']}"
            + (f" (beklenti {e['forecast']})" if e.get("forecast") else "") for e in olay[:25]) or "Önemli veri yok.")
            + f"\n\n🔴 yüksek etkili veriden {TAKVIM_DK} dk önce otomatik uyarı gelir.")
    elif ad in ("/fonlama", "/funding"):
        tg.gonder("💰 Binance vadeli fonlama oranları alınıyor...")
        tg.gonder(fonlama_mesaji())
    elif ad in ("/elit", "/elitfirsat", "/firsatlarim"):
        elit_komutu(tg, son_sonuc)
    elif ad in ("/akillimod", "/akıllımod"):
        if arg in ("ac", "aç", "kapat"):
            d_ = durum_oku()
            if arg == "kapat":
                d_["_akilli_kapali"] = True
            else:
                d_.pop("_akilli_kapali", None)
            durum_yaz(d_)
        acik = akilli_mod_acik()
        tg.gonder("🧠 Akıllı mod: " + ("AÇIK ✅" if acik else "KAPALI") + "\n\n"
                  "Açıkken: kuralın o coin/paritede geçmişte zarar ettirdiği sinyaller yine gelir ama SESSİZ "
                  "(telefon çalmaz) ve başında 🔕 yazar. Geçmişte kazandıranlar normal bildirimle gelir.\n"
                  "Hiçbir sinyal kaybolmaz. Geçmiş = garanti değil.",
                  satir_dugmeler([("Kapat", "/akillimod kapat") if acik else ("Aç", "/akillimod ac")], 1))
    elif ad in ("/aksam", "/akşam"):
        tg.gonder(aksam_ozeti_metni(son_sonuc or hepsini_analiz_et(pairs)), satir_dugmeler(AKSAM_DUGMELER, 3))
    elif ad in ("/aksamozet", "/akşamözet"):
        if arg in ("ac", "aç", "kapat"):
            d_ = durum_oku()
            if arg == "kapat":
                d_["_aksam_kapali"] = True
            else:
                d_.pop("_aksam_kapali", None)
            durum_yaz(d_)
        tg.gonder(f"🌙 Akşam özeti her gün {AKSAM_SAATI}:00'da: {'AÇIK ✅' if aksam_acik_mi() else 'KAPALI'}",
                  satir_dugmeler([("Kapat", "/aksamozet kapat") if aksam_acik_mi() else ("Aç", "/aksamozet ac"),
                                  ("Şimdi göster", "/aksam")], 2))
    elif ad in ("/sabah", "/gunaydin"):
        tg.gonder("☀️ Sabah özeti hazırlanıyor (tüm piyasa taranıyor, 1–3 dk)...")
        sabah_ozeti(tg, son_sonuc or hepsini_analiz_et(pairs), yayin=False)
    elif ad == "/firsatlar":
        tg.gonder("🎯 Fırsatlar — nerede arayayım?", FIRSAT_DUGMELER)
    elif ad in ("/uzman", "/teknik"):
        if not arg:
            dugme = sembol_dugmeleri("/uzman", ["BTC", "ETH", "SOL", "XRP", "DOGE"] + pairs)
            dugme["inline_keyboard"].insert(0, [{"text": "🔎 Hepsini tara", "callback_data": "/uzman tara"},
                                                {"text": "📋 Uzman karnesi", "callback_data": "/uzmankarne"}])
            tg.gonder("🧠 Hangi araç için uzman analizi?", dugme)
        else:
            hedef = arg.split()[0].lower()
            if hedef in ("tara", "tarama"):
                tg.gonder("🧠 Uzman taraması (forex + coinler + listen, ~1 dk)...")
                metin, dugme = uzman_tarama_mesaji(uzman_tarama(pairs))
                tg.gonder(metin, dugme)
                return son_sonuc
            tg.gonder("🧠 Analiz ediliyor (günlük → 4s → 1s, seviyeler, takvim, grafik)...")
            veri: dict = {}
            metin, dugme = uzman_mesaji(arg.split()[0], veri)
            if veri.get("a"):
                sym = arg.split()[0].upper()
                sc = veri["a"].get("senaryo")
                baslik = f"{sym} 4s — " + ((("LONG" if sc["yon"] == 1 else "SHORT") + " ana senaryo") if sc else "iki taraflı tetikler")
                url = uzman.mum_grafigi(veri["dort"], veri["a"], baslik)
                if url:
                    tg.foto_gonder(url, baslik)
            kisa_gonder(tg, metin, dugme)
    elif ad in ("/arastir", "/araştır", "/arastirma"):
        grup = arg.split()[0].lower() if arg else ""
        if grup in ARASTIRMA_GRUPLARI:
            tg.gonder(f"🔬 {ARASTIRMA_GRUPLARI[grup][0]} araştırılıyor: her sembol günlük→4s→1s analiz ediliyor (~30–90 sn)...")
            try:
                metin, dugme = arastirma_mesaji(grup)
            except Exception as e:
                metin, dugme = f"❗ Araştırma başarısız: {type(e).__name__}", None
            tg.gonder(metin, dugme)
        else:
            tg.gonder("🔬 Hangi piyasayı araştırayım? Tüm hisseler/coinler tek tek analiz edilip en iyi\n"
                      "🟢 LONG ve 🟣 SHORT adayları giriş, stop ve hedefleriyle listelenir.",
                      satir_dugmeler([(v[0], f"/arastir {k}") for k, v in ARASTIRMA_GRUPLARI.items()], 2))
    elif ad == "/takip":
        if not arg:
            tg.gonder(uzman_karne_mesaji())
        else:
            sym = arg.split()[0].upper()
            try:
                a, _ = uzman_verisi(sym)
            except Exception as e:
                tg.gonder(f"❗ {sym}: veri alınamadı ({type(e).__name__})")
                return son_sonuc
            kayit = senaryo_kaydet(sym, a, "elle")
            if kayit:
                tg.gonder(f"📌 Senaryo #{kayit['no']} takipte: {sym} {'LONG' if kayit['yon'] == 1 else 'SHORT'} • "
                          f"stop {fy(sym, kayit['stop'])} • H1 {fy(sym, kayit['hedef1'])}\nSaatte bir kontrol edip sonucu bildiririm.")
            else:
                tg.gonder(f"{sym}: şu an senaryo yok ya da aynı yönde zaten takipte. Karne: /uzmankarne")
    elif ad == "/uzmankarne":
        tg.gonder(uzman_karne_mesaji())
    elif ad == "/uzmanyz":
        sym = arg.split()[0].upper() if arg else ""
        if not sym:
            tg.gonder("Kullanım: /uzmanyz EURUSD")
        elif not yz.saglayici(yz_tercih()):
            tg.gonder("🤖 Yapay zekâ anahtarı yok. Ücretsiz Gemini eklemek için: /anahtar")
        else:
            tg.gonder(f"🤖 {yz_adi()} raporu yorumluyor...")
            rapor_metni, _ = uzman_mesaji(sym)
            soru = (f"Aşağıdaki {sym} uzman analiz raporunu deneyimli bir trader gözüyle yorumla: en önemli 3 nokta, "
                    "senaryonun zayıf yanları, dikkat edilecek haber/seviye. Kişisel tavsiye verme, kısa yaz.\n\n" + rapor_metni)
            tg.gonder(yz.sor(soru, "", tercih=yz_tercih()) or "🤖 Yanıt alınamadı.")
    elif ad == "/uzmanbildirim":
        d = durum_oku()
        d["_uzman_bildirim"] = not d.get("_uzman_bildirim", True)
        durum_yaz(d)
        tg.gonder(f"🧠 Otomatik uzman alarmı {'AÇIK' if d['_uzman_bildirim'] else 'KAPALI'}.")
    elif ad == "/plan":
        if not arg:
            tg.gonder("⚡ Hangi araç için işlem planı? (sonra kaldıraç, hedef ve pozisyonu düğmeyle değiştirebilirsin)",
                      sembol_dugmeleri("/plan", ["BTC", "ETH", "SOL", "XRP", "DOGE", "BNB", "ADA", "AVAX"] + pairs))
        else:
            tg.gonder("⚡ Plan hazırlanıyor (grafik + geçmiş isabet)...")
            metin, url, dugme = plan_mesaji(arg)
            if url:
                tg.foto_gonder(url, metin.split("\n")[0])
            tg.gonder(metin, dugme)
    elif ad in ("/canli", "/canlı", "/canlifirsat"):
        tum = None
        if arg.lower().startswith(("tum", "tüm", "hepsi")):
            if time.time() - _TUM_ONBELLEK["zaman"] >= 3 * 3600:
                tg.gonder("⏳ Tüm Binance coinleri ve BIST/ABD/Almanya hisseleri taranıyor (1–3 dakika)...")
            tum = tum_piyasa_tara()
        if not son_sonuc:
            son_sonuc = hepsini_analiz_et(pairs)
        metin, dugme = canli_firsat_mesaji(son_sonuc, tum)
        kisa_gonder(tg, metin, dugme, 1500)
        for ad_, sembol_, kripto_, vade_ in _SON_CANLI_GRAFIK:
            grafik_gonder(tg, ad_, vade_, sembol_, kripto_)
    elif ad in ("/grafik", "/chart"):
        parca = arg.split()
        if not parca:
            tg.gonder("📈 Hangi sembolün grafiği? (ya da yaz: /grafik ETH orta)", sembol_dugmeleri("/grafik", pairs))
        else:
            sembol_ = parca[0].upper().replace("/", "")
            vade_ = parca[1].lower() if len(parca) > 1 and parca[1].lower() in ("orta", "uzun") else "uzun"
            if tur(sembol_) == "forex":
                tg.gonder("Grafik kripto/borsa kuralı için. Forexte kanıtlanmış avantaj yok; /uzman EURUSD dene.")
            else:
                grafik_gonder(tg, sembol_, vade_)
                diger = "orta" if vade_ == "uzun" else "uzun"
                tg.gonder("Diğer seçenekler:", satir_dugmeler([(f"📈 {strateji.VADE_AD[diger]}", f"/grafik {sembol_} {diger}"),
                                                              (f"⚡ {sembol_} planı", f"/plan {sembol_}"),
                                                              (f"🔍 {sembol_} detay", f"/detay {sembol_}")], 3))
    elif ad in ("/sanal", "/portfoy", "/portföy"):
        if arg.lower().startswith("sifirla") or arg.lower().startswith("sıfırla"):
            try:
                tutar = float(arg.split()[1]) if len(arg.split()) > 1 else portfoy.BASLANGIC
            except ValueError:
                tutar = portfoy.BASLANGIC
            portfoy.sifirla(tutar)
            tg.gonder(f"📒 Sanal portföy sıfırlandı: {tutar:,.0f}$. Bot bundan sonraki her yeni AL sinyaline girecek.")
        else:
            if not son_sonuc:
                son_sonuc = hepsini_analiz_et(pairs)
            tg.gonder(portfoy.rapor(sanal_fiyatlar(son_sonuc)))
    elif ad in ("/stop", "/stoplar", "/stoplarim", "/stoplarım"):
        if not son_sonuc:
            son_sonuc = hepsini_analiz_et(pairs)
        tg.gonder(stop_mesaji(son_sonuc))
    elif ad == "/binance":
        if arg.lower().startswith("sil") or arg.lower().startswith("kaldir") or arg.lower().startswith("kaldır"):
            env_yaz({"BINANCE_API_KEY": None, "BINANCE_API_SECRET": None})
            binance_hesap.onbellek_temizle()
            tg.gonder("🔌 Binance bağlantısı kaldırıldı, anahtar dosyadan silindi.\n"
                      "Binance'te de API Yönetimi'nden anahtarı silmeni öneririm.")
        elif arg.lower().startswith("bagla") or arg.lower().startswith("bağla"):
            metin, dugme = binance_baglan_menusu()
            tg.gonder(metin, dugme)
        else:
            metin, dugme = binance_mesaji(son_sonuc)
            tg.gonder(metin, dugme)
    elif ad in ("/duyarlilik", "/duyarlılık", "/korku"):
        tg.gonder(duyarlilik_mesaji())
    elif ad in ("/taze", "/yenial"):
        tg.gonder("⏳ Tüm piyasa taranıyor, yeni AL'a dönenler aranıyor (1–2 dk)...")
        taze_al_kontrol(tg)
        tg.gonder("Tarama bitti. Yeni AL yoksa mesaj gelmez; ilk taramada sadece kayıt alınır. Tüm liste: /canli tum")
    elif ad in ("/habernabzi", "/habernabzı"):
        d_ = durum_oku()
        if arg.lower().startswith("kapat"):
            d_["_haber_nabzi"] = False
        elif arg.lower().startswith("ac") or arg.lower().startswith("aç"):
            d_["_haber_nabzi"] = True
        durum_yaz(d_)
        acik = d_.get("_haber_nabzi", True)
        tg.gonder(f"⚡ Haber nabzı {'AÇIK' if acik else 'KAPALI'}: Investing.com, CoinDesk, Cointelegraph, CNBC, "
                  f"MarketWatch ve AA'dan önemli haberler ({HABER_SN // 60} dakikada bir, 08–24 arası).",
                  satir_dugmeler([("🔕 Kapat", "/habernabzi kapat") if acik else ("🔔 Aç", "/habernabzi ac")], 1))
    elif ad in ("/firsat", "/fırsat"):
        metin, dugme = firsat_mesaji()
        tg.gonder(metin, dugme)
    elif ad in ("/sinyal", "/sinyaller"):
        if not son_sonuc:
            son_sonuc = hepsini_analiz_et(pairs)
        tg.gonder(sinyal_tablosu(son_sonuc))
    elif ad == "/karne":
        if arg.startswith("gecmis") or arg.startswith("geçmiş"):
            tg.gonder("📚 Geçmiş karne hesaplanıyor (~30 sn)...")
            tg.gonder(gecmis_karne_mesaji(pairs))
        else:
            tg.gonder(canli_karne_mesaji(son_sonuc), satir_dugmeler([("📚 Geçmiş karne", "/karne gecmis")]))
    elif ad == "/rapor":
        tg.gonder("🗓 Rapor hazırlanıyor (~20 sn)...")
        tg.gonder(haftalik_rapor(pairs, son_sonuc))
    elif ad == "__metin":
        anahtar_metni_isle(tg, arg, k[2] if len(k) > 2 else "")
    elif ad == "__anahtar_uyari":
        tg.gonder("🔑 Bu bir anahtar/token gibi görünüyor, yapay zekâya göndermedim.\n"
                  "Anahtar eklemek için önce /anahtar yaz, sonra yapıştır. "
                  "Yanlışlıkla paylaştıysan mesajı sil.")
    elif ad in ("/anahtar", "/yzkur"):
        metin, dugme = anahtar_menusu(arg)
        tg.gonder(metin, dugme)
    elif ad == "/yzsec":
        metin, dugme = yz_secim_mesaji(arg)
        tg.gonder(metin, dugme)
    elif ad in ("/saglik", "/sağlık"):
        tg.gonder(saglik_mesaji())
    elif ad in ("/al", "/sat"):
        tg.gonder(islem_komutu(ad[1:], arg))
    elif ad == "/nakit":
        tg.gonder(nakit_komutu(arg))
    elif ad == "/kasa":
        tg.gonder("💼 Fiyatlar alınıyor...")
        tg.gonder(kasa.rapor(lambda s_: (fiyat_bilgi(s_) or (None,))[0], uzun_vade_durumu(son_sonuc)))
    elif ad == "/islemler":
        son = kasa.yukle()["islemler"][-6:]
        dugme = [(f"🗑 #{i['no']} {i['sembol']}", f"/islemsil {i['no']}") for i in son]
        tg.gonder(kasa.islem_listesi(), satir_dugmeler(dugme, 3) if dugme else None)
    elif ad == "/islemsil":
        try:
            no = int(arg.split()[0].lstrip("#"))
            tg.gonder(f"🗑 İşlem #{no} silindi." if kasa.islem_sil(no) else f"#{no} numaralı işlem yok.")
        except (IndexError, ValueError):
            tg.gonder("Kullanım: /islemsil 3")
    elif ad == "/alarm":
        parca = arg.split()
        if not parca:
            tg.gonder("⏰ Hangi sembole alarm?", sembol_dugmeleri("/alarm", pairs))
        elif len(parca) == 1:  # seviye düğmeleri: anlık fiyatın ±%5 / ±%10'u
            b = fiyat_bilgi(parca[0])
            if not b:
                tg.gonder(f"❗ {parca[0].upper()} için fiyat alınamadı.")
            else:
                sev = [(f"{y:+d}% → {kasa.sayi(b[0] * (1 + y / 100))}", f"/alarm {parca[0].upper()} {b[0] * (1 + y / 100):.6g}")
                       for y in (-10, -5, 5, 10)]
                tg.gonder(f"⏰ {parca[0].upper()} şu an {kasa.sayi(b[0])} {b[1]}. Seviye seç ya da yaz: /alarm {parca[0].upper()} FİYAT",
                          satir_dugmeler(sev, 2))
        else:
            tg.gonder(alarm_komutu(arg))
    elif ad == "/alarmlar":
        liste = durum_oku().get("_alarmlar", [])
        dugme = [(f"🗑 #{a['no']} {a['sembol']}", f"/alarmsil {a['no']}") for a in liste] + [("➕ Yeni alarm", "/alarm")]
        tg.gonder(alarm_listesi(), satir_dugmeler(dugme, 3))
    elif ad == "/alarmsil":
        tg.gonder(alarm_sil(arg) if arg else alarm_listesi())
    elif ad == "/yedek":
        tg.gonder(yedek_al(tg))
    elif ad == "/geriyukle":
        tg.gonder(geri_yukle(tg, arg) if arg else
                  "Yedek dosyasını (forexbot_yedek_....json) bota gönderirken açıklamasına /geriyukle yaz.")
    elif ad == "/tara":
        grup = arg.split()[0].lower() if arg else ""
        if grup == "ana":
            tg.gonder(f"🔎 {len(TARA_LISTESI)} sembol taranıyor (~1 dk)...")
            tg.gonder(tarama_mesaji())
        elif grup in GRUP_AD:
            tg.gonder(f"🔎 {GRUP_AD[grup]} taranıyor (1–3 dk)...")
            try:
                tg.gonder(genis_tarama_mesaji(grup, genis_tara(grup)))
            except Exception as e:
                tg.gonder(f"❗ Tarama başarısız: {type(e).__name__}")
        else:
            tg.gonder("🔎 Neyi tarayalım?", satir_dugmeler([
                ("⭐ Ana liste (21)", "/tara ana"), ("₿ Binance coinleri", "/tara kripto"),
                ("🇹🇷 BIST", "/tara bist"), ("🇺🇸 ABD", "/tara abd"), ("🇩🇪 Almanya", "/tara almanya"),
                ("💱 Forex", "/tara forex"), ("🌐 Hepsi (günlük özet)", "/tara hepsi")], 2))
            return son_sonuc
        if grup == "hepsi":
            tg.gonder("🌐 Tüm gruplar taranıyor (3–5 dk)...")
            gunluk_genis_ozet(tg)
    elif ad == "/izle":
        tg.gonder(izle_komutu(arg, True))
    elif ad in ("/izlemeden", "/izlecikar"):
        tg.gonder(izle_komutu(arg, False))
    elif ad == "/izlenenler":
        tg.gonder(izle_komutu("", True))
    elif ad == "/guncelle":
        guncelle(tg)
    elif ad in ("/komutlar", "/tumkomutlar"):
        kisa_gonder(tg, YARDIM, None, 1800)
    else:  # /start, /yardim, /help ve bilinmeyenler
        tg.gonder(KISA_YARDIM, ANA_KLAVYE)
    return son_sonuc


# Ana döngü yalnızca Telegram komutlarını dinler; zamanlı işler (fiyat kontrolü, haber, alarm, uzman taraması,
# sabah özeti) ayrı iş parçacığında çalışır. Böylece uzun bir tarama sürerken de düğmeler hemen cevap verir.
_SON = {"sonuc": []}  # son kontrol sonucu: iki iş parçacığı da okur/yazar


def son_sonuc_al() -> list[dict]:
    return _SON["sonuc"]


def son_sonuc_yaz(sonuc) -> None:
    if isinstance(sonuc, list):
        _SON["sonuc"] = sonuc


def zamanli_isler(pairs: list[str], tg: Telegram) -> None:
    """Açılış kontrolü + 'bot başladı' mesajı, sonra sonsuz döngüde zamanı gelen işler."""
    son_sonuc_yaz(kontrol(aktif_pairs(pairs), tg))
    tg.gonder(f"✅ Sinyal botu v{SURUM} başladı. Yapay zekâ: {yz_adi()}.\n\n"
              + durum_tablosu(son_sonuc_al()) + "\n\n👇 Alttaki düğmeleri kullanabilirsin.\n"
              "💬 Soru sormak için düz yaz, yapay zekâ cevaplar.", ANA_KLAVYE)
    son_kontrol = son_alarm = son_haber = son_kap = time.time()
    son_uzman = time.time() - UZMAN_SN + 300  # ilk uzman kontrolü açılıştan 5 dk sonra
    son_ozet_gunu = datetime.now().date() if datetime.now().hour >= OZET_SAATI else None
    son_aksam_gunu = datetime.now().date() if datetime.now().hour >= AKSAM_SAATI else None  # açılışta yollama
    son_taze = (datetime.now().date(), datetime.now().hour)  # açılış saatinde tarama yapma
    sanal_guncelle(tg, son_sonuc_al())
    while True:
        try:
            time.sleep(5)
            if time.time() - son_kontrol >= KONTROL_SN:
                son_sonuc_yaz(kontrol(aktif_pairs(pairs), tg))
                son_kontrol = time.time()
                son_sonuc = son_sonuc_al()
                sanal_guncelle(tg, son_sonuc)
                stop_uyarilari(tg, son_sonuc)
                kar_uyarilari(tg, son_sonuc)
                try:
                    bot_portfoy_guncelle(son_sonuc)
                    takvim_uyarisi(tg)
                except Exception as e:
                    print(f"  portföy/takvim hatası: {type(e).__name__}")
            if time.time() - son_kap >= KAP_SN:
                son_kap = time.time()
                threading.Thread(target=kap_haberleri, args=(tg,), daemon=True).start()
            if time.time() - son_haber >= HABER_SN:
                try:
                    haber_nabzi(tg)
                except Exception as e:
                    print(f"  haber nabzı hatası: {type(e).__name__}")
                son_haber = time.time()
            if time.time() - son_alarm >= ALARM_SN:
                alarmlari_kontrol(tg)
                son_alarm = time.time()
            if time.time() - son_uzman >= UZMAN_SN:
                senaryolari_kontrol(tg)
                threading.Thread(target=firsat_takip_kontrol, args=(tg,), daemon=True).start()
                uzman_alarm(tg, aktif_pairs(pairs))
                son_uzman = time.time()
            simdi = datetime.now()
            if simdi.hour in TAZE_SAATLER and son_taze != (simdi.date(), simdi.hour):
                son_taze = (simdi.date(), simdi.hour)
                threading.Thread(target=taze_al_kontrol, args=(tg,), daemon=True).start()
                threading.Thread(target=fonlama_alarmi, args=(tg,), daemon=True).start()
            if simdi.hour >= OZET_SAATI and son_ozet_gunu != simdi.date():
                son_sonuc = son_sonuc_al()
                sabah_ozeti(tg, son_sonuc)
                ay_ = dca_ayar()
                if ay_["acik"] and simdi.weekday() == ay_["gun"]:
                    tg.gonder(dca_mesaji(son_sonuc))
                if _acik_longlar() or binance_hesap.bagli_mi():
                    kisa_gonder(tg, stop_mesaji(son_sonuc))
                if yz.aktif() and os.environ.get("YZ_GUNLUK") == "1":
                    tg.gonder(yz_yanit(PIYASA_SORUSU, son_sonuc))
                if simdi.weekday() == YEDEK_GUNU:
                    tg.gonder(haftalik_rapor(pairs, son_sonuc))
                    tg.gonder(yedek_al(tg, otomatik=True))
                son_ozet_gunu = simdi.date()
            if simdi.hour >= AKSAM_SAATI and son_aksam_gunu != simdi.date():
                son_aksam_gunu = simdi.date()
                if aksam_acik_mi():
                    tg.gonder(aksam_ozeti_metni(son_sonuc_al(), simdi), satir_dugmeler(AKSAM_DUGMELER, 3))
        except Exception as e:  # internet kesintisi vb. döngüyü öldürmesin
            print(f"  Zamanlı iş hatası: {type(e).__name__}: {str(e)[:200]}")
            time.sleep(30)


def zamanli_isler_bekcisi(pairs: list[str], tg: Telegram) -> None:
    """zamanli_isler beklenmedik biçimde biterse (ör. açılış kontrolü hata verirse) 60 sn sonra yeniden başlatır."""
    while True:
        try:
            zamanli_isler(pairs, tg)
        except Exception as e:
            print(f"  Zamanlı işler durdu: {type(e).__name__}: {str(e)[:200]}; 60 sn sonra yeniden")
        time.sleep(60)


def calis(pairs: list[str], tg: Telegram) -> None:
    print(f"Sinyal botu v{SURUM} | {', '.join(pairs)} | Telegram: {'açık' if tg.aktif else 'KAPALI'}")
    tg.bekleyenleri_atla()
    tg.menu_kur()
    binance_listesini_yukle()
    threading.Thread(target=zamanli_isler_bekcisi, args=(pairs, tg), daemon=True).start()
    while True:
        try:
            for k in tg.komutlari_al(bekle=50):
                k = duz_metin_komutu(k)
                if yavas_mi(k):
                    arka_planda(k, aktif_pairs(pairs), tg, son_sonuc_al())
                else:
                    son_sonuc_yaz(komut_isle(k, aktif_pairs(pairs), tg, son_sonuc_al()))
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
    if a.detay or a.analiz:
        binance_listesini_yukle()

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
