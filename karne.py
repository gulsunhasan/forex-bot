"""
Sinyal karnesi — saf Python.
  - Canlı karne: botun gerçekten gönderdiği sinyaller (signals.log). Her AL'dan sonraki
    ÇIK/SAT sinyaline kadar olan getiri. Açık olanlar güncel fiyatla hesaplanır.
  - Geçmiş karne: aynı kuralın son ~2–3 yıllık veride ürettiği işlemler (maliyet hariç).
Bot işlem açmaz; karne, sinyallere uyulsaydı ne olacağını gösterir.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

ACIK = {"LONG": 1, "SHORT": -1}


def islemler_cikar(mumlar: list[dict], poz: list[int], bas: int = 200) -> list[dict]:
    """Pozisyon dizisinden işlemler: giriş/çıkış sinyal mumunun kapanışında."""
    out, acik = [], None
    for i in range(max(bas, 1), len(poz)):
        if poz[i] != poz[i - 1]:
            if acik:
                acik.update(cikis=mumlar[i]["c"], cikis_t=mumlar[i]["t"],
                            getiri=acik["yon"] * (mumlar[i]["c"] / acik["giris"] - 1))
                out.append(acik)
                acik = None
            if poz[i] != 0:
                acik = {"yon": poz[i], "giris": mumlar[i]["c"], "giris_t": mumlar[i]["t"]}
    if acik:
        acik.update(cikis=mumlar[-1]["c"], cikis_t=None, getiri=acik["yon"] * (mumlar[-1]["c"] / acik["giris"] - 1))
        out.append(acik)
    return out


def ozet(islemler: list[dict]) -> dict:
    kapali = [x for x in islemler if x.get("cikis_t") is not None]
    kazanan = [x["getiri"] for x in kapali if x["getiri"] > 0]
    kaybeden = [x["getiri"] for x in kapali if x["getiri"] <= 0]
    bilesik = 1.0
    for x in islemler:
        bilesik *= 1 + x["getiri"]
    return {
        "sayi": len(kapali), "acik": len(islemler) - len(kapali),
        "isabet": len(kazanan) / len(kapali) if kapali else None,
        "ort_kazanc": sum(kazanan) / len(kazanan) if kazanan else None,
        "ort_kayip": sum(kaybeden) / len(kaybeden) if kaybeden else None,
        "en_iyi": max((x["getiri"] for x in islemler), default=None),
        "en_kotu": min((x["getiri"] for x in islemler), default=None),
        "toplam": bilesik - 1,
    }


def log_oku(dosya: Path, gun: int | None = None) -> list[dict]:
    """signals.log satırları: zaman, parite, durum, fiyat, neden, vade (eski satırlarda vade yok)."""
    try:
        satirlar = dosya.read_text().strip().splitlines()
    except FileNotFoundError:
        return []
    sinir = datetime.now() - timedelta(days=gun) if gun else None
    out = []
    for s in satirlar:
        p = s.split("\t")
        if len(p) < 4:
            continue
        try:
            z = datetime.strptime(p[0][:16], "%Y-%m-%d %H:%M")
            fiyat = float(p[3])
        except ValueError:
            continue
        if sinir and z < sinir:
            continue
        out.append({"zaman": z, "pair": p[1], "durum": p[2], "fiyat": fiyat,
                    "neden": p[4] if len(p) > 4 else "", "vade": p[5] if len(p) > 5 else "eski"})
    return out


def canli_islemler(kayitlar: list[dict], guncel: dict[str, float]) -> list[dict]:
    """Log'daki durum değişimlerinden işlemler; açık olanlar güncel fiyatla."""
    acik: dict[tuple, dict] = {}
    out = []
    for k in kayitlar:
        anahtar = (k["pair"], k["vade"])
        if anahtar in acik:
            a = acik.pop(anahtar)
            a.update(cikis=k["fiyat"], cikis_t=k["zaman"], getiri=a["yon"] * (k["fiyat"] / a["giris"] - 1))
            out.append(a)
        if k["durum"] in ACIK:
            acik[anahtar] = {"pair": k["pair"], "vade": k["vade"], "yon": ACIK[k["durum"]],
                             "giris": k["fiyat"], "giris_t": k["zaman"]}
    for (pair, _), a in acik.items():
        f = guncel.get(pair)
        if f:
            a.update(cikis=f, cikis_t=None, getiri=a["yon"] * (f / a["giris"] - 1))
            out.append(a)
    return out


def yuzde(x: float | None) -> str:
    return "-" if x is None else f"{x * 100:+.1f}%"
