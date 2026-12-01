"""
Uzman analizinin trend eğilimi (SMA200 tarafı + SMA50 eğimi + HH/HL yapısı, puan ≥2 → long,
≤−2 → short) geçmiş testi. Günlük mum, maliyet dahil, kaldıraçsız, iki yarıya bölünmüş.
Botun saf Python Yahoo fonksiyonunu kullanır (yfinance gerekmez).

  .venv/bin/python uzman_test.py
"""
import signal_bot
import uzman
from kaldirac_test import simule

SEMBOLLER = {"EURUSD=X": 0.00008, "GBPUSD=X": 0.0001, "USDJPY=X": 0.0001, "AUDUSD=X": 0.0001,
             "USDCAD=X": 0.0001, "BTC-USD": 0.001, "ETH-USD": 0.001, "SOL-USD": 0.001, "XRP-USD": 0.001}

print(f"{'Sembol':10} {'Tüm':>8} {'1.yarı':>8} {'2.yarı':>8} {'MaksDD':>7} {'İşlem':>6} {'İsabet':>6}")
pozitif = 0
for s, maliyet in SEMBOLLER.items():
    m = signal_bot.kapanmis(signal_bot.yahoo(s, "1d", "10y"), "1d")
    poz = uzman.egilim_serisi(m)
    yari = (220 + len(m)) // 2
    t = simule(m, poz, 1, 220, len(m), komisyon=maliyet, fonlama_mum=0)
    y1 = simule(m, poz, 1, 220, yari, komisyon=maliyet, fonlama_mum=0)
    y2 = simule(m, poz, 1, yari, len(m), komisyon=maliyet, fonlama_mum=0)
    pozitif += (y1["toplam"] > 0) + (y2["toplam"] > 0)
    print(f"{s:10} {t['toplam']:>+8.0%} {y1['toplam']:>+8.0%} {y2['toplam']:>+8.0%} {t['dd']:>7.0%} {t['islem']:>6} {t['isabet']:>6.0%}")
print(f"\nPozitif yarı: {pozitif}/{2 * len(SEMBOLLER)}")
