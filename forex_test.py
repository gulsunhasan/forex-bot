"""
Forex sinyal varyantlarını karşılaştırır (saatlik mumlar, son ~2 yıl).
strateji.py'deki kuralların aynısını kullanır. Gerçek para kullanmaz.

  .venv/bin/python forex_test.py
  .venv/bin/python forex_test.py --pairs EURUSD,GBPUSD --spread 1.5
"""
import argparse
import math

import yfinance as yf

import strateji

BAR_YIL = {"1h": 24 * 260, "4h": 6 * 260, "1d": 260}  # yılda yaklaşık mum sayısı
INTERVAL = "1h"


def mumlar_al(pair: str) -> list[dict]:
    if INTERVAL == "1d":
        df = yf.download(f"{pair}=X", period="10y", interval="1d", auto_adjust=True, progress=False)
    else:
        df = yf.download(f"{pair}=X", period="730d", interval="1h", auto_adjust=True, progress=False)
    if hasattr(df.columns, "levels"):
        df.columns = df.columns.get_level_values(0)
    df = df.dropna()
    if INTERVAL == "4h":
        df = df.resample("4h").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
    return [{"t": t, "o": r.Open, "h": r.High, "l": r.Low, "c": r.Close}
            for t, r in zip(df.index, df.itertuples())]


def olc(mumlar, poz, pair, spread_pip, bas, son):
    pip = 0.01 if "JPY" in pair else 0.0001
    c = [m["c"] for m in mumlar]
    net = []
    for i in range(max(bas, 1), son):
        onceki, simdi = poz[i - 2] if i >= 2 else 0, poz[i - 1]  # sinyal bir mum sonra uygulanır
        r = simdi * (c[i] / c[i - 1] - 1)
        r -= abs(simdi - onceki) / 2 * spread_pip * pip / c[i]
        net.append(r)
    eq, tepe, dd = 1.0, 1.0, 0.0
    for r in net:
        eq *= 1 + r
        tepe = max(tepe, eq)
        dd = min(dd, eq / tepe - 1)
    ort = sum(net) / len(net)
    sd = math.sqrt(sum((x - ort) ** 2 for x in net) / len(net)) or 1e-12
    islem = sum(1 for i in range(max(bas, 1), son) if poz[i] != poz[i - 1] and poz[i] != 0)
    piyasada = sum(1 for i in range(bas, son) if poz[i] != 0) / (son - bas)
    return {"toplam": eq - 1, "sharpe": ort / sd * math.sqrt(BAR_YIL[INTERVAL]), "dd": dd,
            "islem": islem, "piyasada": piyasada}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pairs", default="EURUSD,GBPUSD,USDJPY,AUDUSD,USDCAD")
    p.add_argument("--spread", type=float, default=1.0, help="tam gidiş-dönüş maliyeti (pip)")
    p.add_argument("--interval", choices=BAR_YIL, default="1h")
    a = p.parse_args()
    global INTERVAL
    INTERVAL = a.interval

    ozet = {ad: [] for ad in strateji.FOREX_VARYANTLAR}
    for pair in a.pairs.split(","):
        m = mumlar_al(pair)
        yari = len(m) // 2
        print(f"\n=== {pair} | {m[200]['t']:%Y-%m-%d} → {m[-1]['t']:%Y-%m-%d} | {len(m)} mum ({INTERVAL}) ===")
        print(f"{'Varyant':18} {'Toplam':>8} {'Sharpe':>7} {'MaksDD':>7} {'İşlem':>6} {'Piyasada':>9}"
              f" | {'1.yarı Sh':>9} {'2.yarı Sh':>9}")
        for ad, ayar in strateji.FOREX_VARYANTLAR.items():
            poz, _ = strateji.forex_pozisyonlar(m, **ayar)
            t = olc(m, poz, pair, a.spread, 200, len(m))
            y1 = olc(m, poz, pair, a.spread, 200, yari)
            y2 = olc(m, poz, pair, a.spread, yari, len(m))
            ozet[ad].append((t["sharpe"], y1["sharpe"], y2["sharpe"], t["dd"]))
            print(f"{ad:18} {t['toplam']:>+8.1%} {t['sharpe']:>7.2f} {t['dd']:>7.1%} {t['islem']:>6}"
                  f" {t['piyasada']:>9.0%} | {y1['sharpe']:>9.2f} {y2['sharpe']:>9.2f}")

    print("\n=== ÖZET (tüm pariteler) ===")
    print(f"{'Varyant':18} {'Ort.Sharpe':>10} {'Pozitif dönem':>14} {'Ort.MaksDD':>11}")
    for ad, rows in ozet.items():
        ort = sum(r[0] for r in rows) / len(rows)
        poz_donem = sum((r[1] > 0) + (r[2] > 0) for r in rows)
        dd = sum(r[3] for r in rows) / len(rows)
        print(f"{ad:18} {ort:>10.2f} {poz_donem:>8}/{2 * len(rows):<5} {dd:>11.1%}")


if __name__ == "__main__":
    main()
