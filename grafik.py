"""
Kural grafiği — saf Python. QuickChart (quickchart.io, anahtar gerektirmez) ile mum grafiği:
  • mumlar (yeşil yükseliş / kırmızı düşüş)
  • kuralın ortalaması (SMA50 veya SMA200)
  • kuralın geçmişte verdiği AL (▲ yeşil) ve SAT (▼ kırmızı) noktaları
  • şu anki seviyeler: AL fiyatı, stop (zarar kes), isteğe bağlı 2R hedef, ya da AL gelecek seviye

Telegram'a sendPhoto ile URL olarak gönderilir. Grafik kuralın kendisini (strateji.py) kullanır,
yani çizilen AL/SAT noktaları botun gerçekten verdiği sinyallerle aynıdır.
"""
from __future__ import annotations

import json
import ssl
import urllib.request

import gostergeler as g
import strateji

try:
    import certifi
    _SSL = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _SSL = ssl.create_default_context()

YESIL, KIRMIZI, MAVI, TURUNCU, GRI = "#1a9e3a", "#d63b3b", "#2f6fd6", "#f0a020", "#8a8a8a"


def _yuvarla(x: float) -> float:
    return float(f"{x:.6g}")


def _yatay(x0: int, x1: int, y: float, etiket: str, renk: str, kesik=(6, 4)) -> dict:
    return {"type": "line", "label": etiket, "data": [{"x": x0, "y": _yuvarla(y)}, {"x": x1, "y": _yuvarla(y)}],
            "borderColor": renk, "borderDash": list(kesik), "borderWidth": 2, "pointRadius": 0, "fill": False}


def kural_grafigi(mumlar: list[dict], baslik: str, stop_orani: float, sma_n: int, gun: int = 120,
                  ilk_hedef: bool = True) -> dict:
    """Grafik ayarını (Chart.js v3, finansal eklenti) ve özet seviyeleri döndürür."""
    poz, d = strateji.kripto_pozisyonlar(mumlar, stop=stop_orani, sma_n=sma_n)
    c = [m["c"] for m in mumlar]
    sma = g.sma(c, sma_n)
    bas = max(0, len(mumlar) - gun)
    son = mumlar[bas:]
    x = [int(m["t"].timestamp() * 1000) for m in son]
    mum = [{"x": xi, "o": _yuvarla(m["o"]), "h": _yuvarla(m["h"]), "l": _yuvarla(m["l"]), "c": _yuvarla(m["c"])}
           for xi, m in zip(x, son)]
    veri = [{"label": "Fiyat", "data": mum,
             "color": {"up": YESIL, "down": KIRMIZI, "unchanged": GRI},
             "borderColor": {"up": YESIL, "down": KIRMIZI, "unchanged": GRI}}]
    veri.append({"type": "line", "label": f"Ortalama (SMA{sma_n})",
                 "data": [{"x": xi, "y": _yuvarla(sma[bas + i])} for i, xi in enumerate(x) if sma[bas + i]],
                 "borderColor": TURUNCU, "borderWidth": 2, "pointRadius": 0, "fill": False})
    al, sat = [], []
    for i in range(max(bas, 1), len(mumlar)):
        if poz[i] != poz[i - 1]:
            j = i - bas
            if poz[i] == 1:
                al.append({"x": x[j], "y": _yuvarla(son[j]["l"] * 0.985)})
            else:
                sat.append({"x": x[j], "y": _yuvarla(son[j]["h"] * 1.015)})
    if al:
        veri.append({"type": "scatter", "label": "AL sinyali", "data": al, "pointStyle": "triangle",
                     "pointRadius": 9, "backgroundColor": YESIL, "borderColor": YESIL})
    if sat:
        veri.append({"type": "scatter", "label": "SAT sinyali", "data": sat, "pointStyle": "triangle",
                     "rotation": 180, "pointRadius": 9, "backgroundColor": KIRMIZI, "borderColor": KIRMIZI})

    fiyat, x0, x1 = c[-1], x[0], x[-1]
    seviye = {"durum": "LONG" if poz[-1] == 1 else "NAKİT", "fiyat": fiyat, "sma": sma[-1]}
    if poz[-1] == 1 and d.get("stop"):
        seviye["stop"] = d["stop"]
        veri.append(_yatay(x0, x1, fiyat, f"AL ~{fiyat:.6g}", MAVI, (2, 3)))
        veri.append(_yatay(x0, x1, d["stop"], f"STOP (zarar kes) {d['stop']:.6g}", KIRMIZI))
        if ilk_hedef:
            hedef = fiyat + 2 * (fiyat - d["stop"])
            seviye["hedef"] = hedef
            veri.append(_yatay(x0, x1, hedef, f"İlk hedef 2R {hedef:.6g} (test edilmedi)", YESIL))
    elif sma[-1]:
        giris = max(sma[-1], d.get("bekle_zirve") or 0)
        seviye["giris"] = giris
        veri.append(_yatay(x0, x1, giris, f"AL gelir: bu seviye üstünde kapanış {giris:.6g}", YESIL, (2, 3)))
    ayar = {"type": "candlestick", "data": {"datasets": veri},
            "options": {"plugins": {"title": {"display": True, "text": baslik, "font": {"size": 16}},
                                    "legend": {"position": "bottom", "labels": {"boxWidth": 14}}},
                        "scales": {"y": {"position": "right"}}}}
    return {"ayar": ayar, "seviye": seviye}


def url_olustur(ayar: dict, genislik: int = 900, yukseklik: int = 520) -> str | None:
    """QuickChart kısa URL'si (uzun mum verisi GET sınırını aşmasın diye POST /chart/create)."""
    govde = json.dumps({"chart": ayar, "version": "3", "width": genislik, "height": yukseklik,
                        "backgroundColor": "white", "format": "png"}, separators=(",", ":")).encode()
    req = urllib.request.Request("https://quickchart.io/chart/create", data=govde,
                                 headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=_SSL) as r:
            yanit = json.load(r)
        return yanit.get("url") if yanit.get("success") else None
    except Exception:
        return None
