"""
Uzman analizi — profesyonel trader'ların klasik yukarıdan-aşağıya (top-down) yöntemi, saf Python.

  1. Çoklu zaman dilimi: günlük (ana trend) → 4 saat (yapı) → 1 saat (zamanlama)
  2. Piyasa yapısı: tepe/dip noktaları (fraktal) → yükselen tepe-dip (HH/HL) / alçalan (LH/LL)
  3. Kilit seviyeler: 4s destek/direnç bölgeleri (dokunma sayısıyla), dünün yüksek/düşük,
     klasik pivotlar, Fibonacci geri çekilmeleri, yuvarlak rakam
  4. Mum formasyonları: yutan, çekiç / kayan yıldız, doji, iç mum
  5. RSI uyumsuzluğu, ADX trend gücü
  6. Ekonomik takvim (ForexFactory JSON) ve seans
  7. Senaryo: yön eğilimi (uyum puanı), giriş bölgesi, yapı arkasında stop, iki hedef, R:R

Bu yöntemlerin hiçbiri kanıtlanmış bir avantaj sağlamaz; eğilim puanının geçmiş testi
uzman_test.py ile yapılır ve sonucu raporda yazar. Bot işlem açmaz.
"""
from __future__ import annotations

import json
import ssl
import urllib.request
from datetime import datetime, timedelta, timezone

import gostergeler as g

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()


# ================================================================ yapı ve seviyeler

def salinimlar(m: list[dict], n: int = 2) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """Fraktal tepe/dipler: n mum önce ve sonra daha yüksek/düşük yok. (index, fiyat)."""
    tepe, dip = [], []
    for i in range(n, len(m) - n):
        h, l = m[i]["h"], m[i]["l"]
        if all(h >= m[j]["h"] for j in range(i - n, i + n + 1)):
            tepe.append((i, h))
        if all(l <= m[j]["l"] for j in range(i - n, i + n + 1)):
            dip.append((i, l))
    return tepe, dip


def yapi(m: list[dict]) -> tuple[int, str]:
    """Son iki tepe ve dibe göre: +1 yükseliş (HH+HL), -1 düşüş (LH+LL), 0 yatay/karışık."""
    tepe, dip = salinimlar(m)
    if len(tepe) < 2 or len(dip) < 2:
        return 0, "yetersiz veri"
    hh, hl = tepe[-1][1] > tepe[-2][1], dip[-1][1] > dip[-2][1]
    if hh and hl:
        return 1, "yükselen tepe + yükselen dip (HH/HL)"
    if not hh and not hl:
        return -1, "alçalan tepe + alçalan dip (LH/LL)"
    return 0, "karışık yapı (" + ("HH" if hh else "LH") + "/" + ("HL" if hl else "LL") + ")"


def trend(m: list[dict]) -> dict:
    c = [x["c"] for x in m]
    s50, s200 = g.sma(c, 50), g.sma(c, 200)
    ax = g.adx([x["h"] for x in m], [x["l"] for x in m], c)[-1]
    egim = (s50[-1] - s50[-11]) / s50[-11] if s50[-1] and s50[-11] else 0
    y, yad = yapi(m)
    puan = 0
    puan += 1 if s200[-1] and c[-1] > s200[-1] else -1 if s200[-1] else 0
    puan += 1 if egim > 0 else -1
    puan += y
    return {"puan": puan, "yon": (1 if puan >= 2 else -1 if puan <= -2 else 0), "sma50": s50[-1],
            "sma200": s200[-1], "egim": egim, "yapi": yad, "adx": ax, "rsi": g.rsi(c)[-1]}


def seviye_bolgeleri(m: list[dict], atr: float, fiyat: float, adet: int = 3) -> tuple[list, list]:
    """4s tepe/diplerini ATR/2 içinde kümele; dokunma sayısına göre en güçlü destek/dirençler."""
    tepe, dip = salinimlar(m[-180:])
    noktalar = sorted(p for _, p in tepe + dip)
    kumeler: list[list[float]] = []
    for p in noktalar:
        if kumeler and p - kumeler[-1][-1] <= atr * 0.5:
            kumeler[-1].append(p)
        else:
            kumeler.append([p])
    bolge = [(sum(k) / len(k), len(k)) for k in kumeler]
    destek = sorted([b for b in bolge if b[0] < fiyat], key=lambda b: -b[0])[:adet]
    direnc = sorted([b for b in bolge if b[0] > fiyat], key=lambda b: b[0])[:adet]
    return destek, direnc


def pivotlar(gunluk: list[dict]) -> dict:
    d = gunluk[-1]  # son KAPANMIŞ gün
    p = (d["h"] + d["l"] + d["c"]) / 3
    return {"P": p, "R1": 2 * p - d["l"], "S1": 2 * p - d["h"], "R2": p + (d["h"] - d["l"]),
            "S2": p - (d["h"] - d["l"]), "dun_yuksek": d["h"], "dun_dusuk": d["l"]}


def fibonacci(m: list[dict], yon: int) -> dict:
    """Son 60 mumun en büyük salınımının geri çekilme seviyeleri."""
    parca = m[-60:]
    hi_i = max(range(len(parca)), key=lambda i: parca[i]["h"])
    lo_i = min(range(len(parca)), key=lambda i: parca[i]["l"])
    hi, lo = parca[hi_i]["h"], parca[lo_i]["l"]
    yukari = lo_i < hi_i  # dipten tepeye hareket
    fark = hi - lo
    if yukari:
        return {"yon": "yukarı", "382": hi - 0.382 * fark, "500": hi - 0.5 * fark, "618": hi - 0.618 * fark, "hi": hi, "lo": lo}
    return {"yon": "aşağı", "382": lo + 0.382 * fark, "500": lo + 0.5 * fark, "618": lo + 0.618 * fark, "hi": hi, "lo": lo}


def mum_formasyonu(m: list[dict]) -> str | None:
    a, b = m[-2], m[-1]
    govde = abs(b["c"] - b["o"])
    aralik = b["h"] - b["l"] or 1e-12
    ust_fitil = b["h"] - max(b["o"], b["c"])
    alt_fitil = min(b["o"], b["c"]) - b["l"]
    if b["c"] > b["o"] and a["c"] < a["o"] and b["c"] >= a["o"] and b["o"] <= a["c"]:
        return "🟢 yükseliş yutan mum"
    if b["c"] < b["o"] and a["c"] > a["o"] and b["c"] <= a["o"] and b["o"] >= a["c"]:
        return "🔴 düşüş yutan mum"
    if alt_fitil > 2 * govde and ust_fitil < govde:
        return "🟢 çekiç (alt fitil, alıcı tepkisi)"
    if ust_fitil > 2 * govde and alt_fitil < govde:
        return "🔴 kayan yıldız (üst fitil, satıcı tepkisi)"
    if govde < aralik * 0.1:
        return "⚪ doji (kararsızlık)"
    if b["h"] < a["h"] and b["l"] > a["l"]:
        return "⚪ iç mum (sıkışma)"
    return None


def rsi_uyumsuzluk(m: list[dict]) -> str | None:
    c = [x["c"] for x in m]
    rs = g.rsi(c)
    tepe, dip = salinimlar(m[-80:])
    ofs = len(m) - 80 if len(m) > 80 else 0
    if len(tepe) >= 2:
        (i1, p1), (i2, p2) = tepe[-2], tepe[-1]
        if p2 > p1 and rs[i2 + ofs] and rs[i1 + ofs] and rs[i2 + ofs] < rs[i1 + ofs]:
            return "🔴 negatif uyumsuzluk (fiyat yeni tepe, RSI düşük) — yükseliş zayıflıyor olabilir"
    if len(dip) >= 2:
        (i1, p1), (i2, p2) = dip[-2], dip[-1]
        if p2 < p1 and rs[i2 + ofs] and rs[i1 + ofs] and rs[i2 + ofs] > rs[i1 + ofs]:
            return "🟢 pozitif uyumsuzluk (fiyat yeni dip, RSI yüksek) — düşüş zayıflıyor olabilir"
    return None


def yuvarlak_rakam(fiyat: float) -> float:
    adim = 10 ** (len(str(int(fiyat))) - 2) if fiyat >= 100 else (0.01 if fiyat < 2 else 1.0)
    if fiyat < 2:
        adim = 0.01 if fiyat > 0.5 else 0.001
    return round(fiyat / adim) * adim


# ================================================================ takvim ve seans

_TAKVIM: dict = {"zaman": None, "veri": []}


def takvim(paralar: set[str], saat: int = 48) -> list[dict]:
    """Önümüzdeki 'saat' içindeki yüksek/orta etkili olaylar (ForexFactory haftalık JSON, 1 saat önbellek)."""
    simdi = datetime.now(timezone.utc)
    if not _TAKVIM["zaman"] or simdi - _TAKVIM["zaman"] > timedelta(hours=1):
        try:
            req = urllib.request.Request("https://nfs.faireconomy.media/ff_calendar_thisweek.json",
                                         headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20, context=SSL_CTX) as r:
                _TAKVIM.update(zaman=simdi, veri=json.load(r))
        except Exception:
            return []
    out = []
    for e in _TAKVIM["veri"]:
        if e.get("impact") not in ("High", "Medium") or (e.get("country") not in paralar and e.get("country") != "All"):
            continue
        try:
            z = datetime.fromisoformat(e["date"])
        except (KeyError, ValueError):
            continue
        if simdi - timedelta(hours=1) <= z <= simdi + timedelta(hours=saat):
            out.append({**e, "zaman": z})
    return sorted(out, key=lambda e: e["zaman"])


def seans(simdi: datetime | None = None) -> str:
    saat = (simdi or datetime.now(timezone.utc)).hour
    acik = []
    if 0 <= saat < 9:
        acik.append("Asya (Tokyo)")
    if 7 <= saat < 16:
        acik.append("Londra")
    if 12 <= saat < 21:
        acik.append("New York")
    if not acik:
        return "seanslar arası (düşük likidite)"
    return " + ".join(acik) + (" — en likit saatler" if len(acik) > 1 else "")


# ================================================================ senaryo

def analiz(gunluk: list[dict], dort: list[dict], saatlik: list[dict]) -> dict:
    tg, t4, t1 = trend(gunluk), trend(dort), trend(saatlik)
    fiyat = saatlik[-1]["c"]
    atr4 = g.atr([x["h"] for x in dort], [x["l"] for x in dort], [x["c"] for x in dort])[-1]
    destek, direnc = seviye_bolgeleri(dort, atr4, fiyat)
    # uyum puanı: günlük ×2 (ana trend) + 4s + 1s; RSI aşırı bölgedeyse o yönde -1
    uyum = 2 * tg["yon"] + t4["yon"] + t1["yon"]
    if t1["rsi"] and t1["rsi"] > 75 and uyum > 0:
        uyum -= 1
    if t1["rsi"] and t1["rsi"] < 25 and uyum < 0:
        uyum += 1
    egilim = 1 if uyum >= 3 else -1 if uyum <= -3 else 0
    senaryo = None
    if egilim:
        # stop: en yakın GÜÇLÜ (≥2 dokunuş) yapı seviyesinin ötesi, ama en az 1×ATR(4s) uzakta (gürültü payı)
        if egilim == 1:
            guclu = [b for b in destek if b[1] >= 2] or destek
            yapi_stop = (guclu[0][0] - 0.25 * atr4) if guclu else fiyat - 1.5 * atr4
            stop_seviye = min(yapi_stop, fiyat - atr4)
            seviyeler = [b[0] for b in direnc]
        else:
            guclu = [b for b in direnc if b[1] >= 2] or direnc
            yapi_stop = (guclu[0][0] + 0.25 * atr4) if guclu else fiyat + 1.5 * atr4
            stop_seviye = max(yapi_stop, fiyat + atr4)
            seviyeler = [b[0] for b in destek]
        risk = abs(fiyat - stop_seviye)
        # hedef 1: en az 1R ötedeki ilk seviye, yoksa 1.5R; hedef 2: en az 2R ve hedef 1'in ötesi
        uygun = [lv for lv in seviyeler if (lv - fiyat) * egilim >= risk]
        hedef1 = uygun[0] if uygun else fiyat + egilim * 1.5 * risk
        hedef2 = fiyat + egilim * max(2 * risk, abs(hedef1 - fiyat) * 1.5)
        senaryo = {"yon": egilim, "giris": fiyat, "stop": stop_seviye, "hedef1": hedef1, "hedef2": hedef2,
                   "risk_yuzde": risk / fiyat, "rr1": abs(hedef1 - fiyat) / risk if risk else 0,
                   "rr2": abs(hedef2 - fiyat) / risk if risk else 0}
    senaryolar = {"long": yon_senaryosu(1, fiyat, destek, direnc, atr4, egilim == 1),
                  "short": yon_senaryosu(-1, fiyat, destek, direnc, atr4, egilim == -1)}
    return {"fiyat": fiyat, "gunluk": tg, "dort": t4, "saatlik": t1, "uyum": uyum, "egilim": egilim,
            "senaryolar": senaryolar,
            "destek": destek, "direnc": direnc, "pivot": pivotlar(gunluk), "fib": fibonacci(dort, t4["yon"]),
            "mum4": mum_formasyonu(dort), "mum1g": mum_formasyonu(gunluk), "uyumsuzluk": rsi_uyumsuzluk(dort),
            "atr4": atr4, "yuvarlak": yuvarlak_rakam(fiyat), "senaryo": senaryo}


def yon_senaryosu(yon: int, fiyat: float, destek: list, direnc: list, atr4: float, aktif: bool) -> dict:
    """Her zaman iki yön için senaryo (profesyonel 'iki taraflı plan').
    aktif: zaman dilimleri bu yönde uyumlu → giriş şimdi. Değilse giriş = tetik seviyesi
    (long: ilk direncin üstünde 4s kapanış; short: ilk desteğin altında 4s kapanış)."""
    if yon == 1:
        tetik = None if aktif or not direnc else direnc[0][0]
        giris = fiyat if tetik is None else max(tetik, fiyat)
        guclu = [b for b in destek if b[1] >= 2] or destek
        yapi_stop = (guclu[0][0] - 0.25 * atr4) if guclu else giris - 1.5 * atr4
        stop = max(min(yapi_stop, giris - atr4), giris - 3 * atr4)  # en az 1, en fazla 3 ATR
        seviyeler = [b[0] for b in direnc]
    else:
        tetik = None if aktif or not destek else destek[0][0]
        giris = fiyat if tetik is None else min(tetik, fiyat)
        guclu = [b for b in direnc if b[1] >= 2] or direnc
        yapi_stop = (guclu[0][0] + 0.25 * atr4) if guclu else giris + 1.5 * atr4
        stop = min(max(yapi_stop, giris + atr4), giris + 3 * atr4)
        seviyeler = [b[0] for b in destek]
    risk = abs(giris - stop)
    uygun = [lv for lv in seviyeler if (lv - giris) * yon >= risk]
    hedef1 = uygun[0] if uygun else giris + yon * 1.5 * risk
    hedef2 = giris + yon * max(2 * risk, abs(hedef1 - giris) * 1.5)
    return {"yon": yon, "aktif": aktif, "tetik": tetik, "giris": giris, "stop": stop, "hedef1": hedef1,
            "hedef2": hedef2, "risk_yuzde": risk / giris if giris else 0,
            "rr1": abs(hedef1 - giris) / risk if risk else 0, "rr2": abs(hedef2 - giris) / risk if risk else 0}


def egilim_serisi(m: list[dict]) -> list[int]:
    """Geçmiş test için: tek zaman diliminde her mum için trend yönü (SMA200 + SMA50 eğimi + yapı)."""
    out = [0] * len(m)
    for i in range(220, len(m)):
        out[i] = trend(m[max(0, i - 260):i + 1])["yon"]
    return out


# ================================================================ grafik

def kisa_grafik_url(cfg: dict, genislik: int = 800, yukseklik: int = 450) -> str | None:
    """quickchart.io'ya grafik ayarını gönderir, Telegram'a verilecek kısa resim linkini döndürür."""
    govde = json.dumps({"chart": cfg, "version": "3", "width": genislik, "height": yukseklik,
                        "backgroundColor": "white"}).encode()
    req = urllib.request.Request("https://quickchart.io/chart/create", data=govde,
                                 headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=SSL_CTX) as r:
            return json.load(r).get("url")
    except Exception:
        return None


def mum_grafigi(dort: list[dict], a: dict, baslik: str, mum_sayisi: int = 70) -> str | None:
    """Profesyonel 4 saatlik grafik: mumlar, SMA20/50, destek/direnç, son fiyat; senaryo varsa
    girişten sağa doğru risk (kırmızı) ve ödül (yeşil) kutuları; yoksa iki tarafın tetikleri.
    Her çizginin üzerinde fiyat etiketi."""
    m = dort[-mum_sayisi:]
    ref = m[-1]["c"]
    hassas = 6 if ref < 1 else 5 if ref < 10 else 3 if ref < 1000 else 1
    yuv = lambda v: round(v, hassas)
    adim = 4 * 3600 * 1000
    xs = [int(x["t"].timestamp() * 1000) for x in m]
    bas, son = xs[0], xs[-1]
    gelecek = son + 14 * adim  # sağda senaryo alanı
    c_tum = [x["c"] for x in dort]
    s20, s50 = g.sma(c_tum, 20)[-len(m):], g.sma(c_tum, 50)[-len(m):]

    setler = [{"label": "4s mum", "data": [{"x": x, "o": yuv(k["o"]), "h": yuv(k["h"]), "l": yuv(k["l"]), "c": yuv(k["c"])}
                                         for x, k in zip(xs, m)]},
              {"type": "line", "label": "SMA20", "data": [{"x": x, "y": yuv(v)} for x, v in zip(xs, s20) if v],
               "borderColor": "#f39c12", "borderWidth": 1.5, "pointRadius": 0},
              {"type": "line", "label": "SMA50", "data": [{"x": x, "y": yuv(v)} for x, v in zip(xs, s50) if v],
               "borderColor": "#2980b9", "borderWidth": 1.5, "pointRadius": 0}]
    notlar: dict = {}

    def cizgi(ad, y, renk, yazi, kesik=(6, 4), kalinlik=2, x0=bas, x1=gelecek):
        notlar[ad] = {"type": "line", "xMin": x0, "xMax": x1, "yMin": y, "yMax": y, "borderColor": renk,
                      "borderWidth": kalinlik, "borderDash": list(kesik),
                      "label": {"display": True, "enabled": True, "content": f"{yazi} {yuv(y)}", "position": "end",
                                "backgroundColor": renk, "color": "white", "font": {"size": 11}}}

    def kutu(ad, y0, y1, renk):
        notlar[ad] = {"type": "box", "xMin": son, "xMax": gelecek, "yMin": min(y0, y1), "yMax": max(y0, y1),
                      "backgroundColor": renk, "borderWidth": 0}

    yakin = 0.4 * (a.get("atr4") or 0)  # giriş/son fiyata bu kadar yakın seviye etiketi gizlenir (üst üste binmesin)
    referanslar = [ref] + ([a["senaryo"]["giris"]] if a.get("senaryo") else [])
    seviye = lambda lv: all(abs(lv - r_) > yakin for r_ in referanslar)
    for i, (lv, n) in enumerate([b for b in a["direnc"] if seviye(b[0])][:2]):
        cizgi(f"r{i}", lv, "#e67e22", f"Direnç ({n}x)", (3, 3), 1)
    for i, (lv, n) in enumerate([b for b in a["destek"] if seviye(b[0])][:2]):
        cizgi(f"s{i}", lv, "#3498db", f"Destek ({n}x)", (3, 3), 1)
    cizgi("fiyat", ref, "#555555", "Son", (1, 2), 1)
    sc = a.get("senaryo")
    if sc:
        kutu("risk", sc["giris"], sc["stop"], "rgba(214,59,59,0.16)")
        kutu("odul", sc["giris"], sc["hedef2"], "rgba(46,158,68,0.14)")
        cizgi("stop", sc["stop"], "#c0392b", "Stop", (6, 4), 2, son, gelecek)
        cizgi("h1", sc["hedef1"], "#27ae60", "Hedef 1", (6, 4), 2, son, gelecek)
        cizgi("h2", sc["hedef2"], "#1e8449", "Hedef 2", (2, 2), 2, son, gelecek)
        cizgi("giris", sc["giris"], "#2c3e50", "Giriş", (1, 0), 2, son, gelecek)
    else:
        iki = a.get("senaryolar", {})
        if iki.get("long", {}).get("tetik"):
            cizgi("lt", iki["long"]["tetik"], "#27ae60", "LONG üstünde", (8, 3), 2)
        if iki.get("short", {}).get("tetik"):
            cizgi("st", iki["short"]["tetik"], "#8e44ad", "SHORT altında", (8, 3), 2)
    ys = [k["l"] for k in m] + [k["h"] for k in m] + [v["yMin"] for v in notlar.values()] + [v["yMax"] for v in notlar.values()]
    pay = (max(ys) - min(ys)) * 0.04
    cfg = {"type": "candlestick", "data": {"datasets": setler},
           "options": {"plugins": {"legend": {"position": "bottom"}, "title": {"display": True, "text": baslik, "font": {"size": 15}},
                                   "annotation": {"annotations": notlar}},
                       "scales": {"x": {"min": bas, "max": gelecek},
                                  "y": {"min": yuv(min(ys) - pay), "max": yuv(max(ys) + pay), "position": "right"}}}}
    return kisa_grafik_url(cfg, 900, 520)


def analiz_grafigi(gunluk: list[dict], baslik: str, bant68: tuple, bant95: tuple) -> str | None:
    """1 yıllık günlük kapanış + SMA50/200 + sağda 1 aylık istatistiksel fiyat bandı (yön tahmini değil)."""
    m = gunluk[-260:]
    c_tum = [x["c"] for x in gunluk]
    s50, s200 = g.sma(c_tum, 50)[-len(m):], g.sma(c_tum, 200)[-len(m):]
    ref = m[-1]["c"]
    hassas = 6 if ref < 1 else 5 if ref < 10 else 3 if ref < 1000 else 1
    yuv = lambda v: round(v, hassas)
    xs = [int(x["t"].timestamp() * 1000) for x in m]
    son, gelecek = xs[-1], xs[-1] + 30 * 86400 * 1000
    setler = [
        {"type": "line", "label": "Kapanış", "data": [{"x": x, "y": yuv(k["c"])} for x, k in zip(xs, m)],
         "borderColor": "#2c3e50", "borderWidth": 2, "pointRadius": 0},
        {"type": "line", "label": "SMA50", "data": [{"x": x, "y": yuv(v)} for x, v in zip(xs, s50) if v],
         "borderColor": "#f39c12", "borderWidth": 1.5, "pointRadius": 0},
        {"type": "line", "label": "SMA200", "data": [{"x": x, "y": yuv(v)} for x, v in zip(xs, s200) if v],
         "borderColor": "#2980b9", "borderWidth": 1.5, "pointRadius": 0},
    ]
    etiket = lambda yazi, renk: {"display": True, "enabled": True, "content": yazi, "position": "end",
                                 "backgroundColor": renk, "color": "white", "font": {"size": 11}}
    notlar = {
        "b95": {"type": "box", "xMin": son, "xMax": gelecek, "yMin": bant95[0], "yMax": bant95[1],
                "backgroundColor": "rgba(52,152,219,0.10)", "borderWidth": 0},
        "b68": {"type": "box", "xMin": son, "xMax": gelecek, "yMin": bant68[0], "yMax": bant68[1],
                "backgroundColor": "rgba(52,152,219,0.22)", "borderWidth": 0},
        "ust": {"type": "line", "xMin": son, "xMax": gelecek, "yMin": bant68[1], "yMax": bant68[1], "borderWidth": 0,
                "label": etiket(f"%68 üst {yuv(bant68[1])}", "#2980b9")},
        "alt": {"type": "line", "xMin": son, "xMax": gelecek, "yMin": bant68[0], "yMax": bant68[0], "borderWidth": 0,
                "label": etiket(f"%68 alt {yuv(bant68[0])}", "#2980b9")},
        "son": {"type": "line", "xMin": xs[0], "xMax": gelecek, "yMin": ref, "yMax": ref, "borderColor": "#555",
                "borderWidth": 1, "borderDash": [1, 2], "label": etiket(f"Son {yuv(ref)}", "#555555")},
    }
    ys = [k["c"] for k in m] + list(bant95)
    pay = (max(ys) - min(ys)) * 0.04
    cfg = {"type": "line", "data": {"datasets": setler},
           "options": {"plugins": {"legend": {"position": "bottom"}, "title": {"display": True, "text": baslik, "font": {"size": 15}},
                                   "annotation": {"annotations": notlar}},
                       "scales": {"x": {"type": "time", "min": xs[0], "max": gelecek},
                                  "y": {"min": yuv(min(ys) - pay), "max": yuv(max(ys) + pay), "position": "right"}}}}
    return kisa_grafik_url(cfg, 900, 520)
