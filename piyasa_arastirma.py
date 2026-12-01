"""
Piyasa araştırması — saf Python. Bir piyasanın (DAX 40, BIST, ABD, forex, Binance coinleri)
TÜM sembollerini uzman analizinden geçirir ve profesyonel ölçütlerle sıralar:

  • Zaman dilimi uyumu (günlük×2 + 4s + 1s, uzman.analiz)
  • Göreceli güç: son 3 ayda sembol, kendi endeksinden (DAX, BIST100, S&P500) ya da BTC'den
    ne kadar iyi/kötü — profesyoneller güçlüyü alır, zayıfı satar
  • Trend gücü (günlük ADX ≥ 25)
  • Risk/ödül (hedef 1 en az 1:1.5)

Çıktı: en iyi LONG ve SHORT adayları, iki taraflı senaryo seviyeleriyle.
Bu sıralamanın kanıtlanmış bir avantajı yoktur (uzman_test.py: forexte 3/10, kriptoda coin'e göre).
Veri çekme bu modülde değil: çağıran `veri_al(sembol) -> (gunluk, dort, saatlik)` verir.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import uzman

KIYAS = {"almanya": "^GDAXI", "bist": "XU100.IS", "abd": "^GSPC", "kripto": "BTC", "forex": None}


def getiri(gunluk: list[dict], gun: int = 63) -> float:
    if len(gunluk) <= gun:
        return 0.0
    return gunluk[-1]["c"] / gunluk[-1 - gun]["c"] - 1


def puanla(a: dict, rs: float) -> tuple[float, float]:
    """(long puanı, short puanı). Uyum ana etken; göreceli güç, ADX ve R:R destekler."""
    adx = a["gunluk"].get("adx") or 0
    rs_puan = max(-2.0, min(2.0, rs * 10))  # %10 fark = 1 puan, en fazla ±2
    guc = 0.5 if adx >= 25 else 0.0
    lp = a["uyum"] + rs_puan + (guc if a["gunluk"]["yon"] == 1 else 0)
    sp = -a["uyum"] - rs_puan + (guc if a["gunluk"]["yon"] == -1 else 0)
    l_sc, s_sc = a["senaryolar"]["long"], a["senaryolar"]["short"]
    lp += 0.5 if l_sc["rr1"] >= 1.5 else -0.5
    sp += 0.5 if s_sc["rr1"] >= 1.5 else -0.5
    return lp, sp


def arastir(semboller: list[str], veri_al, kiyas_sembol: str | None, isci: int = 6) -> list[dict]:
    """Her sembol için uzman analizi + göreceli güç + puan. Veri gelmeyen atlanır."""
    kiyas_getiri = 0.0
    if kiyas_sembol:
        try:
            kiyas_getiri = getiri(veri_al(kiyas_sembol)[0])
        except Exception:
            pass

    def tek(sym):
        try:
            gunluk, dort, saatlik = veri_al(sym)
            if len(gunluk) < 210 or len(dort) < 210 or len(saatlik) < 60:
                return None
            a = uzman.analiz(gunluk, dort, saatlik)
            rs = getiri(gunluk) - kiyas_getiri
            lp, sp = puanla(a, rs)
            return {"sembol": sym, "a": a, "rs": rs, "getiri3a": getiri(gunluk), "long_puan": lp, "short_puan": sp}
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=isci) as ex:
        return [x for x in ex.map(tek, semboller) if x]


MAKS_RISK = 0.15  # stop girişten %15'ten uzaksa aday aşırı oynak sayılır, listelenmez


def _uygun(x: dict, yon: str, esik: float) -> bool:
    sc = x["a"]["senaryolar"][yon]
    return x[yon + "_puan"] >= esik and sc["rr1"] >= 1.2 and 0 < sc["risk_yuzde"] <= MAKS_RISK


def en_iyiler(sonuc: list[dict], adet: int = 5, esik: float = 3.0) -> tuple[list[dict], list[dict]]:
    """Puanı eşiği geçen, R:R ≥ 1.2 ve stopu %15 içinde olan en iyi LONG ve SHORT adayları."""
    longlar = sorted([x for x in sonuc if _uygun(x, "long", esik)], key=lambda x: -x["long_puan"])[:adet]
    shortlar = sorted([x for x in sonuc if _uygun(x, "short", esik)], key=lambda x: -x["short_puan"])[:adet]
    return longlar, shortlar
