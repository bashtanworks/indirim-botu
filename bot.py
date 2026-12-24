"""Trendyol, Koton, Mavi, LTB, n11, MediaMarkt, Teknosa ve Vatan Bilgisayar'daki indirimleri Telegram kanalına gönderir.

  py -3 bot.py --deneme   Fiyatları bir kez okur, Telegram'a bir şey göndermez
                          (--deneme www.n11.com yazılırsa yalnızca o siteyi okur)
  py -3 bot.py --mesaj    Kanala tek bir test mesajı gönderir
  py -3 bot.py --tek      Tek tur çalışır ve kapanır (GitHub Actions bunu kullanır)
  py -3 bot.py --sure 5.5 Verilen saat boyunca 10 dakikada bir çalışır ve kapanır (gece.yml)
  py -3 bot.py            Botu sürekli çalıştırır. GitHub'daki bot kendiliğinden çalışıyorsa
                          yalnızca GitHub'ın okuyamadığı sitelere bakar (çift mesaj olmasın)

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
from datetime import datetime, timedelta, timezone
from itertools import zip_longest
from pathlib import Path
from urllib.parse import urljoin, urlsplit

KLASOR = Path(__file__).resolve().parent
KIMLIK = "FiyatTakipBot/0.1"
SAYFA_ARASI = 8          # aynı siteye iki istek arasındaki saniye
SITE_ARASI = {"www.vatanbilgisayar.com": 10}  # robots.txt'te daha uzun ara isteyen siteler
SAYFALAR = {  # site: (sayfa parametresi, okunacak sayfa, dolu bir sayfadaki ürün)
    "www.trendyol.com": ("pi", 3, 36),       # 108 ürün
    "www.koton.com": ("page", 5, 24),        # 120 ürün
    "www.mavi.com": ("page", 5, 24),
    "www.ltbjeans.com": ("pageIndex", 44, 12),  # sıfırdan sayar; erkek sayfasının tamamı 44 sayfa
    "www.mediamarkt.com.tr": ("page", 3, 12),
}   # Vatan'ın robots.txt'i sonraki sayfaları yasaklar, n11 botlara 403 veriyor
IZINLI_SORGU = {("www.koton.com", "attributes_filterable_gender=Erkek"),
                ("www.n11.com", "m=Apple"), ("www.n11.com", "m=Samsung")}
ARKA_SAYFA_DAKIKA = 60   # 2. ve sonraki sayfaların en sık okunma aralığı (dakika= varsa onun en az iki katı)
EK_SAYFA_DAKIKA = 180    # sayfa=8 ile istenen daha arkadaki sayfalar (dakika= varsa onun en az dört katı)
YENI_SAYFA_GECIKMESI = 1.5  # hiç okunmamış sayfa, süresini bu kadar aşmış sayılarak sıraya girer
SITE_SAYFA_SINIRI = 48   # bir turda aynı siteden en çok bu kadar sayfa okunur
ENGEL_BEKLEME = 30 * 60  # isteği reddeden siteye gidilmez; her yeni rette iki katına çıkar
ENGEL_EN_UZUN = 6 * 3600
TUR_MESAJ_SINIRI = 20    # fazlası sonraki tura kalır; büyük kampanyada kanal dolmasın
GITHUB_DEPO = "bashtanworks/indirim-botu"
GITHUB_OKUYAMAZ = {"www.mediamarkt.com.tr", "www.vatanbilgisayar.com", "www.n11.com",
                   "www.mavi.com", "www.ltbjeans.com"}  # son ikisi yurt dışından geleni yabancı sitesine yollar
MESAJ_ARASI = 3.5        # Telegram kanal sınırına takılmamak için
ZAM_BEKLEME = 24 * 3600  # yükselen fiyat ancak bu kadar sürerse yeni referans olur

# alan adı: (görünen ad, izin verilen adres yolu, ürün adresindeki numara)
SITELER = {
    "www.trendyol.com": ("Trendyol", r"/[a-z0-9-]+-x-(b\d+-)?(g\d+-)?c\d+(-a\d+-v\d+)?", r"-p-(\d+)"),
    "www.mediamarkt.com.tr": ("MediaMarkt", r"/tr/category/[a-z0-9-]+-\d+\.html", r"-(\d+)\.html"),
    "www.teknosa.com": ("Teknosa", r"/[a-z0-9-]+-c-\d+", r"-p-(\d+)"),
    "www.vatanbilgisayar.com": ("Vatan Bilgisayar", r"/([a-z0-9-]+/){1,2}", r"/([^/]+)\.html"),
    "www.n11.com": ("n11", r"/[a-z0-9-]+(/[a-z0-9-]+){0,3}", r"-(\d+)$"),
    "www.koton.com": ("Koton", r"/[a-z0-9-]+/", r"-(\d+(?:-\d+)?)/$"),
    "www.ltbjeans.com": ("LTB", r"/tr-TR/[a-z0-9-]+", r"-p-(\d+)$"),
    "www.mavi.com": ("Mavi", r"/erkek(/[a-z0-9+-]+){1,2}/c/2", r"/p/([\w-]+)$"),
}


class SiteEngeli(Exception):
    pass


class MesajSiniri(Exception):
    pass


def uyar(metin):
    """GitHub Actions'ta çalışma özetinde sarı uyarı olarak görünür."""
    print(f"::warning::{metin}" if os.environ.get("GITHUB_ACTIONS") else f"UYARI: {metin}", flush=True)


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
        "aralik": max(10, float(ayar.get("KONTROL_DAKIKA", "10"))) * 60,
    }


def gecerli_adres(url):
    p = urlsplit(url)
    return (p.scheme == "https" and p.netloc in SITELER
            and (not p.query or (p.netloc, p.query) in IZINLI_SORGU)
            and re.fullmatch(SITELER[p.netloc][1], p.path) is not None)


def kategorileri_oku(varsayilan_indirim):
    """Satır biçimi: adres [indirim=3] [enaz=70000] [dakika=60] [sayfa=8]

    (adres, indirim, enaz, dakika) listesi döndürür; dakika, sayfanın en sık okunma aralığıdır.
    Kategorilerin sonraki sayfaları listenin sonuna eklenir.
    """
    liste, arka = [], []
    for satir in (KLASOR / "kategoriler.txt").read_text(encoding="utf-8-sig").splitlines():
        satir = satir.strip()
        if not satir or satir.startswith("#"):
            continue
        url, *ekler = satir.split()
        try:
            ek = {k: float(v) for k, v in (e.split("=") for e in ekler)}
            if not gecerli_adres(url) or set(ek) - {"indirim", "enaz", "dakika", "sayfa"}:
                raise ValueError
        except ValueError:
            yaz(f"Atlandı, satır anlaşılamadı: {satir}")
            continue
        liste.append((url, ek.get("indirim", varsayilan_indirim), ek.get("enaz", 0),
                      ek.get("dakika", 0)))
        arka += arka_sayfalar(liste[-1], int(ek.get("sayfa", 0)))
    return liste + arka


def sayfa_no(url):
    es = re.search(r"[?&](pi|page|pageIndex)=(\d+)$", url)
    return int(es.group(2)) + (es.group(1) == "pageIndex") if es else 1


def sayfa_adresi(url, no):
    """Kategorinin no. sayfası; url hangi sayfa olursa olsun."""
    kok = re.sub(r"[?&](?:pi|page|pageIndex)=\d+$", "", url)
    if no == 1:
        return kok
    ad = SAYFALAR[urlsplit(url).netloc][0]
    return f"{kok}{'&' if '?' in kok else '?'}{ad}={no - (ad == 'pageIndex')}"


def arka_sayfalar(kategori, sayfa=0):
    """Kategorinin 2. ve sonraki sayfaları; sayfa verilirse sitenin olağan sınırını aşar."""
    url, indirim, enaz, dakika = kategori
    # Trendyol robots.txt'i özellik süzgeçli (-a..-v..) kategorilerin sonraki sayfalarını yasaklar.
    if urlsplit(url).netloc not in SAYFALAR or re.search(r"-a\d+-v\d+$", url):
        return []
    olagan = SAYFALAR[urlsplit(url).netloc][1]
    return [(sayfa_adresi(url, no), indirim, enaz,
             max(dakika * 2, ARKA_SAYFA_DAKIKA) if no <= olagan else max(dakika * 4, EK_SAYFA_DAKIKA))
            for no in range(2, (sayfa or olagan) + 1)]


# ---------- fiyat okuma ----------

def urun_kimligi(url):
    site = urlsplit(url).netloc
    numara = re.search(SITELER[site][2], urlsplit(url).path).group(1)
    # Trendyol kayıtları ilk sürümden beri öneksiz tutuluyor.
    return numara if site == "www.trendyol.com" else f"{site}:{numara}"


def json_ld_ayikla(sayfa, adres):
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
                if (fiyat <= 0 or teklif.get("priceCurrency") != "TRY"
                        or str(teklif.get("availability", "")).endswith("OutOfStock")):
                    continue
                url = urljoin(adres, urun["url"])
                urunler[urun_kimligi(url)] = {
                    "ad": html.unescape(urun["name"]).replace('\\"', '"'), "url": url, "fiyat": fiyat,
                }
            except (AttributeError, KeyError, TypeError, ValueError):
                continue
    return urunler


def tl_oku(metin):
    """'133.859 TL' -> 133859.0"""
    return float(re.search(r"\d[\d.]*(,\d+)?", metin).group(0).replace(".", "").replace(",", "."))


def vatan_ayikla(sayfa, adres):
    """Liste, web'e özel ve sepet fiyatlarından en düşüğünü alır."""
    sayfa = re.sub(r"<!--.*?-->", "", sayfa, flags=re.S)
    urunler = {}
    for kart in sayfa.split('class="product-list product-list--list-page"')[1:]:
        url = re.search(r'class="product-list-link" href="([^"]+)"', kart)
        ad = re.search(r'product-list__product-name">\s*<h3>(.*?)</h3>', kart, re.S)
        liste = re.search(r"class='product-list__price'>([^<]*\d[^<]*)<", kart)
        if not (url and ad and liste):
            continue
        urun = {"ad": html.unescape(ad.group(1)).strip(), "url": urljoin(adres, url.group(1)),
                "fiyat": tl_oku(liste.group(1))}
        for sinif, aciklama in (("web-ozel-fiyat", "Web'e özel fiyat"),
                                ("price-basket-camp__sepet", "Sepette geçerli fiyat")):
            ozel = re.search(rf"class='{sinif}'>([^<]*\d[^<]*)<", kart)
            if ozel and 0 < tl_oku(ozel.group(1)) < urun["fiyat"]:
                urun.update(fiyat=tl_oku(ozel.group(1)), aciklama=aciklama)
        try:
            if urun["fiyat"] > 0:
                urunler[urun_kimligi(urun["url"])] = urun
        except (AttributeError, KeyError):
            continue
    return urunler


def koton_ayikla(sayfa, adres):
    urunler = {}
    for kart in sayfa.split("js-product-wrapper product-item")[1:]:
        try:
            no = re.search(r'data-pk="(\d+)"', kart).group(1)
            yol = re.search(r'data-url="([^"]+)"', kart).group(1)
            fiyat = float(re.search(r'data-price=\s*"([\d.]+)"', kart).group(1))
            bilgi = json.loads(re.search(
                r'class="js-ga4-product-item"[^>]*>(.*?)</div>', kart, re.S).group(1))
            renk = bilgi.get("item_variant", "").split("|")[0].strip()
            ad = html.unescape(bilgi["item_name"]).strip()
        except (AttributeError, KeyError, ValueError):
            continue
        if fiyat > 0:
            urunler[f"www.koton.com:{no}"] = {
                "ad": f"{ad} ({renk})" if renk else ad, "url": urljoin(adres, yol), "fiyat": fiyat,
            }
    return urunler


def ltb_ayikla(sayfa, adres):
    veri = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', sayfa, re.S)
    try:
        liste = json.loads(veri.group(1))["props"]["pageProps"]["productList"]["products"]["data"]
    except (AttributeError, KeyError, TypeError, ValueError):
        return {}
    urunler = {}
    for u in liste:
        try:
            fiyat, para, slug = u["price"]["newPrice"], u["price"]["currencyCode"], u["slug"]
            if fiyat > 0 and para.startswith("TRY") and slug.endswith(f"-p-{u['variantId']}"):
                urunler[f"www.ltbjeans.com:{u['variantId']}"] = {
                    "ad": u["productName"].strip(), "url": urljoin(adres, f"/tr-TR/{slug}"), "fiyat": float(fiyat),
                }
        except (AttributeError, KeyError, TypeError):
            continue
    return urunler


def mavi_ayikla(sayfa, adres):
    urunler = {}
    for kart in re.split(r'<li [^>]*data-product-code=', sayfa)[1:]:
        no = re.match(r'"([\w-]+)"', kart)
        yol = re.search(r'href="(/[^"?]+/p/[\w-]+)"', kart)
        ad = re.search(r'<h3[^>]*>(.*?)</h3>', kart, re.S)
        fiyat = re.search(r'<data [^>]*class="price"[^>]*value="([\d.]+)"', kart)
        if not (no and yol and ad and fiyat and yol.group(1).endswith("/p/" + no.group(1))):
            continue
        if float(fiyat.group(1)) > 0:
            urunler[f"www.mavi.com:{no.group(1)}"] = {
                "ad": html.unescape(re.sub(r"<[^>]+>", "", ad.group(1))).strip(),
                "url": urljoin(adres, yol.group(1)), "fiyat": float(fiyat.group(1)),
            }
    return urunler


KART_BOYU = 12000
ROZETLER = {
    "BEST_SELLER": "🏆 En çok satan {}. ürün",
    "MOST_RATED": "💬 En çok değerlendirilen {}. ürün",
    "MOST_FAVOURITE": "❤️ En çok favorilenen {}. ürün",
    "TOP_VIEWED": "👀 En çok gezilen {}. ürün",
}


def trendyol_etiketleri(sayfa):
    """{ürün no: [etiket]}: çok satan, favori, flaş ürün, az stok ve değerlendirme bilgisi."""
    sonuc = {}
    for kart in sayfa.split('"cardType":"PRODUCT"')[1:]:
        kart = kart[:KART_BOYU]  # son karttan sonra sayfanın geri kalanı gelir
        no = re.search(r'"url":"[^"]*?-p-(\d+)', kart)
        if not no:
            continue
        etiket = []
        sira = re.search(r'"topRankingBadge":\{[^{}]*?"title":"(\d+)","type":"([A-Z_]+)"', kart)
        if sira and sira.group(2) in ROZETLER:
            etiket.append(ROZETLER[sira.group(2)].format(sira.group(1)))
        gezilen = re.search(r'"type":"TOP_VIEWED","title":"(\d+)"', kart)
        if gezilen:
            etiket.append(ROZETLER["TOP_VIEWED"].format(gezilen.group(1)))
        if '"type":"FLASH_SALE"' in kart:
            etiket.append("⚡ Flaş ürün")
        stok = re.search(r'"title":"(Son \d+ Ürün|Tükeniyor)"', kart)
        if stok:
            etiket.append(f"⏳ {stok.group(1)}")
        puan = re.search(r'"rating":\{"average":([\d.]+)[^{}]*?"totalCount":(\d+)', kart)
        if puan and int(puan.group(2)):
            etiket.append(f"⭐ {float(puan.group(1)):.1f}".replace(".", ",")
                          + f" ({int(puan.group(2)):,} değerlendirme)".replace(",", "."))
        sonuc[no.group(1)] = etiket
    return sonuc


def satis_etiketleri(sayfa, no):
    """Trendyol ürün sayfasından son 3 günün satışı, sepet sayısı ve azalan stok."""
    etiket = []
    es = re.search(r'"socialProofs":\{"' + no + r'":(\[.*?\])\}', sayfa)
    bilgi = {x["key"]: x["value"] for x in json.loads(es.group(1))} if es else {}
    if bilgi.get("orderCountL3D"):
        etiket.append(f"🛍 Son 3 günde {bilgi['orderCountL3D']} satıldı")
    if bilgi.get("basketCount"):
        sepet = bilgi["basketCount"].replace("B", " bin")
        etiket.append(f"🧺 {sepet} kişinin sepetinde")
    es = re.search(r'"listings":\{"' + no + r'":\{"[^"]+":(\{[^{}]*\})', sayfa)
    stok = json.loads(es.group(1)) if es else {}
    if stok.get("sellingOut"):
        adet = stok.get("availableQuantity")
        etiket.append(f"⏳ Son {adet} ürün" if adet and stok.get("showSellingOutQuantity") else "⏳ Tükeniyor")
    return etiket


def satis_bilgisi_ekle(urun):
    """Mesajdan önce ürün sayfasına bir kez bakar; bilgi alınamazsa mesaj bilgisiz gider."""
    if urlsplit(urun["url"]).netloc != "www.trendyol.com" or "satis" in urun:
        return
    urun["satis"] = True
    try:
        time.sleep(SAYFA_ARASI)
        istek = urllib.request.Request(urun["url"], headers={"User-Agent": KIMLIK})
        with urllib.request.urlopen(istek, timeout=30) as yanit:
            sayfa = yanit.read().decode("utf-8", "replace")
        ek = satis_etiketleri(sayfa, urun_kimligi(urun["url"]))
    except Exception as hata:
        yaz(f"Satış bilgisi alınamadı ({hata})")
        return
    if any(e.startswith("⏳") for e in ek):  # listedeki stok etiketiyle iki kez yazılmasın
        urun["etiket"] = [e for e in urun.get("etiket", []) if not e.startswith("⏳")]
    urun["etiket"] = urun.get("etiket", []) + ek


def trendyol_ayikla(sayfa, adres):
    urunler = json_ld_ayikla(sayfa, adres)
    for no, etiket in trendyol_etiketleri(sayfa).items():
        if no in urunler:
            urunler[no]["etiket"] = etiket
    return urunler


AYIKLAYICILAR = {"www.trendyol.com": trendyol_ayikla, "www.vatanbilgisayar.com": vatan_ayikla, "www.koton.com": koton_ayikla,
                "www.mavi.com": mavi_ayikla, "www.ltbjeans.com": ltb_ayikla}


def kategoriyi_cek(url):
    ilk = urlsplit(url)
    istek = urllib.request.Request(url, headers={"User-Agent": KIMLIK})
    try:
        with urllib.request.urlopen(istek, timeout=30) as yanit:
            sayfa, son_adres = yanit.read().decode("utf-8", "replace"), yanit.url
    except urllib.error.HTTPError as hata:
        if hata.code in (401, 403, 429):
            raise SiteEngeli(f"HTTP {hata.code}") from None
        if hata.code == 404 and sayfa_no(url) > 1:
            return {}  # kategori bu kadar uzun değil
        raise
    son = urlsplit(son_adres)
    if son.netloc != ilk.netloc or (ilk.path.startswith("/tr-TR/") and not son.path.startswith("/tr-TR/")):
        raise SiteEngeli(f"yurt dışı sayfasına yönlendirdi: {son.netloc}{son.path[:40]}")
    urunler = AYIKLAYICILAR.get(ilk.netloc, json_ld_ayikla)(sayfa, url)
    if not urunler and sayfa_no(url) == 1:  # sebebi günlükten anlaşılsın
        baslik = re.search(r"<title[^>]*>([^<]*)", sayfa)
        yaz(f"Ürünsüz sayfa: {len(sayfa)} karakter, adres {son_adres}, başlık {baslik.group(1).strip()[:80] if baslik else 'yok'}")
    return urunler


# ---------- fiyat takibi ----------

def veritabani(yol):
    db = sqlite3.connect(yol)
    db.execute(
        "CREATE TABLE IF NOT EXISTS urun (sku TEXT PRIMARY KEY, ad TEXT, url TEXT,"
        " referans REAL, yuksek REAL, yuksek_zaman REAL, son_gorulme REAL)"
    )
    db.execute("CREATE TABLE IF NOT EXISTS okuma (url TEXT PRIMARY KEY, zaman REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS sayfa (url TEXT PRIMARY KEY, adet INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS ara (site TEXT PRIMARY KEY, bitis REAL, ret INTEGER)")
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
        f"📉 <b>%{int(oran)} indirim</b> · {SITELER[urlsplit(urun['url']).netloc][0]}\n\n{html.escape(urun['ad'])}\n\n"
        f"<s>{tl(eski)}</s> → <b>{tl(urun['fiyat'])}</b>\n"
        + (f"🏷 {html.escape(urun['aciklama'])}\n" if urun.get("aciklama") else "")
        + "".join(f"{html.escape(e)}\n" for e in urun.get("etiket", [])) +
        f"\n🛒 <a href=\"{html.escape(urun['url'])}\">Ürüne git</a>\n"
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

def siraya_koy(kategoriler):
    """Siteleri dönüşümlü sıralar; böylece bir site beklerken diğeri okunur."""
    gruplar = {}
    for k in kategoriler:
        gruplar.setdefault(urlsplit(k[0]).netloc, []).append(k)
    return [k for sira in zip_longest(*gruplar.values()) for k in sira if k]


def sirasi_gelenler(db, kategoriler, simdi):
    """Süresi dolan sayfaları seçer: önce her tur okunanlar, sonra süresini en çok aşanlar."""
    okuma = dict(db.execute("SELECT url, zaman FROM okuma"))
    # 2 dakikalık pay, zamanlamadaki küçük kaymalar yüzünden bir tur beklenmesini önler.
    adet = dict(db.execute("SELECT url, adet FROM sayfa"))

    def var(url):  # önceki sayfa dolu değilse bu sayfa yoktur
        no = sayfa_no(url)
        return no == 1 or adet.get(sayfa_adresi(url, no - 1), 0) >= SAYFALAR[urlsplit(url).netloc][2] * 0.8

    adaylar = [k for k in kategoriler
               if simdi - okuma.get(k[0], 0) >= k[3] * 60 - 120 and var(k[0])]
    def gecikme(k):  # yeni eklenen sayfalar, sık okunan eskilerin önünü saatlerce kesmesin
        return (simdi - okuma[k[0]]) / (k[3] * 60) if k[0] in okuma else YENI_SAYFA_GECIKMESI

    adaylar.sort(key=lambda k: (k[3] > 0, -gecikme(k) if k[3] else 0))
    secilen, sayi = [], {}
    for k in adaylar:
        site = urlsplit(k[0]).netloc
        sayi[site] = sayi.get(site, 0) + 1
        if sayi[site] <= SITE_SAYFA_SINIRI:
            secilen.append(k)
    return secilen


def tur(db, kategoriler, gonder):
    """(denenen sayfa, okunan ürün, gönderilemeyen mesaj) döndürür."""
    gorulen, denenen, gonderilen, gonderilemeyen, son_istek = set(), 0, 0, 0, {}
    ertelenen = 0

    def sinirli_gonder(*a):
        if gonderilen >= TUR_MESAJ_SINIRI:
            raise MesajSiniri
        satis_bilgisi_ekle(a[0])
        son_istek[urlsplit(a[0]["url"]).netloc] = time.time()
        gonder(*a)

    engelli = {s for s, in db.execute("SELECT site FROM ara WHERE bitis > ?", (time.time(),))}
    for site in engelli:
        yaz(f"{SITELER[site][0]}: önceki ret nedeniyle ara veriliyor")
    for url, en_az_indirim, en_az_fiyat, _ in siraya_koy(
            sirasi_gelenler(db, kategoriler, time.time())):
        site = urlsplit(url).netloc
        if site in engelli:
            continue
        time.sleep(max(0, son_istek.get(site, 0) + SITE_ARASI.get(site, SAYFA_ARASI) - time.time()))
        no = sayfa_no(url)
        ad = f"{SITELER[site][0]} {urlsplit(url).path.strip('/')}" + (f" sayfa {no}" if no > 1 else "")
        denenen += 1
        try:
            urunler = kategoriyi_cek(url)
        except SiteEngeli as hata:
            engelli.add(site)
            onceki = db.execute("SELECT ret FROM ara WHERE site=?", (site,)).fetchone()
            ret = onceki[0] if onceki else 0
            sure = min(ENGEL_BEKLEME * 2 ** ret, ENGEL_EN_UZUN)
            db.execute("INSERT OR REPLACE INTO ara VALUES (?,?,?)", (site, time.time() + sure, ret + 1))
            db.commit()
            uyar(f"{ad}: site isteği reddetti ({hata}), {sure / 60:.0f} dakika ara veriliyor")
            continue
        except Exception as hata:
            uyar(f"{ad}: okunamadı ({hata})")
            continue
        finally:
            son_istek[site] = time.time()
        db.execute("INSERT OR REPLACE INTO okuma VALUES (?,?)", (url, time.time()))
        db.execute("INSERT OR REPLACE INTO sayfa VALUES (?,?)", (url, len(urunler)))
        if urunler:
            db.execute("DELETE FROM ara WHERE site=?", (site,))
        db.commit()
        if urunler or no > 1:
            yaz(f"{ad}: {len(urunler)} ürün")
        else:
            uyar(f"{ad}: ürün bulunamadı, sayfa yapısı değişmiş olabilir")
        for sku, urun in urunler.items():
            if sku in gorulen:
                continue
            gorulen.add(sku)
            try:
                gonderilen += fiyati_isle(
                    db, sku, urun, time.time(), en_az_indirim, sinirli_gonder, en_az_fiyat)
            except MesajSiniri:
                ertelenen += 1
            except Exception as hata:
                gonderilemeyen += 1
                yaz(f"Gönderilemedi, sonra yeniden denenecek: {hata}")
    yaz(f"Tur bitti: {len(gorulen)} ürün, {gonderilen} indirim"
        + (f", {ertelenen} indirim sonraki tura kaldı" if ertelenen else ""))
    return denenen, len(gorulen), gonderilemeyen


def github_calisiyor():
    """Son 90 dakikada GitHub'da başlamış başarılı tur var mı? Bilinmiyorsa None.

    Turları cron-job.org da başlattığı için neyin başlattığına bakılmaz.
    """
    istek = urllib.request.Request(
        f"https://api.github.com/repos/{GITHUB_DEPO}/actions/workflows/bot.yml/runs"
        "?status=success&per_page=1", headers={"User-Agent": KIMLIK})
    try:
        with urllib.request.urlopen(istek, timeout=20) as yanit:
            turlar = json.load(yanit)["workflow_runs"]
        if not turlar:
            return False
        son = datetime.fromisoformat(turlar[0]["run_started_at"].replace("Z", "+00:00"))
        return datetime.now(timezone.utc) - son < timedelta(minutes=90)
    except Exception as hata:
        yaz(f"GitHub durumu öğrenilemedi ({hata})")
        return None


def yerel_kategoriler(kategoriler, github):
    if not github:
        return kategoriler
    return [k for k in kategoriler if urlsplit(k[0]).netloc in GITHUB_OKUYAMAZ]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    ayar = ayarlari_oku()
    kategoriler = kategorileri_oku(ayar["indirim"])
    if not kategoriler:
        sys.exit("kategoriler.txt içinde geçerli kategori yok.")

    if "--deneme" in sys.argv:
        site = sys.argv[-1]
        if site in SITELER:
            kategoriler = [k for k in kategoriler if urlsplit(k[0]).netloc == site]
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
    if "--sure" in sys.argv:
        bitis = time.time() + float(sys.argv[sys.argv.index("--sure") + 1]) * 3600
        while True:
            basla = time.time()
            tur(db, kategoriler, lambda *a: telegrama_gonder(ayar, mesaj_metni(*a)))
            sonraki = max(time.time(), basla + ayar["aralik"])
            if sonraki >= bitis:
                return
            time.sleep(sonraki - time.time())

    if "--tek" in sys.argv:
        denenen, okunan, gonderilemeyen = tur(
            db, kategoriler, lambda *a: telegrama_gonder(ayar, mesaj_metni(*a)))
        if denenen and not okunan:
            sys.exit("Hiç ürün okunamadı.")
        if gonderilemeyen:
            sys.exit(f"{gonderilemeyen} mesaj gönderilemedi.")
        return

    yaz("Bot çalışıyor. Durdurmak için Ctrl+C.")
    github = False
    while True:
        yeni = github_calisiyor()
        github = github if yeni is None else yeni
        yaz("GitHub çalışıyor, yalnızca MediaMarkt, Vatan, n11, Mavi ve LTB okunacak" if github
            else "GitHub kendiliğinden çalışmıyor, tüm siteler okunacak")
        tur(db, yerel_kategoriler(kategoriler, github), lambda *a: telegrama_gonder(ayar, mesaj_metni(*a)))
        time.sleep(ayar["aralik"])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Bot durduruldu.")
