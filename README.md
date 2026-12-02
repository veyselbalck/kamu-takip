
# Kamu İlan Takip

Scraper her çalıştırmada kaynaklardaki ilanları toplar; ilan ayrıntılarını ve
analiz sonuçlarını `data/ilanlar.sqlite3` içinde saklar. Daha önce ayrıntı
metni veritabanına kaydedilmiş bir ilan için sayfa tekrar açılmaz. Metni
okunamayan veya henüz analiz edilemeyen ilanlar sonraki çalıştırmalarda
yeniden denenir.

`data/profiles.json` mevcut iki rapor profilinin puan ve kişisel uygunluk
ayarlarını tutar. Yeni bir puan veya yaş şartı geldiğinde ilan metni yeniden
okunmadan rapor uygunluğu tekrar hesaplanır. `data/state.json` eski
çalıştırmalarla uyumluluk ve kurtarma için korunur; ilan metinlerinin asıl
kalıcı deposu SQLite veritabanıdır.

İlk çalıştırmada eski `state.json` kayıtları SQLite'a aktarılır. Eski scraper
analizden sonra bazı ilan metinlerini sildiği için, bu eski metinler geriye
dönük kurtarılamaz; kaydı/analizi tamamlanmış ilanlar yine de yeniden okunmaz.
Yeni okunan metinler artık kalıcı olarak saklanır.

Günlük çıktı `docs/index.html` ve `docs/onlisans.html` dosyalarına yazılır. Raporların görünümü
`report_ui.py` içindedir (tek dosyalık sayfa, açık/koyu tema, mobil uyum, arama ve filtre düğmeleri,
son başvuru tarihine göre renkli kartlar); veri mantığına dokunmadan oradan değiştirilebilir.
Kaynak bazında okuma hataları, analiz kuyruğu ve uygun bulunmayan ilanlar
raporlarda ayrı gösterilir. Çalıştırma ve kaynak özetleri de SQLite'ta
`scrape_runs` ve `source_runs` tablolarında tutulur.

İŞKUR'un e-Şube kamu aramasına ek olarak, [Kamu Memur Alım İlanları](https://www.iskur.gov.tr/ilanlar/kamu-memur-alim-ilanlari/)
ve [Kurumdışı Kamu İşçi Alım İlanları](https://www.iskur.gov.tr/ilanlar/kurumdisi-kamu-isci-alim-ilanlari/)
sayfalarındaki haritalar da ayrı kaynaklar olarak taranır. İlan bulunan illerin PDF
bağlantıları toplanır; PDF metni çıkarılır, gerektiğinde mevcut Gemini OCR yolu
veya Groq Vision OCR denenir ve ilanlar iki profilin rapor akışına dahil edilir.
Görüntü PDF'leri için PDFium sayfaları resme çevirir; Tesseract Türkçe OCR önce
yerel CPU'da çalışır, yeterli metin çıkaramazsa Gemini ve Groq denenir. Yerel OCR
API kotası tüketmez ve GPU gerektirmez. Self-hosted Windows runner'a Tesseract
kurulmalıdır; Türkçe dil modeli ilk çalıştırmada indirip yerel önbelleğe alınır.
İŞKUR PDF'si gerçek PDF olarak alınamazsa
tarayıcı isteğine ek olarak HTTP yedek yolu denenir ve iki yanıtın türü raporlanır.
Self-hosted Windows makinesine kurmak için PowerShell'de:

```powershell
winget install --id UB-Mannheim.TesseractOCR --exact
```

GitHub Actions, `GROQ_API_KEY` ve numaralı `GROQ_API_KEY_2`–`GROQ_API_KEY_5`
depolarını sırayla kullanır; kota veya hız sınırına takılan anahtar/model
çifti atlanıp sıradaki denenir. Ek hesap eklemek için GitHub deposunda
**Settings → Secrets and variables → Actions** altında `GROQ_API_KEY_3`,
`GROQ_API_KEY_4` ve `GROQ_API_KEY_5` adlarıyla secret oluşturun. `GEMINI_API_KEY`
ayrı bir yedektir; Gemini kotasının dolması tek başına Groq kotalarının da
dolduğu anlamına gelmez.

## Araştırma / öğretim görevlisi kadroları (birinci profil)

Akademik ilanlar (başlıkta öğretim elemanı, araştırma görevlisi vb.) genel analize girmez. Metninde
bilgisayar/yazılım/bilişim alanında araştırma görevlisi veya öğretim görevlisi kadrosu geçenler ayrı bir
yapay zekâ okumasından geçer (`analiz_akademik`, kategori `ARS_GOR`) ve ana raporda **"Araştırma görevlisi &
öğretim görevlisi (ALES + YDS)"** başlığı altında listelenir. Kartta KPSS yerine ALES, yabancı dil ve lisansüstü
şartı gösterilir. Yüksek lisans/doktora *mezuniyeti* zorunlu kadrolar ve yalnız öğretim üyesi kadroları elenir.
Bir çalıştırmada en çok `ARSGOR_MAX_ANALIZ` akademik ilan analiz edilir. Akademik ilan metinleri uzun tablolar
olduğu için 8.000 yerine 40.000 karaktere kadar saklanır.

`data/profiles.json` içindeki `ales` ve `yds` alanları doldurulursa (ör. `"ales": 78, "yds": 62`) taban puanı bunları
aşan akademik kadrolar "Profilinle uyuşmadığı için gizlenen ilanlar" paneline taşınır; `null` bırakılırsa hiçbiri
gizlenmez. Genel (akademik olmayan) ilanlarda ALES veya YDS istenmesi eleme nedeni değildir; bu puanlar KPSS taban
puanı olarak okunmaz.

## Tekrarlı ilanların birleştirilmesi

Aynı ilan birçok kaynakta yayımlanır (ör. Kariyer Kapısı, İlan.gov.tr, Memurlar.net, SBB). Raporda her ilan tek
kart olur; diğer kaynaklar kartın altında "Aynı ilan" olarak listelenir ve "bugün eklenen" sayısı kart başına
sayılır (kartın en eski kaynağı bugün görüldüyse yenidir). Eşleştirme (`ayni_ilan`):

- İki ilanın metni aynı kurumda %85+ örtüşüyorsa başlıklar farklı yazılmış olsa da aynı ilandır.
- Kurum ve pozisyon adı benzerse aynıdır; "Sözleşmeli", "Personel" gibi dolgu sözcükleri yok sayılır. Kadro
  sayısı kaynaktan kaynağa tutarsız çıktığı için (toplam / pozisyon başı) tek başına engel değildir.
- Başvuru bitiş tarihleri farklıysa (metin neredeyse aynı değilse) ayrı ilan turu sayılır.
- Eşleşme zincirlemedir; BOLUM/TUM_LISANS (ve ikinci raporda engelli/sağlık/önlisans) kategorileri birlikte
  birleştirilir, kategori çelişirse en özel kategori kazanır. Ana kart resmî kaynaktan seçilir, boş alanlar
  diğer kopyalardan tamamlanır.

Kart sırası (`sira_anahtari`): ağır tecrübe şartlısı en sona, sonra son başvuru tarihi yakın olan önce; tarihi
bilinmeyenler sonda ve en yeni görülen önde.

## Tekrarlayan okuma hataları

Ayrıntısı art arda 3 kez içerik nedeniyle okunamayan ilan (ör. OCR'ın çıkaramadığı taranmış PDF) her çalıştırmada
yeniden denenmez; haftada bir denenir (`okuma_ertele`). Ağ kaynaklı geçici hatalar (zaman aşımı, 403/429/5xx)
sayılmaz. Atlanan okumalar raporda "haftalığa alınan okuma" olarak görünür. Tesseract kurulup OCR düzelirse
bekleyen ilanlar en geç bir hafta içinde yeniden okunur.

## Üyelik ve başvuru takibi

Siteye `mrv` ve `bebi` kullanıcılarıyla girilir; her kullanıcı kendi raporuna (mrv → `index.html`,
bebi → `onlisans.html`) yönlenir. İlan kartlarındaki **Başvurdum** düğmesi ya da **Başvurularım** sayfasındaki
**Yeni başvuru** ile (rapora hiç düşmemiş ilanlar dahil, ör. İETT) başvuru kaydedilir. Her başvuruda başvuru tarihi,
beklenen sonuç/sınav tarihi, durum (sonuç bekliyor, sınav/mülakat, olumlu, olumsuz, vazgeçildi) ve not tutulur.
Sonuç tarihine 3 gün kala her sayfanın başında hatırlatma çıkar. Sonuç günü gelince (ya da tarih geçip sonuç
işaretlenmediyse) sayfa açılınca büyük bir "Bugün sonuç günü!" penceresi çıkar: Sonucu öğren, Olumlu, Olumsuz ve
"yarın hatırlat" düğmeleriyle.
**Takvime ekle** bir `.ics` dosyası indirir: telefon takvimi bir gün önce ve o gün sabah 09:00'da bildirim verir.

Veriler Supabase'de (ücretsiz plan) durur; her kullanıcı satır düzeyi güvenlikle (RLS) yalnız kendi kayıtlarını
görür. Kod `docs/uygulama.js`, ayarlar `docs/ayarlar.js`, tablo `supabase/kurulum.sql` içindedir; giriş ve
başvuru sayfaları `report_ui.py` ile üretilir (`python report_ui.py`). Ayarlar boşken site eskisi gibi girişsiz açılır.

Kurulum (bir kez):

1. [supabase.com](https://supabase.com) → yeni proje.
2. **SQL Editor** → `supabase/kurulum.sql` içeriğini yapıştır → **Run**.
3. **Authentication → Users → Add user → Create new user**: e-posta `mrv@kamu-takip.local`, şifre seç,
   **Auto Confirm User** işaretli. Aynısını `bebi@kamu-takip.local` için yap. (Panel bu adresi kabul etmezse
   gerçek bir e-posta kullan ve `docs/ayarlar.js` içindeki `eposta` alanını ona göre değiştir.)
4. **Authentication → Sign In / Providers → Email**: "Allow new users to sign up" kapalı olsun (yabancılar hesap açamasın).
5. **Project Settings → API**: Project URL ve `anon` / publishable anahtarını `docs/ayarlar.js` içine yaz,
   commit'le. `service_role` / secret anahtarını asla yazma.

### Uygun değil, başvurulanlar ve arşiv

- Kartlardaki **Uygun değil** düğmesi ilanı "Uygun değil" sekmesine, **Başvurdum** ise "Başvurduklarım" sekmesine
  taşır. Bu sekmeler "Tümü" görünümünde gizlidir; arama yapınca ya da sekmesi seçilince görünür. **Geri al** ilanı
  eski yerine döndürür. Bu işaretler `supabase/002_uygunsuz.sql` çalıştırılmış olmasını gerektirir.
- **Başvurdum** formu sonuç tarihini kendisi doldurur: ilan metninde sınav/sonuç tarihi yazıyorsa o (`sonucTarihi`
  analiz alanı, yalnız yeni okunan ilanlarda), yoksa ilanın son başvuru tarihi.
- `docs/arsiv.html` veritabanındaki bütün ilgili ilanları (süresi dolanlar ve kaynak sitelerden kalkanlar dahil)
  iki profil için aranabilir listeler. Günlük taramada yeniden yazılır; taramadan bağımsız üretmek için
  `python scraper.py --arsiv`.
- Başvuru başlangıç tarihi henüz gelmemiş ilanlar raporda **Başvurusu başlamayanlar** sekmesine taşınır ("Tümü"nde
  gizli) ve başlangıç günü gelince kendiliğinden ana listeye döner; arşivde "Henüz başlamayan" filtresi vardır.
- Kartlar kurumun bağlı olduğu bakanlığın rengini ve adını taşır (bağlı kuruluşlar anahtar sözcükle eşlenir, ör.
  Adli Tıp → Adalet, Gelir İdaresi → Hazine ve Maliye); belediyeler ve belediye şirketleri tek renktir. Eşleme listesi
  `docs/uygulama.js` içinde `KURUM_GRUPLARI`.
