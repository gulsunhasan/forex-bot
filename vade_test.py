"""
Kısa / orta / uzun vade kripto kurallarını (strateji.KRIPTO_VADELER) geçmiş veride
test eder, kaldıraçsız ve maliyet dahil (%0.1/işlem). Gerçek para kullanmaz.
Forex vadeleri için: forex_test.py --interval 1h / 4h / 1d

  .venv/bin/python vade_test.py
"""
from __future__ import annotations

import argparse

import strateji
from kaldirac_test import donemler, indir, simule


def al_tut(m, bas, son):
    eq = [x["c"] / m[bas]["c"] for x in m[bas:son]]
    tepe, dd = 0.0, 0.0
    for e in eq:
        tepe = max(tepe, e)
        dd = min(dd, e / tepe - 1)
    return eq[-1] - 1, dd


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--coins", default="BTC,ETH,SOL")
    p.add_argument("--semboller", default="", help="Yahoo sembolleri, ör. XU100.IS,^GSPC (verilirse --coins yerine)")
    a = p.parse_args()
    semboller = ([x.strip() for x in a.semboller.split(",") if x.strip()]
                 or [f"{x.strip().upper()}-USD" for x in a.coins.split(",")])
    for coin in semboller:
        gunluk = indir(coin, "10y", "1d")
        dort = indir(coin, "730d", "1h", resample="4h")
        for vade, ayar in strateji.KRIPTO_VADELER.items():
            m = dort if ayar["interval"] == "4h" else gunluk
            poz, _ = strateji.kripto_pozisyonlar(m, stop=ayar["stop"], sma_n=ayar["sma_n"])
            if ayar["interval"] == "4h":
                yari = (200 + len(m)) // 2
                dilimler = [("tüm", 200, len(m)), ("1. yarı", 200, yari), ("2. yarı", yari, len(m))]
            else:
                dilimler = [("tüm", 200, len(m))] + donemler(m, [
                    ("2019–21", "2019-01-01", "2022-01-01"), ("2022–23", "2022-01-01", "2024-01-01"),
                    ("2024–26", "2024-01-01", "2027-01-01")])
            print(f"\n=== {coin} {strateji.VADE_AD[vade]} ({ayar}) ===")
            print(f"{'Dönem':10} {'Toplam':>9} {'MaksDüşüş':>10} {'İşlem':>6} {'İsabet':>7} | {'Al-tut':>8} {'AT düşüş':>9}")
            for ad, b, s in dilimler:
                r = simule(m, poz, 1, b, s, komisyon=0.001, fonlama_mum=0.0)
                at, atdd = al_tut(m, b, s)
                print(f"{ad:10} {r['toplam']:>+9.0%} {r['dd']:>10.0%} {r['islem']:>6} {r['isabet']:>7.0%}"
                      f" | {at:>+8.0%} {atdd:>9.0%}")


if __name__ == "__main__":
    main()
