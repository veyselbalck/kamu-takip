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
        self.assertIn('<script src="ayarlar.js"></script><script src="uygulama.js"></script>', head)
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


if __name__ == "__main__":
    unittest.main()
