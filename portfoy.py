"""
Sanal portföy — saf Python. Botun kendi LONG sinyallerini (kripto/borsa, orta ve uzun vade)
SANAL parayla takip eder: "bu sinyallerle girseydim ne olurdu?" sorusunun canlı cevabı.

Kurallar (sinyali birebir takip eder, kendi kararı yoktur):
  • Kural yeni AL verdiğinde (durum son 1 mumda LONG'a döndüyse) o anki fiyattan girer.
    Bot ilk açıldığında zaten süren eski trendlere girmez; sadece yeni sinyallere girer.
  • Kural ÇIK dediğinde (durum NAKİT olunca) o anki fiyattan çıkar.
  • Pozisyon büyüklüğü: stopta portföyün %2'si gidecek kadar, en fazla portföyün %25'i, kaldıraçsız.
  • Komisyon: giriş ve çıkışta %0.1.
  • Kaldıraç karşılaştırması: aynı işlem 2/3/5/10/20x yapılsaydı; işlem süresince görülen en düşük
    fiyat likidasyon fiyatının altına indiyse o işlem −%100 (likide) sayılır.

Durum: portfoy.json (git'e girmez).
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

DOSYA = Path(__file__).resolve().parent / "portfoy.json"
BASLANGIC = 10_000.0
RISK = 0.02
TAVAN = 0.25
KOMISYON = 0.001
BAKIM = 0.005
KALDIRACLAR = (2, 3, 5, 10, 20)


def yukle() -> dict:
    try:
        d = json.loads(DOSYA.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        d = {}
    d.setdefault("baslangic", BASLANGIC)
    d.setdefault("nakit", d["baslangic"])
    d.setdefault("acik", {})       # anahtar "BTC|uzun" → pozisyon
    d.setdefault("kapanan", [])
    d.setdefault("kurulus", datetime.now().strftime("%Y-%m-%d %H:%M"))
    return d


def kaydet(d: dict) -> None:
    gecici = DOSYA.with_suffix(".tmp")
    gecici.write_text(json.dumps(d, indent=1, ensure_ascii=False))
    os.replace(gecici, DOSYA)


def sifirla(sermaye: float = BASLANGIC) -> None:
    kaydet({"baslangic": sermaye, "nakit": sermaye, "acik": {}, "kapanan": [],
            "kurulus": datetime.now().strftime("%Y-%m-%d %H:%M")})


def deger(d: dict, fiyatlar: dict[str, float]) -> float:
    toplam = d["nakit"]
    for p in d["acik"].values():
        toplam += p["adet"] * fiyatlar.get(p["sembol"], p["giris"])
    return toplam


def guncelle(sinyaller: list[dict]) -> list[str]:
    """sinyaller: [{"sembol","vade","durum","fiyat","stop","gun"}]. Değişiklik mesajlarını döndürür."""
    d = yukle()
    fiyat = {s["sembol"]: s["fiyat"] for s in sinyaller}
    olaylar = []
    simdi = datetime.now().strftime("%Y-%m-%d %H:%M")
    # 1) açık pozisyonları güncelle / kapat
    for anahtar, p in list(d["acik"].items()):
        s = next((x for x in sinyaller if f"{x['sembol']}|{x['vade']}" == anahtar), None)
        if s is None:
            continue
        p["en_dusuk"] = min(p.get("en_dusuk", p["giris"]), s["fiyat"])
        p["son"] = s["fiyat"]
        if s["durum"] != "LONG":
            gelir = p["adet"] * s["fiyat"] * (1 - KOMISYON)
            d["nakit"] += gelir
            getiri = s["fiyat"] / p["giris"] - 1
            kayit = {**p, "cikis": s["fiyat"], "cikis_t": simdi, "getiri": getiri,
                     "kz": gelir - p["maliyet"]}
            d["kapanan"].append(kayit)
            del d["acik"][anahtar]
            olaylar.append(f"{'✅' if kayit['kz'] > 0 else '❌'} Sanal SAT {p['sembol']} ({p['vade']}): "
                           f"{p['giris']:.6g} → {s['fiyat']:.6g} ({getiri * 100:+.1f}%, {kayit['kz']:+,.0f}$)")
    # 2) yeni sinyallere gir
    toplam = deger(d, fiyat)
    for s in sinyaller:
        anahtar = f"{s['sembol']}|{s['vade']}"
        if s["durum"] != "LONG" or anahtar in d["acik"] or not s.get("stop") or (s.get("gun") or 99) > 1:
            continue
        risk = (s["fiyat"] - s["stop"]) / s["fiyat"]
        if risk <= 0:
            continue
        tutar = min(toplam * RISK / risk, toplam * TAVAN, d["nakit"])
        if tutar < 10:
            continue
        adet = tutar * (1 - KOMISYON) / s["fiyat"]
        d["nakit"] -= tutar
        d["acik"][anahtar] = {"sembol": s["sembol"], "vade": s["vade"], "giris": s["fiyat"], "giris_t": simdi,
                              "adet": adet, "maliyet": tutar, "stop_ilk": s["stop"], "en_dusuk": s["fiyat"],
                              "son": s["fiyat"]}
        olaylar.append(f"🟢 Sanal AL {s['sembol']} ({s['vade']}): {tutar:,.0f}$ @ {s['fiyat']:.6g}, stop {s['stop']:.6g}")
    kaydet(d)
    return olaylar


def _kaldiracli(islem: dict, k: int) -> float:
    """İşlemin k kat kaldıraçla hesap getirisi (likidasyon → −1)."""
    likide = islem["giris"] * (1 - (1 / k - BAKIM))
    if islem.get("en_dusuk", islem["giris"]) <= likide:
        return -1.0
    return max(-1.0, k * islem["getiri"] - 2 * KOMISYON * k)


def rapor(fiyatlar: dict[str, float]) -> str:
    d = yukle()
    toplam = deger(d, fiyatlar)
    kz = toplam - d["baslangic"]
    sat = [f"📒 SANAL PORTFÖY (gerçek para yok) — {d['kurulus'][:10]}'den beri",
           f"Değer: {toplam:,.0f}$ • başlangıç {d['baslangic']:,.0f}$ • {kz:+,.0f}$ ({kz / d['baslangic'] * 100:+.1f}%)",
           f"Nakit: {d['nakit']:,.0f}$ • açık {len(d['acik'])} • kapanan {len(d['kapanan'])}", ""]
    if d["acik"]:
        sat.append("🟢 Açık pozisyonlar:")
        for p in d["acik"].values():
            f = fiyatlar.get(p["sembol"], p.get("son", p["giris"]))
            g = f / p["giris"] - 1
            sat.append(f"  {p['sembol']} ({p['vade']}) {p['giris']:.6g} → {f:.6g} {g * 100:+.1f}% "
                       f"• {p['maliyet']:,.0f}$ • {p['giris_t'][5:10]}")
    else:
        sat.append("Açık pozisyon yok: bot yeni AL sinyali bekliyor.")
    kap = d["kapanan"]
    if kap:
        kazanan = [x for x in kap if x["kz"] > 0]
        sat += ["", f"📋 Kapanan {len(kap)} işlem • isabet %{len(kazanan) / len(kap) * 100:.0f} • "
                    f"toplam {sum(x['kz'] for x in kap):+,.0f}$"]
        for x in kap[-6:]:
            sat.append(f"  {'✅' if x['kz'] > 0 else '❌'} {x['sembol']} ({x['vade']}) {x['giris_t'][5:10]}→{x['cikis_t'][5:10]} "
                       f"{x['getiri'] * 100:+.1f}%")
        sat += ["", "⚖️ Aynı işlemler kaldıraçla yapılsaydı (her işlem hesabın tamamıyla, ortalama):"]
        parca = []
        for k in (1,) + KALDIRACLAR:
            g = [(_kaldiracli(x, k) if k > 1 else x["getiri"]) for x in kap]
            likide = sum(1 for v in g if v <= -1.0)
            parca.append(f"{k}x {sum(g) / len(g) * 100:+.1f}%" + (f" ☠️{likide}" if likide else ""))
        sat.append("  " + " • ".join(parca))
        sat.append("  ☠️ = o kaldıraçta likide olan işlem sayısı")
    sat += ["", "Bot her yeni AL'da stopta portföyün %2'si gidecek kadar girer (kaldıraçsız), ÇIK'ta çıkar.",
            "Sıfırlamak için: /sanal sifirla 10000"]
    return "\n".join(sat)


def kisa_ozet(fiyatlar: dict[str, float]) -> str:
    d = yukle()
    toplam = deger(d, fiyatlar)
    kz = toplam - d["baslangic"]
    return f"📒 Sanal portföy: {toplam:,.0f}$ ({kz / d['baslangic'] * 100:+.1f}%) • açık {len(d['acik'])} • kapanan {len(d['kapanan'])}"
