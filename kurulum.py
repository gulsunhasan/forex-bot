"""
Kurulum sihirbazı — botu yeni bir telefona/tablete (ya da başka birine) kurmak için.
Saf Python. Çalıştır:  python kurulum.py

1. Telegram'da @BotFather → /newbot ile KENDİ botunu oluştur, token'ı kopyala.
2. Bu sihirbaz token'ı sorar, denetler, senden bota /start yazmanı ister,
   chat ID'ni kendisi bulur, ~/.forexbot.env dosyasına yazar (chmod 600) ve deneme mesajı yollar.

Token yalnızca bu cihazdaki ~/.forexbot.env dosyasına yazılır; GitHub'a gitmez.
Aynı token ile iki cihazda bot çalışırsa komutlar karışır: herkes kendi botunu oluşturmalı.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

try:
    import certifi
    SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CTX = ssl.create_default_context()

ENV = Path.home() / ".forexbot.env"


def api(token: str, metod: str, params: dict | None = None) -> dict:
    url = f"https://api.telegram.org/bot{token}/{metod}"
    veri = urllib.parse.urlencode(params).encode() if params else None
    with urllib.request.urlopen(url, veri, timeout=40, context=SSL_CTX) as r:
        return json.load(r)


def env_yaz(degerler: dict[str, str]) -> None:
    satirlar = ENV.read_text().splitlines() if ENV.exists() else []
    satirlar = [x for x in satirlar if not any(x.strip().startswith(f"export {d}=") for d in degerler)]
    satirlar += [f'export {d}="{v}"' for d, v in degerler.items()]
    ENV.write_text("\n".join(satirlar) + "\n")
    os.chmod(ENV, 0o600)


def main() -> int:
    print("=== Sinyal botu kurulum sihirbazı ===\n")
    print("1) Telegram'da @BotFather'a /newbot yaz, botuna isim ver, verdiği TOKEN'ı kopyala.")
    print("   (Başkasının botunun token'ını KULLANMA: iki cihaz aynı botu dinlerse komutlar karışır.)\n")
    token = getpass.getpass("Token'ı yapıştır (ekranda görünmez) ve Enter'a bas: ").strip()
    if not re.fullmatch(r"\d{6,12}:[A-Za-z0-9_-]{30,50}", token):
        print("❗ Bu bir bot token'ına benzemiyor (örnek biçim: 123456789:AAH...). Tekrar dene.")
        return 1
    try:
        ben = api(token, "getMe")["result"]
    except Exception as e:
        print(f"❗ Token çalışmadı ({type(e).__name__}). BotFather'dan doğru kopyaladığından emin ol.")
        return 1
    ad = ben.get("username", "")
    print(f"✅ Token geçerli: @{ad}\n")
    try:
        api(token, "deleteWebhook")
    except Exception:
        pass

    print(f"2) Şimdi Telegram'da @{ad} botunu aç ve /start yaz.")
    print("   Bekliyorum (en çok 3 dakika)...")
    chat_id, son = None, 0
    bitis = time.time() + 180
    while time.time() < bitis and not chat_id:
        try:
            r = api(token, "getUpdates", {"timeout": 25, "offset": son + 1})
        except Exception as e:
            if "409" in str(e):
                print("❗ Bu bot başka bir yerde zaten çalışıyor (409). Önce oradaki botu durdur: ./durdur.sh")
                return 1
            time.sleep(3)
            continue
        for u in r.get("result", []):
            son = max(son, u["update_id"])
            m = u.get("message") or u.get("edited_message") or {}
            if m.get("chat", {}).get("type") == "private":
                chat_id = str(m["chat"]["id"])
                kim = m["chat"].get("first_name", "")
    if not chat_id:
        print("❗ Mesaj gelmedi. Bota /start yazdığından emin ol ve sihirbazı yeniden çalıştır.")
        return 1
    try:
        api(token, "getUpdates", {"offset": son + 1, "timeout": 0})  # /start bot açılınca tekrar işlenmesin
    except Exception:
        pass
    env_yaz({"TELEGRAM_TOKEN": token, "TELEGRAM_CHAT_ID": chat_id})
    print(f"✅ Chat ID bulundu ({kim}). Bilgiler {ENV} dosyasına kaydedildi (yalnızca bu cihazda).\n")
    try:
        api(token, "sendMessage", {"chat_id": chat_id, "text": "✅ Kurulum tamam! Bot bu sohbete mesaj atabiliyor.\n"
                                   "Başlatmak için terminalde: ./baslat.sh"})
        print("✅ Telegram'a deneme mesajı gönderildi.")
    except Exception as e:
        print(f"⚠️ Deneme mesajı gönderilemedi ({type(e).__name__}).")
    print("\n3) Botu başlat:\n   ./baslat.sh\n")
    print("Yapay zekâ (ücretsiz Gemini) için bot açıldıktan sonra Telegram'da /anahtar yaz.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nİptal edildi.")
        sys.exit(1)
