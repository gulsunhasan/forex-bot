"""
Yapay zekâ bağlantısı — saf Python, standart kütüphane ile ham HTTP.
(Proje kuralı: tablette ek paket yok; bu yüzden resmi SDK'lar yerine urllib kullanılır.)

Sağlayıcılar (~/.forexbot.env içinde hangisinin anahtarı varsa; Telegram'dan /yzsec ile seçilir):
  claude  ANTHROPIC_API_KEY → Claude (ücretli, web araması). YZ_MODEL, YZ_WEB=0
  grok    XAI_API_KEY       → xAI Grok (ücretli, web + X/Twitter araması). GROK_MODEL
  gemini  GEMINI_API_KEY    → Google Gemini ücretsiz katman (web araması yok; veriler
                              Google tarafından ürün geliştirmede kullanılabilir). GEMINI_MODEL
  hiçbiri                   → sor() None döner; bot kural tabanlı yorumunu yazar (ücretsiz).
Seçim yoksa sıra: claude → grok → gemini.

Model bot verisini (sinyaller, haber başlıkları) bağlam olarak alır ve Telegram'a
sığacak kısa, Türkçe bir yanıt verir. İşlem açmaz.
"""
from __future__ import annotations

import json
import time
import os
import ssl
import urllib.error
import urllib.request

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()

API_URL = "https://api.anthropic.com/v1/messages"
API_SURUM = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAKS_DEVAM = 3  # web araması uzun sürerse (pause_turn) en fazla bu kadar devam

SISTEM = """Sen bir Telegram sinyal botunun içindeki piyasa analiz asistanısın. Kullanıcı Türkçe yazar ve telefondan okur.

Bot ne yapar: kripto, forex, borsa endeksleri ve altın için fiyatları izler, trend kurallarıyla sinyal üretir; işlem açmaz, kararı kullanıcı verir. Sana botun güncel verisi ve son haber başlıkları bağlam olarak verilir. Bağlamdaki rakamlar botun hesaplamasıdır; kendi tahminin gibi sunma.

Botun geçmiş testlerinden bilinenler (bunlarla çelişen iddialarda bulunma):
- Kripto uzun ve orta vade trend kuralları test dönemlerinin hepsinde kârlıydı; kısa vade zayıftı.
- Forex kurallarının hiçbirinde kanıtlanmış avantaj yok.
- Borsa endekslerinde trend kuralları al-tuttan az kazandırdı, sadece düşüşleri azalttı.
- Kaldıraç düşüşleri büyüttü; 3x ve üstü bazı coinlerde hesabı sıfırladı. İsabet oranları %20–50; %100'e yakın başarılı sistem yoktur.

Kurallar:
- Kişisel yatırım tavsiyesi verme: "şunu al/sat" deme, kullanıcının parasıyla ilgili karar verme. Durumu, riskleri ve senaryoları anlat; kararı kullanıcıya bırak.
- Belirsizliği açıkça söyle. Geleceği bilen biri gibi konuşma; fiyat hedefi uydurma.
- Haber ve siyasetçi işlemleri için (aracın varsa) web araması yapabilirsin. Bulduğun bilginin tarihini ve kaynağını kısaca belirt; bulamadıysan bulamadığını söyle, uydurma. ABD Kongre üyelerinin işlem bildirimleri genellikle 30–45 gün gecikmeli yayımlanır; bunu hatırlat.
- Yanıt düz metin olsun (Markdown, tablo, ** kullanma), en fazla yaklaşık 1500 karakter. Kısa paragraflar veya • ile maddeler kullan."""


GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_YEDEK_MODEL = "gemini-3.5-flash-lite"


GROK_URL = "https://api.x.ai/v1/responses"
ANAHTARLAR = {"claude": ("ANTHROPIC_API_KEY",), "grok": ("XAI_API_KEY", "GROK_API_KEY"), "gemini": ("GEMINI_API_KEY",)}
AD = {"claude": "Claude (ücretli, web araması)", "grok": "Grok (ücretli, web + X araması)",
      "gemini": "Gemini (ücretsiz)", None: "kural tabanlı (ücretsiz)"}


def _anahtar(ad: str) -> str:
    for degisken in ANAHTARLAR[ad]:
        v = os.environ.get(degisken, "").strip()
        if v:
            return v
    return ""


def mevcutlar() -> list[str]:
    return [ad for ad in ("claude", "grok", "gemini") if _anahtar(ad)]


def saglayici(tercih: str | None = None) -> str | None:
    m = mevcutlar()
    if tercih in m:
        return tercih
    return m[0] if m else None


def aktif() -> bool:
    return saglayici() is not None


def saglayici_adi(tercih: str | None = None) -> str:
    return AD[saglayici(tercih)]


def _grok(icerik: str, timeout: int) -> str:
    govde = {"model": os.environ.get("GROK_MODEL", "grok-4.7"), "instructions": SISTEM,
             "input": [{"role": "user", "content": icerik}],
             "tools": [{"type": "web_search"}, {"type": "x_search"}]}
    req = urllib.request.Request(GROK_URL, data=json.dumps(govde).encode(), method="POST",
                                 headers={"content-type": "application/json",
                                          "authorization": f"Bearer {_anahtar('grok')}"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        yanit = json.load(r)
    metin = "\n".join(c.get("text", "") for o in yanit.get("output", []) if o.get("type") == "message"
                      for c in o.get("content", []) if c.get("type") == "output_text").strip().replace("**", "")
    return ("🤖 " + metin) if metin else "🤖 Grok boş yanıt verdi."


def _gemini(icerik: str, timeout: int) -> str:
    sistem = (SISTEM + "\n\nWeb araması yapamazsın: yalnızca sana verilen bot verisine ve haber başlıklarına "
              "dayan. Bilmediğin güncel bir bilgiyi uydurma, bilmediğini söyle.")
    govde = {"systemInstruction": {"parts": [{"text": sistem}]},
             "contents": [{"role": "user", "parts": [{"text": icerik}]}]}
    anahtar = _anahtar("gemini")
    modeller = [os.environ.get("GEMINI_MODEL", "gemini-flash-latest"), GEMINI_YEDEK_MODEL]
    son_hata = None
    for model in dict.fromkeys(modeller):
        yanit = None
        for deneme in range(2):  # yoğunlukta (429/5xx) aynı modeli bir kez daha dene
            req = urllib.request.Request(
                GEMINI_URL.format(model=model), data=json.dumps(govde).encode(), method="POST",
                headers={"content-type": "application/json", "x-goog-api-key": anahtar})
            try:
                with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
                    yanit = json.load(r)
                break
            except urllib.error.HTTPError as e:
                son_hata = e
                if e.code in (429, 500, 502, 503, 504) and deneme == 0:
                    time.sleep(4)
                    continue
                if e.code in (404, 429, 500, 502, 503, 504):  # yoğun ya da ad değişmiş: yedek modele geç
                    break
                raise
        if yanit is None:
            continue
        if yanit.get("promptFeedback", {}).get("blockReason"):
            return "🤖 Gemini bu soruyu yanıtlamadı. Farklı sorup tekrar deneyin."
        parcalar = ((yanit.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        metin = "\n".join(x.get("text", "") for x in parcalar).strip().replace("**", "")
        return ("🤖 " + metin) if metin else "🤖 Gemini boş yanıt verdi."
    raise son_hata


def _istek(govde: dict, timeout: int) -> dict:
    req = urllib.request.Request(
        API_URL, data=json.dumps(govde).encode(), method="POST",
        headers={
            "content-type": "application/json",
            "x-api-key": _anahtar("claude"),
            "anthropic-version": API_SURUM,
            "anthropic-beta": FALLBACK_BETA,
        })
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return json.load(r)


def sor(soru: str, baglam: str = "", timeout: int = 240, tercih: str | None = None) -> str | None:
    """Yapay zekâya sorar, düz metin yanıt döndürür. Anahtar yoksa None (bot kendi yorumunu yazar).
    Hata olursa açıklayıcı bir mesaj döndürür (istisna atmaz)."""
    secilen = saglayici(tercih)
    if not secilen:
        return None
    icerik = (f"Botun güncel verisi:\n{baglam}\n\n" if baglam else "") + f"Soru: {soru}"
    if secilen == "grok":
        try:
            return _grok(icerik, timeout)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                return f"🤖 Grok: anahtar geçersiz veya kredi yok ({e.code}). console.x.ai'den kontrol edin."
            if e.code == 429:
                return "🤖 Grok: istek sınırı aşıldı (429). Biraz sonra tekrar deneyin."
            try:
                ayrinti = str(json.load(e).get("error", ""))[:150]
            except Exception:
                ayrinti = ""
            if "key" in ayrinti.lower():
                return "🤖 Grok: API anahtarı geçersiz. ~/.forexbot.env içindeki XAI_API_KEY'i kontrol edin."
            return f"🤖 Grok hatası ({e.code}): {ayrinti}"
        except Exception as e:
            return f"🤖 Grok'a ulaşılamadı: {type(e).__name__}"
    if secilen == "gemini":
        try:
            return _gemini(icerik, timeout)
        except urllib.error.HTTPError as e:
            if e.code in (400, 403) :
                return f"🤖 Gemini: anahtar veya istek geçersiz ({e.code}). ~/.forexbot.env içindeki GEMINI_API_KEY'i kontrol edin."
            if e.code == 429:
                return "🤖 Gemini ücretsiz kullanım sınırı doldu (429). Biraz sonra tekrar deneyin."
            if e.code in (500, 502, 503, 504):
                return f"🤖 Gemini şu an yoğun ({e.code}), iki model de denendi. Birkaç dakika sonra tekrar deneyin."
            return f"🤖 Gemini hatası ({e.code})."
        except Exception as e:
            return f"🤖 Gemini'ye ulaşılamadı: {type(e).__name__}"
    mesajlar = [{"role": "user", "content": icerik}]
    govde = {
        "model": os.environ.get("YZ_MODEL", "claude-opus-5-5"),
        "max_tokens": 16000,
        "system": SISTEM,
        "output_config": {"effort": "medium"},
        "fallbacks": "default",  # güvenlik sınıflandırıcısı reddederse sunucu yedek modelle dener
        "messages": mesajlar,
    }
    if os.environ.get("YZ_WEB", "1") != "0":
        govde["tools"] = [{"type": "web_search_20260209", "name": "web_search", "max_uses": 5}]
    try:
        for _ in range(MAKS_DEVAM + 1):
            yanit = _istek(govde, timeout)
            if yanit.get("stop_reason") != "pause_turn":
                break
            # Sunucu tarafı arama döngüsü duraksadı: aynı mesajları yanıtla birlikte geri gönder, kaldığı yerden sürer
            govde["messages"] = mesajlar + [{"role": "assistant", "content": yanit["content"]}]
    except urllib.error.HTTPError as e:
        try:
            ayrinti = json.load(e).get("error", {}).get("message", "")
        except Exception:
            ayrinti = ""
        if e.code == 401:
            return "🤖 Yapay zekâ: API anahtarı geçersiz (401). ~/.forexbot.env dosyasını kontrol edin."
        if e.code == 429:
            return "🤖 Yapay zekâ: istek sınırı aşıldı (429). Biraz sonra tekrar deneyin."
        return f"🤖 Yapay zekâ hatası ({e.code}): {ayrinti[:200]}"
    except Exception as e:
        return f"🤖 Yapay zekâya ulaşılamadı: {type(e).__name__}"

    if yanit.get("stop_reason") == "refusal":
        return "🤖 Yapay zekâ bu soruyu yanıtlamadı. Soruyu farklı sorup tekrar deneyin."
    metin = "\n".join(b.get("text", "") for b in yanit.get("content", []) if b.get("type") == "text").strip()
    if yanit.get("stop_reason") == "pause_turn":
        metin += "\n\n(Arama uzun sürdü, yanıt eksik olabilir.)"
    return ("🤖 " + metin) if metin else "🤖 Yapay zekâ boş yanıt verdi."
