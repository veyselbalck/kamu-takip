"""Üçüncü profil: ortaöğretim (sağlık meslek lisesi) mezunu, MYK Seviye 4 mekaniker + tamirci ustalık belgeli usta."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scraper  # noqa: E402


def analiz(**alan):
    an = {"kategori": "USTA_MEKANIK", "kurum": "Batman Belediyesi Personel A.Ş.", "pozisyon": "Rot Balans Ustası",
          "kadroSayisi": 1, "basvuruBitis": "20.12.2099", "kanit": "Rot balans ustalık belgesine sahip olmak",
          "egitimUygun": "Evet", "belgeSarti": "Ustalık belgesi", "belgeUygun": "Evet (tamirci ustalık belgesi)",
          "ozelKontenjan": "Yok", "cinsiyetSarti": "Yok", "yasSarti": "Yok", "deneyimSarti": "Yok",
          "kpssDurumu": "Aranmıyor", "kpssTuru": "Aranmıyor", "ikametSarti": "Yok", "ekSartlar": "Yok"}
    an.update(alan)
    return an


def kayit(an, baslik="Batman Belediyesi Personel A.Ş (Rot Balans Ustası)", aday=True):
    return {"baslik": baslik, "kaynak": "İŞKUR Kurumdışı Kamu İşçi Alım İlanları", "first_seen": "2026-12-01",
            "last_seen": "2026-12-03", "detail_checked": True, "metin": "Rot balans ustası " * 30,
            "p3": {"v": scraper.P3_VERSION, "aday": aday, **({"analiz": an} if an else {})}}


class OnSuzgecTest(unittest.TestCase):
    def test_usta_ve_lise_ilanlari_aday_olur(self):
        for t in ("Meslek Adı: Lastik Tamir Ustası", "USTA (OTO LASTİKÇİ)", "Rot Balans Ustası",
                  "Otomotiv Mekanikerliği Ustalık Belgesine Sahip Olmak", "Ortaöğretim (Lise ve Dengi)",
                  "KPSS P94 puan türünden", "Mekaniker (Kompresör) | TTK | Kamu / Daimi / Tam Zamanlı"):
            self.assertTrue(scraper.ADAY3_ANAHTAR.search(t), t)

    def test_plastik_cerrahi_lastik_sayilmaz(self):
        self.assertIsNone(scraper.P3_USTA.search("Plastik, Rekonstrüktif ve Estetik Cerrahi"))
        self.assertIsNone(scraper.ADAY3_ANAHTAR.search("Plastik Sanatlar alanında doçent"))

    def test_oncelik_rot_balans_ve_lastik_en_once(self):
        self.assertEqual(scraper.oncelik3("Rot Balans Ustası", ""), 0)
        self.assertEqual(scraper.oncelik3("Lastik tamircisi", ""), 0)
        self.assertLess(scraper.oncelik3("Kaynakçı", "ustalık belgesi"), scraper.oncelik3("Memur", "ortaöğretim"))

    def test_istem_profilin_belgelerini_icerir(self):
        kural = scraper.kategori3_kurali()
        self.assertIn("Seviye 4", kural)
        self.assertIn("ustalık", kural)
        self.assertIn("rot-balans", kural)


class SartKontrolTest(unittest.TestCase):
    def test_bos_profil_bilgisi_ilani_gizlemez_etiket_olur(self):
        profil = dict(scraper.PROFIL3, yas=None, cinsiyet=None, tecrube_yil=None, kpss_ortaogretim=None, kpss_yok=False)
        a = analiz(yasSarti="23-40 yaş", deneyimSarti="EN AZ 3 YIL rot ve balans deneyimi",
                   cinsiyetSarti="Erkek", kpssTuru="KPSS-P94 en az 60 puan")
        neden, _, _, etiket = scraper.profil3_kontrol(a, profil)
        self.assertIsNone(neden)
        self.assertTrue(any("3+ yıl" in e for e in etiket))
        self.assertTrue(any("yaş" in e for e in etiket))
        self.assertTrue(any("erkek" in e for e in etiket))
        self.assertTrue(any("KPSS en az 60" in e for e in etiket))

    def test_profil_doluysa_uymayan_sart_gizler(self):
        a = analiz(yasSarti="35 yaşından gün almamış olmak")
        self.assertIn("yaş", scraper.profil3_kontrol(a, dict(scraper.PROFIL3, yas=36))[0])
        self.assertIsNone(scraper.profil3_kontrol(a, dict(scraper.PROFIL3, yas=30))[0])
        a = analiz(cinsiyetSarti="Kadın")
        self.assertIn("kadın", scraper.profil3_kontrol(a, dict(scraper.PROFIL3, cinsiyet="Erkek"))[0])
        a = analiz(deneyimSarti="en az 5 yıl")
        self.assertIn("deneyim", scraper.profil3_kontrol(a, dict(scraper.PROFIL3, tecrube_yil=3))[0])
        self.assertIsNone(scraper.profil3_kontrol(a, dict(scraper.PROFIL3, tecrube_yil=8))[0])
        a = analiz(kpssTuru="KPSS-P94 en az 70 puan")
        self.assertIn("KPSS", scraper.profil3_kontrol(a, dict(scraper.PROFIL3, kpss_ortaogretim=65, kpss_yok=False))[0])
        a = analiz(ikametSarti="Var: Ankara")
        self.assertIn("ikamet", scraper.profil3_kontrol(a, dict(scraper.PROFIL3, ikamet_il="İzmir"))[0])
        self.assertIsNone(scraper.profil3_kontrol(a, dict(scraper.PROFIL3, ikamet_il="Ankara"))[0])

    def test_kpss_yoksa_kpss_sartli_ilan_gizlenir(self):
        profil = dict(scraper.PROFIL3, kpss_yok=True)
        self.assertIn("KPSS", scraper.profil3_kontrol(analiz(kpssDurumu="Zorunlu", kpssTuru="KPSS-P94"), profil)[0])
        self.assertIn("KPSS", scraper.profil3_kontrol(
            analiz(kpssDurumu="Belirtilmemiş", kpssTuru="KPSS-P94 en az 60 puan"), profil)[0])
        self.assertIsNone(scraper.profil3_kontrol(analiz(kpssDurumu="Aranmıyor"), profil)[0])
        neden, _, _, etiket = scraper.profil3_kontrol(analiz(kpssDurumu="Tercih sebebi"), profil)
        self.assertIsNone(neden)
        self.assertIn("KPSS tercih sebebi (zorunlu değil)", etiket)

    def test_tercih_ili_one_alinir_baska_ilde_ikamet_gizlenmez(self):
        profil = dict(scraper.PROFIL3, tercih_il="Gaziantep", ikamet_il=None)
        uzak = dict(analiz(ikametSarti="Var: Ankara", gorevYeri="Ankara"), _il="Ankara")
        neden, _, _, etiket = scraper.profil3_kontrol(uzak, profil)
        self.assertIsNone(neden)
        self.assertIn(("pin", "ikamet şartı: Ankara (taşınman gerekir)"), etiket)
        yakin = dict(analiz(gorevYeri="Gaziantep / Şehitkamil"), _il="Gaziantep", _p3=True)
        self.assertIn(("pin", "Gaziantep: evine yakın"), scraper.profil3_kontrol(yakin, profil)[3])
        self.assertGreater(scraper.uyum_puani(yakin), scraper.uyum_puani(dict(yakin, _il="Batman", gorevYeri="Batman")))
        self.assertIn("evine yakın", scraper.card_html(dict(yakin, _etiketler=[("pin", "Gaziantep: evine yakın")])))

    def test_ilan_okuma_kurali_hemsire_yardimciligi_dalini_bilir(self):
        self.assertIn("Hemşire Yardımcılığı", scraper.kategori3_kurali())

    def test_tercihen_deneyim_zorunlu_sayilmaz(self):
        self.assertEqual(scraper._deneyim_yili("Tercihen en az 2 yıl"), 0)
        self.assertEqual(scraper._deneyim_yili("EN AZ 3 YIL"), 3)

    def test_yas_araligi(self):
        self.assertEqual(scraper._yas_araligi("23-40 yaş aralığında"), (23, 40))
        self.assertEqual(scraper._yas_araligi("35 (otuz beş) yaşından gün almamış olmak"), (None, 35))
        self.assertEqual(scraper._yas_araligi("18 yaşını tamamlamış olmak"), (18, None))
        self.assertEqual(scraper._yas_araligi("Yok"), (None, None))

    def test_ozel_kontenjan_ve_belge_uyumsuzlugu_gizlenir(self):
        self.assertIn("özel gruba", scraper.dogrula3(analiz(ozelKontenjan="Engelli"), ""))
        self.assertIn("belge", scraper.dogrula3(analiz(belgeUygun="Hayır (yalnız: elektrikçi ustalık belgesi)"), ""))
        self.assertIn("eğitim", scraper.dogrula3(analiz(egitimUygun="Hayır (önlisans)"), ""))
        self.assertIsNone(scraper.dogrula3(analiz(), ""))

    def test_belirsiz_belge_uyari_olur(self):
        _, _, uyari, _ = scraper.profil3_kontrol(analiz(belgeUygun="Kontrol (alanında belge isteniyor)"))
        self.assertIn("belge şartı", uyari)


class RaporTest(unittest.TestCase):
    def setUp(self):
        self.ads = {
            "https://x/rot": kayit(analiz()),
            "https://x/lise": kayit(analiz(kategori="ORTAOGRETIM", pozisyon="Sürekli İşçi (Park Bahçe)",
                                           kurum="Ondokuz Mayıs Üniversitesi", belgeUygun="Şart yok"),
                                    baslik="Ondokuz Mayıs Üniversitesi Sürekli İşçi Alım İlanı"),
            "https://x/engelli": kayit(analiz(kurum="MSB", pozisyon="Temizlik", ozelKontenjan="Engelli"),
                                       baslik="MSB engelli işçi alımı"),
            "https://x/bekleyen": kayit(None, baslik="Belediye şoför alımı"),
        }
        self.bugun = set(self.ads)

    def test_gruplar_gizlenenler_ve_bekleyen(self):
        gruplar, dolmus, _, bekleyen = scraper.p3_rapor(self.ads, self.bugun, {"first_run": "2026-01-01"})
        self.assertEqual([c["kurum"] for c in gruplar["USTA_MEKANIK"]], ["Batman Belediyesi Personel A.Ş."])
        self.assertEqual([c["kurum"] for c in gruplar["ORTAOGRETIM"]], ["Ondokuz Mayıs Üniversitesi"])
        self.assertEqual([c["kurum"] for c in gruplar["_uymayan"]], ["MSB"])
        self.assertEqual(bekleyen, 1)
        self.assertEqual(dolmus, [])
        rot = gruplar["USTA_MEKANIK"][0]
        self.assertGreaterEqual(rot["_uyum"], scraper.UYUM_GUCLU)

    def test_sayfa_uc_bolum_ve_belge_satiri(self):
        gruplar, dolmus, elle, bekleyen = scraper.p3_rapor(self.ads, self.bugun, {"first_run": "2026-01-01"})
        html = scraper.build_report3(gruplar, dolmus, elle, bekleyen, "")
        for parca in ('id="usta"', 'id="saglik"', 'id="lise"', "Belge / alan", "Rot Balans Ustası",
                      'href="ortaogretim.html" class=on'):
            self.assertIn(parca, html)
        self.assertNotIn("&amp;amp;", html)

    def test_arsivde_ucuncu_profil_bolumu(self):
        y = scraper.arsiv_ilanlari3(self.ads)
        self.assertEqual(sorted(a["kurum"] for a in y), ["Batman Belediyesi Personel A.Ş.", "Ondokuz Mayıs Üniversitesi"])
        html = scraper.build_arsiv(self.ads)
        self.assertIn('id="arsiv-y"', html)


if __name__ == "__main__":
    unittest.main()
