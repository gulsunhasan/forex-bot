"""
Geniş tarama evreni — saf Python. Günde bir kez taranan semboller.
  - Binance: hacmi yeterli tüm USDT coinleri (her taramada canlı liste, stabil coinler hariç)
  - BIST, ABD, Almanya (DAX 40) büyük hisseleri, forex çiftleri: aşağıdaki listeler (Yahoo sembolleri)
Listeler elle tutulur; endeks bileşenleri değişirse güncelleyin. Veri gelmeyen sembol atlanır.

Test (2026-11, günlük, maliyet dahil, bugünün büyükleri seçildiği için iyimser):
  altcoin 10/15 kârlı (düşüşler %55–100), BIST 14/14 kârlı ama 0/14 al-tutu geçti,
  ABD 12/14 kârlı ama 0/14 al-tutu geçti. Hisselerde kural risk göstergesidir.
"""
from __future__ import annotations

import json
import ssl
import urllib.request

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()

BIST = ("THYAO GARAN AKBNK ASELS BIMAS EREGL KCHOL SAHOL SISE TUPRS YKBNK ISCTR FROTO TOASO TCELL TTKOM "
        "PGSUS KOZAL PETKM SASA HEKTS EKGYO ARCLK ENKAI VAKBN HALKB TAVHL MGROS ULKER DOHOL AEFES OTKAR "
        "KRDMD GUBRF ALARK TKFEN VESTL CCOLA AKSEN ODAS ENJSA SOKM KONTR ASTOR OYAKC CIMSA MAVI TSKB "
        "SKBNK BRSAN").split()
ABD = ("AAPL MSFT NVDA AMZN GOOGL META TSLA AVGO BRK-B JPM V MA UNH XOM JNJ WMT PG HD COST ORCL "
       "NFLX AMD CRM KO PEP BAC ABBV MRK CVX ADBE TMO LLY MCD CSCO ACN INTC QCOM IBM DIS NKE "
       "BA CAT GS MS PFE T VZ UBER PYPL PLTR COIN MSTR").split()
ALMANYA = ("SAP.DE SIE.DE ALV.DE DTE.DE MUV2.DE AIR.DE MBG.DE BMW.DE BAS.DE BAYN.DE IFX.DE DBK.DE "
           "ADS.DE VOW3.DE DHL.DE RWE.DE EOAN.DE HEN3.DE DB1.DE MRK.DE BEI.DE CBK.DE CON.DE DTG.DE "
           "FRE.DE HNR1.DE MTX.DE PAH3.DE QIA.DE RHM.DE SHL.DE SY1.DE VNA.DE ZAL.DE ENR.DE HEI.DE "
           "P911.DE SRT3.DE BNR.DE").split()
FOREX = ("EURUSD GBPUSD USDJPY AUDUSD USDCAD USDCHF NZDUSD EURGBP EURJPY GBPJPY EURCHF AUDJPY "
         "USDTRY EURTRY GBPTRY").split()

# Binance'te coin sayılmayanlar
STABIL = {"USDC", "FDUSD", "TUSD", "DAI", "USDP", "BUSD", "EUR", "AEUR", "USDE", "PYUSD", "USD1", "XUSD",
          "EURI", "BFUSD", "USDS", "RLUSD", "GBP", "TRY", "BRL", "PAXG", "WBTC", "WBETH", "BNSOL", "U"}
HARIC_ETIKET = {"stablecoin", "bStocks", "tCommodities"}  # Binance etiketleri: stabil, hisse tokenı, emtia tokenı
MIN_HACIM = 1_000_000  # 24 saatlik en az 1 milyon USDT işlem hacmi (ölü coinler atlanır)


def _json(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return json.load(r)


def binance_coinler(min_hacim: float = MIN_HACIM) -> list[tuple[str, bool]]:
    """Hacme göre sıralı Binance USDT coinleri: [(coin, izlemede_mi), ...].
    izlemede_mi: Binance'in 'Monitoring' (yüksek risk, listeden çıkarılabilir) etiketi."""
    try:
        urunler = _json("https://www.binance.com/bapi/asset/v2/public/asset-service/product/get-products?includeEtf=true")["data"]
        out = []
        for x in urunler:
            etiket = set(x.get("tags") or [])
            if (x.get("q") != "USDT" or x.get("st") != "TRADING" or x.get("b") in STABIL or etiket & HARIC_ETIKET
                    or float(x.get("qv") or 0) < min_hacim):
                continue
            out.append((float(x["qv"]), x["b"], "Monitoring" in etiket))
        return [(b, m) for _, b, m in sorted(out, reverse=True)]
    except Exception:
        pass
    for host in ("https://api.binance.com", "https://data-api.binance.vision"):  # yedek: etiketsiz liste
        try:
            veri = _json(f"{host}/api/v3/ticker/24hr")
            out = [(float(t["quoteVolume"]), t["symbol"][:-4]) for t in veri if t["symbol"].endswith("USDT")
                   and t["symbol"][:-4] not in STABIL and not t["symbol"][:-4].endswith(("UP", "DOWN", "BULL", "BEAR"))
                   and float(t.get("quoteVolume", 0)) >= min_hacim]
            return [(b, False) for _, b in sorted(out, reverse=True)]
        except Exception:
            continue
    raise RuntimeError("Binance coin listesi alınamadı")


FX_KODLAR = {"USD", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD", "TRY", "SEK", "NOK", "DKK", "PLN",
             "HUF", "CZK", "MXN", "ZAR", "CNY", "CNH", "HKD", "SGD", "INR", "BRL", "RUB", "KRW"}


GRUPLAR = {"bist": ("🇹🇷 BIST hisseleri", BIST), "abd": ("🇺🇸 ABD hisseleri", ABD),
           "almanya": ("🇩🇪 Almanya (DAX)", ALMANYA), "forex": ("💱 Forex", FOREX)}
