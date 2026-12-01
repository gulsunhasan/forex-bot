"""
İşlem takibi ve kasa — saf Python. Bot işlem AÇMAZ; burada kullanıcının kendi
yaptığı işlemleri elle kaydetmesi ve kâr/zararını görmesi sağlanır.

Kayıt dosyası: islemler.json (repo dışında tutulur, .gitignore'da).
Yöntem: ortalama maliyet. Miktar eksiye düşerse short pozisyon sayılır.
Her para birimi (USD, TRY, EUR ...) ayrı toplanır, kur çevirisi yapılmaz.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

DOSYA = Path(__file__).resolve().parent / "islemler.json"


def yukle() -> dict:
    try:
        d = json.loads(DOSYA.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        d = {}
    d.setdefault("islemler", [])
    d.setdefault("nakit", {})  # para birimi -> başlangıç sermayesi / yatırılan
    return d


def kaydet(d: dict) -> None:
    gecici = DOSYA.with_suffix(".tmp")
    gecici.write_text(json.dumps(d, indent=2, ensure_ascii=False))
    os.replace(gecici, DOSYA)


def islem_ekle(yon: str, sembol: str, miktar: float, fiyat: float, para: str,
               kaldirac: float = 1.0) -> dict:
    if yon not in ("al", "sat") or miktar <= 0 or fiyat <= 0 or kaldirac <= 0:
        raise ValueError("geçersiz işlem")
    d = yukle()
    kayit = {"no": (max((i["no"] for i in d["islemler"]), default=0) + 1), "yon": yon,
             "sembol": sembol.upper(), "miktar": miktar, "fiyat": fiyat, "para": para,
             "kaldirac": kaldirac, "zaman": datetime.now().strftime("%Y-%m-%d %H:%M")}
    d["islemler"].append(kayit)
    kaydet(d)
    return kayit


def islem_sil(no: int) -> bool:
    d = yukle()
    once = len(d["islemler"])
    d["islemler"] = [i for i in d["islemler"] if i["no"] != no]
    if len(d["islemler"]) == once:
        return False
    kaydet(d)
    return True


def nakit_ayarla(tutar: float, para: str) -> None:
    d = yukle()
    d["nakit"][para] = tutar
    kaydet(d)


def pozisyonlar(islemler: list[dict]) -> tuple[dict, dict]:
    """(açık pozisyonlar {sembol: {miktar, ort, para, kaldirac}}, gerçekleşen K/Z {para: tutar})."""
    poz: dict[str, dict] = {}
    gerceklesen: dict[str, float] = {}
    for i in islemler:
        p = poz.setdefault(i["sembol"], {"miktar": 0.0, "ort": 0.0, "para": i["para"], "kaldirac": 1.0})
        q = i["miktar"] if i["yon"] == "al" else -i["miktar"]
        if p["miktar"] == 0 or (p["miktar"] > 0) == (q > 0):  # aynı yönde büyüt
            yeni = p["miktar"] + q
            p["ort"] = (p["ort"] * abs(p["miktar"]) + i["fiyat"] * abs(q)) / abs(yeni)
            p["miktar"] = yeni
            p["kaldirac"] = i.get("kaldirac", 1.0)
        else:  # ters yönde: önce kapat, artarsa ters pozisyon aç
            kapanan = min(abs(q), abs(p["miktar"]))
            yon = 1 if p["miktar"] > 0 else -1
            gerceklesen[p["para"]] = gerceklesen.get(p["para"], 0.0) + yon * kapanan * (i["fiyat"] - p["ort"])
            kalan = abs(q) - kapanan
            p["miktar"] += -yon * kapanan
            if kalan > 1e-12:
                p["miktar"], p["ort"] = -yon * kalan, i["fiyat"]
                p["kaldirac"] = i.get("kaldirac", 1.0)
            elif abs(p["miktar"]) < 1e-12:
                p["miktar"], p["ort"] = 0.0, 0.0
    return {k: v for k, v in poz.items() if abs(v["miktar"]) > 1e-12}, gerceklesen


def rapor(fiyat_al, sinyal_al=None) -> str:
    """fiyat_al(sembol) -> güncel fiyat veya None. sinyal_al(sembol) -> botun uzun vade durumu (isteğe bağlı)."""
    d = yukle()
    if not d["islemler"] and not d["nakit"]:
        return ("💼 Kasa boş.\n"
                "Başlangıç sermayesi: /nakit 10000 USD\n"
                "İşlem kaydı: /al BTC 0.01 60000  •  /sat BTC 0.01 65000\n"
                "Kaldıraçlı: /al BTC 0.01 60000 2x")
    poz, gerceklesen = pozisyonlar(d["islemler"])
    sat = [f"💼 Kasa — {datetime.now():%d.%m.%Y %H:%M}"]
    acik: dict[str, float] = {}
    maliyet_top: dict[str, float] = {}
    for s, p in sorted(poz.items()):
        f = fiyat_al(s)
        yon = "LONG" if p["miktar"] > 0 else "SHORT"
        kald = f" {p['kaldirac']:g}x" if p["kaldirac"] != 1 else ""
        if f is None:
            sat.append(f"• {s} {yon}{kald} {abs(p['miktar']):g} @ {sayi(p['ort'])} {p['para']} — fiyat alınamadı")
            continue
        kz = p["miktar"] * (f - p["ort"])
        teminat = abs(p["miktar"]) * p["ort"] / p["kaldirac"]
        yuzde = kz / teminat * 100 if teminat else 0
        acik[p["para"]] = acik.get(p["para"], 0.0) + kz
        maliyet_top[p["para"]] = maliyet_top.get(p["para"], 0.0) + teminat
        ek = ""
        if sinyal_al:
            sig = sinyal_al(s)
            if sig:
                if sig == yon:
                    etiket = "✅ uyumlu"
                elif sig == "NAKİT" and yon == "SHORT":
                    etiket = "(bot nakitte)"
                else:
                    etiket = "⚠️ ters"
                ek = f"\n   Bot uzun vade: {sig} {etiket}"
        sat.append(f"{'🟢' if kz >= 0 else '🔴'} {s} {yon}{kald} {abs(p['miktar']):g} @ {sayi(p['ort'])} → {sayi(f)}"
                   f" {p['para']} | K/Z {kz:+,.2f} ({yuzde:+.1f}%){ek}")
    if not poz:
        sat.append("Açık pozisyon yok.")
    sat.append("")
    for para in sorted(set(acik) | set(gerceklesen) | set(d["nakit"])):
        baslangic = d["nakit"].get(para)
        a, g_ = acik.get(para, 0.0), gerceklesen.get(para, 0.0)
        satir = f"{para}: açık K/Z {a:+,.2f} • gerçekleşen {g_:+,.2f}"
        if baslangic:
            toplam = baslangic + a + g_
            satir += f"\n   Sermaye {baslangic:,.2f} → {toplam:,.2f} ({(toplam / baslangic - 1) * 100:+.1f}%)"
            if maliyet_top.get(para):
                satir += f" • pozisyonda {maliyet_top[para] / baslangic * 100:.0f}%"
        sat.append(satir)
    sat.append(f"\nToplam {len(d['islemler'])} işlem • Liste: /islemler • Sil: /islemsil NO")
    return "\n".join(sat)


def sayi(x: float) -> str:
    """1'den büyükse 2 ondalık; küçük fiyatlarda (ör. PEPE) bilimsel gösterim yerine 4 anlamlı basamak."""
    if abs(x) >= 1 or x == 0:
        return f"{x:,.2f}"
    import math
    basamak = min(12, max(4, -math.floor(math.log10(abs(x))) + 3))
    return f"{x:.{basamak}f}"


def islem_listesi(n: int = 15) -> str:
    d = yukle()
    if not d["islemler"]:
        return "Kayıtlı işlem yok. Örnek: /al BTC 0.01 60000"
    sat = ["🧾 Son işlemler:"]
    for i in d["islemler"][-n:]:
        kald = f" {i['kaldirac']:g}x" if i.get("kaldirac", 1) != 1 else ""
        sat.append(f"#{i['no']} {i['zaman']} {i['yon'].upper()} {i['sembol']} {i['miktar']:g} @ {sayi(i['fiyat'])}"
                   f" {i['para']}{kald}")
    return "\n".join(sat)
