"""binance_hesap.py için sahte API yanıtlarıyla test (ağ yok). Çalıştır: python binance_test.py"""
from __future__ import annotations

import hashlib
import hmac
import os
import urllib.parse

import binance_hesap as bh

os.environ["BINANCE_API_KEY"] = "test" + "k" * 60
os.environ["BINANCE_API_SECRET"] = "gizli" + "s" * 59

SAHTE = {
    "/sapi/v1/account/apiRestrictions": {"ipRestrict": False, "enableReading": True, "enableWithdrawals": False,
                                         "enableSpotAndMarginTrading": False, "enableFutures": False},
    "/api/v3/account": {"balances": [{"asset": "BTC", "free": "0.01", "locked": "0"},
                                     {"asset": "USDT", "free": "250.5", "locked": "0"},
                                     {"asset": "LDETH", "free": "1", "locked": "0"},
                                     {"asset": "SOL", "free": "0", "locked": "2"}]},
    "/fapi/v2/positionRisk": [
        {"symbol": "ETHUSDT", "positionAmt": "0.5", "entryPrice": "3000", "markPrice": "3100",
         "unRealizedProfit": "50", "liquidationPrice": "2700", "leverage": "10", "positionSide": "BOTH", "marginType": "cross"},
        {"symbol": "1000PEPEUSDT", "positionAmt": "1000", "entryPrice": "0.012", "markPrice": "0.011",
         "unRealizedProfit": "-1", "liquidationPrice": "0", "leverage": "5", "positionSide": "BOTH"},
        {"symbol": "XRPUSDT", "positionAmt": "-100", "entryPrice": "2", "markPrice": "2.1",
         "unRealizedProfit": "-10", "liquidationPrice": "3", "leverage": "3", "positionSide": "BOTH"},
        {"symbol": "BNBUSDT", "positionAmt": "0", "entryPrice": "0", "markPrice": "600"},
    ],
}
cagrilar = []


def sahte_http(url, basliklar, timeout=15):
    p = urllib.parse.urlparse(url)
    cagrilar.append((p.path, basliklar))
    q = p.query
    sorgu, imza = q.rsplit("&signature=", 1)
    beklenen = hmac.new(os.environ["BINANCE_API_SECRET"].encode(), sorgu.encode(), hashlib.sha256).hexdigest()
    assert imza == beklenen, "imza yanlış"
    assert basliklar["X-MBX-APIKEY"] == os.environ["BINANCE_API_KEY"]
    return SAHTE[p.path]


bh._http = sahte_http

# 1) izinler
iz = bh.izinler()
assert bh.tehlikeli_izinler(iz) == [], bh.tehlikeli_izinler(iz)
assert bh.tehlikeli_izinler({"enableWithdrawals": True, "enableFutures": True}) == ["vadeli İŞLEM", "PARA ÇEKME"]

# 2) spot
sp = bh.spot_bakiyeler()
assert [b["varlik"] for b in sp] == ["BTC", "USDT", "LDETH", "SOL"] and sp[3]["toplam"] == 2

# 3) vadeli
vd = bh.vadeli_pozisyonlar()
assert len(vd) == 3
eth = vd[0]
assert eth["sembol"] == "ETH" and eth["yon"] == "LONG" and eth["kaldirac"] == 10 and eth["liq"] == 2700
pepe = vd[1]
assert pepe["sembol"] == "PEPE" and abs(pepe["giris"] - 0.000012) < 1e-12 and pepe["miktar"] == 1_000_000 and pepe["liq"] is None
assert vd[2]["yon"] == "SHORT"

# 4) LONG listesi: vadeli ETH + PEPE, spot BTC + SOL (USDT, LDETH ve SHORT XRP hariç)
bh.onbellek_temizle()
lp = bh.long_pozisyonlar()
assert [(x["sembol"], x["kaynak"]) for x in lp] == [("ETH", "binance-vadeli"), ("PEPE", "binance-vadeli"),
                                                     ("BTC", "binance-spot"), ("SOL", "binance-spot")], lp
assert lp[2]["ort"] is None

# 5) önbellek: ikinci çağrı ağa gitmez
n = len(cagrilar)
bh.hesap_ozeti()
assert len(cagrilar) == n

# 6) bir bölüm hata verirse diğeri döner
def vadeli_hata(url, b, timeout=15):
    if "/fapi/" in url:
        raise bh.BinanceHata(-2015, "Invalid API-key, IP, or permissions for action.")
    return sahte_http(url, b, timeout)
bh._http = vadeli_hata
oz = bh.hesap_ozeti(zorla=True)
assert oz["spot"] and not oz["vadeli"] and "-2015" in oz["hatalar"]["vadeli"]
bh._http = sahte_http

# 7) saat farkı -1021 → eşitle ve bir kez yeniden dene
durum = {"ilk": True}
def saat_hata(url, b, timeout=15):
    if url.endswith("/api/v3/time"):
        return {"serverTime": 1}
    if durum.pop("ilk", False):
        raise bh.BinanceHata(-1021, "Timestamp outside recvWindow")
    return sahte_http(url, b, timeout)
bh._http = saat_hata
assert bh.izinler()["enableReading"]
bh._http = sahte_http
bh._saat_farki[bh.SPOT] = 0

# 8) güvenlik: izin listesi dışı yol reddedilir, kodda emir uç noktası yok
for yol in ("/api/v3/order", "/fapi/v1/order", "/sapi/v1/capital/withdraw/apply"):
    try:
        bh._imzali_get(bh.SPOT, yol)
        raise AssertionError(f"{yol} reddedilmedi")
    except ValueError:
        pass
kaynak = open(bh.__file__, encoding="utf-8").read()
assert "/order" not in kaynak and "withdraw/" not in kaynak and 'method="POST"' not in kaynak
assert all(p for p, _ in cagrilar if p in bh.IZINLI_YOLLAR)

# 9) anahtar yoksa
os.environ.pop("BINANCE_API_KEY")
assert not bh.bagli_mi()
print("binance_test: tüm testler geçti ✅")
