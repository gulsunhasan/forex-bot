"""
Geçmiş analiz — saf Python. Günlük mumlardan:
  - dönem getirileri (1 ay … 5 yıl), takvim yılı getirileri
  - oynaklık, en büyük düşüş, zirveden uzaklık, 52 haftalık aralık
  - uzun vade kuralının (strateji.py) al-tut ile karşılaştırması
  - "geleceğe" dair tek dürüst şey: geçmiş oynaklığa göre istatistiksel fiyat bandı
    (yön tahmini DEĞİLDİR; piyasanın normal dalgalanma genişliğini gösterir)
"""
from __future__ import annotations

import math
from datetime import timedelta

import gostergeler as g
import strateji


def _gecmis_fiyat(mumlar: list[dict], gun: int) -> float | None:
    hedef = mumlar[-1]["t"] - timedelta(days=gun)
    if mumlar[0]["t"] > hedef:
        return None
    for m in reversed(mumlar):
        if m["t"] <= hedef:
            return m["c"]
    return None


def _maks_dusus(fiyatlar: list[float]) -> float:
    tepe, dd = fiyatlar[0], 0.0
    for f in fiyatlar:
        tepe = max(tepe, f)
        dd = min(dd, f / tepe - 1)
    return dd


def kural_vs_altut(mumlar: list[dict], maliyet: float = 0.001) -> dict:
    """Uzun vade kuralı (SMA200 + %15 stop, sadece long) ile al-tut, aynı dönemde."""
    poz, _ = strateji.kripto_pozisyonlar(mumlar)
    c = [m["c"] for m in mumlar]
    bas = 200
    eq, egri = 1.0, [1.0]
    for i in range(bas + 1, len(c)):
        p = poz[i - 1]
        eq *= 1 + p * (c[i] / c[i - 1] - 1)
        if poz[i] != poz[i - 1]:
            eq *= 1 - maliyet
        egri.append(eq)
    return {"kural": eq - 1, "kural_dd": _maks_dusus(egri),
            "altut": c[-1] / c[bas] - 1, "altut_dd": _maks_dusus(c[bas:]),
            "baslangic": mumlar[bas]["t"]}


def gecmis_analiz(mumlar: list[dict], bar_yil: int) -> dict:
    c = [m["c"] for m in mumlar]
    son = c[-1]
    donem = {}
    for ad, gun in (("1 ay", 30), ("3 ay", 91), ("6 ay", 182), ("1 yıl", 365), ("3 yıl", 1095), ("5 yıl", 1826)):
        eski = _gecmis_fiyat(mumlar, gun)
        if eski:
            donem[ad] = son / eski - 1
    yillar: dict[int, list[float]] = {}
    for m in mumlar:
        yillar.setdefault(m["t"].year, []).append(m["c"])
    yil_sirali = sorted(yillar)
    yillik = {}
    for i, y in enumerate(yil_sirali[1:], start=1):
        onceki_kapanis = yillar[yil_sirali[i - 1]][-1]
        yillik[y] = yillar[y][-1] / onceki_kapanis - 1
    son_yil = c[-bar_yil:] if len(c) > bar_yil else c
    getiriler = [son_yil[i] / son_yil[i - 1] - 1 for i in range(1, len(son_yil))]
    ort = sum(getiriler) / len(getiriler)
    sd = math.sqrt(sum((x - ort) ** 2 for x in getiriler) / (len(getiriler) - 1))
    vol = sd * math.sqrt(bar_yil)
    ay = vol * math.sqrt(1 / 12)  # 1 aylık oynaklık
    s50, s200 = g.sma(c, 50)[-1], g.sma(c, 200)[-1]
    bes_yil = [m["c"] for m in mumlar if m["t"] >= mumlar[-1]["t"] - timedelta(days=1826)]
    return {
        "fiyat": son, "zaman": mumlar[-1]["t"], "donem": donem, "yillik": dict(list(yillik.items())[-6:]),
        "oynaklik": vol, "maks_dusus_5y": _maks_dusus(bes_yil), "zirveden": son / max(c) - 1,
        "aralik_52h": (min(son_yil), max(son_yil)), "sma50": s50, "sma200": s200,
        "rsi": g.rsi(c)[-1],
        "bant_68": (son * math.exp(-ay), son * math.exp(ay)),
        "bant_95": (son * math.exp(-2 * ay), son * math.exp(2 * ay)),
        "kural": kural_vs_altut(mumlar) if len(c) > 260 else None,
    }
