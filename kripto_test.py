"""
Kripto için strateji karşılaştırması (backtest). Gerçek para kullanmaz.

Stratejiler (hepsi sinyali ertesi gün uygular, işlem başı %0.1 maliyet):
  1. SMA 20/50 long+short   : mevcut bot (karşılaştırma için)
  2. SMA 20/50 sadece long  : yükselişte al, düşüşte nakde geç (short yok)
  3. Trend filtresi SMA 200 : fiyat 200 günlük ortalamanın üstündeyse al, altındaysa nakit
  4. Trend + %15 iz süren stop: 3 numara + zirveden %15 düşerse çık, trend tazelenene kadar bekle
  5. Al-tut

Kullanım:
  .venv/bin/python kripto_test.py
  .venv/bin/python kripto_test.py --coins BTC,ETH,SOL --years 8
"""
import argparse

import numpy as np
import pandas as pd
import yfinance as yf

MALIYET = 0.001  # işlem başı (giriş veya çıkış) %0.1


def veri(coin: str, years: int) -> pd.Series:
    df = yf.download(f"{coin}-USD", period=f"{years}y", interval="1d",
                     auto_adjust=True, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df["Close"].dropna()


def poz_sma_ls(c):
    return np.where(c.rolling(20).mean() > c.rolling(50).mean(), 1.0, -1.0)


def poz_sma_long(c):
    return np.where(c.rolling(20).mean() > c.rolling(50).mean(), 1.0, 0.0)


def poz_trend(c):
    return np.where(c > c.rolling(200).mean(), 1.0, 0.0)


def poz_trend_stop(c, stop=0.15):
    trend = (c > c.rolling(200).mean()).values
    fiyat = c.values
    poz = np.zeros(len(c))
    icinde, zirve, bekle = False, 0.0, False
    for i in range(len(c)):
        if not trend[i]:
            icinde, bekle = False, False          # trend bitti: çık, stop kilidini sıfırla
        elif icinde:
            zirve = max(zirve, fiyat[i])
            if fiyat[i] < zirve * (1 - stop):
                icinde, bekle = False, True       # stop çalıştı
                bekle_zirve = zirve
        elif bekle:
            if fiyat[i] > bekle_zirve:            # eski zirve aşılınca yeniden gir
                icinde, bekle, zirve = True, False, fiyat[i]
        else:
            icinde, zirve = True, fiyat[i]
        poz[i] = 1.0 if icinde else 0.0
    return poz


STRATEJILER = {
    "SMA20/50 long+short": poz_sma_ls,
    "SMA20/50 sadece long": poz_sma_long,
    "Trend SMA200": poz_trend,
    "Trend + %15 stop": poz_trend_stop,
}


def calistir(c: pd.Series, poz_fn) -> pd.Series:
    poz = pd.Series(poz_fn(c), index=c.index).shift(1).fillna(0)
    getiri = c.pct_change().fillna(0)
    net = poz * getiri - poz.diff().abs().fillna(0) * MALIYET
    return net


def metrikler(net: pd.Series) -> dict:
    eq = (1 + net).cumprod()
    gun = len(net)
    toplam = eq.iloc[-1] - 1
    yillik = (1 + toplam) ** (365 / gun) - 1 if toplam > -1 else -1
    sharpe = net.mean() / net.std() * np.sqrt(365) if net.std() else 0
    dd = (eq / eq.cummax() - 1).min()
    return {"toplam": toplam, "yillik": yillik, "sharpe": sharpe, "dd": dd}


def tablo(c: pd.Series, baslik: str) -> None:
    # Göstergeler tüm seride hesaplanır; ölçüm ilk 200 günden (SMA200 ısınması) sonra başlar.
    olc = slice(200, None)
    print(f"\n=== {baslik} | {c.index[200].date()} → {c.index[-1].date()} ===")
    print(f"{'Strateji':24} {'Toplam':>10} {'Yıllık':>8} {'Sharpe':>7} {'Maks.düşüş':>11}")
    sonuc = {ad: metrikler(calistir(c, fn).iloc[olc]) for ad, fn in STRATEJILER.items()}
    sonuc["Al-tut"] = metrikler(c.pct_change().fillna(0).iloc[olc])
    for ad, m in sonuc.items():
        print(f"{ad:24} {m['toplam']:>+10.0%} {m['yillik']:>+8.1%} {m['sharpe']:>7.2f} {m['dd']:>11.0%}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--coins", default="BTC,ETH,SOL")
    p.add_argument("--years", type=int, default=8)
    p.add_argument("--bol", action="store_true", help="Dönemlere bölerek de test et")
    a = p.parse_args()
    for coin in a.coins.split(","):
        c = veri(coin.strip().upper(), a.years)
        tablo(c, f"{coin} tüm dönem")
        if a.bol:
            # Isınma için 200 gün önceden başlat, sonuçları dönem içinden ölç
            for bas, son in [("2019-01-01", "2021-12-31"), ("2022-01-01", "2023-12-31"), ("2024-01-01", "2026-12-31")]:
                parca = c[: son]
                bas_idx = parca.index.searchsorted(pd.Timestamp(bas))
                if bas_idx < 200:
                    continue
                parca = parca.iloc[bas_idx - 200:]
                tablo(parca, f"{coin} {bas[:4]}–{son[:4]}")


if __name__ == "__main__":
    main()
