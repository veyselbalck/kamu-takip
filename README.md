
# Kamu İlan Takip

Scraper her çalıştırmada kaynaklardaki ilanları toplar; ilan ayrıntılarını ve
analiz sonuçlarını `data/ilanlar.sqlite3` içinde saklar. Daha önce ayrıntı
metni veritabanına kaydedilmiş bir ilan için sayfa tekrar açılmaz. Metni
okunamayan veya henüz analiz edilemeyen ilanlar sonraki çalıştırmalarda
yeniden denenir.

`data/profiles.json` üç rapor profilinin puan ve kişisel uygunluk
ayarlarını tutar. Yeni bir puan veya yaş şartı geldiğinde ilan metni yeniden
okunmadan rapor uygunluğu tekrar hesaplanır. `data/state.json` eski
çalıştırmalarla uyumluluk ve kurtarma için korunur; ilan metinlerinin asıl
kalıcı deposu SQLite veritabanıdır.

İlk çalıştırmada eski `state.json` kayıtları SQLite'a aktarılır. Eski scraper
analizden sonra bazı ilan metinlerini sildiği için, bu eski metinler geriye
dönük kurtarılamaz; kaydı/analizi tamamlanmış ilanlar yine de yeniden okunmaz.
Yeni okunan metinler artık kalıcı olarak saklanır.

Günlük çıktı `docs/index.html`, `docs/onlisans.html` ve `docs/ortaogretim.html` dosyalarına yazılır. Raporların görünümü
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

`data/profiles.json` içindeki `ales` ve `yds` alanları doldurulursa (şu an V için `yds: 41`, `ales` sonuç bekleniyor) (ör. `"ales": 78, "yds": 62`) taban puanı bunları
aşan akademik kadrolar "Profilinle uyuşmadığı için gizlenen ilanlar" paneline taşınır; `null` bırakılırsa hiçbiri
gizlenmez. Genel (akademik olmayan) ilanlarda ALES veya YDS istenmesi eleme nedeni değildir; bu puanlar KPSS taban
puanı olarak okunmaz.

## Üçüncü profil: usta & lise (mryusuf)

`data/profiles.json` içindeki `kardesim` profili: ortaöğretim (sağlık meslek lisesi) mezunu; MYK onaylı Seviye 4
Mekaniker (Tamirci) belgesi ve tamirci ustalık belgesi var; rot-balans ve lastik uzmanı. Rapor `docs/ortaogretim.html`.

- Ön süzgeç (`ADAY3_ANAHTAR`): lastik, rot-balans, mekaniker, oto tamir/bakım-onarım, ağır vasıta/iş makinesi tamiri,
  ustalık/kalfalık, mesleki yeterlilik, ortaöğretim/lise, KPSS P94, sürekli işçi, İŞKUR "Kamu / Daimi" ilanları.
  Ayrı yapay zekâ okuması (`analiz3`) ilanı üç kategoriye ayırır: **USTA_MEKANIK** (oto tamir, lastik, rot-balans,
  mekanik), **SAGLIK_LISE** (lise düzeyi sağlık kadroları), **ORTAOGRETIM** (lise mezunlarına açık diğer kadrolar).
  Rot-balans / lastik / oto mekanik kadroları kuyrukta ve raporda en öne alınır. Bir çalıştırmada en çok
  `P3_MAX_ANALIZ` ilan okunur; kalanlar sonraki çalıştırmalara kalır.
- MYK Seviye 4 belgesi Seviye 1–3 isteyen şartları, ustalık belgesi kalfalık şartını da karşılar sayılır. Başka
  mesleğin belgesini (elektrikçi, kaynakçı…) isteyen, yalnız önlisans/lisans mezununa ya da yalnız engelli / eski
  hükümlü / terör mağduru kontenjanına açık ilanlar "Uygun görünmediği için gizlenen ilanlar" paneline gider. Belge
  türü belirsizse kart gizlenmez, kırmızı "kontrol et" uyarısı taşır.
- `kpss_yok: true` iken KPSS'si zorunlu olan (ya da taban puan yazıp "aranmıyor / tercih sebebi" demeyen) ilanlar
  gizlenir; puan girilirse (`kpss_ortaogretim`) yalnız taban puanı yüksek olanlar gizlenir. `yas` ve `cinsiyet`
  (`"Erkek"`/`"Kadın"`) dolu olduğu için yaş sınırına ve cinsiyete uymayan ilanlar gizlenir. `tecrube_yil: null`
  bırakıldı: deneyim şartlı ilanlar gizlenmez, istenen yıl kartta yazar. `tercih_il` ("Gaziantep") ilindeki ilanlar
  "evine yakın" etiketiyle öne alınır; başka ilde ikamet şartı olanlar gizlenmez, "taşınman gerekir" etiketi taşır
  (`ikamet_il` doldurulursa o ilin dışındaki ikamet şartlı ilanlar gizlenir). `saglik_dali` ("Hemşire Yardımcılığı")
  yapay zekâya verilir; değiştirilirse eski ilanların yeniden okunması için `P3_VERSION` bir artırılmalıdır.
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

Siteye `mrv`, `bebi` ve `mryusuf` kullanıcılarıyla girilir; her kullanıcı kendi raporuna (mrv → `index.html`,
bebi → `onlisans.html`, mryusuf → `ortaogretim.html`) yönlenir. İlan kartlarındaki **Başvurdum** düğmesi ya da **Başvurularım** sayfasındaki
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
   **Auto Confirm User** işaretli. Aynısını `bebi@kamu-takip.local` ve `mryusuf@kamu-takip.local` için yap. (Panel bu adresi kabul etmezse
   gerçek bir e-posta kullan ve `docs/ayarlar.js` içindeki `eposta` alanını ona göre değiştir.)
4. **Authentication → Sign In / Providers → Email**: "Allow new users to sign up" kapalı olsun (yabancılar hesap açamasın).
5. **Project Settings → API**: Project URL ve `anon` / publishable anahtarını `docs/ayarlar.js` içine yaz,
   commit'le. `service_role` / secret anahtarını asla yazma.

### Uygun değil, başvurulanlar ve arşiv

- **Uygun değil**e basınca önce "Neden uygun değil?" penceresi açılır (hazır nedenler + serbest yazı; neden boş
  geçilemez). Neden `notlar` alanına kaydedilir ve "Uygun değil" sekmesindeki kartın en üstünde, Başvurularım
  sayfasında da kartın üstünde büyük kırmızı şeritte yazar; şeritteki **Nedeni değiştir** ile düzenlenir.
- Kartlardaki **Uygun değil** düğmesi ilanı "Uygun değil" sekmesine, **Başvurdum** ise "Başvurduklarım" sekmesine
  taşır. Bu sekmeler "Tümü" görünümünde gizlidir; arama yapınca ya da sekmesi seçilince görünür. **Geri al** ilanı
  eski yerine döndürür. Bu işaretler `supabase/002_uygunsuz.sql` çalıştırılmış olmasını gerektirir.
- **Başvurdum** formu sonuç tarihini kendisi doldurur: ilan metninde sınav/sonuç tarihi yazıyorsa o (`sonucTarihi`
  analiz alanı, yalnız yeni okunan ilanlarda), yoksa ilanın son başvuru tarihi.
- `docs/arsiv.html` veritabanındaki bütün ilgili ilanları (süresi dolanlar ve kaynak sitelerden kalkanlar dahil)
  üç profil için aranabilir listeler. Günlük taramada yeniden yazılır; taramadan bağımsız üretmek için
  `python scraper.py --arsiv`.
- Başvuru başlangıç tarihi henüz gelmemiş ilanlar raporda **Başvurusu başlamayanlar** sekmesine taşınır ("Tümü"nde
  gizli) ve başlangıç günü gelince kendiliğinden ana listeye döner; arşivde "Henüz başlamayan" filtresi vardır.
- Kartlar kurumun bağlı olduğu bakanlığın rengini ve adını taşır (bağlı kuruluşlar anahtar sözcükle eşlenir, ör.
  Adli Tıp → Adalet, Gelir İdaresi → Hazine ve Maliye); belediyeler ve belediye şirketleri tek renktir. Eşleme listesi
  `docs/uygulama.js` içinde `KURUM_GRUPLARI`.
