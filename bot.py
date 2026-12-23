"""Trendyol kategori sayfalarındaki indirimleri Telegram kanalına gönderir.

  py -3 bot.py --deneme   Fiyatları bir kez okur, Telegram'a bir şey göndermez
  py -3 bot.py --mesaj    Kanala tek bir test mesajı gönderir
  py -3 bot.py --tek      Tek tur çalışır ve kapanır (GitHub Actions bunu kullanır)
  py -3 bot.py            Botu sürekli çalıştırır

Ayarlar ayarlar.env dosyasından okunur; aynı adlı ortam değişkeni varsa o geçerlidir.
"""
import html
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

KLASOR = Path(__file__).resolve().parent
KIMLIK = "FiyatTakipBot/0.1"
SAYFA_ARASI = 4          # saniye
MESAJ_ARASI = 3.5        # Telegram kanal sınırına takılmamak için
ZAM_BEKLEME = 24 * 3600  # yükselen fiyat ancak bu kadar sürerse yeni referans olur
KATEGORI_DESENI = re.compile(r"^https://www\.trendyol\.com/[a-z0-9-]+-x-c\d+(-a\d+-v\d+)?$")


class SiteEngeli(Exception):
    pass


def yaz(metin):
    print(f"[{datetime.now():%d.%m %H:%M:%S}] {metin}", flush=True)


def ayarlari_oku():
    ayar = {}
    dosya = KLASOR / "ayarlar.env"
    satirlar = dosya.read_text(encoding="utf-8-sig").splitlines() if dosya.exists() else []
    for satir in satirlar:
        satir = satir.strip()
        if satir and not satir.startswith("#") and "=" in satir:
            anahtar, deger = satir.split("=", 1)
            ayar[anahtar.strip()] = deger.strip().strip('"')
    for anahtar in ("BOT_TOKEN", "KANAL", "EN_AZ_INDIRIM", "KONTROL_DAKIKA"):
        if os.environ.get(anahtar):
            ayar[anahtar] = os.environ[anahtar].strip()
    return {
        "token": ayar.get("BOT_TOKEN", ""),
        "kanal": ayar.get("KANAL", ""),
        "indirim": float(ayar.get("EN_AZ_INDIRIM", "10").replace(",", ".")),
        "aralik": max(5, float(ayar.get("KONTROL_DAKIKA", "15"))) * 60,
    }


def kategorileri_oku(varsayilan_indirim):
    """Satır biçimi: adres [indirim=3] [enaz=70000]  ->  (adres, indirim, enaz)"""
    liste = []
    for satir in (KLASOR / "kategoriler.txt").read_text(encoding="utf-8-sig").splitlines():
        satir = satir.strip()
        if not satir or satir.startswith("#"):
            continue
        url, *ekler = satir.split()
        try:
            ek = {k: float(v) for k, v in (e.split("=") for e in ekler)}
            if not KATEGORI_DESENI.match(url) or set(ek) - {"indirim", "enaz"}:
                raise ValueError
        except ValueError:
            yaz(f"Atlandı, satır anlaşılamadı: {satir}")
            continue
        liste.append((url, ek.get("indirim", varsayilan_indirim), ek.get("enaz", 0)))
    return liste


# ---------- fiyat okuma ----------

def urunleri_ayikla(sayfa):
    urunler = {}
    for blok in re.findall(
        r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', sayfa, re.S
    ):
        try:
            veri = json.loads(blok)
        except ValueError:
            continue
        if not isinstance(veri, dict) or veri.get("@type") != "ItemList":
            continue
        for oge in veri.get("itemListElement", []):
            try:
                urun = oge["item"]
                teklif = urun["offers"]
                fiyat = float(teklif["price"])
                if fiyat <= 0 or teklif.get("priceCurrency") != "TRY":
                    continue
                urunler[str(urun["sku"])] = {
                    "ad": html.unescape(urun["name"]), "url": urun["url"], "fiyat": fiyat,
                }
            except (KeyError, TypeError, ValueError):
                continue
    return urunler


def kategoriyi_cek(url):
    istek = urllib.request.Request(url, headers={"User-Agent": KIMLIK})
    try:
        with urllib.request.urlopen(istek, timeout=30) as yanit:
            return urunleri_ayikla(yanit.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as hata:
        if hata.code in (401, 403, 429):
            raise SiteEngeli(f"HTTP {hata.code}") from None
        raise


# ---------- fiyat takibi ----------

def veritabani(yol):
    db = sqlite3.connect(yol)
    db.execute(
        "CREATE TABLE IF NOT EXISTS urun (sku TEXT PRIMARY KEY, ad TEXT, url TEXT,"
        " referans REAL, yuksek REAL, yuksek_zaman REAL, son_gorulme REAL)"
    )
    return db


def fiyati_isle(db, sku, urun, simdi, en_az_indirim, gonder, en_az_fiyat=0):
    """Referansa göre yeterli indirim varsa gonder(urun, eski, oran) çağırır.

    Referans, zam ancak 24 saat sürerse yükselir. Böylece fiyatı kısa süre
    şişirip eski haline döndürmek indirim sayılmaz.
    """
    fiyat = urun["fiyat"]
    satir = db.execute(
        "SELECT referans, yuksek, yuksek_zaman, son_gorulme FROM urun WHERE sku=?", (sku,)
    ).fetchone()
    # Alt sınır eski fiyata da bakar: 72.000'den 65.000'e inen telefon elenmez.
    if max(fiyat, satir[0] if satir else 0) < en_az_fiyat:
        return False
    if satir is None:
        db.execute(
            "INSERT INTO urun VALUES (?,?,?,?,NULL,NULL,?)",
            (sku, urun["ad"], urun["url"], fiyat, simdi),
        )
        db.commit()
        return False

    referans, yuksek, yuksek_zaman, son_gorulme = satir
    gonderildi = False
    if fiyat > referans:
        if yuksek_zaman is None or simdi - son_gorulme > ZAM_BEKLEME:
            yuksek, yuksek_zaman = fiyat, simdi
        else:
            yuksek = min(yuksek, fiyat)
            if simdi - yuksek_zaman >= ZAM_BEKLEME:
                referans, yuksek, yuksek_zaman = yuksek, None, None
    else:
        yuksek = yuksek_zaman = None

    oran = (referans - fiyat) / referans * 100
    if oran >= en_az_indirim:
        gonder(urun, referans, oran)  # hata verirse kayıt değişmez, sonraki turda denenir
        referans, gonderildi = fiyat, True

    db.execute(
        "UPDATE urun SET ad=?, url=?, referans=?, yuksek=?, yuksek_zaman=?, son_gorulme=?"
        " WHERE sku=?",
        (urun["ad"], urun["url"], referans, yuksek, yuksek_zaman, simdi, sku),
    )
    db.commit()
    return gonderildi


# ---------- Telegram ----------

def tl(fiyat):
    return f"{fiyat:,.2f}".translate(str.maketrans(",.", ".,")).removesuffix(",00") + " TL"


def mesaj_metni(urun, eski, oran):
    return (
        f"📉 <b>%{int(oran)} indirim</b>\n\n{html.escape(urun['ad'])}\n\n"
        f"<s>{tl(eski)}</s> → <b>{tl(urun['fiyat'])}</b>\n\n"
        f"🛒 <a href=\"{html.escape(urun['url'])}\">Trendyol'da gör</a>\n"
        f"<i>Fiyat {datetime.now():%H:%M} itibarıyladır, değişebilir.</i>"
    )


def telegrama_gonder(ayar, metin):
    govde = json.dumps(
        {"chat_id": ayar["kanal"], "text": metin, "parse_mode": "HTML"}
    ).encode()
    for _ in range(3):
        istek = urllib.request.Request(
            f"https://api.telegram.org/bot{ayar['token']}/sendMessage",
            data=govde, headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(istek, timeout=30):
                time.sleep(MESAJ_ARASI)
                return
        except urllib.error.HTTPError as hata:
            try:
                yanit = json.loads(hata.read())
            except ValueError:
                yanit = {}
            if hata.code == 429:
                time.sleep(yanit.get("parameters", {}).get("retry_after", 30) + 1)
                continue
            raise RuntimeError(
                f"Telegram hatası {hata.code}: {yanit.get('description', '')}"
            ) from None
    raise RuntimeError("Telegram çok fazla mesaj uyarısı veriyor")


# ---------- çalıştırma ----------

def tur(db, kategoriler, gonder):
    gorulen, gonderilen, gonderilemeyen = set(), 0, 0
    for sira, (url, en_az_indirim, en_az_fiyat) in enumerate(kategoriler):
        if sira:
            time.sleep(SAYFA_ARASI)
        ad = url.rsplit("/", 1)[1].split("-x-c")[0]
        try:
            urunler = kategoriyi_cek(url)
        except SiteEngeli:
            raise
        except Exception as hata:
            yaz(f"{ad}: okunamadı ({hata})")
            continue
        yaz(f"{ad}: {len(urunler)} ürün" + ("" if urunler else " - sayfa yapısı değişmiş olabilir"))
        for sku, urun in urunler.items():
            if sku in gorulen:
                continue
            gorulen.add(sku)
            try:
                gonderilen += fiyati_isle(
                    db, sku, urun, time.time(), en_az_indirim, gonder, en_az_fiyat)
            except Exception as hata:
                gonderilemeyen += 1
                yaz(f"Gönderilemedi, sonra yeniden denenecek: {hata}")
    yaz(f"Tur bitti: {len(gorulen)} ürün, {gonderilen} indirim")
    return len(gorulen), gonderilemeyen


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ayar = ayarlari_oku()
    kategoriler = kategorileri_oku(ayar["indirim"])
    if not kategoriler:
        sys.exit("kategoriler.txt içinde geçerli kategori yok.")

    if "--deneme" in sys.argv:
        db = veritabani(KLASOR / "deneme.db")
        tur(db, kategoriler, lambda *a: print(mesaj_metni(*a)))
        return

    if ":" not in ayar["token"] or not ayar["kanal"].startswith(("@", "-100")):
        sys.exit("BOT_TOKEN veya KANAL eksik: ayarlar.env dosyasını"
                 " (GitHub'da BOT_TOKEN secret'ını) doldur.")
    if "--mesaj" in sys.argv:
        try:
            telegrama_gonder(ayar, "✅ Bot kanala bağlandı.")
        except Exception as hata:
            sys.exit(f"Mesaj gönderilemedi: {hata}")
        yaz("Test mesajı gönderildi, kanala bak.")
        return

    db = veritabani(KLASOR / "fiyatlar.db")
    if "--tek" in sys.argv:
        try:
            okunan, gonderilemeyen = tur(db, kategoriler,
                                         lambda *a: telegrama_gonder(ayar, mesaj_metni(*a)))
        except SiteEngeli as hata:
            sys.exit(f"Trendyol isteği reddetti ({hata}).")
        if not okunan:
            sys.exit("Hiç ürün okunamadı.")
        if gonderilemeyen:
            sys.exit(f"{gonderilemeyen} mesaj gönderilemedi.")
        return

    yaz("Bot çalışıyor. Durdurmak için Ctrl+C.")
    bekleme = ayar["aralik"]
    while True:
        try:
            tur(db, kategoriler,
                lambda *a: telegrama_gonder(ayar, mesaj_metni(*a)))
            bekleme = ayar["aralik"]
        except SiteEngeli as hata:
            bekleme = min(bekleme * 2, 6 * 3600)
            yaz(f"Trendyol isteği reddetti ({hata}). {bekleme / 60:.0f} dakika ara veriliyor.")
        time.sleep(bekleme)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Bot durduruldu.")
