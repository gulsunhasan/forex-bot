"""
Kurumsal pozisyonlanma ve kalabalık verisi — saf Python, anahtarsız kaynaklar.

  1. COT raporu (ABD CFTC, her cuma yayımlanır, salı verisi): büyük oyuncuların vadeli
     piyasada net long/short pozisyonu. Profesyonel forexçilerin temel aracı.
       • Finansal (TFF): döviz, endeks, BTC/ETH → varlık yöneticileri ve kaldıraçlı fonlar
       • Emtia (Disaggregated): altın, gümüş, petrol → "managed money" (fonlar)
     Yorum: fonların net pozisyonu 1 yıllık aralığının uç noktasındaysa (%90+ / %10-)
     kalabalık tek tarafa yığılmıştır; tersine dönüş riski artar.
  2. Binance vadeli: hesapların long/short oranı, büyük hesapların oranı, açık pozisyon
     değişimi. Kalabalık aşırı long ise düşüşte zincirleme likidasyon riski artar.

Bu veriler kararı destekler; tek başına al/sat sinyali değildir. Hata olursa None döner.
"""
from __future__ import annotations

import json
import ssl
import urllib.parse
import urllib.request

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()

TFF = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"
EMTIA = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"

# kod: (veri seti, piyasa adı kalıbı, görünen ad)
COT_PIYASALAR = {
    "EUR": (TFF, "EURO FX - CHICAGO MERCANTILE EXCHANGE", "Euro"),
    "GBP": (TFF, "BRITISH POUND - CHICAGO MERCANTILE EXCHANGE", "Sterlin"),
    "JPY": (TFF, "JAPANESE YEN - CHICAGO MERCANTILE EXCHANGE", "Yen"),
    "AUD": (TFF, "AUSTRALIAN DOLLAR - CHICAGO MERCANTILE EXCHANGE", "Avustralya doları"),
    "CAD": (TFF, "CANADIAN DOLLAR - CHICAGO MERCANTILE EXCHANGE", "Kanada doları"),
    "CHF": (TFF, "SWISS FRANC - CHICAGO MERCANTILE EXCHANGE", "İsviçre frangı"),
    "NZD": (TFF, "NZ DOLLAR - CHICAGO MERCANTILE EXCHANGE", "Yeni Zelanda doları"),
    "USD": (TFF, "USD INDEX - ICE FUTURES U.S.", "Dolar endeksi"),
    "SP500": (TFF, "E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE", "S&P 500"),
    "NASDAQ": (TFF, "NASDAQ MINI - CHICAGO MERCANTILE EXCHANGE", "Nasdaq 100"),
    "BTC": (TFF, "BITCOIN - CHICAGO MERCANTILE EXCHANGE", "Bitcoin (CME)"),
    "ETH": (TFF, "ETHER CASH SETTLED - CHICAGO MERCANTILE EXCHANGE", "Ether (CME)"),
    "ALTIN": (EMTIA, "GOLD - COMMODITY EXCHANGE INC.", "Altın"),
    "GUMUS": (EMTIA, "SILVER - COMMODITY EXCHANGE INC.", "Gümüş"),
    "PETROL": (EMTIA, "WTI-PHYSICAL - NEW YORK MERCANTILE EXCHANGE", "Ham petrol (WTI)"),
}


def _json(url: str, timeout: int = 25):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return json.load(r)


_COT_ONBELLEK: dict = {}


def cot(kod: str, hafta: int = 52) -> dict | None:
    """Son ~1 yıllık COT. Fonların net pozisyonu, haftalık değişim ve 1 yıllık konum (%0–100)."""
    if kod not in COT_PIYASALAR:
        return None
    import time
    if kod in _COT_ONBELLEK and time.time() - _COT_ONBELLEK[kod][0] < 12 * 3600:
        return _COT_ONBELLEK[kod][1]
    veri_seti, ad_kalip, gorunen = COT_PIYASALAR[kod]
    q = urllib.parse.urlencode({"$where": f"market_and_exchange_names = '{ad_kalip}'",
                                "$order": "report_date_as_yyyy_mm_dd DESC", "$limit": str(hafta)})
    try:
        satirlar = _json(f"{veri_seti}?{q}")
    except Exception:
        return None
    if len(satirlar) < 3:
        return None

    def net(x):
        if veri_seti == TFF:
            fon = int(x.get("lev_money_positions_long", 0)) - int(x.get("lev_money_positions_short", 0))
            kurum = int(x.get("asset_mgr_positions_long", 0)) - int(x.get("asset_mgr_positions_short", 0))
        else:
            fon = int(x.get("m_money_positions_long_all", 0)) - int(x.get("m_money_positions_short_all", 0))
            kurum = int(x.get("prod_merc_positions_long", 0)) - int(x.get("prod_merc_positions_short", 0))
        return fon, kurum

    seri = [net(x) for x in satirlar]  # yeniden eskiye
    fonlar = [f for f, _ in seri]
    lo, hi = min(fonlar), max(fonlar)
    sonuc = {
        "kod": kod, "ad": gorunen, "tarih": satirlar[0]["report_date_as_yyyy_mm_dd"][:10],
        "fon_net": fonlar[0], "fon_degisim": fonlar[0] - fonlar[1], "kurum_net": seri[0][1],
        "konum": (fonlar[0] - lo) / (hi - lo) if hi > lo else 0.5,
        "fon_adi": "kaldıraçlı fonlar" if veri_seti == TFF else "fonlar (managed money)",
        "kurum_adi": "varlık yöneticileri" if veri_seti == TFF else "üretici/ticari",
    }
    _COT_ONBELLEK[kod] = (time.time(), sonuc)
    return sonuc


def cot_yorum(c: dict) -> str:
    yon = "net LONG" if c["fon_net"] > 0 else "net SHORT"
    kayma = "long yönüne kaydı" if c["fon_degisim"] > 0 else "short yönüne kaydı"
    uc = ""
    if c["konum"] >= 0.9:
        uc = " ⚠️ fonlar 1 yılın en iyimser seviyesinde (aşırı uçlar tersine dönebilir)"
    elif c["konum"] <= 0.1:
        uc = " ⚠️ fonlar 1 yılın en kötümser seviyesinde (aşırı uçlar tersine dönebilir)"
    return (f"{c['ad']}: {c['fon_adi']} {yon} {abs(c['fon_net']):,} kontrat; geçen hafta {kayma} "
            f"({c['fon_degisim']:+,}) • 1 yıllık aralıkta %{c['konum'] * 100:.0f}{uc} • {c['kurum_adi']} "
            f"{'long' if c['kurum_net'] > 0 else 'short'} ({c['tarih']})")


def sembol_cot_kodlari(sembol_yahoo: str, ad: str) -> list[str]:
    """Bir sembol için ilgili COT kodları (forex çiftinde iki para birimi)."""
    if sembol_yahoo.endswith("=X"):
        return [k for k in (sembol_yahoo[:3], sembol_yahoo[3:6]) if k in COT_PIYASALAR]
    eslem = {"GC=F": "ALTIN", "SI=F": "GUMUS", "BZ=F": "PETROL", "^GSPC": "SP500", "^NDX": "NASDAQ",
             "BTC-USD": "BTC", "ETH-USD": "ETH"}
    return [eslem[sembol_yahoo]] if sembol_yahoo in eslem else []


# ================================================================ Binance vadeli kalabalık verisi

def binance_pozisyon(coin: str) -> dict | None:
    """Hesap long/short oranı, büyük hesapların pozisyon oranı, açık pozisyon 24s değişimi."""
    s = f"{coin}USDT"
    base = "https://fapi.binance.com/futures/data"
    try:
        hesap = _json(f"{base}/globalLongShortAccountRatio?symbol={s}&period=4h&limit=7", 15)
        buyuk = _json(f"{base}/topLongShortPositionRatio?symbol={s}&period=4h&limit=1", 15)
        oi = _json(f"{base}/openInterestHist?symbol={s}&period=4h&limit=7", 15)
    except Exception:
        return None
    if not hesap or not oi:
        return None
    return {
        "long_yuzde": float(hesap[-1]["longAccount"]), "oran": float(hesap[-1]["longShortRatio"]),
        "oran_degisim": float(hesap[-1]["longShortRatio"]) - float(hesap[0]["longShortRatio"]),
        "buyuk_oran": float(buyuk[-1]["longShortRatio"]) if buyuk else None,
        "oi_deger": float(oi[-1]["sumOpenInterestValue"]),
        "oi_degisim": float(oi[-1]["sumOpenInterestValue"]) / float(oi[0]["sumOpenInterestValue"]) - 1,
    }


def binance_yorum(p: dict, fiyat_degisim_24s: float | None = None) -> list[str]:
    sat = [f"Hesapların %{p['long_yuzde'] * 100:.0f}'i long (oran {p['oran']:.2f}, 24s {p['oran_degisim']:+.2f})"
           + (f" • büyük hesaplar {p['buyuk_oran']:.2f}" if p["buyuk_oran"] else ""),
           f"Açık pozisyon {p['oi_deger'] / 1e6:,.0f}M$ (24s {p['oi_degisim'] * 100:+.1f}%)"]
    if p["oran"] >= 2.5:
        sat.append("⚠️ Kalabalık aşırı long: düşüşte zincirleme likidasyon riski yüksek.")
    elif p["oran"] <= 0.8:
        sat.append("⚠️ Kalabalık aşırı short: yükselişte short sıkışması (squeeze) olabilir.")
    if fiyat_degisim_24s is not None:
        if p["oi_degisim"] > 0.03 and fiyat_degisim_24s > 0:
            sat.append("Fiyat ↑ + açık pozisyon ↑ → yeni para giriyor, yükseliş destekleniyor.")
        elif p["oi_degisim"] > 0.03 and fiyat_degisim_24s < 0:
            sat.append("Fiyat ↓ + açık pozisyon ↑ → yeni short'lar açılıyor, düşüş baskısı.")
        elif p["oi_degisim"] < -0.03:
            sat.append("Açık pozisyon ↓ → pozisyonlar kapanıyor, hareketin gücü azalıyor olabilir.")
    return sat
