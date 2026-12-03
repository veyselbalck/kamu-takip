"""
KAMU İLAN TAKİP SİSTEMİ v3 — Playwright + Groq
============================================================
AKIŞ
  1) Her kaynağın ilan listesi (sayfalama dahil) çekilir.
  2) Veritabanında metni/sonucu olmayan ilanların detayları okunur; bilinen
     ilanlar kayıtlı metin ve analizleriyle tekrar açılmadan işlenir.
  3) Kademeli analiz (Groq ücretsiz kotasını korumak için):
       a) ön eleme  : küçük/hızlı model -> BOLUM / TUM_LISANS / ILGISIZ
       b) ayrıntı   : büyük model -> tarihler, KPSS, ikamet, ek şartlar...
  4) docs/index.html   : kart kart rapor + "okunan tüm ilanlar" tablosu
     docs/debug.html   : her sitenin ekran görüntüsü, link örnekleri,
                         arka plan (XHR) istekleri  -> sorun tespiti için

DOĞRULAMA
  - "ham_kayit" sitenin gösterdiği ilan sayısıyla karşılaştırılır
    (ilan.gov.tr "Toplam N ilan" yazıyor). Eksikse durum ŞÜPHELİ olur.
  - "okunan tüm ilanlar" tablosunda her ilan için metin uzunluğu ve
    sonuç görünür; çok kısa metin = detay sayfası okunamamış demektir.

DAYANIKLILIK
  - Süre sınırı MAX_RUNTIME_MIN; yetişmeyenler ertesi gün devam eder.
  - Groq kotası biterse kalanlar "beklemede" kalır, ertesi gün işlenir.
  - Bir kaynak çökerse diğerleri devam eder.
  - İlanlar, profil analizleri ve kaynak çalışma özetleri SQLite'ta saklanır.
"""
import os
import re
import base64
import csv
import json
import sqlite3
import shutil
import time
import io
import zipfile
import hashlib
import html as htmllib
import datetime
from contextlib import closing
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlencode, urljoin, urlparse

# Windows'ta antivirüs/proxy HTTPS'i araya girip tarıyorsa Python'un kendi sertifika
# listesi güvenmez. truststore, Windows sertifika deposunu kullanmasını sağlar.
try:
    import truststore
    truststore.inject_into_ssl()
except Exception:
    pass

import requests
import urllib3
from playwright.sync_api import sync_playwright
from pypdf import PdfReader
import pypdfium2 as pdfium

import report_ui

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ---------------- AYARLAR ----------------
# Birden çok Groq anahtarı (farklı hesaplar) ve isteğe bağlı Gemini yedeği: kota dolunca sıradakine geçilir
def load_groq_keys(environ=None):
    """Load numbered Groq keys in order, while allowing gaps and duplicate values."""
    environ = os.environ if environ is None else environ
    numbered = []
    for name, value in environ.items():
        match = re.fullmatch(r"GROQ_API_KEY_(\d+)", name)
        if match and int(match.group(1)) >= 2 and value and value.strip():
            numbered.append((int(match.group(1)), value.strip()))
    values = [environ.get("GROQ_API_KEY", "").strip()]
    values.extend(value for _, value in sorted(numbered))
    return list(dict.fromkeys(value for value in values if value))


GROQ_KEYS = load_groq_keys()
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()
GEMINI_MODEL = (os.environ.get("GEMINI_MODEL") or "gemini-2.5-flash").strip()
GEMINI_DEAD = {"v": False}
GEMINI_MODEL_KONTROL = {"yapildi": False}
GROQ_API_KEY = GROQ_KEYS[0] if GROQ_KEYS else ("gemini" if GEMINI_API_KEY else None)   # "yapay zekâ erişimi var mı" bayrağı
GROQ_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]   # kaldırılmış llama modelleri çıkarıldı; yeni modeller otomatik eklenir
GROQ_OCR_MODEL = "qwen/qwen3.8-27b"
GROQ_MODEL = GROQ_MODELS[0]                 # ana model; kotası dolarsa sıradakine geçilir
GROQ_DEAD_MODELS = set()                    # bugün kotası bitmiş / kullanılamayan modeller
GROQ_JSON_HATA = {}                         # model -> bu çalıştırmadaki geçersiz-JSON sayısı
GROQ_MEVCUT = []                            # Groq model listesinden gelen kimlikler (tanı için)
GROQ_DEAD_NEDEN = {}                        # model -> neden (rapor başlığında gösterilir)
LOCAL_OCR_SETUP = None
LOCAL_OCR_SETUP_ERROR = None
TESSDATA_TUR_URL = (
    "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/"
    "9ddc24e750eec0994223a9edc3fcb434a2244f3b/tur.traineddata"
)
TESSDATA_TUR_SHA256 = "E0C3338DC17503DC7D335A507C9AE01B2B46CFD07561171E1E1AC55D85E8E438"
GROQ_ZAYIF = {"openai/gpt-oss-20b"}   # kartta "doğrula" uyarısı yalnız bunlar için
SBB_ADI = "SBB Kamu İlan"
SBB_ATLA = re.compile(r"iptal|düzeltme|subay|pilot|hâkim|hakim|savcı|tabip|kaymakam|öğretmen", re.I)
SBB_ANA = "https://kamuilan.sbb.gov.tr/"     # ilanDetay.aspx?kod=... bağlantıları oturuma özel; sonradan açılınca 404 veriyor
MEMURLAR_ADI = "Memurlar.net İlan"
ISKUR_MEMUR_ADI = "İŞKUR Kamu Memur Alım İlanları"
ISKUR_KURUMDISI_ADI = "İŞKUR Kurumdışı Kamu İşçi Alım İlanları"
ISKUR_HARITA_URLS = {
    ISKUR_MEMUR_ADI: "https://www.iskur.gov.tr/ilanlar/kamu-memur-alim-ilanlari/",
    ISKUR_KURUMDISI_ADI: "https://www.iskur.gov.tr/ilanlar/kurumdisi-kamu-isci-alim-ilanlari/",
}
# Groq'ta kaldırılmış model olursa listeden elenir; bu adaylar (varsa) 120b'den sonra zincire eklenir
GROQ_ADAY_MODELLER = ["meta-llama/llama-4-maverick-17b-128e-instruct", "meta-llama/llama-4-scout-17b-16e-instruct",
                      "moonshotai/kimi-k2-instruct"]
GROQ_MODEL_KONTROL = {"yapildi": False}
PROFILE_PATH = "data/profiles.json"

def load_profiles():
    with open(PROFILE_PATH, encoding="utf-8") as f:
        profiles = json.load(f)
    required = {
        "ben": ("name", "education", "kpss", "kpss_turu", "yas", "boy", "kilo", "tecrube_gun"),
        "sevgilim": ("name", "education", "kpss_onlisans", "kpss_turu", "ekpss"),
        "kardesim": ("name", "education", "kpss_turu", "belgeler"),
    }
    for profile_id, keys in required.items():
        profile = profiles.get(profile_id)
        if not isinstance(profile, dict) or any(key not in profile for key in keys):
            raise ValueError(f"{PROFILE_PATH} içinde '{profile_id}' profili eksik veya geçersiz.")
    return profiles


PROFILES = load_profiles()
PROFIL = PROFILES["ben"]
PROFIL2 = PROFILES["sevgilim"]
PROFIL3 = PROFILES["kardesim"]
DIAGNOSE = os.environ.get("DIAGNOSE", "1") == "1"

MAX_RUNTIME_MIN = 300
MAX_LINKS_PER_SOURCE = 400
GROQ_SLEEP_SEC = 2.5
STATE_VERSION = 2
STATE_PATH = "data/state.json"
DATABASE_PATH = "data/ilanlar.sqlite3"
LOG_PATH = "logs/log.csv"

TR_NOW = datetime.datetime.now(ZoneInfo("Europe/Istanbul"))
TODAY = TR_NOW.date().isoformat()
START = time.time()

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

ADAY_ANAHTAR = re.compile(
    r"bilgisayar|yazılım|bilişim|programcı|programlama|bilgi işlem|siber güvenlik|"
    r"herhangi bir.{0,30}lisans|tüm lisans|lisans mezunu|"
    r"(?:4|dört) yıllık lisans|lisans programlarının.{0,60}birinden mezun", re.I | re.S)
AKADEMIK_BASLIK = re.compile(
    r"öğretim\s+(?:üyesi|görevlisi|elemanı)|öğr\.?\s*(?:üyesi|görevlisi|gör\b)|"
    r"araştırma\s+görevlisi|okutman|profesör|doçent|akademik\s+personel", re.I)
PROMPT_VERSION = 2

# ---- Birinci profil: akademik kadrolar (araştırma görevlisi / uygulamalı birim öğretim görevlisi; ALES + yabancı dil).
# Akademik ilanlar genel analize girmez; bilgisayar/yazılım alanında arş. gör. / öğr. gör. kadrosu geçenler ayrı
# analiz edilir ve raporda ayrı bölümde gösterilir.
ARSGOR_VERSION = 1
ARSGOR_MAX_ANALIZ = 40      # bir çalıştırmada akademik kadro için en çok bu kadar yapay zekâ analizi
ARSGOR_UNVAN = re.compile(r"araştırma\s+görevlisi|\bar[şs]?\.?\s*gör\b|öğretim\s+görevlisi|\böğr\.?\s*gör\b", re.I)
ARSGOR_ALAN = re.compile(r"bilgisayar|yazılım|bilişim|yapay\s+zek", re.I)
METIN_SINIR, AKADEMIK_METIN_SINIR = 8000, 40000   # akademik ilanlar uzun tablolar; ilgili satır sonda olabilir


def metin_siniri(baslik):
    return AKADEMIK_METIN_SINIR if AKADEMIK_BASLIK.search(baslik or "") else METIN_SINIR


def akademik_aday(baslik, metin):
    """Akademik ilanda bilgisayar/yazılım alanında araştırma/öğretim görevlisi kadrosu geçiyor mu (ucuz ön süzgeç)."""
    t = f"{baslik} {metin}"
    return bool(ARSGOR_UNVAN.search(t) and ARSGOR_ALAN.search(t))

# ---- İkinci profil (önlisans mezunu, engelli kadro/EKPSS) — ayrı rapor sayfası: docs/onlisans.html ----
P2_VERSION = 2
P2_MAX_ANALIZ = 40          # bir çalıştırmada ikinci profil için en çok bu kadar Groq analizi
ADAY2_ANAHTAR = re.compile(
    r"engelli|ekpss|ön\s?lisans|meslek\s+yüksekokul|anestezi|sağlık\s+teknik|tıbbi\s+hizmetler|"
    r"tıbbi\s+(?:laboratuvar|görüntüleme)|ilk\s+ve\s+acil|ameliyathane", re.I)
ENGEL_BASLIK = re.compile(r"engelli|ekpss|ön\s?lisans|anestezi|sağlık\s+teknik|tekniker|teknisyen|"
                          r"büro|veri hazırlama|memur", re.I)

# ---- Üçüncü profil (ortaöğretim / sağlık meslek lisesi mezunu; MYK Seviye 4 mekaniker ve tamirci ustalık belgesi,
# rot-balans ve lastik uzmanı) — ayrı rapor sayfası: docs/ortaogretim.html ----
P3_VERSION = 1
P3_MAX_ANALIZ = 50          # bir çalıştırmada üçüncü profil için en çok bu kadar yapay zekâ analizi
P3_KATEGORILER = ("USTA_MEKANIK", "SAGLIK_LISE", "ORTAOGRETIM")
# "plastik" içindeki "lastik" eşleşmesin diye önünde harf olmamalı
P3_USTA = re.compile(
    r"(?<![a-zçğıöşü])lastik|rot\s*-?\s*balans|balans\s+ayar|mekani[kğ]|tamirci|tamir\s+usta|otomotiv|"
    r"motorlu\s+araç|araç\s+bakım|oto\s+(?:bakım|tamir|lastik|elektrik)|ağır\s+vasıta\s*(?:tamir|mekani|fren)|"
    r"iş\s+makin\w*\s+(?:tamir|bakım)|ustalık|kalfalık|mesleki\s+yeterlilik", re.I)
P3_UZMAN = re.compile(r"(?<![a-zçğıöşü])lastik|rot\s*-?\s*balans|balans|oto(?:motiv)?\s*(?:mekani|tamir|bakım)|"
                      r"araç\s+bakım|motorlu\s+araç|tamirci", re.I)
P3_SAGLIK = re.compile(
    r"sağlık\s+meslek\s+lise|sağlık\s+teknisyen|acil\s+tıp\s+teknisyen|hemşire\s+yardımcı|"
    r"sağlık\s+bakım\s+teknisyen|ebe\s+yardımcı|hasta\s+(?:bakım|kabul)|tıbbi\s+sekreter", re.I)
ADAY3_ANAHTAR = re.compile(
    P3_USTA.pattern + "|" + P3_SAGLIK.pattern + "|"
    r"ortaöğretim|lise\s+(?:ve\s+dengi|mezun)|meslek\s+lise|P\s*-?\s*94\b|sürekli\s+işçi|"
    r"kamu\s*/\s*(?:daimi|geçici)|ilk(?:okul|öğretim)\s+mezun", re.I)
ORTA_BASLIK = re.compile(P3_USTA.pattern + "|" + P3_SAGLIK.pattern + r"|işçi|ortaöğretim|lise\b|şoför|"
                         r"destek\s+personel", re.I)
SOSYAL = ("twitter.com", "facebook.com", "instagram.com", "linkedin.com",
          "youtube.com", "//x.com", "wa.me", "t.me")

for d in ("logs", "docs", "docs/debug", "data"):
    os.makedirs(d, exist_ok=True)

GROQ_DEAD = False            # günlük kota bittiyse True
CAPTURE = {"on": False, "name": ""}
XHR = {}                     # kaynak adı -> [istekler]
DEBUG = []                   # tanı sayfası kayıtları


def zaman_doldu():
    return (time.time() - START) / 60 > MAX_RUNTIME_MIN


def request_with_retry(method, url, retries=3, timeout=60, **kwargs):
    headers = kwargs.pop("headers", {})
    headers.setdefault("User-Agent", BROWSER_UA)
    last = None
    for i in range(1, retries + 1):
        try:
            return requests.request(method, url, timeout=timeout, verify=False,
                                    headers=headers, **kwargs)
        except requests.exceptions.RequestException as e:
            last = e
            print(f"Deneme {i}/{retries} başarısız ({url}): {e}")
            time.sleep(5)
    raise last


# ---------------- STATE ----------------
def connect_database():
    conn = sqlite3.connect(DATABASE_PATH, timeout=30)
    conn.execute(
        """CREATE TABLE IF NOT EXISTS ads (
            url TEXT PRIMARY KEY,
            source TEXT,
            title TEXT,
            institution TEXT,
            first_seen TEXT,
            last_seen TEXT,
            content TEXT,
            secondary_content TEXT,
            content_hash TEXT,
            detail_checked INTEGER NOT NULL DEFAULT 0,
            result TEXT,
            record_json TEXT NOT NULL
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ads_source ON ads(source)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ads_last_seen ON ads(last_seen)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS scrape_runs (
            run_id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            total_ads INTEGER NOT NULL,
            new_ads INTEGER NOT NULL,
            details_read INTEGER NOT NULL,
            details_reused INTEGER NOT NULL,
            detail_errors INTEGER NOT NULL,
            analysis_errors INTEGER NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS source_runs (
            run_id TEXT NOT NULL,
            source TEXT NOT NULL,
            raw_count INTEGER NOT NULL,
            listed_count INTEGER NOT NULL,
            details_read INTEGER NOT NULL,
            details_reused INTEGER NOT NULL,
            relevant_count INTEGER NOT NULL,
            status TEXT NOT NULL,
            note TEXT NOT NULL,
            PRIMARY KEY (run_id, source),
            FOREIGN KEY (run_id) REFERENCES scrape_runs(run_id)
        )"""
    )
    return conn


def load_state():
    state = {"version": STATE_VERSION, "first_run": TODAY, "ads": {}}
    state_error = None
    if os.path.isfile(STATE_PATH):
        try:
            with open(STATE_PATH, encoding="utf-8") as f:
                st = json.load(f)
            if st.get("version") == STATE_VERSION:
                state = st
            else:
                print("State şeması eski; SQLite kayıtlarından devam edilecek.")
        except (OSError, json.JSONDecodeError) as e:
            state_error = e
            print("State okunamadı; SQLite kayıtlarından kurtarılmaya çalışılıyor:", e)

    with closing(connect_database()) as conn:
        rows = conn.execute("SELECT url, record_json, content, secondary_content FROM ads").fetchall()
    if state_error and not rows:
        raise RuntimeError("State dosyası okunamadı ve kurtarılabilecek SQLite kaydı yok.") from state_error
    for url, record_json, content, secondary_content in rows:
        record = json.loads(record_json)
        if content is not None:
            record["metin"] = content
        if secondary_content is not None:
            record["p2metin"] = secondary_content
        current = state["ads"].get(url)
        if current:
            record.update(current)
            if content is not None and not current.get("metin"):
                record["metin"] = content
            if secondary_content is not None and not current.get("p2metin"):
                record["p2metin"] = secondary_content
        state["ads"][url] = record
    return state


def save_state(state):
    with closing(connect_database()) as conn, conn:
        conn.executemany(
            """INSERT INTO ads
               (url, source, title, institution, first_seen, last_seen, content, secondary_content,
                content_hash, detail_checked, result, record_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(url) DO UPDATE SET
                 source=excluded.source, title=excluded.title, institution=excluded.institution,
                 first_seen=excluded.first_seen, last_seen=excluded.last_seen, content=excluded.content,
                 secondary_content=excluded.secondary_content, content_hash=excluded.content_hash,
                 detail_checked=excluded.detail_checked, result=excluded.result, record_json=excluded.record_json""",
            (
                (
                    url,
                    ad.get("kaynak"),
                    ad.get("baslik"),
                    ad.get("kurum"),
                    ad.get("first_seen"),
                    ad.get("last_seen"),
                    ad.get("metin"),
                    ad.get("p2metin"),
                    ad.get("metin_hash"),
                    int(bool(ad.get("detail_checked"))),
                    ad.get("sonuc"),
                    json.dumps({k: v for k, v in ad.items() if k not in ("metin", "p2metin")},
                               ensure_ascii=False),
                )
                for url, ad in state["ads"].items()
            ),
        )

    state_without_text = dict(state)
    state_without_text["ads"] = {
        url: {key: value for key, value in ad.items() if key not in ("metin", "p2metin")}
        for url, ad in state["ads"].items()
    }
    temporary_path = STATE_PATH + ".tmp"
    with open(temporary_path, "w", encoding="utf-8") as f:
        json.dump(state_without_text, f, ensure_ascii=False, indent=1)
    os.replace(temporary_path, STATE_PATH)


def save_run_history(source_batches, log_rows, metrics):
    run_id = TR_NOW.isoformat()
    log_by_name = {row[1]: row for row in log_rows}
    with closing(connect_database()) as conn, conn:
        conn.execute(
            """INSERT INTO scrape_runs
               (run_id, started_at, total_ads, new_ads, details_read, details_reused, detail_errors, analysis_errors)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (run_id, TR_NOW.isoformat(), metrics["total_ads"], metrics["new_ads"],
             metrics["details_read"], metrics["details_reused"], metrics["detail_errors"],
             metrics["analysis_errors"]),
        )
        conn.executemany(
            """INSERT INTO source_runs
               (run_id, source, raw_count, listed_count, details_read, details_reused,
                relevant_count, status, note)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                (
                    run_id,
                    batch["name"],
                    batch["ham"],
                    len(batch["entries"]),
                    batch.get("details_read", 0),
                    batch.get("details_reused", 0),
                    log_by_name[batch["name"]][4],
                    log_by_name[batch["name"]][5],
                    batch["note"],
                )
                for batch in source_batches
            ),
        )


def kayitli_analiz_var(ad):
    if ad.get("analiz") or (ad.get("p2") or {}).get("analiz") or (ad.get("p3") or {}).get("analiz"):
        return True
    sonuc = str(ad.get("sonuc") or "")
    return bool(ad.get("bitti") and sonuc and not sonuc.startswith(
        ("METİN KISA — OKUNAMADI", "DETAY OKUNAMADI", "DETAY LİNKİ", "SBB:")
    ))


# ---------------- SAYFA YARDIMCILARI ----------------
def goto_safe(page, url, timeout=60000, settle=2.0):
    page.goto(url, timeout=timeout, wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=25000)
    except Exception:
        pass
    if settle:
        time.sleep(settle)


def links_matching(page, base, pattern=None, exclude=None, min_text=0):
    """Sayfadaki anchor'lardan (url,metin) toplar; pattern/exclude regex."""
    out, seen = [], set()
    for a in page.query_selector_all("a"):
        href = (a.get_attribute("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        full = urljoin(base, href)
        if full in seen or any(s in full for s in SOSYAL):
            continue
        if pattern and not re.search(pattern, full, re.I):
            continue
        if exclude and re.search(exclude, full, re.I):
            continue
        text = (a.inner_text() or "").strip().replace("\n", " | ")
        if len(text) < min_text:
            continue
        seen.add(full)
        out.append({"title": text[:220] or full, "link": full})
    return out


DETAY_HATA = {}      # url -> okunamama nedeni (bu çalıştırma)
DETAY_NOT = {}       # url -> "HTTP yedek yolu ile okundu" gibi bilgi notları


def hata_sinifla(e):
    """Playwright/requests hatasını insan okuyacağı kısa nedene çevirir."""
    t = str(e)
    for rx, neden in (
        (r"ERR_CONNECTION_TIMED_OUT|Timeout|timed out", "zaman aşımı (site yavaş ya da bu ağdan erişilemiyor)"),
        (r"ERR_NAME_NOT_RESOLVED|getaddrinfo|Name or service", "alan adı çözülemedi (ağ/DNS)"),
        (r"ERR_CONNECTION_RESET|ERR_CONNECTION_CLOSED|ERR_EMPTY_RESPONSE|Connection aborted", "bağlantı kesildi"),
        (r"ERR_CONNECTION_REFUSED", "bağlantı reddedildi"),
        (r"ERR_CERT|SSL|certificate", "sertifika hatası"),
        (r"\b403\b|Forbidden|Access Denied", "erişim engellendi (403)"),
        (r"\b429\b", "hız sınırı (429)"),
        (r"\b(?:404|410)\b|Not Found", "sayfa bulunamadı (404)"),
        (r"\b5\d\d\b", "sunucu hatası (5xx)"),
    ):
        if re.search(rx, t, re.I):
            return neden
    return t.strip().replace("\n", " ")[:90] or "bilinmeyen hata"


OKUMA_DENEME_SINIRI = 3      # art arda bu kadar başarısız denemeden sonra yeniden deneme seyrekleşir
OKUMA_BEKLEME_GUN = 7        # seyrek denemede iki deneme arası
GECICI_HATA = re.compile(r"zaman aşımı|alan adı|bağlantı|sertifika|hız sınırı|\(429\)|\(5xx\)|\(403\)", re.I)


def okuma_ertele(k, bugun=None):
    """Aynı ilanın ayrıntısı art arda okunamıyorsa (ör. OCR'ın çıkaramadığı taranmış PDF) her çalıştırmada
    OCR/API kotası ve süre harcamak yerine haftada bir denenir. Ağ kaynaklı geçici hatalar sayılmaz."""
    if int(k.get("okuma_deneme") or 0) < OKUMA_DENEME_SINIRI:
        return False
    try:
        son = datetime.date.fromisoformat(str(k.get("okuma_son")))
    except ValueError:
        return False
    return ((bugun or TR_NOW.date()) - son).days < OKUMA_BEKLEME_GUN


def okuma_basarisiz_say(k, hata):
    """Başarısız okumayı kaydeder; geçici ağ hatalarında sayaç artmaz."""
    if GECICI_HATA.search(str(hata or "")):
        return
    k["okuma_deneme"] = int(k.get("okuma_deneme") or 0) + 1
    k["okuma_son"] = TODAY


def html_metni(html):
    html = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", html)
    txt = htmllib.unescape(re.sub(r"<[^>]+>", " ", html))
    return re.sub(r"[ \t\r\f]+", " ", re.sub(r"\n\s*\n+", "\n", txt)).strip()


def http_metin(url):
    """Playwright başarısız olursa ikinci yol: düz HTTP + HTML temizleme."""
    r = request_with_retry("GET", url, retries=2, timeout=45)
    if r.status_code != 200:
        raise Exception(f"HTTP {r.status_code}")
    return html_metni(r.text)


def read_detail(page, url):
    """Detay sayfasının görünen metnini döndürür. 3 deneme (playwright) + HTTP yedek yolu; neden DETAY_HATA'da."""
    en_iyi, son_hata = "", None
    for deneme in range(1, 4):
        try:
            page.goto(url, timeout=60000, wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except Exception:
                pass
            page.wait_for_timeout(1500)
            txt = page.inner_text("body") or ""
            if len(txt) < 400:
                page.wait_for_timeout(4500)
                txt = page.inner_text("body") or ""
            if len(txt) < 400:                      # içerik iframe içinde olabilir
                for fr in page.frames[1:]:
                    try:
                        txt += "\n" + (fr.inner_text("body") or "")
                    except Exception:
                        pass
            if len(txt) > len(en_iyi):
                en_iyi = txt
            if len(txt) >= 150:
                return txt[:40000]
            son_hata = "sayfa içeriği boş/çok kısa geldi"
        except Exception as e:
            son_hata = hata_sinifla(e)
            print(f"Detay okunamadı ({url}) deneme {deneme}/3: {str(e)[:100]}")
        time.sleep(4 * deneme)
    try:                                            # ikinci yol: tarayıcısız HTTP
        t = http_metin(url)
        if len(t) >= 300:
            DETAY_NOT[url] = "playwright başarısız, düz HTTP ile okundu"
            return t[:40000]
    except Exception as e:
        son_hata = f"{son_hata}; HTTP yedek yolu da başarısız ({hata_sinifla(e)})"
    if en_iyi:
        return en_iyi[:40000]
    DETAY_HATA[url] = son_hata or "bilinmeyen neden"
    return ""


# ---------------- KAYNAK ÇEKİCİLER ----------------
# (entries, ham_kayit, not) döndürür. entry: {title, link, kurum?, content?}

def fetch_ilan_gov_tr(page):
    base = "https://www.ilan.gov.tr/ilan/tum-ilanlar/personel-alimi?ats=5"
    pat, exc = r"/ilan/\d+", r"/ilan/tum-ilanlar"
    goto_safe(page, base, settle=3)
    m = re.search(r"Toplam\s+(\d+)\s+ilan", page.inner_text("body") or "", re.I)
    toplam = int(m.group(1)) if m else None
    tum = {}
    for e in links_matching(page, base, pat, exc):
        tum[e["link"]] = e

    param_used = None
    for param in ("currentPage", "page", "pageNumber", "pageIndex", "p"):
        goto_safe(page, f"{base}&{param}=2", settle=2)
        yeni = [e for e in links_matching(page, base, pat, exc) if e["link"] not in tum]
        if yeni:
            param_used = param
            for e in yeni:
                tum[e["link"]] = e
            break
    if param_used:
        for n in range(3, 60):
            if toplam and len(tum) >= toplam:
                break
            goto_safe(page, f"{base}&{param_used}={n}", settle=1.5)
            yeni = [e for e in links_matching(page, base, pat, exc) if e["link"] not in tum]
            if not yeni:
                break
            for e in yeni:
                tum[e["link"]] = e
    else:
        # Yedek: "sonraki" düğmesiyle sayfalama
        goto_safe(page, base, settle=2)
        for _ in range(60):
            btn = page.locator("a,button", has_text=re.compile(r"^\s*(›|»|>|Sonraki|İleri|Next)\s*$", re.I))
            if btn.count() == 0:
                break
            try:
                btn.first.click(timeout=4000)
                page.wait_for_timeout(2000)
            except Exception:
                break
            yeni = [e for e in links_matching(page, base, pat, exc) if e["link"] not in tum]
            if not yeni:
                break
            for e in yeni:
                tum[e["link"]] = e

    entries = list(tum.values())
    note = f"sitede toplam: {toplam}, okunan: {len(entries)}, sayfalama: {param_used or 'düğme/yok'}"
    if toplam and len(entries) < toplam:
        note += " (EKSİK!)"
    return entries[:MAX_LINKS_PER_SOURCE * 2], len(entries), note


RG_PERSONEL = re.compile(r"alım|alin|alınacak|personel|kadro|sözleşmeli|işçi|memur|KPSS|öğretim", re.I)


RG_OCR = []


def _rg_pdf_metni(url):
    r = request_with_retry("GET", url, retries=2, timeout=60)
    if r.status_code != 200 or not r.content.startswith(b"%PDF"):
        return None
    reader = PdfReader(io.BytesIO(r.content))
    txt = "\n".join((pg.extract_text() or "") for pg in reader.pages)
    if len(txt.strip()) < 100:                      # taranmış görüntü PDF: Gemini ile OCR
        ocr = gemini_ocr_pdf(r.content)
        if ocr and len(ocr.strip()) >= 100:
            RG_OCR.append(url)
            return ocr
    return txt


RG_OKUNAMAYAN = []


def fetch_resmi_gazete(page, known_ads=None):
    known_ads = known_ads or {}
    RG_OKUNAMAYAN.clear()
    RG_OCR.clear()
    d = TR_NOW.date()
    ymd = d.strftime("%Y%m%d")
    klasor = f"https://www.resmigazete.gov.tr/ilanlar/eskiilanlar/{d.year}/{d.month:02d}/"
    index = f"{klasor}{ymd}-4.htm"
    response = page.goto(index, timeout=60000, wait_until="domcontentloaded")
    if response and response.status != 200:
        return [], 0, f"bugünkü ilan sayfası yok (HTTP {response.status}) (normal olabilir)"
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass

    # 1) Dizin sayfasındaki PDF linkleri
    pdfs = {e["link"] for e in links_matching(page, index, rf"{ymd}-4-\d+\.pdf$")}
    kaynak = "dizin linkleri"

    # 2) Link bulunamazsa numarayı sırayla dene (art arda 3 boş = son)
    if not pdfs:
        kaynak = "numara denemesi"
        bos = 0
        for n in range(1, 500):
            u = f"{klasor}{ymd}-4-{n}.pdf"
            try:
                if request_with_retry("GET", u, retries=1, timeout=30).status_code == 200:
                    pdfs.add(u); bos = 0
                else:
                    bos += 1
            except Exception:
                bos += 1
            if bos >= 3:
                break

    entries, okunan, cached_count = [], 0, 0
    for u in sorted(pdfs, key=lambda x: int(re.search(r"-4-(\d+)\.pdf", x).group(1))):
        cached = known_ads.get(u)
        if cached and (cached.get("metin") or cached.get("p2metin") or kayitli_analiz_var(cached)):
            entries.append({
                "title": cached.get("baslik") or u.rsplit("/", 1)[-1],
                "link": u,
                "kurum": cached.get("kurum", ""),
                "detail_level": cached.get("detail_level", "Resmî Gazete ilan PDF'si (tam metin)"),
            })
            okunan += 1
            cached_count += 1
            continue
        txt = None
        for deneme in range(3):
            try:
                txt = _rg_pdf_metni(u)
                if txt and len(txt.strip()) >= 100:
                    break
            except Exception as e:
                print("Resmî Gazete PDF okunamadı:", u, str(e)[:100])
            time.sleep(2)
        if not txt or len(txt.strip()) < 100:      # taranmış/boş PDF: okunamadı say, elle kontrol listesine yaz
            RG_OKUNAMAYAN.append(u)
            continue
        okunan += 1
        if not RG_PERSONEL.search(txt[:3000]):
            continue
        satirlar = [s.strip() for s in txt.split("\n") if s.strip()]
        baslik = " ".join(satirlar[:2])[:150]
        entries.append({"title": baslik, "link": u, "content": txt[:14000], "kurum": baslik,
                        "detail_level": "Resmî Gazete ilan PDF'si (tam metin)"})
    note = (f"sitede toplam: {len(pdfs)}, okunan: {okunan}, personel ilanı: {len(entries)}, "
            f"PDF bulma: {kaynak}")
    if RG_OCR:
        note += f" — taranmış PDF Gemini ile okundu: {len(RG_OCR)}"
    if RG_OKUNAMAYAN:
        note += f" — okunamayan PDF: {len(RG_OKUNAMAYAN)} (taranmış görüntü olabilir; elle kontrol listesinde)"
    if cached_count:
        note += f" — veritabanından tekrar kullanılan: {cached_count}"
    return entries, len(pdfs), note


def fetch_kariyer_kapisi(page):
    url = "https://kariyerkapisi.gov.tr/isealim"
    goto_safe(page, url, settle=3)
    try:
        page.get_by_role("button", name=re.compile(r"^(ara|listele|getir)$", re.I)).first.click(timeout=3000)
        page.wait_for_timeout(3000)
    except Exception:
        pass
    detay = links_matching(page, url, r"IlanDetay")
    if detay:
        body = page.inner_text("body") or ""
        sayilar = re.findall(r"\((\d+)\s*İLAN\)", body)
        harici = sum(1 for a in page.query_selector_all("a") if (a.inner_text() or "").strip() == "İlana Git")
        if sayilar:
            toplam = sum(int(x) for x in sayilar) - harici
            note = (f"IlanDetay linkleri doğrudan bulundu; sitede toplam: {toplam}, okunan: {len(detay)}, "
                    f"harici siteye giden (İlana Git): {harici}")
        else:
            note = "IlanDetay linkleri doğrudan bulundu"
        return detay, len(detay), note
    kurum_satirlari = []
    for tr in page.query_selector_all("table tr"):
        a = tr.query_selector("a")
        href = (a.get_attribute("href") or "") if a else ""
        if href and not href.startswith(("#", "javascript:")):
            kurum_satirlari.append(urljoin(url, href))
    if kurum_satirlari:
        toplanan = {}
        for u in kurum_satirlari[:150]:
            try:
                goto_safe(page, u, settle=1.5)
                for e in links_matching(page, u, r"IlanDetay"):
                    toplanan[e["link"]] = e
            except Exception as ex:
                print("Kariyer Kapısı kurum sayfası hatası:", str(ex)[:100])
        return list(toplanan.values()), len(toplanan), f"{len(kurum_satirlari)} kurum satırı gezildi"
    goto_safe(page, url, settle=1)
    body = (page.inner_text("body") or "").lower()
    if "aktif bir ilan bulunmamaktadır" in body:
        return [], 0, "site 'aktif ilan yok' diyor (normal) — tanı sayfasındaki ekran görüntüsünü kontrol et"
    if "aktif ilanlar" in body and "kurum/birim" in body:
        return [], 0, "aktif ilan tablosu boş (normal olabilir); sayfada yalnızca tablo başlıkları var"
    return [], 0, "ilan/tablo bulunamadı — tanı sayfasına bak"


CSB_ADI = "ÇŞB Yerel Yönetimler"
EK_UZANTI = re.compile(r"\.(pdf|docx?|odt)(\?|#|$)", re.I)
EK_GUCLU_METIN = re.compile(r"ilan\s*metni|ilanı\s*indir|ilan\s*(?:dosya|pdf)|duyuru\s*(?:metni|dosya)", re.I)
ENGEL_METNI = re.compile(r"geographic restriction|access denied|access restricted", re.I)
EK_MAX = 4
SBB_DEBUG_SAYAC = {"n": 0}
OLE_IMZA = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"      # eski .doc biçimi


def ek_metni(veri, tur, url):
    """Baytlara bakarak PDF / Word / görsel ayırt edip metne çevirir -> (metin | None, cins)."""
    pdf_imza = veri[:1024].find(b"%PDF")
    if pdf_imza >= 0:
        veri = veri[pdf_imza:]
        try:
            t = "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(veri)).pages)
        except Exception:
            t = ""
        if len(t.strip()) >= 100:
            return t, "pdf"
        yerel_metin, yerel_neden = yerel_ocr_pdf(veri)
        if yerel_metin:
            if len(yerel_metin.strip()) >= 100:
                return yerel_metin, "pdf-ocr-yerel"
            yerel_neden = f"metin kısa ({len(yerel_metin.strip())} karakter)"
        t2 = gemini_ocr_dosya(veri, "application/pdf")
        if t2 and len(t2.strip()) >= 100:
            return t2, "pdf-ocr-gemini"
        t3, neden = groq_ocr_pdf(veri)
        if t3 and len(t3.strip()) >= 100:
            return t3, "pdf-ocr-groq"
        return None, f"pdf-ocr-okunamadı (yerel: {yerel_neden}; bulut: {neden})"
    if veri[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(veri)) as z:
                xml = z.read("word/document.xml").decode("utf-8", "ignore")
            t = re.sub(r"<[^>]+>", "", re.sub(r"</w:p>", "\n", xml))
            return (t, "docx") if len(t.strip()) >= 50 else (None, "docx-boş")
        except Exception:
            return None, "zip"
    if veri[:8] == OLE_IMZA:                       # eski .doc: metin parçalarını çıkar
        adaylar = [veri.decode("cp1254", "ignore"), veri.decode("utf-16le", "ignore")]
        kalip = r"[0-9A-Za-zÇĞİÖŞÜçğıöşü.,;:()%/\-–'’“” \t]{30,}"
        t = max(("\n".join(re.findall(kalip, a)) for a in adaylar), key=len)
        return (t, "doc") if len(t.strip()) >= 150 else (None, "doc-okunamadı")
    mime = tur.split(";")[0].strip() if (tur or "").startswith("image/") else ""
    if not mime:
        m = re.search(r"\.(png|jpe?g|gif|webp|bmp)(\?|$)", url or "", re.I)
        mime = {"png": "image/png", "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp"}.get(
            (m.group(1).lower() if m else ""), "image/jpeg") if (m or veri[:3] == b"\xff\xd8\xff" or veri[:4] == b"\x89PNG") else ""
    if mime:
        t = gemini_ocr_dosya(veri, mime)
        return (t, "görsel-ocr") if t and len(t.strip()) >= 80 else (None, "görsel-ocr-yok")
    return None, "bilinmeyen"


def yerel_ocr_hazirla():
    """Tesseract ve Türkçe dil modelini bulur; model yoksa kullanıcı önbelleğine indirir."""
    global LOCAL_OCR_SETUP, LOCAL_OCR_SETUP_ERROR
    if LOCAL_OCR_SETUP:
        return LOCAL_OCR_SETUP, ""
    if LOCAL_OCR_SETUP_ERROR:
        return None, LOCAL_OCR_SETUP_ERROR

    executable = os.environ.get("TESSERACT_CMD") or shutil.which("tesseract")
    if not executable and os.name == "nt":
        default_executable = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")
        if default_executable.is_file():
            executable = str(default_executable)
    if not executable:
        LOCAL_OCR_SETUP_ERROR = "Tesseract kurulu değil"
        return None, LOCAL_OCR_SETUP_ERROR

    try:
        from pytesseract import pytesseract

        pytesseract.tesseract_cmd = executable
        installed_data = Path(executable).resolve().parent / "tessdata"
        if (installed_data / "tur.traineddata").is_file():
            data_dir = installed_data
        else:
            cache_root = Path(os.environ.get("LOCALAPPDATA") or Path.home())
            data_dir = cache_root / "kamu-takip" / "tessdata"
            data_dir.mkdir(parents=True, exist_ok=True)
            model_path = data_dir / "tur.traineddata"
            model_hash = (
                hashlib.sha256(model_path.read_bytes()).hexdigest().upper()
                if model_path.is_file() else ""
            )
            if model_hash != TESSDATA_TUR_SHA256:
                response = requests.get(TESSDATA_TUR_URL, timeout=90)
                response.raise_for_status()
                downloaded_hash = hashlib.sha256(response.content).hexdigest().upper()
                if downloaded_hash != TESSDATA_TUR_SHA256:
                    raise ValueError("indirilen Türkçe OCR modeli geçersiz veya eksik")
                temporary_path = model_path.with_suffix(".traineddata.tmp")
                temporary_path.write_bytes(response.content)
                os.replace(temporary_path, model_path)
        os.environ["TESSDATA_PREFIX"] = str(data_dir)
        LOCAL_OCR_SETUP = (pytesseract, data_dir)
        return LOCAL_OCR_SETUP, ""
    except (OSError, requests.exceptions.RequestException, ValueError) as e:
        LOCAL_OCR_SETUP_ERROR = f"Türkçe OCR modeli hazırlanamadı ({hata_sinifla(e)})"
        print("Yerel OCR hazırlanamadı:", LOCAL_OCR_SETUP_ERROR)
        return None, LOCAL_OCR_SETUP_ERROR
    except ImportError as e:
        LOCAL_OCR_SETUP_ERROR = f"pytesseract kurulu değil ({hata_sinifla(e)})"
        print("Yerel OCR hazırlanamadı:", LOCAL_OCR_SETUP_ERROR)
        return None, LOCAL_OCR_SETUP_ERROR


def yerel_ocr_pdf(veri):
    """Görüntü PDF'sini Türkçe Tesseract ile CPU'da okur; yapay zekâ kotası kullanmaz."""
    setup, error = yerel_ocr_hazirla()
    if not setup:
        return None, error
    pytesseract, data_dir = setup
    try:
        document = pdfium.PdfDocument(veri)
    except Exception as e:
        return None, f"PDF açılamadı ({hata_sinifla(e)})"

    parts = []
    try:
        for index in range(len(document)):
            page = document[index]
            try:
                bitmap = page.render(scale=2.4)
                try:
                    image = bitmap.to_pil()
                    try:
                        page_text = pytesseract.image_to_string(
                            image,
                            lang="tur",
                            timeout=90,
                        ).strip()
                        if page_text:
                            parts.append(page_text)
                    finally:
                        image.close()
                finally:
                    bitmap.close()
            finally:
                page.close()
    except Exception as e:
        return None, f"sayfa OCR hatası ({hata_sinifla(e)})"
    finally:
        document.close()
    text = "\n\n".join(parts).strip()
    return (text, "") if text else (None, "metin tanınamadı")


def ek_linkleri(page, taban):
    """Sayfadaki PDF/Word linkleri ile gömülü (iframe/embed/object) kaynaklar."""
    out, seen = [], set()

    def ekle(h):
        if not h or h.startswith(("javascript:", "#", "mailto:", "tel:", "data:")):
            return
        tam = urljoin(taban, h)
        if tam not in seen and not any(x in tam for x in SOSYAL):
            seen.add(tam)
            out.append(tam)

    for a in page.query_selector_all("a[href]"):
        h = a.get_attribute("href") or ""
        if EK_UZANTI.search(h) or EK_GUCLU_METIN.search(a.inner_text() or ""):
            ekle(h)
    for sel, attr in (("iframe", "src"), ("embed", "src"), ("object", "data")):
        for el in page.query_selector_all(sel):
            ekle(el.get_attribute(attr))
    return out


def ek_ekleri_oku(page):
    """Açık sayfadaki ek dosyaları indirip metne çevirir -> (metin, kaynaklar, nedenler). Oturum çerezleri kullanılır."""
    parcalar, kaynaklar, nedenler = [], [], []
    for u in ek_linkleri(page, page.url)[:EK_MAX]:
        try:
            r = page.context.request.get(u, timeout=60000, headers={"Referer": page.url})
            if not r.ok:
                nedenler.append(f"ek indirilemedi (HTTP {r.status})")
                continue
            t, cins = ek_metni(r.body(), r.headers.get("content-type", ""), u)
            if t:
                parcalar.append(f"[EK DOSYA: {u.rsplit('/', 1)[-1][:80]}]\n{t}")
                kaynaklar.append(cins)
            else:
                nedenler.append(f"ek okunamadı ({cins})")
        except Exception as e:
            nedenler.append(f"ek hatası: {hata_sinifla(e)}")
    return "\n\n".join(parcalar), kaynaklar, nedenler


def sayfa_ayni(page, url):
    try:
        a, b = urlparse(page.url), urlparse(url)
        return (a.hostname, a.path, a.query) == (b.hostname, b.path, b.query)
    except Exception:
        return False


def gorsel_ilan_oku(dp):
    """Sayfa metni yetersizse: büyük görselleri, o da olmazsa ekran görüntüsünü OCR'a verir -> (metin, kaynaklar, nedenler)."""
    parcalar, kaynaklar, nedenler = [], [], []
    adaylar = []
    for img in dp.query_selector_all("img"):
        try:
            w = img.evaluate("e => e.naturalWidth")
            src = img.get_attribute("src") or ""
        except Exception:
            continue
        if w and w >= 500 and src and not re.search(r"logo|banner|header|icon|sprite", src, re.I):
            adaylar.append(src)
    for src in adaylar[:3]:
        try:
            if src.startswith("data:image"):
                veri, tur = base64.b64decode(src.split(",", 1)[1]), "image/png"
            else:
                r = dp.context.request.get(urljoin(dp.url, src), timeout=60000, headers={"Referer": dp.url})
                if not r.ok:
                    nedenler.append(f"görsel indirilemedi (HTTP {r.status})")
                    continue
                veri, tur = r.body(), r.headers.get("content-type", "")
            t, cins = ek_metni(veri, tur, src)
            if t:
                parcalar.append(f"[GÖRSEL İLAN]\n{t}")
                kaynaklar.append(cins)
        except Exception as e:
            nedenler.append(f"görsel hatası: {hata_sinifla(e)}")
    if not parcalar:
        try:
            t = gemini_ocr_dosya(dp.screenshot(full_page=True, type="png"), "image/png")
            if t and len(t.strip()) >= 150:
                parcalar.append(f"[EKRAN GÖRÜNTÜSÜ OCR]\n{t}")
                kaynaklar.append("ekran-görüntüsü-ocr")
        except Exception as e:
            nedenler.append(f"ekran görüntüsü hatası: {hata_sinifla(e)}")
    if not parcalar and (not GEMINI_API_KEY or GEMINI_DEAD["v"]):
        nedenler.append("görsel/ekran OCR için Gemini kullanılamıyor (anahtar yok ya da kapalı)")
    return "\n\n".join(parcalar), kaynaklar, nedenler


def sayfa_ve_ekleri_oku(dp):
    """Açık sayfa: metin + iframe + ek dosyalar + (gerekirse) görsel OCR -> (metin, kaynaklar, nedenler)."""
    try:
        dp.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    dp.wait_for_timeout(1200)
    txt = (dp.inner_text("body") or "").strip()
    kaynaklar, nedenler = [], []
    for fr in dp.frames[1:]:
        try:
            ft = (fr.inner_text("body") or "").strip()
            if len(ft) > 50:
                txt += "\n" + ft
                kaynaklar.append("iframe")
        except Exception:
            pass
    ek, k1, n1 = ek_ekleri_oku(dp)
    kaynaklar += k1
    nedenler += n1
    metin = (txt + ("\n\n" + ek if ek else "")).strip()
    if len(metin) < 400:
        g, k2, n2 = gorsel_ilan_oku(dp)
        if g:
            metin = (metin + "\n\n" + g).strip()
        kaynaklar += k2
        nedenler += n2
    return metin, kaynaklar, nedenler


def sbb_kalici_anahtar(baslik):
    """SBB'nin ?kod= bağlantıları oturuma özel; kayıt için başlıktan türetilen kalıcı anahtar kullanılır."""
    t = re.sub(r"\s+", " ", baslik or "").strip().lower()
    return f"{SBB_ANA}#sbb-{hashlib.md5(t.encode('utf-8')).hexdigest()[:12]}"


def sbb_detay_oku(ctx, url, sira):
    """Bir SBB ilanını liste oturumu açıkken yeni sekmede okur -> (metin | None, seviye, neden)."""
    # Bağlantı çoğu zaman sayfa değil, ilan DOSYASI olarak iner (tarayıcıda net::ERR_ABORTED verir).
    # Bu yüzden önce oturum çerezleriyle doğrudan indirilir; dosya değilse sayfa olarak açılır.
    try:
        r = ctx.request.get(url, timeout=60000, headers={"Referer": SBB_ANA})
        if r.status < 400:
            veri, tur = r.body(), (r.headers.get("content-type") or "").lower()
            ek = (r.headers.get("content-disposition") or "").lower()
            if (veri[:4] == b"%PDF" or veri[:2] == b"PK" or veri[:8] == OLE_IMZA or tur.startswith("image/")
                    or "attachment" in ek or "octet-stream" in tur):
                t, cins = ek_metni(veri, tur, url)
                if DIAGNOSE and SBB_DEBUG_SAYAC["n"] < 4:         # tanı sayfasında ilk örnekler görünsün
                    SBB_DEBUG_SAYAC["n"] += 1
                    DEBUG.append({"name": f"SBB detay örneği {SBB_DEBUG_SAYAC['n']} (dosya olarak indi)", "url": url,
                                  "title": "-", "note": f"içerik türü: {tur or '?'}; boyut: {len(veri)} bayt; "
                                                         f"biçim: {cins}; okunan karakter: {len(t or '')}",
                                  "body": (t or "")[:1500], "links": ""})
                if t and len(t.strip()) >= 150:
                    return t[:40000], f"SBB ilan dosyası ({cins}) (tam metin)", ""
                return None, "dosya okunamadı", f"{cins}; {tur or 'tür yok'}; {len(veri)} bayt"
            if ENGEL_METNI.search((r.text() or "")[:600]):
                return None, "engel", "site bu çalıştırma ortamını coğrafi olarak engelledi"
    except Exception:
        pass                                   # istek başarısızsa sayfa yolu denenir
    dp = ctx.new_page()
    try:
        durum = None
        try:
            resp = dp.goto(url, timeout=45000, wait_until="domcontentloaded", referer=SBB_ANA)
            durum = resp.status if resp else None
        except Exception as e:
            return None, "açılamadı", hata_sinifla(e)
        if durum and durum >= 400:
            return None, "açılamadı", f"HTTP {durum}" + (" (oturum bağlantısı geçersiz)" if durum == 404 else "")
        metin, kaynaklar, nedenler = sayfa_ve_ekleri_oku(dp)
        if ENGEL_METNI.search(metin[:600]):
            return None, "engel", "site bu çalıştırma ortamını coğrafi olarak engelledi"
        if SBB_DEBUG_SAYAC["n"] < 4 and DIAGNOSE:         # ilk örneklerin ekran görüntüsü tanı sayfasına
            SBB_DEBUG_SAYAC["n"] += 1
            n = SBB_DEBUG_SAYAC["n"]
            rec = {"name": f"SBB detay örneği {n}", "url": dp.url, "title": dp.title(),
                   "note": f"okunan karakter: {len(metin)}; kaynaklar: {kaynaklar or 'yalnız sayfa metni'}; "
                           f"notlar: {'; '.join(nedenler) or '-'}",
                   "body": (metin or "")[:1500],
                   "links": "\n".join(ek_linkleri(dp, dp.url)[:20])}
            try:
                dp.screenshot(path=f"docs/debug/sbb_detay_{n}.jpg", type="jpeg", quality=50, full_page=True)
                rec["img"] = f"debug/sbb_detay_{n}.jpg"
            except Exception:
                pass
            DEBUG.append(rec)
        if len(metin) < 300:
            return None, "içerik yok", "; ".join(nedenler) or "sayfada ilan metni bulunamadı (yalnız iskelet içerik)"
        seviye = "SBB detay sayfası" + (" + " + ", ".join(sorted(set(kaynaklar))) if kaynaklar else "") + " (tam metin)"
        return metin[:40000], seviye, "; ".join(nedenler)
    finally:
        try:
            dp.close()
        except Exception:
            pass


def fetch_sbb_kamu_ilan(page, known_ads=None):
    known_ads = known_ads or {}
    url = "https://kamuilan.sbb.gov.tr/"
    goto_safe(page, url, settle=4)
    body = (page.inner_text("body") or "").lower()
    if "geographic restriction" in body or "access denied" in body or "access restricted" in body:
        raise Exception("SBB sitesi bu çalıştırma ortamını coğrafi erişim kuralıyla engelledi")
    host = urlparse(url).hostname
    entries = [e for e in links_matching(page, url, min_text=8)
               if urlparse(e["link"]).hostname == host]
    # Manşet/kaydırıcıdaki tekrarları ele: aynı metinli bağlantı aynı ilandır
    tekil, gorulen = [], set()
    for e in entries:
        t = re.sub(r"\s+", " ", e["title"]).strip().lower()
        if t in gorulen:
            continue
        gorulen.add(t)
        tekil.append(e)
    m = re.search(r"TÜM İLANLAR\s*(\d+)\s*ilan", page.inner_text("body") or "", re.I)
    if m:
        note = (f"sitede toplam: {m.group(1)}, okunan: {len(tekil)} "
                f"(ham bağlantı: {len(entries)}, tekrarlar elendi)")
    else:
        note = "aynı alan adındaki sayfa linkleri (yapı doğrulanmadı)"
    # Her ilan, liste oturumu açıkken okunur: bağlantı çoğu zaman sayfa değil ilan DOSYASI (PDF/Word/görsel) olarak iner.
    # Kayıt anahtarı başlıktan türetilir (aynı ilan her gün aynı kayıt); gerçek bağlantı kartta kullanılır.
    SBB_DEBUG_SAYAC["n"] = 0
    baslangic, ok, cached_count, atlanan, hatalar, engel = time.time(), 0, 0, 0, {}, False
    for e in tekil[:MAX_LINKS_PER_SOURCE]:
        gercek = e["link"]
        e["link"] = sbb_kalici_anahtar(e["title"])
        e["url_gercek"] = gercek
        kurum, ilan = _sbb_parcala(e["title"])
        if SBB_ATLA.search(ilan or ""):
            e["hata"] = "ilgisiz başlık (iptal/düzeltme/subay vb.), okunmadı"
            atlanan += 1
            continue
        cached = known_ads.get(e["link"])
        if cached and (cached.get("metin") or cached.get("p2metin") or cached.get("metin_hash")):
            e["detail_level"] = cached.get("detail_level", "SBB detay sayfası (tam metin)")
            cached_count += 1
            continue
        if engel:
            e["hata"] = "SBB coğrafi engeli"
            continue
        if time.time() - baslangic > 2400:               # SBB'ye en çok 40 dk
            e["hata"] = "süre doldu (yarın yeniden denenecek)"
            hatalar["süre doldu"] = hatalar.get("süre doldu", 0) + 1
            continue
        metin, seviye, neden = None, "", ""
        for deneme in (1, 2):
            try:
                metin, seviye, neden = sbb_detay_oku(page.context, gercek, ok)
            except Exception as ex:
                metin, seviye, neden = None, "hata", hata_sinifla(ex)
            if metin or seviye == "engel":
                break
            time.sleep(2)
        if metin:
            e["content"], e["detail_level"] = metin, seviye
            ok += 1
        else:
            e["detail_level"], e["hata"] = f"Okunamadı: {seviye}", neden or seviye
            hatalar[(neden or seviye)[:50]] = hatalar.get((neden or seviye)[:50], 0) + 1
            if seviye == "engel":
                engel = True
        time.sleep(0.6)
    note += f" — detay metni okunan: {ok}/{len(tekil[:MAX_LINKS_PER_SOURCE]) - atlanan}"
    if cached_count:
        note += f" — veritabanından tekrar kullanılan: {cached_count}"
    if atlanan:
        note += f" (+{atlanan} ilgisiz başlık atlandı)"
    if hatalar:
        note += " — okunamayanlar: " + "; ".join(f"{n} ×{v}" for n, v in sorted(hatalar.items(), key=lambda x: -x[1])[:3])
    return tekil[:MAX_LINKS_PER_SOURCE], len(tekil), note


MEMURLAR_MENU = re.compile(
    r"^(?:4/B İlanları|Akademik İlanlar.*|Askeri İlanlar|Daimi İşçi İlanları|Engelli İlanları|Eski Hükümlü|"
    r"Geçici İşçi İlanları|Genel İlanlar|Kalkınma Ajansı|KPSS-[AB] İlanları|Mahalli İlanlar|Öğrenci Alım İlanları|"
    r"Özel Okul İlanları|SYDV İlanları|Terörle Mücadelede.*|Yatay Geçiş İlanları|YÖK Duyuruları|Yurt Dışı.*|"
    r"Yüksek Lisans ve Doktora|Kategoriler|Yeni İlanlar|Çok okunanlar|Çok yorumlananlar)$", re.I)


def read_memurlar(page, url):
    """Memurlar.net ilan sayfası: menü/kenar çubuğu kategori adları süzgeçleri yanıltmasın diye yalnız ilan gövdesi alınır."""
    txt = read_detail(page, url)
    for sel in ("article", "[itemprop='articleBody']", ".ilan-detay", ".haber-detay", "#icerik", "main"):
        try:
            el = page.query_selector(sel)
            if el:
                t = el.inner_text() or ""
                if len(t) > 400:
                    return "\n".join(l for l in t.split("\n") if not MEMURLAR_MENU.match(l.strip()))
        except Exception:
            pass
    return "\n".join(l for l in (txt or "").split("\n") if not MEMURLAR_MENU.match(l.strip()))


MEMURLAR_KATEGORILER = ["", "kategori/engelli-ilanlari", "kategori/kpss-b-ilanlari", "kategori/kpss-a-ilanlari",
                        "kategori/mahalli-ilanlari", "kategori/genel-ilanlar", "kategori/lakinma-ajansi",
                        "kategori/daimi-isci-ilanlari"]


def fetch_memurlar(page):
    """ilan.memurlar.net: ilanların TAM metnini veren derleme site; engelli/KPSS-B/mahalli kategorileri ayrı listelenir."""
    base = "https://ilan.memurlar.net/"
    toplanan, gezilen, hatali = {}, 0, 0
    for yol in MEMURLAR_KATEGORILER:
        url = base + (yol + "/?Expire=false" if yol else "")
        try:
            goto_safe(page, url, settle=1)
        except Exception as e:
            hatali += 1
            print("memurlar kategori hatası:", yol, str(e)[:80])
            continue
        gezilen += 1
        for _ in range(3):                      # rel=next varsa en çok 3 sayfa
            for e in links_matching(page, url, pattern=r"/ilan/\d+/", min_text=12):
                toplanan.setdefault(e["link"], dict(e, detail_level="İlan detay sayfası"))
            sonraki = page.locator("a[rel='next']")
            try:
                if sonraki.count() == 0:
                    break
                sonraki.first.click(timeout=5000)
                page.wait_for_load_state("domcontentloaded", timeout=20000)
                time.sleep(1)
            except Exception:
                break
    if not gezilen:
        raise Exception("Memurlar.net kategori sayfalarının hiçbiri açılamadı")
    entries = list(toplanan.values())
    return (entries[:MAX_LINKS_PER_SOURCE], len(entries),
            f"{gezilen}/{len(MEMURLAR_KATEGORILER)} kategori sayfası gezildi (tam ilan metni); "
            f"sitede toplam sayısı bilinmiyor (yapı doğrulanmadı)")


def fetch_csb_yerel(page):
    url = "https://yerelyonetimler.csb.gov.tr/duyurular"
    son = None
    for _ in range(2):
        try:
            page.goto(url, timeout=60000, wait_until="domcontentloaded")
            son = None
            break
        except Exception as e:
            son = e
    if son:
        raise Exception("erişilemedi (zaman aşımı). GitHub sunucusunun yurt dışı IP'si engelleniyor "
                        "olabilir. Çözüm: Türkiye'deki bilgisayarında self-hosted runner. Ayrıntı: "
                        + str(son)[:120])
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:
        pass
    time.sleep(2)
    CSB_ILAN = re.compile(r"(?:ALIM|İLANI|İLAN)\b", re.I)
    CSB_KURUM = re.compile(r"BELEDİY|ÜNİVERSİT|İL ÖZEL|BAŞKANLIĞ|MÜDÜRLÜĞ|KURUM|BİRLİĞ|İDARESİ|ODASI", re.I)

    def duyurular():
        out = []
        for e in links_matching(page, url, min_text=25):
            t = e["title"].replace("|", " ")
            # menü/rehber bağlantıları değil, gerçek duyuru başlıkları: kurum adı + "ALIM/İLAN"
            if CSB_ILAN.search(t) and CSB_KURUM.search(t) and urlparse(e["link"]).hostname == urlparse(url).hostname:
                out.append(e)
        return out

    entries = duyurular()
    # sayfalama varsa (2, 3, 4 … numaralı bağlantılar) en çok 4 ek sayfa gez
    sayfa_linkleri = []
    for a in page.query_selector_all("a"):
        tx = (a.inner_text() or "").strip()
        href = (a.get_attribute("href") or "").strip()
        if tx.isdigit() and 2 <= int(tx) <= 9 and href and not href.startswith(("#", "javascript:")):
            full = urljoin(url, href)
            if full not in sayfa_linkleri and full != url:
                sayfa_linkleri.append(full)
    gezilen = 1
    for sl in sayfa_linkleri[:4]:
        try:
            page.goto(sl, timeout=60000, wait_until="domcontentloaded")
            time.sleep(2)
            mevcut = {e["link"] for e in entries}
            entries += [e for e in duyurular() if e["link"] not in mevcut]
            gezilen += 1
        except Exception:
            break
    if not entries:
        return [], 0, "duyuru listesinde ilan başlığı bulunamadı — tanı sayfasına bak"
    return (entries[:MAX_LINKS_PER_SOURCE], len(entries),
            f"sitede toplam: {len(entries)}, okunan: {len(entries)} (yalnız ilan/alım başlıklı duyurular; {gezilen} sayfa gezildi)")


def fetch_iskur_esube(page):
    try:
        return _fetch_iskur_esube(page)
    except Exception as e:
        # e-şube açılamazsa İŞKUR'un herkese açık "kamu alım ilanları" sayfasından bağlantılar alınır
        yedek = "https://www.iskur.gov.tr/ilanlar/kamu-memur-alim-ilanlari/"
        try:
            goto_safe(page, yedek, settle=2)
            ent = links_matching(page, yedek, pattern=r"iskur\.gov\.tr/.+(?:ilan|alim)", min_text=15)
            ent = [x for x in ent if not re.search(r"kamu-memur-alim-ilanlari/?$", x["link"])]
        except Exception as e2:
            raise Exception(f"e-şube: {hata_sinifla(e)}; yedek sayfa: {hata_sinifla(e2)}") from e2
        if not ent:
            raise Exception(f"e-şube: {hata_sinifla(e)}; yedek sayfada ilan bağlantısı bulunamadı") from e
        return (ent[:MAX_LINKS_PER_SOURCE], len(ent),
                f"e-şube açılamadı ({hata_sinifla(e)}); yedek kamu ilanları sayfasından okundu (yapı doğrulanmadı)")


def _fetch_iskur_esube(page):
    url = "https://esube.iskur.gov.tr/Istihdam/AcikIsIlanAra.aspx"
    goto_safe(page, url, settle=3)
    body = (page.inner_text("body") or "").lower()
    if "reddedildi" in body or "istek id" in body:
        raise Exception("İŞKUR güvenlik duvarı isteği reddetti (bot / yurt dışı IP). "
                        "Self-hosted runner çözebilir.")

    kamu = page.locator("#ctl04_kamuRadio")
    if not kamu.is_checked():
        kamu.check(timeout=6000)
    try:
        page.locator("a[href*='CommandItem_Search']").click(timeout=6000)
        page.wait_for_load_state("networkidle", timeout=30000)
    except Exception as e:
        raise Exception(f"İŞKUR e-Şube kamu araması başarısız: {str(e)[:120]}") from e

    entries, gorulen_no = [], set()
    sayfa, tamam = 1, False
    while sayfa <= 15:
        grid = page.locator("#ctl04_ctlGridAcikIslerListeDetail")
        yeni_say = 0
        for tr in grid.locator("tr").all():
            detail_link = tr.locator("a[href^='javascript:PopupJobDetails']")
            if detail_link.count() == 0:
                continue
            t = (tr.inner_text() or "").strip().replace("\n", " | ")
            href = detail_link.first.get_attribute("href") or ""
            match = re.search(r"PopupJobDetails\('([^']+)'\s*,\s*'Kamu'", href)
            if not match or match.group(1) in gorulen_no:
                continue
            ilan_no = match.group(1)
            gorulen_no.add(ilan_no)
            yeni_say += 1
            entries.append({"title": t[:220],
                            "link": urljoin(url, f"AcikIsIlanDetay.aspx?uiID={ilan_no}&isyeriTuru=Kamu"),
                            "detail_level": "İlan detay sayfası"})
        # ASP.NET grid sayfalaması: __doPostBack(...,'Page$N')
        sonraki = page.locator(f"a[href*=\"Page${sayfa + 1}'\"]")
        if yeni_say == 0 or sonraki.count() == 0:
            tamam = True
            break
        try:
            sonraki.first.click(timeout=6000)
            page.wait_for_load_state("networkidle", timeout=30000)
        except Exception:
            break
        sayfa += 1

    if entries and tamam:
        note = (f"sitede toplam: {len(entries)}, okunan: {len(entries)} "
                f"(Kamu seçilerek arandı; {sayfa} sayfa gezildi, sonraki sayfa yok)")
        return entries[:MAX_LINKS_PER_SOURCE], len(entries), note
    note = f"Kamu seçilerek arandı; {len(entries)} ilan bulundu, detay sayfaları açılacak"
    return entries[:MAX_LINKS_PER_SOURCE], len(entries), note


def _iskur_entries_from_rows(rows):
    """İŞKUR harita sayfasındaki tablo satırlarını ilan PDF kayıtlarına çevirir."""
    entries = {}
    for row in rows:
        cells = row.get("cells") or []
        title = cells[1].strip() if len(cells) > 1 else ""
        for link in row.get("links") or []:
            parsed = urlparse(link)
            if (parsed.hostname != "www.iskur.gov.tr" or not parsed.path.startswith("/medya/")
                    or not parsed.path.lower().endswith(".pdf")):
                continue
            entries.setdefault(link, {
                "title": title or link.rsplit("/", 1)[-1],
                "link": link,
                "detail_level": "İŞKUR ilan PDF'si",
            })
    return list(entries.values())


def fetch_iskur_harita(page, source_name):
    """İŞKUR'un harita il seçimindeki tüm aktif illeri gezip PDF ilan bağlantılarını toplar."""
    base_url = ISKUR_HARITA_URLS[source_name]
    page.goto(base_url, timeout=60000, wait_until="domcontentloaded")
    cities = page.locator("svg [role='button'][data-iladi][data-count]").evaluate_all(
        """els => els.map(el => ({
            id: el.id,
            name: el.getAttribute('data-iladi'),
            count: Number(el.getAttribute('data-count'))
        }))"""
    )
    if len(cities) < 70:
        raise RuntimeError(f"İŞKUR il haritası yapısı değişmiş görünüyor; {len(cities)} il bulundu.")

    active_cities = [city for city in cities if city["count"] > 0]
    map_total = sum(city["count"] for city in active_cities)
    if not active_cities:
        return [], 0, "aktif ilan yok (81 il haritası tarandı)"

    all_entries, listed_rows, mismatches = {}, 0, []
    for city in active_cities:
        query = urlencode({"idId": city["id"], "il": city["name"]})
        city_url = f"{base_url}?{query}"
        try:
            page.goto(city_url, timeout=60000, wait_until="domcontentloaded")
            rows = page.locator("table tr").evaluate_all(
                """rows => rows.map(row => ({
                    cells: Array.from(row.querySelectorAll('td')).map(cell => cell.innerText.trim()),
                    links: Array.from(row.querySelectorAll('a[href]')).map(link => link.href)
                }))"""
            )
            city_entries = _iskur_entries_from_rows(rows)
            listed_rows += len(city_entries)
            if len(city_entries) != city["count"]:
                mismatches.append(f"{city['name']}: haritada {city['count']}, PDF {len(city_entries)}")
            for entry in city_entries:
                all_entries.setdefault(entry["link"], entry)
        except Exception as e:
            mismatches.append(f"{city['name']}: {hata_sinifla(e)}")
            print(f"{source_name} — {city['name']} ilanları okunamadı: {hata_sinifla(e)}")

    note = (f"sitede toplam: {map_total}, okunan: {listed_rows} "
            f"(haritada ilan bulunan il: {len(active_cities)}, tekil PDF: {len(all_entries)})")
    if mismatches:
        note += " — EKSİK: " + "; ".join(mismatches[:8])
        if len(mismatches) > 8:
            note += f"; ayrıca {len(mismatches) - 8} il"
    if len(all_entries) > MAX_LINKS_PER_SOURCE:
        note += f" — EKSİK: {len(all_entries) - MAX_LINKS_PER_SOURCE} ilan kaynak başına işlem sınırını aştı"
    return list(all_entries.values())[:MAX_LINKS_PER_SOURCE], map_total, note


def fetch_iskur_memur_harita(page):
    return fetch_iskur_harita(page, ISKUR_MEMUR_ADI)


def fetch_iskur_kurumdisi_harita(page):
    return fetch_iskur_harita(page, ISKUR_KURUMDISI_ADI)


def read_iskur_pdf(page, url):
    """İŞKUR PDF'sini tarayıcı isteği, gerekirse HTTP yedeği ve OCR ile okur."""
    pdf_bytes, attempts = None, []
    try:
        response = page.context.request.get(
            url, timeout=60000, headers={
                "Referer": "https://www.iskur.gov.tr/ilanlar/",
                "Accept": "application/pdf,*/*",
                "User-Agent": BROWSER_UA,
            }
        )
        body = response.body()
        if response.ok and body[:1024].find(b"%PDF") >= 0:
            pdf_bytes = body
        else:
            attempts.append(
                f"tarayıcı isteği HTTP {response.status}, "
                f"tür={response.headers.get('content-type', '?')}, boyut={len(body)}"
            )
    except Exception as e:
        attempts.append(f"tarayıcı isteği: {hata_sinifla(e)}")

    if pdf_bytes is None:
        try:
            response = request_with_retry(
                "GET", url, retries=2, timeout=60,
                headers={
                    "Accept": "application/pdf,*/*",
                    "Referer": "https://www.iskur.gov.tr/ilanlar/",
                    "User-Agent": BROWSER_UA,
                },
            )
            if response.status_code == 200 and response.content[:1024].find(b"%PDF") >= 0:
                pdf_bytes = response.content
            else:
                attempts.append(
                    f"HTTP yedeği HTTP {response.status_code}, "
                    f"tür={response.headers.get('content-type', '?')}, "
                    f"boyut={len(response.content)}"
                )
        except Exception as e:
            attempts.append(f"HTTP yedeği: {hata_sinifla(e)}")

    if pdf_bytes is None:
        reason = "PDF yerine başka içerik geldi (" + "; ".join(attempts) + ")"
        DETAY_HATA[url] = f"İŞKUR PDF okunamadı: {reason}"
        print(f"İŞKUR ilan PDF'si okunamadı ({url}): {reason}")
        return ""

    try:
        text, kind = ek_metni(pdf_bytes, "application/pdf", url)
        if text and len(text.strip()) >= 100:
            return text[:40000]
        reason = f"PDF metni çıkarılamadı ({kind})"
    except Exception as e:
        reason = f"PDF ayrıştırma/OCR hatası ({hata_sinifla(e)})"

    DETAY_HATA[url] = f"İŞKUR PDF okunamadı: {reason}"
    print(f"İŞKUR ilan PDF'si okunamadı ({url}): {reason}")
    return ""


SOURCES = [
    ("İlan.gov.tr", fetch_ilan_gov_tr),
    ("Resmî Gazete", fetch_resmi_gazete),
    ("Kariyer Kapısı", fetch_kariyer_kapisi),
    ("SBB Kamu İlan", fetch_sbb_kamu_ilan),
    ("ÇŞB Yerel Yönetimler", fetch_csb_yerel),
    ("İŞKUR (e-şube)", fetch_iskur_esube),
    (ISKUR_MEMUR_ADI, fetch_iskur_memur_harita),
    (ISKUR_KURUMDISI_ADI, fetch_iskur_kurumdisi_harita),
    (MEMURLAR_ADI, fetch_memurlar),
]


# ---------------- GROQ ----------------
ONCELIK_YUKSEK = re.compile(r"bilişim|bilgisayar|yazılım|bilgi işlem|programcı|siber|veri |sistem|mühendis", re.I)
ONCELIK_ORTA = re.compile(r"uzman yardımcısı|sözleşmeli|memur|meslek personeli|uzman|müfettiş|denetçi|kurum", re.I)


def oncelik(baslik, metin=""):
    """Küçük sayı = önce analiz edilir (kota sınırlıyken en umut verici ilanlar öne)."""
    if ONCELIK_YUKSEK.search(baslik):
        return 0
    if ONCELIK_ORTA.search(baslik):
        return 1
    return 2


# ---------------- SONUÇ DOĞRULAMA / TARİH / TEKRAR BİRLEŞTİRME ----------------
OGRENCI_SARTI = re.compile(
    r"[34]\.?\s*(?:veya|ya da|ve)\s*[34]\.?\s*sınıf|öğrenim görecek|öğrenim görmekte", re.I)
IC_TERFI = re.compile(r"yeterlik\s+sınav|görevde\s+yükselme|unvan\s+değişikliği", re.I)
LISE_ONLISANS_POZ = re.compile(
    r"teknisyen|tekniker|hizmetli|şoför|aşçı|bekçi|temizlik|koruma ve güvenlik|"
    r"güvenlik görevlisi|işçi|çaycı|odacı", re.I)
AYLAR = {"ocak": 1, "şubat": 2, "mart": 3, "nisan": 4, "mayıs": 5, "haziran": 6, "temmuz": 7,
         "ağustos": 8, "eylül": 9, "ekim": 10, "kasım": 11, "aralık": 12}


def tarih_ayrisir(s):
    """'19.10.2026 17:00' | '12/10/2026' | '12 Ekim 2026' | '2026-10-12' -> date | None"""
    if not s:
        return None
    s = str(s).replace("İ", "i").replace("I", "ı").lower()
    try:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
        if m:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.search(r"(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{4})", s)
        if m:
            return datetime.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        m = re.search(r"(\d{1,2})\s+([a-zçğıöşü]+)\s+(\d{4})", s)
        if m and m.group(2) in AYLAR:
            return datetime.date(int(m.group(3)), AYLAR[m.group(2)], int(m.group(1)))
    except ValueError:
        return None
    return None


def dogrula(an, baslik=""):
    """LLM 'BOLUM/TUM_LISANS' demiş ama kurallara aykırıysa ILGISIZ'e çevirir. (analiz, neden)"""
    if not an or an.get("kategori") not in ("BOLUM", "TUM_LISANS"):
        return an, None
    poz = an.get("pozisyon") or ""
    metin = " ".join(str(an.get(x) or "") for x in ("kanit", "kisaOzet", "ekSartlar", "ekSinavDetay"))
    neden = None
    if AKADEMIK_BASLIK.search(poz) or AKADEMIK_BASLIK.search(baslik or ""):
        neden = "akademik kadro"
    elif OGRENCI_SARTI.search(metin):
        neden = "öğrenciye yönelik ilan"
    elif IC_TERFI.search(metin):
        neden = "iç terfi / yeterlik sınavı"
    elif LISE_ONLISANS_POZ.search(poz):
        neden = "lise/önlisans kadrosu"
    if neden:
        an = dict(an)
        an["kategori"] = "ILGISIZ"
        an["_neden"] = neden
    return an, neden


KURUM_GENEL = {"ve", "ile", "başkanlığı", "başkanlığına", "müdürlüğü", "müdürlüğüne", "genel", "bakanlığı",
               "rektörlüğü", "rektörlüğünden", "belediye", "belediyesi", "daire", "il", "kurumu",
               "türkiye", "cumhuriyeti", "kurum", "üniversitesi", "üniversite", "valiliği", "valilik",
               "belediyesi", "büyükşehir", "kalkınma", "ajansı"}


def _kelimeler(s, genel=()):
    s = re.sub(r"\(.*?\)", " ", (s or "").replace("İ", "i").replace("I", "ı").lower())
    return {w for w in re.findall(r"[a-zçğıöşü0-9]+", s) if len(w) > 1 and w not in genel}


def _kapsama(x, y):
    if not x or not y:
        return 0.0
    return len(x & y) / min(len(x), len(y))


BILISIM_POZ = re.compile(r"bilişim|bilgi\s*işlem|yazılım|programc|sistem|veri", re.I)
# Başlıkta anlam taşımayan dolgu sözcükleri: "Sözleşmeli Çözümleyici" ile "Çözümleyici alımı" aynı pozisyondur.
POZ_DOLGU = {"sözleşmeli", "personel", "personeli", "alım", "alımı", "alim", "ilanı", "ilan", "kadro", "kadrosu",
             "pozisyon", "pozisyonu", "ve", "ile", "için", "sınav", "sınavı", "duyuru", "duyurusu", "alınacaktır"}
# Resmî kaynak önce: birleşen kartta ana bağlantı aracı siteye değil asıl yayıncıya gider.
KAYNAK_ONCELIK = {"Kariyer Kapısı": 0, "İlan.gov.tr": 1, "Resmî Gazete": 2, "ÇŞB Yerel Yönetimler": 3,
                  "İŞKUR (e-şube)": 4, "SBB Kamu İlan": 6, "Memurlar.net İlan": 7}
METIN_ESIK = 0.85           # iki ilan metninin ortak anlamlı sözcük oranı (küçük olana göre)
METIN_EN_AZ_SOZCUK = 40     # bundan kısa metinlerde metin karşılaştırması güvenilmez


def imza(metin):
    """İlan metninin karşılaştırma imzası: 5+ harfli sözcükler kümesi (çok kısa metinde boş)."""
    s = (metin or "").replace("İ", "i").replace("I", "ı").lower()
    sozcukler = frozenset(re.findall(r"[a-zçğıöşü0-9]{5,}", s))
    return sozcukler if len(sozcukler) >= METIN_EN_AZ_SOZCUK else frozenset()


def _poz_sozcukleri(s):
    tam = _kelimeler(s)
    cekirdek = tam - POZ_DOLGU
    return cekirdek or tam


def ayni_ilan(a, b):
    """İki kartın aynı ilan olup olmadığı. Yanlış birleştirme bağlantıyı kaybettirmez (diğer kaynaklar kartta
    listelenir), yanlış ayırma ise aynı ilanı iki kez gösterip "bugün eklenen"i şişirir: kararsız kalınca birleştir."""
    ka, kb = a.get("kadroSayisi"), b.get("kadroSayisi")
    kadro_celisir = bool(ka and kb and str(ka) != str(kb))
    ku = _kapsama(_kelimeler(a.get("kurum"), KURUM_GENEL), _kelimeler(b.get("kurum"), KURUM_GENEL))
    pk = _kapsama(_poz_sozcukleri(a.get("pozisyon") or a.get("_baslik") or ""),
                  _poz_sozcukleri(b.get("pozisyon") or b.get("_baslik") or ""))
    ba, bb = a.get("_bitis"), b.get("_bitis")
    bitis_celisir = bool(ba and bb and ba != bb)
    # 1) aynı kurumun, neredeyse aynı metni: kadro/pozisyon adı farklı yazılmış olsa da aynı ilandır
    ia, ib = a.get("_imza"), b.get("_imza")
    if ia and ib and ku >= 0.6 and _kapsama(ia, ib) >= (METIN_ESIK + 0.05 if bitis_celisir else METIN_ESIK):
        return True
    if bitis_celisir:                       # farklı bitiş tarihi = büyük olasılıkla ayrı ilan turu
        return False
    # 2) kurum ve pozisyon adı benzer. Kadro sayısı kaynaktan kaynağa tutarsız çıkıyor (toplam/pozisyon başı),
    #    bu yüzden yalnız pozisyon adı zayıf benziyorsa çelişki engel sayılır.
    if ku >= 0.6 and pk >= 0.6 and (not kadro_celisir or (ku >= 0.8 and pk >= 0.8)):
        return True
    # 3) aynı kurum, aynı (birden büyük) kadro sayısı (başlıklar farklı yazılmış olabilir)
    if ku >= 0.8 and ka and kb and not kadro_celisir and str(ka) not in ("0", "1"):
        return True
    # 4) aynı kurum, ikisi de bilişim kadrosu ve aynı gün ilk kez görüldü (aynı ilanın farklı yayımı)
    poz_a = a.get("pozisyon") or a.get("_baslik") or ""
    poz_b = b.get("pozisyon") or b.get("_baslik") or ""
    if (ku >= 0.8 and BILISIM_POZ.search(poz_a) and BILISIM_POZ.search(poz_b)
            and a.get("_ilk") and a.get("_ilk") == b.get("_ilk") and a.get("_kaynak") != b.get("_kaynak")):
        return True
    return False


def _bos(v):
    return v in (None, "", [], (), "Belirtilmemiş", "belirtilmemiş", "Belirtilmedi", "belirtilmedi")


def _ana_kart_anahtari(x):
    doluluk = sum(1 for v in x.values() if not _bos(v))
    return (KAYNAK_ONCELIK.get(x.get("_kaynak"), 5), -doluluk)


_DOLDURMA_DISI = {"_digerleri", "_ilk", "link", "_kaynak", "_baslik", "_imza", "kategori"}


def birlestir(items, kategori_sirasi=None):
    """Aynı ilanın farklı kaynaklardaki kopyalarını tek karta indirir (diğer linkler korunur).

    Zincirleme eşleşir (A~B, B~C ise üçü tek kart). Ana kart resmî kaynaktan seçilir; boş kalan alanlar diğer
    kopyalardan tamamlanır. kategori_sirasi verilirse ve kopyaların kategorisi farklıysa (ör. biri BOLUM, diğeri
    TUM_LISANS) en önde yazılan kategori kazanır."""
    gruplar = []
    for a in items:
        eslesen = [g for g in gruplar if any(ayni_ilan(m, a) for m in g)]
        if not eslesen:
            gruplar.append([a])
            continue
        hedef = eslesen[0]
        hedef.append(a)
        for g in eslesen[1:]:
            hedef.extend(g)
            gruplar.remove(g)
    out = []
    for g in gruplar:
        g.sort(key=_ana_kart_anahtari)
        ana = dict(g[0])
        for x in g[1:]:
            for anahtar, deger in x.items():
                if anahtar not in _DOLDURMA_DISI and _bos(ana.get(anahtar)) and not _bos(deger):
                    ana[anahtar] = deger
        ana["_digerleri"] = [(x.get("_kaynak"), x.get("link")) for x in g[1:]]
        ana["_ilk"] = min((x.get("_ilk") or "9999") for x in g)       # kart, en eski görülme tarihine göre "yeni" sayılır
        if kategori_sirasi:
            kats = [x.get("kategori") for x in g if x.get("kategori") in kategori_sirasi]
            if kats:
                ana["kategori"] = min(kats, key=kategori_sirasi.index)
        out.append(ana)
    return out


UYUM_GUCLU = 4        # bu puan ve üstü kartta "Güçlü uyum" etiketi çıkar ve sıralamada öne alınır


def kanit_zayif(a):
    """Birinci profilde kanıt alıntısı lisans/bölüm/mühendis gibi ölçütü hiç içermiyorsa kanıt zayıftır."""
    return not (a.get("_p2") or a.get("_p3")) and not re.search(r"lisans|bilgisayar|bilişim|yazılım|herhangi|mühendis",
                                                  str(a.get("kanit") or ""), re.I)


def uyum_puani(a, profile=None):
    """Kartın profile ne kadar oturduğu (büyük = daha uygun). Yalnızca sıralama ve "Güçlü uyum" etiketi içindir;
    elemeyi uygunluk()/profil2_kontrol() yapar."""
    if a.get("_p2"):
        s = {"ENGELLI_KADRO": 3, "ANESTEZI_SAGLIK": 2}.get(a.get("kategori"), 0)
        s += 1 if a.get("_puan_notu") else 0
        s -= 2 if a.get("_puan_uyari") else 0
        if a.get("engelliBilgi") and str(a["engelliBilgi"]).strip().lower() not in ("yok", "belirtilmemiş", "none"):
            s += 1
        return s
    if a.get("_p3"):
        s = {"USTA_MEKANIK": 3, "SAGLIK_LISE": 1}.get(a.get("kategori"), 0)
        if P3_UZMAN.search(f"{poz_adi(a)} {a.get('_baslik') or ''}"):
            s += 2                                  # rot-balans / lastik / oto mekanik: tam uzmanlık alanı
        if str(a.get("belgeUygun") or "").strip().lower().startswith("evet"):
            s += 1
        if p3_yakin(a):
            s += 2                                  # tercih ettiği il (taşınmadan çalışabilir)
        s -= 2 if a.get("_puan_uyari") else 0
        s -= 2 if a.get("_kanit_ok") is False else 0
        return s
    profile = profile or PROFIL
    poz = f"{poz_adi(a)} {a.get('_baslik') or ''}"
    if a.get("kategori") == "ARS_GOR":         # bölüme özel akademik kadro; KPSS/tecrübe ölçütleri uygulanmaz
        s = 2 + (2 if re.search(r"bilgisayar|yazılım", poz_adi(a), re.I) else 0)
        s -= 2 if (a.get("_kanit_ok") is False or kanit_zayif(a)) else 0
        return s
    s = 2 if a.get("kategori") == "BOLUM" else 0
    if BILISIM_POZ.search(poz) or re.search(r"yazılım|bilgisayar|mühendis", poz, re.I):
        s += 2
    if re.search(r"P\s*-?\s*" + re.escape(str(profile["kpss_turu"]).lstrip("P")) + r"\b", str(a.get("kpssTuru") or ""), re.I):
        s += 1
    if (a.get("_tecrube") or 0) >= 3:
        s -= 3
    if a.get("_kanit_ok") is False or kanit_zayif(a):
        s -= 2
    if str(a.get("ikametSarti") or "").startswith("Var"):
        s -= 1
    return s


def sira_anahtari(a):
    """Kart sırası: ağır tecrübe şartlısı en sona; önce profile güçlü uyanlar; sonra son başvuru tarihi yakın olan
    önde; tarihi bilinmeyenler sonda ve kendi içinde en yeni görülen önde."""
    try:
        ilk = datetime.date.fromisoformat(str(a.get("_ilk") or "")[:10]).toordinal()
    except ValueError:
        ilk = 0
    return ((a.get("_tecrube") or 0) >= 3, (a.get("_uyum") or 0) < UYUM_GUCLU,
            a.get("_bitis") is None, a.get("_bitis") or datetime.date.max, -ilk)


TECRUBE_RX = re.compile(r"(\d+)(?:\s*[-–/]\s*\d+)?\s*yıl\w*[\s)]*(?:\(?[\w']+[\s)]*){0,5}?(?:tecrübe|deneyim)", re.I)
FIZIKSEL = re.compile(r"zabıta|itfaiye|bekçi|güvenlik görevlisi|\bboy\b|\bkilo", re.I)
ILGI_BASLIK = re.compile(r"uzman|bilişim|bilgi\s*işlem|yazılım|mühendis|memur|meslek personeli|sözleşmeli|"
                         r"müfettiş|denetçi|kontrolör|analist|programcı|personel", re.I)
DISLA_BASLIK = re.compile(r"iptal|düzeltme|süre\s*uzat|subay|pilot|tabip|hakim|savcı|hemşire|işçi|sağlık|"
                          r"öğretmen|bilirkişi|tercüman|zabıta|itfaiye|bekçi", re.I)


def tecrube_yili(a):
    """Kartta istenen asgari mesleki tecrübe yılı (yoksa 0). 'Kıdemli' unvanı en az 3 yıl sayılır."""
    metin = " ".join(str(a.get(x) or "") for x in ("ekSartlar", "kisaOzet", "pozisyon", "_baslik"))
    yillar = [int(m.group(1)) for m in TECRUBE_RX.finditer(metin)]
    if yillar:
        return min(yillar)
    return 3 if re.search(r"kıdemli", metin, re.I) else 0


def uygunluk(a, profile=None):
    """Kişisel profile göre kesin elenen ilan için neden (yoksa None). Emin olunmayan durumda None döner."""
    profile = profile or PROFIL
    if a.get("kategori") == "ARS_GOR":
        return uygunluk_akademik(a, profile)
    # ALES / yabancı dil puanı KPSS taban puanı sanılmasın
    kt = re.sub(r"(?:ALES|e-?YDS|YDS|YÖKDİL|yabancı\s+dil)[^;,|]*", " ", str(a.get("kpssTuru") or ""), flags=re.I)
    ek = " ".join(str(a.get(x) or "") for x in ("ekSartlar", "kisaOzet", "kpssTuru"))
    if re.search(r"\(\s*[BC]\s*\)\s*grubu|\b[BC]\s*grubu", kt, re.I):
        return "KPSS (B/C) grubu — önlisans/lise düzeyi"
    m = re.search(r"(?:en az|asgari|minimum)\s*(\d{2,3})(?:[.,]\d+)?|(\d{2,3})(?:[.,]\d+)?\s*(?:puan|ve üzeri|ve üstü|ve yukarı)", kt, re.I)
    if m:
        puan = int(m.group(1) or m.group(2))
        if 40 <= puan <= 100 and puan > profile["kpss"]:
            return f"KPSS puanın ({profile['kpss']}) yetmez — en az {puan} isteniyor"
    turler = set(re.findall(r"P\s*-?\s*(\d{1,2})\b", kt))
    if turler and profile["kpss_turu"].lstrip("P") not in turler:
        return (f"puan türün (KPSS-{profile['kpss_turu']}) istenen türler arasında yok "
                f"({', '.join('P' + t for t in sorted(turler, key=int))})")
    bk = re.search(r"boy[\s\-‑–]*kilo[^.;]{0,40}?[±+]\s*/?-?\s*(\d{1,2})\s*kg", ek, re.I)
    if bk and abs(profile["kilo"] - (profile["boy"] - 100)) > int(bk.group(1)):
        return f"boy-kilo şartı (±{bk.group(1)} kg) — {profile['boy']} cm için ideal ~{profile['boy']-100} kg"
    ty = tecrube_yili(a)
    if ty >= 1:
        return f"{ty}+ yıl mesleki tecrübe şartı (sende ~{profile['tecrube_gun']} gün staj var)"
    y = re.search(r"(\d{2})\s*yaş\w*\s+(?:\w+\s+){0,2}?(?:doldurmamış|aşmamış)", ek, re.I)
    if y and profile["yas"] >= int(y.group(1)):
        return f"yaş sınırı ({y.group(1)}) aşılmış"
    return None


def _sart_puani(s):
    """'SAY 70', 'SAY/70', 'en az 55' gibi şarttan taban puanı (yoksa/muafsa None)."""
    s = str(s or "")
    if re.search(r"muaf|aranmaz|belirtilmemiş", s, re.I) and not re.search(r"\d", s):
        return None
    puanlar = [int(x) for x in re.findall(r"(?<![\d.,])(\d{2,3})(?![\d])", s) if 30 <= int(x) <= 100]
    return min(puanlar) if puanlar else None


def uygunluk_akademik(a, profile=None):
    """Akademik kadro (ARS_GOR): profilde ALES / YDS puanı girilmişse ilanın taban puanıyla karşılaştırır.
    Puan girilmemişse (null) ilan gizlenmez; kartta şart olarak görünür."""
    profile = profile or PROFIL
    for alan, anahtar, ad in (("alesSarti", "ales", "ALES"), ("yabanciDilSarti", "yds", "yabancı dil (YDS)")):
        benim, istenen = profile.get(anahtar), _sart_puani(a.get(alan))
        if isinstance(benim, (int, float)) and istenen and istenen > benim:
            return f"{ad} puanın ({benim:g}) yetmez — en az {istenen} isteniyor"
    return None


def _sbb_parcala(baslik):
    parcalar = [p.strip() for p in re.split(r"\||\n", baslik or "") if p.strip()]
    return (parcalar[0] if parcalar else ""), (parcalar[1] if len(parcalar) > 1 else "")


def sbb_yalniz(ads, bugun):
    """SBB'de listelenen ama başka hiçbir kaynakta kurum karşılığı bulunmayan, başlığı ilgili ilanlar."""
    diger = []
    for key in bugun:
        k = ads.get(key)
        if k and k.get("kaynak") != SBB_ADI:
            diger.append(_kelimeler((k.get("baslik") or "") + " " + str((k.get("analiz") or {}).get("kurum") or ""),
                                    KURUM_GENEL))
    out, gorulen = [], set()
    for key in bugun:
        k = ads.get(key)
        if not k or k.get("kaynak") != SBB_ADI or k.get("detail_checked"):
            continue
        kurum, ilan = _sbb_parcala(k.get("baslik"))
        ks = _kelimeler(kurum, KURUM_GENEL)
        if not ks or not ILGI_BASLIK.search(ilan or kurum) or DISLA_BASLIK.search(kurum + " " + ilan) \
                or AKADEMIK_BASLIK.search(ilan):
            continue
        if any(len(ks & d) / len(ks) >= 0.5 for d in diger):
            continue
        anahtar = (frozenset(ks), " ".join(re.sub(r"\(.*", "", ilan).lower().split()))
        if anahtar in gorulen:
            continue
        gorulen.add(anahtar)
        out.append({"kaynak": SBB_ADI, "baslik": f"{kurum} — {ilan}".strip(" —"), "link": SBB_ANA,
                    "neden": f"SBB'de içeriği okunamadı ({k.get('hata') or 'okunmadı'}); başlığı SBB ana sayfasında arayın"})
    return out


def kisa_metinliler(ads, bugun):
    out = []
    for key in bugun:
        k = ads.get(key)
        if k and str(k.get("sonuc") or "").startswith("METİN KISA") and k.get("kaynak") != SBB_ADI:
            b = (k.get("baslik") or "").replace("\n", " | ")
            if ILGI_BASLIK.search(b) and not DISLA_BASLIK.search(b) and not AKADEMIK_BASLIK.search(b):
                out.append({"kaynak": k.get("kaynak"), "baslik": b[:160], "link": key,
                            "neden": "sayfa metni alınamadı (çok kısa)"})
    return out


def groq_call(model, prompt, key=None, slot=None):
    """JSON dict | None (geçici/kalıcı hata) | 'MODEL_HATA'. slot = 'model#anahtarNo' (kota takibi için)."""
    key = key or GROQ_API_KEY
    slot = slot or model
    if not key or key == "gemini":
        return None
    if slot in GROQ_DEAD_MODELS:
        return "KOTA"
    for deneme in range(1, 4):
        try:
            r = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={"model": model, "messages": [{"role": "user", "content": prompt}],
                      "temperature": 0.0, "response_format": {"type": "json_object"}},
                timeout=90)
        except requests.exceptions.RequestException as e:
            print("Groq bağlantı hatası:", e)
            time.sleep(8)
            continue
        if r.status_code == 429:
            try:
                bekle = float(r.headers.get("retry-after", "20"))
            except ValueError:
                bekle = 20
            if bekle > 90:
                GROQ_DEAD_MODELS.add(slot)
                GROQ_DEAD_NEDEN[slot] = "günlük kota doldu"
                print(f"Groq günlük kota doldu ({slot}, retry-after {bekle:.0f}s).")
                return "KOTA"
            if deneme == 3:
                GROQ_DEAD_MODELS.add(slot)
                GROQ_DEAD_NEDEN[slot] = "hız sınırı; bu çalıştırmada başka anahtar/model denenecek"
                return "KOTA"
            print(f"Groq 429, {bekle:.0f}s bekleniyor")
            time.sleep(bekle + 2)
            continue
        if r.status_code == 400 and re.search(r"validate JSON|json_validate_failed|failed_generation", r.text, re.I):
            print("Groq JSON üretemedi (yalnız bu istek):", model, r.text[:100])
            return "JSON_HATA"                 # model sağlam; bu ilan için sıradaki modele geçilir
        if r.status_code == 401:
            print("Groq API anahtarı reddedildi (HTTP 401):", r.text[:120])
            return "KEY_HATA"
        if r.status_code == 403:
            print("Groq erişimi reddedildi (HTTP 403):", r.text[:120])
            return "ACCESS_HATA"
        if r.status_code in (400, 404):
            print("Groq model/istek hatası:", model, r.status_code, r.text[:150])
            GROQ_DEAD_NEDEN[slot] = f"model/istek hatası {r.status_code}: {r.text[:90]}"
            return "MODEL_HATA"
        if r.status_code != 200:
            print("Groq hata:", r.status_code, r.text[:200])
            return None
        try:
            icerik = r.json()["choices"][0]["message"]["content"] or ""
            icerik = re.sub(r"(?s)<think>.*?</think>", "", icerik).strip()      # qwen gibi akıl yürüten modeller
            return json.loads(icerik)
        except Exception as e:
            print("Groq JSON okunamadı:", e)
            return None
    return None


def groq_modelleri_dogrula():
    """Groq'un güncel model listesini çekip zincirden kaldırılmış modelleri çıkarır, yeni adayları ekler."""
    global GROQ_MODELS
    if GROQ_MODEL_KONTROL["yapildi"] or not GROQ_KEYS:
        return
    GROQ_MODEL_KONTROL["yapildi"] = True
    try:
        r = requests.get("https://api.groq.com/openai/v1/models",
                         headers={"Authorization": f"Bearer {GROQ_KEYS[0]}"}, timeout=30)
        if r.status_code != 200:
            print("Groq model listesi alınamadı:", r.status_code)
            return
        mevcut = {m.get("id") for m in r.json().get("data", []) if m.get("active", True)}
    except Exception as e:
        print("Groq model listesi hatası:", e)
        return
    if not mevcut:
        return
    GROQ_MEVCUT[:] = sorted(m for m in mevcut if m)
    yeni = []
    for m in GROQ_MODELS:
        if m in mevcut:
            yeni.append(m)
        else:
            GROQ_DEAD_NEDEN[m] = "Groq model listesinde yok (kaldırılmış) — zincirden çıkarıldı"
            print("Groq'ta olmayan model çıkarıldı:", m)
    guclu = [m for m in GROQ_ADAY_MODELLER if m in mevcut and m not in yeni]
    if guclu:
        i = 1 if yeni[:1] else 0
        yeni[i:i] = guclu
        print("Zincire eklenen yeni modeller:", guclu)
    for m in sorted(mevcut):                    # gpt-oss dışında yeni nesil sohbet modelleri zincirin sonuna eklenir
        if (m and m not in yeni and re.match(r"(qwen/|meta-llama/llama-4|moonshotai/)", m)
                and not re.search(r"guard|whisper|orpheus|safeguard|prompt|tts", m)):
            yeni.append(m)
            print("Ek model zincire eklendi:", m)
    if yeni:
        GROQ_MODELS = yeni
    print("Groq model zinciri:", GROQ_MODELS)


def gemini_ocr_pdf(pdf_bytes):
    """Taranmış (görüntü) PDF'in metnini Gemini ile okur. Metin | None."""
    if not GEMINI_API_KEY or GEMINI_DEAD["v"] or len(pdf_bytes) > 15_000_000:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    body = {"contents": [{"parts": [
        {"inline_data": {"mime_type": "application/pdf", "data": base64.b64encode(pdf_bytes).decode()}},
        {"text": "Bu PDF bir resmî ilan. İçindeki TÜM metni olduğu gibi, yorum katmadan, Türkçe karakterleri koruyarak yaz."}]}],
        "generationConfig": {"temperature": 0.0}}
    try:
        r = requests.post(url, headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
                          json=body, timeout=120)
        if r.status_code == 429:
            GEMINI_DEAD["v"] = True
            GROQ_DEAD_NEDEN["gemini"] = "günlük kota doldu"
            return None
        if r.status_code != 200:
            print("Gemini OCR hatası:", r.status_code, r.text[:120])
            return None
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print("Gemini OCR istisnası:", str(e)[:100])
        return None


def gemini_model_dogrula():
    """Ayarlı Gemini modeli yanıt vermiyorsa (listede görünse bile 404 verebilir) denenerek çalışan en yeni flash modeli seçilir."""
    global GEMINI_MODEL
    if not GEMINI_API_KEY or GEMINI_MODEL_KONTROL["yapildi"]:
        return
    GEMINI_MODEL_KONTROL["yapildi"] = True
    surum = lambda m: tuple(int(x) for x in re.search(r"gemini-([\d.]+)", m).group(1).split(".") if x)
    adaylar = [GEMINI_MODEL, "gemini-flash-latest"]
    try:
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                         headers={"x-goog-api-key": GEMINI_API_KEY}, timeout=30)
        if r.status_code == 200:
            modeller = [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
                        if "generateContent" in (m.get("supportedGenerationMethods") or [])]
            adaylar += sorted([m for m in modeller if re.fullmatch(r"gemini-[\d.]+-flash", m)], key=surum, reverse=True)
            adaylar += sorted([m for m in modeller if re.fullmatch(r"gemini-[\d.]+-flash-preview[\w.-]*", m)],
                              key=surum, reverse=True)
    except Exception as e:
        print("Gemini model listesi hatası:", e)
    denenen = []
    for m in adaylar:
        if m in denenen:
            continue
        denenen.append(m)
        if len(denenen) > 8:
            break
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                              headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
                              json={"contents": [{"parts": [{"text": "Yalnızca ok yaz."}]}],
                                    "generationConfig": {"maxOutputTokens": 8}}, timeout=40)
        except Exception:
            continue
        if r.status_code in (200, 429):                # 429 = model var, yalnız kota dolu
            if m != GEMINI_MODEL:
                print("Gemini modeli değiştirildi:", GEMINI_MODEL, "->", m)
                GEMINI_MODEL = m
            return
    GEMINI_DEAD["v"] = True
    GROQ_DEAD_NEDEN["gemini"] = "çalışan Gemini modeli bulunamadı (denenen: " + ", ".join(denenen[:5]) + ")"


def gemini_ocr_dosya(veri, mime):
    """Görsel veya PDF baytlarından Gemini ile metin okur. Metin | None."""
    if not GEMINI_API_KEY or GEMINI_DEAD["v"] or not veri or len(veri) > 15_000_000:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    body = {"contents": [{"parts": [
        {"inline_data": {"mime_type": mime, "data": base64.b64encode(veri).decode()}},
        {"text": "Bu bir Türkiye kamu personeli alım ilanı. İçindeki TÜM metni (tabloları satır satır) olduğu "
                 "gibi, yorum katmadan, Türkçe karakterleri koruyarak yaz."}]}],
        "generationConfig": {"temperature": 0.0}}
    try:
        r = requests.post(url, headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
                          json=body, timeout=120)
        if r.status_code == 429:
            GEMINI_DEAD["v"] = True
            GROQ_DEAD_NEDEN["gemini"] = "günlük kota doldu"
            return None
        if r.status_code in (400, 403, 404):
            GEMINI_DEAD["v"] = True
            GROQ_DEAD_NEDEN["gemini"] = f"OCR istek hatası {r.status_code}: {r.text[:90]}"
            return None
        if r.status_code != 200:
            print("Gemini OCR hatası:", r.status_code, r.text[:120])
            return None
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except Exception as e:
        print("Gemini OCR istisnası:", str(e)[:100])
        return None


def groq_vision_call(images, page_numbers):
    """Groq vision ile en çok üç PDF sayfasını OCR eder; kota dolunca sonraki anahtara geçer."""
    if not GROQ_KEYS:
        return None, "Groq OCR anahtarı tanımlı değil"
    slotlar_coklu = len(GROQ_KEYS) > 1
    content = [{
        "type": "text",
        "text": ("Bu kamu personeli ilanı PDF'sinin sayfalarını sırayla, yorum eklemeden ve "
                 "Türkçe karakterleri koruyarak yazıya aktar. Başlıkları, tabloları, tarihleri, "
                 "başvuru şartlarını ve puanları koru. Okunmayan kısım için [okunamadı] yaz. "
                 f"Bu görseller PDF sayfaları {page_numbers[0]}-{page_numbers[-1]} arasındadır."),
    }]
    content.extend({
        "type": "image_url",
        "image_url": {"url": "data:image/jpeg;base64," + image},
    } for image in images)
    errors = []

    for key_index, key in enumerate(GROQ_KEYS):
        slot = f"{GROQ_OCR_MODEL}#{key_index + 1}" if slotlar_coklu else GROQ_OCR_MODEL
        if slot in GROQ_DEAD_MODELS:
            continue
        try:
            response = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "model": GROQ_OCR_MODEL,
                    "messages": [{"role": "user", "content": content}],
                    "temperature": 0.0,
                    "max_completion_tokens": 6000,
                },
                timeout=120,
            )
        except requests.exceptions.RequestException as e:
            errors.append(f"{slot}: bağlantı hatası ({hata_sinifla(e)})")
            continue

        if response.status_code == 200:
            try:
                text = response.json()["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError, ValueError) as e:
                errors.append(f"{slot}: yanıt okunamadı ({type(e).__name__})")
                continue
            if text and text.strip():
                return text.strip(), ""
            errors.append(f"{slot}: boş yanıt")
            continue

        if response.status_code == 429:
            GROQ_DEAD_MODELS.add(slot)
            GROQ_DEAD_NEDEN[slot] = "OCR kota/hız sınırı; sıradaki anahtara geçildi"
            errors.append(f"{slot}: kota/hız sınırı (HTTP 429)")
            continue

        if response.status_code in (401, 403):
            if response.status_code == 401:
                reason = "Groq API anahtarı reddedildi (HTTP 401)"
            else:
                reason = "Groq HTTP 403: erişim/ağ izni reddedildi; runner çıkış IP'sini ve Groq ağ ayarlarını kontrol edin"
            errors.append(f"{slot}: {reason}")
            for model in (*GROQ_MODELS, GROQ_OCR_MODEL):
                dead_slot = f"{model}#{key_index + 1}" if slotlar_coklu else model
                GROQ_DEAD_MODELS.add(dead_slot)
                GROQ_DEAD_NEDEN[dead_slot] = reason
            continue

        if response.status_code in (400, 404):
            GROQ_DEAD_MODELS.add(slot)
            errors.append(f"{slot}: model/istek reddedildi (HTTP {response.status_code})")
            continue

        errors.append(f"{slot}: HTTP {response.status_code}")

    return None, "; ".join(errors) if errors else "kullanılabilir Groq OCR anahtarı kalmadı"


def groq_ocr_pdf(veri):
    """Görüntü PDF'lerini üçer sayfa halinde Groq vision modeline gönderir."""
    if not GROQ_KEYS:
        return None, "Groq OCR anahtarı tanımlı değil"
    try:
        document = pdfium.PdfDocument(veri)
    except Exception as e:
        return None, f"PDF sayfaları görüntüye çevrilemedi ({hata_sinifla(e)})"

    parts = []
    try:
        page_count = len(document)
        if not page_count:
            return None, "PDF boş"
        for start in range(0, page_count, 3):
            images, page_numbers = [], []
            for index in range(start, min(start + 3, page_count)):
                page = document[index]
                bitmap = page.render(scale=1.8)
                image = bitmap.to_pil()
                try:
                    buffer = io.BytesIO()
                    image.save(buffer, format="JPEG", quality=78, optimize=True)
                    images.append(base64.b64encode(buffer.getvalue()).decode("ascii"))
                finally:
                    image.close()
                    bitmap.close()
                    page.close()
                page_numbers.append(index + 1)

            text, error = groq_vision_call(images, page_numbers)
            if not text:
                return None, f"sayfa {page_numbers[0]}-{page_numbers[-1]} OCR başarısız: {error}"
            parts.append(text)
    except Exception as e:
        return None, f"PDF OCR işlenemedi ({hata_sinifla(e)})"
    finally:
        document.close()
    return "\n\n".join(parts), ""


def gemini_call(prompt):
    """Gemini (Google AI Studio) yedeği: JSON dict | None. Günlük kota bitince bugünlük kapanır."""
    if not GEMINI_API_KEY or GEMINI_DEAD["v"]:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    for deneme in range(1, 3):
        try:
            r = requests.post(url, headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
                              json={"contents": [{"parts": [{"text": prompt}]}],
                                    "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"}},
                              timeout=90)
        except requests.exceptions.RequestException as e:
            print("Gemini bağlantı hatası:", e)
            time.sleep(6)
            continue
        if r.status_code == 429:
            try:
                bekle = float(r.headers.get("retry-after", "30"))
            except ValueError:
                bekle = 30
            if bekle > 90 or deneme == 2:
                GEMINI_DEAD["v"] = True
                GROQ_DEAD_NEDEN["gemini"] = "günlük kota doldu"
                return None
            time.sleep(bekle + 2)
            continue
        if r.status_code in (400, 403, 404):
            GEMINI_DEAD["v"] = True
            GROQ_DEAD_NEDEN["gemini"] = f"istek hatası {r.status_code}: {r.text[:90]}"
            return None
        if r.status_code != 200:
            print("Gemini hata:", r.status_code, r.text[:150])
            return None
        try:
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            res = json.loads(txt)
            return res if isinstance(res, dict) else None
        except Exception as e:
            print("Gemini JSON okunamadı:", e)
            return None
    return None


def groq_zincir(prompt):
    """Modelleri sırayla, her modelde tüm anahtarları dener; kotası biten (model, anahtar) çiftini atlar.
    Hepsi tükenirse (varsa) Gemini yedeğine geçer."""
    global GROQ_DEAD
    groq_modelleri_dogrula()
    coklu = len(GROQ_KEYS) > 1
    for model in GROQ_MODELS:
        for ki, key in enumerate(GROQ_KEYS):
            slot = f"{model}#{ki + 1}" if coklu else model
            if slot in GROQ_DEAD_MODELS:
                continue
            res = groq_call(model, prompt, key, slot)
            if res == "MODEL_HATA":
                for kj in range(len(GROQ_KEYS)):          # model hatası anahtardan bağımsızdır
                    GROQ_DEAD_MODELS.add(f"{model}#{kj + 1}" if coklu else model)
                break
            if res in ("KEY_HATA", "ACCESS_HATA"):
                for other_model in GROQ_MODELS:
                    failed_slot = f"{other_model}#{ki + 1}" if coklu else other_model
                    GROQ_DEAD_MODELS.add(failed_slot)
                    if res == "KEY_HATA":
                        GROQ_DEAD_NEDEN[failed_slot] = (
                            "Groq API anahtarı reddedildi (HTTP 401); secret değerini kontrol edin"
                        )
                    else:
                        GROQ_DEAD_NEDEN[failed_slot] = (
                            "Groq HTTP 403: erişim/ağ izni reddedildi; "
                            "self-hosted runner çıkış IP'sini ve Groq ağ ayarlarını kontrol edin"
                        )
                continue
            if res == "KOTA":
                continue
            if res == "JSON_HATA":
                GROQ_JSON_HATA[slot] = GROQ_JSON_HATA.get(slot, 0) + 1
                if GROQ_JSON_HATA[slot] >= 12:        # sürekli JSON bozuyorsa bugünlük bırak
                    GROQ_DEAD_MODELS.add(slot)
                    GROQ_DEAD_NEDEN[slot] = "sık sık geçersiz JSON üretti (12 kez) — bugünlük bırakıldı"
                continue
            if isinstance(res, dict):
                res["_model"] = model
            return res
    if GEMINI_API_KEY and not GEMINI_DEAD["v"]:
        res = gemini_call(prompt)
        if isinstance(res, dict):
            res["_model"] = "gemini:" + GEMINI_MODEL
            return res
    tum_slotlar = [f"{m}#{i + 1}" if coklu else m for m in GROQ_MODELS for i in range(max(1, len(GROQ_KEYS)))]
    if all(sl in GROQ_DEAD_MODELS for sl in tum_slotlar) and (not GEMINI_API_KEY or GEMINI_DEAD["v"]):
        GROQ_DEAD = True
        print("Tüm yapay zekâ modellerinin/anahtarlarının bugünkü kotası doldu; kalanlar yarına.")
    return None


KATEGORI_KURALI = (
    "KATEGORİLER (aday bilgisayar mühendisliği mezunu):\n"
    "- BOLUM: kabul edilen bölümler arasında Bilgisayar/Yazılım Mühendisliği veya bilişim bölümleri "
    "açıkça sayılıyor ('Bilişim Personeli' kadrosu dahil).\n"
    "- TUM_LISANS: bölüm kısıtı YOK, herhangi bir lisans (4 yıllık) mezunu başvurabiliyor.\n"
    "- ILGISIZ: yalnızca başka bölümler, akademik kadro (öğretim üyesi/görevlisi/araştırma görevlisi), "
    "lise/önlisans/meslek lisesi kadroları (teknisyen, tekniker, hizmetli, şoför...), işçi, iptal/düzeltme ilanı; "
    "öğrencilere yönelik (3./4. sınıf öğrenimi sürenler) ilanlar; yalnızca belirli bir kadroda görev yapmış "
    "kişilere açık yeterlik sınavı / iç terfi ilanları; yüksek lisans veya doktora zorunlu ilanlar. "
    "Bu durumlarda bilgisayar mühendisi lisans mezunu başvuramaz.\n"
    "Bir metinde birden çok kadro varsa bilgisayar mühendisinin başvurabildiği kadroyu esas al.\n"
    "ALES puanı veya yabancı dil puanı (YDS/e-YDS/YÖKDİL) istenmesi ILGISIZ sebebi DEĞİLDİR (adayın bu sınavları var); "
    "bu şartları 'ekSinavDetay' ve 'ekSartlar' alanlarına puanıyla yaz, KPSS alanlarına karıştırma.\n"
)


SEMA = """{
  "kategori": "BOLUM" | "TUM_LISANS" | "ILGISIZ",
  "kanit": "kategoriyi destekleyen METİNDEN birebir kısa alıntı (max 200 karakter)",
  "kurum": string,
  "pozisyon": string,
  "kadroSayisi": number | null,
  "basvuruBaslangic": string | null,
  "basvuruBitis": string | null,
  "sonucTarihi": "sınavın / mülakatın yapılacağı ya da sonuçların açıklanacağı ilk tarih (gg.aa.yyyy), metinde yazmıyorsa null",
  "degerlendirmeSekli": "örn: %100 KPSS | KPSS + sözlü mülakat | KPSS + yazılı sınav | belirtilmemiş",
    "kpssDurumu": "Zorunlu" | "Tercih sebebi" | "Aranmıyor" | "Belirtilmemiş",
  "kpssTuru": "örn: KPSS-P3 en az 70 puan | belirtilmemiş",
  "ekSinav": boolean,
    "ekSinavDetay": "sınav türü ve puan şartı; yoksa Yok veya Belirtilmemiş",
  "gorevYeri": "kadronun görev yapılacak il/ilçe (örn. Ankara / Çankaya); yazmıyorsa 'Belirtilmemiş'",
  "ikametSarti": "Yok" | "Belirtilmemiş" | "Var: <il/ilçe>",
  "ekSartlar": "boy/kilo/yaş sınırı, yabancı dil puanı, ehliyet, deneyim, askerlik vb. yoksa 'Yok'",
  "kisaOzet": "en fazla 2 cümle"
}"""


KIRP_ANAHTAR = re.compile(
    r"KPSS|lisans|mezun|bölüm|mühendis|bilgisayar|bilişim|yazılım|ikamet|oturan|başvuru|"
    r"tarih|sınav|mülakat|puan|yaş|boy|kilo|deneyim|kadro|pozisyon|unvan", re.I)


KIRP_GUCLU = re.compile(
    r"bilgisayar|bilişim|yazılım|mühendis|herhangi bir.{0,30}lisans|lisans mezun|bölümlerinden|"
    r"mezun olmak|KPSS|ikamet|oturan|tecrübe|deneyim", re.I | re.S)


def kirp_metin(metin, limit=3500, bas=900, desenler=None):
    """Groq token tüketimini düşürmek için: ilan başı + önce güçlü, sonra genel anahtar kelime pasajları.
    desenler: [(regex, önce, sonra)] — verilmezse genel ilan desenleri kullanılır."""
    metin = re.sub(r"[ \t]+", " ", metin)
    metin = re.sub(r"\n{2,}", "\n", metin)
    if len(metin) <= limit:
        return metin
    secili = bytearray(len(metin))
    for i in range(min(bas, len(metin))):
        secili[i] = 1
    butce = limit - min(bas, len(metin))
    for rx, once, sonra in (desenler or ((KIRP_GUCLU, 150, 450), (KIRP_ANAHTAR, 100, 250))):
        for m in rx.finditer(metin):
            for i in range(max(0, m.start() - once), min(len(metin), m.end() + sonra)):
                if butce <= 0:
                    break
                if not secili[i]:
                    secili[i] = 1
                    butce -= 1
    parca, bas_i = [], None
    for i, v in enumerate(secili):
        if v and bas_i is None:
            bas_i = i
        elif not v and bas_i is not None:
            parca.append(metin[bas_i:i])
            bas_i = None
    if bas_i is not None:
        parca.append(metin[bas_i:])
    return "\n[...]\n".join(parca)


def _norm(t):
    t = (t or "").replace("İ", "i").replace("I", "ı").lower()
    t = re.sub(r"[\u2010-\u2015\u2212]", "-", t)
    t = re.sub(r"[“”\"'‘’`´*•·]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def kanit_metinde(kanit, metin):
    """LLM'in 'kanıt' alıntısı ilan metninde gerçekten var mı? True/False/None (değerlendirilemez)."""
    parcalar = [p for p in re.split(r"\.\.\.|…|\[\.\.\.\]", str(kanit or "")) if len(_norm(p)) >= 14]
    if not parcalar:
        return None
    mn = _norm(metin)
    return all(_norm(p) in mn for p in parcalar)


def analiz(baslik, metin):
    prompt = ("Aşağıda bir Türkiye kamu personeli alım ilanının tam metni var. Bilgisayar mühendisliği "
              "mezunu bir aday açısından sınıflandır ve bilgileri çıkar. SADECE geçerli JSON döndür.\n"
              + KATEGORI_KURALI +
              "\nKESİN KURALLAR: Metinde yazmayan bilgiyi UYDURMA; yoksa null / 'Belirtilmemiş' yaz. "
              "'kanit' metinden birebir alıntı olmalı. KPSS için zorunlu, tercih sebebi, aranmıyor "
              "ve belirtilmemiş durumlarını ayır; türü ve taban puanı yaz. Ek sınavın türünü ve "
              "varsa puanını belirt. İkamet şartı için 'ikamet', 'oturmak', 'ilinde ikamet eden' "
              "gibi ifadelere bak; şart varsa il/ilçeyi yaz.\n\nJSON ŞEMASI:\n" + SEMA +
              "\n\nBAŞLIK: " + baslik + "\n\nMETİN (ilgili bölümler):\n" + kirp_metin(metin))
    res = groq_zincir(prompt)
    if isinstance(res, dict):
        res["_pv"] = PROMPT_VERSION
        res["_kanit_ok"] = kanit_metinde(res.get("kanit"), metin)
        return res
    return None


AKADEMIK_KURALI = (
    "Aday: Bilgisayar Mühendisliği LİSANS mezunu; ALES ve yabancı dil (YDS) puanı var; henüz yüksek lisans mezunu DEĞİL.\n"
    "KATEGORİLER:\n"
    "- ARS_GOR: ilanda bu adayın başvurabildiği en az bir ARAŞTIRMA GÖREVLİSİ ya da ÖĞRETİM GÖREVLİSİ kadrosu var: "
    "kadronun özel şartı Bilgisayar/Yazılım/Bilişim Sistemleri/Yapay Zekâ mühendisliği (veya 'Bilgisayar Bilimleri') "
    "lisans mezuniyetini kabul ediyor. 'Tezli yüksek lisans yapıyor olmak / öğrencisi olmak' şartı kabul edilebilir "
    "(lisansustuSarti alanına yaz).\n"
    "- ILGISIZ: bilgisayar alanında arş. gör./öğr. gör. kadrosu yok; ya da kadro yalnız başka bölümlere açık; ya da "
    "yüksek lisans/doktora MEZUNU olmak zorunlu (ör. 'tezli yüksek lisans mezunu olmak', 'doktora yapmış olmak'); "
    "ya da yalnız öğretim üyesi (Prof., Doç., Dr. Öğr. Üyesi) kadrosu var; iptal/düzeltme ilanı.\n"
    "Birden çok uygun kadro varsa hepsini 'pozisyon' alanında kısaca say (unvan — bölüm/birim).\n"
    "Tablolarda sütun başlıklarına dikkat et: 'SAY/70', '70 (SAY)' ALES şartıdır; yanındaki 50/55/70 gibi sayı "
    "genellikle yabancı dil puanıdır; 'Muaf' yabancı dil muafiyetidir.\n"
)

AKADEMIK_SEMA = """{
  "kategori": "ARS_GOR" | "ILGISIZ",
  "kanit": "uygun kadronun özel şartından METİNDEN birebir kısa alıntı (max 200 karakter)",
  "kurum": string,
  "pozisyon": "örn: Araştırma Görevlisi — Bilgisayar Mühendisliği Bölümü",
  "kadroSayisi": number | null,
  "basvuruBaslangic": string | null,
  "basvuruBitis": string | null,
  "sonucTarihi": "sınavın / mülakatın yapılacağı ya da sonuçların açıklanacağı ilk tarih (gg.aa.yyyy), metinde yazmıyorsa null",
  "alesSarti": "örn: SAY 70 | Muaf | Belirtilmemiş",
  "yabanciDilSarti": "örn: YDS/e-YDS/YÖKDİL en az 50 | Muaf | Belirtilmemiş",
  "lisansustuSarti": "örn: Bilgisayar Mühendisliği ABD'de tezli yüksek lisans yapıyor olmak | Yok | Belirtilmemiş",
  "degerlendirmeSekli": "örn: Ön değerlendirme (ALES %30, lisans notu %30, yabancı dil %10) + giriş sınavı | belirtilmemiş",
  "gorevYeri": "il/ilçe; yazmıyorsa 'Belirtilmemiş'",
  "ekSartlar": "diğer özel şartlar (alan, deneyim, ortalama vb.); yoksa 'Yok'",
  "kisaOzet": "en fazla 2 cümle"
}"""

KIRP_AKADEMIK_GUCLU = re.compile(r"bilgisayar|yazılım|bilişim|yapay\s+zek", re.I)
KIRP_AKADEMIK_ANAHTAR = re.compile(r"başvuru|son\s+gün|tarih|ALES|yabancı\s+dil|YDS|YÖKDİL|ön\s+değerlendirme|"
                                   r"giriş\s+sınavı", re.I)


def analiz_akademik(baslik, metin):
    """Akademik ilanı birinci profil (bilgisayar mühendisi, ALES/YDS'li) açısından okur: ARS_GOR | ILGISIZ."""
    prompt = ("Aşağıda bir Türkiye üniversitesi/yükseköğretim kurumu öğretim elemanı alım ilanı var. Adayın başvurabileceği "
              "araştırma/öğretim görevlisi kadrosunu bul ve bilgileri çıkar. SADECE geçerli JSON döndür.\n"
              + AKADEMIK_KURALI +
              "\nKESİN KURALLAR: Metinde yazmayan bilgiyi UYDURMA; yoksa null / 'Belirtilmemiş' yaz. "
              "'kanit' metinden birebir alıntı olmalı. Bilgileri UYGUN kadronun satırından al.\n\nJSON ŞEMASI:\n"
              + AKADEMIK_SEMA + "\n\nBAŞLIK: " + baslik + "\n\nMETİN (ilgili bölümler):\n"
              + kirp_metin(metin, limit=5000, bas=900,
                           desenler=((KIRP_AKADEMIK_GUCLU, 400, 700), (KIRP_AKADEMIK_ANAHTAR, 80, 220))))
    res = groq_zincir(prompt)
    if isinstance(res, dict):
        if res.get("kategori") not in ("ARS_GOR", "ILGISIZ"):
            res["kategori"] = "ILGISIZ"
        res["_pv"] = ARSGOR_VERSION
        res["_kanit_ok"] = kanit_metinde(res.get("kanit"), metin)
        # kart/birleştirme kodu genel alanları bekler: KPSS akademik kadroda aranmaz
        res.setdefault("kpssDurumu", "Aranmıyor")
        res.setdefault("ikametSarti", "Yok")
        return res
    return None


KATEGORI2_KURALI = (
    "KATEGORİLER (aday: ÖNLİSANS mezunu, anestezi alanı; ayrıca işitme engelli, EKPSS'si var):\n"
    "- ENGELLI_KADRO: ilan engelli adaylara özel VEYA ilanda engelli kadrosu/kontenjanı (EKPSS) ayrıca belirtilmiş; "
    "eğitim düzeyi önlisans, lise veya ilkokul/ortaokul olabilir (önlisans mezunu başvurabilir). Sürekli işçi, memur, "
    "sözleşmeli personel, hepsi dahil.\n"
    "- ANESTEZI_SAGLIK: anestezi teknikeri/teknisyeni veya önlisans düzeyi sağlık/tıbbi hizmetler kadrosu "
    "(engelli kontenjanı yoksa).\n"
    "- ONLISANS: önlisans mezunlarının başvurabildiği genel kadro (memur, sözleşmeli, tekniker, büro, VHKİ...), "
    "engelli kontenjanı yok.\n"
    "- ILGISIZ: yalnız lisans/yüksek lisans/doktora şartı, akademik kadro, belirli mesleklere kapalı (öğretmen, hâkim...), "
    "sağlık dışı özel meslek ya da önlisans mezununun başvuramadığı, iptal/düzeltme ilanı.\n"
    "Bir metinde birden çok kadro varsa önlisans/engelli adayın başvurabildiği kadroyu esas al; "
    "engelli kadrosu varsa ENGELLI_KADRO seç.\n"
    "PROGRAM KONTROLÜ: Aday yalnızca ANESTEZİ önlisans programı mezunudur. İlan belirli önlisans programlarını sayıyorsa "
    "(muhasebe, ağız ve diş sağlığı, ameliyathane hizmetleri, büro yönetimi...) ve anestezi bunların arasında DEĞİLSE "
    "'bolumUygun' alanına 'Hayır (yalnız: ...)' yaz ve kategori ILGISIZ olsun; 'herhangi bir önlisans' deniyorsa "
    "'Evet (herhangi önlisans)'; anestezi açıkça sayılıyorsa 'Evet (anestezi programı sayılıyor)'. "
    "Engelli kadrosu (EKPSS) varsa program kontrolü gevşektir: program belirtilmemişse 'Belirtilmemiş' yaz.\n"
)

SEMA2 = """{
  "kategori": "ENGELLI_KADRO" | "ANESTEZI_SAGLIK" | "ONLISANS" | "ILGISIZ",
  "kanit": "kategoriyi destekleyen METİNDEN birebir kısa alıntı (max 200 karakter)",
  "kurum": string,
  "pozisyon": string,
  "kadroSayisi": number | null,
  "bolumUygun": "Evet (herhangi önlisans) | Evet (anestezi programı sayılıyor) | Hayır (yalnız: <kabul edilen programlar>) | Belirtilmemiş",
  "engelliBilgi": "engelli kadro sayısı, engel derecesi/grubu (örn. %40 ve üzeri, işitme) ve EKPSS şartı; yoksa Yok",
  "basvuruBaslangic": string | null,
  "basvuruBitis": string | null,
  "sonucTarihi": "sınavın / mülakatın yapılacağı ya da sonuçların açıklanacağı ilk tarih (gg.aa.yyyy), metinde yazmıyorsa null",
  "degerlendirmeSekli": "örn: %100 KPSS | EKPSS | KPSS + sözlü mülakat | kura | belirtilmemiş",
  "kpssDurumu": "Zorunlu" | "Tercih sebebi" | "Aranmıyor" | "Belirtilmemiş",
  "kpssTuru": "örn: KPSS-B grubu en az 60 puan | EKPSS | belirtilmemiş",
  "ekSinav": boolean,
  "ekSinavDetay": "sınav türü ve puan şartı; yoksa Yok veya Belirtilmemiş",
  "gorevYeri": "kadronun görev yapılacak il/ilçe (örn. Ankara / Çankaya); yazmıyorsa 'Belirtilmemiş'",
  "ikametSarti": "Yok" | "Belirtilmemiş" | "Var: <il/ilçe>",
  "ekSartlar": "yaş sınırı, sağlık şartı, ehliyet, deneyim, askerlik vb. yoksa 'Yok'",
  "kisaOzet": "en fazla 2 cümle"
}"""


def analiz2(baslik, metin):
    prompt = ("Aşağıda bir Türkiye kamu personeli alım ilanının tam metni var. Önlisans mezunu, engelli (işitme) "
              "bir aday açısından sınıflandır ve bilgileri çıkar. SADECE geçerli JSON döndür.\n"
              + KATEGORI2_KURALI +
              "\nKESİN KURALLAR: Metinde yazmayan bilgiyi UYDURMA; yoksa null / 'Belirtilmemiş' yaz. "
              "'kanit' metinden birebir alıntı olmalı. Engelli kadrosu/kontenjanını ve istenen engel derecesini "
              "özellikle ara. KPSS/EKPSS durumunu ve taban puanı yaz. İkamet şartı için 'ikamet', 'oturmak' "
              "ifadelerine bak.\n\nJSON ŞEMASI:\n" + SEMA2 +
              "\n\nBAŞLIK: " + baslik + "\n\nMETİN (ilgili bölümler):\n" + kirp_metin(metin))
    res = groq_zincir(prompt)
    if isinstance(res, dict) and res.get("kategori") in ("ENGELLI_KADRO", "ANESTEZI_SAGLIK", "ONLISANS", "ILGISIZ"):
        res["_pv"] = P2_VERSION
        res["_kanit_ok"] = kanit_metinde(res.get("kanit"), metin)
        return res
    return None


def _puan_esikleri(metin):
    """Metindeki puan eşiklerini (40-100) çıkarır -> [(deger, ekpss_mi)]. 'P93' gibi tür kodları, '%70' gibi oranlar,
    yıl ve tarihler sayılmaz."""
    out = []
    for m in re.finditer(r"(?<![\d.,])(\d{2,3})(?:[.,]\d+)?(?!\d)", metin):
        v = int(m.group(1))
        if not 40 <= v <= 100:
            continue
        once = metin[max(0, m.start() - 40):m.start()].lower()
        sonra = metin[m.end():m.end() + 25].lower()
        if once.rstrip(" -–:").endswith(("p", "%")):
            continue
        if (re.search(r"en az|asgari|minimum|taban|alt sınır|puan\w*\s*[:=]?\s*$", once)
                or re.match(r"\s*(?:puan|ve\s+(?:üzeri|üstü|yukarı))", sonra)):
            out.append((v, "ekpss" in once[-25:]))
    return out


def profil2_kontrol(a, profile=None):
    """İkinci profil puan kontrolü -> (gizleme_nedeni | None, puan_notu, uyari).
    Yalnız ilanda açıkça yazan en düşük puan eşiğine bakılır; eşik yoksa elenmez."""
    profile = profile or PROFIL2
    kp, ek = profile["kpss_onlisans"], profile["ekpss"]
    metin = " ; ".join(str(a.get(x) or "") for x in ("kpssTuru", "degerlendirmeSekli", "engelliBilgi"))
    esikler = _puan_esikleri(metin)
    kp_l = [v for v, e in esikler if not e]
    ek_l = [v for v, e in esikler if e]
    engelli = a.get("kategori") == "ENGELLI_KADRO"
    uyari = ""
    if re.search(r"P\s*-?\s*94", metin) and not re.search(r"P\s*-?\s*93|ekpss", metin, re.I):
        uyari = "ortaöğretim (P94) puanı isteniyor — önlisans mezunu başvurabilir mi kontrol et"
    if not esikler:
        return None, "", uyari
    kp_ok = bool(kp_l) and min(kp_l) <= kp
    ek_ok = bool(ek_l) and min(ek_l) <= ek
    if engelli:                                     # engelli kadroda EKPSS (62) ya da KPSS önlisans (66) ile başvurulabilir
        if kp_ok or ek_ok:
            return None, (f"puanın yeterli: EKPSS {ek} ≥ {min(ek_l)}" if ek_ok else
                          f"puanın yeterli: KPSS {kp} ≥ {min(kp_l)}"), uyari
        parca = []
        if ek_l:
            parca.append(f"EKPSS puanın ({ek}) yetmez — en az {min(ek_l)} isteniyor")
        if kp_l:
            parca.append(f"KPSS önlisans puanın ({kp}) yetmez — en az {min(kp_l)} isteniyor")
        return " · ".join(parca), "", uyari
    if kp_l and not kp_ok:
        return f"KPSS önlisans puanın ({kp}) yetmez — en az {min(kp_l)} isteniyor", "", uyari
    if ek_l and not kp_l and not ek_ok:
        return f"EKPSS puanın ({ek}) yetmez — en az {min(ek_l)} isteniyor", "", uyari
    if kp_ok:
        return None, f"puanın yeterli: KPSS {kp} ≥ {min(kp_l)}", uyari
    return None, (f"puanın yeterli: EKPSS {ek} ≥ {min(ek_l)}" if ek_ok else ""), uyari


def dogrula2(an, baslik=""):
    """İkinci profil: LLM 'uygun' demiş ama kurallara aykırıysa gerekçeyle döner (yoksa None)."""
    poz = poz_adi(an) or baslik or ""
    metin = " ".join(str(an.get(x) or "") for x in ("kanit", "kisaOzet", "ekSartlar", "ekSinavDetay"))
    if AKADEMIK_BASLIK.search(poz) or AKADEMIK_BASLIK.search(baslik or ""):
        return "akademik kadro"
    if re.search(r"bilirkişi|tercüman", poz + " " + (baslik or ""), re.I):
        return "bilirkişi/tercüman listesi (iş alımı değil)"
    if OGRENCI_SARTI.search(metin):
        return "öğrenciye yönelik ilan"
    if IC_TERFI.search(metin):
        return "iç terfi / görevde yükselme sınavı"
    if re.search(r"\(\s*erkek\s*\)|yalnızca erkek|sadece erkek", f"{poz} {baslik or ''}", re.I):
        return "yalnız erkek adaylara açık"
    if str(an.get("bolumUygun") or "").strip().lower().startswith("hayır"):
        return "önlisans programı uymuyor — " + str(an.get("bolumUygun"))[:90]
    return None


def denetle_ilan(baslik, metin):
    """Bağımsız ikinci okuma: ilan A (bilgisayar müh. lisans) veya B (önlisans anestezi / engelli kadro) için uygun mu?"""
    prompt = ("Aşağıda bir Türkiye kamu personeli alım ilanının metni var. İki aday için ayrı ayrı değerlendir. "
              "A: bilgisayar mühendisliği lisans mezunu (ilan bilgisayar/yazılım/bilişim mühendisliğini açıkça kabul ediyor "
              "VEYA herhangi bir lisans mezununa açık). B: anestezi önlisans mezunu engelli bir kadın aday (ilan engelli "
              "kadrosu/kontenjanı içeriyor VEYA önlisans mezununa açık ve anestezi programı dışlanmıyor). "
              "Akademik kadro, iptal ilanı, iç terfi, yalnız başka bölümler = uygun DEĞİL. Emin değilsen false yaz. "
              'SADECE JSON döndür: {"A": true|false, "B": true|false, "neden": "tek cümle, metinden alıntıyla"}\n\n'
              f"BAŞLIK: {baslik}\n\nMETİN:\n{kirp_metin(metin, limit=2500)}")
    res = None
    kaynak = "groq"
    if GEMINI_API_KEY and not GEMINI_DEAD["v"]:
        res, kaynak = gemini_call(prompt), "gemini"
    if not isinstance(res, dict):
        res, kaynak = groq_zincir(prompt), "groq"
    return (res, kaynak) if isinstance(res, dict) and ("A" in res or "B" in res) else (None, kaynak)


def ikinci_goz(havuz_eleme, havuz_ilgisiz, her_biri=12):
    """Elenen ilanlardan örnek alıp başka bir model/sağlayıcıya yeniden okutur. {'n','supheli','saglayici'}"""
    import random
    rnd = random.Random(TODAY)
    ornek = (rnd.sample(havuz_eleme, min(her_biri, len(havuz_eleme)))
             + rnd.sample(havuz_ilgisiz, min(her_biri, len(havuz_ilgisiz))))
    sonuc = {"n": 0, "supheli": [], "saglayici": set(), "yapilamadi": 0}
    for it in ornek:
        if zaman_doldu() or (GROQ_DEAD and (not GEMINI_API_KEY or GEMINI_DEAD["v"])):
            sonuc["yapilamadi"] += 1
            continue
        res, sag = denetle_ilan(it["baslik"], it["metin"])
        if not res:
            sonuc["yapilamadi"] += 1
            continue
        sonuc["n"] += 1
        sonuc["saglayici"].add(sag)
        if res.get("A") is True or res.get("B") is True:
            kim = "+".join(x for x in ("A" if res.get("A") is True else "", "B" if res.get("B") is True else "") if x)
            sonuc["supheli"].append({"kaynak": it["kaynak"], "baslik": it["baslik"][:150], "link": it["link"],
                                     "neden": f"1. okuma: {it['karar']} → 2. okuma ({sag}): profil {kim} için uygun "
                                              f"olabilir — {str(res.get('neden') or '')[:160]}"})
        time.sleep(GROQ_SLEEP_SEC)
    sonuc["saglayici"] = ", ".join(sorted(sonuc["saglayici"])) or "—"
    return sonuc


def oncelik2(baslik, metin):
    t = f"{baslik} {metin[:3000]}"
    if re.search(r"engelli|ekpss", t, re.I):
        return 0
    if re.search(r"anestezi|sağlık\s+teknik|tıbbi", t, re.I):
        return 1
    return 2


# ---------------- ÜÇÜNCÜ PROFİL (ortaöğretim · usta / mekanik) ----------------
def kategori3_kurali(profile=None):
    """Üçüncü profilin sınıflandırma kuralı; adayın belgeleri ve sağlık dalı profilden okunur."""
    profile = profile or PROFIL3
    belgeler = "; ".join(profile.get("belgeler") or []) or "belirtilmemiş"
    dal = profile.get("saglik_dali") or "BİLİNMİYOR (dal şartı varsa 'Kontrol' yaz)"
    return (
        f"ADAY: ortaöğretim mezunu (Sağlık Meslek Lisesi; dalı: {dal}). Önlisans/lisans mezunu DEĞİL. Engelli DEĞİL.\n"
        f"Belgeleri: {belgeler}. Uzmanlığı: {profile.get('uzmanlik') or 'oto tamir'}.\n"
        "MYK Seviye 4 belgesi aynı meslekte Seviye 1, 2 ve 3 isteyen şartları da karşılar; ustalık belgesi kalfalık "
        "belgesi isteyen şartı da karşılar.\n"
        "KATEGORİLER:\n"
        "- USTA_MEKANIK: araç / iş makinesi bakım-onarım işi: oto tamircisi, otomotiv mekanikeri/mekanikçisi, oto "
        "lastikçi / lastik tamircisi, rot-balans ustası, oto bakım-onarımcısı, ağır vasıta / iş makinesi / dizel motor "
        "tamircisi, araç bakım işçisi, motorlu araçlar teknisyeni, atölye ustası vb. Ustalık/kalfalık belgesi, MYK "
        "mesleki yeterlilik belgesi ya da meslek lisesinin motorlu araçlar alanı istenebilir.\n"
        "- SAGLIK_LISE: ortaöğretim (lise) düzeyi sağlık kadrosu: sağlık teknisyeni, acil tıp teknisyeni (ATT), "
        "hemşire yardımcısı / sağlık bakım teknisyeni, ebe yardımcısı, tıbbi sekreter, hasta bakım/kabul vb.\n"
        "- ORTAOGRETIM: ortaöğretim (lise) ya da daha düşük eğitimli adaylara açık diğer kadrolar: memur (KPSS P94), "
        "sürekli/geçici işçi, şoför, destek personeli, temizlik, park-bahçe, güvenlik, bekçi, büro vb.; özel meslek "
        "belgesi şartı yok ya da adayın belgeleri yetiyor.\n"
        "- ILGISIZ: yalnız önlisans/lisans/lisansüstü mezunlarına açık; adayın karşılamadığı belirli bir meslek "
        "belgesi/alan şartı (ör. elektrikçi, kaynakçı, aşçı ustalık belgesi); ilan YALNIZ engelli, eski hükümlü, "
        "terör mağduru vb. özel bir gruba açık; akademik kadro; iptal/düzeltme; iç terfi / görevde yükselme.\n"
        "Bir metinde birden çok kadro varsa adayın başvurabildiği EN UYGUN kadroyu esas al (önce USTA_MEKANIK, sonra "
        "SAGLIK_LISE, sonra ORTAOGRETIM) ve bilgileri o kadronun satırından al.\n"
        "BELGE KONTROLÜ ('belgeUygun'): ilan meslek belgesi / ustalık / MYK / meslek lisesi alanı istiyorsa: adayın "
        "belgeleri karşılıyorsa 'Evet (<hangi belge>)'; emin değilsen (belge türü yazmıyor, 'ilgili alanda belge') "
        "'Kontrol (<neden>)'; başka bir mesleğin belgesi/alanı isteniyorsa 'Hayır (yalnız: <istenen>)'. Belge şartı "
        "yoksa 'Şart yok'.\n"
        "EĞİTİM KONTROLÜ ('egitimUygun'): ortaöğretim mezunu başvurabiliyorsa 'Evet'; yalnız önlisans/lisans ise "
        "'Hayır (<istenen>)'; belirli bir lise bölümü/dalı isteniyorsa ve aday belgeleriyle karşılamıyorsa "
        "'Kontrol (<istenen bölüm>)'.\n"
    )


SEMA3 = """{
  "kategori": "USTA_MEKANIK" | "SAGLIK_LISE" | "ORTAOGRETIM" | "ILGISIZ",
  "kanit": "kategoriyi destekleyen METİNDEN birebir kısa alıntı (max 200 karakter)",
  "kurum": string,
  "pozisyon": string,
  "kadroSayisi": number | null,
  "egitimSarti": "örn: Ortaöğretim (lise ve dengi) | En az ilkokul | Önlisans | Lisans | Belirtilmemiş",
  "egitimUygun": "Evet | Kontrol (<neden>) | Hayır (<istenen>)",
  "belgeSarti": "istenen meslek belgesi / ustalık / MYK / lise alanı şartı; yoksa Yok",
  "belgeUygun": "Evet (<belge>) | Kontrol (<neden>) | Hayır (yalnız: <istenen>) | Şart yok",
  "ozelKontenjan": "Yok | Engelli | Eski hükümlü | Terör mağduru | ... (ilan YALNIZ bu gruba açıksa yaz)",
  "cinsiyetSarti": "Yok" | "Erkek" | "Kadın",
  "yasSarti": "örn: 18-35 yaş | 35 yaşından gün almamış | Yok",
  "deneyimSarti": "örn: en az 3 yıl rot-balans deneyimi | tercihen 2 yıl | Yok",
  "basvuruBaslangic": string | null,
  "basvuruBitis": string | null,
  "sonucTarihi": "sınavın / mülakatın / kuranın yapılacağı ya da sonuçların açıklanacağı ilk tarih (gg.aa.yyyy), yazmıyorsa null",
  "degerlendirmeSekli": "örn: noter kurası + uygulamalı sınav | %100 KPSS | sözlü mülakat | belirtilmemiş",
  "kpssDurumu": "Zorunlu" | "Tercih sebebi" | "Aranmıyor" | "Belirtilmemiş",
  "kpssTuru": "örn: KPSS-P94 en az 60 puan | Aranmıyor | belirtilmemiş",
  "ekSinav": boolean,
  "ekSinavDetay": "uygulamalı / sözlü sınav türü; yoksa Yok",
  "gorevYeri": "kadronun görev yapılacak il/ilçe (örn. Ankara / Keçiören); yazmıyorsa 'Belirtilmemiş'",
  "ikametSarti": "Yok" | "Belirtilmemiş" | "Var: <il/ilçe>" | "Tercih sebebi: <il/ilçe>",
  "ekSartlar": "ehliyet, askerlik, sağlık şartı, vardiya vb.; yoksa 'Yok'",
  "kisaOzet": "en fazla 2 cümle"
}"""

KIRP3_GUCLU = re.compile(P3_USTA.pattern + "|" + P3_SAGLIK.pattern
                         + r"|ortaöğretim|lise|mezun|belge|meslek\s+adı|müracaat\s+koşul", re.I)


def analiz3(baslik, metin, profile=None):
    prompt = ("Aşağıda bir Türkiye kamu personeli / kamu işçisi alım ilanının metni var. Aşağıdaki aday açısından "
              "sınıflandır ve bilgileri çıkar. SADECE geçerli JSON döndür.\n"
              + kategori3_kurali(profile) +
              "\nKESİN KURALLAR: Metinde yazmayan bilgiyi UYDURMA; yoksa null / 'Belirtilmemiş' yaz. 'kanit' metinden "
              "birebir alıntı olmalı. Belge, eğitim, yaş, cinsiyet ve deneyim şartlarını ilgili alanlara ayrı ayrı yaz. "
              "'(Kadın/Erkek)' ya da cinsiyet yazmıyorsa cinsiyetSarti 'Yok'. İkamet şartı için 'ikamet', 'oturmak' "
              "ifadelerine bak; yalnız 'tercih sebebi' ise öyle yaz.\n\nJSON ŞEMASI:\n" + SEMA3 +
              "\n\nBAŞLIK: " + baslik + "\n\nMETİN (ilgili bölümler):\n"
              + kirp_metin(metin, limit=4000, bas=900, desenler=((KIRP3_GUCLU, 150, 450), (KIRP_ANAHTAR, 100, 250))))
    res = groq_zincir(prompt)
    if isinstance(res, dict) and res.get("kategori") in P3_KATEGORILER + ("ILGISIZ",):
        res["_pv"] = P3_VERSION
        res["_kanit_ok"] = kanit_metinde(res.get("kanit"), metin)
        return res
    return None


def _yas_araligi(s):
    """'18-35 yaş', '35 yaşından gün almamış', '18 yaşını tamamlamış' -> (en_az, en_cok); bilinmeyen uç None."""
    s = str(s or "")
    m = re.search(r"(\d{2})\s*[-–]\s*(\d{2})\s*yaş", s, re.I)
    if m:
        return int(m.group(1)), int(m.group(2))
    en_az = en_cok = None
    m = re.search(r"(\d{2})\s*(?:\([^)]*\)\s*)?yaş\w*\s+(?:\w+\s+){0,2}?(?:almamış|doldurmamış|aşmamış|büyük\s+olmamak)"
                  r"|en\s+fazla\s+(\d{2})\s*yaş", s, re.I)
    if m:
        en_cok = int(m.group(1) or m.group(2))
    m = re.search(r"(\d{2})\s*(?:\([^)]*\)\s*)?yaş\w*\s+(?:\w+\s+){0,1}?(?:tamamlamış|doldurmuş|bitirmiş)"
                  r"|en\s+az\s+(\d{2})\s*yaş", s, re.I)
    if m:
        en_az = int(m.group(1) or m.group(2))
    return en_az, en_cok


def _deneyim_yili(s):
    """Zorunlu deneyim yılı (tercih sebebi / 'tercihen' sayılmaz); yoksa 0."""
    s = str(s or "")
    if re.search(r"tercih", s, re.I):
        return 0
    m = re.search(r"(\d+)\s*(?:\([^)]*\)\s*)?yıl", s, re.I)
    return int(m.group(1)) if m else 0


def profil3_kontrol(a, profile=None):
    """Üçüncü profil şart kontrolü -> (gizleme_nedeni | None, olumlu_not, uyari, etiketler).
    Profilde boş (null) bırakılan bilgi (yaş, puan, deneyim, cinsiyet, ikamet ili) ilanı gizlemez; şart kartta yazar."""
    profile = profile or PROFIL3
    etiketler, uyari, notu = [], [], ""
    # KPSS (ortaöğretim P94) puan eşiği
    kp = profile.get("kpss_ortaogretim")
    esikler = [v for v, ekpss in _puan_esikleri(str(a.get("kpssTuru") or "")) if not ekpss]
    if profile.get("kpss_yok"):
        durum = str(a.get("kpssDurumu") or "").strip().lower()
        if durum.startswith("zorunlu") or (esikler and not durum.startswith(("tercih", "aranmıyor"))):
            return "KPSS şartı var (KPSS puanın yok)", "", "", []
        if durum.startswith("tercih"):
            etiketler.append("KPSS tercih sebebi (zorunlu değil)")
    elif esikler:
        if isinstance(kp, (int, float)):
            if min(esikler) > kp:
                return f"KPSS puanın ({kp:g}) yetmez — en az {min(esikler)} isteniyor", "", "", []
            notu = f"puanın yeterli: KPSS {kp:g} ≥ {min(esikler)}"
        else:
            etiketler.append(f"KPSS en az {min(esikler)} isteniyor")
    # yaş
    en_az, en_cok = _yas_araligi(a.get("yasSarti"))
    yas = profile.get("yas")
    if isinstance(yas, (int, float)):
        if en_cok and yas >= en_cok:
            return f"yaş sınırı: {en_cok} yaşından küçük olmak gerekiyor", "", "", []
        if en_az and yas < en_az:
            return f"yaş sınırı: en az {en_az} yaş", "", "", []
    elif en_az or en_cok:
        etiketler.append("yaş: " + str(a.get("yasSarti"))[:60])
    # cinsiyet
    cins = str(profile.get("cinsiyet") or "").strip().lower()
    istenen = str(a.get("cinsiyetSarti") or "").strip().lower()
    poz = f"{poz_adi(a)} {a.get('_baslik') or ''}"
    if not istenen.startswith(("erkek", "kadın")):
        if re.search(r"\(\s*erkek\s*\)|yalnızca\s+erkek|sadece\s+erkek", poz, re.I):
            istenen = "erkek"
        elif re.search(r"\(\s*kadın\s*\)|yalnızca\s+kadın|sadece\s+kadın", poz, re.I):
            istenen = "kadın"
    if istenen.startswith(("erkek", "kadın")):
        istenen = istenen.split()[0]
        if cins and not cins.startswith(istenen):
            return f"yalnız {istenen} adaylara açık", "", "", []
        if not cins:
            etiketler.append(f"yalnız {istenen} adaylar")
    # deneyim
    ty = _deneyim_yili(a.get("deneyimSarti"))
    deneyim = profile.get("tecrube_yil")
    if ty:
        if isinstance(deneyim, (int, float)) and ty > deneyim:
            return f"{ty}+ yıl deneyim şartı (sende {deneyim:g} yıl)", "", "", []
        etiketler.append(f"{ty}+ yıl deneyim isteniyor")
    # ikamet
    ikamet = str(a.get("ikametSarti") or "")
    il = _tr_kucuk(profile.get("ikamet_il") or "")
    if il and ikamet.startswith("Var") and il not in _tr_kucuk(ikamet):
        return f"ikamet şartı ({ikamet[4:].strip()[:40]})", "", "", []
    tercih = profile.get("tercih_il")
    if p3_yakin(a, profile):
        etiketler.insert(0, ("pin", f"{tercih}: evine yakın"))
    elif tercih and not il and ikamet.startswith("Var"):
        etiketler.append(("pin", f"ikamet şartı: {ikamet[4:].strip()[:40]} (taşınman gerekir)"))
    # belge / eğitim belirsizliği: gizlenmez, uyarı olur
    for alan, ad in (("belgeUygun", "belge şartı"), ("egitimUygun", "eğitim/bölüm şartı")):
        d = str(a.get(alan) or "").strip()
        if d.lower().startswith("kontrol"):
            uyari.append(f"{ad}: {d[:90]}")
    if not notu and str(a.get("belgeUygun") or "").strip().lower().startswith("evet"):
        notu = "belgen uyuyor: " + str(a.get("belgeUygun"))[:80]
    return None, notu, " · ".join(uyari), etiketler


def p3_yakin(a, profile=None):
    """İlan, profilin tercih ettiği ilde mi (görev yeri, bulunan il ya da ikamet şartı)?"""
    tercih = _tr_kucuk((profile or PROFIL3).get("tercih_il") or "")
    if not tercih:
        return False
    return tercih in _tr_kucuk(" ".join(str(a.get(x) or "") for x in ("_il", "gorevYeri", "ikametSarti")))


def dogrula3(an, baslik=""):
    """Üçüncü profil: LLM 'uygun' demiş ama kurallara aykırıysa gerekçeyle döner (yoksa None)."""
    poz = poz_adi(an) or baslik or ""
    metin = " ".join(str(an.get(x) or "") for x in ("kanit", "kisaOzet", "ekSartlar", "ekSinavDetay"))
    if AKADEMIK_BASLIK.search(poz) or AKADEMIK_BASLIK.search(baslik or ""):
        return "akademik kadro"
    if re.search(r"bilirkişi|tercüman", f"{poz} {baslik or ''}", re.I):
        return "bilirkişi/tercüman listesi (iş alımı değil)"
    if OGRENCI_SARTI.search(metin):
        return "öğrenciye yönelik ilan"
    if IC_TERFI.search(metin):
        return "iç terfi / görevde yükselme sınavı"
    kont = str(an.get("ozelKontenjan") or "").strip()
    if kont and not kont.lower().startswith(("yok", "belirtilmemiş", "none", "null", "-", "genel", "hayır")):
        return f"yalnız özel gruba açık ({kont[:60]})"
    for alan, ad in (("egitimUygun", "eğitim şartı uymuyor"), ("belgeUygun", "belge şartı uymuyor")):
        d = str(an.get(alan) or "").strip()
        if d.lower().startswith("hayır"):
            return f"{ad} — {d[:90]}"
    return None


def oncelik3(baslik, metin):
    t = f"{baslik} {metin[:3000]}"
    if P3_UZMAN.search(t):
        return 0
    if P3_USTA.search(t):
        return 1
    if P3_SAGLIK.search(t):
        return 2
    return 3


# ---------------- RAPOR ----------------
E = lambda x: htmllib.escape(str(x)) if x not in (None, "") else ""


def poz_adi(a):
    """'Belirtilmemiş' gibi boş değerler başlık yerine geçmesin."""
    p = str(a.get("pozisyon") or "").strip()
    return "" if (p.lower() in ("", "belirtilmemiş", "belirtilmedi", "yok", "null", "none", "başvur", "başvuru", "ilan",
                                "duyuru") or len(p) < 4) else p


_ILLER = ("Adana Adıyaman Afyonkarahisar Ağrı Aksaray Amasya Ankara Antalya Ardahan Artvin Aydın Balıkesir Bartın Batman "
          "Bayburt Bilecik Bingöl Bitlis Bolu Burdur Bursa Çanakkale Çankırı Çorum Denizli Diyarbakır Düzce Edirne Elazığ "
          "Erzincan Erzurum Eskişehir Gaziantep Giresun Gümüşhane Hakkari Hatay Iğdır Isparta İstanbul İzmir Kahramanmaraş "
          "Karabük Karaman Kars Kastamonu Kayseri Kilis Kırıkkale Kırklareli Kırşehir Kocaeli Konya Kütahya Malatya Manisa "
          "Mardin Mersin Muğla Muş Nevşehir Niğde Ordu Osmaniye Rize Sakarya Samsun Şanlıurfa Siirt Sinop Sivas Şırnak "
          "Tekirdağ Tokat Trabzon Tunceli Uşak Van Yalova Yozgat Zonguldak").split()
def _tr_kucuk(s):
    return str(s or "").replace("İ", "i").replace("I", "ı").lower()


_IL_ADLARI = {_tr_kucuk(i): i for i in _ILLER}
_IL_ADLARI.update({"urfa": "Şanlıurfa", "antep": "Gaziantep", "maraş": "Kahramanmaraş", "k.maraş": "Kahramanmaraş",
                   "içel": "Mersin", "afyon": "Afyonkarahisar"})
_IL_DESEN = re.compile(r"(?<![\wçğıöşü])(" + "|".join(sorted(map(re.escape, _IL_ADLARI), key=len, reverse=True))
                       + r")(?![a-zçğıöşü]{5,})", re.I)
# Ek tolerans: en fazla 4 harflik ek (Ankara'da, Konya'nın); "Aydınlatma" gibi uzun devamlar eşleşmez.


def il_bul(*parcalar, en_cok=2):
    """İlan başlığı/kurumu/görev yerinden il adlarını çıkarır (sırayla ilk bulunanlar). Bulunamazsa ''.
    Önce kesin alanlar (görev yeri, kurum, başlık), sonra isteğe bağlı kalabalık metin (ilk parça sonuç vermezse)."""
    bulunan = []
    for p in parcalar:
        for m in _IL_DESEN.finditer(_tr_kucuk(p)):
            il = _IL_ADLARI.get(m.group(1))
            if il and il not in bulunan:
                bulunan.append(il)
        if bulunan:
            break
    return " · ".join(bulunan[:en_cok])


def kanit_yok(an):
    k = str(an.get("kanit") or "").strip().strip("“”\"'").lower()
    return k in ("", "belirtilmemiş", "belirtilmedi", "yok", "null", "none") or len(k) < 12


def card_html(a):
    I = report_ui.ic
    ikamet = a.get("ikametSarti") or "Belirtilmemiş"
    ikamet_var = str(ikamet).startswith("Var")
    ek = a.get("ekSartlar") or "Yok"
    ek_var = str(ek).strip().lower() != "yok"
    ek_html = f'<div class="warn">{I("alert")}<span>Ek şart: {E(ek)}</span></div>' if ek_var else ""
    ek_sinav = a.get("ekSinavDetay") or ("Var (ayrıntı belirtilmemiş)" if a.get("ekSinav") else "Yok")
    tarih = ""
    if a.get("basvuruBaslangic") or a.get("basvuruBitis"):
        tarih = f'{E(a.get("basvuruBaslangic") or "?")} → {E(a.get("basvuruBitis") or "?")}'
    kadro = f' · {E(a["kadroSayisi"])} kadro' if a.get("kadroSayisi") else ""
    urg, gun = "none", ""
    due = f'<div class="due" data-urg="none"><b>{I("clock")} Son tarih belirtilmemiş</b></div>'
    if a.get("_bitis"):
        g = (a["_bitis"] - TR_NOW.date()).days
        gun = g
        urg = "today" if g <= 0 else "soon" if g <= 3 else "week" if g <= 7 else "later"
        metin = "Bugün son gün" if g <= 0 else f"{g} gün kaldı"
        due = (f'<div class="due" data-urg="{urg}"><b>{I("clock")} {metin}</b>'
               f'<small>Son: {a["_bitis"].strftime("%d.%m.%Y")}</small></div>')
    uyarilar = []                       # "dikkat gerekenler" filtresi için
    etiket = []
    if a.get("_tecrube"):
        agir = a["_tecrube"] >= 3
        if agir:
            uyarilar.append("tecrübe")
        etiket.append(f'<span class="tag{" red" if agir else ""}">{I("briefcase")} {a["_tecrube"]}+ yıl tecrübe şartı</span>')
    if kanit_zayif(a):
        uyarilar.append("kanıt")
        etiket.append(f'<span class="tag red">{I("alert")} kanıt zayıf: ilanı elle kontrol et</span>')
    elif a.get("_kanit_ok") is False:
        uyarilar.append("kanıt")
        etiket.append(f'<span class="tag red">{I("alert")} kanıt alıntısı ilan metninde birebir bulunamadı: doğrula</span>')
    if a.get("engelliBilgi") and str(a["engelliBilgi"]).strip().lower() not in ("yok", "belirtilmemiş", "none"):
        etiket.append(f'<span class="tag src">{I("access")} Engelli: {E(a["engelliBilgi"])}</span>')
    if a.get("_puan_notu"):
        etiket.append(f'<span class="tag src">{I("check")} {E(a["_puan_notu"])}</span>')
    if a.get("_puan_uyari"):
        uyarilar.append("puan")
        etiket.append(f'<span class="tag red">{I("alert")} {E(a["_puan_uyari"])}</span>')
    for t in a.get("_etiketler") or ():
        ikon, t = t if isinstance(t, (tuple, list)) else ("briefcase", t)
        etiket.append(f'<span class="tag">{I(ikon)} {E(t)}</span>')
    if a.get("_model") in GROQ_ZAYIF:
        etiket.append(f'<span class="tag">{I("bot")} yedek model: {E(a.get("_model"))} (doğrula)</span>')
    if ek_var or ikamet_var:
        uyarilar.append("şart")
    guclu = (a.get("_uyum") or 0) >= UYUM_GUCLU
    flags = ""
    if guclu:
        flags += f'<span class="flag fit">{I("star")} Güçlü uyum</span>'
    if a.get("_yeni"):
        flags += f'<span class="flag new">{I("zap")} Bugün eklendi</span>'
    flags_html = f'<div class="flags">{flags}</div>' if flags else ""
    diger = ""
    if a.get("_digerleri"):
        diger = (f'<span class="note">{I("link")} Aynı ilan: '
                 + " · ".join(f'<a href="{E(l)}" target="_blank" rel="noopener">{E(k)}</a>' for k, l in a["_digerleri"])
                 + "</span>")
    kanit = ""
    if a.get("kanit"):
        kanit = f'<details class="ev"><summary>Kanıt alıntısı</summary><blockquote>“{E(a.get("kanit"))}”</blockquote></details>'
    ozet = f'<p class="sum">{E(a.get("kisaOzet"))}</p>' if a.get("kisaOzet") else ""
    baslik = poz_adi(a) or a.get("_baslik")
    arama = _tr_kucuk(" ".join(str(x or "") for x in (baslik, a.get("kurum"), a.get("_kaynak"), a.get("kisaOzet"),
                                           a.get("kpssTuru"), a.get("ekSartlar"), a.get("_il"),
                                           a.get("alesSarti"), a.get("yabanciDilSarti"), a.get("belgeSarti"))))
    il = a.get("_il") or ""
    yer_html = (f'<div class="yer">{I("pin")}<b>{E(il)}</b></div>' if il
                else f'<div class="yer yok">{I("pin")}Şehir ilanda belirtilmemiş</div>')
    link = E(a.get("link"))
    if a.get("kategori") == "ARS_GOR":
        sart_html = (f"<div><dt>ALES</dt><dd>{E(a.get('alesSarti') or 'Belirtilmemiş')}</dd></div>"
                     f"<div><dt>Yabancı dil</dt><dd>{E(a.get('yabanciDilSarti') or 'Belirtilmemiş')}</dd></div>"
                     f"<div><dt>Lisansüstü</dt><dd>{E(a.get('lisansustuSarti') or 'Belirtilmemiş')}</dd></div>")
    elif a.get("_p3"):
        ikamet_cls = ' class="bad"' if ikamet_var else ""
        sart_html = (f"<div><dt>Belge / alan</dt><dd>{E(a.get('belgeSarti') or 'Belirtilmemiş')}</dd></div>"
                     f"<div><dt>KPSS · {E(a.get('kpssDurumu') or 'Belirtilmemiş')}</dt><dd>{E(a.get('kpssTuru') or 'belirtilmemiş')}</dd></div>"
                     f"<div><dt>İkamet</dt><dd{ikamet_cls}>{E(ikamet)}</dd></div>")
    else:
        ikamet_cls = ' class="bad"' if ikamet_var else ""
        sart_html = (f"<div><dt>KPSS · {E(a.get('kpssDurumu') or 'Belirtilmemiş')}</dt><dd>{E(a.get('kpssTuru') or 'belirtilmemiş')}</dd></div>"
                     f"<div><dt>Ek sınav</dt><dd>{E(ek_sinav)}</dd></div>"
                     f"<div><dt>İkamet</dt><dd{ikamet_cls}>{E(ikamet)}</dd></div>")
    return f"""<article class="card" data-urg="{urg}" data-days="{gun}" data-new="{1 if a.get('_yeni') else 0}" data-warn="{1 if uyarilar else 0}" data-fit="{1 if guclu else 0}" data-kurum="{E(a.get('kurum'))}" {_kart_tarih_verisi(a)} data-q="{E(arama)}">
  <div class="top">
    <div class="main">{flags_html}<a class="ttl" href="{link}" target="_blank" rel="noopener">{E(baslik)}</a>
    <div class="kurum">{I("building")}<span>{E(a.get('kurum'))}{kadro}</span></div>
    {yer_html}</div>
    {due}
  </div>
  <dl class="facts">
    {f'<div><dt>Başvuru</dt><dd>{I("calendar")} {tarih}</dd></div>' if tarih else ''}
    <div><dt>Değerlendirme</dt><dd>{E(a.get('degerlendirmeSekli')) or 'Belirtilmemiş'}</dd></div>
    {sart_html}
  </dl>
  {f'<div class="meta-tags">{"".join(etiket)}</div>' if etiket else ''}
  {ek_html}{ozet}{kanit}
  <div class="actions"><a class="btn" href="{link}" target="_blank" rel="noopener">İlana git {I("external")}</a>
    <span class="note">Kaynak: {E(a.get('_kaynak'))}</span>{diger}</div>
</article>"""


STYLE = report_ui.STYLE


def _acil_sayisi(items, gun=3):
    return sum(1 for a in items if a.get("_bitis") and (a["_bitis"] - TR_NOW.date()).days <= gun)


def _kosu_ozeti(run_metrics):
    if not run_metrics:
        return ""
    hata = run_metrics["detail_errors"]
    return report_ui.panel("<b>Bu çalıştırma</b>", report_ui.stats([
        (run_metrics["total_ads"], "veritabanındaki ilan", ""),
        (run_metrics["new_ads"], "yeni kayıt", "ok" if run_metrics["new_ads"] else ""),
        (run_metrics["details_read"], "ayrıntı yeni okundu", ""),
        (run_metrics["details_reused"], "önbellekten", ""),
        (hata, "okuma hatası", "bad" if hata else ""),
        *(((run_metrics["detail_skipped"], "haftalığa alınan okuma", ""),) if run_metrics.get("detail_skipped") else ()),
        (run_metrics["analysis_errors"], "analiz hatası", "bad" if run_metrics["analysis_errors"] else ""),
    ]), icon="activity")


def _kartlar(items, anahtar):
    if not items:
        return '<p class="empty">Şu an bu kategoride aktif ilan bulunamadı.</p>'
    return "\n".join(card_html(a) for a in sorted(items, key=anahtar))


def _ozet_satiri(zaman, n, yeni, acil):
    parcalar = [f"{zaman}", f"{n} aktif ilan"]
    if yeni:
        parcalar.append(f"{yeni} yeni")
    if acil:
        parcalar.append(f"{acil} tanesi 3 gün içinde bitiyor")
    return " · ".join(parcalar)


def build_report(bolum, tum, log_rows, yeni_sayisi, okunanlar, groq_notu, dolmus=(), elle=(), yetmeyen=(),
                 butunluk=(), denetim=None, run_metrics=None, akademik=()):
    I = report_ui.ic
    cards = lambda items: _kartlar(items, sira_anahtari)
    P = report_ui.panel
    kotu = ("HATA", "ŞÜPHELİ", "KISMİ")
    log_satir = ""
    for r in log_rows:
        cls = ' class="bad"' if str(r[5]).startswith(kotu) else ""
        hucre = "".join(
            "<td>" + (f'<span class="pill {"red" if str(c).startswith(kotu) else "green"}">{E(c)}</span>'
                      if i == 5 else E(c)) + "</td>" for i, c in enumerate(r))
        log_satir += f"<tr{cls}>{hucre}</tr>"
    log_html = report_ui.table(["Saat", "Kaynak", "Ham kayıt", "Detay okunan (bugün)", "İlgili", "Durum", "Not"], log_satir)

    okunan_satir = ""
    for o in okunanlar:
        kisa = isinstance(o["len"], int) and o["len"] < 300
        cls = ' class="bad"' if kisa or o["sonuc"].startswith("BEKLEMEDE") else ""
        yeni = '<span class="new">Bugün eklendi</span>' if o.get("yeni") else ""
        okunan_satir += (f"<tr{cls}><td>{E(o['kaynak'])}</td>"
                         f"<td><a href=\"{E(o['link'])}\" target=\"_blank\" rel=\"noopener\">{E(o['baslik'])[:140]}</a>{yeni}</td>"
                         f"<td>{E(o['len'])}{' (kısa)' if kisa else ''}</td>"
                         f"<td>{E(o['duzey'])}</td><td>{E(o['sonuc'])}</td></tr>")
    okunan_html = report_ui.table(["Kaynak", "Başlık", "Metin uzunluğu", "Okuma düzeyi", "Sonuç"], okunan_satir)

    tum_fiz = [a for a in tum if FIZIKSEL.search(str(a.get("pozisyon") or "") + " " + str(a.get("ekSartlar") or ""))]
    tum_n = [a for a in tum if a not in tum_fiz]
    paneller = []
    if tum_fiz:
        paneller.append(P(f'<b>Fiziksel/yaş şartı aranan kadrolar (zabıta vb.)</b> <small>{len(tum_fiz)} ilan</small>',
                          cards(tum_fiz), icon="shield"))
    if elle:
        satir = "".join(f'<li><a href="{E(x["link"])}" target="_blank" rel="noopener">{E(x["baslik"])}</a> '
                        f'<span class="tag">{E(x["kaynak"])}</span> — {E(x["neden"])}</li>' for x in elle)
        paneller.append(P(f'<b>Elle kontrol listesi</b> <small>{len(elle)} ilan: içeriği okunamadı ama başlığı ilgili görünüyor</small>',
                          f"<ul>{satir}</ul>", open_=True, icon="search"))
    if yetmeyen:
        satirlar = "".join(
            f'<li><a href="{E(a.get("link"))}" target="_blank" rel="noopener">{E(poz_adi(a) or a.get("_baslik"))}</a>'
            f' — {E(a.get("kurum"))} <span class="tag red">{E(a.get("_uygunsuz"))}</span></li>' for a in yetmeyen)
        puanlar = f'KPSS {PROFIL["kpss"]} ({PROFIL["kpss_turu"]}), {PROFIL["yas"]} yaş'
        for anahtar, ad in (("ales", "ALES"), ("yds", "YDS")):
            if isinstance(PROFIL.get(anahtar), (int, float)):
                puanlar += f', {ad} {PROFIL[anahtar]:g}'
        paneller.append(P(f'<b>Profilinle uyuşmadığı için gizlenen ilanlar</b> <small>{len(yetmeyen)} ilan · '
                          f'{puanlar}</small>',
                          f"<ul>{satirlar}</ul>", icon="ban"))
    if dolmus:
        satirlar = "".join(
            f'<li><a href="{E(a.get("link"))}" target="_blank" rel="noopener">{E(poz_adi(a) or a.get("_baslik"))}</a>'
            f' — {E(a.get("kurum"))} (son gün: {a["_bitis"].strftime("%d.%m.%Y")})</li>' for a in dolmus)
        paneller.append(P(f'<b>Süresi dolmuş, gizlenen ilanlar</b> <small>{len(dolmus)} ilan</small>',
                          f"<ul>{satirlar}</ul>", icon="hourglass"))

    teknik = [f'<h3>{I("activity")}Veri çekim doğrulama kaydı</h3>{log_html}'
              '<p class="note"><a href="debug.html">Tanı sayfası (ekran görüntüleri, arka plan istekleri)</a></p>']
    if butunluk:
        sat = "".join(
            f'<tr{" class=bad" if not str(r["durum"]).startswith("✔") else ""}><td>{E(r["kaynak"])}</td><td>{r["liste"]}</td>'
            f'<td>{r["analiz"]}</td><td>{r["eleme"]}</td><td>{r["sadece_liste"]}</td>'
            f'<td>{r["okunamadi"]}{(" — " + E(r["nedenler"])) if r["nedenler"] else ""}</td>'
            f'<td>{r["bekleyen"]}</td><td>{r["kanit"]}</td><td>{E(r["durum"])}</td></tr>' for r in butunluk)
        teknik.append(f'<h3>{I("flask")}Okuma bütünlük kontrolü</h3>'
                      '<p class="note">Listelenen her ilan şu sonuçlardan birine ulaşmış olmalı; toplam listelenene eşit değilse '
                      '"açıklanamayan" kırmızı yanar. "Kanıt" sütunu: yapay zekânın gösterdiği alıntı ilan metninde '
                      'birebir bulunamayan kart sayısı.</p>'
                      + report_ui.table(["Kaynak", "Listelenen", "Analiz edildi", "Anahtar süzgeciyle elendi", "Yalnız liste",
                                         "Okunamadı (neden)", "Kuyrukta", "Kanıtı doğrulanamayan", "Durum"], sat))
    if denetim:
        if denetim["supheli"]:
            li = "".join(f'<li><a href="{E(x["link"])}" target="_blank" rel="noopener">{E(x["baslik"])}</a> '
                         f'<span class="tag">{E(x["kaynak"])}</span><br><small>{E(x["neden"])}</small></li>'
                         for x in denetim["supheli"])
        elif denetim["n"] == 0:
            li = "<li>İkinci okuma yapılamadı (yapay zekâ kotası/anahtarı yok ya da hata); bu çalıştırmada denetlenemedi.</li>"
        else:
            li = "<li>Şüpheli bulunmadı: ikinci okuma, elenen ilanlarla aynı sonuca vardı.</li>"
        teknik.append(f'<h3>{I("eye")}İkinci yapay zekâ kontrolü</h3><p class="note">Elenen ilanlardan {denetim["n"]} örnek farklı bir '
                      f'modele yeniden okutuldu (sağlayıcı: {E(denetim["saglayici"])}); yapılamayan: {denetim["yapilamadi"]}; '
                      f'şüpheli: {len(denetim["supheli"])}</p><ul>{li}</ul>')
    teknik.append(f'<p><a href="onlisans.html">İkinci rapor: önlisans &amp; engelli kadro ilanları</a> · '
                  f'<a href="ortaogretim.html">Üçüncü rapor: usta &amp; lise kadro ilanları</a></p>')
    paneller.append(P("<b>Teknik ayrıntılar</b> <small>kaynak durumu, bütünlük ve denetim</small>", "".join(teknik), icon="sliders"))
    paneller.append(P(f'<b>Bugün listede görülen tüm ilanlar</b> <small>{len(okunanlar)} ilan: okundu mu, sonuç ne?</small>',
                      okunan_html, icon="list"))

    n_esles = len(bolum) + len(tum) + len(akademik)
    zaman = TR_NOW.strftime('%d.%m.%Y %H:%M')
    akademik_notu = ('<p class="note">Üniversitelerin bilgisayar/yazılım alanındaki araştırma görevlisi ve öğretim '
                     'görevlisi kadroları. KPSS aranmaz; ALES ve yabancı dil (YDS/e-YDS/YÖKDİL) şartı kartta yazar. '
                     'Yüksek lisans/doktora mezuniyeti zorunlu kadrolar gösterilmez.</p>')
    govde = (
        report_ui.toolbar([("bolum", PROFIL["education"]), ("tum", "Tüm lisans mezunlarına açık"),
                           ("akademik", "Araştırma / öğretim görevlisi")])
        + report_ui.section("bolum", f'{E(PROFIL["name"])}: {E(PROFIL["education"])}', len(bolum), cards(bolum), icon="target")
        + report_ui.section("tum", f'{E(PROFIL["name"])} için tüm lisans mezunlarına açık', len(tum_n), cards(tum_n), icon="cap")
        + report_ui.section("akademik", f'{E(PROFIL["name"])}: Araştırma görevlisi &amp; öğretim görevlisi (ALES + YDS)',
                            len(akademik), akademik_notu + cards(akademik), icon="flask")
        + _kosu_ozeti(run_metrics) + "".join(paneller))
    return report_ui.page(
        "Günlük Kamu İlan Raporu", govde, "index",
        report_ui.hero("Günlük Kamu İlan Raporu",
                       _ozet_satiri(zaman, n_esles, yeni_sayisi, _acil_sayisi(list(bolum) + list(tum) + list(akademik))),
                       E(groq_notu).lstrip("— ").strip()), zaman)


def butunluk_satirlari(okunanlar, ads, kanit_sorunlu):
    """Kaynak başına: her listelenen ilan açıklanabilir bir sonuca ulaştı mı? Toplam = listelenen olmalı."""
    from collections import Counter, defaultdict
    sat = defaultdict(lambda: Counter())
    nedenler = defaultdict(Counter)
    for o in okunanlar:
        sn, kay = str(o["sonuc"]), o["kaynak"] or "?"
        sat[kay]["liste"] += 1
        if sn.startswith("BEKLEMEDE"):
            sat[kay]["bekleyen"] += 1
        elif sn.startswith(("DETAY OKUNAMADI", "DETAY LİNKİ", "METİN KISA")):
            sat[kay]["okunamadi"] += 1
            m = re.search(r"—\s*(.+?)\s*\(", sn)
            nedenler[kay][(m.group(1) if m else sn)[:70]] += 1
        elif sn.startswith("ADAY DEĞİL"):
            sat[kay]["eleme"] += 1
        elif sn.startswith("SBB"):
            sat[kay]["sadece_liste"] += 1
        elif sn.startswith(("ILGISIZ", "BOLUM", "TUM_LISANS", "ARS_GOR", "SÜRESİ", "KANIT YOK")):
            sat[kay]["analiz"] += 1
        else:
            sat[kay]["aciklanamayan"] += 1
            nedenler[kay]["sonuç: " + sn[:40]] += 1
    out = []
    for kay, c in sorted(sat.items()):
        topl = sum(c[x] for x in ("bekleyen", "okunamadi", "eleme", "sadece_liste", "analiz", "aciklanamayan"))
        fark = c["liste"] - topl
        if c["aciklanamayan"] or fark:
            durum = f"❌ açıklanamayan: {c['aciklanamayan'] + fark}"
        elif c["okunamadi"] or c["bekleyen"]:
            durum = "⚠ eksik var"
        else:
            durum = "✔ tam"
        out.append({"kaynak": kay, "liste": c["liste"], "analiz": c["analiz"], "eleme": c["eleme"],
                    "sadece_liste": c["sadece_liste"], "okunamadi": c["okunamadi"],
                    "nedenler": "; ".join(f"{n} ×{v}" for n, v in nedenler[kay].most_common(3)),
                    "bekleyen": c["bekleyen"], "kanit": kanit_sorunlu.get(kay, 0), "durum": durum})
    return out


def p2_rapor(ads, bugun, state):
    """İkinci profil (önlisans/engelli) için bugün listede olan ilanları kategorilere ayırır."""
    bugun_tarih = TR_NOW.date()
    gruplar = {"ENGELLI_KADRO": [], "ANESTEZI_SAGLIK": [], "ONLISANS": []}
    dolmus, bekleyen, uymayan, fiziksel = [], 0, [], []
    for key in bugun:
        k = ads.get(key)
        if not k or (k.get("kaynak") == SBB_ADI and not k.get("detail_checked")):
            continue
        p2 = k.get("p2") or {}
        if p2.get("aday") and not p2.get("analiz"):
            bekleyen += 1
        an = p2.get("analiz")
        if not an:
            continue
        if an.get("kategori") == "ILGISIZ":
            a = dict(an)
            a.update({"link": k.get("url_gercek") or key, "_kaynak": k.get("kaynak"),
                      "_baslik": k.get("baslik"), "_p2": True, "_ilk": k.get("first_seen")})
            bolum_nedeni = str(an.get("bolumUygun") or "").strip()
            a["_uygunsuz"] = (f"önlisans programı uymuyor — {bolum_nedeni}"
                              if bolum_nedeni.lower().startswith("hayır")
                              else "ikinci profil için uygun ilan değil")
            uymayan.append(a)
            continue
        if an.get("kategori") not in gruplar:
            continue
        bitis = tarih_ayrisir(an.get("basvuruBitis"))
        a = dict(an)
        a.update({"link": k.get("url_gercek") or key, "_kaynak": k.get("kaynak"), "_baslik": k.get("baslik"), "_p2": True,
                  "_bitis": bitis, "_ilk": k.get("first_seen"), "_imza": imza(k.get("metin") or k.get("p2metin")),
                  "_il": il_bul(an.get("gorevYeri"), an.get("kurum"), k.get("baslik"), an.get("pozisyon"),
                                (k.get("metin") or k.get("p2metin") or "")[:800])})
        neden = dogrula2(an, k.get("baslik", ""))
        p_neden, a["_puan_notu"], a["_puan_uyari"] = profil2_kontrol(an, PROFIL2)
        neden = neden or p_neden
        if neden:
            a["_uygunsuz"] = neden
            uymayan.append(a)
        elif bitis and bitis < bugun_tarih:
            dolmus.append(a)
        elif FIZIKSEL.search(f"{poz_adi(a)} {a.get('_baslik') or ''} {a.get('ekSartlar') or ''}"):
            fiziksel.append(a)           # zabıta/itfaiye/güvenlik/boy-kilo şartlı kadrolar ayrı kapalı bölüme
        else:
            gruplar[an["kategori"]].append(a)
    # kategoriler birlikte birleştirilir; çelişirse en özel kategori kazanır (engelli > sağlık > önlisans)
    kategori_sirasi = ("ENGELLI_KADRO", "ANESTEZI_SAGLIK", "ONLISANS")
    kartlar = birlestir([c for kat in kategori_sirasi for c in gruplar[kat]], kategori_sirasi)
    gruplar = {kat: [c for c in kartlar if c["kategori"] == kat] for kat in kategori_sirasi}
    for c in kartlar:
        c["_yeni"] = c.get("_ilk") == TODAY and TODAY != state.get("first_run")
        c["_uyum"] = uyum_puani(c)
    dolmus = birlestir(dolmus, kategori_sirasi)
    gruplar["_uymayan"] = birlestir(uymayan)
    gruplar["_fiziksel"] = birlestir(fiziksel)
    return gruplar, dolmus, _sbb_elle(ads, bugun, ENGEL_BASLIK), bekleyen


def _sbb_elle(ads, bugun, desen, en_cok=40):
    """SBB'de içerik okunmadığı için başlığı profile uygun görünenler elle kontrol listesi olur."""
    elle, gorulen = [], set()
    for key in bugun:
        k = ads.get(key)
        if not k or k.get("kaynak") != SBB_ADI or k.get("detail_checked"):
            continue
        kurum, ilan = _sbb_parcala(k.get("baslik"))
        t = f"{kurum} {ilan}"
        if desen.search(t) and not re.search(r"iptal|düzeltme|süre\s*uzat", t, re.I) and t.lower() not in gorulen:
            gorulen.add(t.lower())
            elle.append({"link": k.get("url_gercek") or SBB_ANA, "baslik": t[:160], "kaynak": SBB_ADI,
                         "neden": k.get("hata") or "içerik okunamadı"})
    return elle[:en_cok]


def p3_karti(k, key, an):
    """Üçüncü profil analizinden kart verisi (rapor ve arşiv ortak)."""
    a = dict(an)
    a.update({"link": k.get("url_gercek") or key, "_kaynak": k.get("kaynak"), "_baslik": k.get("baslik"), "_p3": True,
              "_bitis": tarih_ayrisir(an.get("basvuruBitis")), "_ilk": k.get("first_seen"),
              "_imza": imza(k.get("metin") or k.get("p2metin")),
              "_il": il_bul(an.get("gorevYeri"), an.get("kurum"), k.get("baslik"), an.get("pozisyon"),
                            (k.get("metin") or k.get("p2metin") or "")[:800])})
    return a


def p3_rapor(ads, bugun, state, profile=None):
    """Üçüncü profil (ortaöğretim · usta/mekanik) için bugün listede olan ilanları kategorilere ayırır."""
    profile = profile or PROFIL3
    bugun_tarih = TR_NOW.date()
    gruplar = {kat: [] for kat in P3_KATEGORILER}
    dolmus, bekleyen, uymayan, fiziksel = [], 0, [], []
    for key in bugun:
        k = ads.get(key)
        if not k or (k.get("kaynak") == SBB_ADI and not k.get("detail_checked")):
            continue
        p3 = k.get("p3") or {}
        if p3.get("aday") and not p3.get("analiz"):
            bekleyen += 1
        an = p3.get("analiz")
        if not an:
            continue
        a = p3_karti(k, key, an)
        if an.get("kategori") not in gruplar:
            a["_uygunsuz"] = dogrula3(an, k.get("baslik", "")) or "bu profil için uygun ilan değil"
            uymayan.append(a)
            continue
        neden = dogrula3(an, k.get("baslik", ""))
        p_neden, a["_puan_notu"], a["_puan_uyari"], a["_etiketler"] = profil3_kontrol(a, profile)
        neden = neden or p_neden
        if neden:
            a["_uygunsuz"] = neden
            uymayan.append(a)
        elif a["_bitis"] and a["_bitis"] < bugun_tarih:
            dolmus.append(a)
        elif FIZIKSEL.search(f"{poz_adi(a)} {a.get('_baslik') or ''} {a.get('ekSartlar') or ''}"):
            fiziksel.append(a)           # zabıta/itfaiye/bekçi/güvenlik/boy-kilo şartlı kadrolar ayrı bölüme
        else:
            gruplar[an["kategori"]].append(a)
    kartlar = birlestir([c for kat in P3_KATEGORILER for c in gruplar[kat]], P3_KATEGORILER)
    gruplar = {kat: [c for c in kartlar if c["kategori"] == kat] for kat in P3_KATEGORILER}
    fiziksel = birlestir(fiziksel)
    for c in kartlar + fiziksel:
        c["_yeni"] = c.get("_ilk") == TODAY and TODAY != state.get("first_run")
        c["_uyum"] = uyum_puani(c)
    gruplar["_uymayan"] = birlestir(uymayan)
    gruplar["_fiziksel"] = fiziksel
    return gruplar, birlestir(dolmus, P3_KATEGORILER), _sbb_elle(ads, bugun, ORTA_BASLIK), bekleyen


def build_report3(gruplar, dolmus, elle, bekleyen, groq_notu, run_metrics=None, profile=None):
    profile = profile or PROFIL3
    cards = lambda items: _kartlar(items, sira_anahtari)
    P = report_ui.panel
    anagrup = {k: v for k, v in gruplar.items() if not k.startswith("_")}
    yeni = sum(1 for g in anagrup.values() for c in g if c.get("_yeni"))
    toplam = sum(len(g) for g in anagrup.values())
    acil = _acil_sayisi([c for g in anagrup.values() for c in g])
    paneller = []
    if gruplar.get("_fiziksel"):
        paneller.append(P(f'<b>Fiziksel/boy-kilo şartı aranan kadrolar (bekçi, güvenlik, zabıta vb.)</b> '
                          f'<small>{len(gruplar["_fiziksel"])} ilan</small>', cards(gruplar["_fiziksel"]), icon="shield"))
    if gruplar.get("_uymayan"):
        satir = "".join(f'<li><a href="{E(a["link"])}" target="_blank" rel="noopener">{E(poz_adi(a) or a.get("_baslik"))}</a> — '
                        f'{E(a.get("kurum"))} <span class="tag red">{E(a["_uygunsuz"])}</span></li>'
                        for a in gruplar["_uymayan"])
        paneller.append(P(f'<b>Uygun görünmediği için gizlenen ilanlar</b> <small>{len(gruplar["_uymayan"])} ilan</small>',
                          f"<ul>{satir}</ul>", icon="ban"))
    if elle:
        satir = "".join(f'<li><a href="{E(x["link"])}" target="_blank" rel="noopener">{E(x["baslik"])}</a> '
                        f'<span class="tag">{E(x["kaynak"])}</span> <span class="tag red">{E(x.get("neden") or "")}</span></li>'
                        for x in elle)
        paneller.append(P(f'<b>SBB\'de görülen, elle kontrol edilecek</b> <small>{len(elle)} ilan: içeriği bu '
                          f'çalıştırmada okunamadı (neden yanında)</small>', f"<ul>{satir}</ul>", icon="search"))
    if dolmus:
        satir = "".join(f'<li><a href="{E(a["link"])}" target="_blank" rel="noopener">{E(poz_adi(a) or a.get("_baslik"))}</a> '
                        f'— {E(a.get("kurum"))} (son gün: {a["_bitis"].strftime("%d.%m.%Y")})</li>' for a in dolmus)
        paneller.append(P(f'<b>Süresi dolmuş, gizlenen ilanlar</b> <small>{len(dolmus)} ilan</small>',
                          f"<ul>{satir}</ul>", icon="hourglass"))
    bekle = f"{bekleyen} ilan analiz kuyruğunda (sonraki çalıştırmalarda işlenecek)" if bekleyen else ""
    belgeler = "; ".join(E(b) for b in profile.get("belgeler") or [])
    bos = [ad for anahtar, ad in (("yas", "yaş"), ("cinsiyet", "cinsiyet"), ("saglik_dali", "sağlık meslek lisesi dalı"))
           if profile.get(anahtar) in (None, "")]
    if profile.get("kpss_ortaogretim") is None and not profile.get("kpss_yok"):
        bos.append("KPSS P94 puanı")
    bilgi = []
    if profile.get("yas"):
        bilgi.append(f'{profile["yas"]} yaş')
    if profile.get("cinsiyet"):
        bilgi.append(E(profile["cinsiyet"]))
    if profile.get("saglik_dali"):
        bilgi.append(f'sağlık meslek lisesi {E(profile["saglik_dali"])} mezunu')
    if profile.get("kpss_yok"):
        bilgi.append("KPSS puanı yok: KPSS şartı olan ilanlar gizlenir")
    if profile.get("tercih_il"):
        bilgi.append(f'{E(profile["tercih_il"])}\'te oturuyor: {E(profile["tercih_il"])} ilanları öne alınır, başka ilde '
                     f'ikamet şartı olanlar gizlenmez, "taşınman gerekir" etiketi taşır')
    if profile.get("tecrube_yil") is None:
        bilgi.append("deneyim şartı olan ilanlar da gösterilir (istenen yıl kartta yazar)")
    profil_notu = (f'Profil: {"; ".join(bilgi) + ". " if bilgi else ""}Belgeler: {belgeler}. '
                   f'Uzmanlık: {E(profile.get("uzmanlik") or "")}. Ustalık / MYK belgesinin yettiği oto tamir, lastik ve '
                   f'rot-balans kadroları en üstte; ardından lise düzeyi sağlık kadroları ve lise mezunlarına açık diğer '
                   f'kadrolar (sürekli işçi, memur, şoför, destek personeli…). Yalnız engelli/eski hükümlü kontenjanına '
                   f'açık ilanlar ve başka mesleğin belgesini isteyenler gizlenir.')
    if bos:
        profil_notu += (f' <b>Profilde boş bırakılanlar:</b> {E(", ".join(bos))}. Bu şartlar ilanı gizlemez, kartta '
                        f'etiket olarak yazar; <code>data/profiles.json</code> içinde doldurulunca uymayan ilanlar gizlenir.')
    govde = (
        f'<p class="note">{profil_notu}</p>'
        + report_ui.toolbar([("usta", "Usta / mekanik"), ("saglik", "Sağlık (lise)"), ("lise", "Lise mezunu")])
        + report_ui.section("usta", "Oto tamir · lastik · rot-balans · mekanik kadroları", len(gruplar["USTA_MEKANIK"]),
                            cards(gruplar["USTA_MEKANIK"]), icon="wrench")
        + report_ui.section("saglik", "Ortaöğretim düzeyi sağlık kadroları", len(gruplar["SAGLIK_LISE"]),
                            cards(gruplar["SAGLIK_LISE"]), icon="heart")
        + report_ui.section("lise", "Lise mezunlarına açık diğer kadrolar", len(gruplar["ORTAOGRETIM"]),
                            cards(gruplar["ORTAOGRETIM"]), icon="cap")
        + _kosu_ozeti(run_metrics) + "".join(paneller)
        + '<p class="note" style="margin-top:18px">Not: Kamu işçi alımlarının çoğu İŞKUR üzerinden noter kurasıyla '
          'yapılır; başvuru için İŞKUR kaydı gerekir. Sağlık Bakanlığı\'nın kendi KPSS tercih alımları bu kaynaklarda '
          'yer almaz; ayrıca takip edilmelidir.</p>')
    zaman = TR_NOW.strftime('%d.%m.%Y %H:%M')
    return report_ui.page(
        "Ortaöğretim ve Usta Kadro İlanları", govde, "ortaogretim",
        report_ui.hero(f'{E(profile["name"])}: {E(profile["education"])}', _ozet_satiri(zaman, toplam, yeni, acil),
                       E(bekle or groq_notu).lstrip("— ").strip()), zaman)


def build_report2(gruplar, dolmus, elle, bekleyen, groq_notu, run_metrics=None):
    cards = lambda items: _kartlar(items, sira_anahtari)
    P = report_ui.panel
    anagrup = {k: v for k, v in gruplar.items() if not k.startswith("_")}
    yeni = sum(1 for g in anagrup.values() for c in g if c.get("_yeni"))
    toplam = sum(len(g) for g in anagrup.values())
    acil = _acil_sayisi([c for g in anagrup.values() for c in g])
    paneller = []
    if gruplar.get("_fiziksel"):
        paneller.append(P(f'<b>Fiziksel/boy-kilo şartı aranan kadrolar (zabıta vb.)</b> '
                          f'<small>{len(gruplar["_fiziksel"])} ilan</small>', cards(gruplar["_fiziksel"]), icon="shield"))
    if gruplar.get("_uymayan"):
        satir = "".join(f'<li><a href="{E(a["link"])}" target="_blank" rel="noopener">{E(poz_adi(a) or a.get("_baslik"))}</a> — '
                        f'{E(a.get("kurum"))} <span class="tag red">{E(a["_uygunsuz"])}</span></li>'
                        for a in gruplar["_uymayan"])
        paneller.append(P(f'<b>Uygun görünmediği için gizlenen ilanlar</b> <small>{len(gruplar["_uymayan"])} ilan · '
                          f'KPSS önlisans {PROFIL2["kpss_onlisans"]}, EKPSS {PROFIL2["ekpss"]}</small>',
                          f"<ul>{satir}</ul>", icon="ban"))
    if elle:
        satir = "".join(f'<li><a href="{E(x["link"])}" target="_blank" rel="noopener">{E(x["baslik"])}</a> '
                        f'<span class="tag">{E(x["kaynak"])}</span> <span class="tag red">{E(x.get("neden") or "")}</span></li>'
                        for x in elle)
        paneller.append(P(f'<b>SBB\'de görülen, elle kontrol edilecek</b> <small>{len(elle)} ilan: içeriği bu '
                          f'çalıştırmada okunamadı (neden yanında)</small>', f"<ul>{satir}</ul>", icon="search"))
    if dolmus:
        satir = "".join(f'<li><a href="{E(a["link"])}" target="_blank" rel="noopener">{E(poz_adi(a) or a.get("_baslik"))}</a> '
                        f'— {E(a.get("kurum"))} (son gün: {a["_bitis"].strftime("%d.%m.%Y")})</li>' for a in dolmus)
        paneller.append(P(f'<b>Süresi dolmuş, gizlenen ilanlar</b> <small>{len(dolmus)} ilan</small>',
                          f"<ul>{satir}</ul>", icon="hourglass"))
    bekle = f"{bekleyen} ilan analiz kuyruğunda (sonraki çalıştırmalarda işlenecek)" if bekleyen else ""
    profil_notu = (f'Profil: KPSS önlisans <b>{PROFIL2["kpss_onlisans"]}</b> puan ({E(PROFIL2["kpss_turu"])}), '
                   f'EKPSS <b>{PROFIL2["ekpss"]}</b> puan. İlanda açıkça yazan en düşük puan bunlardan yüksekse ilan '
                   f'gizlenir (nedeniyle birlikte alttaki listede durur); puan şartı yazmayan ilanlar elenmez. '
                   f'Sıralama: önce profile güçlü uyanlar, sonra son başvuru tarihi. Aynı ilanlar ana kaynaklardan '
                   f'(İlan.gov.tr, Resmî Gazete, Kariyer Kapısı, ÇŞB, İŞKUR, Memurlar.net) taranır.')
    govde = (
        f'<p class="note">{profil_notu}</p>'
        + report_ui.toolbar([("engelli", "Engelli / EKPSS"), ("anestezi", "Anestezi / sağlık"), ("onlisans", "Önlisans")])
        + report_ui.section("engelli", "Engelli kadrosu / EKPSS'li ilanlar", len(gruplar["ENGELLI_KADRO"]), cards(gruplar["ENGELLI_KADRO"]), icon="access")
        + report_ui.section("anestezi", "Anestezi / sağlık teknikeri kadroları", len(gruplar["ANESTEZI_SAGLIK"]), cards(gruplar["ANESTEZI_SAGLIK"]), icon="heart")
        + report_ui.section("onlisans", "Önlisans mezunlarına açık kadrolar", len(gruplar["ONLISANS"]), cards(gruplar["ONLISANS"]), icon="cap")
        + _kosu_ozeti(run_metrics) + "".join(paneller)
        + '<p class="note" style="margin-top:18px">Not: Sağlık Bakanlığı\'nın kendi KPSS tercih alımları bu kaynaklarda '
          'yer almaz; ayrıca takip edilmelidir.</p>')
    zaman = TR_NOW.strftime('%d.%m.%Y %H:%M')
    return report_ui.page(
        "Önlisans ve Engelli Kadro İlanları", govde, "onlisans",
        report_ui.hero(f'{E(PROFIL2["name"])}: {E(PROFIL2["education"])}', _ozet_satiri(zaman, toplam, yeni, acil),
                       E(bekle or groq_notu).lstrip("— ").strip()), zaman)


def _kart_tarih_verisi(a):
    """Kartın veri öznitelikleri: son başvuru, (biliniyorsa) sonuç/sınav tarihi ve aynı ilanın bütün bağlantıları.
    docs/uygulama.js "Başvurdum" formunu bunlarla doldurur ve kartı kayıtlı başvuruyla eşleştirir."""
    son = a.get("_bitis")
    bas = tarih_ayrisir(a.get("basvuruBaslangic"))
    sonuc = tarih_ayrisir(a.get("sonucTarihi"))
    linkler = [a.get("link")] + [l for _, l in (a.get("_digerleri") or [])]
    return (f'data-baslangic="{bas.isoformat() if bas else ""}" '
            f'data-son="{son.isoformat() if son else ""}" data-sonuc="{sonuc.isoformat() if sonuc else ""}" '
            f'data-linkler="{E(" ".join(l for l in linkler if l))}"')


def arsiv_ilanlari(ads, bugun_tarih=None):
    """Veritabanında ilgili bulunmuş bütün ilanlar: aktif, süresi dolan ve kaynaktan kalkanlar (hiçbiri kaybolmaz).
    İki profil ayrı döner; aynı ilanın kopyaları birleştirilir; son başvuru tarihi en yeni olan önde."""
    v, b = [], []
    for key, k in ads.items():
        temel = {"link": k.get("url_gercek") or key, "_kaynak": k.get("kaynak"), "_baslik": k.get("baslik"),
                 "_ilk": k.get("first_seen"), "_son_gorulme": k.get("last_seen"),
                 "_imza": imza(k.get("metin") or k.get("p2metin"))}
        an, _ = dogrula(k.get("analiz"), k.get("baslik", ""))
        if an and an.get("kategori") in ("BOLUM", "TUM_LISANS", "ARS_GOR"):
            a = dict(an)
            a.update(temel)
            a["_bitis"] = tarih_ayrisir(an.get("basvuruBitis"))
            a["_il"] = il_bul(an.get("gorevYeri"), an.get("kurum"), k.get("baslik"), an.get("pozisyon"),
                              (k.get("metin") or "")[:800])
            v.append(a)
        an2 = (k.get("p2") or {}).get("analiz")
        if an2 and an2.get("kategori") in ("ENGELLI_KADRO", "ANESTEZI_SAGLIK", "ONLISANS"):
            a = dict(an2)
            a.update(temel)
            a["_p2"] = True
            a["_bitis"] = tarih_ayrisir(an2.get("basvuruBitis"))
            a["_il"] = il_bul(an2.get("gorevYeri"), an2.get("kurum"), k.get("baslik"), an2.get("pozisyon"),
                              (k.get("metin") or k.get("p2metin") or "")[:800])
            b.append(a)
    v = (birlestir([a for a in v if a["kategori"] != "ARS_GOR"], ("BOLUM", "TUM_LISANS"))
         + birlestir([a for a in v if a["kategori"] == "ARS_GOR"], ("ARS_GOR",)))
    b = birlestir(b, ("ENGELLI_KADRO", "ANESTEZI_SAGLIK", "ONLISANS"))
    sira = _arsiv_sira(bugun_tarih or TR_NOW.date())
    return sorted(v, key=sira), sorted(b, key=sira)


def _arsiv_sira(bugun_tarih):
    def sira(a):       # önce süresi en yakın biten aktifler, sonra tarihi belirsizler, en sonda yeni → eski süresi dolanlar
        b_ = a.get("_bitis")
        if b_ and b_ >= bugun_tarih:
            return (0, b_.toordinal())
        if not b_:
            return (1, -(tarih_ayrisir(a.get("_ilk")) or datetime.date.min).toordinal())
        return (2, -b_.toordinal())
    return sira


def arsiv_ilanlari3(ads, bugun_tarih=None):
    """Üçüncü profilin veritabanındaki bütün ilgili ilanları (gizleme kuralına takılanlar hariç)."""
    y = []
    for key, k in ads.items():
        an = (k.get("p3") or {}).get("analiz")
        if an and an.get("kategori") in P3_KATEGORILER and not dogrula3(an, k.get("baslik", "")):
            a = p3_karti(k, key, an)
            a["_son_gorulme"] = k.get("last_seen")
            if not profil3_kontrol(a)[0]:
                y.append(a)
    return sorted(birlestir(y, P3_KATEGORILER), key=_arsiv_sira(bugun_tarih or TR_NOW.date()))


def arsiv_karti(a, bugun_tarih=None):
    """Arşiv için sade kart (arama, işaretleme ve ilana gitme için yeterli bilgi)."""
    I = report_ui.ic
    bugun_tarih = bugun_tarih or TR_NOW.date()
    bitis = a.get("_bitis")
    baslamadi = "0"
    if bitis and bitis >= bugun_tarih:
        g = (bitis - bugun_tarih).days
        aktif, urg = "1", ("today" if g <= 0 else "soon" if g <= 3 else "week" if g <= 7 else "later")
        durum = f'{I("clock")} ' + ("Bugün son gün" if g <= 0 else f"{g} gün kaldı")
        bas = tarih_ayrisir(a.get("basvuruBaslangic"))
        if bas and bas > bugun_tarih:
            baslamadi, urg = "1", "none"
            durum = f'{I("calendar")} {bas.strftime("%d.%m.%Y")}’de başlıyor'
    elif bitis:
        aktif, urg, durum = "0", "none", f'{I("hourglass")} Süresi doldu'
    else:
        aktif, urg, durum = "", "none", f'{I("clock")} Son tarih belirtilmemiş'
    due = (f'<div class="due" data-urg="{urg}"><b>{durum}</b>'
           + (f'<small>Son: {bitis.strftime("%d.%m.%Y")}</small>' if bitis else "") + "</div>")
    baslik = poz_adi(a) or a.get("_baslik")
    il = a.get("_il") or ""
    link = E(a.get("link"))
    kadro = f' · {E(a["kadroSayisi"])} kadro' if a.get("kadroSayisi") else ""
    ilk = tarih_ayrisir(a.get("_ilk"))
    son_g = tarih_ayrisir(a.get("_son_gorulme"))
    gorulme = ((f' · ilk görülme {ilk.strftime("%d.%m.%Y")}' if ilk else "")
               + (f' · son görülme {son_g.strftime("%d.%m.%Y")}' if son_g and son_g != bugun_tarih else ""))
    diger = ""
    if a.get("_digerleri"):
        diger = (f'<span class="note">{I("link")} Aynı ilan: '
                 + " · ".join(f'<a href="{E(l)}" target="_blank" rel="noopener">{E(k)}</a>' for k, l in a["_digerleri"])
                 + "</span>")
    arama = _tr_kucuk(" ".join(str(x or "") for x in (baslik, a.get("kurum"), a.get("_kaynak"), a.get("kisaOzet"),
                                                      a.get("kpssTuru"), a.get("ekSartlar"), il, a.get("engelliBilgi"))))
    ozet = f'<p class="sum">{E(a.get("kisaOzet"))}</p>' if a.get("kisaOzet") else ""
    return (f'<article class="card mini" data-urg="{urg}" data-days="" data-new="0" data-warn="0" data-fit="0" '
            f'data-aktif="{aktif}" data-baslamadi="{baslamadi}" data-kurum="{E(a.get("kurum"))}" {_kart_tarih_verisi(a)} data-q="{E(arama)}">'
            f'<div class="top"><div class="main"><a class="ttl" href="{link}" target="_blank" rel="noopener">{E(baslik)}</a>'
            f'<div class="kurum">{I("building")}<span>{E(a.get("kurum"))}{kadro}</span></div>'
            + (f'<div class="yer">{I("pin")}<b>{E(il)}</b></div>' if il else "")
            + f'</div>{due}</div>{ozet}'
            f'<div class="actions"><a class="btn" href="{link}" target="_blank" rel="noopener">İlana git {I("external")}</a>'
            f'<span class="note">Kaynak: {E(a.get("_kaynak"))}{gorulme}</span>{diger}</div></article>')


def build_arsiv(ads, bugun_tarih=None):
    """docs/arsiv.html: iki profilin bütün ilgili ilanları, süresi dolanlar dahil; arama ve filtreyle."""
    bugun_tarih = bugun_tarih or TR_NOW.date()
    v, b = arsiv_ilanlari(ads, bugun_tarih)
    y = arsiv_ilanlari3(ads, bugun_tarih)

    def kartlar(items):
        return "\n".join(arsiv_karti(a, bugun_tarih) for a in items) or '<p class="empty">Henüz ilan yok.</p>'

    aktif = sum(1 for a in v + b + y if a.get("_bitis") and a["_bitis"] >= bugun_tarih
                and not ((tarih_ayrisir(a.get("basvuruBaslangic")) or bugun_tarih) > bugun_tarih))
    v_ad, b_ad, y_ad = E(PROFIL["name"]), E(PROFIL2["name"]), E(PROFIL3["name"])
    govde = (
        '<p class="note">Şimdiye kadar bulunan bütün ilgili ilanlar burada kalır: süresi dolanlar ve kaynak '
        'sitelerden kalkanlar dahil. Kurum, şehir ya da pozisyon yazarak arayabilirsin. Başvurduğun ve '
        '“uygun değil” dediğin ilanlar ayrı sekmelere taşınır.</p>'
        + report_ui.toolbar([("arsiv-v", f"{PROFIL['name']}: lisans"), ("arsiv-b", f"{PROFIL2['name']}: önlisans & engelli"),
                             ("arsiv-y", f"{PROFIL3['name']}: usta & lise")],
                            report_ui.ARSIV_CHIPS)
        + report_ui.section("arsiv-v", f"{v_ad}: {E(PROFIL['education'])}", len(v), kartlar(v), icon="target")
        + report_ui.section("arsiv-b", f"{b_ad}: {E(PROFIL2['education'])}", len(b), kartlar(b), icon="access")
        + report_ui.section("arsiv-y", f"{y_ad}: {E(PROFIL3['education'])}", len(y), kartlar(y), icon="wrench"))
    zaman = TR_NOW.strftime('%d.%m.%Y %H:%M')
    return report_ui.page(
        "İlan Arşivi", govde, "arsiv",
        report_ui.hero("İlan arşivi", f"{len(v) + len(b) + len(y)} ilan · {aktif} tanesinin başvurusu sürüyor"), zaman)


def arsiv_yaz(ads=None):
    if ads is None:
        ads = load_state()["ads"]
    with open("docs/arsiv.html", "w", encoding="utf-8") as f:
        f.write(build_arsiv(ads))


def build_debug():
    parts = []
    for d in DEBUG:
        img = f'<img src="{d["img"]}" alt="ekran görüntüsü" loading="lazy">' if d.get("img") else "<p class=note>(ekran görüntüsü yok)</p>"
        xhr = "\n".join(f'{x["method"]} {x["status"]} {x["url"]}'
                        + (f'\n   gövde: {x["post"]}' if x.get("post") else "")
                        + (f'\n   yanıt: {x["preview"]}' if x.get("preview") else "")
                        for x in XHR.get(d["name"], [])[:25]) or "(yok)"
        parts.append(report_ui.panel(
            f'<b>{E(d["name"])}</b> <small>{E(d["note"])}</small>',
            f'<p class="note"><b>Son URL:</b> {E(d.get("url"))}<br><b>Başlık:</b> {E(d.get("title"))}</p>{img}'
            f'<h3>Sayfa metni (ilk 1500 karakter)</h3><pre>{E(d.get("body"))}</pre>'
            f'<h3>Bulunan linkler (ilk 40)</h3><pre>{E(d.get("links"))}</pre>'
            f'<h3>Arka plan (XHR/fetch) istekleri</h3><pre>{E(xhr)}</pre>', icon="wrench"))
    zaman = TR_NOW.strftime("%d.%m.%Y %H:%M")
    return report_ui.page("Tanı", "".join(parts), "debug",
                          report_ui.hero("Tanı sayfası", f"{zaman} · {len(DEBUG)} adım", ""), zaman)


def snapshot(page, idx, name, note):
    """Tanı sayfası için ekran görüntüsü + metin + link örnekleri."""
    if not DIAGNOSE:
        return
    rec = {"name": name, "note": note}
    try:
        rec["url"] = page.url
        rec["title"] = page.title()
        rec["body"] = (page.inner_text("body") or "")[:1500]
        rec["links"] = "\n".join(
            f'{(a.inner_text() or "").strip()[:70]!r} -> {(a.get_attribute("href") or "")[:110]}'
            for a in page.query_selector_all("a")[:40])
        path = f"docs/debug/s{idx}.jpg"
        page.screenshot(path=path, type="jpeg", quality=45)
        rec["img"] = f"debug/s{idx}.jpg"
    except Exception as e:
        rec["body"] = f"(tanı alınamadı: {str(e)[:150]})"
    DEBUG.append(rec)


# ---------------- ANA AKIŞ ----------------
def sonuc_metni(k):
    if k.get("kaynak") == SBB_ADI and not k.get("detail_checked"):
        if str(k.get("sonuc") or "").endswith("DETAY OKUNAMADI"):
            return f"DETAY OKUNAMADI — {k.get('hata') or 'neden kaydedilmedi'} (SBB; yeniden denenecek)"
        return "SBB: yalnız liste kaydı (detay okunmuyor)"
    if not k.get("detail_checked") and not k.get("analiz"):
        if k.get("sonuc") == "DETAY OKUNAMADI":
            return f"DETAY OKUNAMADI — {k.get('hata') or 'neden kaydedilmedi'} (yeniden denenecek)"
        if k.get("sonuc") == "DETAY LİNKİ BULUNAMADI":
            return "DETAY LİNKİ BULUNAMADI (manuel kontrol gerekli)"
        return "BEKLEMEDE (detay kuyruğu)"
    an = k.get("analiz")
    if an:
        return an.get("kategori", "?")
    if k.get("bitti"):
        return k.get("sonuc", "bitti")
    if k.get("sonuc") == "DETAY OKUNAMADI":
        return f"DETAY OKUNAMADI — {k.get('hata') or 'neden kaydedilmedi'} (yeniden denenecek)"
    if k.get("metin"):
        return "BEKLEMEDE (Groq analizi)"
    return "BEKLEMEDE (detay kuyruğu)"


def ilan_hash(baslik, metin):
    return hashlib.sha256(f"{baslik}\n{metin}".encode("utf-8")).hexdigest()


def kaynak_durumu(ham, note):
    if note.startswith("HATA:"):
        return "HATA"
    if "EKSİK" in note:
        return "ŞÜPHELİ (eksik okundu)"
    if "okunamayanlar:" in note:
        return "KISMİ (bazı ilanların içeriği okunamadı)"
    match = re.search(r"sitede toplam:\s*(\d+), okunan:\s*(\d+)", note)
    if match:
        return "OK" if int(match.group(2)) >= int(match.group(1)) else "ŞÜPHELİ (eksik okundu)"
    if "bugünkü ilan sayfası yok" in note:
        return "BOŞ (sayfa yok; kontrol edin)"
    if "aktif ilan tablosu boş" in note:
        return "KISMİ (boş tablo; doğrulanmalı)"
    if "aktif ilan yok" in note:
        return "BOŞ (site ilan olmadığını bildiriyor)"
    if ham == 0:
        return "ŞÜPHELİ (0 ham kayıt)"
    return "KISMİ (tamlık doğrulanmadı)"


def main():
    gemini_model_dogrula()          # taranmış PDF/görsel okuma Gemini'ye bağlı: çalışan modeli baştan seç
    state = load_state()
    ads = state["ads"]
    log_rows, bugun = [], set()
    fresh_content_keys = set()
    run_metrics = {
        "total_ads": 0,
        "new_ads": 0,
        "details_read": 0,
        "details_reused": 0,
        "detail_errors": 0,
        "analysis_errors": 0,
        "detail_skipped": 0,        # yalnız raporda gösterilir (veritabanı şemasında yok)
    }

    def on_resp(resp):
        if not CAPTURE["on"]:
            return
        try:
            req = resp.request
            if req.resource_type not in ("xhr", "fetch"):
                return
            lst = XHR.setdefault(CAPTURE["name"], [])
            if len(lst) >= 40:
                return
            item = {"url": resp.url[:200], "status": resp.status, "method": req.method,
                    "post": (req.post_data or "")[:200]}
            if "json" in (resp.headers.get("content-type", "")) and len([x for x in lst if x.get("preview")]) < 12:
                try:
                    item["preview"] = resp.text()[:300]
                except Exception:
                    pass
            lst.append(item)
        except Exception:
            pass

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(user_agent=BROWSER_UA, ignore_https_errors=True, locale="tr-TR")
        ctx.on("response", on_resp)
        list_page, detail_page = ctx.new_page(), ctx.new_page()
        source_batches = []
        analiz_kuyrugu, log_by_name, analiz2_kuyrugu, akademik_kuyrugu, analiz3_kuyrugu = [], {}, [], [], []
        havuz_eleme, havuz_ilgisiz = [], []      # ikinci yapay zekânın denetleyeceği elenmiş ilanlar (bu çalıştırmada işlenenler)

        # Stage 1: collect every source before spending time or quota on analysis.
        for idx, (name, fn) in enumerate(SOURCES):
            saat = datetime.datetime.now(ZoneInfo("Europe/Istanbul")).strftime("%H:%M:%S")
            CAPTURE.update(on=True, name=name)
            entries, ham, note, son_hata = [], 0, "", None
            for deneme in range(1, 4):          # geçici ağ hatalarına karşı 3 deneme
                try:
                    if fn in (fetch_resmi_gazete, fetch_sbb_kamu_ilan):
                        entries, ham, note = fn(list_page, ads)
                    else:
                        entries, ham, note = fn(list_page)
                    son_hata = None
                    if deneme > 1:
                        note += f" (deneme {deneme}'de başarılı)"
                    break
                except Exception as e:
                    son_hata = e
                    print(f"HATA ({name}) deneme {deneme}/3: {e}")
                    time.sleep(15 * deneme)
            if son_hata is not None:
                CAPTURE["on"] = False
                entries, ham = [], 0
                note = f"HATA: {hata_sinifla(son_hata)} — 3 deneme başarısız. Ayrıntı: {str(son_hata)[:160]}"
            CAPTURE["on"] = False
            snapshot(list_page, idx, name, note)
            source_batches.append({"idx": idx, "name": name, "entries": entries,
                                  "ham": ham, "note": note, "saat": saat,
                                  "details_read": 0, "details_reused": 0})
            for e in entries:
                key = e["link"]
                bugun.add(key)
                k = ads.get(key)
                if k is None:
                    k = {"first_seen": TODAY, "kaynak": name,
                         "baslik": e.get("title", ""), "kurum": e.get("kurum", "")}
                    run_metrics["new_ads"] += 1
                k.update(last_seen=TODAY, kaynak=name, baslik=e.get("title", k.get("baslik", "")))
                k["detail_level"] = e.get("detail_level", "İlan detay sayfası")
                if e.get("kurum"):
                    k["kurum"] = e["kurum"]
                if e.get("url_gercek"):
                    k["url_gercek"] = e["url_gercek"]
                if e.get("content") and not k.get("metin"):
                    k["metin"] = e["content"][:metin_siniri(k.get("baslik"))]
                    fresh_content_keys.add(key)
                k["detail_checked"] = bool(k.get("metin") or k.get("p2metin") or kayitli_analiz_var(k)) or (
                    name == SBB_ADI and bool(k.get("metin_hash")))
                ads[key] = k
            save_state(state)

        # Stage 2: read details and classify the already-collected listings.
        for batch in source_batches:
            idx, name, entries = batch["idx"], batch["name"], batch["entries"]
            okunan = ilgili = 0
            detail_reads = detail_reused = 0
            for e in entries:
                key = e["link"]
                k = ads.get(key)
                baslik = e.get("title", "")
                if zaman_doldu():
                    continue
                if (e.get("detail_level", "").startswith("Satır düzeyi")
                        and not (k.get("metin") or k.get("p2metin") or kayitli_analiz_var(k))):
                    k = ads[key]
                    k.update(detail_checked=False, sonuc="DETAY LİNKİ BULUNAMADI")
                    run_metrics["detail_errors"] += 1
                    continue
                if name == SBB_ADI and not e.get("content") and not (k.get("metin") or k.get("p2metin")):
                    k = k or {"first_seen": TODAY, "kaynak": name, "baslik": baslik}
                    if k.get("metin_hash"):                        # önceki günlerde okunmuş: sonuç korunur
                        k.update(last_seen=TODAY, detail_checked=True)
                        detail_reused += 1
                    else:
                        k.update(last_seen=TODAY, detail_checked=False, bitti=True,
                                 sonuc="SBB: DETAY OKUNAMADI" if e.get("hata") else "SBB: yalnız liste (detay okunmuyor)",
                                 hata=e.get("hata") or "")
                    if e.get("hata"):
                        run_metrics["detail_errors"] += 1
                    ads[key] = k
                    continue

                if not (k.get("metin") or k.get("p2metin")) and kayitli_analiz_var(k):
                    detail_reused += 1
                    continue
                if k.get("metin") or k.get("p2metin"):
                    metin = k.get("metin") or k["p2metin"]
                    if key in fresh_content_keys:
                        detail_reads += 1
                        fresh_content_keys.discard(key)
                    else:
                        detail_reused += 1
                else:
                    if not e.get("content") and okuma_ertele(k):
                        k["last_seen"] = TODAY           # önceki "DETAY OKUNAMADI" sonucu ve nedeni korunur
                        run_metrics["detail_skipped"] += 1
                        continue
                    if e.get("content"):
                        metin = e["content"]
                    elif name in ISKUR_HARITA_URLS:
                        metin = read_iskur_pdf(detail_page, key)
                    elif name == MEMURLAR_ADI:
                        metin = read_memurlar(detail_page, key)
                    else:
                        metin = read_detail(detail_page, key)
                    if metin:
                        detail_reads += 1
                if not metin:
                    k = k or {"first_seen": TODAY, "kaynak": name, "baslik": baslik}
                    k.update(last_seen=TODAY, detail_checked=False, sonuc="DETAY OKUNAMADI",
                             hata=DETAY_HATA.get(key, "bilinmeyen neden"))
                    okuma_basarisiz_say(k, k["hata"])
                    ads[key] = k
                    run_metrics["detail_errors"] += 1
                    continue
                okunan += 1
                k = k or {"first_seen": TODAY, "kaynak": name, "baslik": baslik,
                          "kurum": e.get("kurum", "")}
                metin_hash = ilan_hash(baslik, metin)
                degisti = k.get("metin_hash") != metin_hash
                k.update({"last_seen": TODAY, "metin_len": len(metin), "metin_hash": metin_hash,
                          "detail_checked": True, "metin": metin[:metin_siniri(baslik)]})
                k.pop("detail_error", None)
                k.pop("hata", None)
                k.pop("okuma_deneme", None)
                k.pop("okuma_son", None)
                # İkinci profil (önlisans/engelli): metin burada elde olduğu için anahtar kelime süzgeci uygulanır
                p2 = k.get("p2") or {}
                if degisti or p2.get("v") != P2_VERSION:
                    aday2 = bool(not AKADEMIK_BASLIK.search(baslik) and ADAY2_ANAHTAR.search(metin + " " + baslik))
                    p2 = {"v": P2_VERSION, "aday": aday2}
                    k["p2"] = p2
                    k.pop("p2metin", None)
                if p2.get("aday") and not p2.get("analiz"):
                    k["p2metin"] = metin[:8000]
                    analiz2_kuyrugu.append((oncelik2(baslik, metin), key, baslik, metin))
                # Üçüncü profil (ortaöğretim · usta/mekanik): ilan metni SQLite'ta kalıcı, ayrı kopya gerekmez
                p3 = k.get("p3") or {}
                if degisti or p3.get("v") != P3_VERSION:
                    p3 = {"v": P3_VERSION,
                          "aday": bool(not AKADEMIK_BASLIK.search(baslik) and ADAY3_ANAHTAR.search(metin + " " + baslik))}
                    k["p3"] = p3
                if p3.get("aday") and not p3.get("analiz"):
                    analiz3_kuyrugu.append((oncelik3(baslik, metin), key, baslik, metin))
                akademik = bool(AKADEMIK_BASLIK.search(baslik))
                # akademik ilanlar eskiden analizsiz eleniyordu: yeni sürümle bir kez yeniden değerlendirilir
                akademik_eski = akademik and k.get("ag_v") != ARSGOR_VERSION and not (
                    (k.get("analiz") or {}).get("_pv") == ARSGOR_VERSION
                    and (k.get("analiz") or {}).get("kategori") in ("ARS_GOR", "ILGISIZ"))
                if not degisti and (k.get("bitti") or k.get("analiz")) and not akademik_eski:
                    continue
                k.pop("analiz", None)
                k.pop("bitti", None)
                k.pop("sonuc", None)
                ads[key] = k

                if akademik:
                    k["ag_v"] = ARSGOR_VERSION
                    if akademik_aday(baslik, metin):
                        akademik_kuyrugu.append((0 if re.search(r"araştırma\s+görevlisi|\bar[şs]?\.?\s*gör\b",
                                                                 metin + " " + baslik, re.I) else 1,
                                                 key, baslik, metin, name))
                    else:
                        k.update(bitti=True, sonuc="ILGISIZ (akademik kadro)")
                    continue
                if not ADAY_ANAHTAR.search(metin + " " + e.get("title", "")):
                    if len(metin) < 300 and not e.get("content"):
                        # çok kısa metin = sayfa gerçekten okunamadı; "ilgisiz" demek yanlış olur
                        k.update(bitti=True, sonuc="METİN KISA — OKUNAMADI")
                    else:
                        k.update(bitti=True, sonuc="ADAY DEĞİL (anahtar kelime yok)")
                        if len(metin) >= 300 and not (k.get("p2") or {}).get("aday"):
                            havuz_eleme.append({"kaynak": name, "baslik": baslik, "link": key, "metin": metin[:6000],
                                                "karar": "anahtar kelime süzgeci"})
                    continue

                analiz_kuyrugu.append((oncelik(baslik, metin) + (5 if name == MEMURLAR_ADI else 0),
                                       key, baslik, metin, name))

            batch["details_read"] = detail_reads
            batch["details_reused"] = detail_reused
            run_metrics["details_read"] += detail_reads
            run_metrics["details_reused"] += detail_reused
            durum = kaynak_durumu(batch["ham"], batch["note"])
            log_rows.append([batch["saat"], name, batch["ham"], okunan, ilgili, durum, batch["note"]])
            log_by_name[name] = log_rows[-1]
            save_state(state)

        # Stage 3: kota sınırlıyken en umut verici ilanlardan başlayarak analiz et
        if GROQ_API_KEY:
            analiz_kuyrugu.sort(key=lambda x: x[0])
            print(f"Analiz kuyruğu: {len(analiz_kuyrugu)} ilan")
            for sayac, (_, key, baslik, metin, name) in enumerate(analiz_kuyrugu, 1):
                if GROQ_DEAD or zaman_doldu():
                    break
                sonuc = analiz(baslik, metin)
                if not GROQ_DEAD:
                    time.sleep(GROQ_SLEEP_SEC)
                if not sonuc:
                    run_metrics["analysis_errors"] += 1
                    continue
                k = ads[key]
                k["analiz"] = sonuc
                k["bitti"] = True
                if sonuc.get("kategori") == "ILGISIZ":
                    havuz_ilgisiz.append({"kaynak": name, "baslik": baslik, "link": key, "metin": metin[:6000],
                                          "karar": "ILGISIZ (" + str(sonuc.get("kanit") or "")[:80] + ")"})
                if sonuc.get("kategori") in ("BOLUM", "TUM_LISANS") and name in log_by_name:
                    log_by_name[name][4] += 1
                if sayac % 10 == 0:
                    save_state(state)
            save_state(state)

        # Stage 3a: akademik kadrolar (araştırma / öğretim görevlisi) — birinci profil, ayrı bölüm
        ag_denenen = 0
        if GROQ_API_KEY:
            akademik_kuyrugu.sort(key=lambda x: x[0])
            print(f"Akademik kadro analiz kuyruğu: {len(akademik_kuyrugu)} ilan")
            for _, key, baslik, metin, name in akademik_kuyrugu:
                if GROQ_DEAD or zaman_doldu() or ag_denenen >= ARSGOR_MAX_ANALIZ:
                    break
                ag_denenen += 1
                sonuc = analiz_akademik(baslik, metin)
                if not GROQ_DEAD:
                    time.sleep(GROQ_SLEEP_SEC)
                if not sonuc:
                    run_metrics["analysis_errors"] += 1
                    continue
                ads[key]["analiz"] = sonuc
                ads[key]["bitti"] = True
                if sonuc.get("kategori") == "ARS_GOR" and name in log_by_name:
                    log_by_name[name][4] += 1
                if ag_denenen % 10 == 0:
                    save_state(state)
            save_state(state)

        # Stage 3b: ikinci profil analizi (birinci profilden artan kotayla)
        p2_denenen = 0
        if GROQ_API_KEY:
            analiz2_kuyrugu.sort(key=lambda x: x[0])
            print(f"İkinci profil analiz kuyruğu: {len(analiz2_kuyrugu)} ilan")
            for _, key, baslik, metin in analiz2_kuyrugu:
                if GROQ_DEAD or zaman_doldu() or p2_denenen >= P2_MAX_ANALIZ:
                    break
                p2_denenen += 1
                sonuc = analiz2(baslik, metin)
                if not GROQ_DEAD:
                    time.sleep(GROQ_SLEEP_SEC)
                if not sonuc:
                    run_metrics["analysis_errors"] += 1
                    continue
                ads[key]["p2"]["analiz"] = sonuc
                ads[key].pop("p2metin", None)
                if p2_denenen % 10 == 0:
                    save_state(state)
            save_state(state)

        # Stage 3c: üçüncü profil analizi (ortaöğretim · usta/mekanik; kalan kotayla)
        p3_denenen = 0
        if GROQ_API_KEY:
            analiz3_kuyrugu.sort(key=lambda x: x[0])
            print(f"Üçüncü profil analiz kuyruğu: {len(analiz3_kuyrugu)} ilan")
            for _, key, baslik, metin in analiz3_kuyrugu:
                if GROQ_DEAD or zaman_doldu() or p3_denenen >= P3_MAX_ANALIZ:
                    break
                p3_denenen += 1
                sonuc = analiz3(baslik, metin)
                if not GROQ_DEAD:
                    time.sleep(GROQ_SLEEP_SEC)
                if not sonuc:
                    run_metrics["analysis_errors"] += 1
                    continue
                ads[key]["p3"]["analiz"] = sonuc
                if p3_denenen % 10 == 0:
                    save_state(state)
            save_state(state)

        # Stage 4: ikinci yapay zekâ — elenen ilanlardan örnek alıp bağımsız yeniden okut
        denetim = None
        if GROQ_API_KEY and (havuz_eleme or havuz_ilgisiz):
            try:
                denetim = ikinci_goz(havuz_eleme, havuz_ilgisiz)
            except Exception as e:
                print("İkinci göz hatası:", e)

        browser.close()

    # Rapor verileri
    bolum, tum, dolmus, yeni_sayisi, okunanlar = [], [], [], 0, []
    akademik = []                           # araştırma / öğretim görevlisi kadroları (ARS_GOR)
    kanitsiz = []
    ilgili_say = {}
    bugun_tarih = TR_NOW.date()
    for key in bugun:
        k = ads.get(key)
        if not k:
            continue
        yeni = k.get("first_seen") == TODAY and TODAY != state.get("first_run")
        an, neden = dogrula(k.get("analiz"), k.get("baslik", ""))
        if k.get("kaynak") == SBB_ADI and not k.get("detail_checked"):   # içeriği okunmamış SBB kaydı analiz sayılmaz
            an, neden = None, None
        sonuc = sonuc_metni(k)
        if neden:
            sonuc = f"ILGISIZ ({neden})"
        ilgili = bool(an and an.get("kategori") in ("BOLUM", "TUM_LISANS", "ARS_GOR"))
        bitis = tarih_ayrisir(an.get("basvuruBitis")) if ilgili else None
        sure_doldu = bool(bitis and bitis < bugun_tarih)
        if ilgili and sure_doldu:
            sonuc = f"SÜRESİ DOLMUŞ ({bitis.strftime('%d.%m.%Y')}) — {an['kategori']}"
        okunanlar.append({"kaynak": k.get("kaynak"), "baslik": k.get("baslik"),
                          "link": (k.get("url_gercek") or SBB_ANA) if k.get("kaynak") == SBB_ADI else key,
                          "len": k.get("metin_len", "?"), "duzey": k.get("detail_level", "?"),
                          "sonuc": sonuc, "yeni": yeni})
        if ilgili and not sure_doldu and kanit_yok(an):
            # kanıt yoksa kart yerine elle kontrol listesine: yanlış-pozitif kartı önler
            kanitsiz.append({"kaynak": k.get("kaynak"), "baslik": (poz_adi(an) or k.get("baslik") or "")[:160],
                             "link": key, "neden": "ilgili olduğuna dair kanıt bulunamadı"})
            sonuc = "KANIT YOK — elle kontrol listesinde"
            okunanlar[-1]["sonuc"] = sonuc
            ilgili = False
        if ilgili:
            a = dict(an)
            a.update({"link": k.get("url_gercek") or key, "_kaynak": k.get("kaynak"), "_baslik": k.get("baslik"),
                      "_yeni": yeni, "_bitis": bitis, "_ilk": k.get("first_seen"), "_imza": imza(k.get("metin")),
                      "_il": il_bul(an.get("gorevYeri"), an.get("kurum"), k.get("baslik"), an.get("pozisyon"),
                                    (k.get("metin") or "")[:800])})
            if sure_doldu:
                dolmus.append(a)
            else:
                ilgili_say[k.get("kaynak")] = ilgili_say.get(k.get("kaynak"), 0) + 1
                {"BOLUM": bolum, "ARS_GOR": akademik}.get(a["kategori"], tum).append(a)
    # BOLUM ve TUM_LISANS birlikte birleştirilir: aynı ilanı iki kaynak farklı kategoriye koyabiliyor
    kartlar = birlestir(bolum + tum, ("BOLUM", "TUM_LISANS"))
    bolum = [c for c in kartlar if c["kategori"] == "BOLUM"]
    tum = [c for c in kartlar if c["kategori"] != "BOLUM"]
    dolmus = birlestir(dolmus, ("BOLUM", "TUM_LISANS"))
    akademik = birlestir(akademik, ("ARS_GOR",))
    for c in bolum + tum + akademik:      # "yeni": kartın en eski kaynağı bugün görülmüşse; sayı da kartlar üzerinden
        c["_yeni"] = c.get("_ilk") == TODAY and TODAY != state.get("first_run")
        c["_tecrube"] = tecrube_yili(c)
        c["_uygunsuz"] = uygunluk(c, PROFIL)
        c["_uyum"] = uyum_puani(c, PROFIL)
    yetmeyen = [c for c in bolum + tum + akademik if c["_uygunsuz"]]
    akademik = [c for c in akademik if not c["_uygunsuz"]]
    bolum = [c for c in bolum if not c["_uygunsuz"]]
    tum = [c for c in tum if not c["_uygunsuz"]]
    yeni_sayisi = sum(1 for c in bolum + tum + akademik if c["_yeni"])
    elle = sbb_yalniz(ads, bugun) + kisa_metinliler(ads, bugun) + kanitsiz
    for u in RG_OKUNAMAYAN:
        elle.append({"kaynak": "Resmî Gazete", "baslik": u.rsplit("/", 1)[-1], "link": u,
                     "neden": "PDF metni okunamadı (taranmış görüntü olabilir)"})
    for r in log_rows:                      # tablodaki "İlgili": bugün listede olan, süresi dolmamış ilgili ilanlar
        r[4] = ilgili_say.get(r[1], 0)
    okunanlar.sort(key=lambda o: (o["kaynak"] or "", o["sonuc"]))
    bekleyen = sum(1 for o in okunanlar if o["sonuc"].startswith("BEKLEMEDE"))
    if bekleyen and not GROQ_API_KEY:
        groq_notu = f"{bekleyen} ilan analiz kuyruğunda; GROQ_API_KEY tanımlı değil."
    elif bekleyen:
        groq_notu = f"{bekleyen} ilan Groq kotası/hatası nedeniyle analiz kuyruğunda."
    else:
        groq_notu = ""
    if GROQ_DEAD_NEDEN:
        groq_notu += " — Groq uyarısı: " + "; ".join(f"{m}: {n}" for m, n in GROQ_DEAD_NEDEN.items())
        if GROQ_MEVCUT:
            groq_notu += " — Groq'ta mevcut modeller: " + ", ".join(GROQ_MEVCUT[:25])

    yeni_dosya = not os.path.isfile(LOG_PATH)
    with open(LOG_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if yeni_dosya:
            w.writerow(["tarih", "saat", "kaynak", "ham_kayit", "detay_okunan", "ilgili", "durum", "not"])
        for r in log_rows:
            w.writerow([TODAY] + r)

    kanit_sorunlu = {}
    for c in bolum + tum + akademik + yetmeyen + dolmus:
        if c.get("_kanit_ok") is False:
            kanit_sorunlu[c.get("_kaynak")] = kanit_sorunlu.get(c.get("_kaynak"), 0) + 1
    butunluk = butunluk_satirlari(okunanlar, ads, kanit_sorunlu)
    run_metrics["total_ads"] = len(ads)
    with open("docs/index.html", "w", encoding="utf-8") as f:
        f.write(build_report(bolum, tum, log_rows, yeni_sayisi, okunanlar, groq_notu, dolmus, elle, yetmeyen,
                           butunluk, denetim, run_metrics, akademik))
    if DIAGNOSE:
        with open("docs/debug.html", "w", encoding="utf-8") as f:
            f.write(build_debug())
    p2_bolumler, p2_dolmus, p2_elle, p2_bekleyen = p2_rapor(ads, bugun, state)
    with open("docs/onlisans.html", "w", encoding="utf-8") as f:
        f.write(build_report2(p2_bolumler, p2_dolmus, p2_elle, p2_bekleyen, groq_notu, run_metrics))
    p3_bolumler, p3_dolmus, p3_elle, p3_bekleyen = p3_rapor(ads, bugun, state)
    with open("docs/ortaogretim.html", "w", encoding="utf-8") as f:
        f.write(build_report3(p3_bolumler, p3_dolmus, p3_elle, p3_bekleyen, groq_notu, run_metrics))
    report_ui.uygulama_sayfalarini_yaz("docs")
    try:
        arsiv_yaz(ads)
    except Exception as e:              # arşiv hatası günlük raporu engellemesin
        print("Arşiv sayfası yazılamadı:", e)
    save_state(state)
    save_run_history(source_batches, log_rows, run_metrics)
    print(
        f"Veritabanı: {run_metrics['total_ads']} ilan · {run_metrics['new_ads']} yeni · "
        f"{run_metrics['details_read']} yeni okunan · {run_metrics['details_reused']} önbellekten · "
        f"{run_metrics['detail_errors']} okuma hatası · {run_metrics['analysis_errors']} analiz hatası"
    )
    print(f"İkinci rapor: engelli {len(p2_bolumler['ENGELLI_KADRO'])}, sağlık {len(p2_bolumler['ANESTEZI_SAGLIK'])}, "
          f"önlisans {len(p2_bolumler['ONLISANS'])}, beklemede {p2_bekleyen}")
    print(f"Üçüncü rapor: usta {len(p3_bolumler['USTA_MEKANIK'])}, sağlık {len(p3_bolumler['SAGLIK_LISE'])}, "
          f"lise {len(p3_bolumler['ORTAOGRETIM'])}, beklemede {p3_bekleyen}")
    print(f"Bitti. Bölüm: {len(bolum)}, Tüm lisans: {len(tum)}, Arş./Öğr. Gör.: {len(akademik)}, Süresi dolmuş: {len(dolmus)}, Yeni: {yeni_sayisi}, Elle kontrol: {len(elle)}, Beklemede: {bekleyen}")


if __name__ == "__main__":
    import sys
    if "--arsiv" in sys.argv:           # yalnız arşiv sayfasını veritabanından üret (tarama yapmaz)
        arsiv_yaz()
        print("docs/arsiv.html yazıldı.")
    else:
        main()
