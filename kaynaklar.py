"""
Veri kaynakları — saf Python (yalnızca standart kütüphane), Termux'ta çalışır.

  - Kripto mumları: Binance → OKX → (signal_bot'ta) Yahoo yedeği
  - Vadeli fonlama oranı: Binance Futures → OKX (kaldıraçlı long/short'un taşıma maliyeti)
  - Haberler: Google Haberler RSS (anahtar gerekmez)

Hepsi anahtarsız, herkese açık uç noktalardır. Hiçbiri işlem açmaz.
"""
from __future__ import annotations

import json
import ssl
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()

UA = {"User-Agent": "Mozilla/5.0"}


def _get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return r.read()


def _json(url: str, timeout: int = 20):
    return json.loads(_get(url, timeout))


# ================================================================ kripto mumları

BINANCE_ARALIK = {"1h": "1h", "4h": "4h", "1d": "1d"}
OKX_ARALIK = {"1h": "1H", "4h": "4H", "1d": "1Dutc"}
BINANCE_HOSTLAR = ("https://api.binance.com", "https://data-api.binance.vision")


def _mum(t_ms, o, h, l, c) -> dict:
    return {"t": datetime.fromtimestamp(int(t_ms) / 1000, timezone.utc),
            "o": float(o), "h": float(h), "l": float(l), "c": float(c)}


def binance_mumlar(coin: str, interval: str, limit: int = 1000) -> list[dict]:
    hata = None
    for host in BINANCE_HOSTLAR:
        try:
            veri = _json(f"{host}/api/v3/klines?symbol={coin}USDT&interval={BINANCE_ARALIK[interval]}&limit={limit}")
            return [dict(_mum(k[0], k[1], k[2], k[3], k[4]), qv=float(k[7])) for k in veri]  # qv: USDT hacmi
        except Exception as e:  # bir host engelliyse diğerini dene
            hata = e
    raise RuntimeError(f"Binance: {type(hata).__name__}")


def okx_mumlar(coin: str, interval: str, limit: int = 300) -> list[dict]:
    veri = _json(f"https://www.okx.com/api/v5/market/candles?instId={coin}-USDT"
                 f"&bar={OKX_ARALIK[interval]}&limit={limit}")
    if veri.get("code") != "0":
        raise RuntimeError(f"OKX: {veri.get('msg', 'hata')}")
    return [_mum(k[0], k[1], k[2], k[3], k[4]) for k in reversed(veri["data"])]  # OKX yeniden eskiye verir


def kripto_mumlar(coin: str, interval: str) -> tuple[list[dict], str]:
    """(mumlar, kaynak). Son mum kapanmamış olabilir; çağıran atar."""
    try:
        return binance_mumlar(coin, interval), "Binance"
    except Exception:
        return okx_mumlar(coin, interval), "OKX"


def fonlama_orani(coin: str) -> tuple[float, str] | None:
    """8 saatlik fonlama oranı (ör. 0.0001 = %0.01). Pozitifse long'lar short'lara öder."""
    try:
        d = _json(f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={coin}USDT", timeout=10)
        return float(d["lastFundingRate"]), "Binance"
    except Exception:
        pass
    try:
        d = _json(f"https://www.okx.com/api/v5/public/funding-rate?instId={coin}-USDT-SWAP", timeout=10)
        return float(d["data"][0]["fundingRate"]), "OKX"
    except Exception:
        return None


# ================================================================ haberler

HABER_KONULARI = {
    # ad: (arama, dil, ülke)
    "global": ("stock market OR federal reserve OR global economy when:1d", "en-US", "US"),
    "turkiye": ("borsa istanbul OR merkez bankası OR dolar kuru when:1d", "tr", "TR"),
    "kripto": ("bitcoin OR ethereum OR crypto market when:1d", "en-US", "US"),
    "forex": ("forex OR EUR/USD OR dollar index when:1d", "en-US", "US"),
    "siyaset": ("congress stock trade OR senator stock purchase OR lawmaker stock disclosure when:14d", "en-US", "US"),
}


def haberler(arama: str, dil: str = "tr", ulke: str = "TR", adet: int = 6) -> list[dict]:
    """Google Haberler RSS: [{"baslik", "kaynak", "link", "zaman"}], yeniden eskiye."""
    q = urllib.parse.urlencode({"q": arama, "hl": dil, "gl": ulke, "ceid": f"{ulke}:{dil.split('-')[0]}"})
    kok = ET.fromstring(_get(f"https://news.google.com/rss/search?{q}"))
    out, gorulen = [], set()
    for item in kok.iter("item"):
        baslik = (item.findtext("title") or "").strip()
        kaynak = (item.findtext("source") or "").strip()
        if kaynak and baslik.endswith(f" - {kaynak}"):
            baslik = baslik[: -len(kaynak) - 3]
        if not baslik or baslik.lower() in gorulen:
            continue
        gorulen.add(baslik.lower())
        try:
            zaman = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError):
            zaman = None
        out.append({"baslik": baslik, "kaynak": kaynak, "link": item.findtext("link") or "", "zaman": zaman})
    out.sort(key=lambda x: x["zaman"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return out[:adet]


def konu_haberleri(konu: str, adet: int = 6) -> list[dict]:
    if konu in HABER_KONULARI:
        arama, dil, ulke = HABER_KONULARI[konu]
    else:  # serbest arama (Türkçe)
        arama, dil, ulke = f"{konu} when:3d", "tr", "TR"
    return haberler(arama, dil, ulke, adet)


def haber_metni(liste: list[dict], baslik: str, link: bool = False) -> str:
    if not liste:
        return f"{baslik}\nHaber bulunamadı."
    sat = [baslik]
    for h in liste:
        z = h["zaman"].astimezone().strftime("%d.%m %H:%M") if h["zaman"] else ""
        sat.append(f"• {h['baslik']} ({h['kaynak']}, {z})")
        if link:
            sat.append(f"  {h['link']}")
    return "\n".join(sat)


# ================================================================ haber akışları (resmi RSS yayınları)
# Sitelerin kendi RSS akışları: otomatik okunmak için yayınlanır, anahtar gerekmez.
RSS_AKISLARI = {
    # kod: (görünen ad, url, konu)
    "inv_tr": ("Investing.com TR", "https://tr.investing.com/rss/news.rss", "genel"),
    "inv_tr_kripto": ("Investing.com TR", "https://tr.investing.com/rss/news_301.rss", "kripto"),
    "inv_tr_doviz": ("Investing.com TR", "https://tr.investing.com/rss/news_1.rss", "forex"),
    "inv_tr_borsa": ("Investing.com TR", "https://tr.investing.com/rss/news_25.rss", "borsa"),
    "inv_tr_ekonomi": ("Investing.com TR", "https://tr.investing.com/rss/news_14.rss", "ekonomi"),
    "inv_kripto": ("Investing.com", "https://www.investing.com/rss/news_301.rss", "kripto"),
    "inv_forex": ("Investing.com", "https://www.investing.com/rss/news_1.rss", "forex"),
    "inv_borsa": ("Investing.com", "https://www.investing.com/rss/news_25.rss", "borsa"),
    "inv_ekonomi": ("Investing.com", "https://www.investing.com/rss/news_14.rss", "ekonomi"),
    "coindesk": ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", "kripto"),
    "cointelegraph": ("Cointelegraph", "https://cointelegraph.com/rss", "kripto"),
    "cnbc": ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html", "abd"),
    "marketwatch": ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", "abd"),
    "aa_ekonomi": ("AA Ekonomi", "https://www.aa.com.tr/tr/rss/default?cat=ekonomi", "turkiye"),
}

# Piyasayı sert hareket ettirebilecek konular (haber nabzı bunları öne çıkarır)
ONEMLI_KELIMELER = (
    "fed", "faiz", "rate hike", "rate cut", "interest rate", "powell", "fomc", "enflasyon", "inflation", "cpi",
    "payroll", "tarım dışı", "istihdam", "jobs report", "gdp", "gsyh", "büyüme verisi", "recession", "resesyon",
    "merkez bankası", "tcmb", "ecb", "boj", "sec", "etf", "hack", "exploit", "iflas", "bankrupt",
    "liquidat", "likidasyon", "tarife", "tariff", "savaş", "war", "sanction", "yaptırım", "crash", "çöküş",
    "rekor", "record high", "all-time high", "halving", "blackrock", "stablecoin", "regulation", "düzenleme",
)


def _rss_zaman(metin: str):
    metin = (metin or "").strip()
    if not metin:
        return None
    try:
        return parsedate_to_datetime(metin)
    except (TypeError, ValueError):
        pass
    try:  # Investing.com biçimi: 2026-12-01 20:04:58 (UTC)
        return datetime.strptime(metin[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


_MRSS = "{http://search.yahoo.com/mrss/}"


def _rss_resim(item) -> str | None:
    """Haberin kapak resmi: <enclosure>, <media:content> veya <media:thumbnail>."""
    for etiket in ("enclosure", _MRSS + "content", _MRSS + "thumbnail"):
        e = item.find(etiket)
        if e is not None and (e.get("url") or "").startswith("http"):
            return e.get("url")
    return None


def rss_haberler(kod: str, adet: int = 10) -> list[dict]:
    """Bir RSS akışından [{"baslik","kaynak","link","zaman","konu"}], yeniden eskiye."""
    ad, url, konu = RSS_AKISLARI[kod]
    kok = ET.fromstring(_get(url, timeout=15))
    out = []
    for item in kok.iter("item"):
        baslik = " ".join((item.findtext("title") or "").split())
        if not baslik:
            continue
        out.append({"baslik": baslik, "kaynak": ad, "link": (item.findtext("link") or "").strip(),
                    "zaman": _rss_zaman(item.findtext("pubDate") or ""), "konu": konu, "resim": _rss_resim(item)})
    out.sort(key=lambda x: x["zaman"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return out[:adet]


def coklu_haber(kodlar: list[str], adet: int = 10, saat: int | None = None) -> list[dict]:
    """Birden çok akışı paralel okur, aynı başlıkları eler, yeniden eskiye sıralar."""
    from concurrent.futures import ThreadPoolExecutor

    def oku(k):
        try:
            return rss_haberler(k, 25)
        except Exception:
            return []
    with ThreadPoolExecutor(max_workers=6) as ex:
        tum = [h for lst in ex.map(oku, kodlar) for h in lst]
    sinir = datetime.now(timezone.utc).timestamp() - saat * 3600 if saat else None
    out, gorulen = [], set()
    for h in sorted(tum, key=lambda x: x["zaman"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True):
        anahtar = h["baslik"].lower()[:70]
        if anahtar in gorulen or (sinir and h["zaman"] and h["zaman"].timestamp() < sinir):
            continue
        gorulen.add(anahtar)
        out.append(h)
    return out[:adet]


_ONEMLI_RE = None


def onemli_mi(baslik: str) -> bool:
    """Kelime başında eşleşir ("sec" → "SEC onayı" evet, "second" hayır; "liquidat" → "liquidations")."""
    global _ONEMLI_RE
    if _ONEMLI_RE is None:
        import re
        kisa = {"fed", "sec", "etf", "war", "cpi", "gdp", "ecb", "boj", "hack"}  # tam kelime olmalı
        parca = [rf"\b{re.escape(k)}\b" if k in kisa else rf"\b{re.escape(k)}" for k in ONEMLI_KELIMELER]
        _ONEMLI_RE = re.compile("|".join(parca), re.IGNORECASE)
    return bool(_ONEMLI_RE.search(baslik))
