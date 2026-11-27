"""
Kripto + Forex sinyal botu (Telegram). İşlem AÇMAZ; kararı ve emri siz verirsiniz.
Ek kütüphane gerektirmez (saf Python 3.9+), Termux'ta doğrudan çalışır.

Stratejiler (strateji.py, geçmiş testleri: kripto_test.py, forex_test.py):
  Kripto (ana sinyal) : günlük mum, SMA200 trend + zirveden %15 iz süren stop, sadece long.
  Forex (bilgi amaçlı): 4 saatlik mum, SMA20/50 + ADX>20 + SMA200 + MACD onayı.
                        Testlerde kanıtlanmış bir avantajı YOK; mesajlarda bu belirtilir.

Telegram komutları:  /durum  /son  /kaldirac  /yardim
Her gün saat 09:00'da durum özeti gönderir.

Ortam değişkenleri (Termux'ta ~/.forexbot.env dosyasında):
  TELEGRAM_TOKEN, TELEGRAM_CHAT_ID

Kullanım:
  python signal_bot.py                 # sürekli çalış
  python signal_bot.py --once          # bir kez kontrol et, çık
  python signal_bot.py --durum         # anlık durum tablosu
  python signal_bot.py --chat-id-bul   # Telegram chat ID'nizi gösterir
  python signal_bot.py --test-bildirim # Telegram'a deneme mesajı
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

SURUM = "2.1"
KLASOR = Path(__file__).resolve().parent
DURUM_DOSYASI = KLASOR / "signal_state.json"
LOG_DOSYASI = KLASOR / "signals.log"

VARSAYILAN_KRIPTO = "BTC,ETH,SOL"
VARSAYILAN_FOREX = "EURUSD,GBPUSD,USDJPY"
KONTROL_SN = 15 * 60          # 15 dakikada bir veri kontrolü
OZET_SAATI = 9                # her gün 09:00 özet
RISK = 0.01                   # işlem başı önerilen risk: hesabın %1'i
HATA_UYARI = 3                # bir parite art arda bu kadar hata verirse Telegram'a uyarı
FOREX_AYAR = strateji.FOREX_VARYANTLAR["D_adx_trend_macd"]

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


def http_json(url: str, data: bytes | None = None, timeout: int = 20) -> dict:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return json.load(r)


def mumlar_al(pair: str) -> tuple[list[dict], str]:
    """Kapanmış mumları döndürür. Kripto: günlük. Forex: 4 saatlik."""
    if kripto_mu(pair):
        interval, rng, etiket = "1d", "2y", "1g"
    else:
        interval, rng, etiket = "1h", "180d", "4s"
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker(pair)}"
           f"?interval={interval}&range={rng}")
    r = http_json(url)["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    mumlar = [
        {"t": datetime.fromtimestamp(t, timezone.utc), "o": o, "h": h, "l": l, "c": c}
        for t, o, h, l, c in zip(r["timestamp"], q["open"], q["high"], q["low"], q["close"])
        if None not in (o, h, l, c)
    ]
    if not kripto_mu(pair):  # 1 saatlik -> 4 saatlik (UTC 00/04/08/...)
        gruplar: dict[datetime, dict] = {}
        for m in mumlar:
            k = m["t"].replace(hour=m["t"].hour - m["t"].hour % 4, minute=0, second=0, microsecond=0)
            if k not in gruplar:
                gruplar[k] = {"t": k, "o": m["o"], "h": m["h"], "l": m["l"], "c": m["c"]}
            else:
                g = gruplar[k]
                g["h"], g["l"], g["c"] = max(g["h"], m["h"]), min(g["l"], m["l"]), m["c"]
        mumlar = [gruplar[k] for k in sorted(gruplar)]
    if len(mumlar) < 205:
        raise RuntimeError(f"yeterli veri yok ({len(mumlar)} mum)")
    return mumlar[:-1], etiket  # son mum henüz kapanmamış olabilir


# ================================================================ analiz

def analiz(pair: str) -> dict:
    mumlar, etiket = mumlar_al(pair)
    if kripto_mu(pair):
        poz, d = strateji.kripto_pozisyonlar(mumlar)
        durum = {1: "LONG", 0: "NAKİT"}[poz[-1]]
    else:
        poz, d = strateji.forex_pozisyonlar(mumlar, **FOREX_AYAR)
        durum = {1: "LONG", -1: "SHORT", 0: "NAKİT"}[poz[-1]]
    return {
        "pair": pair, "etiket": etiket, "durum": durum, "degisti": poz[-1] != poz[-2],
        "fiyat": mumlar[-1]["c"], "zaman": mumlar[-1]["t"].strftime("%Y-%m-%d %H:%M UTC"),
        **d,
    }


def fy(pair: str, f: float | None) -> str:
    if f is None:
        return "-"
    if kripto_mu(pair):
        return f"{f:,.2f}" if f >= 1 else f"{f:.5f}"
    return f"{f:.3f}" if "JPY" in pair.upper() else f"{f:.5f}"


def kripto_risk_satirlari(a: dict) -> list[str]:
    p, f, stop = a["pair"], a["fiyat"], a["stop"]
    tablo = strateji.kaldirac_tablosu(f, stop, (1, 2, 3))
    oran = min(strateji.risk_pozisyonu(f, stop, RISK), 1.0)
    sat = [f"💼 Kaldıraçsız: stop şu an %{tablo[0]['stopta_kayip'] * 100:.0f} aşağıda. "
           f"Hesabın sadece %{RISK * 100:.0f}'ini riske atmak için en fazla sermayenin %{oran * 100:.0f} kadarıyla girilir."]
    parca = []
    for t in tablo[1:]:
        lk = "stoptan ÖNCE likide!" if t["stop_once_likide"] else f"likidasyon {fy(p, t['likidasyon'])}"
        parca.append(f"{t['kaldirac']}x → stopta hesap −%{t['stopta_kayip'] * 100:.0f}, {lk}")
    sat.append("⚡ Kaldıraçlı: " + " | ".join(parca))
    sat.append("   Testte 2x getiriyi ETH'de artırdı, SOL'de 2024–26'da azalttı; düşüş %86'ya çıktı. 3x+ hesabı sıfırlayabildi.")
    return sat


KALDIRAC_BILGI = (
    "⚡ Kaldıraç testi (kaldirac_test.py, geçmiş veri)\n\n"
    "Kripto, trend + %15 stop, BTC/ETH/SOL:\n"
    "• 1x (spot): tüm dönemlerde pozitif, maks. düşüş %18–58\n"
    "• 2x: ETH'de getiri arttı, BTC'de 1x'e yakın, SOL 2024–26'da azaldı; düşüş %32–86\n"
    "• 3x: SOL'de hesap sıfırlandı (likidasyon), BTC'de düşüş %96\n"
    "• 5x: 3 coinin 3'ünde de tüm dönemde hesap sıfırlandı\n\n"
    "Forex, 4 saatlik kural, 5 parite:\n"
    "• 1x: −%13…+%4, kanıtlanmış avantaj yok\n"
    "• 10x: çoğu paritede −%17…−%84\n"
    "• 30x: −%45…−%100, 2 paritede hesap sıfırlandı\n\n"
    "İsabet oranı %20–50 arası; %100'e yakın sistem yok.\n"
    "Kazanç az sayıda büyük trendden gelir, kaldıraç bu trendlere\n"
    "ulaşmadan hesabı bitirebilir. Genel risk kuralı: işlem başı\n"
    f"hesabın en fazla %{RISK * 100:.0f}'i. Yatırım tavsiyesi değildir."
)


IKON = {"LONG": "🟢", "SHORT": "🔴", "NAKİT": "⚪"}
EYLEM = {"LONG": "AL (LONG)", "SHORT": "SAT (SHORT)", "NAKİT": "ÇIK / NAKİTTE BEKLE"}


def sinyal_mesaji(a: dict, test: bool = False) -> str:
    p = a["pair"]
    satirlar = [f"{'[TEST] ' if test else ''}{IKON[a['durum']]} {p} ({a['etiket']}): {EYLEM[a['durum']]}",
                f"Fiyat: {fy(p, a['fiyat'])}"]
    if a.get("neden"):
        satirlar.append(f"Neden: {a['neden']}")
    if kripto_mu(p):
        if a["durum"] == "LONG" and a.get("stop"):
            satirlar.append(f"İz süren stop: {fy(p, a['stop'])} (zirve {fy(p, a['zirve'])} −%15)")
            satirlar += kripto_risk_satirlari(a)
        satirlar.append(f"SMA200: {fy(p, a['sma200'])} | RSI {a['rsi']:.0f} | ADX {a['adx']:.0f}")
        satirlar.append("Strateji: trend + %15 stop (geçmiş testlerde tüm dönemlerde pozitif)")
    else:
        if a["durum"] != "NAKİT" and a.get("stop") is None and a.get("atr"):
            yon = 1 if a["durum"] == "LONG" else -1
            stop = a['fiyat'] - yon * 2 * a['atr']
            satirlar.append(f"Öneri stop (2×ATR): {fy(p, stop)}"
                            f" | hedef (3×ATR): {fy(p, a['fiyat'] + yon * 3 * a['atr'])}")
            buyukluk = strateji.risk_pozisyonu(a["fiyat"], stop, RISK)
            satirlar.append(f"💼 Hesabın %{RISK * 100:.0f}'i riske: pozisyon = sermaye × {buyukluk:.1f}"
                            f" (≈{buyukluk:.0f}x kaldıraç).")
            satirlar.append("⚡ Testte kaldıraç kaybı büyüttü: 10x'te çoğu paritede −%17…−%84, 30x'te −%45…−%100.")
        satirlar.append(f"Güç puanı: {a['puan']}/4 | ADX {a['adx']:.0f} | RSI {a['rsi']:.0f}")
        satirlar.append("⚠️ Forex sinyali bilgi amaçlıdır; testlerde kanıtlanmış avantajı yok.")
    satirlar.append(f"Mum: {a['zaman']}")
    return "\n".join(satirlar)


def durum_tablosu(sonuclar: list[dict]) -> str:
    sat = [f"📊 Durum — {datetime.now():%d.%m.%Y %H:%M}"]
    for a in sonuclar:
        if "hata" in a:
            sat.append(f"❗ {a['pair']}: {a['hata']}")
            continue
        ek = ""
        if kripto_mu(a["pair"]):
            if a["durum"] == "LONG" and a.get("stop"):
                ek = f" stop {fy(a['pair'], a['stop'])}"
            elif a.get("bekle_zirve"):
                ek = f" (yeniden giriş > {fy(a['pair'], a['bekle_zirve'])})"
            else:
                ek = f" (SMA200 {fy(a['pair'], a['sma200'])})"
        else:
            ek = f" güç {a['puan']}/4"
        sat.append(f"{IKON[a['durum']]} {a['pair']:7} {a['durum']:5} {fy(a['pair'], a['fiyat'])}{ek}")
    sat.append("Kripto: ana sinyal • Forex: bilgi amaçlı")
    return "\n".join(sat)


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
        try:
            self._api("sendMessage", {"chat_id": self.chat_id, "text": metin})
        except Exception as e:
            print(f"  Telegram gönderme hatası: {e}")

    def komutlari_al(self, bekle: int) -> list[str]:
        """Sadece TELEGRAM_CHAT_ID'den gelen komutları döndürür (başkaları yok sayılır)."""
        if not self.token:
            time.sleep(bekle)
            return []
        try:
            r = self._api("getUpdates", {"offset": self.offset, "timeout": bekle}, timeout=bekle + 15)
        except Exception as e:
            print(f"  Telegram okuma hatası: {e}")
            time.sleep(min(bekle, 30))
            return []
        komutlar = []
        for u in r.get("result", []):
            self.offset = u["update_id"] + 1
            msg = u.get("message") or {}
            if str(msg.get("chat", {}).get("id")) == self.chat_id and msg.get("text", "").startswith("/"):
                komutlar.append(msg["text"].split()[0].split("@")[0].lower())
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


# ================================================================ ana döngü

def durum_oku() -> dict:
    try:
        return json.loads(DURUM_DOSYASI.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def hepsini_analiz_et(pairs: list[str]) -> list[dict]:
    out = []
    for p in pairs:
        try:
            out.append(analiz(p))
        except Exception as e:
            out.append({"pair": p, "hata": str(e)[:80]})
    return out


HATA_SAYACI: dict[str, int] = {}


def kontrol(pairs: list[str], tg: Telegram) -> list[dict]:
    durum = durum_oku()
    sonuclar = hepsini_analiz_et(pairs)
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Kontrol")
    for a in sonuclar:
        if "hata" in a:
            print(f"  {a['pair']}: HATA — {a['hata']}")
            HATA_SAYACI[a["pair"]] = HATA_SAYACI.get(a["pair"], 0) + 1
            if HATA_SAYACI[a["pair"]] == HATA_UYARI:
                tg.gonder(f"❗ {a['pair']}: art arda {HATA_UYARI} kontrolde veri alınamadı.\n{a['hata']}\n"
                          "Bot çalışıyor, sorun düzelince otomatik devam eder.")
            continue
        if HATA_SAYACI.pop(a["pair"], 0) >= HATA_UYARI:
            tg.gonder(f"✅ {a['pair']}: veri yeniden alınıyor.")
        anahtar = f"{a['pair']}_v2"
        eski = durum.get(anahtar)
        print(f"  {a['pair']:7} {a['durum']:5} {fy(a['pair'], a['fiyat'])}"
              f"{'  ← YENİ SİNYAL' if eski and eski['durum'] != a['durum'] else ''}")
        # İlk çalıştırmada bildirim yok (sadece kayıt); sonra yalnızca durum değişince bildir.
        if eski and eski["durum"] != a["durum"] and eski["zaman"] != a["zaman"]:
            metin = sinyal_mesaji(a)
            print("  >>> " + metin.replace("\n", " | "))
            tg.gonder(metin)
            mac_bildirimi(metin.split("\n")[0], metin.split("\n")[1])
            with LOG_DOSYASI.open("a") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M}\t{a['pair']}\t{a['durum']}\t{a['fiyat']}\t{a.get('neden', '')}\n")
        durum[anahtar] = {"durum": a["durum"], "zaman": a["zaman"]}
    gecici = DURUM_DOSYASI.with_suffix(".tmp")  # yarım yazılmış dosya kalmasın
    gecici.write_text(json.dumps(durum, indent=2))
    os.replace(gecici, DURUM_DOSYASI)
    return sonuclar


def son_sinyaller(n: int = 8) -> str:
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
            out.append(f"{parca[0]}  {IKON.get(parca[2], '•')} {parca[1]} {parca[2]}")
    return "\n".join(out)


YARDIM = ("🤖 Sinyal botu v" + SURUM + "\n"
          "/durum — tüm paritelerin anlık durumu\n"
          "/son — son sinyaller\n"
          "/kaldirac — kaldıraç testi sonuçları ve risk\n"
          "/yardim — bu mesaj\n\n"
          "Kripto (BTC, ETH, SOL): günlük trend + %15 stop — ana sinyal.\n"
          "Forex: 4 saatlik SMA + ADX/SMA200/MACD — bilgi amaçlı.\n"
          "Sinyallerde kaldıraçsız pozisyon önerisi ve 2x/3x risk satırı vardır.\n"
          "Bot işlem açmaz; yatırım tavsiyesi değildir.")


def calis(pairs: list[str], tg: Telegram) -> None:
    print(f"Sinyal botu v{SURUM} | {', '.join(pairs)} | Telegram: {'açık' if tg.aktif else 'KAPALI'}")
    son_sonuc = kontrol(pairs, tg)
    tg.gonder("✅ Sinyal botu başladı.\n\n" + durum_tablosu(son_sonuc))
    son_kontrol = time.time()
    son_ozet_gunu = datetime.now().date() if datetime.now().hour >= OZET_SAATI else None
    while True:
        try:
            for k in tg.komutlari_al(bekle=50):
                if k in ("/durum", "/status"):
                    son_sonuc = hepsini_analiz_et(pairs)
                    tg.gonder(durum_tablosu(son_sonuc))
                elif k == "/son":
                    tg.gonder(son_sinyaller())
                elif k in ("/kaldirac", "/risk"):
                    tg.gonder(KALDIRAC_BILGI)
                else:  # /start, /yardim, /help ve bilinmeyenler
                    tg.gonder(YARDIM)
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
            print(f"  Beklenmeyen hata: {e}")
            time.sleep(30)


def main():
    p = argparse.ArgumentParser(description="Kripto + forex sinyal botu")
    p.add_argument("--kripto", default=VARSAYILAN_KRIPTO, help="virgülle; boş bırakmak için ''")
    p.add_argument("--forex", default=VARSAYILAN_FOREX, help="virgülle; boş bırakmak için ''")
    p.add_argument("--once", action="store_true")
    p.add_argument("--durum", action="store_true")
    p.add_argument("--chat-id-bul", action="store_true")
    p.add_argument("--test-bildirim", action="store_true")
    a = p.parse_args()
    pairs = [x.strip().upper() for x in f"{a.kripto},{a.forex}".split(",") if x.strip()]
    tg = Telegram()

    if a.chat_id_bul:
        tg.chat_id_bul()
    elif a.test_bildirim:
        ornek = {"pair": "BTC", "etiket": "1g", "durum": "LONG", "fiyat": 60000.0, "zaman": "test",
                 "neden": "deneme mesajı", "stop": 51000.0, "zirve": 60000.0, "sma200": 55000.0,
                 "rsi": 55.0, "adx": 25.0}
        metin = sinyal_mesaji(ornek, test=True)
        print(metin)
        if not tg.aktif:
            print("\n(Telegram kapalı: TELEGRAM_TOKEN ve TELEGRAM_CHAT_ID ayarlı değil)")
        tg.gonder(metin)
        mac_bildirimi(metin.split("\n")[0], metin.split("\n")[1])
    elif a.durum:
        print(durum_tablosu(hepsini_analiz_et(pairs)))
    elif a.once:
        kontrol(pairs, tg)
    else:
        calis(pairs, tg)


if __name__ == "__main__":
    main()
