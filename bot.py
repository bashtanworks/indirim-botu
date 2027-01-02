"""Trendyol ve kategoriler.txt'teki diğer mağazaların indirimlerini Telegram kanalına gönderir.

  py -3 bot.py --deneme   Fiyatları bir kez okur, Telegram'a bir şey göndermez
                          (--deneme www.n11.com yalnızca o siteyi, --deneme magazalar SITE_SINIRI'ndakileri okur)
  py -3 bot.py --mesaj    Kanala tek bir test mesajı gönderir
  py -3 bot.py --tek      Tek tur çalışır ve kapanır (GitHub Actions bunu kullanır)
  py -3 bot.py --sure 5.5 Verilen saat boyunca 10 dakikada bir çalışır ve kapanır (gece.yml)
  py -3 bot.py            Botu sürekli çalıştırır. GitHub'daki bot kendiliğinden çalışıyorsa
                          yalnızca GitHub'ın okuyamadığı sitelere bakar (çift mesaj olmasın)
                          (--saat 3 yazılırsa 3 saat sonra kendiliğinden durur)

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
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

KLASOR = Path(__file__).resolve().parent
KIMLIK = "FiyatTakipBot/0.1"
SAYFA_ARASI = 8          # aynı siteye iki istek arasındaki saniye
SITE_ARASI = {"www.vatanbilgisayar.com": 10,  # robots.txt'te daha uzun ara istiyor
              "www.kigili.com": 30}           # sık istekte 429 veriyor
SAYFALAR = {  # site: (sayfa parametresi, okunacak sayfa, dolu bir sayfadaki ürün)
    "www.trendyol.com": ("pi", 3, 36),       # 108 ürün
    "www.koton.com": ("page", 5, 24),        # 120 ürün
    "www.mavi.com": ("page", 5, 24),
    "www.ltbjeans.com": ("pageIndex", 44, 12),  # sıfırdan sayar; erkek sayfasının tamamı 44 sayfa
    "www.mediamarkt.com.tr": ("page", 3, 12),
    "www.lcw.com": ("sayfa", 2, 100),        # sayfada 149'a kadar ürün
    "www.colins.com.tr": ("pagenumber", 2, 48),
    "www.kigili.com": ("page", 2, 40),
    "www.boyner.com.tr": ("sayfa", 3, 24),
    "www.karaca.com": ("page", 2, 40),
    "www.vestel.com.tr": ("page", 2, 5),       # sayfada 24 ürün; tükenenler sayılmaz
    "www.superstep.com.tr": ("page", 10, 10),  # sayfada 48 ürün; yalnızca izlenen markalar sayılır
    "www.sportive.com.tr": ("page", 4, 10),
}   # Vatan'ın robots.txt'i sonraki sayfaları yasaklar, n11 botlara 403 veriyor
IZINLI_SORGU = {("www.koton.com", "attributes_filterable_gender=Erkek"),
                ("www.n11.com", "m=Apple"), ("www.n11.com", "m=Samsung")}
ARKA_SAYFA_DAKIKA = 60   # 2. ve sonraki sayfaların en sık okunma aralığı (dakika= varsa onun en az iki katı)
EK_SAYFA_DAKIKA = 180    # sayfa=8 ile istenen daha arkadaki sayfalar (dakika= varsa onun en az dört katı)
YENI_SAYFA_GECIKMESI = 1.5  # hiç okunmamış sayfa, süresini bu kadar aşmış sayılarak sıraya girer
HIZLI_ACILAN = {"www.ltbjeans.com": 10}  # bilgisayardan az süre okunan site; her turda bir değil 10 yeni sayfa açılır
SITE_SAYFA_SINIRI = 56   # bir turda aynı siteden en çok bu kadar sayfa okunur
SITE_SINIRI = dict.fromkeys(  # bu mağazalar turu uzatmasın diye her birinden bir turda en çok 9 sayfa okunur
    ("www.lcw.com", "www.colins.com.tr", "www.kigili.com", "www.boyner.com.tr", "www.karaca.com", "www.vestel.com.tr",
     "www.superstep.com.tr", "www.sportive.com.tr", "www.korayspor.com"), 9)
SITE_SINIRI["www.kigili.com"] = 4
YUKLEME_PAYI = 2         # sayfanın yüklenme süresinin en çok bu kadar saniyesi SAYFA_ARASI'na sayılır
ENGEL_BEKLEME = 30 * 60  # isteği reddeden siteye gidilmez; her yeni rette iki katına çıkar
ENGEL_EN_UZUN = 6 * 3600
SAYFA_DINLENME = 86400   # art arda iki kez reddedilen sayfa bu kadar saniye denenmez; yoksa her denemede bütün site durur
TUR_MESAJ_SINIRI = 20    # fazlası sonraki tura kalır; büyük kampanyada kanal dolmasın
KAMPANYA_SINIRI = 4      # aynı markadan bir turda bundan çok indirim çıkarsa hepsi tek mesajda toplanır
KAMPANYA_LISTE = 10      # toplu mesajda ürün bundan çoksa her kategori dokununca açılan bir bölüm olur
MESAJ_BOYU = 4000        # Telegram'ın sınırı 4096 karakter ve 100 biçim (bağlantı, kalın yazı…);
MESAJ_BICIMI = 90        # sığmayan ürünler ikinci bir toplu mesajla gider
KAMPANYA_ARA = 3600      # aynı markanın iki toplu mesajı arasındaki en kısa süre (saniye)
SIK_INDIRIM = 20         # indirimi sık görülen bu konularda en az bu kadar indirim aranır (kategoriler.txt'de indirim= yazmıyorsa)
SIK_KONULAR = {"#erkekgiyim", "#ayakkabı", "#mutfak", "#evaletleri"}
TOPLU_GUNLUK = 20        # toplu mesajlarda bir markanın günde en çok bu kadar ürünü paylaşılır, en yüksek indirimliler
SESLI = 30               # indirimi bundan düşük mesajlar kanala sessiz gider, telefon ötmez
KAMPANYA_ESIGI = 10      # indirim sınırı bundan düşük kategoriler (telefon, tablet, laptop) toplanmaz, hemen gider
EN_AZ_PUAN = 3.5         # puanı bunun altındaki ürün, değerlendirme sayısı aşağıdaki aralıktaysa gönderilmez;
DUSUK_PUAN_ARALIGI = range(10, 100)  # daha azı puanı belirlemeye yetmez, 100 ve üstü yine gönderilir
YINELEME = 86400         # aynı mağazada aynı ad ve fiyat bu kadar saniye içinde ikinci kez gönderilmez
ALEVLER = ((80, 6), (70, 5), (60, 3), (50, 2), (30, 1))  # (yüzde kaç ve üstü indirim, kaç 🔥); daha azı 📉
KAZANC = ((10000, 3), (5000, 2), (0, 1))  # (kaç TL ve üstü kazanç, kaç 💰)
YENI_SATICI = "Daha ucuz satıcı çıktı"  # fiyat indirimden değil, satıcı değişince düştüyse; bunlar indirim listelerine girmez
UCUZ_SATICI_BITTI = "Ucuz satıcı artık yok"
SON_URUN = 3             # stokta bu kadar ya da daha az kaldıysa ⏳ yerine 🚨
MADALYA = {1: "🥇", 2: "🥈", 3: "🥉"}  # listelerde ilk üçün numarası yerine
MARKALAR = {  # ürün adının ilk sözcüğü: marka
    "defacto": "DeFacto", "h&m": "H&M", "pull": "Pull&Bear", "bershka": "Bershka", "koton": "Koton",
    "adidas": "adidas", "nike": "Nike", "puma": "Puma", "slazenger": "Slazenger", "new": "New Balance",
    "apple": "Apple", "samsung": "Samsung", "xiaomi": "Xiaomi",
}
TEK_MARKA = ("Koton", "Mavi", "LTB", "LC Waikiki", "Colin's", "Kiğılı", "Vestel")  # yalnızca kendi ürününü satan siteler
AYAKKABI_MARKALARI = {"adidas", "nike", "puma", "slazenger", "new balance"}  # ayakkabı mağazalarında yalnızca bunlar izlenir
# Adı bunlardan biriyle başlayan ya da fiyatı oynak olan ürüne "Fiyat karşılaştır" düğmesi konur (adres_yazisi biçiminde)
BUYUK_MARKALAR = (
    "apple|iphone|ipad|macbook|airpods|samsung|xiaomi|redmi|poco|huawei|honor|oppo|vivo|realme|tecno|nothing"
    "|tcl|lg|sony|philips|hisense|toshiba|panasonic|grundig|vestel|beko|arcelik|altus|profilo|regal|bosch|siemens"
    "|electrolux|hoover|haier|candy|sharp|onvo|sunny|axen|dyson|roborock|dreame|ecovacs|karcher|rowenta|tefal|braun|oral-b"
    "|remington|babyliss|delonghi|de-longhi|nespresso|krups|kenwood|ninja|karaca|fakir|arzum|sinbo|kiwi|kumtel|luxell"
    "|homend|korkmaz|emsan|jumbo|tchibo|english-home|schafer|goldmaster|arnica|stanley|lenovo|asus|acer|hp|msi|dell|casper|monster|gigabyte"
    "|jbl|anker|bose|marshall|logitech|garmin|amazfit|ttec|casio|adidas|nike|puma|new-balance|slazenger|skechers|reebok|asics"
    "|converse|vans|under-armour|columbia|the-north-face|timberland|lumberjack|kinetix|hummel|caterpillar"
    "|defacto|koton|lc-waikiki|mavi|ltb|colin-s|kigili|h-m|bershka|pull-bear|jack-jones|levi-s|tommy|us-polo|u-s-polo"
)
OLCU = (r"(?i)\d(gb|tb|mb|ram|mah|hz|w|kw|watt|v|btu|cc|cm|mm|ml|lt|kg|gr|inc|inch|pa|dpi|nit|fps|li|lu|serisi|series)\b"
        r"|\dx\d|\din\d|^(rtx|gtx|rx|ddr|wi-?fi|usb|windows|win|core|ultra|i[3579])-?\d|^\d{4,5}(h|hs|hx|u|p|x|hk)$")  # model kodu olmayan sayılar
ARAMA_SOZCUGU = 8        # model kodu olmayan ürün, adının en çok bu kadar sözcüğüyle aranır
KARSILASTIRMA = "https://www.akakce.com/arama/?q="
# Mesajın altındaki #etiket: kategori adresinde geçen ilk kalıbınki yazılır.
KONULAR = (
    (r"supurge", "süpürge"),
    (r"ayakkabi|sneaker|erkek-bot-|sportive\.com|korayspor\.com", "ayakkabı"), (r"parfum", "parfüm"),
    (r"akilli-(saat|bileklik)", "akıllısaat"), (r"erkek-saat-", "saat"),
    (r"-g2-|-g3730-|koton\.com|mavi\.com|ltbjeans\.com|lcw\.com|colins\.com|kigili\.com", "erkekgiyim"),
    (r"konsollar_", "oyun"), (r"_k(11|20|8|10|6|15)(\?|$)", "bilgisayar"),
    (r"tablet", "tablet"), (r"iphone|cep-telefon|galaxy-s", "telefon"), (r"laptop|notebook", "laptop"), (r"monitor", "monitör"),
    (r"televizyon|led-tv|qled|oled", "televizyon"), (r"kulaklik", "kulaklık"), (r"tiras|epila|(^|-)sac-", "kişiselbakım"),
    (r"beyaz-esya|buzdolabi|camasir|bulasik|kurutma-makine|dondurucu|ankastre", "beyazeşya"),
    (r"kahve", "mutfak kahve"),
    (r"mutfak|kettle|su-isitici|cay-makinesi|blender|mikser|tost|fritoz|airfryer|rondo|dograyici|robotu|kiyma|sikacagi"
     r"|firin|mikrodalga|izgara|ekmek|waffle|pisiric|yogurt|misir|yumurta|dondurma|vakum|caydanlik|tencere|tava(-|$)|icecek", "mutfak"),
    (r"klima", "klima"), (r"isitici", "ısıtıcı"), (r"(^|-|/)utu", "ütü"),
)
ANA_KATEGORILER = {"erkekgiyim": "👕 Giyim", "ayakkabı": "👟 Ayakkabı", "mutfak": "🍳 Mutfak", "evaletleri": "🏠 Ev aletleri",
                   "elektronik": "📱 Elektronik", "kişiselbakım": "🧴 Kişisel bakım"}
KONU_KATEGORISI = {  # KONULAR'daki etiket: (ana kategori, alt kategorinin adı)
    **{k: ("elektronik", ad) for k, ad in (("telefon", "Telefon"), ("tablet", "Tablet"), ("laptop", "Laptop"), ("bilgisayar", "Bilgisayar"),
       ("monitör", "Monitör"), ("oyun", "Oyun"), ("televizyon", "Televizyon"), ("kulaklık", "Kulaklık"), ("akıllısaat", "Akıllı saat"))},
    **{k: ("evaletleri", ad) for k, ad in (("süpürge", "Süpürge"), ("beyazeşya", "Beyaz eşya"), ("ısıtıcı", "Isıtıcı"), ("klima", "Klima"), ("ütü", "Ütü"))},
    "saat": ("erkekgiyim", "Saat"), "parfüm": ("kişiselbakım", "Parfüm"),
}
ALT_KATEGORILER = {  # ana kategori: (etiket, alt kategorinin adı, ürün adında ya da sayfa adresinde aranan sözcükler)
    "erkekgiyim": (
        ("sweatshirt", "Sweatshirt", r"sweat|sweatshirt|hoodie|polar"), ("kazak", "Kazak", r"kazak|suveter|hirka|triko(?=$|-t-)"),
        ("mont", "Mont ve kaban", r"mont|kaban|parka|palto|yagmurluk|trenckot|ruzgarlik|dis-giyim"), ("ceket", "Ceket", r"ceket|blazer"),
        ("yelek", "Yelek", r"yelek"), ("jean", "Jean", r"(kot|denim|jean)-pantolon|jeans?"), ("eşofman", "Eşofman", r"esofman(-alti|-ustu|-takimi)?|jogger"),
        ("pantolon", "Pantolon", r"pantolon|chino"), ("tişört", "Tişört", r"tisort|t-shirt|tshirt|tee"), ("gömlek", "Gömlek", r"gomle[kg]"),
        ("şort", "Şort", r"sort|bermuda|mayo|(kot|spor|deniz)-sort"), ("çorap", "Çorap", r"cora[pb]|patik"),
        ("içgiyim", "İç giyim", r"boxer|kulot|slip|atlet|pijama|ic-giyim|termal|iclik|fanila"), ("takımelbise", "Takım elbise", r"takim-elbise|smokin|kravat"),
        ("şapka", "Şapka ve bere", r"sapka|bere|atki|eldiven|boyunluk"), ("çanta", "Çanta ve cüzdan", r"canta|cuzdan|kartlik"),
        ("kemer", "Kemer", r"kemer"), ("takı", "Takı", r"bileklik|kolye|yuzuk|kupe|taki")),
    "ayakkabı": (
        ("bot", "Bot", r"bot|cizme|postal"), ("terlik", "Terlik", r"terlik|sandalet|panduf"),
        ("sneaker", "Sneaker", r"sneaker|gunluk(-spor)?-ayakkabi|lifestyle"), ("klasik", "Klasik", r"loafer|oxford|makosen|klasik-ayakkabi"),
        ("sporayakkabı", "Spor ayakkabı", r"(spor|kosu|basketbol|futbol|yuruyus|hali-?saha|tenis|antrenman)-ayakkabi|krampon|running|outdoor")),
    "mutfak": (
        ("kahve", "Kahve makinesi", r"kahve|kahve-makine|espresso|barista|cezve|nespresso"), ("çay", "Çay ve su ısıtıcı", r"cay|cayci|cay-makine|caydanlik|semaver|kettle|su-isitici"),
        ("blender", "Blender ve mikser", r"blender|mikser|rondo|dograyici|smoothie|robotu|kiyma|cirpici|ogutucu|karistirici"), ("fritöz", "Fritöz", r"fritoz|airfryer|air-fryer"),
        ("tost", "Tost ve ızgara", r"tost|izgara|waffle|ekmek-kizartma|grill"), ("tencere", "Tencere ve tava", r"tencere|tava|wok"),
        ("fırın", "Fırın", r"firin|mikrodalga"), ("sıkacak", "Meyve sıkacağı", r"sikaca[kg]|juicer")),
    "kişiselbakım": (
        ("tıraş", "Tıraş makinesi", r"tiras|sakal|trimmer|sac-kesme"), ("epilasyon", "Epilasyon", r"epilator|epilasyon|lazer-epilasyon"),
        ("saçbakım", "Saç bakımı", r"sac-(kurutma|duzlestirici|sekillendirici|masasi)|fon-makine")),
}
ALT_ADLAR = {e: ad for alt in ALT_KATEGORILER.values() for e, ad, _ in alt} | {k: ad for k, (_, ad) in KONU_KATEGORISI.items()}
KATEGORI_SATIRI = "(?m)^(?:" + "|".join(ANA_KATEGORILER.values()) + "|(?:" + "|".join(a.split()[0] for a in ANA_KATEGORILER.values()) + ") #).*$"
GENEL_SAYFA = r"elektrikli-ev-aletleri(-x-c1104)?/?$|ev-aletleri-yasam"  # karışık sayfada etikete ürün adı karar verir
KANAL_SAYFASI = "https://t.me/s/indirimfinder1?before="  # kanalın herkese açık sayfası; listeler ve ürün numarası buradan çıkarılır
KANAL_MESAJI = "https://t.me/indirimfinder1/"
OZET_ADET = 10            # gece 00:00'da giden günlük listenin her bölümündeki ürün
SAATLIK_ADET = 20         # 8 saatlik listedeki ürün
RAKAM = "[0-9]\ufe0f?\u20e3"  # 5️⃣ gibi bir emoji rakam
AYLAR = "Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık".split()
GITHUB_DEPO = "bashtanworks/indirim-botu"
GITHUB_OKUYAMAZ = {"www.mediamarkt.com.tr", "www.vatanbilgisayar.com", "www.n11.com",
                   "www.korayspor.com", "www.mavi.com", "www.ltbjeans.com"}  # son ikisi yurt dışından geleni yabancı sitesine yollar
MESAJ_ARASI = 3.5        # Telegram kanal sınırına takılmamak için
ZAM_BEKLEME = 24 * 3600  # yükselen fiyat ancak bu kadar sürerse yeni referans olur
GECMIS_GUN = 30          # sahte indirim ve oynak fiyat için bu kadar günlük fiyat geçmişine bakılır
GECMIS_YAZI = 180        # mesajdaki 📊 satırı en çok bu kadar gün geriye bakar
GECMIS_EN_AZ = 3         # ürün bundan az gündür izleniyorsa geçmiş yazılmaz
ZAM_OLAGAN_GUN = 7       # ucuzken izlemeye aldığımız ürünün zamlı fiyatı bu kadar gün sürmeden olağan sayılmaz
OYNAK_DEGISIM = 3        # son GECMIS_GUN günde fiyatı en az bu kadar kez değişen ürün "fiyatı oynak" sayılır
SAATLIK_SABIT = 1        # saatlik liste, gönderildiği günün sonuna kadar üstte sabit kalır;
UZUN_SAATLER = {8: "🌅", 16: "☀️"}  # bu saatlerde son 8 saatin listesi de gider, ertesi gün aynı saate kadar sabit kalır
HAFTA_SAATI = 20         # pazar günü bu saatte haftanın hâlâ geçerli en yüksek indirimleri gider
LISTE_SINIRI = 10        # bir turda en çok bu kadar sabit liste güncellenir, kalanı sonraki tura kalır
LISTE_NOTU = "Paylaşıldıkları andaki fiyatlardır, bitenler ⛔ ile işaretlenir."
BUTCELER = (250, 500, 1000)  # bu kadar TL'nin altındaki ürüne #500tlaltı gibi etiket eklenir
UZUN_GECIKME = 3         # 8 saatlik ve haftalık liste en çok bu kadar saat gecikmeyle gönderilir, daha geçse atlanır
GECE_SAATI = 22          # bu saatten sonra gidenler gece görülmeyebileceği için ertesi günün sonuna kadar
GUNLUK_SABIT = 3         # günlük liste bu kadar gün sabit kalır
TAKIP_SABIT = 3          # takip edilen ürünün haberi, ürün stoktaysa sabitlenir; en çok bu kadar gün ya da tükenene kadar kalır
GECMIS_SAKLA = 190        # bu kadar gündür görülmeyen fiyatlar silinir
BITIS_GUN = 14           # gönderilen mesaj bu kadar gün izlenir; fiyat geri çıkarsa "İndirim bitti" diye düzenlenir
BITIS_PAYI = 0.5         # düşüşün bundan azı kaldıysa indirim bitmiş sayılır
BITIS_DONUS = 0.9        # en az bu kadarı geri geldiyse mesaj eski haline döner (sınırda gidip gelmesin)
BITIS_SINIRI = 10        # bir turda en çok bu kadar eski mesaj düzenlenir, kalanı sonraki tura kalır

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
    "www.lcw.com": ("LC Waikiki", r"/erkek-[a-z0-9-]+-t-\d+", r"-o-(\d+)$"),
    "www.colins.com.tr": ("Colin's", r"/c/erkek-[a-z0-9-]+-\d+", r"-(\d+)$"),
    "www.kigili.com": ("Kiğılı", r"/collections/erkek-[a-z0-9-]+", r"/products/([\w-]+)$"),
    "www.boyner.com.tr": ("Boyner", r"/erkek-[a-z0-9-]+-x-g3730-c\d+", r"-p-(\d+)$"),
    "www.karaca.com": ("Karaca", r"/[a-z0-9-]+", r"/urun/([\w-]+)$"),
    "www.vestel.com.tr": ("Vestel", r"/[a-z0-9-]+-c-\d+", r"-p-(\d+)$"),
    "www.superstep.com.tr": ("SuperStep", r"/erkek-ayakkabi/", r"^/urun/([\w-]+/[\w-]+)/$"),
    "www.sportive.com.tr": ("Sportive", r"/[a-z0-9-]+/", r"^/([\w-]+)/$"),
    "www.korayspor.com": ("Korayspor", r"/[a-z0-9-]+/", r"^/([\w-]+)/$"),
}


class SiteEngeli(Exception):
    pass


class MesajSiniri(Exception):
    pass


class TelegramHatasi(RuntimeError):
    def __init__(self, kod, aciklama):
        super().__init__(f"Telegram hatası {kod}: {aciklama}")
        self.kod, self.aciklama = kod, aciklama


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


SAYFA_EKI = r"[?&](pi|page|pageIndex|sayfa|pagenumber)=(\d+)$"


def sayfa_no(url):
    es = re.search(SAYFA_EKI, url)
    return int(es.group(2)) + (es.group(1) == "pageIndex") if es else 1


def sayfa_adresi(url, no):
    """Kategorinin no. sayfası; url hangi sayfa olursa olsun."""
    kok = re.sub(SAYFA_EKI, "", url)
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


def lcw_ayikla(sayfa, adres):
    """Sepette indirim varsa ödenecek fiyat odur; sitedeki eski fiyat değil."""
    urunler, coz = {}, json.JSONDecoder()
    for bas in re.finditer(r'\{"HasCampaignBanners"', sayfa):
        try:
            u, _ = coz.raw_decode(sayfa, bas.start())
            url, fiyat = urljoin(adres, u["ModelUrl"]), float(u["PriceValue"])
            if fiyat <= 0 or u["CurrencyCode"] != "TL" or u["AvailableStock"] <= 0:
                continue
            urun = {"ad": u["ProductDescription"].strip(), "url": url, "fiyat": fiyat}
            for k in u.get("CampaignBadges") or []:
                if (k.get("Description") == "Sepette İndirim" and k.get("ShowDiscountedPrice")
                        and 0 < k["DiscountedPrice"] < urun["fiyat"]):
                    urun.update(fiyat=float(k["DiscountedPrice"]), aciklama="Sepette geçerli fiyat")
            urunler[urun_kimligi(url)] = urun
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return urunler


def colins_ayikla(sayfa, adres):
    urunler = {}
    for blok in re.findall(r"data-variants='(\[.*?\])'", sayfa, re.S):  # kutudaki her renk ayrı ürün
        try:
            renkler = json.loads(html.unescape(blok))
        except ValueError:
            continue
        for u in renkler:
            try:
                url, fiyat = urljoin(adres, u["url"]), tl_oku(u["price"])
                if u.get("hasSpecialPrice") and 0 < tl_oku(u["specialPrice"]) < fiyat:
                    fiyat = tl_oku(u["specialPrice"])
                if fiyat > 0:
                    urunler[urun_kimligi(url)] = {"ad": " ".join(u["name"].split()), "url": url, "fiyat": fiyat}
            except (AttributeError, KeyError, TypeError):
                continue
    return urunler


def kigili_ayikla(sayfa, adres):
    urunler = {}
    for kart in sayfa.split("<product-card ")[1:]:
        kart = kart.split("</product-card>")[0]
        try:
            baslik = re.search(r'<a[^>]*href="(?:https://www\.kigili\.com)?(?:/collections/[\w-]+)?(/products/[\w-]+)[^"]*"[^>]*'
                               r'datalayer-price="([\d.]+)"[^>]*>([^<]+)</a>', kart)
            url, fiyat = urljoin(adres, baslik.group(1)), float(baslik.group(2))
            ad = html.unescape(baslik.group(3)).strip()
        except (AttributeError, ValueError):
            continue
        if fiyat > 0:
            urunler[urun_kimligi(url)] = urun = {"ad": ad, "url": url, "fiyat": fiyat}
            sepet = re.search(r">\s*Sepette ([\d.,]+) TL\s*<", kart)
            if sepet and 0 < tl_oku(sepet.group(1)) < fiyat:
                urun.update(fiyat=tl_oku(sepet.group(1)), aciklama="Sepette geçerli fiyat")
    return urunler


def boyner_ayikla(sayfa, adres):
    veri = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', sayfa, re.S)
    try:
        sorgular = json.loads(veri.group(1))["props"]["pageProps"]["initialState"]["dsListingSearchService"]["queries"]
        liste = [u for ad, s in sorgular.items() if ad.startswith("getProducts") for u in s["data"]["Products"]]
    except (AttributeError, KeyError, TypeError, ValueError):
        return {}
    urunler = {}
    for u in liste:
        try:
            url, fiyat = urljoin(adres, "/" + u["Url"]), tl_oku(u["PriceInfo"]["Price"])
            if fiyat > 0 and u["Stock"] > 0:
                urunler[urun_kimligi(url)] = {"ad": u["Title"].strip(), "url": url, "fiyat": fiyat}
                if u["PriceInfo"].get("CampaignType") == "inBasketWithDiscount":
                    urunler[urun_kimligi(url)]["aciklama"] = "Sepette geçerli fiyat"
        except (AttributeError, KeyError, TypeError):
            continue
    return urunler


def karaca_ayikla(sayfa, adres):
    urunler, son = json_ld_ayikla(sayfa, adres), None
    # Fiyat sepette geçerliyse bu yalnızca ürün kartında yazar.
    for yol, sepet in re.findall(r'href="(?:https://www\.karaca\.com)?(/urun/[\w-]+)"|aria-label="[^"]*(sepette)[^"]*TL"', sayfa):
        if yol:
            son = f"www.karaca.com:{yol[6:]}"
        elif son in urunler:
            urunler[son]["aciklama"] = "Sepette geçerli fiyat"
    return urunler


def vestel_ayikla(sayfa, adres):
    """Herkese açık satış fiyatını okur, üyelere özel fiyatı değil."""
    urunler = {}
    for kart in re.split(r'<div[^>]*class="plp-card (?=[^>]*data-product-id=)', sayfa)[1:]:
        try:
            no = re.search(r'data-product-id="(\d+)"', kart).group(1)
            url = urljoin(adres, re.search(rf'href="(/[^"?]+-p-{no})"', kart).group(1))
            fiyat = tl_oku(re.search(r'plp-card-price__sale"[^>]*>([^<]*\d[^<]*)<', kart).group(1))
            ad = html.unescape(re.search(r'data-an-product-name="([^"]+)"', kart).group(1)).strip()
        except AttributeError:
            continue
        if fiyat > 0 and 'data-an-quantity="0"' not in kart:
            urunler[urun_kimligi(url)] = {"ad": ad, "url": url, "fiyat": fiyat}
    return urunler


def izlenen_ayakkabi(ad, cinsiyet):
    return ad.strip().lower() in AYAKKABI_MARKALARI and cinsiyet.strip().lower() in ("erkek", "unisex")


def akinon_ayikla(sayfa, adres):
    """SuperStep ve Sportive: izlenen markaların erkek ayakkabıları."""
    veri = ""
    for parca in re.findall(r'self\.__next_f\.push\((\[1,".*?"\])\)</script>', sayfa, re.S):
        try:
            veri += json.loads(parca)[1]
        except ValueError:
            continue
    bas = re.search(r'"products":(?=\[\{)', veri)
    if not bas:
        return {}
    urunler, site = {}, urlsplit(adres).netloc
    for u in json.JSONDecoder().raw_decode(veri, bas.end())[0]:
        try:
            ozellik = {k: str((v or {}).get("label", "")) for k, v in u["attributes_kwargs"].items()}
            ad, marka_adi = " ".join(u["name"].split()), ozellik["integration_marka"].strip()
            tur_adi = (ozellik.get("integration_tanim") or ozellik.get("integration_ana_grup", "")).upper()
            fiyat = float(u["price"])
            if (fiyat <= 0 or not u["in_stock"] or u["currency_type"] != "try" or tur_adi != "AYAKKABI"
                    or not izlenen_ayakkabi(marka_adi, ozellik["integration_cinsiyet"])):
                continue
            if not ad.lower().startswith(marka_adi.lower()):
                ad = f"{marka_adi} {ad}"
            # Adres bedene göre değişebiliyor; model ve renk kodu değişmiyor.
            urunler[f"{site}:{u['base_code']}-{u['listing_code']}"] = {
                "ad": ad, "url": urljoin(adres, u["absolute_url"]), "fiyat": fiyat}
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return urunler


def koray_ayikla(sayfa, adres):
    """Marka, cinsiyet, renk ve tür açıklamada yazar: "Koşu-, VOMERO PLUS, Erkek, Nike, Siyah, Erkek Koşu Ayakkabısı"."""
    urunler = {}
    for blok in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', sayfa, re.S):
        try:
            veri = json.loads(blok)
        except ValueError:
            continue
        for oge in veri.get("itemListElement", []) if veri.get("@type") == "ItemList" else []:
            try:
                u, teklif = oge["item"], oge["item"]["offers"]
                parca = [p.strip() for p in u["description"].split(",")]
                fiyat, url = float(teklif["price"]), teklif["url"]
                if (fiyat <= 0 or teklif["priceCurrency"] != "TRY" or not teklif["availability"].endswith("InStock")):
                    continue
                i = next(i for i in range(1, len(parca) - 2) if izlenen_ayakkabi(parca[i], parca[i - 1]))
                marka_adi, renk, tur_adi = parca[i:i + 3]
                ad = re.sub(rf"(?i)^{re.escape(marka_adi)}\s+", "", html.unescape(u["name"]).strip())
                urunler[urun_kimligi(url)] = {"ad": f"{marka_adi} {ad} {tur_adi} ({renk})", "url": url, "fiyat": fiyat}
            except (AttributeError, KeyError, StopIteration, TypeError, ValueError):
                continue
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
        dusuk = re.search(r'"name":"lowestPriceDuration","value":"([1-9]\d*)"', kart)
        if dusuk:
            etiket.append(f"🔻 Son {dusuk.group(1)} günün en düşük fiyatı")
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
    """Trendyol ürün sayfasından satıcı, son 3 günün satışı, sepet sayısı ve azalan stok."""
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
        beden = secili_beden(sayfa)  # Trendyol'un verdiği adet yalnızca sayfada seçili gelen bedenindir
        etiket.append((f"⏳ {beden} bedende son {adet} ürün" if beden else f"⏳ Son {adet} ürün") if adet and stok.get("showSellingOutQuantity")
                      else f"⏳ {beden} beden tükeniyor" if beden else "⏳ Tükeniyor")
    return satici_etiketleri(sayfa) + etiket


def secili_beden(sayfa):
    """Birden çok bedeni stokta olan üründe sayfanın seçili getirdiği beden, yoksa None."""
    es = re.search(r'"merchantListing":(?=\{)', sayfa)
    ilan = json.JSONDecoder().raw_decode(sayfa, es.end())[0] if es else {}
    ozellik = ((ilan.get("winnerVariant") or {}).get("variantAttributes") or [{}])[0]
    stokta = [v for v in ilan.get("variants") or [] if v.get("inStock")]
    return ozellik.get("attributeValue") if ozellik.get("attributeName") == "Beden" and len(stokta) > 1 else None


def satici_etiketleri(sayfa):
    yer = re.search(r'"merchantListing":(?=\{)', sayfa)
    if not yer:
        return []
    ilan = json.JSONDecoder().raw_decode(sayfa, yer.end())[0]
    satici = ilan.get("merchant") or {}
    etiket = []
    if satici.get("name"):
        puan = (satici.get("sellerScore") or {}).get("value")
        etiket.append(f"🏪 Satıcı: {satici['name']}" + (f" ({puan} puan)".replace(".", ",") if puan else ""))
    digerleri = []  # aynı ürünü satan öbür satıcılar; stokta olanların en ucuzu yazılır
    for m in ilan.get("otherMerchants") or []:
        fiyat = ((m.get("price") or {}).get("discountedPrice") or {}).get("value")
        if m.get("name") and fiyat and any(v.get("inStock") and v.get("sellable", True) for v in m.get("variants") or []):
            digerleri.append((fiyat, m["name"]))
    if digerleri:
        fiyat, ad = min(digerleri)
        etiket.append(f"🏷 Diğer satıcıda {tl(fiyat)} ({ad})")
    if (ilan.get("winnerVariant") or {}).get("freeCargo") is True:
        etiket.append("🚚 Kargo bedava")
    return etiket


def json_oku(sayfa, desen):
    """Sayfada desenin hemen ardından başlayan JSON değeri."""
    return json.JSONDecoder().raw_decode(sayfa, re.search(desen + r"\s*(?=[\[{])", sayfa).end())[0]


def akinon_bedenleri(sayfa):
    if not sayfa.lstrip().startswith("{"):  # SuperStep ve Sportive veriyi sayfanın içine kaçışlı yazar
        sayfa = sayfa.replace('\\"', '"')
    return [(o["label"], o["in_stock"]) for o in json_oku(sayfa, r'"attribute_name":\s*"Beden",\s*"options":')]


def mavi_bedenleri(sayfa):
    for blok in re.findall(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', sayfa, re.S):
        degerler = (json.loads(blok).get("__spaTransferState__") or {}).get("values", []) if "outOfStock" in blok or "inStock" in blok else []
        for liste in degerler:  # tekrarlanan değerler "~71" gibi, 36 tabanında sıra numarasıyla yazılı
            if isinstance(liste, list):
                bedenler = [b for b in liste if isinstance(b, list) and len(b) == 5 and re.fullmatch(r"\d{13}", str(b[1]))]
                if bedenler:
                    return [(b[2], (degerler[int(b[4][1:], 36)] if str(b[4]).startswith("~") else b[4]) == "inStock") for b in bedenler]
    return []


def koray_bedenleri(sayfa):
    for blok in re.findall(r"<script[^>]*ld\+json[^>]*>(.*?)</script>", sayfa, re.S):
        if '"hasVariant"' in blok:
            veri = json.loads(blok)
            return [(v["size"], v["offers"]["availability"].endswith("/InStock")) for v in (veri[0] if isinstance(veri, list) else veri)["hasVariant"] if "size" in v]
    return []


# site: ürün sayfasındaki (beden, stokta mı) listesi
BEDENLER = {
    "www.trendyol.com": lambda s: [(v["value"], v["inStock"]) for v in json_oku(s, r'"merchantListing":').get("variants", []) if v.get("value")],
    "www.koton.com": akinon_bedenleri, "www.superstep.com.tr": akinon_bedenleri, "www.sportive.com.tr": akinon_bedenleri,
    "www.mavi.com": mavi_bedenleri, "www.korayspor.com": koray_bedenleri,
    "www.ltbjeans.com": lambda s: [(v["specValueName"], v["quantity"] > 0) for v in json_oku(s, r'<script id="__NEXT_DATA__"[^>]*>')
                                   ["props"]["pageProps"]["product"]["variants"] if v["specName"] == "size"],
    "www.lcw.com": lambda s: [(b, "out-of-stock" not in sinif) for b, sinif in re.findall(
        r'data-label="([^"]+)"\s+data-size-id="\d+"\s+type="button"\s+class="([^"]*)"', s)],
    "www.colins.com.tr": lambda s: [(b, stok == "havestock") for stok, b in re.findall(r'data-stock="(\w+)"\s+data-name="([^"]+)"', s)],
    "www.boyner.com.tr": lambda s: [(v["Name"], v["StockCount"] > 0) for v in json_oku(s, r'"Variants":')],
    "www.kigili.com": lambda s: [(re.sub(r"^(XX|\dX)$", r"\1L", v["title"].split(" / ")[-1]), v["available"]) for v in json_oku(s, r'<script type="application/json">\s*(?=\[\{"id":\d+,"title")')],
}
BEDEN_SIRASI = {b: i for i, grup in enumerate(("XXS", "XS", "S", "M", "L", "XL", "XXL 2XL", "XXXL 3XL", "4XL", "5XL", "6XL"))
                for b in grup.split()}
TEK_BEDEN = r"(?i)-|std|standart|tek( ebat| beden)?|one ?size"


def beden_etiketi(site, sayfa, ayakkabi=False):
    """"📏 Beden: S, M" ya da "📏 Beden: sadece S"; stoktakiler yazılır. Bedeni olmayan üründe None."""
    bedenler = [str(b).strip() for b, stok in BEDENLER[site](sayfa) if stok]
    bedenler = list(dict.fromkeys(b for b in bedenler if not re.fullmatch(TEK_BEDEN, b)))
    if not bedenler:
        return None
    if all(re.fullmatch(r"\d+([.,]\d+)?", b) for b in bedenler):
        bedenler = sorted((b.replace(",", ".") for b in bedenler), key=float)  # "40, 40,5" karışmasın diye noktalı
    elif all(b.upper() in BEDEN_SIRASI for b in bedenler):
        bedenler.sort(key=lambda b: BEDEN_SIRASI[b.upper()])
    return f"📏 {'Numara' if ayakkabi else 'Beden'}: {'sadece ' if len(bedenler) == 1 else ''}{', '.join(bedenler)}"


def satis_bilgisi_ekle(urun):
    """Mesajdan önce ürün sayfasına bir kez bakar; bilgi alınamazsa mesaj bilgisiz gider.

    Trendyol'dan satıcı ve satış bilgisi, giyim ve ayakkabıda bütün mağazalardan stoktaki bedenler alınır.
    """
    site = urlsplit(urun["url"]).netloc
    konular = " ".join(e for e in urun.get("etiket", []) if e[0] == "#").split()
    bedenli = site in BEDENLER and bool({"#erkekgiyim", "#ayakkabı"} & set(konular))
    if "satis" in urun or not (bedenli or site == "www.trendyol.com"):
        return
    urun["satis"] = True
    beden = None
    try:
        time.sleep(SITE_ARASI.get(site, SAYFA_ARASI))
        istek = urllib.request.Request(urun["url"] + ("?format=json" if site == "www.koton.com" else ""), headers={"User-Agent": KIMLIK})
        with urllib.request.urlopen(istek, timeout=30) as yanit:
            sayfa = yanit.read().decode("utf-8", "replace")
        ek = satis_etiketleri(sayfa, urun_kimligi(urun["url"])) if site == "www.trendyol.com" else []
    except Exception as hata:
        yaz(f"Satış bilgisi alınamadı ({hata})")
        return
    if bedenli:
        try:
            beden = beden_etiketi(site, sayfa, "#ayakkabı" in konular)
        except Exception as hata:
            yaz(f"Beden bilgisi okunamadı ({hata!r}): {urun['url']}")
    if any(e.startswith("⏳") for e in ek):  # listedeki stok etiketiyle iki kez yazılmasın
        urun["etiket"] = [e for e in urun.get("etiket", []) if not e.startswith("⏳")]
    urun["etiket"] = ([beden] if beden else []) + urun.get("etiket", []) + ek


def trendyol_ayikla(sayfa, adres):
    urunler = json_ld_ayikla(sayfa, adres)
    for no, satici in re.findall(r'"url":"[^"]*?-p-(\d+)[^"]*?merchantId=(\d+)', sayfa):
        if no in urunler:
            urunler[no]["satici"] = int(satici)
    for no, etiket in trendyol_etiketleri(sayfa).items():
        if no in urunler:
            urunler[no]["etiket"] = etiket
    return urunler


AYIKLAYICILAR = {"www.trendyol.com": trendyol_ayikla, "www.vatanbilgisayar.com": vatan_ayikla, "www.koton.com": koton_ayikla,
                "www.mavi.com": mavi_ayikla, "www.ltbjeans.com": ltb_ayikla,
                "www.lcw.com": lcw_ayikla, "www.colins.com.tr": colins_ayikla, "www.kigili.com": kigili_ayikla,
                "www.boyner.com.tr": boyner_ayikla, "www.karaca.com": karaca_ayikla, "www.vestel.com.tr": vestel_ayikla,
                "www.superstep.com.tr": akinon_ayikla,
                "www.sportive.com.tr": akinon_ayikla, "www.korayspor.com": koray_ayikla}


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
    db.execute("CREATE TABLE IF NOT EXISTS sayfa_ret (url TEXT PRIMARY KEY, zaman REAL, ret INTEGER)")  # okununca silinir
    db.execute("CREATE TABLE IF NOT EXISTS ara (site TEXT PRIMARY KEY, bitis REAL, ret INTEGER)")
    # Toplu mesajı bekleyen indirimler ve markaların son toplu mesaj zamanı
    db.execute("CREATE TABLE IF NOT EXISTS bekleyen (sku TEXT PRIMARY KEY, marka TEXT, ad TEXT, url TEXT,"
               " eski REAL, yeni REAL, en_az REAL, etiket TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS kampanya (marka TEXT PRIMARY KEY, zaman REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS toplu_gun (gun TEXT, marka TEXT, adet INTEGER, PRIMARY KEY (gun, marka))")  # o gün toplu mesajla paylaşılan ürün
    # Fiyat geçmişi: her satır, fiyatın değişmeden kaldığı bir dönem
    db.execute("CREATE TABLE IF NOT EXISTS gecmis (sku TEXT, ilk REAL, son REAL, fiyat REAL,"
               " PRIMARY KEY (sku, ilk)) WITHOUT ROWID")
    # Kanala giden mesajlar (no: Telegram'daki numarası) ve içlerindeki ürünler; biten indirimi işaretlemek için
    db.execute("CREATE TABLE IF NOT EXISTS gonderi (no INTEGER PRIMARY KEY, zaman REAL, bitti INTEGER, liste TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS gonderi_urun (no INTEGER, sku TEXT, eski REAL, yeni REAL, son REAL, bitti INTEGER,"
               " PRIMARY KEY (no, sku)) WITHOUT ROWID")
    db.execute("CREATE INDEX IF NOT EXISTS gonderi_sku ON gonderi_urun (sku)")
    db.execute("CREATE TABLE IF NOT EXISTS takip (url TEXT PRIMARY KEY, stok INTEGER, fiyat REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS takip_sabit (no INTEGER PRIMARY KEY, url TEXT)")  # takip edilen ürünün sabitlenen haberi
    db.execute("CREATE TABLE IF NOT EXISTS ozet (gun TEXT PRIMARY KEY)")  # günlük listesi gönderilen günler
    db.execute("CREATE TABLE IF NOT EXISTS saatlik (bitis REAL PRIMARY KEY)")  # son saatlik listenin bitiş saati
    # Hangi satıcı hangi fiyatla en son ne zaman görüldü; fiyatı düşen ürünün satıcısı mı değişti diye bakılır
    db.execute("CREATE TABLE IF NOT EXISTS satici (sku TEXT, satici INTEGER, fiyat REAL, son REAL,"
               " PRIMARY KEY (sku, satici, fiyat)) WITHOUT ROWID")
    db.execute("CREATE TABLE IF NOT EXISTS uzun (bitis REAL PRIMARY KEY)")  # son 8 saatlik listenin bitiş saati
    db.execute("CREATE TABLE IF NOT EXISTS hafta (bitis REAL PRIMARY KEY)")  # son haftalık listenin bitiş saati
    # Üstte sabit duran listelerin ürünleri; biten indirimleri işaretlemek için
    db.execute("CREATE TABLE IF NOT EXISTS listeler (no INTEGER PRIMARY KEY, tur TEXT, bas REAL, son REAL, urunler TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS sabitler (no INTEGER PRIMARY KEY, bitis REAL)")  # botun sabitlediği listeler
    db.execute("CREATE TABLE IF NOT EXISTS bildirim (no INTEGER PRIMARY KEY, baslik TEXT, zaman REAL)")  # silinecek "pinned" satırları
    db.execute("CREATE TABLE IF NOT EXISTS sayac (gun TEXT PRIMARY KEY, adet INTEGER)")  # o gün paylaşılan son ürünün numarası
    if db.execute("PRAGMA user_version").fetchone()[0] < 1:
        # Önceki toplu mesajlar yalnızca ilk 10 ürünü gösteriyordu; hepsi görünsün diye bir kez düzenlenir.
        db.execute("UPDATE gonderi SET bitti=-1 WHERE json_array_length(liste) > ?", (KAMPANYA_LISTE,))
        db.execute("PRAGMA user_version = 1")
        db.commit()
    if db.execute("PRAGMA user_version").fetchone()[0] < 2:  # Itopya artık izlenmiyor
        db.execute("DELETE FROM ara WHERE site='www.itopya.com'")
        for tablo in ("urun", "bekleyen", "okuma", "sayfa"):
            db.execute(f"DELETE FROM {tablo} WHERE url LIKE 'https://www.itopya.com/%'")
        db.execute("PRAGMA user_version = 2")
        db.commit()
    if db.execute("PRAGMA user_version").fetchone()[0] < 3:  # eskiden her türden yalnızca son liste sabitlenirdi
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='sabit'").fetchone():
            db.executemany("INSERT OR IGNORE INTO sabitler VALUES (?,?)",
                           [(no, sabit_bitisi(tur)) for tur, no in db.execute("SELECT tur, no FROM sabit").fetchall()])
            db.execute("DROP TABLE sabit")
        db.execute("PRAGMA user_version = 3")
        db.commit()
    return db


def gecmise_yaz(db, sku, fiyat, simdi):
    son = db.execute("SELECT ilk, fiyat FROM gecmis WHERE sku=? ORDER BY ilk DESC LIMIT 1", (sku,)).fetchone()
    if son and son[1] == fiyat:
        db.execute("UPDATE gecmis SET son=? WHERE sku=? AND ilk=?", (simdi, sku, son[0]))
    else:
        db.execute("INSERT OR REPLACE INTO gecmis VALUES (?,?,?,?)", (sku, simdi, simdi, fiyat))


def gecmis_etiketi(db, sku, fiyat, simdi):
    """"📊 Son 12 günde gördüğümüz en düşük fiyat" ya da "📊 9 gün önce daha ucuzdu: 1.450 TL"; bilgi azsa None. 30 günden sonrası ayla yazılır."""
    def sure(gun): return f"{gun // 30} ay" if gun >= 30 else f"{gun} gün"
    satirlar = db.execute("SELECT ilk, son, fiyat FROM gecmis WHERE sku=? AND son>=?",
                          (sku, simdi - GECMIS_YAZI * 86400)).fetchall()
    ucuz = min((s for s in satirlar if s[2] < fiyat), key=lambda s: (s[2], -s[1]), default=None)
    if ucuz:
        gun = int((simdi - ucuz[1]) // 86400)
        return f"📊 {sure(gun) if gun else 'Kısa süre'} önce daha ucuzdu: {tl(ucuz[2])}"
    gun = min(GECMIS_YAZI, int((simdi - min((s[0] for s in satirlar), default=simdi)) // 86400))
    return f"📊 Son {sure(gun)}{'da' if gun >= 30 else 'de'} gördüğümüz en düşük fiyat" if gun >= GECMIS_EN_AZ else None


def yine_dustu(db, urun, simdi):
    """Hâlâ süren indirimini daha önce daha pahalıya paylaştıysak o mesaj: {"no", "fiyat", "once"}; yoksa None."""
    satir = db.execute("SELECT u.no, u.yeni, g.zaman FROM gonderi_urun u JOIN gonderi g ON g.no = u.no"
                       " WHERE u.sku=? AND u.bitti=0 AND u.yeni > ? ORDER BY u.no DESC LIMIT 1", (urun["sku"], urun["fiyat"])).fetchone()
    if not satir:
        return None
    saat = int((simdi - satir[2]) // 3600)
    return {"no": satir[0], "fiyat": satir[1], "once": f"{saat // 24} gün önce" if saat >= 24 else f"{saat} saat önce" if saat else "az önce"}


def fiyati_oynak(db, sku, simdi):
    donem, = db.execute("SELECT count(*) FROM gecmis WHERE sku=? AND son>=?", (sku, simdi - GECMIS_GUN * 86400)).fetchone()
    return donem > OYNAK_DEGISIM  # her satır, fiyatın değişmeden kaldığı bir dönem


def gecmisi_ekle(db, sku, urun, simdi):
    """Sitenin kendi "en düşük fiyat" yazısıyla tekrar etmesin, çelişmesin: hangisi daha çok şey söylüyorsa o kalır."""
    yeni = gecmis_etiketi(db, sku, urun["fiyat"], simdi)
    etiketler = urun.get("etiket", [])
    sitenin = max((int(re.search(r"\d+", e).group(0)) for e in etiketler if e.startswith("🔻")), default=0)
    bizim = re.match(r"📊 Son (\d+) (ay)?", yeni or "")
    if yeni and not (bizim and int(bizim[1]) * (30 if bizim[2] else 1) <= sitenin):
        urun["etiket"] = [yeni] + [e for e in etiketler if not e.startswith("🔻")]


def eski_fiyat(db, sku, fiyat, referans, en_az_indirim, simdi):
    """İndirimin hesaplanacağı (eski fiyat, sahte mi) ikilisini fiyat geçmişinden bulur.

    Önce zam yapılıp sonra eski düzeyine indirilen fiyat sahte indirimdir. Olağan fiyat, son 30 günde
    en uzun süre geçerli olandır (ağırlıklı ortanca). Arada bir yapılan gerçek indirim bu yüzden elenmez.
    """
    satirlar = db.execute("SELECT ilk, son, fiyat FROM gecmis WHERE sku=? AND son>=? ORDER BY ilk",
                          (sku, simdi - GECMIS_GUN * 86400)).fetchall()
    donemler = [(min(sonraki[0], son + 86400) - max(ilk, simdi - GECMIS_GUN * 86400), f)
                for (ilk, son, f), sonraki in zip(satirlar, satirlar[1:])]  # son satır bugünkü fiyat
    if not any(a[1] < b[1] for a, b in zip(donemler, donemler[1:])):
        return referans, False  # izlediğimiz sürede zam olmamış

    def yeterli(f):
        return (f - fiyat) / f * 100 >= en_az_indirim

    yari, toplam, olagan = sum(sure for sure, _ in donemler) / 2, 0, referans
    for sure, f in sorted(donemler, key=lambda x: x[1]):
        toplam += sure
        if toplam >= yari:
            olagan = f
            break
    ilk_ucuz = next((i for i, (_, f) in enumerate(donemler) if not yeterli(f)), None)
    if ilk_ucuz is not None and any(yeterli(f) for _, f in donemler[ilk_ucuz:]):
        zamli = sum(sure for sure, f in donemler if yeterli(f))
        if not yeterli(olagan) or (ilk_ucuz == 0 and zamli < ZAM_OLAGAN_GUN * 86400):
            return max([fiyat] + [f for _, f in donemler if not yeterli(f)]), True
    return (min(olagan, referans) if yeterli(olagan) else referans), False


def satici_degisti(db, sku, urun, eski, en_az_indirim):
    """Fiyat indirim yapıldığı için değil, daha ucuz bir satıcı öne çıktığı için mi düştü? Bilinmiyorsa False."""
    if not urun.get("satici"):
        return False
    eskisi = db.execute("SELECT satici FROM satici WHERE sku=? AND ABS(fiyat - ?) <= ? ORDER BY son DESC, satici=? DESC LIMIT 1",
                        (sku, eski, eski * 0.005, urun["satici"])).fetchone()  # eski fiyatla en son satan
    if not eskisi or eskisi[0] == urun["satici"]:
        return False
    kendi = db.execute("SELECT fiyat FROM satici WHERE sku=? AND satici=? ORDER BY son DESC LIMIT 1", (sku, urun["satici"])).fetchone()
    return not kendi or (kendi[0] - urun["fiyat"]) / kendi[0] * 100 < en_az_indirim  # kendi fiyatını da yeterince indirdiyse gerçek indirim


def fiyati_isle(db, sku, urun, simdi, en_az_indirim, gonder, en_az_fiyat=0):
    """Referansa göre yeterli indirim varsa gonder(urun, eski, oran) çağırır; sahte indirimse None döndürür.

    Referans, zam ancak 24 saat sürerse yükselir. Böylece fiyatı kısa süre
    şişirip eski haline döndürmek indirim sayılmaz. Daha uzun süren zamları eski_fiyat ayıklar.
    """
    fiyat = urun["fiyat"]
    satir = db.execute(
        "SELECT referans, yuksek, yuksek_zaman, son_gorulme FROM urun WHERE sku=?", (sku,)
    ).fetchone()
    # Alt sınır eski fiyata da bakar: 72.000'den 65.000'e inen telefon elenmez.
    if max(fiyat, satir[0] if satir else 0) < en_az_fiyat:
        return False
    gecmise_yaz(db, sku, fiyat, simdi)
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

    if (referans - fiyat) / referans * 100 >= en_az_indirim:
        eski, sahte = eski_fiyat(db, sku, fiyat, referans, en_az_indirim, simdi)
        if sahte:
            yaz(f"Sahte indirim elendi: {urun['ad'][:60]}, {tl(referans)} → {tl(fiyat)}, zamdan önce {tl(eski)}")
            referans, gonderildi = eski, None
        else:
            gonder(urun, eski, (eski - fiyat) / eski * 100)  # hata verirse kayıt değişmez, sonraki turda denenir
            referans, gonderildi = fiyat, True

    db.execute(
        "UPDATE urun SET ad=?, url=?, referans=?, yuksek=?, yuksek_zaman=?, son_gorulme=?"
        " WHERE sku=?",
        (urun["ad"], urun["url"], referans, yuksek, yuksek_zaman, simdi, sku),
    )
    db.commit()
    return gonderildi


def urun_markasi(urun):
    ilk = (urun["ad"].split() or ["?"])[0]
    duz = ilk.replace("İ", "i").lower()
    return MARKALAR.get(duz) or (ilk[0] + duz[1:] if ilk.isupper() and len(ilk) > 4 else ilk)


def marka(urun):
    """Toplu mesajda gruplanan ad: "Koton", "Boyner" ya da "DeFacto · Trendyol"."""
    adres = urlsplit(urun["url"]).netloc
    site = SITELER[adres][0]
    # Bu mağazalarda kampanya mağaza genelinde olur; markalara ayrılırsa kanala onlarca mesaj gider.
    if site in TEK_MARKA or adres in SITE_SINIRI:
        return site
    return f"{urun_markasi(urun)} · {site}"


def adres_yazisi(ad):
    """Ürün adını sayfa adreslerindeki gibi yazar: "Kısa Çorap" için "kisa-corap"."""
    return re.sub(r"[^a-z0-9]+", "-", ad.replace("İ", "i").replace("I", "ı").lower().translate(str.maketrans("çğıöşü", "cgiosu"))).strip("-")


def alt_kategori(ana, *kaynaklar):
    """Alt kategorinin etiketi: kaynaklardan (ürün adı, sayfa adresi) ilk sonuç vereninkinde en sonda geçen tür, yoksa None.

    Türkçede ürünün türü adın sonunda durur: "Gömlek Yaka Kot Ceket" cekettir.
    """
    for kaynak in kaynaklar:
        yazi = re.sub(r"(gomlek|polo|ceket)-yaka", "", kaynak)
        bulunan = [(m.end(1), -m.start(1), etiket) for etiket, _, kalip in ALT_KATEGORILER.get(ana, ())
                   for m in re.finditer(rf"(?<![a-z0-9])({kalip})(l[ae]r)?(s?[iu])?(?![a-z0-9])", yazi)]
        if bulunan:
            return max(bulunan)[2]
    return None


def etiketleri_ayir(etiketler):
    """(ana kategori, alt kategori, kalan etiketler): ["#erkekgiyim #kazak #koton"] için ("erkekgiyim", "kazak", ["koton"])."""
    konular = re.findall(r"#(\w+)", " ".join(e for e in etiketler if e[0] == "#"))
    ana = next((k if k in ANA_KATEGORILER else KONU_KATEGORISI[k][0] for k in konular if k in ANA_KATEGORILER or k in KONU_KATEGORISI), None)
    alt = next((k for k in konular if ana and k in ALT_ADLAR), None)
    return ana, alt, [k for k in konular if k not in (ana, alt)]


def kategori_satiri(etiketler):
    """Etiketlerden "👕 Giyim › Sweatshirt" yazısı; kategori belli değilse boş yazı."""
    ana, alt, _ = etiketleri_ayir(etiketler)
    return ANA_KATEGORILER[ana] + (f" › {ALT_ADLAR[alt]}" if alt else "") if ana else ""


def etiket_satirlari(etiketler):
    """Mesajın üstündeki "👕 #erkekgiyim › #sweatshirt" ve altındaki "#koton" satırı. Etikete dokununca o kategorinin ürünleri açılır."""
    ana, alt, kalan = etiketleri_ayir(etiketler)
    ust = f"{ANA_KATEGORILER[ana].split()[0]} #{ana}" + (f" › #{alt}" if alt else "") + "\n" if ana else ""
    return ust, f"\n{' '.join(f'#{k}' for k in kalan)}\n" if kalan else ""


def konu_etiketi(adres, urun):
    """Mesajın altına yazılacak etiketler: "#elektronik #telefon #apple"."""
    aranan, konu = adres, "evaletleri"
    if re.search(GENEL_SAYFA, adres):
        aranan = adres_yazisi(urun["ad"]) + "-"
    for kalip, k in KONULAR:
        if re.search(kalip, aranan):
            konu = k
            break
    if konu in KONU_KATEGORISI:
        konu = f"{KONU_KATEGORISI[konu][0]} {konu}"
    elif " " not in konu:
        konu += " " + (alt_kategori(konu, adres_yazisi(urun["ad"]), adres_yazisi(urlsplit(adres).path)) or "")
    site = SITELER[urlsplit(urun["url"]).netloc][0]
    ad = site if site in TEK_MARKA else urun_markasi(urun)
    if ad in MARKALAR.values() or ad in TEK_MARKA:
        konu += " " + re.sub(r"\W", "", ad).lower()
    return " ".join(f"#{k}" for k in konu.split())


def erkek_degil(urun, etiketler):
    """Erkek giyim ve ayakkabı sayfalarına karışan çocuk ve kadın ürünleri. etiketler: konu ve varsa beden etiketi."""
    if not {"#erkekgiyim", "#ayakkabı"} & set(" ".join(etiketler).split()):
        return False
    ad = f"-{adres_yazisi(urun['ad'])}-"
    if re.search(r"-(cocuk|cocugu|bebek(?!-(mavi|pembe)))-|-\d+-\d+-yas-", ad) and "-yetiskin-" not in ad:
        return True
    if re.search(r"-(kadin|bayan)-", ad) and not re.search(r"-(erkek|unisex)-", ad):
        return True
    beden = next((e for e in etiketler if e.startswith("📏")), "")
    return bool(beden) and all("yaş" in b.lower() for b in beden.split(":", 1)[-1].split(","))


def en_az_oran(url, urun, en_az_indirim, varsayilan=KAMPANYA_ESIGI):
    """Ürünün indirim sınırı: SIK_KONULAR'da SIK_INDIRIM, kategorisine özel sınır yazılmışsa ya da başka üründe kategorininki."""
    if en_az_indirim == varsayilan and SIK_KONULAR & set(konu_etiketi(sayfa_adresi(url, 1), urun).split()):
        return max(en_az_indirim, SIK_INDIRIM)
    return en_az_indirim


def indirimli(db, sku, urun, en_az_indirim, en_az_fiyat):
    """fiyati_isle bu ürün için mesaj gönderir mi? Kayıtları değiştirmez."""
    satir = db.execute("SELECT referans FROM urun WHERE sku=?", (sku,)).fetchone()
    return (satir is not None and max(satir[0], urun["fiyat"]) >= en_az_fiyat
            and (satir[0] - urun["fiyat"]) / satir[0] * 100 >= en_az_indirim)


def beklet(db, sku, urun, eski, en_az_indirim):
    """İndirimi toplu mesaja ayırır; zaten bekliyorsa ilk eski fiyatı korur."""
    db.execute("INSERT INTO bekleyen VALUES (?,?,?,?,?,?,?,?)"
               " ON CONFLICT(sku) DO UPDATE SET yeni=excluded.yeni, etiket=excluded.etiket",
               (sku, marka(urun), urun["ad"], urun["url"], eski, urun["fiyat"], en_az_indirim,
                json.dumps(urun.get("etiket", []))))


def bekleyeni_guncelle(db, sku, fiyat):
    """Beklerken fiyatı değişen ürünü günceller, indirimi kalmadıysa listeden çıkarır.

    Çıkan ürün kanala hiç yazılmadığı için eski fiyatı geri konur; yeniden inerse haber verilir.
    """
    db.execute("UPDATE bekleyen SET yeni=? WHERE sku=?", (fiyat, sku))
    satir = db.execute("SELECT eski FROM bekleyen WHERE sku=? AND (eski - yeni) / eski * 100 < en_az",
                       (sku,)).fetchone()
    if satir:
        db.execute("UPDATE urun SET referans=? WHERE sku=?", (satir[0], sku))
        db.execute("DELETE FROM bekleyen WHERE sku=?", (sku,))


def en_iyileri(liste, adet):
    """İndirime göre sıralı listeyi (ilk `adet` ürün, kalanlar) diye ayırır; aynı ürünün renkleri tek ürün sayılır."""
    secilen, kalan, gorulen = [], [], set()
    for x in liste:
        anahtar = next(iter(tekil_urunler([x])))
        if anahtar in gorulen or len(gorulen) < adet:
            gorulen.add(anahtar)
            secilen.append(x)
        else:
            kalan.append(x)
    return secilen, kalan


def bekleyenleri_gonder(db, simdi, tekler, tek_gonder, toplu_gonder):
    """Süresi gelen markaların indirimlerini gönderir. (toplu mesaj, içindeki ürün, gönderilemeyen) döndürür.

    tekler: {marka: bu turda ayrı mesajla gidenler}. Sınır onlarla birlikte sayılır.
    """
    mesaj = urun_sayisi = hatali = 0
    gun = datetime.fromtimestamp(simdi).date().isoformat()
    db.execute("DELETE FROM toplu_gun WHERE gun <> ?", (gun,))
    for ad, in db.execute("SELECT DISTINCT marka FROM bekleyen ORDER BY marka").fetchall():
        son = db.execute("SELECT zaman FROM kampanya WHERE marka=?", (ad,)).fetchone()
        if son and simdi - son[0] < KAMPANYA_ARA:
            continue
        satirlar = db.execute("SELECT sku, ad, url, yeni, eski, (eski - yeni) / eski * 100, etiket FROM bekleyen"
                              " WHERE marka=? ORDER BY 6 DESC, sku", (ad,)).fetchall()
        liste = [({"sku": s, "ad": a, "url": u, "fiyat": y, "etiket": json.loads(t)}, e, o)
                 for s, a, u, y, e, o, t in satirlar]
        try:
            if len(liste) > 1 and len(liste) + tekler[ad] > KAMPANYA_SINIRI:
                giden = db.execute("SELECT adet FROM toplu_gun WHERE gun=? AND marka=?", (gun, ad)).fetchone()
                secilen, kalan = en_iyileri(liste, TOPLU_GUNLUK - (giden[0] if giden else 0))
                parcalar = kampanya_bol(secilen) if secilen else []
                if parcalar and kalan:
                    parcalar[-1][0][0]["kalan"] = len(tekil_urunler(kalan))
                for parca in parcalar:
                    toplu_gonder(parca)
                    db.execute("INSERT INTO toplu_gun VALUES (?,?,?) ON CONFLICT(gun, marka) DO UPDATE SET adet=adet+excluded.adet",
                               (gun, ad, len(tekil_urunler(parca))))
                    db.execute("INSERT OR REPLACE INTO kampanya VALUES (?,?)", (ad, simdi))
                    db.executemany("DELETE FROM bekleyen WHERE sku=?", [(u["sku"],) for u, *_ in parca])
                    db.commit()  # sonraki parça gönderilemezse bu parça yinelenmesin
                    mesaj, urun_sayisi = mesaj + 1, urun_sayisi + len(parca)
                if kalan:  # günlük sınırı aşanlar paylaşılmaz; fiyatları yeniden düşerse yine bakılır
                    yaz(f"{ad}: {len(kalan)} indirim günlük toplu sınırı aştığı için paylaşılmadı")
                    db.execute("INSERT OR REPLACE INTO kampanya VALUES (?,?)", (ad, simdi))
                    db.executemany("DELETE FROM bekleyen WHERE sku=?", [(u["sku"],) for u, *_ in kalan])
            else:
                for (sku, *_), indirim in zip(satirlar, liste):
                    tek_gonder(*indirim)
                    db.execute("DELETE FROM bekleyen WHERE sku=?", (sku,))
                    db.commit()
        except MesajSiniri:
            pass  # sonraki turda gider
        except Exception as hata:
            hatali += 1
            yaz(f"Gönderilemedi, sonra yeniden denenecek: {hata}")
        db.commit()
    return mesaj, urun_sayisi, hatali


def benzer(ad1, ad2):
    """Adlar aynı ürünün iki ilanı ya da iki rengi olacak kadar benziyor mu?

    Uzun adlarda sözcüklerin çoğunun, kısa adlarda ise model numarasıyla birlikte neredeyse hepsinin
    ortak olması aranır; "Suni Deri Cüzdan" ile "Suni Deri Kemer" bu yüzden ayrı kalır.
    """
    s1, s2 = (set(re.findall(r"\w+(?:[.,]\d+)?", ad.replace("İ", "i").replace("I", "ı").lower())) for ad in (ad1, ad2))
    ortak = s1 & s2
    pay = len(ortak) / max(1, min(len(s1), len(s2)))
    return (len(ortak) >= 8 and pay >= 0.6) or (pay >= 0.8 and any(re.search(r"\d\d", s) for s in ortak))


def eleme_nedeni(db, urun, simdi, eski=None):
    """Kanala yazılmaması gereken ürünün nedeni, yoksa None.

    eski verilirse (tek ürünlük mesaj) aynı markanın fiyatı aynı biçimde inen benzer ürünü de aranır.
    """
    if urun["ad"].startswith("Genel Markalar "):
        return "markasız ürün"
    for e in urun.get("etiket", []):
        puan = re.match(r"⭐ ([\d,]+) \(([\d.]+) değerlendirme", e)
        if (puan and float(puan.group(1).replace(",", ".")) < EN_AZ_PUAN
                and int(puan.group(2).replace(".", "")) in DUSUK_PUAN_ARALIGI):
            return "düşük puan"
    kimlik = (urun["ad"], urun["fiyat"], urlsplit(urun["url"]).netloc)
    for liste, in db.execute("SELECT liste FROM gonderi WHERE zaman > ? AND bitti != 1"
                             " AND no IN (SELECT no FROM gonderi_urun WHERE yeni=?)", (simdi - YINELEME, urun["fiyat"])):
        giden = json.loads(liste)
        if any((u["ad"], u["fiyat"], urlsplit(u["url"]).netloc) == kimlik for u, *_ in giden):
            return "aynı ürün az önce gitti"  # mağazada aynı ürünün birkaç ilanı olabiliyor
        u, u_eski, _ = giden[0]
        if (len(giden) == 1 and (u_eski, u["fiyat"], marka(u)) == (eski, urun["fiyat"], marka(urun))
                and urun_markasi(u) == urun_markasi(urun) and benzer(u["ad"], urun["ad"])):
            return "benzeri az önce gitti"
    return None


# ---------- biten indirimler ----------

def gonderiyi_kaydet(db, no, liste, simdi):
    for urun, eski, _ in liste:
        # Aynı ürünün yeni mesajı gitti; bittiği yazılmış eski mesajı öyle kalsın.
        db.execute("DELETE FROM gonderi_urun WHERE sku=? AND bitti=1", (urun["sku"],))
        db.execute("INSERT OR REPLACE INTO gonderi_urun VALUES (?,?,?,?,?,0)",
                   (no, urun["sku"], eski, urun["fiyat"], urun["fiyat"]))
    alanlar = ("sku", "ad", "url", "fiyat", "aciklama", "etiket", "sira", "oynak", "yeni_satici", "yine", "kalan")
    db.execute("INSERT OR REPLACE INTO gonderi VALUES (?,?,0,?)", (no, simdi, json.dumps(
        [({k: urun[k] for k in alanlar if k in urun}, eski, oran) for urun, eski, oran in liste], ensure_ascii=False)))


def gonderilen_fiyati_izle(db, sku, fiyat):
    db.execute("UPDATE gonderi_urun SET son=:f, bitti=CASE WHEN eski - :f < (eski - yeni) * :bitis THEN 1"
               " WHEN eski - :f >= (eski - yeni) * :donus THEN 0 ELSE bitti END WHERE sku=:sku",
               {"f": fiyat, "sku": sku, "bitis": BITIS_PAYI, "donus": BITIS_DONUS})


def bitenleri_isaretle(db, simdi, duzenle):
    """Durumu değişen mesajları düzenler, sayısını döndürür. Toplu mesaj, ürünlerin yarısından çoğu bitince bitmiş sayılır."""
    db.execute("DELETE FROM gonderi WHERE zaman < ?", (simdi - BITIS_GUN * 86400,))
    db.execute("DELETE FROM gonderi_urun WHERE no NOT IN (SELECT no FROM gonderi)")
    db.commit()
    sayi = 0
    for no, liste, bitti, son in db.execute(
            "SELECT g.no, g.liste, AVG(u.bitti) > 0.5, MAX(u.son) FROM gonderi g JOIN gonderi_urun u ON u.no = g.no"
            " GROUP BY g.no HAVING g.bitti != (AVG(u.bitti) > 0.5) ORDER BY g.no DESC LIMIT ?", (BITIS_SINIRI,)).fetchall():
        try:
            duzenle(no, json.loads(liste), son, bool(bitti))
            db.execute("UPDATE gonderi SET bitti=? WHERE no=?", (bitti, no))
            sayi += 1
        except Exception as hata:
            yaz(f"Eski mesaj düzenlenemedi: {hata}")
            if getattr(hata, "kod", 0) != 400:
                break  # geçici sorun, sonraki turda yeniden denenir
            db.execute("DELETE FROM gonderi WHERE no=?", (no,))  # mesaj silinmiş ya da artık düzenlenemiyor
        db.commit()
    return sayi


# ---------- tek ürün takibi ----------

def takip_listesi():
    dosya, liste = KLASOR / "takip.txt", []
    for satir in dosya.read_text(encoding="utf-8-sig").splitlines() if dosya.exists() else []:
        satir = satir.strip()
        if re.fullmatch(r"https://[\w.-]+(/collections/[\w-]+)?/products/[\w%-]+\?variant=\d+", satir):
            liste.append(satir)
        elif satir and not satir.startswith("#"):
            uyar(f"Takip satırı anlaşılamadı: {satir}")
    return liste


def takip_oku(url):
    """Shopify mağazasındaki tek bir beden/rengin stok ve fiyatı."""
    adres, no = url.split("?variant=")

    def oku(uzanti):
        istek = urllib.request.Request(adres + uzanti, headers={"User-Agent": KIMLIK})
        with urllib.request.urlopen(istek, timeout=30) as yanit:
            return json.load(yanit)

    def sec(urun):
        for v in urun["variants"]:
            if v["id"] == int(no):
                return v
        raise ValueError("bu beden/renk artık satılmıyor")

    urun, fiyat = oku(".js"), sec(oku(".json")["product"])  # stok yalnızca ilkinde, para birimi yalnızca ikincisinde var
    secilen = sec(urun)
    if fiyat["price_currency"] != "TRY":
        raise ValueError(f"fiyat TL değil: {fiyat['price_currency']}")
    return {"ad": urun["title"], "magaza": urun["vendor"], "url": url, "stok": bool(secilen["available"]),
            "fiyat": float(fiyat["price"]), "liste": float(fiyat["compare_at_price"] or 0),
            "secim": [(o["name"], deger) for o, deger in zip(urun["options"], secilen["options"]) if deger != "Default Title"]}


def takip_et(db, liste, gonder):
    """Stoğa gelen ya da fiyatı düşen ürünü yazar; gönderilemeyen mesaj sayısını döndürür (sonraki turda yeniden denenir)."""
    gonderilemeyen = 0
    for url in liste:
        try:
            urun = takip_oku(url)
        except Exception as hata:
            uyar(f"Takip edilen ürün okunamadı ({hata}): {url}")
            continue
        stok, eski = db.execute("SELECT stok, fiyat FROM takip WHERE url=?", (url,)).fetchone() or (0, urun["fiyat"])
        yaz(f"Takip: {urun['ad']} {' '.join(d for _, d in urun['secim'])}, {'stokta' if urun['stok'] else 'stokta yok'}, {tl(urun['fiyat'])}")
        geldi, dustu, no = urun["stok"] and not stok, urun["fiyat"] < eski, None
        if geldi or dustu:
            try:
                no = gonder(urun, geldi, eski if dustu else None)
            except Exception as hata:
                gonderilemeyen += 1
                yaz(f"Gönderilemedi, sonra yeniden denenecek: {hata}")
                continue
        db.execute("INSERT OR REPLACE INTO takip VALUES (?,?,?)", (url, urun["stok"], urun["fiyat"]))
        if no or not urun["stok"]:  # yeni haber geldi ya da ürün tükendi: önceki haber üstten iner
            db.execute("UPDATE sabitler SET bitis=0 WHERE no IN (SELECT no FROM takip_sabit WHERE url=?)", (url,))
            db.execute("DELETE FROM takip_sabit WHERE url=?", (url,))
        if no and urun["stok"]:
            db.execute("INSERT INTO takip_sabit VALUES (?,?)", (no, url))
        db.commit()
    return gonderilemeyen


def takip_metni(urun, geldi, eski):
    baslik = " ve ".join(["stokta"] * geldi + ["fiyatı düştü"] * bool(eski))
    onceki = eski or (urun["liste"] if urun["liste"] > urun["fiyat"] else 0)
    oran = int((onceki - urun["fiyat"]) / onceki * 100) if onceki else 0
    return (
        f"{'✅' if geldi else '📉'} <b>{baslik[0].upper()}{baslik[1:]}</b> · {html.escape(urun['magaza'])}\n\n"
        f"<a href=\"{html.escape(urun['url'])}\">{html.escape(urun['ad'])}</a>\n"
        + "".join(f"{html.escape(ad)}: <b>{html.escape(deger)}</b>\n" for ad, deger in urun["secim"])
        + (f"\n<s>{tl(onceki)}</s> → " if onceki else "\n") + f"<b>{tl(urun['fiyat'])}</b>"
        + (f" (%{oran} indirim)" if oran else "")
        + ("" if urun["stok"] else "\n⛔ Şu an stokta yok, gelince ayrıca yazılır")
        + f"\n\n#takip\n\n<i>Stok ve fiyat {datetime.now():%H:%M} itibarıyladır, değişebilir.</i>"
    )


# ---------- günlük liste ----------

def mesaj_urunleri(govde):
    """Kanal sayfasındaki bir mesajın ürünleri. Bilgisayardan giden mesajlar da kanalda olduğu için veritabanına değil buraya bakılır."""
    metin = duz_yazi(govde)
    if re.search("#(günlük|haftalık|8?saatlik)liste", metin):
        return []
    siralar = mesaj_siralari(metin)
    metin = re.sub(rf"^({RAKAM}|[–\s])+", "", metin)
    bitti, urunler = metin.startswith("⛔"), []
    baglantilar = re.findall(r'(?s)<a href="(https://(?!t\.me/)[^"]+)"[^>]*>(.*?)</a>(.*?)(?=<a href="https://(?!t\.me/)|$)', govde)
    # Kategori satırı tek ürünlü mesajda başlığın altında, toplu mesajda o kategorinin ürünlerinin üstündedir; eski mesajda etiketten bulunur.
    ilk_ek = duz_yazi(govde[:govde.find('<a href="https://')])
    kategori = (re.findall(KATEGORI_SATIRI, ilk_ek) or ["#"])[-1]
    if "#" in kategori:
        kategori = kategori_satiri(re.findall(r"#\w+", metin))
    for i, (url, ad, ek) in enumerate(baglantilar):
        ad, ek = duz_yazi(ad), duz_yazi(ek)
        kategori, sonraki = re.sub(r" \(\d+\)$", "", kategori), (re.findall(KATEGORI_SATIRI, ek) or [kategori])[-1]
        if len(baglantilar) == 1 and not re.match(r"\S+ (\d+ üründe indirim|Kampanya bitti)", metin):
            # tek ürünlük mesaj: ilk satır başlık, ikincisi ürünün adı
            ek = metin
            ad = [s for s in re.sub(KATEGORI_SATIRI, "", ek).splitlines() if s.strip()][1:2]
            ad = ad[0] if ad else ""
        cift = re.search(r"([\d.,]+)(?: TL)?\s*→\s*([\d.,]+) TL", ek)
        tek = re.search(r"([\d.,]+) TL \(%(\d+)\)", ek)
        if cift:
            eski, yeni = map(tl_oku, cift.groups())
            oran = int((eski - yeni) / eski * 100)
        elif tek:
            eski, yeni, oran = None, tl_oku(tek.group(1)), int(tek.group(2))
        else:
            oran = 0
        if oran > 0:
            urunler.append({"ad": ad, "url": html.unescape(url), "eski": eski, "fiyat": yeni, "oran": oran, "bitti": bitti,
                            "yeni_satici": metin.startswith((f"🔄 {YENI_SATICI}", f"⛔ {UCUZ_SATICI_BITTI}")),
                            "sira": siralar[0] + i if siralar else None, "kategori": kategori})
        kategori = sonraki
    return urunler


def kanal_sayfalari(once=10 ** 8):
    """Kanaldaki mesajlar, once'den önceki sayfadan geriye doğru; her sayfa eskiden yeniye [(no, zaman, gövde)]."""
    while True:
        istek = urllib.request.Request(f"{KANAL_SAYFASI}{once}", headers={"User-Agent": KIMLIK})
        for kalan in (2, 1, 0):  # bağlantı bir anlığına kopunca saatlik liste sonraki tura kalmasın
            try:
                with urllib.request.urlopen(istek, timeout=30) as yanit:
                    sayfa = yanit.read().decode("utf-8", "replace")
                break
            except OSError as hata:
                if not kalan or isinstance(hata, urllib.error.HTTPError):
                    raise
                time.sleep(2)
        mesajlar = []
        for kart in sayfa.split('class="tgme_widget_message_wrap')[1:]:
            govde = re.search(r'(?s)js-message_text[^>]*>(.*?)</div>', kart)
            mesajlar.append((int(re.search(r'data-post="[^"/]+/(\d+)"', kart).group(1)),
                             datetime.fromisoformat(re.search(r'<time datetime="([^"]+)" class="time"', kart).group(1)),
                             govde.group(1) if govde else ""))
        if not mesajlar and once == 10 ** 8:
            raise ValueError("kanal sayfası anlaşılamadı")
        if not mesajlar or mesajlar[0][0] >= once:
            return
        yield mesajlar
        once = mesajlar[0][0]
        time.sleep(1)


def kanal_urunleri(bas, son):
    """Bu aralıkta kanalda paylaşılan ürünler; aynı ürün ve aynı markanın fiyatı aynı biçimde inen benzerleri (renkler) bir kez.

    Satıcı değiştiği için ucuzlayanlar indirim sayılmaz, listelere girmez."""
    bas, son, govdeler = bas.astimezone(), son.astimezone(), {}
    for mesajlar in kanal_sayfalari():
        govdeler.update((no, govde) for no, zaman, govde in mesajlar if bas <= zaman < son)
        if mesajlar[0][1] < bas:
            break
    tekil, sonuc = {}, {}
    for no in sorted(govdeler):
        tekil.update((u["url"], {**u, "mesaj": no}) for u in mesaj_urunleri(govdeler[no]))
    for u in tekil.values():
        if u["yeni_satici"]:
            continue
        sonuc.setdefault((urun_markasi(u), urlsplit(u["url"]).netloc, u["fiyat"], u["oran"]), u)
    return list(sonuc.values())


def kanal_gunu(gun):
    bas = datetime(gun.year, gun.month, gun.day)
    return kanal_urunleri(bas, bas + timedelta(days=1))


def gunun_sirasi(db):
    """Bugün kanalda paylaşılan son ürünün numarası.

    Bilgisayardan ve GitHub'dan gidenler tek sırada sayılsın diye kanala da bakılır; kanal okunamazsa kendi kaydımız yeter.
    """
    simdi = datetime.now()
    kayit = db.execute("SELECT adet FROM sayac WHERE gun=?", (simdi.date().isoformat(),)).fetchone()
    son = kayit[0] if kayit else 0
    try:
        bas, numarasiz = datetime(simdi.year, simdi.month, simdi.day).astimezone(), 0
        for mesajlar in kanal_sayfalari():
            bugun = [govde for _, zaman, govde in mesajlar if zaman >= bas]
            kanalda = max((n for govde in bugun for n in mesaj_siralari(duz_yazi(govde))), default=0)
            if kanalda or kayit:
                return max(son, kanalda)
            numarasiz += sum(len(mesaj_urunleri(govde)) for govde in bugun)
            if mesajlar[0][1] < bas:
                break
        return numarasiz  # numaralar gün ortasında başladıysa o ana kadar gidenler de sayılır
    except Exception as hata:
        yaz(f"Ürün numarası kanaldan okunamadı ({hata})")
    return son


def liste_satirlari(urunler):
    """Listedeki ürünler, başlarında kategorisinin simgesiyle; numarası olanın yanındaki "No 55" kanaldaki mesajını açar."""
    return "".join(
        f"{MADALYA.get(no, f'{no}.')} {(u.get('kategori') or '').split(' ')[0]}".rstrip() + f" <a href=\"{html.escape(u['url'])}\">{html.escape(u['ad'] if len(u['ad']) <= 70 else u['ad'][:69].rstrip() + '…')}</a>\n"
        + (f"<s>{tl(u['eski'])}</s> → " if u["eski"] else "") + f"<b>{tl(u['fiyat'])}</b> (%{u['oran']})"
        + (f" · <a href=\"{KANAL_MESAJI}{u['mesaj']}\">No {u['sira']}</a>" if u.get("sira") else "")
        + (" · ⛔ bitti" if u["bitti"] else "") + "\n" for no, u in enumerate(urunler, 1))


def ozet_metni(gun, urunler):
    def bolum(baslik, sira):
        secilen = sorted(urunler, key=sira, reverse=True)[:OZET_ADET]
        return f"{baslik} {len(secilen)} ürün</b>\n" + liste_satirlari(secilen)
    return (f"🌙 <b>Günün listesi</b> · {gun.day} {AYLAR[gun.month - 1]}\n\n"
            + bolum("🔥 <b>En yüksek indirimli", lambda u: (u["oran"], u["fiyat"])) + "\n"
            + bolum("💎 <b>Fiyatı en yüksek", lambda u: (u["fiyat"], u["oran"]))
            + f"\n#günlükliste\n\n<i>{LISTE_NOTU}</i>")


def haftalik_metni(son, urunler):
    bas = son - timedelta(days=6)
    return (f"🏆 <b>Haftanın en iyileri</b> · {bas.day}{'' if bas.month == son.month else ' ' + AYLAR[bas.month - 1]}–{son.day} {AYLAR[son.month - 1]}\n\n"
            f"🔥 <b>Hâlâ geçerli en yüksek {len(urunler)} indirim</b>\n" + liste_satirlari(urunler)
            + "\n#haftalıkliste\n\n<i>Liste hazırlanırken geçerli fiyatlardır, bitenler ⛔ ile işaretlenir.</i>")


def liste_metni(tur, bas, son, urunler):
    if tur == "gün":
        return ozet_metni(bas.date(), urunler)
    if tur == "hafta":
        return haftalik_metni(son, urunler)
    if tur == "uzun":
        return saatlik_metni(bas, son, urunler, f"{UZUN_SAATLER[son.hour]} <b>8 saatlik liste</b>", "#8saatlikliste")
    return saatlik_metni(bas, son, urunler)


def listeyi_gonder(db, gonder, tur, bas, son, urunler):
    no = gonder(liste_metni(tur, bas, son, urunler))
    if not no:
        return
    try:
        db.execute("INSERT OR REPLACE INTO listeler VALUES (?,?,?,?,?)",
                   (no, tur, bas.timestamp(), son.timestamp(), json.dumps(urunler, ensure_ascii=False)))
        db.commit()
    except Exception as hata:  # liste gitti; hata yukarı çıkarsa aynı liste yeniden gönderilir
        yaz(f"Liste izlenemeyecek: {hata}")


def izlenenler(db):
    """Paylaşılan ürünler eskiden yeniye: (mesaj no, zaman, mesajdaki ürünler, ürün, eski fiyat, (son fiyat, bitti mi, son görülme))."""
    kimlikler = dict(db.execute("SELECT url, sku FROM urun WHERE sku IN (SELECT sku FROM gonderi_urun)"))  # adres her mağazada kimliği vermez
    durumlar = {(no, sku): durum for no, sku, *durum in db.execute(
        "SELECT g.no, g.sku, g.son, g.bitti, u.son_gorulme FROM gonderi_urun g LEFT JOIN urun u ON u.sku = g.sku")}
    for no, zaman, liste in db.execute("SELECT no, zaman, liste FROM gonderi ORDER BY no").fetchall():
        liste = json.loads(liste)
        for urun, eski, _ in liste:
            durum = durumlar.get((no, urun.get("sku") or kimlikler.get(urun["url"])))
            if durum:
                yield no, zaman, liste, urun, eski, durum


def listede_bitti(fiyatlar, u):
    """Listedeki ürünün indirimi bitti mi? fiyatlar: {adres: son görülen fiyat}; bilinmiyorsa eski durumu kalır."""
    son = fiyatlar.get(u["url"])
    if not son or not u["eski"]:
        return u["bitti"]
    return u["eski"] - son < (u["eski"] - u["fiyat"]) * (BITIS_DONUS if u["bitti"] else BITIS_PAYI)


def listeleri_guncelle(db, duzenle):
    """Üstte sabit duran listelerde biten indirimleri ⛔ ile işaretler, geri gelenin işaretini kaldırır."""
    db.execute("DELETE FROM listeler WHERE no NOT IN (SELECT no FROM sabitler)")
    db.commit()
    sayi, fiyatlar = 0, {urun["url"]: durum[0] for _, _, _, urun, _, durum in izlenenler(db)}
    for no, tur, bas, son, urunler in db.execute("SELECT * FROM listeler ORDER BY no DESC").fetchall():
        if sayi >= LISTE_SINIRI:
            break
        try:
            urunler, aralik = json.loads(urunler), (datetime.fromtimestamp(bas), datetime.fromtimestamp(son))
            eski = liste_metni(tur, *aralik, urunler)
            for u in urunler:
                u["bitti"] = listede_bitti(fiyatlar, u)
            yeni = liste_metni(tur, *aralik, urunler)
            if yeni == eski:
                continue
            duzenle(no, yeni)
            sayi += 1
            db.execute("UPDATE listeler SET urunler=? WHERE no=?", (json.dumps(urunler, ensure_ascii=False), no))
        except Exception as hata:
            yaz(f"Liste {no} güncellenemedi ({hata})")
            if getattr(hata, "kod", 0) != 400:
                break  # geçici sorun, sonraki turda yeniden denenir
            db.execute("DELETE FROM listeler WHERE no=?", (no,))  # liste silinmiş
        db.commit()
    if sayi:
        yaz(f"{sayi} listede biten indirimler işaretlendi")


def hafta_sonu(simdi):
    """En son geçen pazar 20:00."""
    gun = datetime(simdi.year, simdi.month, simdi.day) - timedelta(days=(simdi.weekday() + 1) % 7) + timedelta(hours=HAFTA_SAATI)
    return gun if gun <= simdi else gun - timedelta(days=7)


def gecerli_indirimler(db, bas, simdi):
    """bas'tan beri paylaşılıp hâlâ süren indirimler, bugünkü fiyatlarıyla en yüksekten başlayarak."""
    sonuc = {}
    for no, zaman, liste, urun, eski, (fiyat, bitti, gorulme) in izlenenler(db):
        sonuc.pop(urun["url"], None)  # yeniden paylaşılan ürünün yalnızca son mesajına bakılır
        if zaman < bas or bitti or (gorulme or 0) < simdi - 86400 or fiyat >= eski or urun.get("yeni_satici"):
            continue
        ad = re.sub(r"\s*\([^()]*\)$", "", urun["ad"]) or urun["ad"]
        ilk, siralar = liste[0][0].get("sira"), list(tekil_urunler(liste))
        sonuc[urun["url"]] = {"ad": urun["ad"], "url": urun["url"], "eski": eski, "fiyat": fiyat, "oran": int((eski - fiyat) / eski * 100), "bitti": False,
                              "sira": ilk + siralar.index((ad, eski, urun["fiyat"])) if ilk else None, "mesaj": no,
                              "kategori": kategori_satiri(urun.get("etiket", []))}
    tekil = {}
    for u in sorted(sonuc.values(), key=lambda u: (u["oran"], u["fiyat"]), reverse=True):
        tekil.setdefault((urun_markasi(u), urlsplit(u["url"]).netloc, u["fiyat"], u["oran"]), u)
    return list(tekil.values())


def haftalik_liste(db, gonder):
    """Pazar 20:00'de bir kez, haftanın hâlâ geçerli en yüksek indirimlerini gönderir. Gönderilemezse sonraki turda yeniden denenir."""
    simdi = datetime.now()
    son = hafta_sonu(simdi)
    onceki, = db.execute("SELECT MAX(bitis) FROM hafta").fetchone()
    if (onceki and onceki >= son.timestamp()) or simdi - son > timedelta(hours=UZUN_GECIKME):
        return
    bas = son - timedelta(days=7)
    try:
        urunler = gecerli_indirimler(db, bas.timestamp(), simdi.timestamp())
        if urunler:
            listeyi_gonder(db, gonder, "hafta", bas, son, urunler[:OZET_ADET])
    except Exception as hata:
        uyar(f"Haftalık liste gönderilemedi, sonraki turda yeniden denenecek ({hata})")
        return
    yaz(f"Haftalık liste: {len(urunler)} üründen seçildi")
    db.execute("DELETE FROM hafta")
    db.execute("INSERT INTO hafta VALUES (?)", (son.timestamp(),))
    db.commit()


def gunluk_ozet(db, gonder):
    """Gece yarısından sonra bir kez, biten günün listesini gönderir. Gönderilemezse sonraki turda yeniden denenir."""
    dun = (datetime.now() - timedelta(days=1)).date()
    son, = db.execute("SELECT MAX(gun) FROM ozet").fetchone()
    if son and son >= dun.isoformat():
        return
    if son:  # ilk çalışmada geçmiş gün gönderilmez, ilk liste bu gece gider
        try:
            urunler = kanal_gunu(dun)
            if urunler:
                bas = datetime(dun.year, dun.month, dun.day)
                listeyi_gonder(db, gonder, "gün", bas, bas + timedelta(days=1), urunler)
            yaz(f"Günlük liste: {dun:%d.%m}, {len(urunler)} üründen seçildi")
        except Exception as hata:
            uyar(f"Günlük liste gönderilemedi, sonraki turda yeniden denenecek ({hata})")
            return
    db.execute("INSERT OR REPLACE INTO ozet VALUES (?)", (dun.isoformat(),))
    db.commit()


def saatlik_metni(bas, son, urunler, baslik="🕐 <b>Saatlik liste</b>", etiket="#saatlikliste"):
    secilen = sorted(urunler, key=lambda u: (u["oran"], u["fiyat"]), reverse=True)[:SAATLIK_ADET]
    return (f"{baslik} · {bas:%H:%M}–{son:%H:%M}\n\n"
            f"🔥 <b>En yüksek indirimli {len(secilen)} ürün</b>"
            + (f" (toplam {len(urunler)})" if len(urunler) > len(secilen) else "") + "\n" + liste_satirlari(secilen)
            + f"\n{etiket}\n\n<i>{LISTE_NOTU}</i>")


def uzun_sonu(simdi):
    """En son geçen 8 saatlik liste saati: bugün 08:00 ya da 16:00, sabah 8'den önceyse dün 16:00."""
    gun = datetime(simdi.year, simdi.month, simdi.day)
    return max(a for g in (0, 1) for s in UZUN_SAATLER if (a := gun - timedelta(days=g) + timedelta(hours=s)) <= simdi)


def uzun_liste(db, gonder):
    """08:00'de gece, 16:00'da gündüz paylaşılanların listesini bir kez gönderir. Gönderilemezse sonraki turda yeniden denenir."""
    simdi = datetime.now()
    son = uzun_sonu(simdi)
    onceki, = db.execute("SELECT MAX(bitis) FROM uzun").fetchone()
    if (onceki and onceki >= son.timestamp()) or simdi - son > timedelta(hours=UZUN_GECIKME):
        return
    bas = son - timedelta(hours=8)
    try:
        urunler = [u for u in kanal_urunleri(bas, son) if not u["bitti"]]
        if urunler:
            listeyi_gonder(db, gonder, "uzun", bas, son, urunler)
    except Exception as hata:
        uyar(f"8 saatlik liste gönderilemedi, sonraki turda yeniden denenecek ({hata})")
        return
    yaz(f"8 saatlik liste: {bas:%H:%M}–{son:%H:%M}, {len(urunler)} üründen seçildi")
    db.execute("DELETE FROM uzun")
    db.execute("INSERT INTO uzun VALUES (?)", (son.timestamp(),))
    db.commit()


def sabit_bitisi(tur):
    """Şimdi gönderilen mesajın üstten ineceği an. "uzun" ertesi gün aynı saatte, "saat", "gün" ve "takip" gece yarısı iner."""
    simdi = datetime.now()
    if tur == "uzun":
        return (uzun_sonu(simdi) + timedelta(days=1)).timestamp()
    gun = {"gün": GUNLUK_SABIT, "hafta": GUNLUK_SABIT, "takip": TAKIP_SABIT}.get(tur, SAATLIK_SABIT + (simdi.hour >= GECE_SAATI))
    return (datetime(simdi.year, simdi.month, simdi.day) + timedelta(days=gun)).timestamp()


def sabit_gonder(ayar, db, tur, metin, dugme=None):
    """Mesajı gönderip kanalın üstüne sabitler; süresi dolunca sabitleri_kaldir indirir. Sabitlenemese de mesaj gitmiştir."""
    no = telegrama_gonder(ayar, metin, dugme)
    if not no:
        uyar("Mesajın numarası okunamadı, sabitlenmedi")
        return no
    try:
        # Süre önce yazılır: sabitlenip yanıtı gelmeyen mesaj da günü gelince indirilir, üstte unutulmaz.
        db.execute("INSERT OR REPLACE INTO sabitler VALUES (?,?)", (no, sabit_bitisi(tur)))
        db.execute("INSERT OR REPLACE INTO bildirim VALUES (?,?,?)", (no, duz_yazi(metin).splitlines()[0], time.time()))
        db.commit()
        telegram_istegi(ayar, "pinChatMessage", message_id=no, disable_notification=True)
    except Exception as hata:
        if 400 <= getattr(hata, "kod", 0) < 500:  # Telegram açıkça reddetti: mesaj sabitlenmedi, izlenecek bir şey yok
            db.execute("DELETE FROM sabitler WHERE no=?", (no,))
            db.execute("DELETE FROM bildirim WHERE no=?", (no,))
            db.commit()
        uyar(f"Mesaj sabitlenirken sorun çıktı ({hata})")
    return no


def sabitleri_kaldir(ayar, db):
    """Süresi dolanları üstten indirir; mesajlar kanalda kalır. İndirilemeyen, sonraki çağrıda yeniden denenir."""
    for no, in db.execute("SELECT no FROM sabitler WHERE bitis <= ? ORDER BY no", (datetime.now().timestamp(),)).fetchall():
        try:
            telegram_istegi(ayar, "unpinChatMessage", message_id=no)
        except Exception as hata:
            yaz(f"Mesaj {no} üstten indirilemedi ({hata})")
            if getattr(hata, "kod", 0) != 400:  # 400: mesaj silinmiş ya da zaten indirilmiş
                return
        db.execute("DELETE FROM sabitler WHERE no=?", (no,))
        db.commit()


def bildirimleri_sil(ayar, db):
    """Telegram'ın sabitlenen her liste için kanala yazdığı "… pinned «…»" satırını siler.

    Kanal sayfası geriden gelebildiği için satır görünmüyorsa sonraki çağrılarda yeniden aranır.
    """
    for no, baslik, zaman in db.execute("SELECT no, baslik, zaman FROM bildirim").fetchall():
        try:
            satir = next((n for n, _, govde in next(kanal_sayfalari(no + 15), [])
                          if n > no and f"pinned «{baslik}" in duz_yazi(govde).replace("\n", " ")), None)
            if satir:
                telegram_istegi(ayar, "deleteMessage", message_id=satir)
        except Exception as hata:
            satir = None
            yaz(f"Sabitleme bildirimi silinemedi ({hata})")
        if satir or time.time() - zaman > 3600:
            db.execute("DELETE FROM bildirim WHERE no=?", (no,))
            db.commit()


# ---------- Telegram ----------

def tl(fiyat):
    return f"{fiyat:,.2f}".translate(str.maketrans(",.", ".,")).removesuffix(",00") + " TL"


def duz_yazi(parca):
    """Kanal sayfasındaki ya da mesajdaki HTML'in düz yazısı."""
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br/?>", "\n", parca))).strip()


def emoji_sayi(sayi):
    return "".join(f"{r}\ufe0f\u20e3" for r in str(sayi))


def mesaj_siralari(metin):
    """Mesajın başındaki emoji numaralar: "5️⃣5️⃣ 🔥 …" için [55], "5️⃣6️⃣–6️⃣0️⃣" için [56, 60], numarasızsa []."""
    bas = re.match(rf"(?:{RAKAM})+(?:–(?:{RAKAM})+)?", metin)
    return [int(re.sub(r"\D", "", s)) for s in bas.group().split("–")] if bas else []


def kademe(sinirlar, deger):
    return next((adet for sinir, adet in sinirlar if deger >= sinir), 0)


def alev(oran):
    return "🔥" * kademe(ALEVLER, oran) or "📉"


def arama_etiketleri(urun):
    """Dokununca süzen etiketler: stoktaki bedenler (#bedenM, #numara42) ve bütçe (#500tlaltı)."""
    sonuc = []
    for e in urun.get("etiket", []):
        es = re.match(r"📏 (Beden|Numara): (?:sadece )?(.+)", e)
        for b in es[2].split(", ") if es else ():
            b = {"XXL": "2XL", "XXXL": "3XL"}.get(b.upper(), b)
            sonuc.append(f"#{es[1].lower()}" + re.sub(r"\W+", "_", b).strip("_"))
    return list(dict.fromkeys(sonuc)) + [f"#{b}tlaltı" for b in BUTCELER if urun["fiyat"] < b]


def etiket_yazisi(etiket):
    son = re.search(r"(?i)^⏳ .*\bson (\d+) ürün$", etiket)
    return html.escape("🚨" + etiket[1:] if son and int(son[1]) <= SON_URUN else etiket)


def mesaj_metni(urun, eski, oran):
    etiketler = urun.get("etiket", [])
    ust, alt = etiket_satirlari(etiketler)
    ara, yine = " ".join(arama_etiketleri(urun)), urun.get("yine")
    if ara:
        alt = f"{alt.rstrip()} {ara}\n" if alt else f"\n{ara}\n"
    fark = tl(round(eski - urun["fiyat"]))
    baslik, kazanc = ((f"🔄 <b>{YENI_SATICI}</b>", f"Önceki satıcıya göre {fark} daha ucuz") if urun.get("yeni_satici") else
                      (f"{alev(oran)} <b>%{int(oran)} indirim</b>", f"{'💰' * kademe(KAZANC, eski - urun['fiyat'])} {fark} daha ucuz"))
    return (
        f"{sira_basligi(urun)}{baslik} · {SITELER[urlsplit(urun['url']).netloc][0]}\n"
        f"{ust}\n<a href=\"{html.escape(urun['url'])}\">{html.escape(urun['ad'])}</a>\n\n"
        f"<s>{tl(eski)}</s> → <b>{tl(urun['fiyat'])}</b>\n"
        f"{kazanc}\n"
        + (f"⬇️ Yine düştü: <a href=\"{KANAL_MESAJI}{yine['no']}\">{yine['once']}</a> {tl(yine['fiyat'])}'ydi\n" if yine else "")
        + (f"🏷 {html.escape(urun['aciklama'])}\n" if urun.get("aciklama") else "")
        + "".join(f"{etiket_yazisi(e)}\n" for e in etiketler if e[0] != "#")
        + alt +
        f"\n<i>Fiyat{' ve bedenler' if any(e[0] == '📏' for e in etiketler) else ''} {datetime.now():%H:%M} itibarıyladır, değişebilir.</i>"
    )


def sira_basligi(urun):
    """Ürünün o gün kaçıncı sırada paylaşıldığı: "5️⃣5️⃣ "."""
    return f"{emoji_sayi(urun['sira'])} " if urun.get("sira") else ""


def bitti_metni(urun, eski, son):
    ust, alt = etiket_satirlari(urun.get("etiket", []))
    return (f"{sira_basligi(urun)}⛔ <b>{UCUZ_SATICI_BITTI if urun.get('yeni_satici') else 'İndirim bitti'}</b> · {SITELER[urlsplit(urun['url']).netloc][0]}\n"
            f"{ust}\n<a href=\"{html.escape(urun['url'])}\">{html.escape(urun['ad'])}</a>\n\n"
            f"Fiyatı şimdi <b>{tl(son)}</b>\n<s>{tl(eski)} → {tl(urun['fiyat'])}</s>\n{alt}")


def tekil_urunler(liste):
    """Listedeki ürünler {(ad, eski, yeni): (adres, oran, kategori)}, kategori kategori; renkleri ayrı olan aynı ürün bir kez."""
    gruplar, urunler = {}, {}
    for urun, eski, oran in liste:
        ad = re.sub(r"\s*\([^()]*\)$", "", urun["ad"]) or urun["ad"]
        gruplar.setdefault(kategori_satiri(urun.get("etiket", [])), {}).setdefault((ad, eski, urun["fiyat"]), (urun["url"], int(oran)))
    for kategori, grup in sorted(gruplar.items(), key=lambda g: -len(g[1])):  # ürünü çok olan kategori önce
        for anahtar, deger in grup.items():
            urunler.setdefault(anahtar, (*deger, kategori))
    return urunler


def kampanya_metni(liste, bitti=False, sira=None):
    """liste: en yüksek indirimden başlayarak (urun, eski, oran). sira: ilk ürünün o günkü numarası, yoksa üründen alınır.

    Ürünler kategorilere ayrılır; ürün çoksa her kategori dokununca açılan bir bölüm olur.
    """
    urunler, sira = tekil_urunler(liste), sira or liste[0][0].get("sira")

    def baglanti(url, ad, boy):
        kisa = ad if len(ad) <= boy else ad[:boy - 1].rstrip() + "…"
        return f"<a href=\"{html.escape(url)}\">{html.escape(kisa)}</a>"

    gruplar, uzun = {}, len(urunler) > KAMPANYA_LISTE
    for no, ((ad, eski, yeni), (url, oran, kategori)) in enumerate(urunler.items(), sira or 1):
        gruplar.setdefault(kategori, []).append(
            f"{no}. {baglanti(url, ad, 40)} {tl(eski).removesuffix(' TL')} → {tl(yeni)} (%{oran})\n" if uzun
            else f"{no}. {baglanti(url, ad, 60)}\n<s>{tl(eski)}</s> → <b>{tl(yeni)}</b> (%{oran})\n")
    en_cok, en_az = (int(f(oran for *_, oran in liste)) for f in (max, min))
    konular = dict.fromkeys(k for urun, *_ in liste for e in urun.get("etiket", []) if e[0] == "#" for k in e.split())
    ad = html.escape(marka(liste[0][0]))
    return ((emoji_sayi(sira) + (f"–{emoji_sayi(sira + len(urunler) - 1)}" if len(urunler) > 1 else "") + "\n" if sira else "")
            + (f"⛔ <b>Kampanya bitti</b> · {ad}\nÜrünlerin çoğunun fiyatı yeniden yükseldi.\n\n" if bitti else
             f"{alev(en_cok)} <b>{len(urunler)} üründe indirim</b> · {ad}\n")
            + ("" if bitti else f"%{en_az} ile %{en_cok} arası\n\n" if en_az != en_cok else f"Hepsinde %{en_cok}\n\n")
            + ("👇 Görmek istediğin kategoriye dokun\n\n" if uzun and len(gruplar) > 1 else "")
            + "\n".join((f"<b>{kategori}</b> ({len(satirlar)})\n" if kategori else "")
                        + (f"<blockquote expandable>{''.join(satirlar).rstrip()}</blockquote>\n" if uzun else "".join(satirlar))
                        for kategori, satirlar in gruplar.items())
            + (f"\n➕ Bu markada {liste[0][0]['kalan']} üründe daha indirim var.\n" if liste[0][0].get("kalan") and not bitti else "")
            + (f"\n{' '.join(konular)}\n" if konular else "")
            + "\n<i>Fiyatlar değişebilir.</i>")


def kampanya_bol(liste):
    """Listeyi, her biri tek mesaja sığan parçalara ayırır."""
    parcalar = []
    while liste:
        adet = len(liste)
        while adet > 1:
            metin = kampanya_metni(liste[:adet], True, 1000)  # numara ve "bitti" yazısı sonradan eklenir, en uzun haline yer ayrılır
            duz = duz_yazi(metin)
            if len(duz.encode("utf-16-le")) // 2 <= MESAJ_BOYU and len(re.findall(r"<[a-z]|(?<!&)#", metin)) <= MESAJ_BICIMI:
                break
            adet -= max(1, adet // 20)
        parcalar.append(liste[:adet])
        liste = liste[adet:]
    return parcalar


def aranacak_ad(urun):
    """Büyük marka ya da fiyatı oynak ürünün karşılaştırma sitesinde aranacak adı ("Philips MG5942/15"), başka ürünlerde boş."""
    site, ad = SITELER.get(urlsplit(urun["url"]).netloc, [""])[0], urun["ad"]
    if site in TEK_MARKA and not adres_yazisi(ad).startswith(adres_yazisi(site)):
        ad = f"{site} {ad}"  # tek markalı mağazalar ürün adına markayı yazmaz
    if not urun.get("oynak") and not re.match(rf"({BUYUK_MARKALAR})(-|$)", adres_yazisi(ad)):
        return ""
    ad = re.sub(r"(?<=\d),(?=\d)", ".", ad)
    ad = re.sub(r"(?i)^((?:\S+\s+){2,}\S+)\s+(akıllı|cep) telefon.*", r"\1", ad)  # sonrası renk; aramayı başka modellere götürüyor
    ad = re.sub(r"\b\w+/A\b", " ", ad)  # Apple'ın "MDWL4TU/A" gibi kodları aramada sonuç vermiyor
    sozcukler = [w for w in re.sub(r"[^\w/.&+'-]+", " ", ad).split() if re.search(r"\w", w)]
    marka_uzunlugu = next((n for n in (1, 2, 3) if re.match(rf"({BUYUK_MARKALAR})(-|$)", adres_yazisi(" ".join(sozcukler[:n])))), 1)
    kodlar = [w for w in re.findall(r"[A-Za-z0-9]+(?:[/-][A-Za-z0-9]+)*", ad)
              if len(re.findall(r"\d", w)) > 2 and re.search(r"[A-Za-z]", w) and len(re.sub(r"\W", "", w)) > 4 and not re.search(OLCU, w)]
    if kodlar:  # model kodu ürünü tek başına bulur, uzun ad aramayı şaşırtır
        return " ".join(sozcukler[:marka_uzunlugu] + [max(kodlar, key=len)])
    return " ".join(sozcukler[:ARAMA_SOZCUGU])


def dugmeler(liste, bitti=False):
    """Tek ürünlük mesajın altındaki düğmeler; ürününki indirim sürüyorsa yeşildir. Toplu mesajda düğme yoktur."""
    if len(liste) > 1:
        return None
    aranan = aranacak_ad(liste[0][0])
    # Yalnızca bağlantı verilir: Akakçe'nin sözleşmesi, listelerinin izinsiz kopyalanıp dağıtılmasını yasaklıyor.
    return [{"text": "🛒 Ürüne git", "url": liste[0][0]["url"], **({} if bitti else {"style": "success"})}] + (
        [{"text": "🔎 Fiyat karşılaştır", "url": KARSILASTIRMA + quote(aranan, safe="")}] if aranan else [])


def mesaj_gonder(ayar, *a):
    """a: tek ürün için (urun, eski, oran), toplu mesaj için yalnızca liste. Mesajın numarasını döndürür."""
    if isinstance(a[0], list):
        return telegrama_gonder(ayar, kampanya_metni(a[0]), dugmeler(a[0]), sessiz=max(oran for *_, oran in a[0]) < SESLI)
    return telegrama_gonder(ayar, mesaj_metni(*a), dugmeler([a]), sessiz=a[2] < SESLI or bool(a[0].get("yeni_satici")))


def mesaj_duzenle(ayar, no, liste, son, bitti):
    """Biten indirimin mesajını "bitti" yapar, indirim geri geldiyse eski haline döndürür."""
    if len(liste) > 1:
        metin = kampanya_metni(kampanya_bol(liste)[0], bitti)
    elif bitti:
        metin = bitti_metni(*liste[0][:2], son)
    else:
        urun, eski, _ = liste[0]
        etiketler = [e for e in urun.get("etiket", []) if e[0] != "📏"]  # eski günün bedenleri artık doğru olmayabilir
        liste = [({**urun, "fiyat": son, "etiket": etiketler}, eski, (eski - son) / eski * 100)]
        metin = mesaj_metni(*liste[0])
    telegrama_gonder(ayar, metin, dugmeler(liste, bitti), no)


def telegram_istegi(ayar, yontem, **govde):
    """Yinelenmesi zararsız olan isteği (sabitleme gibi) bağlantı koparsa yeniden dener."""
    istek = urllib.request.Request(
        f"https://api.telegram.org/bot{ayar['token']}/{yontem}",
        data=json.dumps({"chat_id": ayar["kanal"], **govde}).encode(), headers={"Content-Type": "application/json"})
    for kalan in (2, 1, 0):
        try:
            with urllib.request.urlopen(istek, timeout=30) as yanit:
                return json.loads(yanit.read())["result"]
        except urllib.error.HTTPError as hata:
            raise TelegramHatasi(hata.code, f"{yontem}: {hata.read().decode('utf-8', 'replace')[:200]}") from None
        except OSError:
            if not kalan:
                raise
            time.sleep(2)


def telegrama_gonder(ayar, metin, dugme=None, no=None, sessiz=False):
    """Mesajı gönderir, no verilirse o numaralı mesajı düzenler. Mesajın numarasını döndürür."""
    govde = {"chat_id": ayar["kanal"], "text": metin, "parse_mode": "HTML"}
    if no:
        govde["message_id"] = no
    elif sessiz:
        govde["disable_notification"] = True
    if dugme:
        govde["reply_markup"] = {"inline_keyboard": [dugme]}
    for kalan in (2, 1, 0):
        istek = urllib.request.Request(
            f"https://api.telegram.org/bot{ayar['token']}/{'editMessageText' if no else 'sendMessage'}",
            data=json.dumps(govde).encode(), headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(istek, timeout=30) as yanit:
                try:  # mesaj gitti; yanıt okunamazsa yeniden gönderilmesin, yalnızca izlenmesin
                    numara = json.loads(yanit.read())["result"]["message_id"]
                except (KeyError, OSError, TypeError, ValueError):
                    numara = None
            time.sleep(MESAJ_ARASI)
            return numara
        except urllib.error.HTTPError as hata:
            try:
                yanit = json.loads(hata.read())
            except ValueError:
                yanit = {}
            if hata.code == 429:
                time.sleep(yanit.get("parameters", {}).get("retry_after", 30) + 1)
                continue
            if hata.code == 400 and "not modified" in yanit.get("description", ""):
                return no  # mesaj zaten istenen halde
            if hata.code == 400 and govde.pop("reply_markup", None):
                continue  # düğme kabul edilmezse mesaj düğmesiz gitsin; ürün adı da bağlantı
            raise TelegramHatasi(hata.code, yanit.get("description", "")) from None
        except urllib.error.URLError:  # bağlantı istek gitmeden koptu; yanıt beklerken kopsa URLError olmaz ve mesaj gitmiş olabilir
            if not kalan:
                raise
            time.sleep(2)
    raise RuntimeError("Telegram çok fazla mesaj uyarısı veriyor")


# ---------- çalıştırma ----------

def siraya_koy(kategoriler):
    """Her sitenin sayfalarını tura eşit yayar; böylece bir site beklerken diğerleri okunur."""
    gruplar = {}
    for k in kategoriler:
        gruplar.setdefault(urlsplit(k[0]).netloc, []).append(k)
    return [k for _, k in sorted((((i + 0.5) / len(g), k) for g in gruplar.values() for i, k in enumerate(g)),
                                 key=lambda x: x[0])]


def sirasi_gelenler(db, kategoriler, simdi):
    """Süresi dolan sayfaları seçer: önce her tur okunanlar, sonra süresini en çok aşanlar."""
    okuma = dict(db.execute("SELECT url, zaman FROM okuma"))
    # 2 dakikalık pay, zamanlamadaki küçük kaymalar yüzünden bir tur beklenmesini önler.
    adet = dict(db.execute("SELECT url, adet FROM sayfa"))

    def var(url):  # kendinden önce okunan son sayfa dolu değilse bu sayfa yoktur
        no, site = sayfa_no(url), urlsplit(url).netloc
        for onceki in range(no - 1, max(0, no - 1 - HIZLI_ACILAN.get(site, 1)), -1):
            if sayfa_adresi(url, onceki) in adet:
                return adet[sayfa_adresi(url, onceki)] >= SAYFALAR[site][2] * 0.8
        return no == 1

    dinlenen = {u for u, in db.execute("SELECT url FROM sayfa_ret WHERE ret > 1 AND zaman > ?", (simdi - SAYFA_DINLENME,))}
    adaylar = [k for k in kategoriler
               if k[0] not in dinlenen and simdi - okuma.get(k[0], 0) >= k[3] * 60 - 120 and var(k[0])]
    def gecikme(k):  # yeni eklenen sayfalar, sık okunan eskilerin önünü saatlerce kesmesin
        return (simdi - okuma[k[0]]) / (k[3] * 60) if k[0] in okuma else YENI_SAYFA_GECIKMESI

    adaylar.sort(key=lambda k: (k[3] > 0, -gecikme(k) if k[3] else 0))
    secilen, sayi = [], {}
    for k in adaylar:
        site = urlsplit(k[0]).netloc
        sayi[site] = sayi.get(site, 0) + 1
        if sayi[site] <= SITE_SINIRI.get(site, SITE_SAYFA_SINIRI):
            secilen.append(k)
    return secilen


def tur(db, kategoriler, gonder, duzenle=None):
    """(denenen sayfa, okunan ürün, gönderilemeyen mesaj) döndürür."""
    gorulen, denenen, gonderilen, gonderilemeyen, son_istek = set(), 0, 0, 0, {}
    ertelenen, sahte, elenen, marka_sayisi, tekler = 0, 0, 0, Counter(), Counter()
    # Az önce toplu mesajı giden markanın yeni indirimleri de toplanır, en çok KAMPANYA_ARA kadar bekler.
    toplu = {m for m, in db.execute("SELECT marka FROM kampanya WHERE zaman > ?", (time.time() - KAMPANYA_ARA,))}
    bekleyen = {s for s, in db.execute("SELECT sku FROM bekleyen")}

    def gonder_ve_kaydet(*a):
        liste = a[0] if isinstance(a[0], list) else [a]
        sira = liste[0][0]["sira"] = gunun_sirasi(db) + 1
        gun = datetime.now().date().isoformat()
        no = gonder(*a)
        try:
            db.execute("INSERT OR REPLACE INTO sayac VALUES (?,?)", (gun, sira + len(tekil_urunler(liste)) - 1))
            if no:
                gonderiyi_kaydet(db, no, liste, time.time())
        except Exception as hata:  # mesaj gitti; hata yukarı çıkarsa aynı mesaj yeniden gönderilir
            yaz(f"Mesaj izlenemeyecek: {hata}")

    def elenir(u, eski=None):
        nonlocal elenen
        neden = eleme_nedeni(db, u, time.time(), eski)
        if neden:
            yaz(f"Elendi ({neden}): {u['ad'][:60]}, {tl(u['fiyat'])}")
            elenen += 1
        return neden

    def erkek_urunu_degil(u, etiketler):
        nonlocal elenen
        if not erkek_degil(u, etiketler):
            return False
        yaz(f"Elendi (çocuk ya da kadın ürünü): {u['ad'][:60]}")
        elenen += 1
        return True

    def tek_gonder(*a):
        nonlocal gonderilen
        if elenir(*a[:2]):
            return
        if gonderilen >= TUR_MESAJ_SINIRI:
            raise MesajSiniri
        satis_bilgisi_ekle(a[0])
        if erkek_urunu_degil(a[0], a[0].get("etiket", [])):  # yaş bedeni ancak ürün sayfasında görülür
            return
        if fiyati_oynak(db, a[0]["sku"], time.time()):
            a[0]["oynak"] = True
        a[0]["yine"] = yine_dustu(db, a[0], time.time())
        son_istek[urlsplit(a[0]["url"]).netloc] = time.time()
        gonder_ve_kaydet(*a)
        gonderilen += 1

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
        baslangic = time.time()
        try:
            urunler = kategoriyi_cek(url)
        except SiteEngeli as hata:
            engelli.add(site)
            onceki = db.execute("SELECT ret FROM ara WHERE site=?", (site,)).fetchone()
            ret = onceki[0] if onceki else 0
            sure = min(ENGEL_BEKLEME * 2 ** ret, ENGEL_EN_UZUN)
            db.execute("INSERT OR REPLACE INTO ara VALUES (?,?,?)", (site, time.time() + sure, ret + 1))
            db.execute("INSERT INTO sayfa_ret VALUES (?,?,1) ON CONFLICT(url) DO UPDATE SET zaman=excluded.zaman, ret=ret+1", (url, time.time()))
            db.commit()
            uyar(f"{ad}: site isteği reddetti ({hata}), {sure / 60:.0f} dakika ara veriliyor")
            continue
        except Exception as hata:
            uyar(f"{ad}: okunamadı ({hata})")
            continue
        finally:
            son_istek[site] = max(baslangic, time.time() - YUKLEME_PAYI)
        db.execute("INSERT OR REPLACE INTO okuma VALUES (?,?)", (url, time.time()))
        db.execute("DELETE FROM sayfa_ret WHERE url=?", (url,))
        db.execute("INSERT OR REPLACE INTO sayfa VALUES (?,?)", (url, len(urunler)))
        if urunler:
            db.execute("DELETE FROM ara WHERE site=?", (site,))
        db.commit()
        if urunler or no > 1:
            yaz(f"{ad}: {len(urunler)} ürün")
        else:
            uyar(f"{ad}: ürün bulunamadı, sayfa yapısı değişmiş olabilir")
        toplanir = en_az_indirim >= KAMPANYA_ESIGI
        if toplanir:
            marka_sayisi.update(marka(u) for s, u in urunler.items()
                                if s not in gorulen and indirimli(db, s, u, en_az_oran(url, u, en_az_indirim), en_az_fiyat)
                                and not erkek_degil(u, [konu_etiketi(sayfa_adresi(url, 1), u)]))
            toplu |= {m for m, n in marka_sayisi.items() if n > KAMPANYA_SINIRI}
        for sku, urun in urunler.items():
            if sku in gorulen:
                continue
            gorulen.add(sku)
            sinir = en_az_oran(url, urun, en_az_indirim)
            if sku in bekleyen:
                bekleyeni_guncelle(db, sku, urun["fiyat"])

            def isle(u, eski, oran):
                konu = konu_etiketi(sayfa_adresi(url, 1), u)
                if erkek_urunu_degil(u, [konu]) or elenir(u):
                    return
                u["sku"] = sku
                if satici_degisti(db, sku, u, eski, sinir):
                    u["yeni_satici"] = True
                gecmisi_ekle(db, sku, u, time.time())
                u["etiket"] = u.get("etiket", []) + [konu]
                if u.get("yeni_satici"):
                    tek_gonder(u, eski, oran)  # kampanya değil, toplu mesaja katılmaz
                elif toplanir and marka(u) in toplu:
                    beklet(db, sku, u, eski, sinir)
                else:
                    tek_gonder(u, eski, oran)
                    if toplanir:
                        tekler[marka(u)] += 1

            try:
                sahte += fiyati_isle(db, sku, urun, time.time(), sinir, isle, en_az_fiyat) is None
                if urun.get("satici"):  # mesaj gidemediyse buraya gelinmez, sonraki turda aynı kayda göre karar verilir
                    db.execute("INSERT OR REPLACE INTO satici VALUES (?,?,?,?)", (sku, urun["satici"], urun["fiyat"], time.time()))
            except MesajSiniri:
                ertelenen += 1
            except Exception as hata:
                gonderilemeyen += 1
                yaz(f"Gönderilemedi, sonra yeniden denenecek: {hata}")
            gonderilen_fiyati_izle(db, sku, urun["fiyat"])
    db.execute("DELETE FROM gecmis WHERE son < ?", (time.time() - GECMIS_SAKLA * 86400,))
    db.execute("DELETE FROM satici WHERE son < ?", (time.time() - GECMIS_GUN * 86400,))
    db.commit()
    kampanya, toplanan, hatali = bekleyenleri_gonder(db, time.time(), tekler, tek_gonder, gonder_ve_kaydet)
    gonderilemeyen += hatali
    biten = bitenleri_isaretle(db, time.time(), duzenle) if duzenle else 0
    yaz(f"Tur bitti: {len(gorulen)} ürün, {gonderilen} indirim"
        + (f", {kampanya} toplu mesajda {toplanan} indirim" if kampanya else "")
        + (f", {ertelenen} indirim sonraki tura kaldı" if ertelenen else "")
        + (f", {sahte} sahte indirim elendi" if sahte else "")
        + (f", {elenen} ürün puanı düşük, tekrar ya da erkek ürünü olmadığı için elendi" if elenen else "")
        + (f", {biten} eski mesajın durumu güncellendi" if biten else ""))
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
        siteler = set(SITE_SINIRI) if sys.argv[-1] == "magazalar" else {sys.argv[-1]}
        if siteler <= set(SITELER):
            kategoriler = [k for k in kategoriler if urlsplit(k[0]).netloc in siteler]
        db = veritabani(KLASOR / "deneme.db")
        takip_et(db, takip_listesi(), lambda *a: print(takip_metni(*a)))
        print(ozet_metni(datetime.now().date(), kanal_gunu(datetime.now().date())))
        uzun_liste(db, print)
        tur(db, kategoriler, lambda *a: print(kampanya_metni(*a) if isinstance(a[0], list) else mesaj_metni(*a)))
        for site in {urlsplit(k[0]).netloc for k in kategoriler}:  # fiyatlar doğru mu, gözle karşılaştırmak için
            for satir in db.execute("SELECT sku, referans, ad FROM urun WHERE url LIKE ? ORDER BY sku LIMIT 4", (f"https://{site}/%",)):
                yaz("Örnek ürün: {} | {} | {}".format(*satir))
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

    def gonder(*a): return mesaj_gonder(ayar, *a)
    def duzenle(*a): mesaj_duzenle(ayar, *a)
    def liste_duzenle(no, metin): telegrama_gonder(ayar, metin, None, no)
    def ozet():
        uzun_liste(db, lambda metin: sabit_gonder(ayar, db, "uzun", metin))
        gunluk_ozet(db, lambda metin: sabit_gonder(ayar, db, "gün", metin))
        haftalik_liste(db, lambda metin: sabit_gonder(ayar, db, "hafta", metin))
        sabitleri_kaldir(ayar, db)
        bildirimleri_sil(ayar, db)
    def takip_gonder(*a):  # stokta olmayan ürünün indirim haberi sabitlenmez
        mesaj = takip_metni(*a), dugmeler([a])
        return sabit_gonder(ayar, db, "takip", *mesaj) if a[0]["stok"] else telegrama_gonder(ayar, *mesaj)
    def takip(): return takip_et(db, takip_listesi(), takip_gonder)

    db = veritabani(KLASOR / "fiyatlar.db")
    if "--sure" in sys.argv:
        bitis = time.time() + float(sys.argv[sys.argv.index("--sure") + 1]) * 3600
        while True:
            basla = time.time()
            ozet()
            takip()
            tur(db, kategoriler, gonder, duzenle)
            listeleri_guncelle(db, liste_duzenle)
            sonraki = max(time.time(), basla + ayar["aralik"])
            if sonraki >= bitis:
                return
            time.sleep(sonraki - time.time())

    if "--tek" in sys.argv:
        ozet()
        takip_hatasi = takip()  # stok çabuk biter; uzun süren turdan önce bakılır
        denenen, okunan, gonderilemeyen = tur(db, kategoriler, gonder, duzenle)
        gonderilemeyen += takip_hatasi
        ozet()  # tur sürerken gün bittiyse sonraki tur beklenmez
        listeleri_guncelle(db, liste_duzenle)
        if denenen and not okunan:
            sys.exit("Hiç ürün okunamadı.")
        if gonderilemeyen:
            sys.exit(f"{gonderilemeyen} mesaj gönderilemedi.")
        return

    bitis = time.time() + float(sys.argv[sys.argv.index("--saat") + 1]) * 3600 if "--saat" in sys.argv else float("inf")
    yaz("Bot çalışıyor. Durdurmak için Ctrl+C.")
    github = False
    while True:
        yeni = github_calisiyor()
        github = github if yeni is None else yeni
        yaz("GitHub çalışıyor, yalnızca onun okuyamadığı siteler okunacak: " + ", ".join(sorted(SITELER[s][0] for s in GITHUB_OKUYAMAZ))
            if github
            else "GitHub kendiliğinden çalışmıyor, tüm siteler okunacak")
        if not github:  # yoksa aynı haber iki kez gider
            takip()
        tur(db, yerel_kategoriler(kategoriler, github), gonder, duzenle)
        if time.time() + ayar["aralik"] >= bitis:
            yaz("Süre doldu, bot durdu.")
            return
        time.sleep(ayar["aralik"])


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Bot durduruldu.")
