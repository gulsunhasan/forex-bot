"""
Yapay zekâ (Claude) bağlantısı — saf Python, standart kütüphane ile ham HTTP.
(Proje kuralı: tablette ek paket yok; bu yüzden resmi SDK yerine urllib kullanılır.)

Anahtar tablette ~/.forexbot.env içinde:  export ANTHROPIC_API_KEY="..."
İsteğe bağlı: YZ_MODEL (varsayılan claude-opus-5-5), YZ_WEB=0 (web aramasını kapatır)

Claude bot verisini (sinyaller, haber başlıkları) bağlam olarak alır, gerekirse
web'de arar ve Telegram'a sığacak kısa, Türkçe bir yanıt verir. İşlem açmaz.
Her soru ücretlidir (model + web araması); /yz yalnızca sizin komutunuzla çalışır.
"""
from __future__ import annotations

import json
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
- Haber ve siyasetçi işlemleri için web araması yapabilirsin. Bulduğun bilginin tarihini ve kaynağını kısaca belirt; bulamadıysan bulamadığını söyle, uydurma. ABD Kongre üyelerinin işlem bildirimleri genellikle 30–45 gün gecikmeli yayımlanır; bunu hatırlat.
- Yanıt düz metin olsun (Markdown, tablo, ** kullanma), en fazla yaklaşık 1500 karakter. Kısa paragraflar veya • ile maddeler kullan."""


def aktif() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def _istek(govde: dict, timeout: int) -> dict:
    req = urllib.request.Request(
        API_URL, data=json.dumps(govde).encode(), method="POST",
        headers={
            "content-type": "application/json",
            "x-api-key": os.environ.get("ANTHROPIC_API_KEY", "").strip(),
            "anthropic-version": API_SURUM,
            "anthropic-beta": FALLBACK_BETA,
        })
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        return json.load(r)


def sor(soru: str, baglam: str = "", timeout: int = 240) -> str:
    """Claude'a sorar, düz metin yanıt döndürür. Hata olursa açıklayıcı bir mesaj döndürür (istisna atmaz)."""
    if not aktif():
        return ("🤖 Yapay zekâ kapalı. Açmak için tablette ~/.forexbot.env dosyasına\n"
                "export ANTHROPIC_API_KEY=\"...\" satırını ekleyip botu yeniden başlatın.\n"
                "Anahtar: console.anthropic.com → API Keys (ücretli).")
    icerik = (f"Botun güncel verisi:\n{baglam}\n\n" if baglam else "") + f"Soru: {soru}"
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
