"""
"Para kazandırır mı?" testleri (2026-12). Gerçek para kullanmaz. Parametreler test ÖNCESİ sabitlendi;
sonuca göre değiştirilmedi (parametre avcılığı yok). Veri: botun Yahoo fonksiyonu + Binance vadeli fonlama.

  1. Coin rotasyonu: her 30 günde son 90 günün en güçlü 3 coini (getirisi > 0), eşit ağırlık;
     BTC SMA200 altındaysa nakit. Maliyet %0.1/işlem. Kıyas: BTC al-tut, eşit ağırlıklı sepet al-tut.
     ⚠️ Evren bugünün büyük coinleri (hayatta kalma yanlılığı: batan coinler yok → sonuç olduğundan iyi görünür).
  2. Akıllı düzenli alım (DCA): her 7 günde 100 birim; akıllı = fiyat/SMA200 < 0.8 → 2x, < 1 → 1.5x,
     < 1.5 → 1x, < 2 → 0.5x, ≥ 2 → 0.25x. Ölçüt: ortalama maliyet ve dönem sonu değer / yatırılan.
  3. Fonlama arbitrajı (piyasa yönsüz): spot long + vadeli short (1x), fonlamayı topla.
     a) hep açık, b) 7 günlük ort. fonlama > %0.01/8s iken aç, < 0 olunca kapat. Maliyet giriş+çıkış %0.3.
  4. Bot portföyü: BTC/ETH/SOL'e 1/3, her biri uzun vade kuralıyla (SMA200 + %15 iz süren stop). Maliyet %0.1.
  5. Forex rotasyonu: her 30 günde 14 majör/çapraz paritede (TRY/MXN hariç, swap yok) son 90 günün en güçlü 2'si long, en zayıf 2'si short.
     Maliyet %0.02/işlem. (Tek parite momentumu daha önce test edildi, avantaj yoktu.)

  .venv/bin/python para_test.py
"""
from __future__ import annotations

import json
import time
import urllib.request
from datetime import date, datetime, timezone

import gostergeler as g
import signal_bot
import strateji

DONEMLER = [("2019–21", date(2019, 1, 1), date(2022, 1, 1)), ("2022–23", date(2022, 1, 1), date(2024, 1, 1)),
            ("2024–26", date(2024, 1, 1), date(2027, 1, 1))]
COINLER = ["BTC", "ETH", "XRP", "LTC", "BCH", "ADA", "DOGE", "LINK", "BNB", "TRX", "XLM", "ETC", "SOL", "AVAX", "DOT"]
FOREX = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "EURGBP", "EURJPY", "GBPJPY",
         "EURCHF", "AUDJPY", "CADJPY", "AUDNZD"]
# USDTRY/EURTRY/USDMXN çıkarıldı: yüksek faizli para birimlerinde swap (faiz farkı) maliyeti testte yok,
# TL'nin değer kaybını "kâr" gibi gösterir; gerçekte long USDTRY'nin swap'ı bu kazancı siler.


def seri(sym: str, yahoo_sym: str | None = None) -> dict[date, float]:
    for deneme in range(3):
        try:
            m = signal_bot.yahoo(yahoo_sym or sym, "1d", "10y")  # "max" aylık veri döndürüyor
            return {x["t"].date(): x["c"] for x in m}
        except Exception:
            time.sleep(3)
    return {}


def binance_seri(coin: str) -> dict[date, float]:
    """Binance günlük kapanışları (2017'den beri, sayfalı). Olmazsa boş."""
    out, bas = {}, int(datetime(2017, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    for host in ("https://data-api.binance.vision", "https://api.binance.com"):
        try:
            while True:
                url = f"{host}/api/v3/klines?symbol={coin}USDT&interval=1d&startTime={bas}&limit=1000"
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}),
                                            timeout=30, context=signal_bot.SSL_CTX) as r:
                    veri = json.load(r)
                for k in veri:
                    out[datetime.fromtimestamp(k[0] / 1000, timezone.utc).date()] = float(k[4])
                if len(veri) < 1000:
                    return out
                bas = veri[-1][0] + 1
        except Exception:
            out = {}
            continue
    return out


def coin_seri(coin: str) -> dict[date, float]:
    s = binance_seri(coin)
    return s if len(s) > 300 else seri(coin, f"{coin}-USD")


def yuzde(x: float) -> str:
    return f"{x * 100:+.0f}%"


def portfoy_sim(gunler, fiyat, hedef_fn, bas, bit, maliyet):
    """Her gün kapanışta hedef ağırlıklar (yalnızca o güne kadarki veriyle); ertesi gün getirisi uygulanır."""
    idx = [i for i, d in enumerate(gunler) if bas <= d < bit]
    if len(idx) < 30:
        return None
    deger, tepe, en_dusuk = 1.0, 1.0, 0.0
    agirlik: dict[str, float] = {}
    for i in idx[:-1]:
        yeni = hedef_fn(i)
        if yeni is not None:
            devir = sum(abs(yeni.get(k, 0) - agirlik.get(k, 0)) for k in set(yeni) | set(agirlik))
            deger *= 1 - devir * maliyet
            agirlik = yeni
        getiri = 0.0
        for k, w in agirlik.items():
            p0, p1 = fiyat[k].get(gunler[i]), fiyat[k].get(gunler[i + 1])
            if p0 and p1:
                getiri += w * (p1 / p0 - 1)
        deger *= 1 + getiri
        # ağırlıklar fiyatla kayar
        if agirlik and 1 + getiri > 0:
            kay = {}
            for k, w in agirlik.items():
                p0, p1 = fiyat[k].get(gunler[i]), fiyat[k].get(gunler[i + 1])
                kay[k] = w * ((p1 / p0) if p0 and p1 else 1) / (1 + getiri)
            agirlik = kay
        tepe = max(tepe, deger)
        en_dusuk = min(en_dusuk, deger / tepe - 1)
    return deger - 1, en_dusuk


def gecmis_getiri(fiyat_k, gunler, i, n):
    p1 = fiyat_k.get(gunler[i])
    p0 = fiyat_k.get(gunler[i - n]) if i >= n else None
    return (p1 / p0 - 1) if p0 and p1 else None


# ================================================================ 1. coin rotasyonu

def test_rotasyon(fiyat):
    gunler = sorted(fiyat["BTC"])
    btc = [fiyat["BTC"][d] for d in gunler]
    s200 = g.sma(btc, 200)
    ilk = {k: min(v) for k, v in fiyat.items() if v}
    print("\n1) COİN ROTASYONU (90 gün en güçlü 3, 30 günde bir, BTC SMA200 filtresi, %0.1 maliyet)")
    print(f"   {'dönem':8} {'rotasyon':>18} {'BTC al-tut':>18} {'sepet al-tut':>18}")
    for ad, bas, bit in DONEMLER:
        bas_i = next(i for i, d in enumerate(gunler) if d >= bas)

        def rot(i, bas_i=bas_i):
            if (i - bas_i) % 30:
                return None
            if s200[i] is None or btc[i] < s200[i]:
                return {}
            puan = []
            for k in COINLER:
                if (gunler[i] - ilk[k]).days < 200:
                    continue
                r = gecmis_getiri(fiyat[k], gunler, i, 90)
                if r is not None and r > 0:
                    puan.append((r, k))
            en = [k for _, k in sorted(puan, reverse=True)[:3]]
            return {k: 1 / len(en) for k in en} if en else {}

        def btc_tut(i, bas_i=bas_i):
            return {"BTC": 1.0} if i == bas_i else None

        def sepet(i, bas_i=bas_i):
            if (i - bas_i) % 30:
                return None
            var = [k for k in COINLER if fiyat[k].get(gunler[i]) and (gunler[i] - ilk[k]).days >= 30]
            return {k: 1 / len(var) for k in var}

        r = portfoy_sim(gunler, fiyat, rot, bas, bit, 0.001)
        b = portfoy_sim(gunler, fiyat, btc_tut, bas, bit, 0.001)
        s = portfoy_sim(gunler, fiyat, sepet, bas, bit, 0.001)
        f = lambda x: f"{yuzde(x[0])} (düş {x[1] * 100:.0f}%)" if x else "veri yok"
        print(f"   {ad:8} {f(r):>18} {f(b):>18} {f(s):>18}")


# ================================================================ 2. akıllı DCA

def carpan(oran: float) -> float:
    return 2.0 if oran < 0.8 else 1.5 if oran < 1.0 else 1.0 if oran < 1.5 else 0.5 if oran < 2.0 else 0.25


def test_dca(seriler):
    print("\n2) DÜZENLİ ALIM (her 7 günde 100; akıllı = ortalamanın altında çok, çok üstünde az al)")
    print(f"   {'varlık':8} {'dönem':8} {'düz: sonuç/yatırılan':>22} {'akıllı: sonuç/yatırılan':>24} {'maliyet farkı':>14}")
    for ad, s in seriler.items():
        gunler = sorted(s)
        c = [s[d] for d in gunler]
        s200 = g.sma(c, 200)
        for dad, bas, bit in DONEMLER:
            idx = [i for i, d in enumerate(gunler) if bas <= d < bit and s200[i]]
            if len(idx) < 60:
                continue
            son = c[idx[-1]]
            duz_y = duz_a = ak_y = ak_a = 0.0
            sonraki = gunler[idx[0]]
            for i in idx:
                if gunler[i] < sonraki:
                    continue
                sonraki = date.fromordinal(gunler[i].toordinal() + 7)
                duz_y += 100
                duz_a += 100 / c[i]
                tutar = 100 * carpan(c[i] / s200[i])
                ak_y += tutar
                ak_a += tutar / c[i]
            duz_m, ak_m = duz_y / duz_a, ak_y / ak_a
            print(f"   {ad:8} {dad:8} {duz_a * son / duz_y:>21.2f}x {ak_a * son / ak_y:>23.2f}x "
                  f"{(ak_m / duz_m - 1) * 100:>+12.1f}%")
    print("   maliyet farkı < 0 → akıllı alımın ortalama maliyeti daha düşük (iyi)")


# ================================================================ 3. fonlama arbitrajı

def fonlama_gecmisi(sembol: str) -> list[tuple[datetime, float]]:
    out, bas = [], int(datetime(2020, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    while True:
        url = f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={sembol}USDT&startTime={bas}&limit=1000"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}),
                                        timeout=30, context=signal_bot.SSL_CTX) as r:
                veri = json.load(r)
        except Exception:
            break
        if not veri:
            break
        out += [(datetime.fromtimestamp(x["fundingTime"] / 1000, timezone.utc), float(x["fundingRate"])) for x in veri]
        if len(veri) < 1000:
            break
        bas = veri[-1]["fundingTime"] + 1
        time.sleep(0.3)
    return out


def test_fonlama():
    print("\n3) FONLAMA ARBİTRAJI (spot long + vadeli short 1x; yıllık getiri, maliyet dahil)")
    print(f"   {'coin':6} {'dönem':8} {'hep açık':>10} {'filtreli':>10} {'negatif fonlama payı':>22}")
    for coin in ("BTC", "ETH", "SOL", "XRP", "DOGE"):
        f = fonlama_gecmisi(coin)
        if not f:
            print(f"   {coin}: veri alınamadı")
            continue
        for dad, bas, bit in DONEMLER:
            parca = [(t, r) for t, r in f if bas <= t.date() < bit]
            if len(parca) < 100:
                continue
            yil = (parca[-1][0] - parca[0][0]).days / 365 or 1
            hep = sum(r for _, r in parca) - 0.003
            # filtreli: son 21 ödemenin (7 gün) ortalaması > 0.0001 iken aç, < 0 iken kapat
            acik, top, islem = False, 0.0, 0
            for i, (_, r) in enumerate(parca):
                if acik:
                    top += r
                ort = sum(x for _, x in parca[max(0, i - 20):i + 1]) / min(i + 1, 21)
                if not acik and ort > 0.0001:
                    acik, islem = True, islem + 1
                elif acik and ort < 0:
                    acik = False
            top -= islem * 0.003
            neg = sum(1 for _, r in parca if r < 0) / len(parca)
            print(f"   {coin:6} {dad:8} {hep / yil * 100:>9.1f}% {top / yil * 100:>9.1f}% {neg * 100:>21.0f}%")
    print("   Riskler: borsa riski (paran tek borsada), short bacağında ani yükselişte teminat/likidasyon,")
    print("   fonlama negatife dönebilir. Kaldıraçsız (1x) ve yeterli teminatla düşünülmeli.")


# ================================================================ 4. bot portföyü

def test_bot_portfoy(fiyat):
    gunler = sorted(fiyat["BTC"])
    poz = {}
    for k in ("BTC", "ETH", "SOL"):
        dk = [d for d in gunler if d in fiyat[k]]
        m = [{"c": fiyat[k][d], "h": fiyat[k][d], "l": fiyat[k][d]} for d in dk]
        p, _ = strateji.kripto_pozisyonlar(m, stop=0.15, sma_n=200)
        poz[k] = dict(zip(dk, p))
    print("\n4) BOT PORTFÖYÜ (BTC/ETH/SOL 1/3, uzun vade kuralı, %0.1 maliyet; kapanış fiyatıyla yaklaşık)")
    print(f"   {'dönem':8} {'bot portföyü':>18} {'eşit al-tut':>18}")
    for ad, bas, bit in DONEMLER:
        bas_i = next(i for i, d in enumerate(gunler) if d >= bas)

        def bot(i):
            d = gunler[i]
            return {k: 1 / 3 for k in poz if poz[k].get(d) == 1}

        def tut(i, bas_i=bas_i):
            if i != bas_i:
                return None
            var = [k for k in poz if fiyat[k].get(gunler[i])]
            return {k: 1 / len(var) for k in var}

        def tek(fn):
            son = {}

            def sar(i):
                w = fn(i)
                if w is None or w == son.get("w"):
                    return None
                son["w"] = w
                return w
            return sar
        b = portfoy_sim(gunler, fiyat, tek(bot), bas, bit, 0.001)
        t = portfoy_sim(gunler, fiyat, tut, bas, bit, 0.001)
        f = lambda x: f"{yuzde(x[0])} (düş {x[1] * 100:.0f}%)" if x else "veri yok"
        print(f"   {ad:8} {f(b):>18} {f(t):>18}")


# ================================================================ 5. forex rotasyonu

def test_forex(fx):
    gunler = sorted(set().union(*[set(v) for v in fx.values()]))
    print("\n5) FOREX ROTASYONU (90 gün en güçlü 2 long + en zayıf 2 short, 30 günde bir, %0.02 maliyet, 1x)")
    print(f"   {'dönem':8} {'rotasyon':>18}")
    for ad, bas, bit in DONEMLER:
        bas_i = next(i for i, d in enumerate(gunler) if d >= bas)

        def rot(i, bas_i=bas_i):
            if (i - bas_i) % 21:  # ~30 takvim günü = 21 işlem günü
                return None
            puan = [(r, k) for k in FOREX if (r := gecmis_getiri(fx[k], gunler, i, 63)) is not None]
            puan.sort(reverse=True)
            if len(puan) < 6:
                return {}
            w = {k: 0.25 for _, k in puan[:2]}
            w.update({k: -0.25 for _, k in puan[-2:]})
            return w
        r = portfoy_sim(gunler, fx, rot, bas, bit, 0.0002)
        print(f"   {ad:8} {(yuzde(r[0]) + f' (düş {r[1] * 100:.0f}%)') if r else 'veri yok':>18}")


def main():
    print("Veri indiriliyor (Yahoo, günlük)...")
    fiyat = {k: coin_seri(k) for k in COINLER}
    eksik = [k for k, v in fiyat.items() if len(v) < 300]
    print(f"Coinler: {len(fiyat) - len(eksik)} tamam" + (f", eksik: {eksik}" if eksik else ""))
    for k in eksik:
        COINLER.remove(k)
    test_rotasyon(fiyat)
    test_bot_portfoy(fiyat)
    seriler = {"BTC": fiyat["BTC"], "ETH": fiyat["ETH"], "SP500": seri("SP500", "^GSPC"), "BIST100": seri("BIST100", "XU100.IS")}
    test_dca(seriler)
    test_fonlama()
    fx = {k: seri(k, f"{k}=X") for k in FOREX}
    test_forex(fx)


if __name__ == "__main__":
    main()
