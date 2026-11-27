"""
Strateji kuralları — saf Python. Hem sinyal botu hem backtest bu dosyayı kullanır,
böylece test edilen kural ile canlı çalışan kural her zaman aynıdır.

Girdi: mum listesi [{"t": datetime, "o","h","l","c": float}, ...] (eskiden yeniye)
Çıktı: her mum için pozisyon (+1 long, -1 short, 0 nakit) ve son mumun detayı.
"""
from __future__ import annotations

import gostergeler as g

# ---------------------------------------------------------------- forex

FOREX_VARYANTLAR = {
    # ad: (ADX filtresi, SMA200 trend filtresi, MACD onayı, ATR stop çarpanı)
    "A_temel":        dict(adx_min=0,  trend=False, macd=False, stop_atr=0),
    "B_adx":          dict(adx_min=20, trend=False, macd=False, stop_atr=0),
    "C_adx_trend":    dict(adx_min=20, trend=True,  macd=False, stop_atr=0),
    "D_adx_trend_macd": dict(adx_min=20, trend=True, macd=True, stop_atr=0),
    "E_trend_stop":   dict(adx_min=0,  trend=True,  macd=False, stop_atr=2.0),
    "F_hepsi_stop":   dict(adx_min=20, trend=True,  macd=True,  stop_atr=2.0),
}


def forex_pozisyonlar(mumlar: list[dict], fast=20, slow=50, adx_min=20, trend=True,
                      macd=False, stop_atr=0.0) -> tuple[list[int], dict]:
    """
    Giriş: SMA fast/slow kesişimi (yön), aşağıdaki filtreler onaylarsa.
      - adx_min > 0 : ADX(14) bu değerin üstünde olmalı (trend var)
      - trend       : long için fiyat SMA200 üstünde, short için altında
      - macd        : MACD histogramı aynı yönde
    Çıkış: SMA ters keserse, trend filtresi bozulursa veya ATR stop'u çalışırsa.
    Filtreler onaylamazsa nakitte beklenir (bir sonraki kesişime kadar değil,
    filtreler onay verdiği anda yön SMA ile aynıysa girilir).
    """
    c = [m["c"] for m in mumlar]
    h = [m["h"] for m in mumlar]
    l = [m["l"] for m in mumlar]
    sf, ss, s200 = g.sma(c, fast), g.sma(c, slow), g.sma(c, 200)
    ax = g.adx(h, l, c)
    _, _, hist = g.macd(c)
    at = g.atr(h, l, c)
    rs = g.rsi(c)

    poz = [0] * len(c)
    p, stop = 0, None
    detay: dict = {}
    for i in range(len(c)):
        if sf[i] is None or ss[i] is None:
            continue
        yon = 1 if sf[i] > ss[i] else -1
        onay = {
            "adx": adx_min == 0 or (ax[i] is not None and ax[i] >= adx_min),
            "trend": (not trend) or (s200[i] is not None and (c[i] - s200[i]) * yon > 0),
            "macd": (not macd) or (hist[i] is not None and hist[i] * yon > 0),
        }
        neden = ""
        # --- çıkış kontrolleri
        if p != 0:
            if yon != p:
                p, stop, neden = 0, None, "SMA ters kesti"
            elif trend and not onay["trend"]:
                p, stop, neden = 0, None, "fiyat SMA200'ün ters tarafına geçti"
            elif stop is not None and (c[i] - stop) * p < 0:
                p, stop, neden = 0, None, "ATR stop çalıştı"
            elif stop is not None and at[i] is not None:  # iz süren stop
                yeni = c[i] - p * stop_atr * at[i]
                stop = max(stop, yeni) if p == 1 else min(stop, yeni)
        # --- giriş
        if p == 0 and all(onay.values()) and not neden:
            p = yon
            stop = (c[i] - p * stop_atr * at[i]) if stop_atr and at[i] else None
            neden = "tüm filtreler onayladı"
        poz[i] = p
        if i == len(c) - 1:
            puan = sum([
                ax[i] is not None and ax[i] >= 25,
                s200[i] is not None and (c[i] - s200[i]) * yon > 0,
                hist[i] is not None and hist[i] * yon > 0,
                rs[i] is not None and (40 < rs[i] < 70 if yon == 1 else 30 < rs[i] < 60),
            ])
            detay = {
                "neden": neden, "sma_yon": yon, "adx": ax[i], "rsi": rs[i],
                "macd_hist": hist[i], "sma200": s200[i], "atr": at[i],
                "stop": stop, "puan": puan,
            }
    return poz, detay


# ---------------------------------------------------------------- kripto

def kripto_pozisyonlar(mumlar: list[dict], stop: float = 0.15, sma_n: int = 200) -> tuple[list[int], dict]:
    """
    Sadece long (varsayılan: günlük mum, SMA200, %15 stop = uzun vade ana sinyal):
      - Fiyat SMA(sma_n) üstündeyse AL
      - Zirveden %stop düşerse ÇIK; eski zirve aşılana kadar bekle
      - Fiyat SMA(sma_n) altına inerse ÇIK
    """
    c = [m["c"] for m in mumlar]
    h = [m["h"] for m in mumlar]
    l = [m["l"] for m in mumlar]
    s200 = g.sma(c, sma_n)
    poz = [0] * len(c)
    icinde, bekle, zirve, bekle_zirve = False, False, 0.0, 0.0
    neden = ""
    for i, f in enumerate(c):
        trend = s200[i] is not None and f > s200[i]
        neden = ""
        if not trend:
            if icinde:
                neden = f"fiyat SMA{sma_n} altına indi"
            icinde, bekle = False, False
        elif icinde:
            zirve = max(zirve, f)
            if f < zirve * (1 - stop):
                icinde, bekle, bekle_zirve = False, True, zirve
                neden = f"zirveden %{stop * 100:.0f} düştü (stop)"
        elif bekle:
            if f > bekle_zirve:
                icinde, bekle, zirve = True, False, f
                neden = "eski zirve aşıldı, trend devam ediyor"
        else:
            icinde, zirve = True, f
            neden = f"fiyat SMA{sma_n} üstüne çıktı"
        poz[i] = 1 if icinde else 0
    rs, ax = g.rsi(c), g.adx(h, l, c)
    detay = {
        "neden": neden, "sma200": s200[-1], "rsi": rs[-1], "adx": ax[-1],
        "zirve": zirve if icinde else None,
        "stop": zirve * (1 - stop) if icinde else None,
        "bekle_zirve": bekle_zirve if bekle else None,
    }
    return poz, detay


# ---------------------------------------------------------------- vadeler
# Kısa / orta / uzun vade. Parametreler test ÖNCESİ, orantılı olarak seçildi
# (parametre avcılığı yok). Sonuçlar: vade_test.py

KRIPTO_VADELER = {
    "kisa": dict(interval="4h", sma_n=200, stop=0.07),   # SMA200 (4s) ≈ 33 gün
    "orta": dict(interval="1d", sma_n=50, stop=0.10),
    "uzun": dict(interval="1d", sma_n=200, stop=0.15),   # ana sinyal
}
FOREX_VADELER = {"kisa": "1h", "orta": "4h", "uzun": "1d"}  # hepsinde D_adx_trend_macd
VADE_AD = {"kisa": "Kısa vade", "orta": "Orta vade", "uzun": "Uzun vade"}
BAR_YIL_KRIPTO = {"1h": 24 * 365, "4h": 6 * 365, "1d": 365}
BAR_YIL_FOREX = {"1h": 24 * 260, "4h": 6 * 260, "1d": 260}
BAR_YIL_ENDEKS = {"1h": 7 * 252, "4h": 2 * 252, "1d": 252}  # seans saatleri yaklaşık


# ---------------------------------------------------------------- risk / kaldıraç
# Bu fonksiyonlar sinyali değiştirmez; yalnızca "ne kadar risk alırsan stopta ne
# kaybedersin" hesabını yapar. Test sonuçları: kaldirac_test.py

BAKIM_TEMINATI = 0.005


def likidasyon_fiyati(giris: float, kaldirac: float, yon: int = 1) -> float | None:
    """Tüm hesabın teminat olduğu basit modelde yaklaşık likidasyon fiyatı."""
    if kaldirac <= 1:
        return None
    return giris * (1 - yon * (1 / kaldirac - BAKIM_TEMINATI))


def kaldirac_tablosu(fiyat: float, stop: float, kaldiraclar=(1, 2, 3), yon: int = 1) -> list[dict]:
    """Her kaldıraç için: stop çalışırsa hesap kaybı ve likidasyon fiyatı.
    Likidasyon stop'tan önce geliyorsa 'stop_once_likide' True olur."""
    mesafe = abs(fiyat - stop) / fiyat
    out = []
    for k in kaldiraclar:
        lk = likidasyon_fiyati(fiyat, k, yon)
        once = lk is not None and (lk - stop) * yon >= 0
        out.append({"kaldirac": k, "stopta_kayip": min(mesafe * k, 1.0), "likidasyon": lk,
                    "stop_once_likide": once})
    return out


def risk_pozisyonu(fiyat: float, stop: float, risk: float = 0.01) -> float:
    """Stop çalışınca hesabın en fazla `risk` kadarını kaybetmek için
    pozisyon büyüklüğü / sermaye oranı (1'in üstü = o kadar kaldıraç gerekir)."""
    mesafe = abs(fiyat - stop) / fiyat
    return risk / mesafe if mesafe > 0 else 0.0


# Oynaklığa göre kaldıraç: piyasa sakinken biraz artırır, hareketliyken azaltır.
# Hedef ve tavan test ÖNCESİ seçildi; sonuç: kaldirac_test.py ("oto" satırı).
OTO_KALDIRAC = {
    "kripto": dict(hedef=0.50, tavan=2.0),   # yıllık %50 oynaklık hedefi, en fazla 2x
    "forex": dict(hedef=0.10, tavan=10.0),   # yıllık %10 oynaklık hedefi, en fazla 10x
    "endeks": dict(hedef=0.15, tavan=2.0),   # borsa endeksi / altın: yıllık %15, en fazla 2x
}


def oynaklik(kapanislar: list[float], bar_yil: int, n: int = 30) -> float | None:
    """Son n mumun yıllık oynaklığı (kapanıştan kapanışa)."""
    if len(kapanislar) < n + 1:
        return None
    r = [kapanislar[i] / kapanislar[i - 1] - 1 for i in range(len(kapanislar) - n, len(kapanislar))]
    ort = sum(r) / n
    sd = (sum((x - ort) ** 2 for x in r) / (n - 1)) ** 0.5
    return sd * bar_yil ** 0.5


def oto_kaldirac(kapanislar: list[float], bar_yil: int, hedef: float, tavan: float) -> float:
    """Hedef oynaklık / gerçekleşen oynaklık, 0.1x ile tavan arasında, 0.1'e yuvarlı."""
    v = oynaklik(kapanislar, bar_yil)
    if not v:
        return 1.0
    return round(max(0.1, min(tavan, hedef / v)), 1)


def oto_kaldirac_serisi(mumlar: list[dict], bar_yil: int, hedef: float, tavan: float) -> list[float]:
    """Her mum için o ana kadarki veriyle hesaplanan kaldıraç (backtest için, ileriye bakmaz)."""
    c = [m["c"] for m in mumlar]
    return [oto_kaldirac(c[max(0, i - 40):i + 1], bar_yil, hedef, tavan) for i in range(len(c))]
