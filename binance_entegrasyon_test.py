"""signal_bot Binance akışı + stop hatırlatıcı entegrasyon testi (sahte API, ağ yok, gerçek ~/.forexbot.env'e dokunmaz)."""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("BINANCE_API_KEY", None); os.environ.pop("BINANCE_API_SECRET", None)
import signal_bot as sb, binance_hesap as bh, kasa
tmp = Path(tempfile.mkdtemp())
sb.ENV_DOSYASI = tmp / "env"; sb.DURUM_DOSYASI = tmp / "state.json"; kasa.DOSYA = tmp / "islemler.json"

IZIN = {"enableReading": True, "ipRestrict": False}
def sahte_http(url, b, timeout=15):
    if "apiRestrictions" in url: return dict(IZIN)
    if "/api/v3/account" in url: return {"balances": [{"asset":"BTC","free":"0.01","locked":"0"},{"asset":"USDT","free":"100","locked":"0"},{"asset":"SHIBX","free":"5","locked":"0"}]}
    if "positionRisk" in url: return [{"symbol":"ETHUSDT","positionAmt":"0.5","entryPrice":"3000","markPrice":"2950","unRealizedProfit":"-25","liquidationPrice":"2900","leverage":"20","positionSide":"BOTH"},
                                      {"symbol":"XRPUSDT","positionAmt":"-100","entryPrice":"2","markPrice":"2.1","unRealizedProfit":"-10","liquidationPrice":"3","leverage":"3","positionSide":"BOTH"}]
    raise AssertionError(url)
bh._http = sahte_http

def v(durum, stop): return {"durum": durum, "stop": stop}
def sahte_analiz(s):
    if s == "ETH": return {"pair":"ETH","fiyat":2950,"vadeler":{"uzun":v("LONG",2700),"orta":v("LONG",2880),"kisa":v("NAKIT",None)}}
    if s == "BTC": return {"pair":"BTC","fiyat":90000,"vadeler":{"uzun":v("LONG",80000),"orta":v("NAKIT",None),"kisa":v("NAKIT",None)}}
    raise RuntimeError("yok")
sb.analiz = sahte_analiz

class TG:
    misafir_mi = False
    def __init__(s): s.m = []
    def gonder(s, metin, dugme=None): s.m.append(metin); return True
    def mesaj_sil(s, mid): return True
tg = TG()
KEY = "A" * 64; SEC = "B" * 64

# bağlı değilken
m, d = sb.binance_mesaji([]); assert "bağlı değil" in m and d
assert "açık LONG işlemin yok" in sb.stop_mesaji([])

# akış: /anahtar binance → key → secret
sb.komut_isle(["/anahtar", "binance"], [], tg, [])
assert "API KEY" in tg.m[-1] and sb.BEKLEYEN_ANAHTAR["saglayici"] == "binance"
sb.komut_isle(["__metin", KEY, "11"], [], tg, [])
assert "Secret" in tg.m[-1].replace("SECRET", "Secret") and not os.environ.get("BINANCE_API_KEY")
sb.komut_isle(["__metin", SEC, "12"], [], tg, [])
env = sb.ENV_DOSYASI.read_text()
assert f'BINANCE_API_KEY="{KEY}"' in env and f'BINANCE_API_SECRET="{SEC}"' in env, env
assert any("SADECE OKUMA" in x for x in tg.m), tg.m
ozet = tg.m[-1]
print(ozet); print("-----")
assert "ETH LONG 20x" in ozet and "Likidasyon" in ozet and "ÖNCE" in ozet and "XRP SHORT" in ozet and "BTC" in ozet and "100.00 USDT" in ozet

# stop
st = sb.stop_mesaji([]); print(st); print("-----")
assert "ETH (Binance vadeli)" in st and "BTC (Binance spot)" in st and "giriş fiyatı bilinmiyor" in st
# kasa kaydı da çalışsın
kasa.islem_ekle("al", "BTC", 0.02, 85000, "USD")
st = sb.stop_mesaji([]); assert "BTC (Binance spot)" in st and "giriş 85,000" not in st  # Binance esas
kasa.islem_ekle("al", "SOL", 1, 150, "USD")
sb.analiz = lambda s, _e=sb.analiz: {"pair":"SOL","fiyat":160,"vadeler":{"uzun":v("LONG",140),"orta":v("LONG",145),"kisa":v("NAKIT",None)}} if s == "SOL" else _e(s)
st = sb.stop_mesaji([]); assert "SOL • giriş" in st and "/sat BTC" in st
# uyarılar: ETH 2950, orta stop 2880 → %2.4 yakın
tg.m.clear(); sb.stop_uyarilari(tg, [])
assert len(tg.m) == 1 and "STOPA YAKIN — ETH LONG (Binance vadeli)" in tg.m[0], tg.m
tg.m.clear(); sb.stop_uyarilari(tg, []); assert tg.m == []  # günde bir kez

# tehlikeli izin → silinir
IZIN["enableFutures"] = True
sb.komut_isle(["/anahtar", "binance"], [], tg, [])
sb.komut_isle(["__metin", KEY, "21"], [], tg, []); sb.komut_isle(["__metin", SEC, "22"], [], tg, [])
assert "FAZLA İZİN" in tg.m[-1] and "vadeli İŞLEM" in tg.m[-1] and "BINANCE" not in sb.ENV_DOSYASI.read_text() and not bh.bagli_mi()
IZIN.pop("enableFutures")

# geçersiz anahtar biçimi
sb.komut_isle(["/anahtar", "binance"], [], tg, [])
sb.komut_isle(["__metin", "kisa anahtar", "31"], [], tg, []); assert "benzemiyor" in tg.m[-1]
# başka komut beklemeyi iptal eder
sb.komut_isle(["/anahtar", "binance"], [], tg, []); sb.komut_isle(["/binance", "sil"], [], tg, [])
assert not sb.BEKLEYEN_ANAHTAR
# yanlış secret → -1022 → silinir
def kotu(url, b, timeout=15): raise bh.BinanceHata(-1022, "Signature for this request is not valid.")
bh._http = kotu
sb.komut_isle(["/anahtar", "binance"], [], tg, []); sb.komut_isle(["__metin", KEY, "41"], [], tg, []); sb.komut_isle(["__metin", SEC, "42"], [], tg, [])
assert "Secret Key yanlış" in tg.m[-1] and not bh.bagli_mi()
# YZ anahtar akışı bozulmadı
assert "Hangi yapay zekânın" in sb.anahtar_menusu("")[0] and "Binance" in sb.anahtar_menusu("")[0]
print("entegrasyon: tüm testler geçti ✅")
