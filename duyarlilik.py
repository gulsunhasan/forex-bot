"""
Piyasa duyarlılığı — saf Python, anahtar gerektirmez. Her kaynak ayrı denenir; erişilemeyen
kaynak sessizce atlanır (bot tek bir kaynak yüzünden çökmez).

  • Korku/Açgözlülük endeksi (alternative.me): 0 aşırı korku … 100 aşırı açgözlülük
  • Kripto toplam piyasa değeri ve BTC hakimiyeti (CoinGecko /global)
  • Vadeli fonlama oranları (kaynaklar.fonlama_orani: Binance → OKX)

Bunlar yön sinyali DEĞİLDİR; piyasanın ruh halini gösterir. Aşırı korku tarihsel olarak
çoğu zaman dip bölgelerine, aşırı açgözlülük tepe bölgelerine denk gelmiştir, ama zamanlaması
güvenilir değildir.
"""
from __future__ import annotations

import kaynaklar

FNG_TR = {"Extreme Fear": "Aşırı korku", "Fear": "Korku", "Neutral": "Nötr",
          "Greed": "Açgözlülük", "Extreme Greed": "Aşırı açgözlülük"}


def korku_endeksi() -> dict | None:
    try:
        d = kaynaklar._json("https://api.alternative.me/fng/?limit=8", timeout=15)["data"]
        bugun, dun, hafta = d[0], d[1], d[min(7, len(d) - 1)]
        return {"deger": int(bugun["value"]), "durum": FNG_TR.get(bugun["value_classification"], bugun["value_classification"]),
                "dun": int(dun["value"]), "hafta": int(hafta["value"])}
    except Exception:
        return None


def kripto_genel() -> dict | None:
    try:
        d = kaynaklar._json("https://api.coingecko.com/api/v3/global", timeout=15)["data"]
        return {"toplam": d["total_market_cap"]["usd"], "degisim_24s": d.get("market_cap_change_percentage_24h_usd"),
                "btc_hakimiyet": d["market_cap_percentage"].get("btc"),
                "eth_hakimiyet": d["market_cap_percentage"].get("eth")}
    except Exception:
        return None


def fonlamalar(coinler=("BTC", "ETH", "SOL")) -> dict:
    out = {}
    for c in coinler:
        try:
            r = kaynaklar.fonlama_orani(c)
            if r:
                out[c] = r[0]
        except Exception:
            continue
    return out


def _ibre(deger: int) -> str:
    dolu = round(deger / 10)
    return "🟥" * min(dolu, 2) + "🟧" * max(0, min(dolu, 4) - 2) + "🟨" * max(0, min(dolu, 6) - 4) \
        + "🟩" * max(0, dolu - 6) + "⬜" * (10 - dolu)


def mesaj(vix: float | None = None) -> str:
    sat = ["🌡 PİYASA DUYARLILIĞI", ""]
    f = korku_endeksi()
    if f:
        sat += [f"😨 Korku/Açgözlülük: {f['deger']}/100 — {f['durum']}",
                f"   {_ibre(f['deger'])}",
                f"   dün {f['dun']} • 1 hafta önce {f['hafta']}"]
        if f["deger"] <= 25:
            sat.append("   Aşırı korku: geçmişte çoğu zaman dip bölgelerine yakın oldu, ama dip ne zaman gelir belli değil.")
        elif f["deger"] >= 75:
            sat.append("   Aşırı açgözlülük: geçmişte çoğu zaman tepe bölgelerine yakın oldu; stoplar sıkı olsun.")
    else:
        sat.append("😨 Korku/Açgözlülük: şu an alınamadı")
    g = kripto_genel()
    if g:
        degisim = f" ({g['degisim_24s']:+.1f}% 24s)" if g.get("degisim_24s") is not None else ""
        sat += ["", f"₿ Kripto toplam değer: {g['toplam'] / 1e12:.2f} trilyon ${degisim}",
                f"   BTC hakimiyeti %{g['btc_hakimiyet']:.1f} • ETH %{g['eth_hakimiyet']:.1f}",
                "   BTC hakimiyeti yükselirken altcoinler genelde BTC'den zayıf kalır."]
    fn = fonlamalar()
    if fn:
        parca = [f"{c} %{o * 100:.4f}" for c, o in fn.items()]
        sat += ["", "💸 Vadeli fonlama (8 saatlik): " + " • ".join(parca)]
        ort = sum(fn.values()) / len(fn)
        if ort > 0.0003:
            sat.append("   Yüksek pozitif: kaldıraçlı long'lar kalabalık, ani düşüşte zincirleme likidasyon riski.")
        elif ort < 0:
            sat.append("   Negatif: short'lar ödüyor, piyasa kötümser; ani yükselişte short sıkışması olabilir.")
        else:
            sat.append("   Normal seviyede: kaldıraç tarafında aşırılık yok.")
    if vix is not None:
        sat += ["", f"📉 VIX (ABD korku endeksi): {vix:.1f}"
                + (" — yüksek, borsada gerginlik var" if vix >= 25 else " — sakin" if vix < 16 else " — normal")]
    sat += ["", "Bunlar yön sinyali değil, piyasanın ruh hali. Bot kuralları bunlara göre değişmez."]
    return "\n".join(sat)


def kisa_ozet() -> str:
    """Günlük özete tek satır."""
    f = korku_endeksi()
    g = kripto_genel()
    parca = []
    if f:
        parca.append(f"Korku/Açgözlülük {f['deger']} ({f['durum']})")
    if g and g.get("btc_hakimiyet"):
        parca.append(f"BTC hakimiyeti %{g['btc_hakimiyet']:.1f}")
    return ("🌡 " + " • ".join(parca)) if parca else ""
