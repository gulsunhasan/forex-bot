"""
Kaldıraç testi: botun canlı kurallarını (strateji.py) 1x, 2x, 3x... kaldıraçla
geçmiş veride çalıştırır. Gerçek para kullanmaz. Geliştirme ortamında çalışır.

Model (sade ama dürüst):
  - Her işlemde hesabın tamamı teminat, pozisyon büyüklüğü = hesap × kaldıraç.
  - Sinyal mum kapanışında, giriş/çıkış o kapanış fiyatından.
  - Likidasyon: mum içinde en kötü fiyat, girişe göre 1/kaldıraç kadar (eksi
    %0.5 bakım teminatı) ters giderse pozisyon kapanır, teminat gider.
  - Kripto maliyet: spot %0.1/işlem; kaldıraçlıda %0.05/işlem + fonlama
    (günde %0.03 × büyüklük; perpetual vadeli ortalamasına yakın).
  - Forex maliyet: spread (pip) × büyüklük. Swap/gecelik faiz dahil DEĞİL.

  .venv/bin/python kaldirac_test.py                 # kripto + forex
  .venv/bin/python kaldirac_test.py --sadece kripto
"""
from __future__ import annotations

import argparse

import pandas as pd
import yfinance as yf

import strateji

BAKIM = 0.005


def indir(sembol: str, period: str, interval: str, resample: str | None = None) -> list[dict]:
    df = yf.download(sembol, period=period, interval=interval, auto_adjust=True, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna()
    if resample:
        df = df.resample(resample).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
    return [{"t": t, "o": r.Open, "h": r.High, "l": r.Low, "c": r.Close} for t, r in zip(df.index, df.itertuples())]


def simule(m: list[dict], poz: list[int], kaldirac_girdi, bas: int, son: int,
           komisyon: float, fonlama_mum: float, spread: float = 0.0) -> dict:
    """bas..son aralığında hesap eğrisini hesaplar. spread: fiyat oranı olarak gidiş-dönüş.
    kaldirac_girdi: sabit sayı ya da her mum için liste (girişteki değer işlem boyunca sabit)."""
    seri = kaldirac_girdi if isinstance(kaldirac_girdi, list) else None
    kaldirac = 1.0 if seri else kaldirac_girdi
    ort_k = []
    hesap, tepe, dd = 1.0, 1.0, 0.0
    p, giris, teminat = 0, 0.0, 0.0
    islem = kazanan = likidasyon = 0
    for i in range(bas, son):
        c, h, l = m[i]["c"], m[i]["h"], m[i]["l"]
        if p != 0:
            # likidasyon kontrolü (mum içi en kötü fiyat)
            kotu = l if p == 1 else h
            if p * (kotu / giris - 1) * kaldirac <= -(1 - BAKIM * kaldirac):
                hesap -= teminat
                likidasyon += 1
                islem += 1
                p = 0
            else:
                hesap -= teminat * kaldirac * fonlama_mum
        anlik = hesap + (teminat * kaldirac * p * (c / giris - 1) if p else 0)
        tepe = max(tepe, anlik)
        dd = min(dd, anlik / tepe - 1) if tepe > 0 else -1
        if hesap <= 0.001 or anlik <= 0:  # aşırı kaldıraçta masraflar teminatı aşabilir: hesap sıfırdır
            hesap, anlik = 0.0, 0.0
            dd = -1.0
            break
        hedef = poz[i]
        if hedef != p:
            if p != 0:  # çık
                kar = teminat * kaldirac * p * (c / giris - 1)
                hesap += kar - teminat * kaldirac * (komisyon + spread / 2)
                islem += 1
                kazanan += kar > 0
                p = 0
            if hedef != 0:  # gir
                if seri:
                    kaldirac = seri[i]
                    ort_k.append(kaldirac)
                teminat = hesap
                hesap -= teminat * kaldirac * (komisyon + spread / 2)
                p, giris = hedef, c
    if p != 0 and hesap > 0:  # dönem sonu: açık pozisyonu kapat
        hesap += teminat * kaldirac * p * (m[son - 1]["c"] / giris - 1)
    hesap = max(hesap, 0.0)
    return {"toplam": hesap - 1, "dd": dd, "islem": islem, "likidasyon": likidasyon,
            "isabet": kazanan / max(islem - likidasyon, 1),
            "ort_k": sum(ort_k) / len(ort_k) if ort_k else kaldirac}


def tablo(baslik: str, m, poz, kaldiraclar, bas, son, oto=None, **maliyet_fn):
    print(f"\n=== {baslik} | {m[bas]['t']:%Y-%m-%d} → {m[son - 1]['t']:%Y-%m-%d} ===")
    print(f"{'Kaldıraç':>8} {'Toplam':>9} {'MaksDüşüş':>10} {'İşlem':>6} {'İsabet':>7} {'Likidasyon':>11}")
    satirlar = [(f"{k:>7g}x", k, maliyet_fn["fn"](k)) for k in kaldiraclar]
    if oto:
        satirlar.append(("    oto", oto, maliyet_fn["fn"](2)))  # kaldıraçlı maliyet (fonlama) uygulanır
    for ad, k, mal in satirlar:
        r = simule(m, poz, k, bas, son, **mal)
        ek = f"  (ort. {r['ort_k']:.1f}x)" if isinstance(k, list) else ""
        print(f"{ad:>8} {r['toplam']:>+9.0%} {r['dd']:>10.0%} {r['islem']:>6} {r['isabet']:>7.0%} {r['likidasyon']:>11}{ek}")


def donemler(m, sinirlar):
    """[(ad, bas_idx, son_idx)]; ısınma için en az 200 mum önceden."""
    out = []
    zaman = pd.DatetimeIndex([x["t"] for x in m])
    for ad, b, s in sinirlar:
        bi = max(int(zaman.searchsorted(pd.Timestamp(b, tz=zaman.tz))), 200)
        si = int(zaman.searchsorted(pd.Timestamp(s, tz=zaman.tz)))
        if si - bi > 50:
            out.append((ad, bi, si))
    return out


def kripto(coins: list[str], endeks: bool = False):
    print(f"\n################ {'ENDEKS' if endeks else 'KRİPTO'} — trend + %15 stop (canlı kural), günlük ################")
    kaldiraclar = [1, 2, 3, 5]

    def maliyet(k):
        if k == 1:
            return {"komisyon": 0.001, "fonlama_mum": 0.0}
        # endeks: CFD/vadeli finansman ~yıllık %7; kripto: perpetual fonlama ~yıllık %11
        return {"komisyon": 0.0005, "fonlama_mum": 0.0002 if endeks else 0.0003}

    for coin in coins:
        m = indir(coin if endeks else f"{coin}-USD", "10y", "1d")
        poz, _ = strateji.kripto_pozisyonlar(m)
        oto = (strateji.oto_kaldirac_serisi(m, 252, **strateji.OTO_KALDIRAC["endeks"]) if endeks
               else strateji.oto_kaldirac_serisi(m, 365, **strateji.OTO_KALDIRAC["kripto"]))
        tablo(f"{coin} tüm dönem", m, poz, kaldiraclar, 200, len(m), oto=oto, fn=maliyet)
        for ad, b, s in donemler(m, [("2019–21", "2019-01-01", "2022-01-01"),
                                     ("2022–23", "2022-01-01", "2024-01-01"),
                                     ("2024–26", "2024-01-01", "2027-01-01")]):
            tablo(f"{coin} {ad}", m, poz, kaldiraclar, b, s, oto=oto, fn=maliyet)


def forex(pairs: list[str], spread_pip: float):
    print("\n################ FOREX — D_adx_trend_macd (canlı kural), 4 saatlik ################")
    print("(Swap/gecelik faiz dahil değil; gerçek sonuç bundan kötü olabilir.)")
    kaldiraclar = [1, 5, 10, 30]
    for pair in pairs:
        m = indir(f"{pair}=X", "730d", "1h", resample="4h")
        poz, _ = strateji.forex_pozisyonlar(m, **strateji.FOREX_VARYANTLAR["D_adx_trend_macd"])
        pip = 0.01 if "JPY" in pair else 0.0001
        spread = spread_pip * pip / m[-1]["c"]

        def maliyet(k, spread=spread):
            return {"komisyon": 0.0, "fonlama_mum": 0.0, "spread": spread}

        oto = strateji.oto_kaldirac_serisi(m, 6 * 260, **strateji.OTO_KALDIRAC["forex"])
        yari = (200 + len(m)) // 2
        tablo(f"{pair} tüm dönem", m, poz, kaldiraclar, 200, len(m), oto=oto, fn=maliyet)
        tablo(f"{pair} 1. yarı", m, poz, kaldiraclar, 200, yari, oto=oto, fn=maliyet)
        tablo(f"{pair} 2. yarı", m, poz, kaldiraclar, yari, len(m), oto=oto, fn=maliyet)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--coins", default="BTC,ETH,SOL")
    p.add_argument("--pairs", default="EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD")
    p.add_argument("--spread", type=float, default=1.0, help="forex gidiş-dönüş maliyeti (pip)")
    p.add_argument("--endeksler", default="XU100.IS,^GDAXI,^GSPC,^NDX,GC=F")
    p.add_argument("--sadece", choices=["kripto", "forex", "endeks"])
    a = p.parse_args()
    if a.sadece in (None, "kripto"):
        kripto([x.strip().upper() for x in a.coins.split(",")])
    if a.sadece in (None, "endeks"):
        kripto([x.strip() for x in a.endeksler.split(",")], endeks=True)
    if a.sadece in (None, "forex"):
        forex([x.strip().upper() for x in a.pairs.split(",")], a.spread)


if __name__ == "__main__":
    main()
