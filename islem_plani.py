"""
İşlem planı — saf Python. Kullanıcının pozisyon büyüklüğü, kaldıraç ve hedef kâr/zararından:
  giriş, kâr al (TP), zarar kes (SL), likidasyon, komisyon; grafik kontrolü (destek/direnç,
  oynaklık, kısa vade yön göstergesi) ve GEÇMİŞ İSABET: son ~40 günün her saatinden başlasaydı
  aynı TP/SL ile önce hangisine değerdi?

Bot fiyat ÖNGÖREMEZ. Yön göstergesi (1 saatlik SMA20/50) testlerde kanıtlanmış avantaj göstermedi;
geçmiş isabet oranı da geleceği garanti etmez. Bot işlem açmaz.
"""
from __future__ import annotations

import json
import urllib.parse

import gostergeler as g
import strateji

KOMISYON = 0.0005  # vadeli taker, işlem başı (giriş ve çıkış ayrı)
VARSAYILAN = {"pozisyon": 5000.0, "kaldirac": 20.0, "hedef": 100.0, "zarar": 50.0, "teminat_mi": False}


def plan_hesapla(fiyat: float, yon: int, pozisyon: float, kaldirac: float, hedef: float, zarar: float) -> dict:
    """pozisyon = toplam büyüklük (notional, $). Komisyon dahil net hedef/zarar fiyatları."""
    komisyon = pozisyon * KOMISYON * 2
    tp_hareket = (hedef + komisyon) / pozisyon
    sl_hareket = max((zarar - komisyon) / pozisyon, 0.0)
    liq_hareket = 1 / kaldirac - strateji.BAKIM_TEMINATI
    return {
        "fiyat": fiyat, "yon": yon, "pozisyon": pozisyon, "kaldirac": kaldirac, "teminat": pozisyon / kaldirac,
        "hedef": hedef, "zarar": zarar, "komisyon": komisyon,
        "tp": fiyat * (1 + yon * tp_hareket), "sl": fiyat * (1 - yon * sl_hareket),
        "liq": fiyat * (1 - yon * liq_hareket), "tp_hareket": tp_hareket, "sl_hareket": sl_hareket,
        "liq_hareket": liq_hareket, "sl_once_liq": sl_hareket < liq_hareket,
    }


def grafik_kontrol(saatlik: list[dict]) -> dict:
    c = [m["c"] for m in saatlik]
    h = [m["h"] for m in saatlik]
    l = [m["l"] for m in saatlik]
    s20, s50 = g.sma(c, 20)[-1], g.sma(c, 50)[-1]
    at = g.atr(h, l, c)[-1]
    son48 = saatlik[-48:]
    gun_once = c[-25] if len(c) > 25 else c[0]
    yon = 1 if s20 and s50 and s20 > s50 else -1
    return {"yon": yon, "rsi": g.rsi(c)[-1], "atr_yuzde": at / c[-1] if at else 0.0,
            "destek": min(m["l"] for m in son48), "direnc": max(m["h"] for m in son48),
            "degisim_24s": c[-1] / gun_once - 1, "sma20": s20, "sma50": s50}


def gecmis_isabet(saatlik: list[dict], yon: int, tp_hareket: float, sl_hareket: float, ufuk: int = 48) -> dict:
    """Her saatlik mumun kapanışında girilseydi: ufuk saat içinde TP mi SL mi önce gelirdi?
    Aynı mumda ikisi birden olursa SL sayılır (temkinli)."""
    tp = sl = hic = 0
    for i in range(len(saatlik) - 1):
        giris = saatlik[i]["c"]
        sonuc = None
        for m in saatlik[i + 1:i + 1 + ufuk]:
            iyi = (m["h"] / giris - 1) if yon == 1 else (1 - m["l"] / giris)
            kotu = (1 - m["l"] / giris) if yon == 1 else (m["h"] / giris - 1)
            if kotu >= sl_hareket:
                sonuc = "sl"
                break
            if iyi >= tp_hareket:
                sonuc = "tp"
                break
        if sonuc == "tp":
            tp += 1
        elif sonuc == "sl":
            sl += 1
        else:
            hic += 1
    n = tp + sl + hic
    return {"n": n, "tp": tp / n if n else 0, "sl": sl / n if n else 0, "hic": hic / n if n else 0, "ufuk": ufuk}


def grafik_url(saatlik: list[dict], plan: dict, baslik: str) -> str:
    """quickchart.io ile çizgi grafik (son 72 saat + TP/SL/giriş çizgileri)."""
    son = saatlik[-72:]
    etiket = [m["t"].strftime("%d %H") for m in son]
    fiyat = [round(m["c"], 10) for m in son]
    yatay = lambda deger: [round(deger, 10)] * len(son)
    tum = fiyat + [plan["tp"], plan["sl"]]
    pay = (max(tum) - min(tum)) * 0.08 or max(tum) * 0.01
    alt, ust = float(f"{min(tum) - pay:.4g}"), float(f"{max(tum) + pay:.4g}")
    cfg = {"type": "line", "data": {"labels": etiket, "datasets": [
        {"label": "Fiyat", "data": fiyat, "borderColor": "#3366cc", "fill": False, "pointRadius": 0},
        {"label": "Kâr al", "data": yatay(plan["tp"]), "borderColor": "#2e9e44", "borderDash": [6, 4], "fill": False, "pointRadius": 0},
        {"label": "Stop", "data": yatay(plan["sl"]), "borderColor": "#d63b3b", "borderDash": [6, 4], "fill": False, "pointRadius": 0},
        {"label": "Giriş", "data": yatay(plan["fiyat"]), "borderColor": "#999999", "borderDash": [2, 3], "fill": False, "pointRadius": 0},
    ]}, "options": {"title": {"display": True, "text": baslik}, "legend": {"position": "bottom"},
                    "scales": {"yAxes": [{"ticks": {"min": alt, "max": ust}}]}}}
    import uzman  # kısa link (uzun URL Telegram'da reddedilebilir); olmazsa uzun URL
    cfg["options"] = {"plugins": {"title": {"display": True, "text": baslik}, "legend": {"position": "bottom"}},
                      "scales": {"y": {"min": alt, "max": ust}}}
    return uzman.kisa_grafik_url(cfg, 700, 400) or (
        "https://quickchart.io/chart?w=700&h=400&c=" + urllib.parse.quote(json.dumps(cfg, separators=(",", ":"))))
