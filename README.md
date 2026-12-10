# Kamu İlan Takip

Kamu kurumlarının personel alım ilanlarını her gün otomatik toplayan, yapay zekâ ile okuyup kişinin şartlarına göre eleyen ve sonucu statik bir web raporu olarak yayımlayan bir araç.

Amaç basit: sayfayı açan kişi "bana uyan ilan hangisi, son başvuru ne zaman?" sorusunun cevabını ilk bakışta görsün.

## Özellikler

- **Çoklu kaynak:** İlan.gov.tr, Resmî Gazete, Kariyer Kapısı, SBB, ÇŞB, İŞKUR ve Memurlar.net taranır. Görüntü olarak yayımlanan PDF ilanlar için OCR kullanılır.
- **Profile göre eleme:** KPSS puanı ve türü, bölüm, yaş, deneyim, cinsiyet ve belge gibi şartlar ilan metniyle karşılaştırılır. Uymayan ilanlar ayrı bir panelde, gerekçesiyle birlikte gösterilir.
- **Kanıtlı karar:** Her karar ilan metninden alıntılanan bir kanıtla birlikte sunulur. Emin olunamayan durumlar "kontrol et" uyarısı taşır.
- **Tekrarsız liste:** Aynı ilanın farklı sitelerdeki kopyaları tek kartta birleşir.
- **Başvuru takibi:** Başvurular, sonuç tarihleri ve notlar kaydedilir. Sonuç gününde hatırlatma çıkar ve takvim (`.ics`) dosyası indirilebilir.
- **Arşiv:** Süresi dolmuş olanlar dahil tüm ilanlar aranabilir.
- **Arayüz:** Tek dosyalık sayfalar, açık/koyu tema, mobil uyum, arama ve filtreler.

## Nasıl çalışır?

```
Kaynaklar ──► Scraper ──► Yapay zekâ analizi ──► Profil süzgeci ──► Birleştirme ──► HTML rapor
(ilan siteleri, PDF)   (metin + OCR)      (şart çıkarımı)    (uygun / uygun değil)   (tekrarları sil)   (docs/)
```

1. **Toplama:** `scraper.py` kaynaklardaki ilanları çeker. PDF ilanlarda metin çıkarılır; gerekirse Tesseract, Gemini veya Groq ile OCR yapılır.
2. **Analiz:** Her ilan bir kez okunur. Sonuçlar SQLite veritabanına (`data/ilanlar.sqlite3`) kaydedilir, böylece aynı ilan tekrar okunmaz.
3. **Süzme:** `data/profiles.json` içindeki profil ayarları analiz sonuçlarıyla karşılaştırılır. Profil değişirse ilan metni yeniden okunmadan uygunluk yeniden hesaplanır.
4. **Birleştirme:** Aynı kurum ve pozisyona ait kopyalar tek karta indirilir.
5. **Yayın:** `report_ui.py` her profil için `docs/` altında statik HTML üretir. GitHub Actions bu akışı günde bir kez çalıştırır ve sonucu GitHub Pages üzerinden yayımlar.

## Proje yapısı

| Yol | Açıklama |
| --- | --- |
| `scraper.py` | Toplama, analiz, süzme ve birleştirme |
| `report_ui.py` | HTML rapor ve sayfa üretimi |
| `data/` | SQLite veritabanı, profil ayarları |
| `docs/` | Üretilen raporlar ve istemci betikleri |
| `supabase/` | Başvuru takibi için veritabanı şemaları |
| `tests/` | Testler |
| `.github/workflows/` | Günlük çalıştırma akışı |

## Kurulum

```bash
pip install -r requirements.txt
python scraper.py        # ilanları topla ve raporları üret
python report_ui.py      # yalnızca sayfaları yeniden üret
python scraper.py --arsiv  # arşiv sayfasını üret
```

Yapay zekâ ve OCR için `GEMINI_API_KEY` ve `GROQ_API_KEY` ortam değişkenleri (GitHub Actions'ta repository secret) gerekir. Görüntü PDF'ler için yerel OCR kullanılacaksa [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) kurulu olmalıdır.

Başvuru takibi isteğe bağlıdır; `docs/ayarlar.js` boş bırakılırsa rapor girişsiz, salt okunur çalışır.

## Testler

```bash
python -m pytest tests
```
