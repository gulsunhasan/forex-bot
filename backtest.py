"""
Forex strateji test botu (backtest) — gerçek para kullanmaz.

Strateji: Hareketli ortalama kesişimi (SMA crossover)
  - Hızlı SMA, yavaş SMA'yı yukarı keserse  -> LONG (al)
  - Hızlı SMA, yavaş SMA'yı aşağı keserse   -> SHORT (sat)
  - Her zaman piyasada (long ya da short)

Kullanım:
  .venv/bin/python backtest.py
  .venv/bin/python backtest.py --pair GBPUSD --fast 10 --slow 50 --years 5
"""
import argparse

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import yfinance as yf


from signal_bot import kripto_mu, ticker as yahoo_ticker


def veri_indir(pair: str, years: int) -> pd.DataFrame:
    ticker = yahoo_ticker(pair)
    df = yf.download(ticker, period=f"{years}y", interval="1d",
                     auto_adjust=True, progress=False)
    if df.empty:
        raise SystemExit(f"Veri bulunamadı: {ticker}")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df[["Close"]].dropna()


def backtest(df: pd.DataFrame, fast: int, slow: int, maliyet_pip: float) -> pd.DataFrame:
    df = df.copy()
    df["sma_fast"] = df["Close"].rolling(fast).mean()
    df["sma_slow"] = df["Close"].rolling(slow).mean()
    df = df.dropna()

    # Sinyal: +1 long, -1 short. Bugünkü sinyal YARIN uygulanır (ileriye bakma hatası yok).
    df["sinyal"] = (df["sma_fast"] > df["sma_slow"]).astype(int) * 2 - 1
    df["pozisyon"] = df["sinyal"].shift(1).fillna(0)

    df["piyasa_getiri"] = df["Close"].pct_change().fillna(0)
    df["strateji_getiri"] = df["pozisyon"] * df["piyasa_getiri"]

    # İşlem maliyeti (spread): pozisyon her değiştiğinde düş
    degisim = df["pozisyon"].diff().abs().fillna(0)
    pair = str(df.attrs.get("pair", ""))
    if kripto_mu(pair):
        # Kripto: işlem başı %0.1 komisyon+spread varsayımı
        df["strateji_getiri"] -= degisim / 2 * 0.001
    else:
        pip = 0.01 if "JPY" in pair else 0.0001
        df["strateji_getiri"] -= degisim / 2 * (maliyet_pip * pip) / df["Close"]

    df["equity"] = (1 + df["strateji_getiri"]).cumprod()
    df["al_tut"] = (1 + df["piyasa_getiri"]).cumprod()
    df["islem"] = degisim > 0
    return df


def rapor(df: pd.DataFrame, pair: str, fast: int, slow: int) -> None:
    gun = len(df)
    toplam = df["equity"].iloc[-1] - 1
    yillik = (1 + toplam) ** (252 / gun) - 1
    gunluk = df["strateji_getiri"]
    sharpe = (gunluk.mean() / gunluk.std()) * (252 ** 0.5) if gunluk.std() else 0
    tepe = df["equity"].cummax()
    max_dd = (df["equity"] / tepe - 1).min()
    islem_sayisi = int(df["islem"].sum())

    print(f"\n=== {pair} | SMA {fast}/{slow} | {df.index[0].date()} → {df.index[-1].date()} ===")
    print(f"Toplam getiri       : {toplam:+.2%}")
    print(f"Yıllık getiri       : {yillik:+.2%}")
    print(f"Sharpe oranı        : {sharpe:.2f}")
    print(f"Maksimum düşüş (DD) : {max_dd:.2%}")
    print(f"İşlem sayısı        : {islem_sayisi}")
    print(f"Al-tut getirisi     : {df['al_tut'].iloc[-1] - 1:+.2%}")

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 7), sharex=True,
                                   gridspec_kw={"height_ratios": [2, 1]})
    ax1.plot(df.index, df["Close"], lw=1, label="Fiyat", color="#444")
    ax1.plot(df.index, df["sma_fast"], lw=1, label=f"SMA {fast}")
    ax1.plot(df.index, df["sma_slow"], lw=1, label=f"SMA {slow}")
    ax1.set_title(f"{pair} — SMA {fast}/{slow} kesişim stratejisi")
    ax1.legend()
    ax2.plot(df.index, df["equity"], label="Strateji", color="#1f77b4")
    ax2.plot(df.index, df["al_tut"], label="Al-tut", color="#999", ls="--")
    ax2.set_ylabel("Sermaye (başlangıç = 1)")
    ax2.legend()
    plt.tight_layout()
    dosya = f"sonuc_{pair}_{fast}_{slow}.png"
    plt.savefig(dosya, dpi=110)
    print(f"Grafik kaydedildi   : {dosya}")


def main():
    p = argparse.ArgumentParser(description="Forex SMA kesişim backtest")
    p.add_argument("--pair", default="EURUSD")
    p.add_argument("--fast", type=int, default=20)
    p.add_argument("--slow", type=int, default=50)
    p.add_argument("--years", type=int, default=5)
    p.add_argument("--spread", type=float, default=1.0, help="İşlem başı maliyet (pip)")
    a = p.parse_args()

    df = veri_indir(a.pair, a.years)
    df.attrs["pair"] = a.pair.upper()
    sonuc = backtest(df, a.fast, a.slow, a.spread)
    rapor(sonuc, a.pair.upper(), a.fast, a.slow)


if __name__ == "__main__":
    main()
