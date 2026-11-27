"""
Kripto + Forex sinyal botu (Telegram). İşlem AÇMAZ; kararı ve emri siz verirsiniz.
Ek kütüphane gerektirmez (saf Python 3.9+), Termux'ta doğrudan çalışır.

Her parite için üç vade (strateji.py; testler: vade_test.py, forex_test.py, kaldirac_test.py):
  Kripto  kısa: 4s SMA200 + %7 stop   | orta: 1g SMA50 + %10 stop | uzun: 1g SMA200 + %15 stop
  Forex   kısa: 1s | orta: 4s | uzun: 1g — SMA20/50 + ADX + SMA200 + MACD (kanıtlanmış avantajı YOK)
Her sinyalde: oynaklığa göre kaldıraç önerisi (oto x), %1 risk pozisyon büyüklüğü, stop.

Telegram komutları: /durum /detay BTC /son /kaldirac /vade /ac kisa /kapat kisa /guncelle /yardim
Her gün saat 09:00'da durum özeti gönderir.

Ortam değişkenleri (Termux'ta ~/.forexbot.env dosyasında):
  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID

Kullanım:
  python signal_bot.py                 # sürekli çalış
  python signal_bot.py --once          # bir kez kontrol et, çık
  python signal_bot.py --durum         # anlık durum tablosu
  python signal_bot.py --detay BTC     # bir paritenin üç vadesi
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
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # strateji.py / gostergeler.py her durumda bulunsun
import strateji  # noqa: E402

SURUM = "3.0"
KLASOR = Path(__file__).resolve().parent
DURUM_DOSYASI = KLASOR / "signal_state.json"
LOG_DOSYASI = KLASOR / "signals.log"

VARSAYILAN_KRIPTO = "BTC,ETH,SOL"
VARSAYILAN_FOREX = "EURUSD,GBPUSD,USDJPY"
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
    ("forex", "kisa"): "⚠️ Forex: bilgi amaçlı, testlerde kanıtlanmış avantajı yok.",
    ("forex", "orta"): "⚠️ Forex: bilgi amaçlı, testlerde kanıtlanmış avantajı yok.",
    ("forex", "uzun"): "⚠️ Forex: bilgi amaçlı, testlerde kanıtlanmış avantajı yok.",
}

KRIPTOLAR = {"BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "AVAX", "LTC", "DOT", "LINK", "TRX"}

try:  # Mac'teki python.org kurulumunda sertifika eksik olabiliyor
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()


# ================================================================ veri

def ticker(pair: str) -> str:
    p = pair.upper().replace("/", "")
    if "-" in p:
        return p
    if p in KRIPTOLAR:
        return f"{p}-USD"
    for k in KRIPTOLAR:
        if p.startswith(k) and p[len(k):] in ("USD", "USDT"):
            return f"{k}-USD"
    return f"{p}=X"


def kripto_mu(pair: str) -> bool:
    return ticker(pair).endswith("-USD")


def tur(pair: str) -> str:
    return "kripto" if kripto_mu(pair) else "forex"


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


def mumlar_al(pair: str) -> dict[str, list[dict]]:
    """Her zaman dilimi için yalnızca KAPANMIŞ mumlar (son mum atılır). 2 istek/parite."""
    saatlik = yahoo(pair, "1h", "180d")
    gunluk = yahoo(pair, "1d", "2y")
    out = {"1h": saatlik[:-1], "4h": dort_saatlik(saatlik)[:-1], "1d": gunluk[:-1]}
    for k, v in out.items():
        if len(v) < 205:
            raise RuntimeError(f"{k} için yeterli veri yok ({len(v)} mum)")
    return out


# ================================================================ analiz

def vade_analiz(pair: str, vade: str, mumlar: list[dict], interval: str) -> dict:
    if kripto_mu(pair):
        ayar = strateji.KRIPTO_VADELER[vade]
        poz, d = strateji.kripto_pozisyonlar(mumlar, stop=ayar["stop"], sma_n=ayar["sma_n"])
        d["stop_yuzde"], d["sma_n"] = ayar["stop"], ayar["sma_n"]
        durum = {1: "LONG", 0: "NAKİT"}[poz[-1]]
        oto_ayar, bar_yil = strateji.OTO_KALDIRAC["kripto"], strateji.BAR_YIL_KRIPTO[interval]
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
    tum = mumlar_al(pair)
    vadeler = {}
    for v in VADELER:
        interval = (strateji.KRIPTO_VADELER[v]["interval"] if kripto_mu(pair) else strateji.FOREX_VADELER[v])
        vadeler[v] = vade_analiz(pair, v, tum[interval], interval)
    return {"pair": pair, "fiyat": tum["1h"][-1]["c"], "vadeler": vadeler}


def fy(pair: str, f: float | None) -> str:
    if f is None:
        return "-"
    if kripto_mu(pair):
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
    if kripto_mu(p):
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
    if kripto_mu(p):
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
    satirlar.append(f"Mum: {a['zaman']}")
    return "\n".join(satirlar)


def durum_tablosu(sonuclar: list[dict]) -> str:
    sat = [f"📊 Durum — {datetime.now():%d.%m.%Y %H:%M}", "Kısa / Orta / Uzun vade:"]
    for a in sonuclar:
        if "hata" in a:
            sat.append(f"❗ {a['pair']}: {a['hata']}")
            continue
        v = a["vadeler"]
        ikonlar = " ".join(IKON[v[x]["durum"]] for x in VADELER)
        u = v["uzun"]
        ek = ""
        if kripto_mu(a["pair"]):
            if u["durum"] == "LONG" and u.get("stop"):
                ek = f" stop {fy(a['pair'], u['stop'])}"
            elif u.get("bekle_zirve"):
                ek = f" giriş>{fy(a['pair'], u['bekle_zirve'])}"
        oto = max((v[x]["oto"] for x in VADELER if v[x]["durum"] != "NAKİT"), default=None)
        if oto is not None:
            ek += f" {oto:.1f}x"
        sat.append(f"{ikonlar} {a['pair']:7} {fy(a['pair'], a['fiyat'])}{ek}")
    sat.append("🟢 long 🔴 short ⚪ nakit • x: bot kaldıraç önerisi")
    sat.append("Kripto uzun vade: ana sinyal • Forex: bilgi amaçlı • Ayrıntı: /detay BTC")
    return "\n".join(sat)


def detay_mesaji(a: dict) -> str:
    if "hata" in a:
        return f"❗ {a['pair']}: {a['hata']}"
    return "\n\n".join(sinyal_mesaji(a["vadeler"][v]) for v in VADELER)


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
                parca = metin.split()
                komutlar.append([parca[0].split("@")[0].lower()] + parca[1:3])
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
    "Forex orta vade, 5 parite:\n"
    "• 1x: −%13…+%4, kanıtlanmış avantaj yok\n"
    "• 10x: çoğu paritede −%17…−%84 • 30x: −%45…−%100\n"
    "• Oto (ort. 1.1–2.2x): avantaj yok\n\n"
    "Bot kaldıraç önerisi nasıl hesaplanır: hedef oynaklık ÷ son 30 mumun\n"
    "oynaklığı. Kripto hedef %50/yıl, tavan 2x. Forex hedef %10/yıl, tavan 10x.\n"
    "İsabet oranı %20–50; %100'e yakın sistem yok. Kazanç az sayıda büyük\n"
    f"trendden gelir. Genel risk kuralı: işlem başı hesabın en fazla {RISK_TXT}'i.\n"
    "Yatırım tavsiyesi değildir."
)

YARDIM = ("🤖 Sinyal botu v" + SURUM + "\n"
          "/durum — tüm pariteler, 3 vade\n"
          "/detay BTC — bir paritenin ayrıntısı (stop, kaldıraç, risk)\n"
          "/son — son sinyaller\n"
          "/kaldirac — kaldıraç testi ve botun x hesabı\n"
          "/vade — vadeler ve bildirim ayarı\n"
          "/kapat kisa • /ac kisa — vade bildirimini kapat/aç\n"
          "/guncelle — GitHub'dan güncelle ve yeniden başlat\n"
          "/yardim — bu mesaj\n\n"
          "Kripto uzun vade (günlük SMA200 + %15 stop) ana sinyaldir.\n"
          "Forex bilgi amaçlıdır. Her sinyalde bot kaldıraç önerisi (x),\n"
          "%1 risk büyüklüğü ve stop yazar.\n"
          "Bot işlem açmaz; yatırım tavsiyesi değildir.")


def komut_isle(k: list[str], pairs: list[str], tg: Telegram, son_sonuc: list[dict]) -> list[dict]:
    ad, arg = k[0], (k[1] if len(k) > 1 else "")
    if ad in ("/durum", "/status"):
        son_sonuc = hepsini_analiz_et(pairs)
        tg.gonder(durum_tablosu(son_sonuc))
    elif ad == "/detay":
        pair = arg.upper().replace("/", "")
        if not pair:
            tg.gonder("Kullanım: /detay BTC  (veya ETH, EURUSD ...)")
        else:
            tg.gonder(detay_mesaji(hepsini_analiz_et([pair])[0]))
    elif ad == "/son":
        tg.gonder(son_sinyaller())
    elif ad in ("/kaldirac", "/risk"):
        tg.gonder(KALDIRAC_BILGI)
    elif ad == "/vade":
        tg.gonder(vade_mesaji())
    elif ad in ("/kapat", "/ac"):
        tg.gonder(bildirim_ayarla(arg, ad == "/ac"))
    elif ad == "/guncelle":
        guncelle(tg)
    else:  # /start, /yardim, /help ve bilinmeyenler
        tg.gonder(YARDIM)
    return son_sonuc


def calis(pairs: list[str], tg: Telegram) -> None:
    print(f"Sinyal botu v{SURUM} | {', '.join(pairs)} | Telegram: {'açık' if tg.aktif else 'KAPALI'}")
    tg.bekleyenleri_atla()
    son_sonuc = kontrol(pairs, tg)
    tg.gonder(f"✅ Sinyal botu v{SURUM} başladı.\n\n" + durum_tablosu(son_sonuc))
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
    p.add_argument("--once", action="store_true")
    p.add_argument("--durum", action="store_true")
    p.add_argument("--detay", metavar="PARITE")
    p.add_argument("--chat-id-bul", action="store_true")
    p.add_argument("--test-bildirim", action="store_true")
    p.add_argument("--surum", action="store_true")
    a = p.parse_args()
    pairs = [x.strip().upper() for x in f"{a.kripto},{a.forex}".split(",") if x.strip()]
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
