import io
import json
import shutil
import tempfile
import unittest
import bot

S = 3600

class FiyatTesti(unittest.TestCase):
    def setUp(self):
        self.db, self.giden = bot.veritabani(":memory:"), []
        self.addCleanup(self.db.close)
        def ag_yok(*a, **k): raise OSError("testte ağ yok")
        self.addCleanup(setattr, bot.urllib.request, "urlopen", bot.urllib.request.urlopen); bot.urllib.request.urlopen = ag_yok
        self.addCleanup(setattr, bot, "SIK_INDIRIM", bot.SIK_INDIRIM); bot.SIK_INDIRIM = 10  # öbür testler giyimle, genel sınırla dener
        self.addCleanup(setattr, bot, "TOPLU_GUNLUK", bot.TOPLU_GUNLUK)
        self.addCleanup(setattr, bot.time, "sleep", bot.time.sleep); bot.time.sleep = lambda s: None  # yeniden denemeler testi bekletmesin

    def gor(self, fiyat, saat, gonder=None):
        u = {"ad": "A <b> & B", "url": "https://www.trendyol.com/x-p-1", "fiyat": fiyat}
        return bot.fiyati_isle(self.db, "1", u, saat * S, 10,
                               gonder or (lambda *a: self.giden.append(a)))

    def test_ilk_kayit_ve_esik(self):
        self.assertFalse(self.gor(1000, 0))
        self.assertFalse(self.gor(901, 1))
        self.assertTrue(self.gor(900, 2))
        self.assertFalse(self.gor(900, 3))  # tekrar yok

    def test_parca_parca_indirim(self):
        self.gor(1000, 0)
        self.assertFalse(self.gor(950, 1))
        self.assertTrue(self.gor(890, 2))

    def test_kisa_sureli_zam_indirim_sayilmaz(self):
        self.gor(1000, 0); self.gor(1500, 1); self.gor(1500, 5)
        self.assertFalse(self.gor(1000, 6))

    def test_kalici_zam_referans_olur(self):
        self.gor(1000, 0)
        for s in range(1, 9 * 24, 12):
            self.gor(1500, s)
        self.assertTrue(self.gor(1200, 9 * 24))
        self.assertEqual(self.giden[0][1], 1500)

    def test_sahte_indirim(self):
        """(gün, fiyat) sırasıyla izlenen ürün son fiyata inince: gönderilen eski fiyat, sahteyse None."""
        def son(*donemler, esik=10):
            self.db.close(); self.db = bot.veritabani(":memory:"); self.giden.clear(); saat = 0
            for gun, fiyat in donemler[:-1]:
                for _ in range(gun * 4):
                    self.gor(fiyat, saat); saat += 6
            self.giden.clear()
            u = {"ad": "A", "url": "https://www.trendyol.com/x-p-1", "fiyat": donemler[-1]}
            gitti = bot.fiyati_isle(self.db, "1", u, saat * S, esik, lambda *a: self.giden.append(a))
            if gitti is None:  # sahte sayılan fiyat sonraki turlarda ve bir ay sonra da gönderilmez
                self.assertEqual(self.giden, [])
                for ek in (1, 5, 24 * 20, 24 * 40):
                    self.assertFalse(bot.fiyati_isle(self.db, "1", dict(u), (saat + ek) * S, esik, lambda *a: self.fail("gönderildi")))
                return None
            return self.giden[0][1] if gitti else "indirim yok"
        self.assertIsNone(son((20, 1000), (3, 1500), 1000))              # zam geri alındı
        self.assertIsNone(son((20, 1000), (3, 1500), 950))               # zamdan öncesine göre yalnızca %5
        self.assertIsNone(son((1, 1000), (3, 1500), 1000))               # yeni izlenen ürün
        self.assertIsNone(son((20, 40000), (2, 41500), 40000, esik=3))   # telefon
        self.assertIsNone(son((9, 1000), (5, 1500), (9, 1000), (5, 1500), 1000))  # sürekli şişirilen fiyat
        self.assertEqual(son((20, 1000), (3, 1500), 800), 1000)          # gerçek indirim, ama 1.500'e göre değil 1.000'e göre
        self.assertEqual(son((10, 1000), (2, 800), (5, 1000), 800), 1000)  # arada bir yapılan gerçek indirim
        self.assertEqual(son((3, 1000), (1, 800), (2, 1000), 800), 1000)
        self.assertEqual(son((5, 1000), (12, 1500), 1000), 1500)         # uzun süren zam olağan fiyattır
        self.assertEqual(son((10, 1000), (15, 950), 890), 1000)          # zam yok, yavaş yavaş düşmüş
        self.assertEqual(son((5, 1000), 800), 1000)

    def test_gonderim_hatasinda_yeniden_dener(self):
        self.gor(1000, 0)
        def patla(*a): raise RuntimeError
        with self.assertRaises(RuntimeError):
            self.gor(800, 1, patla)
        self.assertTrue(self.gor(800, 2))

    def test_en_az_fiyat(self):
        def gor(fiyat, saat):
            u = {"ad": "T", "url": "u", "fiyat": fiyat}
            return bot.fiyati_isle(self.db, "2", u, saat * S, 3, lambda *a: None, 70000)
        self.assertFalse(gor(20000, 0))
        self.assertIsNone(self.db.execute("SELECT 1 FROM urun WHERE sku='2'").fetchone())
        gor(72000, 1)
        self.assertFalse(gor(70500, 2))  # %2,1
        self.assertTrue(gor(65000, 3))   # sınırın altına inen indirim kaçmaz

    def test_kategori_dosyasi(self):
        dosya = (bot.KLASOR / "kategoriler.txt").read_text(encoding="utf-8").splitlines()
        satirlar = [s for s in dosya if s.startswith("https")]
        k = bot.kategorileri_oku(10)
        self.assertEqual(sum(bot.sayfa_no(x[0]) == 1 for x in k), len(satirlar))
        self.assertEqual(len({x[0] for x in k}), len(k))
        self.assertLessEqual({bot.urlsplit(x[0]).netloc for x in k}, set(bot.SITELER))
        for url, indirim, *_ in k:
            if "tablet" in url or "ipad" in url:
                self.assertEqual(indirim, 4, url)
        self.assertEqual(len(bot.siraya_koy(k)), len(k))

    def test_gecersiz_adresler(self):
        for u in ("http://www.trendyol.com/a-x-c1", "https://www.trendyol.com/sr?q=a",
                  "https://www.hepsiburada.com/a-c-1", "https://www.teknosa.com/arama/a-c-1"):
            self.assertFalse(bot.gecerli_adres(u), u)
        self.assertTrue(bot.gecerli_adres("https://www.n11.com/telefon-ve-aksesuarlari/cep-telefonu?m=Apple"))
        self.assertFalse(bot.gecerli_adres("https://www.n11.com/telefon-ve-aksesuarlari/cep-telefonu?pg=2"))
        self.assertEqual(bot.urun_kimligi("https://www.n11.com/urun/a-128-gb-146535639"), "www.n11.com:146535639")

    def test_json_ld(self):
        def oge(url, **t):
            return {"item": {"name": "A &amp; B", "url": url,
                             "offers": {"price": 100, "priceCurrency": "TRY", **t}}}
        veri = {"@type": "ItemList", "itemListElement": [
            oge("/a-p-12"), oge("/b-p-13", availability="https://schema.org/OutOfStock"),
            oge("/c-p-14", priceCurrency="EUR"), oge("/numarasiz")]}
        u = bot.json_ld_ayikla(
            '<script type="application/ld+json">{bozuk,}</script>'
            '<script type="application/ld+json">' + bot.json.dumps(veri) + "</script>",
            "https://www.teknosa.com/x-c-1")
        self.assertEqual(list(u), ["www.teknosa.com:12"])
        self.assertEqual(u["www.teknosa.com:12"]["url"], "https://www.teknosa.com/a-p-12")
        self.assertEqual(u["www.teknosa.com:12"]["ad"], "A & B")

    def test_urun_adinda_kacis_isareti(self):
        ad = json.dumps('Saat 1.85\\" ekran')  # Trendyol tırnağı iki kez kaçırıyor
        u = bot.json_ld_ayikla(
            '<script type="application/ld+json">{"@type":"ItemList","itemListElement":[{"item":{"name":' + ad
            + ',"url":"/x-p-5","offers":{"price":10,"priceCurrency":"TRY"}}}]}</script>', "https://www.trendyol.com/a-x-c1")
        self.assertEqual(u["5"]["ad"], 'Saat 1.85" ekran')

    def test_vatan(self):
        def kart(no, ek=""):
            return ('<div class="product-list product-list--list-page"> <a class="product-list-link" '
                    f'href="/u-{no}.html"> <div class="product-list__product-name"> <h3>\u00dcr\u00fcn&#x2B;</h3>'
                    f"{ek}<span class='product-list__price'>137.999</span>"
                    "<!--<span class='product-list__price'>1</span>-->")
        u = bot.vatan_ayikla(
            kart(1) + kart(2, "<span class='price-basket-camp__sepet'>133.859 TL</span>")
            + kart(3, "<span class='web-ozel-fiyat'>130.000,50 TL </span>"),
            "https://www.vatanbilgisayar.com/tabletler/")
        self.assertEqual([x["fiyat"] for x in u.values()], [137999, 133859, 130000.5])
        self.assertIn("Sepette", bot.mesaj_metni(list(u.values())[1], 137999, 3.0))

    def test_sayfa_sirasi(self):
        sik = [(f"https://www.trendyol.com/s{i}", 10, 0, 0) for i in range(9)]
        seyrek = [(f"https://www.trendyol.com/g{i}", 10, 0, 60) for i in range(32)]
        simdi, sayac = 1e6, {}
        for _ in range(12):  # 10 dakikada bir, iki saat
            secilen = bot.sirasi_gelenler(self.db, seyrek + sik, simdi)
            self.assertLessEqual(len(secilen), bot.SITE_SAYFA_SINIRI)
            self.assertLessEqual(set(sik), set(secilen))
            for k in secilen:
                sayac[k] = sayac.get(k, 0) + 1
                self.db.execute("INSERT OR REPLACE INTO okuma VALUES (?,?)", (k[0], simdi))
            simdi += 600
        self.assertEqual({sayac[k] for k in seyrek}, {2})  # hepsi saatte bir okunur

    def test_arka_sayfalar(self):
        ty, ozel, koton, vatan = ("https://www.trendyol.com/a-x-c1", "https://www.trendyol.com/a-x-c1-a292-v3",
                                  "https://www.koton.com/b/?attributes_filterable_gender=Erkek",
                                  "https://www.vatanbilgisayar.com/c/")
        self.assertTrue(bot.gecerli_adres(koton))
        k = [s for u in (ty, ozel, koton, vatan) for s in bot.arka_sayfalar((u, 10, 0, 0))]
        self.assertEqual([x[0] for x in k], [ty + "?pi=2", ty + "?pi=3"] + [
            f"{koton}&page={n}" for n in (2, 3, 4, 5)])
        self.assertEqual({x[3] for x in k}, {60})
        self.assertEqual([x[3] for x in bot.arka_sayfalar((ty, 10, 0, 0), 5)], [60, 60, 180, 180])
        # Seyrek okunan kategorinin arka sayfaları daha da seyrek: sık okunanlara yer kalsın.
        self.assertEqual([x[3] for x in bot.arka_sayfalar((ty, 10, 0, 60), 5)], [120, 120, 240, 240])
        self.assertEqual(bot.sayfa_adresi(ty + "?pi=3", 2), ty + "?pi=2")
        self.assertEqual(bot.sayfa_adresi(koton + "&page=2", 1), koton)

    def test_arka_sayfa_ancak_onceki_doluysa(self):
        u = "https://www.trendyol.com/a-x-c1"
        k = [(u, 10, 0, 0)] + bot.arka_sayfalar((u, 10, 0, 0))
        def okunacak(**adet):
            self.db.execute("DELETE FROM sayfa")
            for no, n in adet.items():
                self.db.execute("INSERT INTO sayfa VALUES (?,?)", (bot.sayfa_adresi(u, int(no[1:])), n))
            return [bot.sayfa_no(x[0]) for x in bot.sirasi_gelenler(self.db, k, 1e6)]
        self.assertEqual(okunacak(), [1])
        self.assertEqual(okunacak(s1=9), [1])
        self.assertEqual(okunacak(s1=34), [1, 2])
        self.assertEqual(okunacak(s1=36, s2=36), [1, 2, 3])

    def test_saatlik_yuk(self):
        """Gerçek listede, bütün sayfalar dolu olsa bile her sayfa makul sürede okunur."""
        k = bot.kategorileri_oku(10)
        for x in k:
            self.db.execute("INSERT INTO sayfa VALUES (?,99)", (x[0],))
        simdi, okundu = 1e6, {}
        for _ in range(36):  # altı saat
            sayi = {}
            for x in bot.sirasi_gelenler(self.db, k, simdi):
                okundu.setdefault(x[0], []).append(simdi)
                self.db.execute("INSERT OR REPLACE INTO okuma VALUES (?,?)", (x[0], simdi))
                site = bot.urlsplit(x[0]).netloc
                sayi[site] = sayi.get(site, 0) + 1
            # Sayfa yükleme süresi (GitHub'da 1-2 sn) araya sayılır; 10 dakikalık aralığa en az 2 dakika payla sığmalı.
            self.assertLessEqual(max(sayi.values()) * (bot.SAYFA_ARASI + 0.5), 480)
            simdi += 600
        self.assertEqual(set(okundu), {x[0] for x in k})
        self.assertTrue(all(len(okundu[x[0]]) == 36 for x in k if x[3] == 0))
        for x in k:  # hiçbir sayfa istenen aralığın iki katından uzun beklemez
            z = okundu[x[0]] + [simdi]
            self.assertLessEqual(max(b - a for a, b in zip(z, z[1:])), max(x[3], 10) * 120, x[0])

    def test_trendyol_etiketleri(self):
        s = ('"cardType":"PRODUCT","badges":{"unknownBadge":{"title":"Hızlı Satıcı","type":"FAST_SELLER"},'
             '"topRankingBadge":{"priority":true,"title":"3","type":"MOST_FAVOURITE"}},"url":"\\u002Fx\\u002Fy-p-7?b=1",'
             '"stripBadge":{"type":"FLASH_SALE","title":"Flaş ürün"},'
             '"labels":{"topLabels":[{"label":{"name":"lowestPriceDuration","value":"14"}}]},'
             '"rating":{"average":4.504,"averageText":"4.5","totalCount":28816,"hasPhotos":true}'
             '"cardType":"PRODUCT","url":"\\u002Fz-p-8","label":{"name":"lowestPriceDuration","value":"0"},"stripBadge":{"type":"TOP_VIEWED","title":"4","color":"x"},"rating":{"average":0,"totalCount":0}')
        e = bot.trendyol_etiketleri(s)
        self.assertEqual(e, {"7": ["🔻 Son 14 günün en düşük fiyatı", "❤️ En çok favorilenen 3. ürün", "⚡ Flaş ürün",
                                   "⭐ 4,5 (28.816 değerlendirme)"], "8": ["👀 En çok gezilen 4. ürün"]})
        m = bot.mesaj_metni({"ad": "A", "url": "https://www.trendyol.com/x-p-7", "fiyat": 80,
                             "etiket": e["7"]}, 100, 20)
        self.assertIn("⚡ Flaş ürün\n⭐ 4,5 (28.816 değerlendirme)\n", m)

    def test_satis_etiketleri(self):
        s = ('"socialProofV2":{"data":{"socialProofs":{"7":[{"key":"orderCountL3D","value":"500+"},'
             '{"key":"basketCount","value":"7,2B"},{"key":"favoriteCount","value":"420,6B"}]},'
             '"listings":{"7":{"8a":{"availableQuantity":%s,"sellingOut":%s,"showSellingOutQuantity":true}}}}}')
        temel = ["🛍 Son 3 günde 500+ satıldı", "🧺 7,2 bin kişinin sepetinde"]
        self.assertEqual(bot.satis_etiketleri(s % ("null", "false"), "7"), temel)
        self.assertEqual(bot.satis_etiketleri(s % (3, "true"), "7"), temel + ["⏳ Son 3 ürün"])
        self.assertEqual(bot.satis_etiketleri(s % ("null", "true"), "7"), temel + ["⏳ Tükeniyor"])
        self.assertEqual(bot.satis_etiketleri("bozuk", "7"), [])

    def test_satici_etiketleri(self):
        def s(satici, bedava): return ('"x":{"merchantListing":{"merchant":' + json.dumps(satici) + ',"otherMerchants":[{"name":"Başka","sellerScore":'
                                       '{"value":1},"freeCargo":true}],"winnerVariant":{"freeCargo":%s}},"merchant":{"id":2}}' % bedava)
        self.assertEqual(bot.satici_etiketleri(s({"name": "Kiwi & Ev", "sellerScore": {"value": 8.4}}, "true")),
                         ["🏪 Satıcı: Kiwi & Ev (8,4 puan)", "🚚 Kargo bedava"])
        self.assertEqual(bot.satici_etiketleri(s({"name": "Yeni", "sellerScore": {"value": 0}}, "false")), ["🏪 Satıcı: Yeni"])
        self.assertEqual(bot.satici_etiketleri(s({"name": "Trendyol", "sellerScore": None}, "null")), ["🏪 Satıcı: Trendyol"])
        self.assertEqual(bot.satici_etiketleri("bozuk"), [])

    def test_diger_saticinin_fiyati(self):
        def d(ad, fiyat, stok=True, **ek): return {"name": ad, "price": {"discountedPrice": {"value": fiyat}}, "variants": [{"inStock": stok, "sellable": True}], **ek}
        def s(*digerleri): return bot.satici_etiketleri('"merchantListing":' + json.dumps({"merchant": {"name": "Rammar"}, "otherMerchants": digerleri, "winnerVariant": {"freeCargo": True}}))
        self.assertEqual(s(d("Pahalı", 2500), d("Happy Center", 2299.9), d("C", 2400)),              # tek fiyat: en ucuz olan
                         ["🏪 Satıcı: Rammar", "🏷 Diğer satıcıda 2.299,90 TL (Happy Center)", "🚚 Kargo bedava"])
        self.assertIn("🏷 Diğer satıcıda 2.500 TL (Pahalı)", s(d("Biten", 1900, stok=False), d("Pahalı", 2500)))   # stokta olmayan sayılmaz
        self.assertIn("🏷 Diğer satıcıda 2.500 TL (Pahalı)", s(d("Kapalı", 1900, variants=[{"inStock": True, "sellable": False}]), d("Pahalı", 2500)))
        for bos in ((), (d("Biten", 1900, stok=False),), ({"name": "Fiyatsız"},), (d("Yok", None),)):
            self.assertEqual(s(*bos), ["🏪 Satıcı: Rammar", "🚚 Kargo bedava"])
        m = bot.mesaj_metni({"url": "https://www.trendyol.com/x-p-1", "ad": "A", "fiyat": 80, "etiket": s(d("A & B", 90))}, 100, 20)
        self.assertIn("🏪 Satıcı: Rammar\n🏷 Diğer satıcıda 90 TL (A &amp; B)\n🚚", m)

    def test_satis_bilgisi_alinamazsa_mesaj_gider(self):
        def hata(*a, **k):
            raise OSError("ağ yok")
        eski, bekle = bot.urllib.request.urlopen, bot.SAYFA_ARASI
        bot.urllib.request.urlopen, bot.SAYFA_ARASI = hata, 0
        try:
            u = {"ad": "A", "url": "https://www.trendyol.com/x-p-7", "fiyat": 80}
            bot.satis_bilgisi_ekle(u)
            self.assertIn("80 TL", bot.mesaj_metni(u, 100, 20))
        finally:
            bot.urllib.request.urlopen, bot.SAYFA_ARASI = eski, bekle

    BEDEN_SAYFALARI = {  # her mağazanın ürün sayfasındaki yazımı: S var, M tükenmiş, 2XL var
        "www.trendyol.com": '{"merchantListing":{"merchant":{"name":"Koton"},"variants":[{"value":"S","inStock":true},{"value":"2XL","inStock":true},{"value":"M","inStock":false}],"otherMerchants":[]}}',
        "www.koton.com": '{"variants":[{"attribute_name":"Renk","options":[{"label":"GRİ","in_stock":true}]},{"attribute_key":"b","attribute_name":"Beden","options":[{"label":"S","in_stock":true},{"label":"M","in_stock":false},{"label":"2XL","in_stock":true}]}]}',
        "www.sportive.com.tr": '<script>push("x\\"attribute_name\\":\\"Renk\\",\\"options\\":[{\\"label\\":\\"Siyah\\",\\"in_stock\\":true}]},{\\"attribute_name\\":\\"Beden\\",\\"options\\":[{\\"label\\":\\"S\\",\\"in_stock\\":true},{\\"label\\":\\"M\\",\\"in_stock\\":false},{\\"label\\":\\"2XL\\",\\"in_stock\\":true}]")</script>',
        "www.mavi.com": '<script type="application/json">{"a":1}</script><script id="n" type="application/json">' + json.dumps({"__spaTransferState__": {"values": [0] * 36 + [
            [0, [-39, "8685211688180", "S", [-40, False, 13, "~11"], "~11"], [-39, "8685211688181", "M", "~12", "~13"], [-39, "8685211688182", "2XL", "~14", "inStock"]], "inStock", [-40, False, 0, "~13"], "outOfStock"]}}) + "</script>",
        "www.korayspor.com": '<script type="application/ld+json">' + json.dumps({"hasVariant": [{"size": b, "offers": {"availability": "https://schema.org/" + s}} for b, s in (
            ("2XL", "InStock"), ("S", "InStock"), ("M", "OutOfStock"))] + [{"offers": {"availability": "https://schema.org/InStock"}}]}) + "</script>",
        "www.ltbjeans.com": '<script id="__NEXT_DATA__" type="application/json">' + json.dumps({"props": {"pageProps": {"product": {"variants": [
            {"specName": "size", "specValueName": b, "quantity": n} for b, n in (("S", 42), ("M", 0), ("2XL", 1))]}}}}) + "</script>",
        "www.lcw.com": "".join(f'<button data-displayorder="1"\n data-label="{b}"\n data-size-id="13"\n type="button"\n class="option-size-box{e}"\n>' for b, e in (("S", ""), ("M", " option-size-box__out-of-stock"), ("2XL", ""))),
        "www.colins.com.tr": "".join(f'<label class="size-text" data-stock="{s}" data-name="{b}">' for b, s in (("S", "havestock"), ("M", "nostock"), ("2XL", "havestock"))),
        "www.boyner.com.tr": '"beden":"","Variants":[{"Name":"S","StockCount":3},{"Name":"M","StockCount":0},{"Name":"2XL","StockCount":97}]',
        "www.kigili.com": '<script type="application/json">{"a":1}</script><script type="application/json"> [{"id":4,"title":"Koyu / S","available":true},{"id":5,"title":"Koyu / M","available":false},{"id":6,"title":"Koyu / XX","available":true}]</script>',
    }

    def test_bedenler(self):
        for site in bot.BEDENLER:
            if site != "www.superstep.com.tr":  # Sportive ile aynı
                with self.subTest(site=site):
                    self.assertEqual(bot.beden_etiketi(site, self.BEDEN_SAYFALARI[site]), "📏 Beden: S, " + ("XXL" if "kigili" in site else "2XL"))
        def boyner(*b, **k): return bot.beden_etiketi("www.boyner.com.tr", '"Variants":' + json.dumps([{"Name": x, "StockCount": 1} for x in b]), **k)
        self.assertEqual(boyner("S"), "📏 Beden: sadece S")
        self.assertEqual(boyner("44", "40,5", "40", "44", ayakkabi=True), "📏 Numara: 40, 40.5, 44")
        self.assertEqual(boyner("XL", "XS", "3XL", "M", "S"), "📏 Beden: XS, S, M, XL, 3XL")
        self.assertEqual(boyner("40-45", "36-40"), "📏 Beden: 40-45, 36-40")         # sırası bilinmeyen, sitenin sırasıyla kalır
        for bos in ((), ("STD",), ("Tek Ebat",), ("Standart",), ("-",)): self.assertIsNone(boyner(*bos))

    def test_son_urun_hangi_bedende(self):
        def oku(ad, *stok, goster=True):
            ilan = {"merchant": {}, "variants": [{"value": b, "inStock": s} for b, s in stok], "winnerVariant": {"variantAttributes": [{"attributeName": ad, "attributeValue": "S"}]}}
            return bot.satis_etiketleri(f'"merchantListing":{json.dumps(ilan)},"listings":{{"7":{{"a":{{"availableQuantity":2,"sellingOut":true,"showSellingOutQuantity":{json.dumps(goster)}}}}}}}', "7")
        self.assertEqual(oku("Beden", ("S", True), ("M", True)), ["⏳ S bedende son 2 ürün"])
        self.assertEqual(oku("Beden", ("S", True), ("M", True), goster=False), ["⏳ S beden tükeniyor"])
        self.assertEqual(oku("Beden", ("S", True), ("M", False)), ["⏳ Son 2 ürün"])  # tek beden kalmış
        self.assertEqual(oku("Dahili Hafıza", ("S", True), ("M", True)), ["⏳ Son 2 ürün"])

    def test_beden_mesajda(self):
        istenen = []; self.addCleanup(setattr, bot, "SAYFA_ARASI", bot.SAYFA_ARASI); bot.SAYFA_ARASI = 0
        def ac(istek, timeout): istenen.append(istek.full_url); return io.BytesIO(self.BEDEN_SAYFALARI[bot.urlsplit(istek.full_url).netloc].encode())
        bot.urllib.request.urlopen = ac
        def mesaj(url, *etiket):
            u = {"ad": "Mont", "url": url, "fiyat": 80.0, "etiket": list(etiket)}; bot.satis_bilgisi_ekle(u); bot.satis_bilgisi_ekle(u); return u, bot.mesaj_metni(u, 100, 20)
        u, m = mesaj("https://www.koton.com/mont-1/", "📊 Son 5 günde", "#erkekgiyim #koton")
        self.assertIn("20 TL daha ucuz\n📏 Beden: S, 2XL\n📊 Son 5 günde\n\n#koton #bedenS #beden2XL #250tlaltı #500tlaltı #1000tlaltı\n\n<i>Fiyat ve bedenler ", m)
        self.assertEqual(istenen, ["https://www.koton.com/mont-1/?format=json"])
        _, m = mesaj("https://www.trendyol.com/x-p-7", "#ayakkabı #nike"); self.assertIn("📏 Numara: S, 2XL\n🏪 Satıcı: Koton\n", m)
        _, m = mesaj("https://www.trendyol.com/x-p-8", "#telefon"); self.assertIn("🏪", m); self.assertNotIn("📏", m); self.assertNotIn("bedenler", m)
        n = len(istenen); mesaj("https://www.boyner.com.tr/x-p-1", "#saat"); mesaj("https://www.teknosa.com/x-p-1", "#erkekgiyim"); self.assertEqual(len(istenen), n)
        self.BEDEN_SAYFALARI = {"www.trendyol.com": '{"merchantListing":{"merchant":{"name":"Koton"},"variants":[{"value":"S"}]}}'}   # sayfa değişmiş
        _, m = mesaj("https://www.trendyol.com/x-p-9", "#erkekgiyim"); self.assertNotIn("📏", m); self.assertIn("🏪 Satıcı: Koton", m)
        giden = []; asil = bot.telegrama_gonder; self.addCleanup(setattr, bot, "telegrama_gonder", asil); bot.telegrama_gonder = lambda ayar, metin, *a: giden.append(metin)
        bot.mesaj_duzenle({}, 5, [(u, 100.0, 20.0)], 82.0, False)                      # indirim geri gelince eski bedenler yazılmaz
        self.assertIn("<b>82 TL</b>", giden[0]); self.assertNotIn("beden", giden[0].lower())

    def test_itopya_kalkti(self):
        for t, d in (("ara", ("www.itopya.com", 9e9, 1)), ("ara", ("www.n11.com", 9e9, 1)), ("okuma", ("https://www.itopya.com/monitor_k5?pg=5", 1))):
            self.db.execute(f"INSERT INTO {t} VALUES ({','.join('?' * len(d))})", d)
        self.db.execute("PRAGMA user_version = 1"); self.db.commit()
        klasor = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, klasor, True)
        yol = klasor + "/f.db"; y = bot.sqlite3.connect(yol); self.db.backup(y); y.close()
        db = bot.veritabani(yol); self.addCleanup(db.close)
        self.assertEqual((db.execute("SELECT site FROM ara").fetchall(), db.execute("SELECT * FROM okuma").fetchall()), ([("www.n11.com",)], []))
        bot.tur(db, [], None)                                                          # tanınmayan site turu çökertmez

    def test_ltb_hizli_acilir(self):
        u = "https://www.ltbjeans.com/tr-TR/erkek"; k = [(u, 10, 0, 0)] + bot.arka_sayfalar((u, 10, 0, 0))
        def okunacak(**adet):
            self.db.execute("DELETE FROM sayfa")
            for no, n in adet.items(): self.db.execute("INSERT INTO sayfa VALUES (?,?)", (bot.sayfa_adresi(u, int(no[1:])), n))
            return sorted(bot.sayfa_no(x[0]) for x in bot.sirasi_gelenler(self.db, k, 1e6))
        self.assertEqual(okunacak(), [1])
        self.assertEqual(okunacak(s1=12), list(range(1, 12)))
        self.assertEqual(okunacak(s1=12, s2=12, s3=5, s4=0), [1, 2, 3])                  # kategori 3. sayfada bitiyor
        self.assertEqual(okunacak(s1=12, s2=12, s3=0), [1, 2, 3])

    def test_github_calisirken_yalniz_okuyamadiklari(self):
        k = bot.kategorileri_oku(10)
        self.assertEqual(bot.yerel_kategoriler(k, False), k)
        kalan = {bot.urlsplit(x[0]).netloc for x in bot.yerel_kategoriler(k, True)}
        self.assertEqual(kalan, bot.GITHUB_OKUYAMAZ)

    def test_yurt_disi_yonlendirme(self):
        """Yabancı sayfaya yönlendiren site, isteği reddetmiş gibi bir süre rahat bırakılır."""
        class Yanit:
            def __init__(self, url): self.url = url
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self): return b"<title>Men</title>"
        eski = bot.urllib.request.urlopen
        self.addCleanup(setattr, bot.urllib.request, "urlopen", eski)
        for url, son, engel in (
                ("https://www.mavi.com/erkek/jean/c/2", "https://us.mavi.com/", True),
                ("https://www.ltbjeans.com/tr-TR/erkek", "https://www.ltbjeans.com/en-NL/erkek", True),
                ("https://www.ltbjeans.com/tr-TR/erkek", "https://www.ltbjeans.com/tr-TR/erkek", False)):
            bot.urllib.request.urlopen = lambda istek, timeout: Yanit(son)
            if engel:
                self.assertRaises(bot.SiteEngeli, bot.kategoriyi_cek, url)
            else:
                self.assertEqual(bot.kategoriyi_cek(url), {})

    def test_ltb(self):
        def urun(no, fiyat, para="TRY-TR"):
            return {"variantId": no, "productName": "Siyah Mont ", "slug": f"siyah-mont-p-{no}",
                    "price": {"newPrice": fiyat, "oldPrice": 999, "currencyCode": para}}
        adres = "https://www.ltbjeans.com/tr-TR/erkek"
        veri = {"props": {"pageProps": {"productList": {"products": {"data": [
            urun(7, 949.99), urun(8, 20.5, "EUR-EU"), urun(9, 0), {"variantId": 10}]}}}}}
        u = bot.ltb_ayikla(f'<script id="__NEXT_DATA__" type="x">{json.dumps(veri)}</script>', adres)
        self.assertEqual(u, {"www.ltbjeans.com:7": {
            "ad": "Siyah Mont", "url": "https://www.ltbjeans.com/tr-TR/siyah-mont-p-7", "fiyat": 949.99}})
        self.assertEqual(bot.ltb_ayikla("<html></html>", adres), {})
        self.assertTrue(bot.gecerli_adres(adres))
        self.assertEqual(bot.urun_kimligi("https://www.ltbjeans.com/tr-TR/siyah-mont-p-7"), "www.ltbjeans.com:7")
        # Site sayfaları sıfırdan sayar: 2. sayfa pageIndex=1
        self.assertEqual(bot.sayfa_adresi(adres, 2), adres + "?pageIndex=1")
        self.assertEqual(bot.sayfa_no(adres + "?pageIndex=1"), 2)
        self.assertEqual(bot.sayfa_adresi(adres + "?pageIndex=2", 1), adres)

    def test_mavi(self):
        def kart(no, fiyat):
            return (f'<li spa class="product-list-item" data-product-code="{no}" data-page="0"><a href="/lacivert-mont/p/{no}">'
                    f'</a><h3 class="n"><!----> Lacivert &amp; Gri Mont <!----></h3><data _x="" class="price" value="{fiyat}">'
                    '899,99 TL</data><del class="old-price">1.499,99 TL</del></li>')
        adres = "https://www.mavi.com/erkek/dis+giyim/mont/c/2"
        self.assertTrue(bot.gecerli_adres(adres))
        self.assertFalse(bot.gecerli_adres("https://www.mavi.com/kadin/mont/c/1"))
        u = bot.mavi_ayikla(kart("0S1-82", "899.99") + kart("0S2-9", "0") + '<li data-product-code="bozuk">', adres)
        self.assertEqual(u, {"www.mavi.com:0S1-82": {
            "ad": "Lacivert & Gri Mont", "url": "https://www.mavi.com/lacivert-mont/p/0S1-82", "fiyat": 899.99}})
        self.assertEqual(bot.urun_kimligi("https://www.mavi.com/lacivert-mont/p/0S1-82"), "www.mavi.com:0S1-82")

    def test_koton(self):
        kart = ('js-product-wrapper product-item " data-sku="86" data-pk="1629089" '
                'data-url="/jean-siyah-4234974-2/" data-price= "749.99" > '
                '<div class="js-ga4-product-item" style="x"> { "item_name": "Jean &amp; Pantolon", '
                '"price": 749.99 , "item_variant": "S\u0130YAH|32|34" } </div>')
        u = bot.koton_ayikla(kart + 'js-product-wrapper product-item bozuk',
                             "https://www.koton.com/erkek-giyim/")
        self.assertEqual(u, {"www.koton.com:1629089": {
            "ad": "Jean & Pantolon (S\u0130YAH)", "fiyat": 749.99,
            "url": "https://www.koton.com/jean-siyah-4234974-2/"}})

    def test_mesaj_siniri(self):
        fiyat = [100]
        eski, bekle = bot.kategoriyi_cek, bot.SAYFA_ARASI
        bot.SAYFA_ARASI = 0
        bot.kategoriyi_cek = lambda url: {
            str(i): {"ad": "x", "url": url, "fiyat": fiyat[0]} for i in range(30)}
        try:
            k, g = [("https://www.koton.com/erkek-mont/", 9, 0, 0)], lambda *a: self.giden.append(a)
            bot.tur(self.db, k, g)
            fiyat[0] = 50
            self.assertEqual(bot.tur(self.db, k, g), (1, 30, 0))
            self.assertEqual(len(self.giden), 20)
            bot.tur(self.db, k, g); bot.tur(self.db, k, g)
            self.assertEqual(len(self.giden), 30)  # kalanlar gelir, tekrar olmaz
        finally:
            bot.kategoriyi_cek, bot.SAYFA_ARASI = eski, bekle

    def kampanya_kur(self, en_az=10):
        """Koton'da 30 ürün; fiyat[i] değiştirilip don() ile yeni tur döndürülür."""
        fiyat, saat = {i: 100 for i in range(30)}, [1e9]
        for ad, yeni in (("kategoriyi_cek", lambda url: {
                str(i): {"ad": f"Kazak {i}", "url": f"https://www.koton.com/{i}", "fiyat": f, "etiket": [f"e{i}"]}
                for i, f in fiyat.items()}), ("SAYFA_ARASI", 0)):
            self.addCleanup(setattr, bot, ad, getattr(bot, ad)); setattr(bot, ad, yeni)
        self.addCleanup(setattr, bot.time, "time", bot.time.time); bot.time.time = lambda: saat[0]
        def don(gonder=None, dakika=10):
            self.giden.clear(); saat[0] += dakika * 60
            bot.tur(self.db, [("https://www.koton.com/erkek-mont/", en_az, 0, 0)],
                    gonder or (lambda *a: self.giden.append(a)))
            return self.giden
        don()
        return fiyat, don

    def test_kampanya_tek_mesaj(self):
        fiyat, don = self.kampanya_kur()
        for i in range(4): fiyat[i] = 80
        self.assertEqual([len(a) for a in don()], [3] * 4)      # sınıra kadar ayrı mesaj
        for i in range(4, 14): fiyat[i] = 60 + i
        (liste,), = don()                                        # fazlası tek mesaj
        self.assertEqual([u["fiyat"] for u, *_ in liste], list(range(64, 74)))
        self.assertEqual(don(), [])                              # tekrar yok
        fiyat[20] = fiyat[21] = fiyat[22] = 50
        self.assertEqual(don(), [])                              # aynı marka bir saat bekler
        fiyat[21], fiyat[22] = 100, 40
        self.assertEqual(don(), [])
        g = don(dakika=45)                                       # beklerken biten indirim gitmez
        self.assertEqual([(u["fiyat"], e, u["etiket"]) for u, e, _ in g], [(40, 100, ["e22", "#erkekgiyim #kazak #koton"]), (50, 100, ["e20", "#erkekgiyim #kazak #koton"])])
        fiyat[21] = 50
        self.assertEqual(len(don()), 1)                          # yeniden inince haber verilir

    def test_kampanya_sayfalara_yayilinca(self):
        """Sınır tur boyunca sayılır: ilk sayfadan ayrı gidenler de hesaba katılır."""
        for ilk, sonra, beklenen in ((2, 4, ["tek"] * 2 + [4]), (4, 2, ["tek"] * 4 + [2]), (4, 1, ["tek"] * 5), (2, 2, ["tek"] * 4)):
            with self.subTest(ilk=ilk, sonra=sonra):
                self.db.close(); self.db = bot.veritabani(":memory:")
                fiyat, don = self.kampanya_kur()
                bot.kategoriyi_cek = lambda url: {
                    f"{url}{i}": {"ad": "Defacto Mont", "url": f"https://www.trendyol.com/x-p-{i}", "fiyat": f, "satis": 1}
                    for i, f in fiyat.items() if (i < 10) == ("mont" in url)}
                k = [(f"https://www.trendyol.com/{a}", 10, 0, 0) for a in ("mont-x-c1", "pantolon-x-c2")]
                giden, g = [], lambda *a: giden.append(len(a[0]) if isinstance(a[0], list) else "tek")
                bot.tur(self.db, k, g)
                for i in range(ilk): fiyat[i] = 50
                for i in range(sonra): fiyat[10 + i] = 50
                bot.tur(self.db, k, g)
                self.assertEqual(giden, beklenen)

    def test_kampanya_gonderilemezse_kaybolmaz(self):
        fiyat, don = self.kampanya_kur()
        for i in range(10): fiyat[i] = 50
        def hata(*a): raise RuntimeError("ağ yok")
        self.assertEqual(don(hata), [])
        self.assertEqual(len(don()[0][0]), 10)
        self.assertEqual(don(dakika=90), [])

    def test_telefon_kampanyaya_katilmaz(self):
        fiyat, don = self.kampanya_kur(en_az=3)
        for i in range(8): fiyat[i] = 95
        self.assertEqual([len(a) for a in don()], [3] * 8)

    def test_kampanya_metni(self):
        def u(ad, fiyat, no): return {"ad": ad, "url": f"https://www.trendyol.com/x-p-{no}", "fiyat": fiyat}
        liste = [(u(f"DEFACTO Kazak <{i}>", 60, i), 100, 40.0) for i in range(12)] + [(u("Defacto Mont", 88, 99), 100, 12.0)]
        m = bot.kampanya_metni(liste)
        self.assertTrue(m.startswith("🔥 <b>13 üründe indirim</b> · DeFacto · Trendyol\n%12 ile %40 arası\n"))
        self.assertIn("&lt;9&gt;", m); self.assertEqual((m.count("</b> (%"), m.count("<blockquote expandable>")), (0, 1))
        self.assertIn('\n11. <a href="https://www.trendyol.com/x-p-10">DEFACTO Kazak &lt;10&gt;</a> 100 → 60 TL (%40)\n', m)
        self.assertIn("13. <a href=\"https://www.trendyol.com/x-p-99\">Defacto Mont</a> 100 → 88 TL (%12)</blockquote>\n", m)
        self.assertNotIn("blockquote", bot.kampanya_metni(liste[:10]))
        renkler = [(u(f"Kazak ({r})", 60, r), 100, 40.0) for r in ("mavi", "kırmızı")] + liste[:4]
        self.assertIn("<b>5 üründe indirim</b>", bot.kampanya_metni(renkler))   # sayı, listede görünenle aynı
        self.assertEqual({bot.marka(u(a, 1, 1)) for a in ("SİNBO Kettle",)}, {"Sinbo · Trendyol"})
        for ad, adet in (("Ç" * 300, 150), ("Ş", 200), ("Defacto Erkek 7'li Pamuklu Görünümlü Patik Çorap I2943AXNS", 48), ("😀" * 60, 90)):
            uzun = [(u(f"{i} {ad}", 9e5, i), 1e6 + i, 10.0) for i in range(adet)]
            parcalar = bot.kampanya_bol(uzun)
            self.assertEqual([x for p in parcalar for x in p], uzun)              # hiçbir ürün düşmez
            self.assertEqual(len(parcalar) == 1, adet == 48)
            for p in parcalar:
                m = bot.kampanya_metni(p, bitti=True)
                self.assertLess(len(bot.duz_yazi(m).encode("utf-16-le")) // 2, 4096)   # Telegram sınırları
                self.assertLessEqual(len(bot.re.findall("<[a-z]", m)), 100)
                for x, *_ in p: self.assertIn(x["url"] + '"', m)

    def test_uzun_kampanya_bolunur(self):
        """Parçalardan biri gönderilemezse yalnızca o parça sonra yeniden denenir."""
        liste = [(str(i), "Koton", f"Kazak {i}", f"https://www.koton.com/{i}", 100, 80, 10, "[]") for i in range(150)]
        self.db.executemany("INSERT INTO bekleyen VALUES (?,?,?,?,?,?,?,?)", liste)
        giden, bot.TOPLU_GUNLUK = [], 1000
        def gonder(parca):
            if len(giden) == 1 and not hata: hata.append(1); raise OSError("ağ yok")
            giden.append([u["sku"] for u, *_ in parca])
        hata = []
        mesaj, urun, hatali = bot.bekleyenleri_gonder(self.db, 1e9, bot.Counter(), None, gonder)
        self.assertEqual((mesaj, urun, hatali), (1, len(giden[0]), 1))
        self.assertEqual(bot.bekleyenleri_gonder(self.db, 1e9 + 600, bot.Counter(), None, gonder), (0, 0, 0))   # marka bir saat bekler
        bot.bekleyenleri_gonder(self.db, 1e9 + 4000, bot.Counter(), None, gonder)
        self.assertEqual(sorted(s for p in giden for s in p), sorted(x[0] for x in liste))

    def test_toplu_gunluk_sinir(self):
        """Markanın günde en yüksek indirimli 20 ürünü gider, kalanlar sayıyla yazılır ve sonra da gönderilmez."""
        def ekle(bas, adet, yeni, ad="Kazak"): self.db.executemany("INSERT INTO bekleyen VALUES (?,?,?,?,?,?,?,?)", [(str(i), "Koton", f"{ad} {i}", f"https://www.koton.com/{i}", 100, yeni + (i - bas) / 10, 10, "[]") for i in range(bas, bas + adet)])
        giden, t = [], bot.datetime(2027, 1, 5, 10).timestamp()
        def don(saat): giden.clear(); return bot.bekleyenleri_gonder(self.db, t + saat * 3600, bot.Counter(), lambda *a: giden.append(a), giden.append)
        def bekleyen(): return self.db.execute("SELECT COUNT(*) FROM bekleyen").fetchone()[0]
        ekle(0, 60, 50); self.db.execute("INSERT INTO bekleyen VALUES ('r', 'Koton', 'Kazak 19 (mavi)', 'https://www.koton.com/r', 100, 51.9, 10, '[]')")
        self.assertEqual(don(0), (1, 21, 0)); self.assertEqual({u["sku"] for u, *_ in giden[0]}, {str(i) for i in range(20)} | {"r"})   # rengi ayrı ürün sayılmaz
        m = bot.kampanya_metni(giden[0]); self.assertIn("<b>20 üründe indirim</b>", m); self.assertIn("\n➕ Bu markada 40 üründe daha indirim var.\n", m); self.assertNotIn("➕", bot.kampanya_metni(giden[0], bitti=True))
        self.assertEqual(bekleyen(), 0)
        ekle(100, 30, 30); self.assertEqual(don(2), (0, 0, 0)); self.assertEqual((giden, bekleyen()), ([], 0))                     # aynı gün hak doldu
        ekle(200, 12, 30); self.assertEqual(don(24), (1, 12, 0)); self.assertNotIn("➕", bot.kampanya_metni(giden[0]))             # ertesi gün yeniden
        ekle(300, 30, 40); self.assertEqual(don(26), (1, 8, 0)); self.assertIn("22 üründe daha", bot.kampanya_metni(giden[0]))

    def test_toplu_sinir_hata(self):
        """Mesaj gönderilemezse hak harcanmaz, hiçbir ürün silinmez."""
        self.db.executemany("INSERT INTO bekleyen VALUES (?,?,?,?,?,?,?,?)", [(str(i), "Koton", f"K {i}", f"https://www.koton.com/{i}", 100, 50, 10, "[]") for i in range(30)])
        def hata(*a): raise OSError("ağ yok")
        self.assertEqual(bot.bekleyenleri_gonder(self.db, 1e9, bot.Counter(), None, hata), (0, 0, 1)); self.assertEqual(self.db.execute("SELECT COUNT(*) FROM bekleyen").fetchone()[0], 30)
        self.assertEqual(bot.bekleyenleri_gonder(self.db, 1e9 + 60, bot.Counter(), None, lambda p: None), (1, 20, 0))

    def test_eski_kampanya_mesaji_yenilenir(self):
        """İlk 10 ürünü gösteren eski toplu mesaj bir kez düzenlenir, kısa olanlara dokunulmaz."""
        import os, tempfile
        yol = os.path.join(tempfile.mkdtemp(), "x.db"); db = bot.veritabani(yol)
        for no, adet in ((60, 48), (61, 6), (62, 1)):
            bot.gonderiyi_kaydet(db, no, [({"sku": f"{no}-{i}", "ad": f"K{i}", "url": f"https://www.koton.com/{i}", "fiyat": 80}, 100, 20.0) for i in range(adet)], 1e9)
        db.execute("PRAGMA user_version = 0"); db.commit(); db.close()
        for beklenen in ([(60, 48, False)], []):
            db, giden = bot.veritabani(yol), []
            bot.bitenleri_isaretle(db, 1e9 + 60, lambda no, liste, son, bitti: giden.append((no, len(liste), bitti)))
            self.assertEqual(giden, beklenen); db.close()

    def test_istek_arasi(self):
        """Yükleme süresinin en çok 2 saniyesi araya sayılır: yavaşlayan siteye daha sık gidilmez."""
        for yukleme, beklenen in ((1, 8), (2, 8), (6, 12)):
            with self.subTest(yukleme=yukleme):
                self.db.close(); self.db = bot.veritabani(":memory:"); saat, istek = [1e9], []
                def cek(url): istek.append(saat[0]); saat[0] += yukleme; return {}
                def bekle(s): saat[0] += s
                for n, ad, yeni in ((bot, "kategoriyi_cek", cek), (bot.time, "time", lambda: saat[0]), (bot.time, "sleep", bekle)):
                    self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, yeni)
                bot.tur(self.db, [(f"https://www.trendyol.com/a-x-c{i}", 10, 0, 0) for i in range(4)], None)
                self.assertEqual([b - a for a, b in zip(istek, istek[1:])], [beklenen] * 3)

    def test_konu_etiketi(self):
        t = "https://www.trendyol.com/"
        def e(adres, ad): return bot.konu_etiketi(adres, {"ad": ad, "url": t + "x-p-1"})
        self.assertEqual(e(t + "iphone-ios-cep-telefonlari-x-c164462", "Apple iPhone 17"), "#elektronik #telefon #apple")
        self.assertEqual(e(t + "nike-erkek-ayakkabi-x-b44-g2-c114", "Nike Air"), "#ayakkabı #nike")
        self.assertEqual(e(t + "nike-erkek-ayakkabi-x-b44-g2-c114", "Nike Air Max Erkek Koşu Ayakkabısı"), "#ayakkabı #sporayakkabı #nike")
        self.assertEqual(e(t + "koton-erkek-kazak-x-b38-g2-c1092", "Koton Basic"), "#erkekgiyim #kazak #koton")
        self.assertEqual(e(t + "new-balance-erkek-ayakkabi-x-b128-g2-c114", "New Balance 530"), "#ayakkabı #newbalance")
        self.assertEqual(e(t + "pull-bear-erkek-mont-x-b592-g2-c118", "Pull & Bear Mont"), "#erkekgiyim #mont #pullbear")
        self.assertEqual(e(t + "su-isitici-kettle-x-c101508", "Arzum Kettle"), "#mutfak #çay")
        genel = t + "elektrikli-ev-aletleri-x-c1104"  # karışık sayfada ürün adına bakılır
        self.assertEqual([e(genel, a) for a in ("Fakir Dikey SÜPÜRGE", "Sinbo SU ISITICISI", "Kumtel Isıtıcı", "Vestel Vantilatör")],
                         ["#evaletleri #süpürge", "#mutfak #çay", "#evaletleri #ısıtıcı", "#evaletleri #vestel"])
        belirsiz = [x[0] for x in bot.kategorileri_oku(10) if bot.re.fullmatch("#evaletleri( #vestel)?", e(bot.sayfa_adresi(x[0], 1), "?"))
                    and not bot.re.search(bot.GENEL_SAYFA, bot.sayfa_adresi(x[0], 1).rstrip("/"))]
        self.assertEqual(belirsiz, [])  # listeye eklenen her kategorinin etiketi olmalı
        u = {"ad": "Nike Air", "url": t + "x-p-1", "fiyat": 80, "etiket": ["⭐ 4,5", "#ayakkabı #nike", "🧺 5 kişi"]}
        self.assertIn("⭐ 4,5\n🧺 5 kişi\n\n#nike #250tlaltı #500tlaltı #1000tlaltı\n\n<i>Fiyat", bot.mesaj_metni(u, 100, 20))
        v = {**u, "etiket": ["#erkekgiyim #nike"], "ad": "Nike Mont"}
        self.assertIn("\n#ayakkabı #nike #erkekgiyim\n", bot.kampanya_metni([(u, 100, 20.0), (v, 100, 20.0)]))

    def test_kategori(self):
        def k(ana, ad, adres=""): return bot.alt_kategori(ana, bot.adres_yazisi(ad), adres)
        G, A, M = "erkekgiyim", "ayakkabı", "mutfak"
        for ana, ad, beklenen in (
                (G, "Koton Uzun Kollu Üç İplik Şardonlu Bisiklet Yaka Baskılı Sweatshirt", "sweatshirt"), (G, "Defacto Slim Fit Polo Yaka Triko Kazak", "kazak"), (G, "Mavi Gömlek Yaka Kot Ceket", "ceket"),
                (G, "Skinny Fit Erkek Jean Pantolon", "jean"), (G, "Kargo Pantolon", "pantolon"), (G, "Calvin Klein Jeans Beyaz Erkek T-Shirt LV04", "tişört"), (G, "2'li Takım Sweatshirt Eşofman Altı", "eşofman"),
                (G, "Erkek 7'li Pamuklu Patik Çorabı", "çorap"), (G, "ŞİŞME MONT", "mont"), (G, "Suni Deri Kemer", "kemer"), (G, "Şişme Mont Gömlek Yaka Cepli", "mont"), (G, "Erkek Dokuma Bere", "şapka"), (G, "Kısa Kollu Basic", None), (G, "Takım", None),
                (A, "Nike Halı Saha Ayakkabısı", "sporayakkabı"), (A, "New Balance Günlük Spor Ayakkabısı", "sneaker"), (A, "Hakiki Deri Bot", "bot"), (A, "adidas TERREX", None),
                (M, "Bosch Filtre Kahve Makinesi", "kahve"), (M, "Emsan Paslanmaz Çelik Kettle", "çay"), (M, "Düdüklü Tencere Seti", "tencere"), (M, "Yoğurt Yapma Makinesi", None), ("kişiselbakım", "Philips Yüz/Saç/Sakal Tıraş Makinesi, Islak&Kuru", "tıraş"), ("kişiselbakım", "Saç Kurutma Makinesi", "saçbakım"), ("evaletleri", "Vantilatör", None)):
            self.assertEqual(k(ana, ad), beklenen, ad)
        self.assertEqual(k(G, "Basic Regular Fit", "koton-erkek-kazak"), "kazak")   # ad yetmezse sayfa adresi
        self.assertEqual(k(G, "Triko Kazak", "koton-erkek-mont"), "kazak")          # ad önce gelir
        s = bot.kategori_satiri
        self.assertEqual([s(["⭐ 4,5", "#erkekgiyim #kazak #koton"]), s(["#telefon #apple"]), s(["#mutfak"]), s(["#erkekgiyim #koton"]), s(["⭐ 4"]), s([])],
                         ["👕 Giyim › Kazak", "📱 Elektronik › Telefon", "🍳 Mutfak", "👕 Giyim", "", ""])
        self.assertEqual([k for _, k in bot.KONULAR if not s(["#" + k.replace(" ", " #")])], [])           # her etiketin kategorisi var
        etiketler = [e for alt in bot.ALT_KATEGORILER.values() for e, *_ in alt] + [*bot.KONU_KATEGORISI] + [*bot.ANA_KATEGORILER]
        self.assertEqual(len(etiketler), len(set(etiketler)))                        # aynı etiket iki kategoride olmasın

    def test_kategorili_mesajlar(self):
        def u(no, ad, etiket, fiyat=60.0): return {"ad": ad, "url": f"https://www.trendyol.com/x-p-{no}", "fiyat": fiyat, "etiket": ["⭐ 4,5 (20 değerlendirme)", etiket]}
        def oku(m): return [(x["ad"], x["eski"], x["fiyat"], x["sira"], x["kategori"]) for x in bot.mesaj_urunleri(self.kanal_govdesi(m))]
        a = {**u(1, "Koton Kazak", "#erkekgiyim #kazak #koton"), "sira": 7}
        self.assertTrue(bot.mesaj_metni(a, 100, 40).startswith("7️⃣ 🔥 <b>%40 indirim</b> · Trendyol\n👕 #erkekgiyim › #kazak\n\n<a "))
        self.assertEqual(bot.mesaj_metni(a, 100, 40).replace("tlaltı", "").count("#"), 6)                  # etiketler altta yinelenmez, marka altta kalır
        self.assertNotIn("#", bot.mesaj_metni({**a, "etiket": ["⭐ 4"]}, 100, 40).replace("#250tlaltı #500tlaltı #1000tlaltı", ""))
        for m in (bot.mesaj_metni(a, 100, 40), bot.bitti_metni(a, 100, 100)): self.assertEqual(oku(m), [("Koton Kazak", 100.0, 60.0, 7, "👕 Giyim › Kazak")])
        self.assertEqual(oku(bot.mesaj_metni({**a, "etiket": ["#mutfak #kahve"]}, 100, 40).replace("🍳 #mutfak › #kahve\n", "").replace("\n<i>", "\n#mutfak #kahve\n\n<i>"))[0][4], "🍳 Mutfak › Kahve makinesi")  # eski mesaj
        for adet in (2, 6):                                                          # az üründe satırlar açıkta, çoksa kategori kategori kapalı
            liste = [(u(i, f"Defacto Mont {i}", "#erkekgiyim #mont #defacto", 50.0 + i), 100.0, 50.0 - i) for i in range(adet)]
            liste += [(u(20 + i, f"Defacto Çorap {i}", "#erkekgiyim #çorap #defacto", 60.0 + i), 100.0, 40.0 - i) for i in range(adet + 1)]
            liste[0][0]["sira"] = 11; m = bot.kampanya_metni(liste)
            self.assertEqual(m.count("<blockquote expandable>"), 2 if adet == 6 else 0); self.assertIn(f"%{41 - adet - 1} ile %50 arası", m)
            self.assertLess(m.index(f"<b>👕 Giyim › Çorap</b> ({adet + 1})"), m.index(f"<b>👕 Giyim › Mont ve kaban</b> ({adet})"))
            self.assertEqual(oku(m), [(f"Defacto Çorap {i}", 100.0, 60.0 + i, 11 + i, "👕 Giyim › Çorap") for i in range(adet + 1)]
                             + [(f"Defacto Mont {i}", 100.0, 50.0 + i, 12 + adet + i, "👕 Giyim › Mont ve kaban") for i in range(adet)])
        def x(ad, oran, kategori): return {"ad": ad, "url": "https://x.com/" + ad, "eski": 10.0, "fiyat": 5.0, "oran": oran, "bitti": False, "kategori": kategori}
        s = bot.duz_yazi(bot.saatlik_metni(bot.datetime(2026, 8, 3, 9), bot.datetime(2026, 8, 3, 10), [x("A", 90, "🍳 Mutfak"), x("B", 20, "👕 Giyim › Mont ve kaban"), x("C", 30, "👕 Giyim › Kazak"), x("D", 10, "")]))
        self.assertEqual(bot.re.findall(r"(?m)^(?:\d\.|[🥇🥈🥉]) .*$", s), ["🥇 🍳 A", "🥈 👕 C", "🥉 👕 B", "4. D"])   # sıra yalnızca indirime göre

    def test_magazalar(self):
        """Her mağazanın sayfasından alınmış küçük örnekler: doğru fiyat, tükenen ve izlenmeyen ürün yok."""
        def oku(adres, sayfa):
            self.assertTrue(bot.gecerli_adres(adres), adres)
            return bot.AYIKLAYICILAR[bot.urlsplit(adres).netloc](sayfa, adres)

        def ozet(urunler): return [(k.split(":")[1], u["ad"], u["fiyat"], "aciklama" in u) for k, u in urunler.items()]

        def lcw(no, stok=5, sepet=None): return json.dumps({
            "HasCampaignBanners": False, "ModelUrl": f"/kazak-o-{no}", "ProductDescription": "Erkek Kazak ", "PriceValue": 1199.99,
            "CurrencyCode": "TL", "AvailableStock": stok, "GroupOptions": [{"CampaignBadges": [{"DiscountedPrice": 1.0}]}],
            "CampaignBadges": [{"Description": "Sepette İndirim", "ShowDiscountedPrice": True, "DiscountedPrice": sepet}] if sepet else []},
            ensure_ascii=False, separators=(",", ":"))
        r = oku("https://www.lcw.com/erkek-triko-t-8000003", f"x=[{lcw(1)},{lcw(2, sepet=599.99)},{lcw(3, stok=0)}]")
        self.assertEqual(ozet(r), [("1", "Erkek Kazak", 1199.99, False), ("2", "Erkek Kazak", 599.99, True)])
        self.assertEqual(bot.marka(r["www.lcw.com:1"]), "LC Waikiki")
        self.assertEqual(bot.konu_etiketi("https://www.lcw.com/erkek-triko-t-8000003", r["www.lcw.com:1"]), "#erkekgiyim #kazak #lcwaikiki")

        renkler = [{"name": "Erkek  Siyah Mont", "url": "/p/mont-7", "price": "1899,90 TL", "specialPrice": "0,00 TL", "hasSpecialPrice": False},
                   {"name": "Erkek Mavi Mont", "url": "/p/mont-8", "price": "1899,90 TL", "specialPrice": "999,95 TL", "hasSpecialPrice": True}]
        r = oku("https://www.colins.com.tr/c/erkek-mont-243", f"<div data-variants='{json.dumps(renkler)}'>")
        self.assertEqual(ozet(r), [("7", "Erkek Siyah Mont", 1899.9, False), ("8", "Erkek Mavi Mont", 999.95, False)])

        def kigili(no, sepet=""): return (f'<product-card class="a"><a href="/products/gomlek-kk{no}"><img></a><a href="/products/gomlek-kk{no}" class="b"'
                                          f' datalayer-price="1499.00" datalayer-discount="0.00" >Koyu Gömlek</a><a href="/products/baska"></a>{sepet}</product-card>')
        r = oku("https://www.kigili.com/collections/erkek-gomlek", kigili(1) + kigili(2, "<div> Sepette 1.049,30 TL </div>") + "<div>Sepette 5 TL</div>")
        self.assertEqual(ozet(r), [("gomlek-kk1", "Koyu Gömlek", 1499.0, False), ("gomlek-kk2", "Koyu Gömlek", 1049.3, True)])
        self.assertEqual(r["www.kigili.com:gomlek-kk1"]["url"], "https://www.kigili.com/products/gomlek-kk1")

        def boyner(no, tur, stok=3): return {"Url": f"loft-mont-p-{no}", "Title": "Loft Mont", "Stock": stok,
                                             "PriceInfo": {"Price": "1.649,95", "OldPrice": "3.299,90", "CampaignType": tur}}
        r = oku("https://www.boyner.com.tr/erkek-mont-x-g3730-c23896554", '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(
            {"props": {"pageProps": {"initialState": {"dsListingSearchService": {"queries": {"getFilters(1)": {}, "getProducts(1)": {"data": {
                "Products": [boyner(1, "bestOffer"), boyner(2, "inBasketWithDiscount"), boyner(3, "", 0)]}}}}}}}}) + "</script>")
        self.assertEqual(ozet(r), [("1", "Loft Mont", 1649.95, False), ("2", "Loft Mont", 1649.95, True)])
        self.assertEqual(bot.marka(r["www.boyner.com.tr:1"]), "Boyner")  # kampanya mağaza genelinde toplanır
        self.assertEqual(bot.konu_etiketi("https://www.boyner.com.tr/erkek-mont-x-g3730-c23896554",
                                          {**r["www.boyner.com.tr:1"], "ad": "Nike Mont"}), "#erkekgiyim #mont #nike")

        k = "https://www.karaca.com/urun/"
        liste = {"@type": "ItemList", "itemListElement": [{"item": {"name": f"Karaca {a}", "url": k + a, "offers": {
            "price": f, "priceCurrency": "TRY", "availability": "https://schema.org/InStock"}}} for a, f in (("a", 1449), ("b", 1184.21))]}
        r = oku("https://www.karaca.com/su-isiticisi-kettle", f'<script type="application/ld+json">{json.dumps(liste)}</script>'
                f'<a href="{k}a"></a><div aria-label="Eski fiyat 1.999 TL, %14 indirim, indirimli fiyat 1.449 TL">'
                f'<a href="/urun/b"></a><div aria-label="Eski fiyat 1.499 TL, sepette %21 indirim, indirimli fiyat 1.184,21 TL">')
        self.assertEqual(ozet(r), [("a", "Karaca a", 1449.0, False), ("b", "Karaca b", 1184.21, True)])
        self.assertEqual(bot.marka(r["www.karaca.com:a"]), "Karaca")

        def vestel(no, adet): return (f'<div class="plp-card plp-card--accent" data-product-id="{no}" data-an-product-name="Vestel 55&#39;&#39; TV"'
                                      f' data-an-quantity="{adet}"><a href="/vestel-tv-p-{no}">x</a><span class="plp-card-price__sale" style="a">58.699 TL</span>'
                                      '<span class="plp-card-price__member-amount">53.699 TL</span></div>')
        r = oku("https://www.vestel.com.tr/televizyonlar-c-26", "<style>.plp-card-price__sale{}</style>" + vestel(4184, 5) + vestel(4185, 0))
        self.assertEqual(ozet(r), [("4184", "Vestel 55'' TV", 58699.0, False)])

    def test_ayakkabi_magazalari(self):
        def akinon(kod, marka, cinsiyet, tur="AYAKKABI", stok=True): return {
            "name": "Air Max", "base_code": kod, "listing_code": "N03", "price": "5599", "in_stock": stok, "currency_type": "try",
            "absolute_url": f"/{kod.lower()}-1/", "attributes_kwargs": {"integration_marka": {"label": marka}, "integration_ana_grup": {"label": tur},
                                                                     "integration_cinsiyet": {"label": cinsiyet}, "bos": None}}
        liste = [akinon("A1", "Nike", "Erkek"), akinon("A2", "Vans", "Erkek"), akinon("A3", "Nike", "Kadın"), akinon("A4", "Puma", "Unisex"),
                 akinon("A5", "Nike", "Erkek", "TEKSTİL"), akinon("A6", "Nike", "Erkek", stok=False)]
        veri = f'x:{{"products":{json.dumps(liste)},"y":1}}'
        sayfa = "".join(f"<script>self.__next_f.push({json.dumps([1, p], separators=(',', ':'))})</script>" for p in (veri[:200], veri[200:]))
        for adres in ("https://www.sportive.com.tr/new-balance/", "https://www.superstep.com.tr/erkek-ayakkabi/"):
            r = bot.akinon_ayikla(sayfa, adres)
            site = bot.urlsplit(adres).netloc
            self.assertEqual(list(r), [f"{site}:A1-N03", f"{site}:A4-N03"])
            self.assertEqual(r[f"{site}:A1-N03"], {"ad": "Nike Air Max", "url": f"https://{site}/a1-1/", "fiyat": 5599.0})
        self.assertEqual(bot.konu_etiketi("https://www.sportive.com.tr/new-balance/", r[f"{site}:A1-N03"]), "#ayakkabı #nike")

        def koray(no, aciklama): return {"item": {"name": "VOMERO PLUS", "description": aciklama, "offers": {
            "price": "10999.00", "priceCurrency": "TRY", "availability": "https://schema.org/InStock", "url": f"https://www.korayspor.com/vomero-{no}/"}}}
        liste = {"@type": "ItemList", "itemListElement": [
            koray(1, "Ayakkabı-Kosu-, VOMERO PLUS, Erkek, Nike, Siyah, Erkek Koşu Ayakkabısı"),
            koray(2, "Ayakkabı-Kosu-, VOMERO PLUS, Kadın, Nike, Siyah, Kadın Koşu Ayakkabısı"), koray(3, "eksik"),
            koray(4, "AYAKKABI - Günlük, Darkness, Erkek, Slazenger, Krem, Erkek Günlük Ayakkabı, Günlük, ")]}
        r = bot.koray_ayikla(f'<script type="application/ld+json">{json.dumps(liste)}</script>', "https://www.korayspor.com/slazenger/")
        self.assertEqual([u["ad"] for u in r.values()], ["Nike VOMERO PLUS Erkek Koşu Ayakkabısı (Siyah)", "Slazenger VOMERO PLUS Erkek Günlük Ayakkabı (Krem)"])

    def test_magaza_sayfalari_ve_sira(self):
        for u, ek in (("https://www.lcw.com/erkek-jean-t-194", "?sayfa=2"), ("https://www.colins.com.tr/c/erkek-jean-56", "?pagenumber=2")):
            self.assertEqual(bot.sayfa_adresi(u, 2), u + ek)
            self.assertEqual((bot.sayfa_no(u + ek), bot.sayfa_adresi(u + ek, 1)), (2, u))
        # Az sayfalı mağaza tura eşit yayılır, başta toplanıp büyük siteyi bekletmez.
        k = [(f"https://www.trendyol.com/s{i}", 10, 0, 0) for i in range(8)] + [(f"https://www.lcw.com/{i}", 10, 0, 0) for i in range(2)]
        self.assertEqual([i for i, x in enumerate(bot.siraya_koy(k)) if "lcw" in x[0]], [2, 7])
        cok = [(f"https://www.lcw.com/{i}", 10, 0, 30) for i in range(20)]
        self.assertEqual(len(bot.sirasi_gelenler(self.db, cok, 1e6)), bot.SITE_SINIRI["www.lcw.com"])

    def test_fiyat_gecmisi(self):
        G = 86400
        def gor(gun, fiyat): bot.gecmise_yaz(self.db, "1", fiyat, gun * G)
        def de(gun, fiyat): return bot.gecmis_etiketi(self.db, "1", fiyat, gun * G)
        self.assertIsNone(de(0, 100))  # hiç kayıt yok
        gor(0, 1450); gor(1, 1450); gor(2, 2000); gor(11, 2000); gor(11, 1500)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM gecmis").fetchone()[0], 3)  # fiyat değişmedikçe satır eklenmez
        self.assertEqual(de(11, 1500), "📊 10 gün önce daha ucuzdu: 1.450 TL")
        self.assertEqual(de(11, 1450), "📊 Son 11 günde gördüğümüz en düşük fiyat")
        for gun, yazi in ((29, "28 gün"), (30, "29 gün"), (31, "1 ay"), (61, "2 ay"), (150, "4 ay"), (181, "6 ay")):
            self.assertEqual(de(gun, 1500), f"📊 {yazi} önce daha ucuzdu: 1.450 TL")
        for gun, yazi in ((29, "29 günde"), (30, "1 ayda"), (59, "1 ayda"), (60, "2 ayda"), (150, "5 ayda"), (180, "6 ayda")):
            self.assertEqual(de(gun, 1400), f"📊 Son {yazi} gördüğümüz en düşük fiyat")
        self.assertEqual(de(182, 1500), "📊 Son 6 ayda gördüğümüz en düşük fiyat")  # 6 aydan eskisi sayılmaz
        self.db.execute("DELETE FROM gecmis"); gor(0, 1000); gor(2, 900)
        self.assertIsNone(de(2, 900))  # yeni izlenen ürün için "en düşük" denmez
        self.assertEqual(de(2, 950), "📊 Kısa süre önce daha ucuzdu: 900 TL")

    def test_gecmis_sitenin_yazisiyla_celismez(self):
        def etiket(sitenin, *gecmis):
            self.db.execute("DELETE FROM gecmis")
            for gun, fiyat in gecmis:
                bot.gecmise_yaz(self.db, "1", fiyat, gun * 86400)
            u = {"fiyat": 100, "etiket": [f"🔻 Son {sitenin} günün en düşük fiyatı", "⭐ 4,5"]}
            bot.gecmisi_ekle(self.db, "1", u, 10 * 86400)
            return u["etiket"]
        self.assertEqual(etiket(14, (5, 200), (10, 100)), ["🔻 Son 14 günün en düşük fiyatı", "⭐ 4,5"])
        self.assertEqual(etiket(3, (5, 200), (10, 100)), ["📊 Son 5 günde gördüğümüz en düşük fiyat", "⭐ 4,5"])
        self.assertEqual(etiket(14, (5, 90), (10, 100)), ["📊 5 gün önce daha ucuzdu: 90 TL", "⭐ 4,5"])
        self.assertEqual(etiket(90, (-140, 200), (10, 100)), ["📊 Son 5 ayda gördüğümüz en düşük fiyat", "⭐ 4,5"])   # 5 ay, 90 günden uzundur
        self.assertEqual(etiket(90, (-50, 200), (10, 100)), ["🔻 Son 90 günün en düşük fiyatı", "⭐ 4,5"])

    def test_gecmis_mesajda(self):
        """Tur sırasında yazılır, mesajda görünür, sitenin kendi "en düşük" yazısının yerini alır; eski kayıtlar silinir."""
        url, giden, simdi = "https://www.trendyol.com/kahve-makinesi-x-c1079", [], bot.time.time()
        def cek(fiyat): return lambda _: {"1": {"ad": "A", "url": "https://www.trendyol.com/a-p-1", "fiyat": fiyat, "etiket": ["🔻 Son 10 günün en düşük fiyatı"]}}
        for n in ("kategoriyi_cek", "satis_bilgisi_ekle"):
            self.addCleanup(setattr, bot, n, getattr(bot, n))
        bot.satis_bilgisi_ekle = lambda u: None
        self.db.execute("INSERT INTO gecmis VALUES ('1',?,?,700)", (simdi - 9.5 * 86400, simdi - 9.2 * 86400))
        self.db.execute("INSERT INTO gecmis VALUES ('1',?,?,1000)", (simdi - 9.1 * 86400, simdi - 600))
        self.db.execute("INSERT INTO gecmis VALUES ('eski',0,0,5)")
        for fiyat in (1000, 800):
            bot.kategoriyi_cek = cek(fiyat)
            bot.tur(self.db, [(url, 10, 0, 0)], lambda *a: giden.append(bot.mesaj_metni(*a)))
        self.assertEqual(len(giden), 1)
        self.assertIn("📊 9 gün önce daha ucuzdu: 700 TL\n", giden[0])
        self.assertNotIn("🔻", giden[0])
        self.assertEqual(self.db.execute("SELECT fiyat FROM gecmis ORDER BY ilk").fetchall(), [(700,), (1000,), (800,)])

    def test_dugme(self):
        """Düğme reddedilirse mesaj düğmesiz yeniden gönderilir."""
        giden = []
        def ac(istek, timeout):
            giden.append(json.loads(istek.data))
            if "reply_markup" in giden[-1]:
                raise bot.urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b'{"description":"BUTTON_URL_INVALID"}'))
            return io.BytesIO(b"{}")
        for n, ad, yeni in ((bot.urllib.request, "urlopen", ac), (bot, "MESAJ_ARASI", 0)):
            self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, yeni)
        a = {"token": "t", "kanal": "k"}
        bot.mesaj_gonder(a, {"ad": "A", "url": "https://www.trendyol.com/x-p-1", "fiyat": 65}, 100, 35.0)
        self.assertEqual(giden[0]["reply_markup"]["inline_keyboard"][0][0],
                         {"text": "🛒 Ürüne git", "url": "https://www.trendyol.com/x-p-1", "style": "success"})
        self.assertNotIn("reply_markup", giden[1]); self.assertIn("🔥 <b>%35", giden[1]["text"]); self.assertEqual(len(giden), 2)
        bot.mesaj_gonder(a, [({"ad": f"A{i}", "url": "https://www.koton.com/a", "fiyat": 80}, 100, 20.0) for i in range(5)])
        self.assertNotIn("reply_markup", giden[2]); self.assertIn("5 üründe indirim</b> · Koton", giden[2]["text"])

    def bitis_kur(self, adet=1):
        """adet ürünü 2.000 TL'den izler; don({no: fiyat}) yeni tur döndürür. Mesajlar 1, 2, 3… diye numaralanır."""
        fiyat, saat, self.duzenlenen, self.hata = {i: 2000 for i in range(adet)}, [1e9], [], None
        yeniler = {"kategoriyi_cek": lambda url: {str(i): {"ad": f"Kazak {i}", "url": f"https://www.koton.com/{i}", "fiyat": f} for i, f in fiyat.items()},
                   "SAYFA_ARASI": 0}
        for ad, yeni in yeniler.items():
            self.addCleanup(setattr, bot, ad, getattr(bot, ad)); setattr(bot, ad, yeni)
        self.addCleanup(setattr, bot.time, "time", bot.time.time); bot.time.time = lambda: saat[0]
        def gonder(*a): self.giden.append(a); return len(self.giden)
        def duzenle(no, liste, son, bitti):
            if self.hata: raise self.hata
            self.duzenlenen.append((no, len(liste), son, bitti))
        def don(yeni=(), saat_sonra=1):
            self.duzenlenen.clear(); fiyat.update(yeni); saat[0] += saat_sonra * S
            bot.tur(self.db, [("https://www.koton.com/erkek-mont/", 10, 0, 0)], gonder, duzenle)
            return self.duzenlenen
        don()
        return don

    def test_biten_indirim(self):
        don = self.bitis_kur()
        self.assertEqual(don({0: 1600}), []); self.assertEqual(len(self.giden), 1)
        self.assertEqual(don({0: 1700}), [])                       # düşüşün çoğu duruyor
        self.assertEqual(don({0: 1900}), [(1, 1, 1900, True)])     # bitti
        self.assertEqual(don(), [])                                # bir kez düzenlenir
        self.assertEqual(don({0: 1790}), [])                       # sınırda gidip gelmez
        self.assertEqual(don({0: 1600}), [(1, 1, 1600, False)])    # geri geldi
        self.assertEqual(don({0: 2000}), [(1, 1, 2000, True)])
        for _ in range(3): don(saat_sonra=12)                      # zam kalıcı oldu, 2.000 yeni referans
        self.assertEqual(don({0: 1500}), [])                       # yeni mesaj gider, eskisi "bitti" kalır
        self.assertEqual(len(self.giden), 2)
        self.assertEqual(don({0: 2000}), [(2, 1, 2000, True)])
        don(saat_sonra=15 * 24)                                    # iki haftadan eski mesaj izlenmez
        self.assertEqual([self.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("gonderi", "gonderi_urun")], [0, 0])

    def test_biten_indirim_duzenlenemezse(self):
        don = self.bitis_kur()
        don({0: 1600})
        self.hata = OSError("ağ yok"); self.assertEqual(don({0: 2000}), [])
        self.hata = None; self.assertEqual(don(), [(1, 1, 2000, True)])        # sonraki turda denenir
        self.hata = bot.TelegramHatasi(400, "message to edit not found"); don({0: 1600})
        self.hata = None; self.assertEqual(don(), [])                          # silinmiş mesajın peşine düşülmez
        self.assertEqual(len(self.giden), 1)

    def test_eleme(self):
        def u(ad="Tost Makinesi", etiket=(), fiyat=1600.0, url="https://www.trendyol.com/x-p-1"):
            return {"sku": url, "ad": ad, "url": url, "fiyat": fiyat, "etiket": list(etiket)}
        def neden(*a, simdi=1e9, **k): return bot.eleme_nedeni(self.db, u(*a, **k), simdi)
        for etiket, beklenen in (("⭐ 2,5 (193 değerlendirme)", None), ("⭐ 2,5 (28.816 değerlendirme)", None), ("⭐ 2,5 (100 değerlendirme)", None),
                                 ("⭐ 3,4 (99 değerlendirme)", "düşük puan"), ("⭐ 1,0 (10 değerlendirme)", "düşük puan"),
                                 ("⭐ 1,0 (9 değerlendirme)", None), ("⭐ 3,5 (50 değerlendirme)", None), ("⭐ 4,9 (50 değerlendirme)", None)):
            with self.subTest(etiket=etiket):
                self.assertEqual(neden(etiket=["🔻 Son 14 günün en düşük fiyatı", etiket]), beklenen)
        self.assertEqual(neden("Genel Markalar Sauvagee edp"), "markasız ürün")
        bot.gonderiyi_kaydet(self.db, 58, [(u(), 2000, 20.0)], 1e9 - 3600)
        self.assertEqual(neden(url="https://www.trendyol.com/x-p-2"), "aynı ürün az önce gitti")
        self.assertIsNone(neden(fiyat=1500.0)); self.assertIsNone(neden("Başka")); self.assertIsNone(neden(url="https://www.boyner.com.tr/x-p-2"))
        self.assertIsNone(neden(simdi=1e9 + 86400))
        self.db.execute("UPDATE gonderi SET bitti=1"); self.assertIsNone(neden())   # öbür ilanın indirimi bitmişse bu haber verilir

    def test_benzer_ilan(self):
        """Kanala arka arkaya gelen dört Tarçın ilanı (24.12.2026): yalnızca ilki gitmeli."""
        T = ["TARÇIN 10.1 İnç HD IPS Tablet 4 GB RAM 32 GB Hafıza 4G SIM Kart Destekli 8000 mAh Android 12 Klavye Mouse Kılıf ve Kalem",
             'TARÇIN Hellopad 10.1" Andoroid Tablet 4 GB Ram 32 GB Hafıza Klavyeli Kılıf + Bluetooth Mouse + Kalem Hediyeli',
             'TARÇIN Hellopad 10.1" Andoroid Tablet 4 GB Ram 32 GB Hafıza Klavyeli Kılıf + Bluetooth Mouse + Kalem']
        for a, b, beklenen in ((T[0], T[1], True), (T[1], T[2], True), ("Apple iPhone 16 128GB Beyaz", "Apple iPhone 16 128GB Siyah", True),
                               ("Defacto Erkek Suni Deri Cüzdan", "Defacto Erkek Suni Deri Kemer", False), ("Sinbo Kettle", "Sinbo Blender", False),
                               ("Defacto Erkek 5'li Patik Çorap", "Defacto Erkek 5'li Soket Çorap", False),
                               ("Philips Airfryer XXL 7.3 L HD9880", "Philips 5000 Serisi Buharlı Ütü DST5030", False)):
            with self.subTest(a=a, b=b): self.assertEqual(bot.benzer(a, b), beklenen)
        db = bot.veritabani(":memory:"); self.addCleanup(db.close)
        def u(ad): return {"sku": ad, "ad": ad, "url": "https://www.trendyol.com/x-p-1", "fiyat": 6490.0}
        bot.gonderiyi_kaydet(db, 58, [(u(T[0]), 6890.0, 5.8)], 1e9)
        self.assertEqual([bot.eleme_nedeni(db, u(T[1]), 1e9, eski) for eski in (6890.0, 7500.0, None)], ["benzeri az önce gitti", None, None])
        don = self.bitis_kur(4); asil = bot.kategoriyi_cek
        bot.kategoriyi_cek = lambda url: {s: {**x, "ad": ([T[0]] + T)[int(s)]} for s, x in asil(url).items()}
        don({i: 1600 for i in range(3)}); don({3: 1600}); don()
        self.assertEqual([a[0]["ad"] for a in self.giden], [T[0]])
        don({i: 2000 for i in range(4)})
        for _ in range(3): don(saat_sonra=12)                                      # zam kalıcı oldu
        don({3: 1500}); self.assertEqual(len(self.giden), 2)                       # başka bir indirim yine gelir

    def test_eleme_turda(self):
        """Aynı adlı iki ilandan yalnızca biri gider, elenen sonraki turlarda da gönderilmez."""
        don = self.bitis_kur(2); asil = bot.kategoriyi_cek
        bot.kategoriyi_cek = lambda url: {s: {**x, "ad": "Aynı Kazak"} for s, x in asil(url).items()}
        don({0: 1600, 1: 1600}); don(); don(saat_sonra=30)
        self.assertEqual(len(self.giden), 1)

    def takip_kur(self, **ilk):
        """Shopify yanıtlarını taklit eder; dönen işlev stok/fiyat değiştirip takibi bir kez çalıştırır."""
        durum = {"stok": False, "fiyat": "2389.90", "liste": "", "para": "TRY", "beden": "M", **ilk}
        def ac(istek, timeout):
            self.assertNotIn("variant", istek.full_url)
            v = {"id": 7, "title": durum["beden"]}
            if istek.full_url.endswith(".json"):
                return io.BytesIO(json.dumps({"product": {"title": "T", "variants": [{"id": 6, "price": "1", "price_currency": "TRY", "compare_at_price": ""}, {
                    **v, "price": durum["fiyat"], "price_currency": durum["para"], "compare_at_price": durum["liste"]}]}}).encode())
            return io.BytesIO(json.dumps({"title": "Luna <Takım>", "vendor": "COSA & Co", "options": [{"name": "Beden"}], "variants": [
                {"id": 6, "available": True, "options": ["S"]}, {**v, "available": durum["stok"], "options": [durum["beden"]]}]}).encode())
        asil = bot.urllib.request.urlopen; bot.urllib.request.urlopen = ac
        self.addCleanup(setattr, bot.urllib.request, "urlopen", asil)
        metinler = []
        def calis(gonder=None, url="https://cosauniform.com/products/luna?variant=7", **yeni):
            durum.update(yeni); metinler.clear()
            hata = bot.takip_et(self.db, [url], gonder or (lambda *a: metinler.append(bot.takip_metni(*a))))
            self.assertLessEqual(len(metinler), 1)
            return hata if gonder else metinler[0] if metinler else None
        return calis

    def test_takip(self):
        calis = self.takip_kur()
        self.assertIsNone(calis()); self.assertIsNone(calis())                     # stokta yok, başka beden var: ses yok
        m = calis(stok=True)
        self.assertTrue(m.startswith("✅ <b>Stokta</b> · COSA &amp; Co\n"), m)
        for parca in ("Luna &lt;Takım&gt;</a>\nBeden: <b>M</b>\n\n<b>2.389,90 TL</b>\n", "?variant=7"): self.assertIn(parca, m)
        self.assertNotIn("⛔", m); self.assertNotIn("indirim", m)
        self.assertIsNone(calis())                                                  # aynı haber bir kez
        m = calis(fiyat="1911.92")
        self.assertTrue(m.startswith("📉 <b>Fiyatı düştü</b>"), m); self.assertIn("<s>2.389,90 TL</s> → <b>1.911,92 TL</b> (%20 indirim)\n\n", m)
        self.assertIsNone(calis()); self.assertIsNone(calis(fiyat="2389.90")); self.assertIsNone(calis(stok=False))
        m = calis(fiyat="2000.00"); self.assertIn("⛔ Şu an stokta yok", m)         # stokta yokken de fiyat haberi gelir
        m = calis(stok=True, fiyat="1900.00"); self.assertTrue(m.startswith("✅ <b>Stokta ve fiyatı düştü</b>"), m)
        calis(stok=False); m = calis(stok=True, liste="2375.00")                    # sitenin üstünü çizdiği fiyat
        self.assertTrue(m.startswith("✅ <b>Stokta</b>")); self.assertIn("<s>2.375 TL</s> → <b>1.900 TL</b> (%20 indirim)", m)

    def test_takip_ilk_bakista_stokta(self):
        self.assertIn("Stokta", self.takip_kur(stok=True)())
        self.assertNotIn("Beden", self.takip_kur(stok=True, beden="Default Title")(url="https://x.com/products/y?variant=7"))

    def test_takip_hatalari(self):
        calis = self.takip_kur(); calis()
        def patla(*a): raise RuntimeError("Telegram kapalı")
        self.assertEqual(calis(patla, stok=True), 1)
        self.assertIsNotNone(calis())                                               # gönderilemeyen haber kaybolmaz
        self.assertIsNone(calis(para="USD", fiyat="55.00")); self.assertIsNone(calis(para="TRY", fiyat="2389.90"))
        self.assertIsNone(calis(url="https://cosauniform.com/products/luna?variant=9"))  # beden kaldırılmış

    def test_takip_dosyasi(self):
        self.assertIn("https://cosauniform.com/products/lacivert-cosa-luna-takim?variant=39669482684587", bot.takip_listesi())
        satirlar = [s for s in (bot.KLASOR / "takip.txt").read_text(encoding="utf-8").splitlines() if s.startswith("https")]
        self.assertEqual(bot.takip_listesi(), satirlar)

    @staticmethod
    def kanal_karti(no, zaman, govde):
        return (f'<div class="tgme_widget_message_wrap x"><div data-post="indirimfinder1/{no}"><div class="tgme_widget_message_text js-message_text" dir="auto">'
                f'{govde}</div><time datetime="{zaman}" class="time">10:00</time></div></div>')

    @staticmethod
    def kanal_govdesi(metin):
        """Bizim yazdığımız mesajın kanal sayfasındaki hali."""
        metin = bot.re.sub(r'(<a href="[^"]+")>', r"""\1 target="_blank" onclick="return confirm('Open this link?\\n\\n'+this.href);">""", metin)
        return bot.re.sub(r"(?<!&)#(\w+)", r'<a href="?q=%23\1">#\1</a>', metin).replace("\n", "<br/>")

    def kanal_kur(self, kartlar, sayfa_boyu=2):
        """kartlar: (no, zaman, gövde); sayfa ?before='dan önceki son birkaç mesajı gösterir."""
        istenen = []
        def ac(istek, timeout):
            once = int(istek.full_url.rsplit("=", 1)[1]); istenen.append(once)
            return io.BytesIO("".join(self.kanal_karti(*k) for k in [k for k in kartlar if k[0] < once][-sayfa_boyu:]).encode())
        for nesne, ad, yeni in ((bot.urllib.request, "urlopen", ac), (bot.time, "sleep", lambda s: None)):
            self.addCleanup(setattr, nesne, ad, getattr(nesne, ad)); setattr(nesne, ad, yeni)
        return istenen

    def test_mesaj_urunleri(self):
        """Botun yazdığı her mesaj türü kanaldan geri okunabilmeli."""
        def oku(metin): return [(u["ad"], u["eski"], u["fiyat"], u["oran"], u["bitti"]) for u in bot.mesaj_urunleri(self.kanal_govdesi(metin))]
        u = {"ad": 'TCL 75" <TV> & Ses', "url": "https://www.trendyol.com/x-p-1", "fiyat": 68999.0, "etiket": ["⭐ 4,7 (36 değerlendirme)", "#televizyon"]}
        self.assertEqual(oku(bot.mesaj_metni(u, 78017.92, 11.6)), [(u["ad"], 78017.92, 68999.0, 11, False)])
        self.assertEqual(oku(bot.bitti_metni(u, 78017.92, 78000.0)), [(u["ad"], 78017.92, 68999.0, 11, True)])
        self.assertEqual(oku("📉 <b>%8 indirim</b> · Trendyol\n\nApple iPhone\n\n<s>162.999 TL</s> → <b>149.650 TL</b>\n🛒 <a href=\"https://www.trendyol.com/x-p-2\">Ürüne git</a>"),
                         [("Apple iPhone", 162999.0, 149650.0, 8, False)])           # eski biçim: bağlantı en sonda
        toplu = [({"ad": f"Defacto {i} Çorap", "url": f"https://www.trendyol.com/x-p-{i}", "fiyat": 100.0 + i}, 400.0, (300 - i) / 4) for i in range(14)]
        sonuc = oku(bot.kampanya_metni(toplu))
        self.assertEqual((len(sonuc), sonuc[0], sonuc[13]), (14, ("Defacto 0 Çorap", 400.0, 100.0, 75, False), ("Defacto 13 Çorap", 400.0, 113.0, 71, False)))
        self.assertTrue(oku(bot.kampanya_metni(toplu, True))[0][4])
        t = {"ad": "Luna", "magaza": "COSA", "url": "https://cosauniform.com/products/l?variant=7", "stok": True, "fiyat": 1900.0, "liste": 0, "secim": [("Beden", "M")]}
        self.assertEqual(oku(bot.takip_metni(t, True, 2000.0)), [("Luna", 2000.0, 1900.0, 5, False)])
        liste = [{"ad": "A", "url": "https://x.com/1", "eski": 10.0, "fiyat": 5.0, "oran": 50, "bitti": False}]
        for bos in (bot.takip_metni(t, True, None), "karşılama mesajı", "📌 Aradığın kategoriye dokun #tv", bot.ozet_metni(bot.datetime(2026, 12, 23), liste),
                    bot.saatlik_metni(bot.datetime(2026, 12, 23, 9), bot.datetime(2026, 12, 23, 10), liste)):
            self.assertEqual(oku(bos), [])

    def test_kanal_gunu(self):
        def m(ad, no, eski, yeni): return self.kanal_govdesi(bot.mesaj_metni({"ad": ad, "url": f"https://www.trendyol.com/x-p-{no}", "fiyat": yeni}, eski, 1))
        Y = "2026-12-24T"                                                            # kanal UTC yazar; İstanbul'da gün 21:00'de başlar
        bas = bot.datetime(2026, 12, 24).astimezone(); utc = lambda **k: (bas + bot.timedelta(**k)).astimezone(bot.timezone.utc).isoformat()
        istenen = self.kanal_kur([(1, utc(hours=-30), "Kanal"), (2, utc(seconds=-1), m("Dünkü", 1, 100, 50)), (3, utc(), m("İlk", 2, 100, 50)), (5, utc(hours=9), m("Apple iPhone 16 Mavi", 3, 50000, 45000)),
                                  (6, utc(hours=10), m("Apple iPhone 16 Siyah", 4, 50000, 45000)), (7, utc(hours=11), m("İlk", 2, 100, 40)), (8, utc(hours=24, seconds=-1), m("Son", 5, 100, 90)), (9, utc(hours=24), m("Yarınki", 6, 100, 10))])
        self.assertEqual([(u["ad"], u["fiyat"]) for u in bot.kanal_gunu(bas.date())], [("İlk", 40.0), ("Apple iPhone 16 Mavi", 45000.0), ("Son", 90.0)])
        self.assertEqual(istenen, [10 ** 8, 8, 6, 3])
        self.kanal_kur([])
        with self.assertRaises(ValueError): bot.kanal_gunu(bas.date())              # sayfa değişmişse gün boş sanılmaz

    def test_ozet_metni(self):
        def u(ad, fiyat, oran, **k): return {"ad": ad, "url": f"https://x.com/{ad}", "eski": None, "fiyat": fiyat, "oran": oran, "bitti": False, **k}
        m = bot.ozet_metni(bot.datetime(2026, 8, 3), [u("A&B", 10.0, 70), u("C", 20.0, 70, bitti=True), u("D", 900.0, 5, eski=950.0), u("E", 5.0, 50), u("F", 4.0, 40), u("G", 3.0, 30), u("H" * 90, 800.0, 6)])
        self.assertTrue(m.startswith("🌙 <b>Günün listesi</b> · 3 Ağustos\n\n🔥 <b>En yüksek indirimli 7 ürün</b>\n"), m)
        ust, alt = m.split("💎 <b>Fiyatı en yüksek 7 ürün</b>\n")
        self.assertEqual(bot.re.findall(r">([A-H]\S*?)</a>", ust), ["C", "A&amp;B", "E", "F", "G", "H" * 69 + "…", "D"])
        self.assertEqual(bot.re.findall(r">([A-H]\S*?)</a>", alt), ["D", "H" * 69 + "…", "C", "A&amp;B", "E", "F", "G"])
        self.assertIn("<b>20 TL</b> (%70) · ⛔ bitti\n", ust); self.assertIn("<s>950 TL</s> → <b>900 TL</b> (%5)\n", alt)

    def test_liste_boyu(self):
        """En uzun adlarla da listeler Telegram sınırlarına sığar; her bölümde en çok 10, saatlik listede 20 ürün olur."""
        urunler = [{"ad": f"{i:02} " + "😀" * 90, "url": f"https://x.com/{i}", "eski": 199999.99, "fiyat": 99999.99 - i, "oran": 10 + i, "bitti": True, "sira": 1000 + i, "mesaj": 90000 + i} for i in range(30)]
        g, s = bot.ozet_metni(bot.datetime(2026, 8, 3), urunler), bot.saatlik_metni(bot.datetime(2026, 8, 3, 9), bot.datetime(2026, 8, 3, 10), urunler)
        for m in (g, s):
            self.assertEqual(m.count("⛔ bitti"), 20); self.assertLessEqual(len(bot.re.findall("<[a-z]|#", m)), 100)
            self.assertLess(len(bot.duz_yazi(m).encode("utf-16-le")) // 2, 4096)
        self.assertTrue(s.startswith("🕐 <b>Saatlik liste</b> · 09:00–10:00\n\n🔥 <b>En yüksek indirimli 20 ürün</b> (toplam 30)\n🥇 <a href=\"https://x.com/29\">29 "), s[:200])
        self.assertIn('(%39) · <a href="https://t.me/indirimfinder1/90029">No 1029</a> · ⛔ bitti\n', s)
        self.assertNotIn("toplam", bot.saatlik_metni(bot.datetime(2026, 8, 3, 9), bot.datetime(2026, 8, 3, 10), urunler[:20]))

    def saat_kur(self, *an):
        simdi = [bot.datetime(*an)]
        class Saat(bot.datetime):
            @classmethod
            def now(cls, tz=None): return simdi[0].astimezone(tz) if tz else simdi[0]
        self.addCleanup(setattr, bot, "datetime", bot.datetime); bot.datetime = Saat
        return simdi

    def urun_mesaji(self, no, eski=100, yeni=50, sira=None, ad=None):
        return self.kanal_govdesi(bot.mesaj_metni({"ad": ad or f"Ürün{no} A{no}", "url": f"https://www.trendyol.com/x-p-{no}", "fiyat": yeni, "sira": sira}, eski, 1))

    def test_numara_mesajda(self):
        u = {"ad": "Mont", "url": "https://www.trendyol.com/x-p-1", "fiyat": 60.0, "sira": 105}
        self.assertTrue(bot.mesaj_metni(u, 100, 40).startswith("1️⃣0️⃣5️⃣ 🔥 <b>%40 indirim</b>"))
        self.assertTrue(bot.bitti_metni(u, 100, 100).startswith("1️⃣0️⃣5️⃣ ⛔ <b>İndirim bitti</b>"))
        liste = [({"ad": f"Mont {i}", "url": f"https://www.trendyol.com/x-p-{i}", "fiyat": 60.0 + i}, 100.0, 40.0 - i) for i in range(12)]
        self.assertTrue(bot.kampanya_metni(liste).startswith("🔥 <b>12 üründe"))   # numarasız eski mesaj
        liste[0][0]["sira"] = 9; m = bot.kampanya_metni(liste)
        self.assertTrue(m.startswith("9️⃣–2️⃣0️⃣\n🔥 <b>12 üründe")); self.assertIn(">9. <a", m); self.assertIn("\n20. <a", m)
        def oku(metin): return [(x["ad"], x["fiyat"], x["sira"], x["bitti"]) for x in bot.mesaj_urunleri(self.kanal_govdesi(metin))]
        self.assertEqual(oku(bot.mesaj_metni(u, 100, 40)), [("Mont", 60.0, 105, False)]); self.assertEqual(oku(bot.bitti_metni(u, 100, 100)), [("Mont", 60.0, 105, True)])
        self.assertEqual(oku(m), [(f"Mont {i}", 60.0 + i, 9 + i, False) for i in range(12)]); self.assertTrue(all(x[3] for x in oku(bot.kampanya_metni(liste, True))))
        tek = [({**u, "ad": f"Mont ({r})"}, 100.0, 40.0) for r in "ab"]
        self.assertTrue(bot.kampanya_metni(tek).startswith("1️⃣0️⃣5️⃣\n🔥 <b>1 üründe")); self.assertEqual(oku(bot.kampanya_metni(tek)), [("Mont", 60.0, 105, False)])

    def test_gunun_sirasi(self):
        simdi = self.saat_kur(2026, 12, 25, 2, 0); m = self.urun_mesaji
        def z(saat, gun=25): return bot.datetime(2026, 12, gun, saat).astimezone(bot.timezone.utc).isoformat()
        def kayit(n, gun="2026-12-25"): self.db.execute("INSERT OR REPLACE INTO sayac VALUES (?,?)", (gun, n))
        dun = [(1, z(22, 24), m(1, sira=239)), (2, z(23, 24), m(2, sira=240))]
        kayit(240, "2026-12-24")
        self.kanal_kur(dun); self.assertEqual(bot.gunun_sirasi(self.db), 0)          # gece yarısı sıfırlanır
        self.kanal_kur(dun + [(i, z(1), m(i)) for i in range(3, 8)] + [(8, z(1), "pinned «1️⃣ x»")])
        self.assertEqual(bot.gunun_sirasi(self.db), 5)                               # gün ortasında başlarsa öncekiler sayılır
        kanal = dun + [(3, z(1), m(3, sira=1)), (4, z(1), m(4, sira=2)), (5, z(1), "🕐 Saatlik liste #saatlikliste")]
        self.kanal_kur(kanal); self.assertEqual(bot.gunun_sirasi(self.db), 2)
        kayit(1); self.assertEqual(bot.gunun_sirasi(self.db), 2)                     # bilgisayardan giden ürün kanalda görülür
        kayit(7); self.assertEqual(bot.gunun_sirasi(self.db), 7)                     # kanal sayfası geride kalmışsa kaydımız geçerli
        self.assertEqual(len(self.kanal_kur(dun)), 0); istenen = self.kanal_kur(kanal, 1); bot.gunun_sirasi(self.db); self.assertEqual(len(istenen), 1)
        def yok(*a, **k): raise OSError("ağ yok")
        bot.urllib.request.urlopen = yok; self.assertEqual(bot.gunun_sirasi(self.db), 7)
        simdi[0] = bot.datetime(2026, 12, 26, 0, 0, 5); self.assertEqual(bot.gunun_sirasi(self.db), 0)

    def test_numara_turda(self):
        simdi = self.saat_kur(2026, 12, 24, 23, 0); fiyat, don = self.kampanya_kur(); siralar = []
        def gonder(*a):
            if hata and hata.pop(): raise OSError("ağ yok")
            liste = a[0] if isinstance(a[0], list) else [a]; siralar.append((liste[0][0]["sira"], len(liste))); return 100 + len(siralar)
        hata = []
        fiyat[0] = fiyat[1] = 80; don(gonder); self.assertEqual(siralar, [(1, 1), (2, 1)])
        hata = [True]; fiyat[2] = 80; don(gonder); don(gonder); self.assertEqual(siralar[2:], [(3, 1)])      # gitmeyen mesaj numara harcamaz
        for i in range(3, 15): fiyat[i] = 60 + i
        don(gonder, 90); fiyat[20] = 80; don(gonder, 90); self.assertEqual(siralar[3:], [(4, 12), (16, 1)])
        self.assertEqual(json.loads(self.db.execute("SELECT liste FROM gonderi WHERE no=105").fetchone()[0])[0][0]["sira"], 16)  # "bitti" olunca da numarası kalır
        simdi[0] = bot.datetime(2026, 12, 25, 0, 0, 1); fiyat[21] = 80; don(gonder, 90); self.assertEqual(siralar[5:], [(1, 1)])

    def test_uzun_liste(self):
        """08:00'de gecenin, 16:00'da gündüzün listesi bir kez gider; ertesi gün aynı saatte iner."""
        simdi = self.saat_kur(2026, 12, 28, 7, 59); giden = []
        def z(gun, saat, dk=0): return bot.datetime(2026, 12, gun, saat, dk).astimezone(bot.timezone.utc).isoformat()
        def m(no, oran, **k): return self.urun_mesaji(no, 100, 100 - oran, **k)
        def don(gonder=giden.append): bot.uzun_liste(self.db, gonder)
        def adlar(): return bot.re.findall(r"(?:\.|[🥇🥈🥉]) <a[^>]*>Ürün(\d+) A", giden[-1])
        def patla(metin): raise RuntimeError("Telegram kapalı")
        bitti = self.kanal_govdesi(bot.bitti_metni({"ad": "Biten A9", "url": "https://www.trendyol.com/x-p-9", "fiyat": 10.0}, 100, 100))
        self.kanal_kur([(0, z(27, 10), m(4, 40)), (1, z(27, 23, 59), m(1, 90)), (2, z(28, 0), m(2, 20)), (3, z(28, 3), m(3, 50)), (4, z(28, 5), bitti), (5, z(28, 7, 59), m(5, 30)), (6, z(28, 8), m(6, 70)), (7, z(28, 15, 59), m(7, 80)), (8, z(28, 16), m(8, 95))])
        don(); self.assertEqual(giden, [])                                           # dünkü 16:00 listesi için artık çok geç
        simdi[0] = bot.datetime(2026, 12, 28, 8, 1); don(patla); don(); don()
        self.assertEqual((len(giden), adlar()), (1, ["3", "5", "2"])); self.assertTrue(giden[0].startswith("🌅 <b>8 saatlik liste</b> · 00:00–08:00\n")); self.assertNotIn("Biten A9", giden[0])
        self.assertEqual(bot.mesaj_urunleri(self.kanal_govdesi(giden[0])), [])       # liste, başka listeye ürün diye girmez
        self.assertEqual(bot.sabit_bitisi("uzun"), bot.datetime(2026, 12, 29, 8).timestamp())
        simdi[0] = bot.datetime(2026, 12, 28, 15, 59); don(); self.assertEqual(len(giden), 1)
        simdi[0] = bot.datetime(2026, 12, 28, 16, 9); don(); don()
        self.assertEqual((len(giden), adlar()), (2, ["7", "6"])); self.assertTrue(giden[1].startswith("☀️ <b>8 saatlik liste</b> · 08:00–16:00\n"))
        self.assertEqual(bot.sabit_bitisi("uzun"), bot.datetime(2026, 12, 29, 16).timestamp())
        simdi[0] = bot.datetime(2026, 12, 29, 0, 1); don(); self.assertEqual(len(giden), 2)
        self.assertEqual(bot.sabit_bitisi("uzun"), bot.datetime(2026, 12, 29, 16).timestamp())
        simdi[0] = bot.datetime(2026, 12, 29, 8, 1); don(); self.assertEqual(len(giden), 2)   # o aralıkta ürün yok

    def test_yaniti_gelmeyen_sabit_unutulmaz(self):
        """Sabitleme isteğinin yanıtı gelmezse de süre kayıtlıdır ve mesaj günü gelince iner; numarasız mesaj sabitlenmez."""
        simdi, istekler, no = self.saat_kur(2026, 12, 28, 10, 1), [], [70]
        def istek(ayar, yontem, **g):
            istekler.append((yontem, g["message_id"]))
            if yontem == "pinChatMessage": raise TimeoutError()
        for ad, y in (("telegram_istegi", istek), ("telegrama_gonder", lambda *a: no[0]), ("uyar", lambda m: None)):
            self.addCleanup(setattr, bot, ad, getattr(bot, ad)); setattr(bot, ad, y)
        self.assertEqual(bot.sabit_gonder({}, self.db, "saat", "🕐 x"), 70); self.db.rollback()
        simdi[0] = bot.datetime(2026, 12, 28, 23, 59); bot.sabitleri_kaldir({}, self.db); self.assertEqual(istekler, [("pinChatMessage", 70)])
        simdi[0] = bot.datetime(2026, 12, 29, 0, 1); bot.sabitleri_kaldir({}, self.db); bot.sabitleri_kaldir({}, self.db)
        self.assertEqual(istekler[1:], [("unpinChatMessage", 70)])
        no[0] = None; self.assertIsNone(bot.sabit_gonder({}, self.db, "saat", "🕐 x")); self.assertEqual(len(istekler), 2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM sabitler").fetchone()[0], 0)

    def test_uzun_liste_turda_gider(self):
        """--tek turu 8 saatlik listeyi gönderip sabitler; ertesi gün yenisi gelince eskisi iner."""
        simdi, istekler, no = self.saat_kur(2026, 12, 28, 8, 1), [], [500]
        def istek(ayar, yontem, **g): istekler.append((yontem, g.get("message_id")))
        def gonder(ayar, metin, dugme=None, mesaj=None):
            if mesaj: istekler.append(("düzenle", mesaj, "⛔ bitti" in metin)); return mesaj
            istekler.append(("gönder", metin.split("</b>")[0])); no[0] += 1; return no[0]
        yeni = {"ayarlari_oku": lambda: {"token": "1:x", "kanal": "@k", "indirim": 10, "aralik": 1}, "veritabani": lambda y: self.db, "tur": lambda *a: (1, 1, 0),
                "takip_listesi": lambda: [], "gunluk_ozet": lambda *a: None, "bildirimleri_sil": lambda *a: None,
                "izlenenler": lambda db: [], "gecerli_indirimler": lambda *a: [], "telegram_istegi": istek, "telegrama_gonder": gonder, "kanal_urunleri": lambda b, s: [{"ad": "A", "url": "https://x.com/1", "fiyat": 80.0, "eski": 100.0, "oran": 20, "bitti": False}]}
        for n, ad, y in [(bot, a, v) for a, v in yeni.items()] + [(bot.sys, "argv", ["bot.py", "--tek"]), (bot.sys, "stdout", io.TextIOWrapper(io.BytesIO())), (bot.sys, "stderr", io.TextIOWrapper(io.BytesIO()))]:
            self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, y)
        def don(): istekler.clear(); bot.main(); return list(istekler)
        sabah, ogle = ("gönder", "🌅 <b>8 saatlik liste"), ("gönder", "☀️ <b>8 saatlik liste")
        self.assertEqual(don(), [sabah, ("pinChatMessage", 501)]); self.assertEqual(don(), [])
        simdi[0] = bot.datetime(2026, 12, 28, 16, 1); istekler += [0]; bot.main(); self.assertEqual(istekler[1:], [ogle, ("pinChatMessage", 502)])
        simdi[0] = bot.datetime(2026, 12, 29, 7, 59); self.assertEqual(don(), [])
        simdi[0] = bot.datetime(2026, 12, 29, 8, 1); self.assertEqual(don(), [sabah, ("pinChatMessage", 503), ("unpinChatMessage", 501)])
        bot.izlenenler = lambda db: [(1, 0, [], {"url": "https://x.com/1"}, 100.0, (100.0, 1, 0))]   # ürünün indirimi bitti
        self.assertEqual(don(), [("düzenle", 503, True), ("düzenle", 502, True)]); self.assertEqual(don(), [])
        simdi[0] = bot.datetime(2027, 1, 3, 20, 1); bot.gecerli_indirimler = lambda *a: [{"ad": "A", "url": "https://x.com/2", "fiyat": 80.0, "eski": 100.0, "oran": 20, "bitti": False}]
        self.assertIn(("gönder", "🏆 <b>Haftanın en iyileri"), don())

    def test_liste_sabitlenir(self):
        istekler, bozuk, mesajlar = [], {}, []
        def ac(istek, timeout):
            if "/s/" in istek.full_url: return io.BytesIO("".join(self.kanal_karti(n, "2026-12-25T10:00:00+00:00", g) for n, g in mesajlar).encode())
            yontem, g = istek.full_url.rsplit("/", 1)[1], json.loads(istek.data); istekler.append((yontem, g.get("message_id")))
            if bozuk.get(yontem): raise bozuk[yontem].pop() if isinstance(bozuk[yontem], list) else bozuk[yontem]
            return io.BytesIO(json.dumps({"ok": True, "result": {"message_id": sira[0]} if yontem == "sendMessage" else True}).encode())
        for n, ad, yeni in ((bot.urllib.request, "urlopen", ac), (bot.time, "sleep", lambda s: None)):
            self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, yeni)
        def bildirim(baslik): return f'<a href="https://t.me/x"><span>indirim köşesi</span></a> pinned «<span>{baslik}</span>»'
        def don(no, tur="saat", saat=9):
            sira[0] = no; istekler.clear(); bot.sabit_gonder(ayar, self.db, tur, f"🕐 <b>Saatlik liste</b> · {saat}:00\n\n1. x"); return list(istekler)
        def sil(): istekler.clear(); bot.bildirimleri_sil(ayar, self.db); return [n for _, n in istekler], self.db.execute("SELECT count(*) FROM bildirim").fetchone()[0]
        sira, ayar, saat = [0], {"token": "t", "kanal": "k"}, [1e9]
        self.addCleanup(setattr, bot.time, "time", bot.time.time); bot.time.time = lambda: saat[0]
        self.assertEqual(don(10), [("sendMessage", None), ("pinChatMessage", 10)])
        mesajlar += [(9, bildirim("🕐 Saatlik liste · 9:00 1")), (11, "ürün: Saatlik liste · 9:00"), (12, bildirim("🌙 Günün listesi"))]
        self.assertEqual(sil(), ([], 1))                                             # bildirim görünmüyorsa başka mesaj silinmez, sonra yine aranır
        mesajlar.append((13, bildirim("<i><b>🕐</b></i> Saatlik liste · 9:00<br/>1. x")))
        bozuk["deleteMessage"] = [ConnectionResetError("koptu")] * 3; self.assertEqual(sil(), ([13] * 3, 1))
        self.assertEqual(sil(), ([13], 0)); self.assertEqual(sil(), ([], 0))
        self.assertEqual(don(20, "gün"), [("sendMessage", None), ("pinChatMessage", 20)])          # günlük liste saatlik olanı indirmez
        mesajlar.clear(); self.assertEqual(sil(), ([], 1)); saat[0] += 3601; self.assertEqual(sil(), ([], 0))
        self.assertEqual(don(30), [("sendMessage", None), ("pinChatMessage", 30)])                 # yeni liste öncekini de indirmez
        bozuk["pinChatMessage"] = [ConnectionResetError("koptu")]; self.assertEqual(don(40)[1:], [("pinChatMessage", 40)] * 2)
        bozuk["pinChatMessage"] = bot.urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b"yetki yok")); self.assertEqual(don(50)[1:], [("pinChatMessage", 50)])
        self.assertEqual([n for n, in self.db.execute("SELECT no FROM sabitler ORDER BY no")], [10, 20, 30, 40])  # sabitlenemeyen indirilmez de

    def test_sabitler_gunu_gelince_iner(self):
        """Beş gün saat saat: saatlikler gün sonunda, 22 ve 23 listeleri ertesi gün sonunda, günlükler üç gün sonra iner."""
        simdi, ustte, no, bozuk = [bot.datetime(2026, 12, 25, 9)], {}, [0], []
        class Saat(bot.datetime):
            @classmethod
            def now(cls, tz=None): return simdi[0]
        def ac(istek, timeout):
            yontem, g = istek.full_url.rsplit("/", 1)[1], json.loads(istek.data)
            if yontem == "sendMessage": no[0] += 1; adlar[no[0]] = g["text"]; return io.BytesIO(json.dumps({"result": {"message_id": no[0]}}).encode())
            if yontem == "unpinChatMessage" and bozuk: raise bozuk[0]
            if yontem == "pinChatMessage": ustte[g["message_id"]] = adlar[g["message_id"]]
            else: del ustte[g["message_id"]]
            return io.BytesIO(b'{"result":true}')
        adlar, ayar = {}, {"token": "t", "kanal": "k"}
        for n, ad, yeni in ((bot, "datetime", Saat), (bot.urllib.request, "urlopen", ac), (bot.time, "sleep", lambda s: None)):
            self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, yeni)
        def saat_gecir():
            simdi[0] += bot.timedelta(hours=1)
            an = simdi[0]; simdi[0] = an + bot.timedelta(seconds=80)      # tur saat başından biraz sonra başlar
            bot.sabit_gonder(ayar, self.db, "saat", f"{an:%d/%H}")
            if an.hour == 0: bot.sabit_gonder(ayar, self.db, "gün", f"gün{an:%d}")
            bot.sabitleri_kaldir(ayar, self.db); simdi[0] = an
            return sorted(ustte.values())
        def saatler(gun, ilk, son): return [f"{gun}/{s:02}" for s in range(ilk, son + 1)]
        gorulen = {}
        while simdi[0] < bot.datetime(2026, 12, 30, 1): u = saat_gecir(); gorulen[f"{simdi[0]:%d/%H}"] = u
        self.assertEqual(gorulen["25/23"], saatler(25, 10, 23))
        self.assertEqual(gorulen["26/00"], saatler(25, 22, 23) + ["26/00", "gün26"])
        self.assertEqual(gorulen["26/01"], saatler(25, 22, 23) + ["26/00", "26/01", "gün26"])
        self.assertEqual(gorulen["26/23"], saatler(25, 22, 23) + saatler(26, 0, 23) + ["gün26"])
        self.assertEqual(gorulen["27/00"], saatler(26, 22, 23) + ["27/00", "gün26", "gün27"])
        self.assertEqual(gorulen["28/23"], saatler(27, 22, 23) + saatler(28, 0, 23) + ["gün26", "gün27", "gün28"])
        self.assertEqual(gorulen["29/00"], saatler(28, 22, 23) + ["29/00", "gün27", "gün28", "gün29"])

        simdi[0] = bot.datetime(2026, 12, 31, 0, 1); once = len(ustte)
        bozuk.append(ConnectionResetError("koptu")); bot.sabitleri_kaldir(ayar, self.db); self.assertEqual(len(ustte), once)
        bozuk.clear(); bot.sabitleri_kaldir(ayar, self.db); self.assertEqual(sorted(ustte.values()), ["gün29", "gün30"])
        simdi[0] = bot.datetime(2027, 1, 5)                               # elle silinen liste her turda yeniden denenmez
        bozuk.append(bot.urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b"message not found"))); bot.sabitleri_kaldir(ayar, self.db)
        self.assertEqual(self.db.execute("SELECT count(*) FROM sabitler").fetchone()[0], 0)

    def test_takip_haberi_sabitlenir(self):
        """--tek çalışınca: takip edilen ürünün haberi yalnızca stoktaysa sabitlenir; tükenince ya da üç gün sonra iner."""
        no, istekler, simdi, urun = [400], [], [bot.datetime(2026, 12, 25, 16)], {"ad": "Lacivert Cosa Luna Takım", "magaza": "Cosa Uniform", "url": "https://cosauniform.com/products/l?variant=7",
                                                                       "stok": False, "fiyat": 2389.9, "liste": 0, "secim": [("Beden", "M")]}
        class Saat(bot.datetime):
            @classmethod
            def now(cls, tz=None): return simdi[0]
        def ac(istek, timeout):
            if "/s/" in istek.full_url: raise OSError("ağ yok")
            istekler.append((istek.full_url.rsplit("/", 1)[1], json.loads(istek.data))); no[0] += istekler[-1][0] == "sendMessage"
            return io.BytesIO(json.dumps({"result": {"message_id": no[0]}}).encode())
        yeniler = {"datetime": Saat, "ayarlari_oku": lambda: {"token": "1:a", "kanal": "@k", "indirim": 10, "aralik": 600}, "kategorileri_oku": lambda o: [1], "MESAJ_ARASI": 0,
                   "takip_listesi": lambda: [urun["url"]], "takip_oku": lambda url: dict(urun), "tur": lambda *a: (1, 1, 0), "veritabani": lambda yol: self.db}
        for n, ad, yeni in [(bot, a, y) for a, y in yeniler.items()] + [(bot.urllib.request, "urlopen", ac), (bot.time, "sleep", lambda s: None), (bot.sys, "argv", ["bot.py", "--tek"]),
                                                                       (bot.sys, "stdout", io.TextIOWrapper(io.BytesIO())), (bot.sys, "stderr", io.TextIOWrapper(io.BytesIO()))]:
            self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, yeni)
        def don(**k): urun.update(k); istekler.clear(); bot.main(); return [(y, g.get("message_id")) for y, g in istekler]
        self.assertEqual(don(), [])                                                # stokta yok: ses de sabitleme de yok
        self.assertEqual(don(fiyat=2300.0), [("sendMessage", None)])               # stokta yokken indirim: haber gider, sabitlenmez
        self.assertEqual(don(stok=True), [("sendMessage", None), ("pinChatMessage", 402)])
        gonderilen = istekler[0][1]; self.assertIn("Stokta", gonderilen["text"]); self.assertEqual(gonderilen["reply_markup"]["inline_keyboard"][0][0]["url"], urun["url"])
        self.assertEqual(self.db.execute("SELECT baslik FROM bildirim").fetchone()[0], "✅ Stokta · Cosa Uniform")  # "pinned" satırı da silinir
        self.assertEqual(don(), [])
        self.assertEqual(don(fiyat=2000.0), [("sendMessage", None), ("pinChatMessage", 403), ("unpinChatMessage", 402)])  # stoktayken indirim: yeni haber eskisinin yerine geçer
        self.assertEqual(don(stok=False), [("unpinChatMessage", 403)]); self.assertEqual(don(), [])  # tükendi: üstten iner
        self.assertEqual(don(stok=True), [("sendMessage", None), ("pinChatMessage", 404)])
        simdi[0] = bot.datetime(2026, 12, 27, 23, 59); self.assertEqual(don(), [])
        simdi[0] = bot.datetime(2026, 12, 28, 0, 1); self.assertEqual(don(), [("unpinChatMessage", 404)]); self.assertEqual(don(stok=False), [])

    def test_eski_sabit_kaydi_tasinir(self):
        with tempfile.TemporaryDirectory() as k:
            db = bot.veritabani(bot.Path(k) / "a.db"); db.execute("CREATE TABLE sabit (tur TEXT PRIMARY KEY, no INTEGER)")
            db.executemany("INSERT INTO sabit VALUES (?,?)", [("saat", 381), ("gün", 256)]); db.execute("PRAGMA user_version = 2"); db.commit(); db.close()
            for _ in range(2):
                db = bot.veritabani(bot.Path(k) / "a.db"); satirlar = dict(db.execute("SELECT no, bitis FROM sabitler")); db.close()
                self.assertEqual(satirlar, {381: bot.sabit_bitisi("saat"), 256: bot.sabit_bitisi("gün")})

    def test_oynak_fiyatli_urune_dugme(self):
        """Markası bilinmese de fiyatı son 30 günde en az üç kez değişen üründe karşılaştırma düğmesi çıkar."""
        don = self.bitis_kur(2); G = 86400
        for i, f in enumerate((2600, 2400, 2200)): bot.gecmise_yaz(self.db, "0", f, 1e9 - (4 - i) * G)
        for i, f in enumerate((2400, 2200)): bot.gecmise_yaz(self.db, "1", f, 1e9 - (4 - i) * G)
        bot.gecmise_yaz(self.db, "9", 1, 1e9 - 40 * G); [bot.gecmise_yaz(self.db, "9", f, 1e9 - f * G) for f in (4, 3, 2)]
        self.assertFalse(bot.fiyati_oynak(self.db, "9", 1e9))             # 30 günden eski değişiklik sayılmaz
        self.assertTrue(bot.fiyati_oynak(self.db, "9", 1e9 - 12 * G))
        don({0: 1600, 1: 1700}); oynak = {a[0]["ad"]: a[0].get("oynak") for a in self.giden}
        self.assertEqual(oynak, {"Kazak 0": True, "Kazak 1": True})
        self.assertIn('"oynak": true', self.db.execute("SELECT liste FROM gonderi WHERE no=1").fetchone()[0])  # düzenlenen mesajda da kalır
        urun = {"ad": "Powertec TR-7000 Saç Kesme Makinesi", "url": "https://www.trendyol.com/x-p-1", "fiyat": 80}
        self.assertEqual(len(bot.dugmeler([(urun, 100, 20.0)])), 1)
        self.assertEqual(bot.dugmeler([({**urun, "oynak": True}, 100, 20.0)])[1]["url"], "https://www.akakce.com/arama/?q=Powertec%20TR-7000")
        for ad in ("Casio MTP-V001GL-9BUDF Kol Saati", "Jumbo Tencere", "Tchibo Cafissimo", "English Home Tencere"):
            self.assertEqual(len(bot.dugmeler([({**urun, "ad": ad}, 100, 20.0)])), 2, ad)

    def test_gunluk_ozet(self):
        simdi = [bot.datetime(2026, 12, 24, 21, 30)]
        class Saat(bot.datetime):
            @classmethod
            def now(cls, tz=None): return simdi[0]
        gunler = []; urun = {"ad": "A", "url": "https://x.com/1", "eski": 10.0, "fiyat": 5.0, "oran": 50, "bitti": False}; sonuc = [urun]
        def gun(g): gunler.append(g.isoformat()); return sonuc
        for ad, yeni in (("datetime", Saat), ("kanal_gunu", gun)):
            self.addCleanup(setattr, bot, ad, getattr(bot, ad)); setattr(bot, ad, yeni)
        giden = []
        def don(gonder=giden.append): bot.gunluk_ozet(self.db, gonder)
        don(); self.assertEqual((giden, gunler), ([], []))                           # ilk kurulumda dünün listesi gitmez
        simdi[0] = bot.datetime(2026, 12, 24, 23, 59); don(); self.assertEqual(giden, [])
        simdi[0] = bot.datetime(2026, 12, 25, 0, 0, 40)
        def patla(m): raise RuntimeError("Telegram kapalı")
        don(patla); don(); don()
        self.assertEqual((len(giden), gunler), (1, ["2026-12-24"] * 2)); self.assertIn("24 Aralık", giden[0])
        sonuc.clear(); simdi[0] = bot.datetime(2026, 12, 26, 0, 1); don(); don()     # ürün paylaşılmayan gün
        self.assertEqual((len(giden), gunler[2:]), (1, ["2026-12-25"]))

    def test_biten_kampanya(self):
        don = self.bitis_kur(10)
        don({i: 1500 for i in range(10)}); self.assertEqual([len(a[0]) for a in self.giden], [10])
        self.assertEqual(don({i: 2000 for i in range(5)}), [])                 # yarısı sürüyor
        self.assertEqual(don({5: 2000}), [(1, 10, 2000, True)])
        self.assertEqual(don({6: 2000}), [])
        self.assertEqual(don({i: 1500 for i in range(5)}), [(1, 10, 2000, False)])

    def test_izleme_hatasi_mesaji_tekrarlatmaz(self):
        don = self.bitis_kur()
        def patla(*a): raise ValueError("x")
        self.addCleanup(setattr, bot, "gonderiyi_kaydet", bot.gonderiyi_kaydet); bot.gonderiyi_kaydet = patla
        don({0: 1600}); don()
        self.assertEqual(len(self.giden), 1)

    def test_karsilastirma_dugmesi(self):
        """Büyük markanın ürününde ikinci düğme Akakçe aramasını açar: model kodu varsa onunla, yoksa adla aranır."""
        def ara(ad, site="www.trendyol.com"): return bot.aranacak_ad({"ad": ad, "url": f"https://{site}/x-p-1"})
        for ad, aranan in (
            ("Philips 5000Serisi 13in1, Erkek Bakım Seti,Yüz/Saç Tıraş Makinesi, Islak&Kuru, MG5942/15", "Philips MG5942/15"),
            ("Samsung OLED 65S85H 65'' 165 Ekran Uydu Alıcılı 4K Vision AI Smart TV (2026)", "Samsung 65S85H"),
            ("New Balance 740 Beyaz Unisex Ayakkabı U740WM2", "New Balance U740WM2"),
            ("ARÇELİK Fra 6364 S Gurmefry Xxl Airfryer", "ARÇELİK Fra 6364 S Gurmefry Xxl Airfryer"),
            ("APPLE MJRR4TU/A iPhone 18 Pro 256 GB Akıllı Telefon Bordo", "APPLE iPhone 18 Pro 256 GB"),
            ("Samsung Galaxy S26 Ultra 5G 12/512 Gb AKILLI TELEFON Gök Mavisi", "Samsung Galaxy S26 Ultra 5G 12/512 Gb"),
            ("Samsung Akıllı Telefon S26", "Samsung Akıllı Telefon S26"),
            ("ASUS Vivobook Go 15 7.Nesil Ryzen 5 7520U-8Gb-512Gb Ssd-15.6inc-W11", "ASUS Vivobook Go 15 7.Nesil Ryzen 5 7520U-8Gb-512Gb"),
            ("LENOVO LOQ/ AMD Ryzen 7 7445HS RTX3050 15.6\" W11", "LENOVO LOQ/ AMD Ryzen 7 7445HS RTX3050 15.6"),
            ("Emsan Çaydanlık Takımı Small 0,7 Lt - 1,5 Lt", "Emsan Çaydanlık Takımı Small 0.7 Lt 1.5 Lt"),
            ("H&M Slim Fit Tişört", "H&M Slim Fit Tişört"), ("U.S. Polo Assn. 1234AB Mont", "U.S. Polo 1234AB"),
            ("Kanz Yoğurt Yapma Makinesi", ""), ("Lgx Kulaklık", ""), ("Ipone 1011 Tıraş Makinesi", ""), ("", "")):
            self.assertEqual(ara(ad), aranan, ad)
        self.assertEqual(ara("Uzun Kollu Kaşe Ceket", "www.koton.com"), "Koton Uzun Kollu Kaşe Ceket")
        self.assertEqual(ara("Koton Kaşe Ceket", "www.koton.com"), "Koton Kaşe Ceket")
        self.assertEqual(ara("Uzun Kollu Kaşe Ceket", "www.boyner.com.tr"), "")
        self.assertEqual(ara("Philips A", "cosauniform.com"), "Philips A")  # tek ürün takibi başka sitelerden de olabilir

        urun = {"ad": "Philips Tıraş Makinesi MG5942/15", "url": "https://www.trendyol.com/x-p-1", "fiyat": 80}
        iki = bot.dugmeler([(urun, 100, 20.0)])
        self.assertEqual(iki, [{"text": "🛒 Ürüne git", "url": urun["url"], "style": "success"},
                               {"text": "🔎 Fiyat karşılaştır", "url": "https://www.akakce.com/arama/?q=Philips%20MG5942%2F15"}])
        self.assertEqual([d.get("style") for d in bot.dugmeler([(urun, 100, 20.0)], True)], [None, None])
        self.assertEqual(len(bot.dugmeler([({**urun, "ad": "Kanz Mikser"}, 100, 20.0)])), 1)
        self.assertIsNone(bot.dugmeler([(urun, 100, 20.0)] * 2))

    def test_baglanti_kopunca(self):
        """İstek gitmeden kopan bağlantı hemen yeniden denenir; mesaj gitmiş olabilecekse denenmez, iki kez gitmez."""
        URLError, HTTPError = bot.urllib.error.URLError, bot.urllib.error.HTTPError
        kopuk = URLError(ConnectionResetError(104, "Connection reset by peer")); ayar = {"token": "1:x", "kanal": "@k"}
        kart = '<div class="tgme_widget_message_wrap"><div data-post="k/7"><time datetime="2026-12-26T13:00:00+00:00" class="time"></time><div class="js-message_text">A</div></div></div>'
        def ag(*olaylar):
            olaylar, istekler, beklemeler = list(olaylar), [], []
            def ac(istek, timeout):
                istekler.append(istek.full_url); o = olaylar.pop(0)
                if isinstance(o, Exception): raise o
                return Yanit(o)
            for n, ad, yeni in ((bot.urllib.request, "urlopen", ac), (bot.time, "sleep", beklemeler.append), (bot, "MESAJ_ARASI", 0)):
                self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, yeni)
            return istekler, beklemeler
        class Yanit:
            def __init__(self, govde): self.govde = govde
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self): return self.govde.encode()
        gitti = '{"result": {"message_id": 5}}'
        for kopma in (0, 1, 2):
            istekler, beklemeler = ag(*[kopuk] * kopma, gitti)
            self.assertEqual((bot.telegrama_gonder(ayar, "A"), len(istekler), beklemeler), (5, kopma + 1, [2] * kopma + [0]))
            istekler, beklemeler = ag(*[kopuk] * kopma, kart)
            self.assertEqual(([m[0] for m in next(bot.kanal_sayfalari())], len(istekler), beklemeler), ([7], kopma + 1, [2] * kopma))
        for is_ in (lambda: bot.telegrama_gonder(ayar, "A"), lambda: next(bot.kanal_sayfalari())):
            istekler, _ = ag(*[kopuk] * 9)
            with self.assertRaises(URLError): is_()
            self.assertEqual(len(istekler), 3)
        for belirsiz in (ConnectionResetError(104, "x"), TimeoutError()):  # yanıt beklerken koptu
            istekler, _ = ag(belirsiz, gitti)
            with self.assertRaises(type(belirsiz)): bot.telegrama_gonder(ayar, "A")
            self.assertEqual(len(istekler), 1)
        istekler, _ = ag(HTTPError("u", 404, "yok", {}, None), kart)
        with self.assertRaises(HTTPError): next(bot.kanal_sayfalari())
        self.assertEqual(len(istekler), 1)

    def test_satici_degisimi(self):
        """Ucuz satıcı öne çıkınca "indirim" yazılmaz; aynı satıcı indirirse yazılır; satıcısı bilinmeyen eskisi gibidir."""
        def dene(gecmis, satici, fiyat=50.0, eski=100.0):
            self.db.execute("DELETE FROM satici")
            self.db.executemany("INSERT OR REPLACE INTO satici VALUES ('1',?,?,?)", gecmis)
            return bot.satici_degisti(self.db, "1", {"fiyat": fiyat, "satici": satici}, eski, 10)
        for beklenen, gecmis, satici in (
                (True, [(1, 100, 5)], 2), (False, [(1, 100, 5)], 1), (False, [], 2), (False, [(1, 100, 5)], None), (False, [(1, 90, 5)], 2),
                (True, [(1, 100.4, 5)], 2), (False, [(1, 100, 5), (2, 100, 9)], 2),   # son eski fiyatı 2 veriyordu
                (True, [(2, 100, 1), (2, 50, 3), (1, 100, 5)], 2),                    # iki satıcı arasında gidip geliyor
                (False, [(2, 80, 3), (1, 100, 5)], 2), (True, [(2, 55, 3), (1, 100, 5)], 2)):  # kendi fiyatını da indirdi / indirmedi
            self.assertIs(dene(gecmis, satici), beklenen, (gecmis, satici))

    def test_satici_degisimi_turda(self):
        simdi, bozuk, giden = [1e9], [], []
        urunler = {str(i): {"ad": f"DeFacto Kazak {i}{'abcdefghijkl'[i] * 4}", "url": f"https://www.trendyol.com/x-p-{i}", "fiyat": 100.0 + i, "satici": 1} for i in range(12)}
        def gonder(*a):
            if bozuk: raise bozuk.pop()
            giden.append(a); return len(giden)
        for n, ad, y in ((bot, "kategoriyi_cek", lambda url: {k: dict(u) for k, u in urunler.items()}), (bot, "satis_bilgisi_ekle", lambda u: None), (bot.time, "time", lambda: simdi[0])):
            self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, y)
        def don(): giden.clear(); simdi[0] += 600; bot.tur(self.db, [("https://www.trendyol.com/a-x-c1", 10, 0, 0)], gonder); return [(a[0]["url"][-1], bool(a[0].get("yeni_satici"))) for a in giden if not isinstance(a[0], list)]
        self.assertEqual(don(), [])
        urunler["1"].update(fiyat=50.0, satici=2); urunler["2"].update(fiyat=50.0)
        bozuk.append(OSError("ağ yok")); self.assertEqual(don(), [("2", False)])
        self.assertEqual(don(), [("1", True)])                                       # gönderilemeyen, sonraki turda da doğru anlaşılır
        self.assertTrue(json.loads(self.db.execute("SELECT liste FROM gonderi ORDER BY no LIMIT 1").fetchone()[0])[0][0]["yeni_satici"])
        for i in range(3, 12): urunler[str(i)]["fiyat"] = 60.0 + i
        urunler["0"].update(fiyat=40.0, satici=3)
        self.assertEqual(don(), [("0", True)])                                       # kampanyayla birlikte gelse de ayrı yazılır

    def test_satici_degisimi_mesaji(self):
        u = {"ad": "Roborock Süpürge", "url": "https://www.trendyol.com/x-p-1", "fiyat": 44999.0, "sira": 324, "yeni_satici": True, "etiket": ["🏪 Satıcı: Mi Shop"]}
        m, b = bot.mesaj_metni(u, 98100.0, 54.1), bot.bitti_metni(u, 98100.0, 98100.0)
        self.assertTrue(m.startswith("3️⃣2️⃣4️⃣ 🔄 <b>Daha ucuz satıcı çıktı</b> · Trendyol\n")); self.assertIn("\nÖnceki satıcıya göre 53.101 TL daha ucuz\n", m)
        for yok in ("🔥", "💰", "%54", "indirim"): self.assertNotIn(yok, m)
        self.assertIn("⛔ <b>Ucuz satıcı artık yok</b>", b)
        normal = bot.mesaj_metni({**u, "yeni_satici": False, "url": "https://www.trendyol.com/x-p-2", "sira": 325}, 98100.0, 54.1); self.assertIn("🔥🔥 <b>%54 indirim", normal)
        for metin, yeni in ((m, True), (b, True), (normal, False)):
            o, = bot.mesaj_urunleri(self.kanal_govdesi(metin)); self.assertEqual((o["ad"], o["oran"], o["yeni_satici"]), ("Roborock Süpürge", 54, yeni))
        self.kanal_kur([(1, "2026-12-29T10:00:00+00:00", self.kanal_govdesi(m)), (2, "2026-12-29T10:01:00+00:00", self.kanal_govdesi(normal)), (3, "2026-12-29T10:02:00+00:00", self.kanal_govdesi(b))])
        self.assertEqual([x["sira"] for x in bot.kanal_gunu(bot.datetime(2026, 12, 29))], [325])   # listelere yalnızca gerçek indirim girer

    def test_trendyol_saticisi(self):
        asil = bot.json_ld_ayikla; self.addCleanup(setattr, bot, "json_ld_ayikla", asil); bot.json_ld_ayikla = lambda s, a: {"762": {}, "9": {}}
        kart = '{"cardType":"PRODUCT","url":"\\u002Fapple\\u002Fiphone-p-762?boutiqueId=61&merchantId=925221","title":1}'
        self.assertEqual(bot.trendyol_ayikla(kart, "u")["762"]["satici"], 925221); self.assertNotIn("satici", bot.trendyol_ayikla(kart, "u")["9"])

    def test_arama_etiketleri(self):
        def al(fiyat, *e): return bot.arama_etiketleri({"fiyat": fiyat, "etiket": list(e)})
        self.assertEqual(al(249.99), ["#250tlaltı", "#500tlaltı", "#1000tlaltı"]); self.assertEqual(al(250), ["#500tlaltı", "#1000tlaltı"]); self.assertEqual(al(999), ["#1000tlaltı"]); self.assertEqual(al(1000), [])
        self.assertEqual(al(5000, "#ayakkabı", "📏 Numara: 40, 40.5, 44"), ["#numara40", "#numara40_5", "#numara44"])
        self.assertEqual(al(5000, "📏 Beden: sadece S"), ["#bedenS"]); self.assertEqual(al(5000, "📏 Beden: M, XXL, 2XL, 30/32, 40-45"), ["#bedenM", "#beden2XL", "#beden30_32", "#beden40_45"])
        m = bot.mesaj_metni({"ad": "A", "url": "https://www.trendyol.com/x-p-1", "fiyat": 5000.0}, 6000.0, 17); self.assertNotIn("#", m)
        self.assertNotIn("tlaltı", bot.bitti_metni({"ad": "A", "url": "https://www.trendyol.com/x-p-1", "fiyat": 100.0}, 200.0, 200.0))

    def test_yine_dustu(self):
        don = self.bitis_kur()
        don({0: 1600}); don({0: 1300}, 50); don({0: 1000}, 2); don({0: 2000}, 1); don(saat_sonra=20); don(saat_sonra=20); don({0: 1500}, 1)
        yine = [a[0].get("yine") for a in self.giden]
        self.assertEqual(yine, [None, {"no": 1, "fiyat": 1600, "once": "2 gün önce"}, {"no": 2, "fiyat": 1300, "once": "2 saat önce"}, None])  # biten indirimin devamı sayılmaz
        m = bot.mesaj_metni(*self.giden[1]); self.assertIn('\n⬇️ Yine düştü: <a href="https://t.me/indirimfinder1/1">2 gün önce</a> 1.600 TL\'ydi\n', m)
        o, = bot.mesaj_urunleri(self.kanal_govdesi(m)); self.assertEqual((o["ad"], o["fiyat"], o["url"]), ("Kazak 0", 1300, "https://www.koton.com/0"))
        self.assertEqual(json.loads(self.db.execute("SELECT liste FROM gonderi WHERE no=2").fetchone()[0])[0][0]["yine"]["no"], 1)

    def test_listeler_guncellenir(self):
        don = self.bitis_kur(3); don({0: 1000, 1: 1200, 2: 1400}); simdi = bot.datetime(2026, 12, 29, 10); duz = []
        urunler = [{"ad": f"Kazak {i}", "url": f"https://www.koton.com/{i}", "eski": 2000.0, "fiyat": f, "oran": 50 - i, "bitti": False, "sira": i + 1, "mesaj": i + 1} for i, f in enumerate((1000.0, 1200.0, 1400.0))]
        for no, tur in ((70, "saat"), (71, "uzun"), (72, "gün"), (73, "hafta")):
            self.assertIsNone(bot.listeyi_gonder(self.db, lambda m: no, tur, bot.datetime(2026, 12, 29, 0), bot.datetime(2026, 12, 29, 8), urunler)); self.db.execute("INSERT INTO sabitler VALUES (?,9e9)", (no,))
        bot.listeyi_gonder(self.db, lambda m: None, "saat", simdi, simdi, urunler)
        def gun(f=lambda no, m: duz.append((no, m))): duz.clear(); bot.listeleri_guncelle(self.db, f); return sorted(n for n, _ in duz)
        self.assertEqual(gun(), [])                                                  # hiçbiri bitmedi: boşuna düzenlenmez
        don({1: 2000}); self.assertEqual(gun(), [70, 71, 72, 73])
        for no, m in duz:
            self.assertEqual(bot.re.findall(r"No (\d+)</a> · ⛔ bitti", m), ["2", "2"] if no == 72 else ["2"]); self.assertEqual(bot.mesaj_urunleri(self.kanal_govdesi(m)), [])
        self.assertEqual(gun(), []); don({1: 1200}); self.assertEqual(gun(), [70, 71, 72, 73]); self.assertNotIn("⛔ bitti", duz[0][1])   # indirim geri geldi
        def patla(no, m): raise bot.TelegramHatasi(500, "x")
        def yok(no, m): raise bot.TelegramHatasi(400, "message not found")
        don({0: 2000}); self.assertEqual(gun(patla), []); self.db.execute("DELETE FROM sabitler WHERE no=70"); self.assertEqual(gun(), [71, 72, 73])  # üstten inen liste bırakılır
        don({2: 2000}); gun(yok); self.assertEqual(self.db.execute("SELECT count(*) FROM listeler").fetchone()[0], 0)

    def test_haftalik_liste(self):
        simdi, giden = self.saat_kur(2027, 1, 3, 19, 59), []
        t = lambda *a: bot.datetime(*a).timestamp()
        def ekle(no, zaman, i, eski, yeni, son=None, bitti=0, gorulme=None, **k):
            u = {"ad": f"Ürün{i} A", "url": f"https://www.koton.com/{i}", "fiyat": yeni, "sira": i, "etiket": ["#erkekgiyim #kazak"], **k}
            self.db.execute("INSERT INTO gonderi VALUES (?,?,0,?)", (no, zaman, json.dumps([(u, eski, 1)])))
            self.db.execute("INSERT INTO gonderi_urun VALUES (?,?,?,?,?,?)", (no, f"k{i}", eski, yeni, son or yeni, bitti))
            self.db.execute("INSERT OR REPLACE INTO urun VALUES (?,?,?,?,NULL,NULL,?)", (f"k{i}", u["ad"], u["url"], yeni, gorulme or t(2027, 1, 3, 19)))
        g = t(2026, 12, 30); ekle(1, g, 1, 100.0, 50.0); ekle(2, g, 2, 100.0, 30.0, bitti=1); ekle(3, g, 3, 100.0, 40.0, son=35.0); ekle(4, t(2026, 12, 27, 10), 4, 100.0, 10.0)
        ekle(5, g, 5, 100.0, 20.0, yeni_satici=True); ekle(6, g, 6, 100.0, 15.0, gorulme=t(2027, 1, 2, 10))
        def don(f=giden.append): bot.haftalik_liste(self.db, f)
        don(); self.assertEqual(giden, []); simdi[0] = bot.datetime(2027, 1, 3, 20, 1)
        def patla(m): raise RuntimeError("x")
        don(patla); don(); don(); m, = giden
        self.assertTrue(m.startswith("🏆 <b>Haftanın en iyileri</b> · 28 Aralık–3 Ocak\n")); self.assertEqual(bot.re.findall(r">Ürün(\d) A", m), ["3", "1"]); self.assertIn("<b>35 TL</b> (%65)", m)
        self.assertEqual(bot.mesaj_urunleri(self.kanal_govdesi(m)), []); self.assertEqual(bot.sabit_bitisi("hafta"), t(2027, 1, 6))
        self.assertEqual(bot.hafta_sonu(bot.datetime(2026, 12, 29, 21)), bot.datetime(2026, 12, 27, 20)); simdi[0] = bot.datetime(2027, 1, 9, 20, 1); don(); self.assertEqual(len(giden), 1)

    def test_giyim_siniri(self):
        bot.SIK_INDIRIM = 20
        giyim, ayakkabi, genel = "https://www.koton.com/erkek-kazak-suveter/", "https://www.trendyol.com/erkek-ayakkabi-x-g2-c114", "https://www.trendyol.com/kahve-makinesi-x-c1079"
        def u(url): return {"ad": "Koton Kazak", "url": url, "fiyat": 1.0}
        self.assertEqual([bot.en_az_oran(x, u(x), 10) for x in (giyim, giyim + "?page=2", ayakkabi, genel)], [20, 20, 20, 20]); self.assertEqual(bot.en_az_oran(giyim, u(giyim), 5), 5)
        for x, o in (("https://www.trendyol.com/televizyon-x-c104156", 10), ("https://www.trendyol.com/tablet-x-c103665", 4), ("https://www.trendyol.com/erkek-parfum-x-g2-c86", 10), ("https://www.trendyol.com/beyaz-esya-x-c103613", 20)):
            self.assertEqual(bot.en_az_oran(x, {"ad": "X", "url": x, "fiyat": 1.0}, o if o < 10 else 10), o, x)
        fiyat = {"a": 100.0, "b": 100.0}
        for n, ad, y in ((bot, "kategoriyi_cek", lambda url: {k: {"ad": f"{k * 5} Kazak", "url": f"https://www.koton.com/{k}", "fiyat": f} for k, f in fiyat.items()}), (bot, "satis_bilgisi_ekle", lambda u: None)):
            self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, y)
        def don(): self.giden.clear(); bot.tur(self.db, [(giyim, 10, 0, 0)], lambda *a: self.giden.append(a)); return [a[0]["url"][-1] for a in self.giden]
        don(); fiyat.update(a=81.0, b=79.0); self.assertEqual(don(), ["b"]); fiyat["a"] = 78.0; self.assertEqual(don(), ["a"])   # küçük düşüşler birikince yine yazılır

    def test_cocuk_ve_kadin_urunleri(self):
        G, A = "#erkekgiyim #mont", "#ayakkabı #sneaker"
        def d(ad, *e): return bot.erkek_degil({"ad": ad}, list(e))
        for ad, e in (("Koton Erkek Çocuk Sweat", G), ("KOTON ERKEK ÇOCUK MONT", G), ("Kız Çocuk Bot", A), ("Bebek Patik", A), ("Kazak 7-8 Yaş", G), ("Puma Bella KADIN Bej Sneaker", A)):
            self.assertTrue(d(ad, e), ad)
        for ad, e in (("Oksit Unisex Kadın Erkek Bot", A), ("Unisex Kadın Bot", A), ("Bebek Mavisi Gömlek", G), ("Koton Mont", G), ("Kadın Tıraş Makinesi", "#evaletleri #tıraş"), ("Çocuk Tableti", "#elektronik #tablet")):
            self.assertFalse(d(ad, e), ad)
        self.assertEqual([d("Mont", "📏 Beden: " + b, G) for b in ("sadece 5-6 Yaş", "7-8 Yaş, 9-10 Yaş", "S, M", "S, 13-14 Yaş")], [True, True, False, False])
        fiyat = {"a": ("Koton Erkek Çocuk Kazak", 100.0), "b": ("Koton Mont", 100.0), "c": ("Koton Kaban", 100.0)}
        def bilgi(u): u["etiket"] = ["📏 Beden: " + ("sadece 5-6 Yaş" if u["url"][-1] == "b" else "M")] + u["etiket"]
        for ad, y in (("kategoriyi_cek", lambda url: {k: {"ad": a, "url": f"https://www.koton.com/{k}", "fiyat": f} for k, (a, f) in fiyat.items()}), ("satis_bilgisi_ekle", bilgi)):
            self.addCleanup(setattr, bot, ad, getattr(bot, ad)); setattr(bot, ad, y)
        def don(): self.giden.clear(); bot.tur(self.db, [("https://www.koton.com/erkek-mont/", 10, 0, 0)], lambda *a: self.giden.append(a)); return [a[0]["url"][-1] for a in self.giden]
        don(); fiyat.update({k: (a, 50.0) for k, (a, f) in fiyat.items()}); self.assertEqual(don(), ["c"]); self.assertEqual(don(), [])

    def test_sessiz(self):
        """Küçük indirim ve satıcı değişimi sessiz, büyük indirim ve toplu mesajda en az biri büyükse sesli gider."""
        gonderilen = []
        def ac(istek, timeout): gonderilen.append(json.loads(istek.data)); return io.BytesIO(b'{"result": {"message_id": 1}}')
        bot.urllib.request.urlopen = ac; ayar = {"token": "1:x", "kanal": "@k"}
        def sessiz(*a): bot.mesaj_gonder(ayar, *a); return gonderilen[-1].get("disable_notification", False)
        def u(**k): return {"ad": "A", "url": "https://www.trendyol.com/x-p-1", "fiyat": 50.0, **k}
        self.assertEqual([sessiz(u(), 100.0, o) for o in (10, 29.9, 30, 80)], [True, True, False, False]); self.assertTrue(sessiz(u(yeni_satici=True), 100.0, 80))
        self.assertTrue(sessiz([(u(), 100.0, 29), (u(), 100.0, 12)])); self.assertFalse(sessiz([(u(), 100.0, 31), (u(), 100.0, 12)]))
        bot.telegrama_gonder(ayar, "liste"); self.assertNotIn("disable_notification", gonderilen[-1])

    def test_emojiler(self):
        """İndirim ve kazanç büyüdükçe emoji artar; çok azalan stok 🚨 ile yazılır; kanaldan geri okuma bozulmaz."""
        def mesaj(oran, eski=100.0, etiket=()):
            u = {"ad": "Kazak", "url": "https://www.trendyol.com/x-p-1", "fiyat": eski * (100 - oran) / 100, "etiket": list(etiket), "sira": 172}
            m = bot.mesaj_metni(u, eski, oran); o = bot.mesaj_urunleri(self.kanal_govdesi(m)); self.assertEqual([(x["ad"], x["oran"], x["sira"]) for x in o], [("Kazak", int(oran), 172)], m)
            return m
        for oran, bas in ((10, "📉"), (29.9, "📉"), (30, "🔥"), (49.9, "🔥"), (50, "🔥" * 2), (59, "🔥" * 2), (60, "🔥" * 3), (69.9, "🔥" * 3), (70, "🔥" * 5), (79, "🔥" * 5), (80, "🔥" * 6), (99, "🔥" * 6)):
            self.assertTrue(mesaj(oran).startswith(f"1️⃣7️⃣2️⃣ {bas} <b>%{int(oran)} indirim</b>"), (oran, mesaj(oran)[:40]))
        for eski, para in ((9000.0, "💰 4.500"), (10000.0, "💰💰 5.000"), (19990.0, "💰💰 9.995"), (20000.0, "💰💰💰 10.000")):
            self.assertIn(f"\n{para} TL daha ucuz\n", mesaj(50, eski))
        for e, y in (("⏳ Son 1 ürün", "🚨 Son 1 ürün"), ("⏳ M bedende son 3 ürün", "🚨 M bedende son 3 ürün"), ("⏳ Son 4 ürün", "⏳ Son 4 ürün"), ("⏳ Son 13 ürün", "⏳ Son 13 ürün"), ("⏳ Tükeniyor", "⏳ Tükeniyor"), ("🏪 Satıcı: A&B", "🏪 Satıcı: A&amp;B")):
            self.assertIn(f"\n{y}\n", mesaj(20, etiket=[e]))
        toplu = [({"ad": f"Çorap {i}", "url": f"https://www.trendyol.com/x-p-{i}", "fiyat": 100.0 + i}, 400.0, (300 - i) / 4) for i in range(6)]
        self.assertTrue(bot.kampanya_metni(toplu).startswith("🔥🔥🔥🔥🔥 <b>6 üründe indirim</b>")); self.assertEqual(len(bot.mesaj_urunleri(self.kanal_govdesi(bot.kampanya_metni(toplu)))), 6)

    def test_mesaj_duzenleme_istegi(self):
        istekler, yanit = [], [b'{"ok":true,"result":{"message_id":57}}']
        def ac(istek, timeout):
            istekler.append((istek.full_url.rsplit("/", 1)[1], json.loads(istek.data)))
            if isinstance(yanit[0], bytes): return io.BytesIO(yanit[0])
            raise bot.urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(json.dumps({"description": yanit[0]}).encode()))
        for n, ad, yeni in ((bot.urllib.request, "urlopen", ac), (bot, "MESAJ_ARASI", 0)):
            self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, yeni)
        a = {"token": "t", "kanal": "k"}
        urun = {"ad": "Kettle <1>", "url": "https://www.karaca.com/urun/a", "fiyat": 1600.0, "etiket": ["⭐ 4,5", "#mutfak"]}
        self.assertEqual(bot.mesaj_gonder(a, urun, 2000, 20.0), 57)
        self.assertIn("<b>1.600 TL</b>\n💰 400 TL daha ucuz\n", istekler[0][1]["text"])
        self.assertEqual([x["text"] for x in istekler[0][1]["reply_markup"]["inline_keyboard"][0]], ["🛒 Ürüne git"])
        bot.mesaj_duzenle(a, 57, [(urun, 2000, 20.0)], 1950.0, True)
        yol, g = istekler[1]
        self.assertEqual((yol, g["message_id"], len(g["reply_markup"]["inline_keyboard"][0])), ("editMessageText", 57, 1))
        self.assertNotIn("style", g["reply_markup"]["inline_keyboard"][0][0])   # biten indirimin düğmesi yeşil değil
        self.assertEqual(g["text"], '⛔ <b>İndirim bitti</b> · Karaca\n🍳 #mutfak\n\n<a href="https://www.karaca.com/urun/a">Kettle &lt;1&gt;</a>\n\n'
                         'Fiyatı şimdi <b>1.950 TL</b>\n<s>2.000 TL → 1.600 TL</s>\n')
        bot.mesaj_duzenle(a, 57, [(urun, 2000, 20.0)], 1620.0, False)
        self.assertIn("%19 indirim", istekler[2][1]["text"]); self.assertIn("<b>1.620 TL</b>\n💰 380 TL", istekler[2][1]["text"])
        bot.mesaj_duzenle(a, 58, [(urun, 2000, 20.0)] * 6, 2000.0, True)
        self.assertTrue(istekler[3][1]["text"].startswith("⛔ <b>Kampanya bitti</b> · Karaca\nÜrünlerin çoğunun fiyatı yeniden yükseldi.\n\n<b>🍳 Mutfak</b> (1)\n1. "))
        self.assertNotIn("reply_markup", istekler[3][1])
        yanit[0] = b"bozuk"; self.assertIsNone(bot.mesaj_gonder(a, urun, 2000, 20.0))   # yanıt okunmasa da mesaj gitmiştir
        yanit[0] = "Bad Request: message is not modified"; bot.mesaj_duzenle(a, 57, [(urun, 2000, 20.0)], 1950.0, True)
        yanit[0] = "Bad Request: message to edit not found"
        with self.assertRaises(bot.TelegramHatasi) as h:
            bot.mesaj_duzenle(a, 57, [(urun, 2000, 20.0)], 1950.0, True)
        self.assertEqual(h.exception.kod, 400)

    def test_reddedilen_sayfa_dinlenir(self):
        """Tek sayfası reddedilen site, o sayfa yüzünden tekrar tekrar durmaz; sayfa bir gün sonra yine denenir."""
        kotu, iyi = "https://www.trendyol.com/kotu-x-c1", "https://www.trendyol.com/iyi-x-c2"
        okunan, saat, red = [], [1e9], [True]
        def cek(url):
            okunan.append(url)
            if url == kotu and red[0]: raise bot.SiteEngeli("HTTP 403")
            return {url: {"ad": "A", "url": url, "fiyat": 1.0}}
        for n, ad, y in ((bot, "kategoriyi_cek", cek), (bot.time, "time", lambda: saat[0])):
            self.addCleanup(setattr, n, ad, getattr(n, ad)); setattr(n, ad, y)
        def don(sonra): saat[0] += sonra; okunan.clear(); bot.tur(self.db, [(kotu, 10, 0, 0), (iyi, 10, 0, 0)], lambda *a: None); return list(okunan)
        self.assertEqual([don(s) for s in (0, 600, 3600, 600, 7200)], [[kotu], [], [kotu], [], [iyi]])   # ikinci retten sonra site açılınca öbür sayfa okunur
        self.assertEqual(don(600), [iyi]); self.assertEqual(don(86400), [kotu]); self.assertEqual(don(7200), [iyi])
        red[0] = False; self.assertEqual(don(86400), [kotu, iyi]); red[0] = True
        self.assertEqual(don(600), [kotu]); self.assertEqual(don(7200), [kotu])                          # okunabilen sayfa tek retle dinlenmez

    def test_engelleyen_site_digerlerini_durdurmaz(self):
        self.addCleanup(setattr, bot, "SAYFA_DINLENME", bot.SAYFA_DINLENME); bot.SAYFA_DINLENME = 0  # burada sitenin arası denenir
        istekler = []
        def cek(url):
            istekler.append(url)
            if "teknosa" in url:
                raise bot.SiteEngeli("HTTP 403")
            return {url: {"ad": "x", "url": url, "fiyat": 5}}
        eski, bot.kategoriyi_cek, bekle, bot.SAYFA_ARASI = bot.kategoriyi_cek, cek, bot.SAYFA_ARASI, 0
        try:
            k = [(f"https://{s}/{i}", 10, 0, 0) for s in ("www.teknosa.com", "www.trendyol.com") for i in (1, 2)]
            self.assertEqual(bot.tur(self.db, k, None), (3, 2, 0))
            self.assertEqual(bot.tur(self.db, k, None), (2, 2, 0))  # ara verilen siteye gidilmez
            self.assertEqual(sum("teknosa" in u for u in istekler), 1)
            for beklenen in (3600, 7200, 14400, 21600, 21600):  # her rette ara uzar, en çok 6 saat
                self.db.execute("UPDATE ara SET bitis=0")
                bot.tur(self.db, k, None)
                bitis, = self.db.execute("SELECT bitis FROM ara").fetchone()
                self.assertAlmostEqual(bitis - bot.time.time(), beklenen, delta=5)
        finally:
            bot.kategoriyi_cek, bot.SAYFA_ARASI = eski, bekle

    def test_mesaj(self):
        m = bot.mesaj_metni({"ad": "A <b> & B", "url": "https://www.trendyol.com/x-p-1",
                             "fiyat": 1899.0}, 2499.9, 24.03)
        self.assertIn("1.899 TL", m); self.assertIn("2.499,90 TL", m); self.assertIn("Trendyol", m)
        self.assertIn("A &lt;b&gt; &amp; B", m)

unittest.main()
