"""
Kripto için yeni kural adayları — long + SHORT, yüksek kaldıraç dahil. Gerçek para kullanmaz.
Parametreler test ÖNCESİ seçildi (parametre avcılığı yok). Maliyet: %0.05/işlem (vadeli) +
fonlama günde %0.03 × büyüklük, her iki yönde. Likidasyon mum içi en kötü fiyatla (kaldirac_test.simule).

Adaylar:
  A_trend_short : mevcut uzun vade kuralının aynası. Fiyat SMA200 ALTINDA → short; dipten %15
                  yükselirse veya SMA200 üstüne çıkarsa kapat. (+ mevcut long kuralı)
  B_donchian    : 20 günlük kırılım. SMA200 üstünde 20g zirve kırılırsa long, altında 20g dip
                  kırılırsa short; 10 günlük ters kırılımda çık.
  C_donchian_4s : B'nin 4 saatlik mumlarla hali (son ~2 yıl).

  .venv/bin/python yeni_kural_test.py
"""
from __future__ import annotations

import gostergeler as g
import strateji
from kaldirac_test import simule
import signal_bot


def indir(sembol, period, interval, resample=None):
    """yfinance yerine botun saf Python Yahoo fonksiyonu (yfinance çalışmadığında da çalışır)."""
    m = signal_bot.yahoo(sembol, interval, period)
    if resample == "4h":
        m = signal_bot.dort_saatlik(m)
    return signal_bot.kapanmis(m, "4h" if resample == "4h" else interval)

KALDIRACLAR = [1, 3, 5, 10, 20, 50]
DONEMLER = [("2019–21", "2019-01-01", "2022-01-01"), ("2022–23", "2022-01-01", "2024-01-01"),
            ("2024–26", "2024-01-01", "2027-01-01")]


def trend_long_short(m, stop=0.15):
    long_poz, _ = strateji.kripto_pozisyonlar(m, stop=stop)
    c = [x["c"] for x in m]
    s200 = g.sma(c, 200)
    poz = [0] * len(c)
    short, dip, bekle, bekle_dip = False, 0.0, False, 0.0
    for i, f in enumerate(c):
        alt = s200[i] is not None and f < s200[i]
        if not alt:
            short, bekle = False, False
        elif short:
            dip = min(dip, f)
            if f > dip * (1 + stop):
                short, bekle, bekle_dip = False, True, dip
        elif bekle:
            if f < bekle_dip:
                short, bekle, dip = True, False, f
        else:
            short, dip = True, f
        poz[i] = long_poz[i] if long_poz[i] else (-1 if short else 0)
    return poz


def donchian(m, giris=20, cikis=10):
    c = [x["c"] for x in m]
    h = [x["h"] for x in m]
    l = [x["l"] for x in m]
    s200 = g.sma(c, 200)
    poz = [0] * len(c)
    p = 0
    for i in range(max(giris, 200), len(c)):
        ust, alt = max(h[i - giris:i]), min(l[i - giris:i])
        cu, ca = max(h[i - cikis:i]), min(l[i - cikis:i])
        if p == 1 and c[i] < ca:
            p = 0
        elif p == -1 and c[i] > cu:
            p = 0
        if p == 0:
            if c[i] > ust and c[i] > s200[i]:
                p = 1
            elif c[i] < alt and c[i] < s200[i]:
                p = -1
        poz[i] = p
    return poz


def donem_idx(m, b, s):
    import pandas as pd
    z = pd.DatetimeIndex([x["t"] for x in m])
    bi = max(int(z.searchsorted(pd.Timestamp(b, tz=z.tz))), 200)
    si = int(z.searchsorted(pd.Timestamp(s, tz=z.tz)))
    return bi, si


def rapor(ad, m, poz, dilimler, fonlama_mum):
    print(f"\n--- {ad} ---")
    print(f"{'Dönem':10}" + "".join(f"{f'{k}x':>12}" for k in KALDIRACLAR) + "   işlem isabet")
    for dad, b, s in dilimler:
        if s - b < 60:
            continue
        hucre = []
        for k in KALDIRACLAR:
            r = simule(m, poz, k, b, s, komisyon=0.0005, fonlama_mum=fonlama_mum)
            hucre.append(("💀" if r["likidasyon"] else "") + f"{r['toplam']:+.0%}")
        r1 = simule(m, poz, 1, b, s, komisyon=0.0005, fonlama_mum=fonlama_mum)
        print(f"{dad:10}" + "".join(f"{x:>12}" for x in hucre) + f"   {r1['islem']:>5} {r1['isabet']:>5.0%}")


def main():
    for coin in ["BTC", "ETH", "SOL", "XRP", "BNB", "DOGE", "ADA", "AVAX", "LINK"]:
        print(f"\n================= {coin} =================")
        gun = indir(f"{coin}-USD", "10y", "1d")
        dilimler = [("tüm", 200, len(gun))] + [(a,) + donem_idx(gun, b, s) for a, b, s in DONEMLER]
        rapor("Mevcut: sadece long (karşılaştırma)", gun, strateji.kripto_pozisyonlar(gun)[0], dilimler, 0.0003)
        rapor("A_trend_short (long + short)", gun, trend_long_short(gun), dilimler, 0.0003)
        rapor("B_donchian 20/10 (long + short)", gun, donchian(gun), dilimler, 0.0003)
        dort = indir(f"{coin}-USD", "730d", "1h", resample="4h")
        yari = (200 + len(dort)) // 2
        rapor("C_donchian_4s", dort, donchian(dort), [("tüm", 200, len(dort)), ("1. yarı", 200, yari),
                                                     ("2. yarı", yari, len(dort))], 0.0001)


if __name__ == "__main__":
    main()
