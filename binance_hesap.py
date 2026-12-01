"""
Binance hesabını SALT OKUNUR izleme — saf Python (yalnızca standart kütüphane).

Bu modül YALNIZCA okuma uç noktalarını çağırır:
  • GET /sapi/v1/account/apiRestrictions  (anahtarın izinleri)
  • GET /api/v3/account                   (spot bakiyeler)
  • GET /fapi/v2/positionRisk             (USDⓈ-M vadeli pozisyonlar; yoksa v3)
  • GET /api/v3/time, /fapi/v1/time       (saat farkı, imzasız)
Emir verme, iptal, transfer, çekim gibi hiçbir yazma uç noktası YOKTUR ve
`_imzali_get` yalnızca GET yapar, izin listesi dışındaki yolları reddeder.

Anahtarlar: ~/.forexbot.env içinde BINANCE_API_KEY ve BINANCE_API_SECRET.
Kullanıcı anahtarı Binance'te "sadece Enable Reading" ile kendisi oluşturur.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()

SPOT = "https://api.binance.com"
VADELI = "https://fapi.binance.com"

# Çağrılabilecek tek yollar (hepsi okuma). Buraya emir/transfer yolu EKLEME.
IZINLI_YOLLAR = frozenset({
    "/sapi/v1/account/apiRestrictions",
    "/api/v3/account",
    "/fapi/v2/positionRisk",
    "/fapi/v3/positionRisk",
})

STABIL = {"USDT", "USDC", "FDUSD", "BUSD", "TUSD", "DAI", "USDP", "USDE", "EUR", "TRY", "BRL", "BFUSD", "USD1", "RLUSD"}
KOTE = ("USDT", "USDC", "FDUSD", "BUSD")
TEHLIKELI_IZINLER = {
    "enableSpotAndMarginTrading": "spot/marjin İŞLEM",
    "enableFutures": "vadeli İŞLEM",
    "enableMargin": "marjin",
    "enableWithdrawals": "PARA ÇEKME",
    "enableInternalTransfer": "iç transfer",
    "permitsUniversalTransfer": "evrensel transfer",
    "enableVanillaOptions": "opsiyon işlemi",
    "enablePortfolioMarginTrading": "portföy marjin işlemi",
    "enableFixApiTrade": "FIX işlem",
}

_saat_farki = {SPOT: 0, VADELI: 0}
_onbellek: dict = {}
ONBELLEK_SN = 60


class BinanceHata(Exception):
    def __init__(self, kod, mesaj: str):
        super().__init__(f"{kod}: {mesaj}")
        self.kod = kod
        self.mesaj = mesaj


def anahtarlar() -> tuple[str, str]:
    return os.environ.get("BINANCE_API_KEY", "").strip(), os.environ.get("BINANCE_API_SECRET", "").strip()


def bagli_mi() -> bool:
    k, s = anahtarlar()
    return bool(k and s)


def _http(url: str, basliklar: dict, timeout: int = 15):
    req = urllib.request.Request(url, headers={"User-Agent": "forexbot-salt-okunur", **basliklar}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            g = json.loads(e.read())
            raise BinanceHata(g.get("code", e.code), g.get("msg", str(e))) from None
        except (ValueError, AttributeError):
            raise BinanceHata(e.code, f"HTTP {e.code}") from None


def _saat_esitle(taban: str) -> None:
    yol = "/fapi/v1/time" if taban == VADELI else "/api/v3/time"
    sunucu = _http(taban + yol, {})["serverTime"]
    _saat_farki[taban] = int(sunucu) - int(time.time() * 1000)


def _imzali_get(taban: str, yol: str, params: dict | None = None, _tekrar: bool = True):
    """HMAC-SHA256 imzalı GET. Yalnızca IZINLI_YOLLAR (okuma)."""
    if yol not in IZINLI_YOLLAR:
        raise ValueError(f"izin verilmeyen uç nokta: {yol}")
    anahtar, gizli = anahtarlar()
    if not anahtar or not gizli:
        raise BinanceHata("anahtar", "Binance anahtarı yok")
    p = dict(params or {})
    p["timestamp"] = int(time.time() * 1000) + _saat_farki.get(taban, 0)
    p["recvWindow"] = 10000
    sorgu = urllib.parse.urlencode(p)
    imza = hmac.new(gizli.encode(), sorgu.encode(), hashlib.sha256).hexdigest()
    try:
        return _http(f"{taban}{yol}?{sorgu}&signature={imza}", {"X-MBX-APIKEY": anahtar})
    except BinanceHata as e:
        if e.kod == -1021 and _tekrar:  # saat farkı
            _saat_esitle(taban)
            return _imzali_get(taban, yol, params, _tekrar=False)
        raise


def hata_aciklama(e: Exception) -> str:
    kod = getattr(e, "kod", None)
    aciklama = {
        -2015: "Anahtar geçersiz, IP kısıtlaması var ya da bu bölüm için izin yok.",
        -2014: "Anahtar biçimi hatalı.",
        -1022: "İmza tutmadı: Secret Key yanlış.",
        -1021: "Saat farkı çok büyük.",
        -2008: "Böyle bir anahtar yok.",
        451: "Binance bu ülkeden/sunucudan erişime izin vermiyor.",
        403: "Erişim engellendi (bölge kısıtlaması olabilir).",
    }.get(kod)
    if aciklama:
        return f"{aciklama} ({kod})"
    if isinstance(e, BinanceHata):
        return f"Binance hatası: {e.mesaj} ({kod})"
    return f"Bağlantı hatası: {type(e).__name__}"


# ---------------------------------------------------------------- okuma

def izinler() -> dict:
    return _imzali_get(SPOT, "/sapi/v1/account/apiRestrictions")


def tehlikeli_izinler(iz: dict) -> list[str]:
    """Anahtarda açık olan işlem/çekim/transfer izinleri (boş liste = sadece okuma)."""
    return [ad for k, ad in TEHLIKELI_IZINLER.items() if iz.get(k)]


def spot_bakiyeler() -> list[dict]:
    """[{varlik, serbest, kilitli, toplam}] — sıfır bakiyeler hariç."""
    d = _imzali_get(SPOT, "/api/v3/account", {"omitZeroBalances": "true"})
    out = []
    for b in d.get("balances", []):
        serbest, kilitli = float(b.get("free", 0)), float(b.get("locked", 0))
        if serbest + kilitli > 0:
            out.append({"varlik": b["asset"], "serbest": serbest, "kilitli": kilitli, "toplam": serbest + kilitli})
    return out


def sembol_cevir(binance_sembol: str) -> tuple[str, float]:
    """'BTCUSDT' → ('BTC', 1); '1000PEPEUSDT' → ('PEPE', 1000)."""
    s = binance_sembol.upper()
    for q in KOTE:
        if s.endswith(q) and len(s) > len(q):
            s = s[: -len(q)]
            break
    for c in (1000000, 1000):
        if s.startswith(str(c)) and len(s) > len(str(c)):
            return s[len(str(c)):], float(c)
    return s, 1.0


def vadeli_pozisyonlar() -> list[dict]:
    """Açık USDⓈ-M vadeli pozisyonlar. Fiyatlar 1 coin başına çevrilir (1000PEPE → PEPE)."""
    try:
        ham = _imzali_get(VADELI, "/fapi/v2/positionRisk")
    except BinanceHata as e:
        if e.kod in (404, 410):
            ham = _imzali_get(VADELI, "/fapi/v3/positionRisk")
        else:
            raise
    out = []
    for p in ham:
        miktar = float(p.get("positionAmt", 0) or 0)
        if miktar == 0:
            continue
        taraf = (p.get("positionSide") or "BOTH").upper()
        yon = "LONG" if (taraf == "LONG" or (taraf == "BOTH" and miktar > 0)) else "SHORT"
        sembol, c = sembol_cevir(p["symbol"])
        liq = float(p.get("liquidationPrice", 0) or 0)
        kald = p.get("leverage")
        out.append({
            "binance": p["symbol"], "sembol": sembol, "yon": yon, "miktar": abs(miktar) * c,
            "giris": float(p.get("entryPrice", 0) or 0) / c, "mark": float(p.get("markPrice", 0) or 0) / c,
            "kz": float(p.get("unRealizedProfit", 0) or 0), "liq": liq / c if liq > 0 else None,
            "kaldirac": float(kald) if kald else None, "marj": p.get("marginType", ""),
        })
    return out


def hesap_ozeti(zorla: bool = False) -> dict:
    """{'spot': [...], 'vadeli': [...], 'hatalar': {...}, 'zaman': ts} — 60 sn önbellekli.
    Bir bölüm hata verirse diğeri yine döner."""
    if not zorla and _onbellek.get("zaman", 0) > time.time() - ONBELLEK_SN:
        return _onbellek["veri"]
    veri = {"spot": [], "vadeli": [], "hatalar": {}, "zaman": time.time()}
    for ad, fn in (("spot", spot_bakiyeler), ("vadeli", vadeli_pozisyonlar)):
        try:
            veri[ad] = fn()
        except Exception as e:
            veri["hatalar"][ad] = hata_aciklama(e)
    _onbellek.update(zaman=time.time(), veri=veri)
    return veri


def onbellek_temizle() -> None:
    _onbellek.clear()


def long_pozisyonlar(ozet: dict | None = None) -> list[dict]:
    """Stop hatırlatıcı için Binance'teki LONG'lar.
    Vadeli LONG'lar (giriş fiyatı, kaldıraç, Binance'in likidasyon fiyatı ile) ve
    stabil olmayan spot bakiyeler (giriş fiyatı bilinmez: ort=None)."""
    ozet = ozet if ozet is not None else hesap_ozeti()
    out = []
    for p in ozet.get("vadeli", []):
        if p["yon"] == "LONG":
            out.append({"sembol": p["sembol"], "miktar": p["miktar"], "ort": p["giris"] or None,
                        "kaldirac": p["kaldirac"] or 1.0, "liq": p["liq"], "kz": p["kz"],
                        "mark": p["mark"], "kaynak": "binance-vadeli"})
    for b in ozet.get("spot", []):
        v = b["varlik"].upper()
        if v in STABIL or v.startswith("LD"):  # LD* = Simple Earn'deki varlık
            continue
        out.append({"sembol": v, "miktar": b["toplam"], "ort": None, "kaldirac": 1.0, "liq": None,
                    "kz": None, "mark": None, "kaynak": "binance-spot"})
    return out
