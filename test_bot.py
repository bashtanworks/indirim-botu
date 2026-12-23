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

    def test_mesaj(self):
        m = bot.mesaj_metni({"ad": "A <b> & B", "url": "https://u", "fiyat": 1899.0}, 2499.9, 24.03)
        self.assertIn("1.899 TL", m); self.assertIn("2.499,90 TL", m)
        self.assertIn("A &lt;b&gt; &amp; B", m)

unittest.main()
