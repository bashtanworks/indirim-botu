import unittest
import bot

S = 3600

class FiyatTesti(unittest.TestCase):
    def setUp(self):
        self.db, self.giden = bot.veritabani(":memory:"), []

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
        for s in (1, 13, 25):
            self.gor(1500, s)
        self.assertTrue(self.gor(1200, 26))
        self.assertEqual(self.giden[0][1], 1500)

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
        self.assertEqual(len(k), len(satirlar))
        self.assertLessEqual({bot.urlsplit(x[0]).netloc for x in k}, set(bot.SITELER))
        for url, indirim, *_ in k:
            if "tablet" in url or "ipad" in url:
                self.assertEqual(indirim, 4, url)
        self.assertEqual(len(bot.siraya_koy(k)), len(k))

    def test_gecersiz_adresler(self):
        for u in ("http://www.trendyol.com/a-x-c1", "https://www.trendyol.com/sr?q=a",
                  "https://www.hepsiburada.com/a-c-1", "https://www.teknosa.com/arama/a-c-1"):
            self.assertFalse(bot.gecerli_adres(u), u)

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
            self.assertLessEqual(len(secilen), 15)
            self.assertLessEqual(set(sik), set(secilen))
            for k in secilen:
                sayac[k] = sayac.get(k, 0) + 1
                self.db.execute("INSERT OR REPLACE INTO okuma VALUES (?,?)", (k[0], simdi))
            simdi += 600
        self.assertEqual({sayac[k] for k in seyrek}, {2})  # hepsi saatte bir okunur

    def test_github_calisirken_yalniz_okuyamadiklari(self):
        k = bot.kategorileri_oku(10)
        self.assertEqual(bot.yerel_kategoriler(k, False), k)
        kalan = {bot.urlsplit(x[0]).netloc for x in bot.yerel_kategoriler(k, True)}
        self.assertEqual(kalan, bot.GITHUB_OKUYAMAZ)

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
            k, g = [("https://www.koton.com/erkek-mont/", 10, 0, 0)], lambda *a: self.giden.append(a)
            bot.tur(self.db, k, g)
            fiyat[0] = 50
            self.assertEqual(bot.tur(self.db, k, g), (1, 30, 0))
            self.assertEqual(len(self.giden), 20)
            bot.tur(self.db, k, g); bot.tur(self.db, k, g)
            self.assertEqual(len(self.giden), 30)  # kalanlar gelir, tekrar olmaz
        finally:
            bot.kategoriyi_cek, bot.SAYFA_ARASI = eski, bekle

    def test_engelleyen_site_digerlerini_durdurmaz(self):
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
