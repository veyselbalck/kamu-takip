import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import report_ui  # noqa: E402


class UygulamaSayfalariTest(unittest.TestCase):
    def test_her_sayfa_uyelik_betiklerini_headde_yukler(self):
        html = report_ui.page("t", "<p>x</p>", "index", updated="bugün")
        head = html.split("</head>")[0]
        self.assertRegex(head, r'<script src="ayarlar\.js\?v=[0-9a-f]{10}"></script><script src="uygulama\.js\?v=[0-9a-f]{10}"></script>')
        self.assertLess(head.index("ayarlar.js"), head.index("uygulama.js"))
        self.assertIn('href="basvurular.html"', html)
        self.assertIn("Son güncelleme: bugün.", html)

    def test_giris_sayfasi_form_ve_sekmesiz(self):
        html = report_ui.giris_sayfasi()
        for parca in ('id="giris-form"', 'name="kadi"', 'name="sifre"', 'id="giris-hata"', 'id="kurulum-uyari"'):
            self.assertIn(parca, html)
        self.assertNotIn('href="index.html"><svg', html)  # üst sekmeler giriş sayfasında yok
        self.assertNotIn("Son güncelleme", html)

    def test_basvuru_sayfasi_kok_elemani_ve_etkin_sekme(self):
        html = report_ui.basvuru_sayfasi()
        self.assertIn('id="basvuru-app"', html)
        self.assertIn('href="basvurular.html" class=on aria-current=page', html)

    def test_sayfalar_klasore_yazilir(self):
        with tempfile.TemporaryDirectory() as d:
            report_ui.uygulama_sayfalarini_yaz(d)
            self.assertEqual(sorted(os.listdir(d)), ["basvurular.html", "giris.html"])


class ArsivTest(unittest.TestCase):
    def setUp(self):
        import datetime
        import scraper
        self.s, self.bugun = scraper, datetime.date(2026, 12, 3)

        def ilan(kurum, bitis, kategori="BOLUM", sonuc=None, p2=None):
            an = {"kategori": kategori, "kurum": kurum, "pozisyon": f"{kurum} Bilgisayar Mühendisi",
                  "basvuruBitis": bitis, "kanit": "bilgisayar mühendisliği lisans mezunu olmak", "sonucTarihi": sonuc}
            return {"baslik": an["pozisyon"], "kaynak": "Test", "first_seen": "2026-11-01", "last_seen": "2026-11-20",
                    "metin": kurum * 20, "analiz": an, "p2": {"analiz": p2} if p2 else {}}

        self.ads = {
            "https://x/1": ilan("Doğu Kurumu", "01.11.2026"),                       # süresi dolmuş, listeden kalkmış
            "https://x/2": ilan("Batı Kurumu", "20.12.2026", sonuc="10.01.2027"),   # aktif, sonuç tarihi biliniyor
            "https://x/3": ilan("Kuzey Kurumu", "05.12.2026"),                      # aktif, daha yakın
            "https://x/4": ilan("İlgisiz Kurum", "20.12.2026", kategori="ILGISIZ"),
            "https://x/5": ilan("Güney Kurumu", None, kategori="ILGISIZ",
                                p2={"kategori": "ENGELLI_KADRO", "kurum": "Güney Kurumu", "pozisyon": "Engelli memur",
                                    "basvuruBitis": "10.12.2026"}),
        }

    def test_hicbir_ilgili_ilan_kaybolmaz_ve_siralama(self):
        v, b = self.s.arsiv_ilanlari(self.ads, self.bugun)
        self.assertEqual([a["kurum"] for a in v], ["Kuzey Kurumu", "Batı Kurumu", "Doğu Kurumu"])
        self.assertEqual([a["kurum"] for a in b], ["Güney Kurumu"])

    def test_arsiv_karti_tarih_ve_durum_verisi(self):
        v, _ = self.s.arsiv_ilanlari(self.ads, self.bugun)
        bati = self.s.arsiv_karti(v[1], self.bugun)
        self.assertIn('data-aktif="1"', bati)
        self.assertIn('data-son="2026-12-20"', bati)
        self.assertIn('data-sonuc="2027-01-10"', bati)
        self.assertIn('data-linkler="https://x/2"', bati)
        dogu = self.s.arsiv_karti(v[2], self.bugun)
        self.assertIn('data-aktif="0"', dogu)
        self.assertIn("Süresi doldu", dogu)

    def test_basvurusu_baslamayan_ilan_isaretlenir(self):
        self.ads["https://x/6"] = dict(self.ads["https://x/2"], analiz=dict(
            self.ads["https://x/2"]["analiz"], kurum="Gelir İdaresi", basvuruBaslangic="13 Ocak 2027",
            basvuruBitis="3 Şubat 2027"))
        v, _ = self.s.arsiv_ilanlari(self.ads, self.bugun)
        gelir = [a for a in v if a["kurum"] == "Gelir İdaresi"][0]
        kart = self.s.arsiv_karti(gelir, self.bugun)
        self.assertIn('data-baslamadi="1"', kart)
        self.assertIn('data-baslangic="2027-01-13"', kart)
        self.assertIn("13.01.2027’de başlıyor", kart)
        self.assertIn('data-baslamadi="0"', self.s.arsiv_karti(v[0], self.bugun))

    def test_arsiv_sayfasi_iki_profil_ve_filtreler(self):
        html = self.s.build_arsiv(self.ads, self.bugun)
        self.assertIn('id="arsiv-v"', html)
        self.assertIn('id="arsiv-b"', html)
        self.assertIn('data-mode="bitti"', html)
        self.assertIn('href="arsiv.html" class=on', html)
        self.assertNotIn("&amp;amp;", html)


if __name__ == "__main__":
    unittest.main()
