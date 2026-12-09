/* Kamu İlan Takip: üyelik ve başvuru takibi.
 * Supabase Auth + REST (PostgREST) doğrudan fetch ile kullanılır; harici kütüphane yok.
 * Ayarlar docs/ayarlar.js içindedir. Sayfaların <head> bölümünde ayarlar.js'den sonra yüklenir.
 */
(function () {
  'use strict';

  var A = window.KAMU_AYAR || {};
  var URL_ = String(A.supabaseUrl || '').replace(/\/+$/, '');
  var KEY = String(A.anonKey || '');
  var HAZIR = !!(URL_ && KEY);
  var KUL = A.kullanicilar || {};
  var SK = 'kamu_oturum';
  var dosya = decodeURIComponent(location.pathname.split('/').pop() || '') || 'index.html';
  var GIRIS = dosya === 'giris.html';
  var BASV = dosya === 'basvurular.html';

  function depo(k, v) {
    try {
      if (v === undefined) return localStorage.getItem(k);
      if (v === null) localStorage.removeItem(k); else localStorage.setItem(k, v);
    } catch (e) { return null; }
    return null;
  }
  function oturumOku() { try { return JSON.parse(depo(SK) || 'null'); } catch (e) { return null; } }
  var oturum = oturumOku();

  // Giriş kapısı: üyelik bağlıysa ve oturum yoksa giriş sayfasına.
  if (HAZIR && !oturum && !GIRIS) {
    location.replace('giris.html?d=' + encodeURIComponent(dosya + location.hash));
    return;
  }

  /* ---------- stil (yalnız bu betiğin eklediği parçalar için) ---------- */
  var CSS = [
    '.hesap{display:flex;align-items:center;gap:8px}',
    '.kim{display:inline-flex;align-items:center;gap:6px;font-size:13.5px;font-weight:600;color:var(--muted);white-space:nowrap}',
    '.kim b{color:var(--text)}',
    '.tabs .rozet{background:var(--bad);color:#fff;border-radius:999px;font-size:11px;font-weight:700;min-width:18px;padding:0 6px;line-height:18px;text-align:center}',
    'button.btn{font-family:inherit;cursor:pointer}',
    'button.btn:disabled{opacity:.55;cursor:default}',
    '.btn.dolu{background:var(--brand);color:var(--on-brand)}',
    '.btn.dolu:hover{background:var(--brand-ink);border-color:var(--brand-ink)}',
    '.btn.sade{border-color:var(--line);color:var(--text)}',
    '.btn.sade:hover{background:var(--surface2);color:var(--text)}',
    '.btn.iyi{border-color:var(--ok);color:var(--ok)}',
    '.btn.iyi:hover{background:var(--ok);color:var(--on-brand)}',
    '.btn.kotu{border-color:var(--bad);color:var(--bad)}',
    '.btn.kotu:hover{background:var(--bad);color:var(--on-brand)}',
    '.btn.on{background:var(--ok-soft);border-color:transparent;color:var(--ok)}',
    '.btn.on:hover{background:var(--ok);color:var(--on-brand)}',
    '.btn.kucuk{min-height:32px;padding:0 11px;font-size:13px}',
    '.hatirlat{margin:14px 0 0;background:var(--warn-soft);border-radius:14px;padding:12px 16px}',
    '.hatirlat h2{font-size:14.5px;margin:0 0 4px;color:var(--warn);display:flex;gap:8px;align-items:center}',
    '.hatirlat ul{margin:0;padding:0;list-style:none}',
    '.hatirlat li{padding:3px 0;font-size:14px;color:var(--text)}',
    '.hatirlat li a{color:var(--text);font-weight:600}',
    '.hatirlat .zaman{font-weight:700;color:var(--warn)}',
    '.hatirlat .gecti .zaman{color:var(--bad)}',
    '.durum{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:700;border-radius:6px;padding:2px 8px;margin-bottom:6px}',
    '.durum.warn{background:var(--warn-soft);color:var(--warn)}',
    '.durum.brand{background:var(--brand-soft);color:var(--brand-ink)}',
    '.durum.ok{background:var(--ok-soft);color:var(--ok)}',
    '.durum.bad{background:var(--bad-soft);color:var(--bad)}',
    '.durum.muted{background:var(--surface2);color:var(--muted)}',
    '.basv .ttl{font-size:17px}',
    '.basv-ust{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin:4px 0 0}',
    'dialog.basv-dlg{border:1px solid var(--line);border-radius:16px;background:var(--surface);color:var(--text);padding:0;',
    ' width:min(560px,calc(100vw - 24px));max-height:calc(100dvh - 24px);box-shadow:0 20px 50px rgba(0,0,0,.3)}',
    'dialog.basv-dlg::backdrop{background:rgba(10,12,24,.55)}',
    '.basv-dlg form,.giris form{display:grid;grid-template-columns:1fr 1fr;gap:12px 14px}',
    '.basv-dlg form{padding:20px}',
    '.basv-dlg h2{grid-column:1/-1;margin:0;font-size:18px}',
    '.alan{display:flex;flex-direction:column;gap:5px;font-size:13px;font-weight:600;color:var(--muted);min-width:0}',
    '.alan.tam{grid-column:1/-1}',
    '.alan small{font-weight:400}',
    '.alan input,.alan select,.alan textarea{font:inherit;font-weight:400;color:var(--text);background:var(--surface);',
    ' border:1px solid var(--line);border-radius:10px;padding:9px 12px;min-height:42px;width:100%}',
    '.alan textarea{min-height:76px;resize:vertical}',
    '.alan input:focus,.alan select:focus,.alan textarea:focus{outline:2px solid var(--brand);outline-offset:0;border-color:transparent}',
    '.dlg-alt{grid-column:1/-1;display:flex;gap:10px;justify-content:flex-end;flex-wrap:wrap;margin-top:4px}',
    '.hata{grid-column:1/-1;color:var(--bad);font-size:13.5px;margin:0}',
    '.hata:empty{display:none}',
    '.giris{max-width:400px;margin:40px auto 0;background:var(--surface);border:1px solid var(--line);border-radius:16px;padding:24px}',
    '.giris h1{margin:0 0 4px;font-size:22px;letter-spacing:-.01em}',
    '.giris form{grid-template-columns:1fr;margin-top:16px}',
    '.giris .btn{justify-content:center;min-height:44px}',
    'dialog.sonuc-dlg{border:0;border-radius:20px;background:var(--surface);color:var(--text);padding:0;',
    ' width:min(520px,calc(100vw - 24px));max-height:calc(100dvh - 24px);box-shadow:0 24px 60px rgba(0,0,0,.35)}',
    'dialog.sonuc-dlg::backdrop{background:rgba(10,12,24,.6)}',
    '.sonuc-dlg .bas{background:var(--brand);color:var(--on-brand);padding:26px 24px 22px;text-align:center}',
    '.sonuc-dlg .zil{width:64px;height:64px;border-radius:50%;background:rgba(255,255,255,.18);display:grid;place-items:center;margin:0 auto 12px}',
    '.sonuc-dlg .zil .ic{width:34px;height:34px;stroke-width:2;animation:sallan 1.2s ease-in-out 2}',
    '@keyframes sallan{0%,100%{transform:rotate(0)}20%{transform:rotate(14deg)}40%{transform:rotate(-12deg)}60%{transform:rotate(8deg)}80%{transform:rotate(-4deg)}}',
    '.sonuc-dlg h2{margin:0;font-size:clamp(24px,6vw,30px);letter-spacing:-.02em;line-height:1.15}',
    '.sonuc-dlg .bas p{margin:8px 0 0;font-size:15px;opacity:.92}',
    '.sonuc-dlg .govde{padding:8px 20px 4px}',
    '.sonuc-dlg .oge{padding:16px 0;border-bottom:1px solid var(--line)}',
    '.sonuc-dlg .oge:last-child{border-bottom:0}',
    '.sonuc-dlg .oge b{display:block;font-size:17px}',
    '.sonuc-dlg .oge .ne{color:var(--muted);font-size:14px;margin-top:2px}',
    '.sonuc-dlg .oge .ne.gecti{color:var(--bad);font-weight:600}',
    '.sonuc-dlg .dg{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}',
    '.sonuc-dlg .dg .btn{min-height:40px}',
    '.sonuc-dlg .alt{display:flex;justify-content:flex-end;padding:12px 20px 18px}',
    '@media (prefers-reduced-motion:reduce){.sonuc-dlg .zil .ic{animation:none}}',
    '.kamu-toast{position:fixed;left:50%;bottom:20px;transform:translateX(-50%);background:var(--text);color:var(--bg);',
    ' padding:10px 16px;border-radius:10px;font-size:14px;z-index:60;box-shadow:0 6px 20px rgba(0,0,0,.25);max-width:calc(100vw - 32px)}',
    '@media (max-width:640px){.basv-dlg form{grid-template-columns:1fr}.kim{display:none}.basv-ust .btn{flex:1;justify-content:center}}',
    '.basv-dugmeler{display:inline-flex;gap:8px;flex-wrap:wrap;align-items:center}',
    '.card[data-kr]{border-left:5px solid hsl(var(--kr-h) 62% 48%)}',
    '.kr-satir{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px}',
    '.kr{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:700;border-radius:6px;padding:2px 8px;',
    ' background:hsl(var(--kr-h) 75% 93%);color:hsl(var(--kr-h) 65% 27%)}',
    '.kr::before{content:"";width:8px;height:8px;border-radius:50%;background:hsl(var(--kr-h) 62% 48%)}',
    '@media (prefers-color-scheme:dark){:root:not([data-theme="light"]) .kr{background:hsl(var(--kr-h) 35% 21%);color:hsl(var(--kr-h) 80% 80%)}}',
    ':root[data-theme="dark"] .kr{background:hsl(var(--kr-h) 35% 21%);color:hsl(var(--kr-h) 80% 80%)}',
    '.flag.basliyor{background:var(--warn-soft);color:var(--warn)}',
    '.uyg-neden{display:flex;gap:12px;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;',
    ' background:var(--bad-soft);border:1px solid var(--bad);border-radius:12px;padding:12px 14px;margin:0 0 12px}',
    '.uyg-neden .etiket{display:block;font-size:12px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:var(--bad);margin-bottom:3px}',
    '.uyg-neden .metin{display:block;font-size:clamp(17px,2.4vw,20px);font-weight:700;line-height:1.3;color:var(--text);white-space:pre-line;overflow-wrap:anywhere}',
    '.uyg-neden.bos .metin{font-weight:600;color:var(--muted)}',
    '.uyg-neden .btn{flex:none}',
    '.neden-hizli{grid-column:1/-1;display:flex;gap:8px;flex-wrap:wrap}',
    '.neden-hizli button{font:inherit;font-size:13.5px;border:1px solid var(--line);background:var(--surface2);color:var(--text);',
    ' border-radius:999px;padding:7px 12px;min-height:36px;cursor:pointer}',
    '.neden-hizli button[aria-pressed="true"]{background:var(--brand-soft);border-color:var(--brand);color:var(--brand-ink);font-weight:600}',
    '.neden-hizli button:focus-visible{outline:2px solid var(--brand);outline-offset:2px}',
    '.dlg-ilan{grid-column:1/-1;margin:-6px 0 0;color:var(--muted);font-size:14px}',
    '@media print{.hesap,.basv-dugmeler,.hatirlat,.basv .actions{display:none!important}}'
  ].join('\n');
  (function () { var s = document.createElement('style'); s.id = 'kamu-uygulama-css'; s.textContent = CSS; document.head.appendChild(s); })();

  /* ---------- küçük yardımcılar ---------- */
  function esc(x) {
    return String(x == null ? '' : x).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  var YOL = {
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a7 7 0 0 1 14 0v1"/>',
    cikis: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
    arti: '<path d="M12 5v14M5 12h14"/>',
    takvim: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
    tik: '<path d="M20 6 9 17l-5-5"/>',
    carpi: '<path d="M18 6 6 18M6 6l12 12"/>',
    kalem: '<path d="M12 20h9M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    cop: '<path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>',
    zil: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.73 21a2 2 0 0 1-3.46 0"/>',
    saat: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    dis: '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    geri: '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-15-6.7L3 13"/>',
    liste: '<path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>'
  };
  function ik(ad) {
    return '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">' + (YOL[ad] || '') + '</svg>';
  }
  function iki(n) { return (n < 10 ? '0' : '') + n; }
  function bugunISO() { var d = new Date(); return d.getFullYear() + '-' + iki(d.getMonth() + 1) + '-' + iki(d.getDate()); }
  function trTarih(iso) { if (!iso) return ''; var p = String(iso).slice(0, 10).split('-'); return p[2] + '.' + p[1] + '.' + p[0]; }
  function gunFarki(iso) {
    if (!iso) return null;
    var p = String(iso).slice(0, 10).split('-');
    var a = new Date(+p[0], +p[1] - 1, +p[2]), b = new Date(); b.setHours(0, 0, 0, 0);
    return Math.round((a - b) / 864e5);
  }
  function toast(m) {
    [].forEach.call(document.querySelectorAll('.kamu-toast'), function (x) { x.remove(); });
    var t = document.createElement('div'); t.className = 'kamu-toast'; t.setAttribute('role', 'status'); t.textContent = m;
    document.body.appendChild(t); setTimeout(function () { t.remove(); }, 3200);
  }
  function kullaniciAdi(eposta) {
    for (var k in KUL) if (KUL[k] && String(KUL[k].eposta).toLowerCase() === String(eposta).toLowerCase()) return k;
    return String(eposta || '').split('@')[0];
  }
  function guvenliHedef(d) { return /^[\w.-]+\.html(#[\w-]*)?$/.test(d || '') ? d : ''; }

  /* ---------- oturum ---------- */
  function oturumKaydet(j, kadi) {
    oturum = {
      erisim: j.access_token, yenile: j.refresh_token,
      bitis: Date.now() + (j.expires_in || 3600) * 1000,
      kadi: kadi || (oturum && oturum.kadi) || '',
      uid: (j.user && j.user.id) || (oturum && oturum.uid) || ''
    };
    depo(SK, JSON.stringify(oturum));
  }
  function cikis(sebep) {
    var o = oturum; oturum = null; depo(SK, null);
    if (HAZIR && o && o.erisim) {
      try {
        fetch(URL_ + '/auth/v1/logout', { method: 'POST', keepalive: true,
          headers: { apikey: KEY, Authorization: 'Bearer ' + o.erisim } }).catch(function () {});
      } catch (e) {}
    }
    location.href = 'giris.html' + (sebep ? '?s=' + sebep : '');
  }
  function authIstek(tur, govde) {
    return fetch(URL_ + '/auth/v1/token?grant_type=' + tur, {
      method: 'POST', headers: { apikey: KEY, 'Content-Type': 'application/json' }, body: JSON.stringify(govde)
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) { var h = new Error(j.error_description || j.msg || j.message || ('HTTP ' + r.status)); h.durum = r.status; throw h; }
        return j;
      });
    });
  }
  function girisYap(kadi, sifre) {
    kadi = String(kadi || '').trim().toLowerCase();
    var k = KUL[kadi];
    var eposta = k ? k.eposta : (kadi.indexOf('@') > 0 ? kadi : '');
    if (!eposta) return Promise.reject(new Error('Bu kullanıcı adı tanımlı değil.'));
    return authIstek('password', { email: eposta, password: sifre }).then(function (j) {
      oturumKaydet(j, k ? kadi : kullaniciAdi(eposta));
    }, function (e) {
      if (e.durum === 400 || e.durum === 401) throw new Error('Kullanıcı adı veya şifre hatalı.');
      if (e.durum === 429) throw new Error('Çok fazla deneme yapıldı. Biraz bekleyip tekrar deneyin.');
      throw new Error('Giriş yapılamadı. İnternet bağlantınızı kontrol edin.');
    });
  }
  var yenileniyor = null;
  function erisim() {
    if (!oturum) return Promise.reject(new Error('Oturum yok'));
    var taze = oturumOku();                       // başka sekme yenilemiş olabilir
    if (taze && taze.bitis > oturum.bitis) oturum = taze;
    if (oturum.bitis - Date.now() > 60000) return Promise.resolve(oturum.erisim);
    if (!yenileniyor) {
      yenileniyor = authIstek('refresh_token', { refresh_token: oturum.yenile })
        .then(function (j) { oturumKaydet(j); return oturum.erisim; })
        .catch(function (e) { if (e.durum >= 400 && e.durum < 500) cikis('sure'); throw e; })
        .then(function (t) { yenileniyor = null; return t; }, function (e) { yenileniyor = null; throw e; });
    }
    return yenileniyor;
  }
  function api(yol, yontem, govde) {
    return erisim().then(function (t) {
      return fetch(URL_ + '/rest/v1/' + yol, {
        method: yontem || 'GET',
        headers: { apikey: KEY, Authorization: 'Bearer ' + t, 'Content-Type': 'application/json', Prefer: 'return=representation' },
        body: govde ? JSON.stringify(govde) : undefined
      });
    }).then(function (r) {
      if (r.status === 401) { cikis('sure'); throw new Error('Oturum süresi doldu.'); }
      return r.text().then(function (s) {
        var j = null; try { j = s ? JSON.parse(s) : null; } catch (e) {}
        var m = (j && (j.message || j.hint)) || ('Sunucu hatası (' + r.status + ')');
        if (/durum_check/.test(m)) m = 'veritabanı güncellemesi gerekiyor: supabase/002_uygunsuz.sql dosyasını Supabase SQL Editor’da çalıştırın.';
        if (!r.ok) throw new Error(m);
        return j;
      });
    });
  }

  /* ---------- başvuru verisi ---------- */
  var DURUM = {
    bekliyor:   { ad: 'Sonuç bekliyor', ton: 'warn', acik: true },
    surecte:    { ad: 'Sınav / mülakat aşamasında', ton: 'brand', acik: true },
    olumlu:     { ad: 'Olumlu', ton: 'ok' },
    olumsuz:    { ad: 'Olumsuz', ton: 'bad' },
    vazgecildi: { ad: 'Vazgeçildi', ton: 'muted' },
    uygunsuz:   { ad: 'Başvurulamaz / uygun değil', ton: 'muted', disarida: true }
  };
  function acikMi(k) { return !!(DURUM[k.durum] || DURUM.bekliyor).acik; }
  var kayitlar = null, yukleniyor = null;
  function yukle() {
    if (!yukleniyor) {
      yukleniyor = api('basvurular?select=*&order=basvuru_tarihi.desc,created_at.desc').then(function (j) {
        kayitlar = j || []; return kayitlar;
      }, function (e) { yukleniyor = null; throw e; });
    }
    return yukleniyor;
  }
  function kaydetKayit(id, v) {
    var once = id && kayitlar ? kayitlar.filter(function (k) { return k.id === id; })[0] : null;
    if (v.durum === 'olumlu' || v.durum === 'olumsuz') {
      if (!(once && once.sonuclandi_tarihi && once.durum === v.durum)) v.sonuclandi_tarihi = bugunISO();
    } else if (v.durum) {
      v.sonuclandi_tarihi = null;
    }
    var is = id ? api('basvurular?id=eq.' + encodeURIComponent(id), 'PATCH', v) : api('basvurular', 'POST', v);
    return is.then(function (j) {
      var yeni = j && j[0];
      if (!yeni) throw new Error('Kayıt sunucuda bulunamadı.');
      kayitlar = (kayitlar || []).filter(function (k) { return k.id !== yeni.id; });
      kayitlar.unshift(yeni);
      degisti();
      return yeni;
    });
  }
  function silKayit(id) {
    return api('basvurular?id=eq.' + encodeURIComponent(id), 'DELETE').then(function () {
      kayitlar = (kayitlar || []).filter(function (k) { return k.id !== id; }); degisti();
    });
  }
  function hatirlatmalar() {
    return (kayitlar || []).filter(function (k) {
      return acikMi(k) && k.sonuc_tarihi && gunFarki(k.sonuc_tarihi) <= 3;
    }).sort(function (a, b) { return gunFarki(a.sonuc_tarihi) - gunFarki(b.sonuc_tarihi); });
  }
  function kalanMetni(g) {
    if (g === null) return '';
    if (g < 0) return 'Sonuç tarihi ' + (-g) + ' gün önce geçti';
    if (g === 0) return 'Sonuç bugün';
    if (g === 1) return 'Sonuç yarın';
    return 'Sonuca ' + g + ' gün';
  }
  function aciliyet(g) { return g === null ? 'none' : g <= 0 ? 'today' : g <= 3 ? 'soon' : g <= 7 ? 'week' : 'later'; }

  /* ---------- takvim ---------- */
  function icsMetin(s) { return String(s || '').replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\r?\n/g, '\\n'); }
  function sonrakiGun(iso) {
    var p = iso.split('-'), d = new Date(Date.UTC(+p[0], +p[1] - 1, +p[2] + 1));
    return d.getUTCFullYear() + iki(d.getUTCMonth() + 1) + iki(d.getUTCDate());
  }
  function takvimIndir(k) {
    if (!k.sonuc_tarihi) { toast('Önce sonuç tarihini girin.'); return; }
    var gun = k.sonuc_tarihi.replace(/-/g, ''), simdi = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d+/, '');
    var baslik = 'Sonuç: ' + k.kurum + (k.pozisyon ? ' – ' + k.pozisyon : '');
    var aciklama = 'Başvuru: ' + trTarih(k.basvuru_tarihi) + (k.ilan_link ? '\n' + k.ilan_link : '') +
      '\nSonucu Kamu İlan Takip > Başvurularım sayfasında olumlu/olumsuz olarak işaretle.';
    var satir = [
      'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Kamu Ilan Takip//TR', 'CALSCALE:GREGORIAN', 'METHOD:PUBLISH',
      'BEGIN:VEVENT', 'UID:' + k.id + '@kamu-ilan-takip', 'DTSTAMP:' + simdi,
      'DTSTART;VALUE=DATE:' + gun, 'DTEND;VALUE=DATE:' + sonrakiGun(k.sonuc_tarihi),
      'SUMMARY:' + icsMetin(baslik), 'DESCRIPTION:' + icsMetin(aciklama),
      k.ilan_link ? 'URL:' + icsMetin(k.ilan_link) : '',
      'BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:' + icsMetin('Yarın: ' + baslik), 'TRIGGER:-PT15H', 'END:VALARM',
      'BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:' + icsMetin(baslik), 'TRIGGER:PT9H', 'END:VALARM',
      'END:VEVENT', 'END:VCALENDAR'
    ].filter(Boolean).join('\r\n');
    var url = URL.createObjectURL(new Blob([satir], { type: 'text/calendar;charset=utf-8' }));
    var a = document.createElement('a');
    a.href = url; a.download = 'sonuc-' + k.kurum.toLocaleLowerCase('tr').replace(/[^a-z0-9çğıöşü]+/g, '-').slice(0, 40) + '.ics';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
  }
  function googleTakvim(k) {
    var baslik = 'Sonuç: ' + k.kurum + (k.pozisyon ? ' – ' + k.pozisyon : '');
    return 'https://calendar.google.com/calendar/render?action=TEMPLATE&text=' + encodeURIComponent(baslik) +
      '&dates=' + k.sonuc_tarihi.replace(/-/g, '') + '/' + sonrakiGun(k.sonuc_tarihi) +
      '&details=' + encodeURIComponent('Başvuru: ' + trTarih(k.basvuru_tarihi) + (k.ilan_link ? '\n' + k.ilan_link : ''));
  }

  /* ---------- başvuru formu (dialog) ---------- */
  function formAc(v, tamam) {
    v = v || {};
    var d = document.createElement('dialog');
    d.className = 'basv-dlg';
    d.setAttribute('aria-labelledby', 'dlg-baslik');
    var secenek = Object.keys(DURUM).map(function (k) {
      return '<option value="' + k + '"' + ((v.durum || 'bekliyor') === k ? ' selected' : '') + '>' + esc(DURUM[k].ad) + '</option>';
    }).join('');
    d.innerHTML = '<form novalidate>' +
      '<h2 id="dlg-baslik">' + (v.id ? 'Başvuruyu düzenle' : 'Başvuru ekle') + '</h2>' +
      '<label class="alan tam">Kurum *<input name="kurum" required maxlength="300" value="' + esc(v.kurum) + '" placeholder="ör. Adli Tıp Kurumu"></label>' +
      '<label class="alan tam">Pozisyon / ilan başlığı<input name="pozisyon" maxlength="500" value="' + esc(v.pozisyon) + '" placeholder="ör. Sözleşmeli bilişim personeli"></label>' +
      '<label class="alan tam">İlan bağlantısı<input name="ilan_link" type="url" maxlength="2000" value="' + esc(v.ilan_link) + '" placeholder="https://"></label>' +
      '<label class="alan">Başvuru tarihi<input name="basvuru_tarihi" type="date" required value="' + esc(v.basvuru_tarihi || bugunISO()) + '"></label>' +
      '<label class="alan">Sonuç / sınav tarihi<input name="sonuc_tarihi" type="date" value="' + esc(v.sonuc_tarihi) + '">' +
      (v._ipucu ? '<small>' + esc(v._ipucu) + '</small>' : '') + '</label>' +
      '<label class="alan tam">Durum<select name="durum">' + secenek + '</select>' +
      '<small>Sonuç tarihinden 3 gün önce her sayfada hatırlatılırsın; takvime ekleyerek telefon bildirimi de alabilirsin.</small></label>' +
      '<label class="alan tam">Not<textarea name="notlar" maxlength="4000" placeholder="ör. Mülakat Ankara’da, evraklar e-Devlet’ten yüklendi">' + esc(v.notlar) + '</textarea></label>' +
      '<p class="hata" role="alert"></p>' +
      '<div class="dlg-alt"><button type="button" class="btn sade" data-kapat>Vazgeç</button>' +
      '<button type="submit" class="btn dolu">' + ik('tik') + 'Kaydet</button></div></form>';
    document.body.appendChild(d);
    var f = d.querySelector('form'), hata = d.querySelector('.hata'), gonder = f.querySelector('[type=submit]');
    d.addEventListener('close', function () { d.remove(); });
    d.querySelector('[data-kapat]').addEventListener('click', function () { d.close(); });
    d.addEventListener('click', function (e) { if (e.target === d) d.close(); });
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      hata.textContent = '';
      var g = {
        kurum: f.kurum.value.trim(), pozisyon: f.pozisyon.value.trim() || null, ilan_link: f.ilan_link.value.trim() || null,
        basvuru_tarihi: f.basvuru_tarihi.value || bugunISO(), sonuc_tarihi: f.sonuc_tarihi.value || null,
        durum: f.durum.value, notlar: f.notlar.value.trim() || null
      };
      if (!g.kurum) { hata.textContent = 'Kurum adını yazın.'; f.kurum.focus(); return; }
      if (g.ilan_link && !/^https?:\/\//i.test(g.ilan_link)) { hata.textContent = 'Bağlantı http:// veya https:// ile başlamalı.'; f.ilan_link.focus(); return; }
      gonder.disabled = true;
      kaydetKayit(v.id, g).then(function (k) {
        d.close();
        toast(v.id ? 'Başvuru güncellendi.' : 'Başvuru kaydedildi.');
        if (tamam) tamam(k);
      }, function (err) {
        gonder.disabled = false;
        hata.textContent = 'Kaydedilemedi: ' + err.message;
      });
    });
    if (d.showModal) d.showModal(); else d.setAttribute('open', '');
    f.kurum.value ? (f.sonuc_tarihi.focus()) : f.kurum.focus();
  }

  /* ---------- "Uygun değil" nedeni (dialog + kartın üstündeki büyük şerit) ---------- */
  var HIZLI_NEDENLER = ['Puanım yetmiyor', 'Bölümüm uymuyor', 'YDS / ALES puanım yetmiyor', 'Yaş sınırını aşıyorum',
    'Tecrübe istiyor', 'Yüksek lisans / belge istiyor', 'Yer çok uzak', 'İlgilenmiyorum'];
  // v: yeni işaret için kartVerisi(...) (id yok), var olan kayıt için kaydın kendisi.
  function nedenSor(v, tamam) {
    var d = document.createElement('dialog');
    d.className = 'basv-dlg';
    d.setAttribute('aria-labelledby', 'neden-baslik');
    d.innerHTML = '<form novalidate>' +
      '<h2 id="neden-baslik">Neden uygun değil?</h2>' +
      '<p class="dlg-ilan">' + esc(v.kurum) + (v.pozisyon && v.pozisyon !== v.kurum ? ' · ' + esc(v.pozisyon) : '') + '</p>' +
      '<div class="neden-hizli" role="group" aria-label="Hazır nedenler">' + HIZLI_NEDENLER.map(function (n) {
        return '<button type="button" aria-pressed="false">' + esc(n) + '</button>';
      }).join('') + '</div>' +
      '<label class="alan tam">Neden *<textarea name="neden" maxlength="4000" required ' +
      'placeholder="ör. YDS 50 istiyor, benimki 41 · Sadece Ankara’da ikamet edenler">' + esc(v.notlar) + '</textarea>' +
      '<small>Bu yazı “Uygun değil” sekmesinde ilanın en üstünde büyük harflerle görünür.</small></label>' +
      '<p class="hata" role="alert"></p>' +
      '<div class="dlg-alt"><button type="button" class="btn sade" data-kapat>Vazgeç</button>' +
      '<button type="submit" class="btn dolu">' + ik('carpi') + (v.id ? 'Nedeni kaydet' : 'Uygun değil olarak kaydet') + '</button></div></form>';
    document.body.appendChild(d);
    var f = d.querySelector('form'), ta = f.neden, hata = d.querySelector('.hata'), gonder = f.querySelector('[type=submit]');
    var hizli = [].slice.call(d.querySelectorAll('.neden-hizli button'));
    function secimleriGuncelle() {
      var satirlar = ta.value.split(/\n|\s·\s/).map(function (s) { return s.trim(); });
      hizli.forEach(function (b) { b.setAttribute('aria-pressed', satirlar.indexOf(b.textContent) > -1 ? 'true' : 'false'); });
    }
    hizli.forEach(function (b) {
      b.addEventListener('click', function () {
        var n = b.textContent, satirlar = ta.value.split('\n').map(function (s) { return s.trim(); }).filter(Boolean);
        var i = satirlar.indexOf(n);
        if (i > -1) satirlar.splice(i, 1); else satirlar.push(n);
        ta.value = satirlar.join('\n');
        secimleriGuncelle(); ta.focus();
      });
    });
    ta.addEventListener('input', secimleriGuncelle);
    secimleriGuncelle();
    d.addEventListener('close', function () { d.remove(); });
    d.querySelector('[data-kapat]').addEventListener('click', function () { d.close(); });
    d.addEventListener('click', function (e) { if (e.target === d) d.close(); });
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      hata.textContent = '';
      var neden = ta.value.trim();
      if (!neden) { hata.textContent = 'Bir neden seç ya da yaz; sonra neden elediğini hatırlarsın.'; ta.focus(); return; }
      gonder.disabled = true;
      var is = v.id ? kaydetKayit(v.id, { notlar: neden })
        : kaydetKayit(null, { kurum: v.kurum, pozisyon: v.pozisyon, ilan_link: v.ilan_link,
          basvuru_tarihi: v.basvuru_tarihi || bugunISO(), durum: 'uygunsuz', notlar: neden });
      is.then(function (k) {
        d.close();
        toast(v.id ? 'Neden güncellendi.' : '“Uygun değil” bölümüne taşındı. Nedeni ilanın üstünde yazıyor.');
        if (tamam) tamam(k);
      }, function (err) { gonder.disabled = false; hata.textContent = 'Kaydedilemedi: ' + err.message; });
    });
    if (d.showModal) d.showModal(); else d.setAttribute('open', '');
    ta.focus();
  }
  function nedenSeridi(k) {
    var var_ = !!(k.notlar && k.notlar.trim());
    return '<div class="uyg-neden' + (var_ ? '' : ' bos') + '"><div><span class="etiket">' + ik('carpi') + 'Neden uygun değil</span>' +
      '<span class="metin">' + (var_ ? esc(k.notlar.trim()) : 'Neden yazılmamış') + '</span></div>' +
      '<button type="button" class="btn kucuk sade" data-is="neden">' + ik('kalem') + (var_ ? 'Nedeni değiştir' : 'Neden ekle') + '</button></div>';
  }

  /* ---------- her sayfada: hesap, sekme, hatırlatma, kart düğmeleri ---------- */
  function hesapCiz() {
    var bar = document.querySelector('.topbar .in'), tema = document.getElementById('tema');
    if (!bar || document.querySelector('.hesap')) return;
    var h = document.createElement('div');
    h.className = 'hesap';
    h.innerHTML = '<span class="kim" title="Giriş yapan kullanıcı">' + ik('user') + '<b class="ad">' + esc(oturum.kadi) + '</b></span>' +
      '<button class="iconbtn" type="button" id="cikis" aria-label="Çıkış yap" title="Çıkış yap">' + ik('cikis') + '</button>';
    bar.insertBefore(h, tema || null);
    h.querySelector('#cikis').addEventListener('click', function () { cikis(); });
  }
  function sekmeCiz() {
    var nav = document.querySelector('.topbar .tabs');
    if (!nav) return null;
    var a = nav.querySelector('a[href="basvurular.html"]');
    if (!a) {
      a = document.createElement('a'); a.href = 'basvurular.html';
      a.innerHTML = ik('liste') + 'Başvurularım';
      nav.appendChild(a);
    }
    if (!nav.querySelector('a[href="arsiv.html"]')) {
      var ar = document.createElement('a'); ar.href = 'arsiv.html';
      ar.innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>Arşiv';
      nav.insertBefore(ar, a);
    }
    return a;
  }
  function rozetCiz() {
    var a = sekmeCiz(); if (!a) return;
    var n = hatirlatmalar().length, r = a.querySelector('.rozet');
    if (!n) { if (r) r.remove(); return; }
    if (!r) { r = document.createElement('span'); r.className = 'rozet'; a.appendChild(r); }
    r.textContent = n;
    r.setAttribute('aria-label', n + ' hatırlatma');
  }
  function hatirlatmaCiz() {
    var eski = document.getElementById('hatirlat'); if (eski) eski.remove();
    var l = hatirlatmalar(); if (!l.length) return;
    var kutu = document.createElement('section');
    kutu.id = 'hatirlat'; kutu.className = 'hatirlat'; kutu.setAttribute('role', 'status');
    kutu.innerHTML = '<h2>' + ik('zil') + 'Sonuç hatırlatması</h2><ul>' + l.map(function (k) {
      var g = gunFarki(k.sonuc_tarihi);
      return '<li class="' + (g < 0 ? 'gecti' : '') + '"><span class="zaman">' + esc(kalanMetni(g)) + ' (' + trTarih(k.sonuc_tarihi) + ')</span> · ' +
        '<a href="basvurular.html#b-' + esc(k.id) + '">' + esc(k.kurum) + (k.pozisyon ? ' – ' + esc(k.pozisyon) : '') + '</a>' +
        (g < 0 ? ' · sonucu kontrol edip işaretle' : g === 0 ? ' · hadi sonucunu öğren!' : '') + '</li>';
    }).join('') + '</ul>';
    var main = document.querySelector('main.wrap'); if (!main) return;
    var bas = main.querySelector('.pagehead');
    if (bas) bas.after(kutu); else main.prepend(kutu);
  }
  function kartKurum(c) {
    if (c.getAttribute('data-kurum')) return c.getAttribute('data-kurum');
    var s = c.querySelector('.kurum span');
    return s ? s.textContent.replace(/\s*·\s*\d+\s*kadro\s*$/i, '').trim() : '';
  }
  function tamUrl(u) { try { return new URL(u, location.href).href; } catch (e) { return u; } }
  function kartLinkleri(c) {
    var t = c.querySelector('a.ttl'), l = (c.getAttribute('data-linkler') || '').split(/\s+/).filter(Boolean).map(tamUrl);
    if (t) l.unshift(t.href);
    return l;
  }
  function kartKaydi(c) {
    var l = kartLinkleri(c);
    return (kayitlar || []).filter(function (k) { return k.ilan_link && l.indexOf(tamUrl(k.ilan_link)) > -1; })[0] || null;
  }
  // Sonuç tarihi: ilan metninden okunduysa o; yoksa son başvuru tarihi (kullanıcı isteği).
  function kartTarihi(c) {
    var s = c.getAttribute('data-sonuc');
    if (s) return { t: s, ipucu: 'Sınav/sonuç tarihi ilan metninden alındı; değişirse güncelle.' };
    s = c.getAttribute('data-son');
    if (!s) {
      var sm = c.querySelector('.due small'), m = sm && sm.textContent.match(/(\d{2})\.(\d{2})\.(\d{4})/);
      if (m) s = m[3] + '-' + m[2] + '-' + m[1];
    }
    return s ? { t: s, ipucu: 'İlanda sonuç tarihi yazmadığı için son başvuru tarihi yazıldı; sonuç günü belli olunca güncelle.' } : null;
  }
  /* ---------- kurum renkleri: her bakanlık ayrı renk, belediyeler tek renk ---------- */
  // Bağlı kuruluşlar (ör. Adli Tıp → Adalet, Gelir İdaresi → Hazine ve Maliye) anahtar sözcükle bakanlığına eşlenir.
  var KURUM_GRUPLARI = [
    ['Belediye', /belediye|büyükşehir|iett|\biski\b|\baski\b|izsu|buski|kaski|\bego genel|su ve kanalizasyon idaresi/],
    ['Adalet Bakanlığı', /adalet bakanl|adli tıp|ceza ve tevkif|cezaevi|infaz kurum|adliye|başsavcılı/],
    ['Aile ve Sosyal Hizmetler Bakanlığı', /aile ve sosyal hizmetler|sosyal hizmetler il|sosyal yardımlaşma ve dayanışma/],
    ['Çalışma ve Sosyal Güvenlik Bakanlığı', /çalışma ve sosyal güvenlik|sosyal güvenlik kurumu|\bsgk\b|iş kurumu|işkur/],
    ['Çevre, Şehircilik ve İklim Değişikliği Bakanlığı', /çevre,? şehircilik|tapu ve kadastro|toplu konut|\btoki\b/],
    ['Dışişleri Bakanlığı', /dışişleri/],
    ['Enerji ve Tabii Kaynaklar Bakanlığı', /enerji ve tabii|maden tetkik|\bmta\b|eti maden|botaş|türkiye petrolleri|\btpao\b|elektrik üretim|teiaş/],
    ['Gençlik ve Spor Bakanlığı', /gençlik ve spor|kredi ve yurtlar/],
    ['Hazine ve Maliye Bakanlığı', /hazine ve maliye|gelir idaresi|vergi dairesi|defterdarl|milli emlak|mali suçları|türkiye istatistik|\btüik\b/],
    ['İçişleri Bakanlığı', /içişleri|emniyet genel|jandarma|sahil güvenlik|nüfus ve vatandaşlık|göç idaresi|\bafad\b|afet ve acil|valiliği|kaymakamlığı/],
    ['Kültür ve Turizm Bakanlığı', /kültür ve turizm|vakıflar genel|devlet tiyatroları|devlet opera|yurtdışı türkler/],
    ['Milli Eğitim Bakanlığı', /mill[iî] eğitim|\bmeb\b/],
    ['Milli Savunma Bakanlığı', /mill[iî] savunma|\bmsb\b|kara kuvvetleri|hava kuvvetleri|deniz kuvvetleri|askeri fabrika/],
    ['Sanayi ve Teknoloji Bakanlığı', /sanayi ve teknoloji|türk standardları|\btse\b|kosgeb|tübitak|kalkınma ajansı|türk patent/],
    ['Sağlık Bakanlığı', /sağlık bakanl|il sağlık|ilçe sağlık|devlet hastanesi|eğitim ve araştırma hastanesi|şehir hastanesi|halk sağlığı|türkiye ilaç/],
    ['Tarım ve Orman Bakanlığı', /tarım ve orman|orman genel|orman bölge|devlet su işleri|\bdsi\b|tarım işletmeleri|\btigem\b|toprak mahsulleri|\btmo\b|et ve süt|çaykur|çay işletmeleri|su enstitüsü/],
    ['Ticaret Bakanlığı', /ticaret bakanl|ticaret il müdürl|gümrük|akreditasyon kurumu/],
    ['Ulaştırma ve Altyapı Bakanlığı', /ulaştırma ve altyapı|karayolları|\btcdd\b|devlet demiryolları|\bdhmi\b|devlet hava meydanları|kıyı emniyeti|\bptt\b|bilgi teknolojileri ve iletişim|\bbtk\b|türksat|denizcilik işletmeleri|raylı sistemler/],
    // İŞKUR kurumdışı işçi ilanlarındaki şirketler çoğunlukla belediye şirketidir (ör. İSPER, KASDAŞ, BELKA)
    ['Belediye şirketi', /beld\.|\bbel-|belka|isper|akıllı kent|kasdaş|\ba\.ş\.|\baş\b|anonim şirketi|ltd\.? ?şti/, 'Belediye',
      /genel müdürlüğü|^türkiye|^t\.c\./]          // devlet şirketleri (ör. Türkiye Şeker Fabrikaları) hariç
  ];
  // Renk, grubun renk anahtarından: aynı anahtarı paylaşanlar (belediye ve belediye şirketi) aynı tonu alır.
  var RENK_ANAHTARLARI = KURUM_GRUPLARI.map(function (g) { return g[2] || g[0]; })
    .filter(function (a, i, l) { return l.indexOf(a) === i; });
  function grupTonu(anahtar) { return Math.round(RENK_ANAHTARLARI.indexOf(anahtar) * 360 / RENK_ANAHTARLARI.length + 210) % 360; }
  function kurumGrubu(metin) {
    var t = String(metin || '').toLocaleLowerCase('tr');
    for (var i = 0; i < KURUM_GRUPLARI.length; i++) {
      if (KURUM_GRUPLARI[i][1].test(t) && !(KURUM_GRUPLARI[i][3] && KURUM_GRUPLARI[i][3].test(t))) return { ad: KURUM_GRUPLARI[i][0], ton: grupTonu(KURUM_GRUPLARI[i][2] || KURUM_GRUPLARI[i][0]) };
    }
    return null;
  }
  function kurumRengi(c, metin) {
    if (c.hasAttribute('data-kr') || c.hasAttribute('data-kr-yok')) return;
    var g = kurumGrubu(metin);
    if (!g) { c.setAttribute('data-kr-yok', ''); return; }
    c.setAttribute('data-kr', g.ad);
    c.style.setProperty('--kr-h', g.ton);
    var main = c.querySelector('.main'); if (!main) return;
    var satir = document.createElement('div'); satir.className = 'kr-satir';
    satir.innerHTML = '<span class="kr">' + esc(g.ad) + '</span>';
    main.insertBefore(satir, main.firstChild);
  }

  /* ---------- başvuru başlangıç tarihi ---------- */
  var AYLAR = { ocak: 1, şubat: 2, mart: 3, nisan: 4, mayıs: 5, haziran: 6, temmuz: 7, ağustos: 8, eylül: 9, ekim: 10, kasım: 11, aralık: 12 };
  function tarihOku(s) {
    s = String(s || '').toLocaleLowerCase('tr');
    var m = s.match(/(\d{4})-(\d{2})-(\d{2})/);
    if (m) return m[1] + '-' + m[2] + '-' + m[3];
    m = s.match(/(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{4})/);
    if (m) return m[3] + '-' + iki(+m[2]) + '-' + iki(+m[1]);
    m = s.match(/(\d{1,2})\s+([a-zçğıöşü]+)\s+(\d{4})/);
    if (m && AYLAR[m[2]]) return m[3] + '-' + iki(AYLAR[m[2]]) + '-' + iki(+m[1]);
    return '';
  }
  function kartBaslangic(c) {
    if (c.hasAttribute('data-baslangic')) return c.getAttribute('data-baslangic');
    var dt = [].filter.call(c.querySelectorAll('.facts dt'), function (x) { return x.textContent.trim() === 'Başvuru'; })[0];
    return dt && dt.nextElementSibling ? tarihOku(dt.nextElementSibling.textContent.split('→')[0]) : '';
  }
  function baslamadiMi(c) { var b = kartBaslangic(c); return !!b && b > bugunISO(); }

  function kartVerisi(c, ttl, durum) {
    return { kurum: kartKurum(c) || ttl.textContent.trim(), pozisyon: ttl.textContent.trim(), ilan_link: ttl.href,
      basvuru_tarihi: bugunISO(), durum: durum };
  }

  // İşaretlenen kartlar için ayrı bölümler: "Tümü"nde gizli (data-arsiv), aramada ve kendi sekmesinde görünür.
  var BOLUMLER = {
    baslamayan: { id: 'k-baslamayan', ad: 'Başvurusu başlamayanlar', ikon: 'saat',
      not: 'Başvuru tarihi henüz gelmemiş ilanlar. Başlangıç günü gelince kendiliğinden ana listeye döner.' },
    basvurulan: { id: 'k-basvurulan', ad: 'Başvurduklarım', ikon: 'tik',
      not: 'Başvurdum dediğin ilanlar. Sonuç takibi Başvurularım sayfasında.' },
    uygunsuz: { id: 'k-uygunsuz', ad: 'Uygun değil', ikon: 'carpi',
      not: 'Başvuramayacağın ya da ilgilenmediğin ilanlar. “Geri al” ile eski yerine döner.' }
  };
  function bolumHazirla(b) {
    var s = document.getElementById(b.id); if (s) return s;
    var secler = document.querySelectorAll('[data-sec]'); if (!secler.length) return null;
    var son = secler[secler.length - 1];
    s = document.createElement('section');
    s.className = 'sec'; s.id = b.id; s.setAttribute('data-sec', ''); s.setAttribute('data-arsiv', '');
    s.innerHTML = '<div class="sec-h"><h2>' + ik(b.ikon) + esc(b.ad) + '</h2><span class="count">0</span></div><p class="note">' + esc(b.not) + '</p>';
    son.parentNode.insertBefore(s, son.nextSibling);
    var toc = document.querySelector('.toc');
    if (toc) {
      var d = document.createElement('button'); d.type = 'button'; d.setAttribute('data-sec-btn', b.id); d.setAttribute('aria-pressed', 'false');
      d.innerHTML = esc(b.ad) + ' <span class="n"></span>';
      toc.appendChild(d);
    }
    return s;
  }
  function dugmeleriCiz(c, kutu, k) {
    if (!k) {
      kutu.innerHTML = '<button type="button" class="btn sade" data-is="basvur" title="Bu ilana başvurduğunu kaydet">' + ik('arti') + 'Başvurdum</button>' +
        '<button type="button" class="btn sade" data-is="uygunsuz" title="Başvuramıyorsun ya da ilgilenmiyorsun: ayrı bölüme taşınır">' + ik('carpi') + 'Uygun değil</button>';
    } else if (k.durum === 'uygunsuz') {
      kutu.innerHTML = '<span class="durum muted" style="margin:0">Uygun değil</span>' +
        '<button type="button" class="btn sade" data-is="geri">' + ik('geri') + 'Geri al</button>';
    } else {
      var d = DURUM[k.durum] || DURUM.bekliyor;
      kutu.innerHTML = '<button type="button" class="btn on" data-is="git" title="Başvurularım sayfasında aç">' + ik('tik') +
        (d.acik ? 'Başvuruldu · ' + trTarih(k.basvuru_tarihi) : esc(d.ad)) + '</button>';
    }
  }
  function kartIslem(c, ttl, is, b) {
    var k = kartKaydi(c);
    if (is === 'git' && k) { location.href = 'basvurular.html#b-' + k.id; return; }
    if (is === 'basvur') {
      var v = kartVerisi(c, ttl, 'bekliyor'), t = kartTarihi(c);
      if (t) { v.sonuc_tarihi = t.t; v._ipucu = t.ipucu; }
      formAc(v);
      return;
    }
    if (is === 'uygunsuz') { nedenSor(kartVerisi(c, ttl, 'uygunsuz')); return; }
    if (is === 'neden' && k) { nedenSor(k); return; }
    if (is !== 'geri' || !k) return;
    if (b) b.disabled = true;
    silKayit(k.id).then(function () { toast('İlan eski yerine döndü.'); },
      function (err) { if (b) b.disabled = false; toast('Kaydedilemedi: ' + err.message); });
  }
  function kartDugmeleri() {
    var kartlar = [].slice.call(document.querySelectorAll('article.card:not(.basv)'));
    if (!kartlar.length) return;
    var arac = !!document.getElementById('q');
    // Arşivde başlamayanlar ayrı sekmeye taşınmaz ("Henüz başlamayan" filtresi var); raporlarda taşınır.
    var hedefBas = arac && dosya !== 'arsiv.html' ? bolumHazirla(BOLUMLER.baslamayan) : null;
    var hedefB = arac ? bolumHazirla(BOLUMLER.basvurulan) : null, hedefU = arac ? bolumHazirla(BOLUMLER.uygunsuz) : null;
    kartlar.forEach(function (c) {
      var act = c.querySelector('.actions'), ttl = c.querySelector('a.ttl');
      if (!act || !ttl) return;
      if (!c._ev) c._ev = c.parentNode;
      var kutu = act.querySelector('.basv-dugmeler');
      if (!kutu) {
        kutu = document.createElement('span'); kutu.className = 'basv-dugmeler';
        act.insertBefore(kutu, act.children[1] || null);
        kutu.addEventListener('click', function (e) {
          var b = e.target.closest('button[data-is]'); if (b) kartIslem(c, ttl, b.getAttribute('data-is'), b);
        });
      }
      var k = kayitlar ? kartKaydi(c) : null;
      dugmeleriCiz(c, kutu, k);
      var serit = c.querySelector(':scope > .uyg-neden-kap');
      if (k && k.durum === 'uygunsuz') {
        if (!serit) {
          serit = document.createElement('div'); serit.className = 'uyg-neden-kap';
          c.insertBefore(serit, c.firstChild);
          serit.addEventListener('click', function (e) {
            var b = e.target.closest('button[data-is]'); if (b) kartIslem(c, ttl, b.getAttribute('data-is'), b);
          });
        }
        serit.innerHTML = nedenSeridi(k);
      } else if (serit) serit.remove();
      kurumRengi(c, kartKurum(c));
      var bas = baslamadiMi(c) ? kartBaslangic(c) : '';
      if (bas && !c.querySelector('.flag.basliyor')) {
        var fl = c.querySelector('.flags');
        if (!fl) { fl = document.createElement('div'); fl.className = 'flags'; var mn = c.querySelector('.main'); if (mn) mn.insertBefore(fl, mn.querySelector('.ttl')); }
        var f = document.createElement('span'); f.className = 'flag basliyor';
        f.innerHTML = ik('takvim') + 'Başvuru ' + trTarih(bas) + '’de başlıyor';
        fl.appendChild(f);
      }
      var anaBolumde = !!(c._ev.closest && c._ev.closest('[data-sec]'));    // katlanır paneldekiler yerinde kalır
      var hedef = k ? ((k.durum === 'uygunsuz' ? hedefU : hedefB) || c._ev) : (bas && anaBolumde && hedefBas) || c._ev;
      if (hedef && c.parentNode !== hedef) hedef.appendChild(c);
    });
    [].forEach.call(document.querySelectorAll('[data-sec]'), function (s) {
      var bos = s.querySelector(':scope > .js-bos'), var_ = !!s.querySelector('.card');
      if (var_ && bos) bos.remove();
      if (!var_ && !bos && !s.querySelector(':scope > .empty')) {
        bos = document.createElement('p'); bos.className = 'empty js-bos'; bos.textContent = 'Bu bölümde ilan yok.'; s.appendChild(bos);
      }
    });
    document.dispatchEvent(new Event('kamu:yenile'));
  }

  /* ---------- Başvurularım sayfası ---------- */
  function kayitHtml(k) {
    var d = DURUM[k.durum] || DURUM.bekliyor, acik = !!d.acik, g = gunFarki(k.sonuc_tarihi);
    var due;
    if (acik && k.sonuc_tarihi) {
      due = '<div class="due" data-urg="' + aciliyet(g) + '"><b>' + ik('saat') + esc(kalanMetni(g)) + '</b><small>Sonuç: ' + trTarih(k.sonuc_tarihi) + '</small></div>';
    } else if (acik) {
      due = '<div class="due" data-urg="none"><b>' + ik('saat') + 'Sonuç tarihi girilmedi</b></div>';
    } else {
      due = '<div class="due" data-urg="none"><b>' + (k.sonuclandi_tarihi ? 'Sonuçlandı: ' + trTarih(k.sonuclandi_tarihi) : esc(d.ad)) + '</b></div>';
    }
    var baslik = k.ilan_link
      ? '<a class="ttl" href="' + esc(k.ilan_link) + '" target="_blank" rel="noopener">' + esc(k.kurum) + '</a>'
      : '<span class="ttl">' + esc(k.kurum) + '</span>';
    var disarida = !!d.disarida;
    if (disarida) due = '<div class="due" data-urg="none"><b>İşaretlendi: ' + trTarih(k.basvuru_tarihi) + '</b></div>';
    var dugmeler = disarida
      ? '<button type="button" class="btn kucuk sade" data-is="sil-geri">' + ik('geri') + 'Geri al (rapora dönsün)</button>'
      : acik
      ? '<button type="button" class="btn kucuk iyi" data-is="olumlu">' + ik('tik') + 'Olumlu</button>' +
        '<button type="button" class="btn kucuk kotu" data-is="olumsuz">' + ik('carpi') + 'Olumsuz</button>' +
        (k.sonuc_tarihi
          ? '<button type="button" class="btn kucuk sade" data-is="ics">' + ik('takvim') + 'Takvime ekle</button>' +
            '<a class="btn kucuk sade" href="' + esc(googleTakvim(k)) + '" target="_blank" rel="noopener">Google Takvim</a>'
          : '')
      : '<button type="button" class="btn kucuk sade" data-is="geri">' + ik('geri') + 'Sonucu geri al</button>';
    return '<article class="card basv" id="b-' + esc(k.id) + '" data-urg="' + (acik ? aciliyet(g) : 'none') + '">' +
      (disarida ? nedenSeridi(k) : '') +
      '<div class="top"><div class="main"><span class="durum ' + d.ton + '">' + esc(d.ad) + '</span>' + baslik +
      (k.pozisyon ? '<div class="kurum"><span>' + esc(k.pozisyon) + '</span></div>' : '') + '</div>' + due + '</div>' +
      (disarida ? '' : '<dl class="facts"><div><dt>Başvuru tarihi</dt><dd>' + trTarih(k.basvuru_tarihi) + '</dd></div>' +
      '<div><dt>Sonuç / sınav tarihi</dt><dd>' + (k.sonuc_tarihi ? trTarih(k.sonuc_tarihi) : 'Girilmedi') + '</dd></div>' +
      (k.sonuclandi_tarihi ? '<div><dt>Sonuçlandığı gün</dt><dd>' + trTarih(k.sonuclandi_tarihi) + '</dd></div>' : '') + '</dl>') +
      (k.notlar && !disarida ? '<p class="sum">' + esc(k.notlar).replace(/\n/g, '<br>') + '</p>' : '') +
      '<div class="actions">' + dugmeler +
      '<button type="button" class="btn kucuk sade" data-is="duzenle">' + ik('kalem') + 'Düzenle</button>' +
      (disarida ? '' : '<button type="button" class="btn kucuk sade" data-is="sil" aria-label="Sil">' + ik('cop') + 'Sil</button>') + '</div></article>';
  }
  function bolumHtml(id, baslik, liste, bos) {
    return '<section class="sec" id="' + id + '"><div class="sec-h"><h2>' + baslik + '</h2><span class="count">' + liste.length + '</span></div>' +
      (liste.length ? liste.map(kayitHtml).join('') : '<p class="empty">' + bos + '</p>') + '</section>';
  }
  function sayfaCiz() {
    var kok = document.getElementById('basvuru-app'); if (!kok || !kayitlar) return;
    var acik = kayitlar.filter(acikMi).sort(function (a, b) {
      var x = a.sonuc_tarihi || '9999', y = b.sonuc_tarihi || '9999';
      return x < y ? -1 : x > y ? 1 : (a.basvuru_tarihi < b.basvuru_tarihi ? 1 : -1);
    });
    var disari = kayitlar.filter(function (k) { return k.durum === 'uygunsuz'; }).sort(function (a, b) {
      return (a.created_at || '') < (b.created_at || '') ? 1 : -1;
    });
    var biten = kayitlar.filter(function (k) { return !acikMi(k) && k.durum !== 'uygunsuz'; }).sort(function (a, b) {
      var x = a.sonuclandi_tarihi || a.updated_at || '', y = b.sonuclandi_tarihi || b.updated_at || '';
      return x < y ? 1 : x > y ? -1 : 0;
    });
    var say = function (d) { return kayitlar.filter(function (k) { return k.durum === d; }).length; };
    kok.innerHTML = '<div class="basv-ust"><ul class="runstats">' +
      '<li><b>' + (kayitlar.length - disari.length) + '</b> başvuru</li><li><b>' + acik.length + '</b> sonuç bekliyor</li>' +
      '<li class="ok"><b>' + say('olumlu') + '</b> olumlu</li><li class="bad"><b>' + say('olumsuz') + '</b> olumsuz</li></ul>' +
      '<button type="button" class="btn dolu" id="yeni-basvuru">' + ik('arti') + 'Yeni başvuru</button></div>' +
      bolumHtml('bekleyen', 'Sonuç bekleyenler', acik,
        'Bekleyen başvurun yok. Rapordaki ilan kartlarında “Başvurdum” düğmesine bas ya da “Yeni başvuru” ile elle ekle (ör. İETT, Adli Tıp).') +
      bolumHtml('sonuclanan', 'Sonuçlananlar', biten, 'Henüz sonuçlanan başvuru yok. Sonuç gelince kartta “Olumlu” ya da “Olumsuz”a bas.') +
      bolumHtml('uygun-degil', 'Başvurulamayanlar / uygun değil', disari,
        'Rapordaki kartlarda “Uygun değil”e bastığın ilanlar burada listelenir; ilan kaybolmaz, arşivde ve aramada da görünür.');
  }
  function sayfaBagla() {
    var kok = document.getElementById('basvuru-app'); if (!kok || kok.dataset.bagli) return;
    kok.dataset.bagli = '1';
    kok.addEventListener('click', function (e) {
      var b = e.target.closest('[data-is], #yeni-basvuru'); if (!b) return;
      if (b.id === 'yeni-basvuru') { formAc({}); return; }
      var kart = b.closest('article.basv'), id = kart && kart.id.slice(2);
      var k = (kayitlar || []).filter(function (x) { return x.id === id; })[0]; if (!k) return;
      var is = b.getAttribute('data-is');
      if (is === 'duzenle') { formAc(k); return; }
      if (is === 'neden') { nedenSor(k); return; }
      if (is === 'ics') { takvimIndir(k); return; }
      if (is === 'sil-geri') {
        b.disabled = true;
        silKayit(id).then(function () { toast('İşaret kaldırıldı; ilan rapordaki yerine döndü.'); }, function (err) { b.disabled = false; toast('Kaydedilemedi: ' + err.message); });
        return;
      }
      if (is === 'sil') {
        if (!confirm('“' + k.kurum + '” başvurusu silinsin mi? Bu geri alınamaz.')) return;
        b.disabled = true;
        silKayit(id).then(function () { toast('Başvuru silindi.'); }, function (err) { b.disabled = false; toast('Silinemedi: ' + err.message); });
        return;
      }
      var durum = is === 'geri' ? 'bekliyor' : is;
      b.disabled = true;
      kaydetKayit(id, { durum: durum }).then(function () {
        toast(durum === 'olumlu' ? 'Tebrikler! Olumlu olarak kaydedildi.' : durum === 'olumsuz' ? 'Olumsuz olarak kaydedildi.' : 'Tekrar bekleyenlere alındı.');
      }, function (err) { b.disabled = false; toast('Kaydedilemedi: ' + err.message); });
    });
  }
  function hedefeKaydir() {
    if (!location.hash) return;
    var el = document.getElementById(location.hash.slice(1));
    if (el) { el.scrollIntoView({ block: 'center' }); el.style.outline = '2px solid var(--brand)'; setTimeout(function () { el.style.outline = ''; }, 2500); }
  }

  /* ---------- sonuç günü: büyük uyarı penceresi ---------- */
  // Sonuç tarihi bugün olan ya da geçmiş ama sonucu girilmemiş başvurular için. "Yarın hatırlat" o kaydı
  // bir gün susturur; "Sonra" yalnız bu oturumda (sekme kapanınca yine çıkar).
  var uyariGosterildi = false;
  function ertelenmis(k) { return depo('kamu_ertele_' + k.id) === bugunISO(); }
  function oturumdaKapali() { try { return sessionStorage.getItem('kamu_sonuc_sonra') === '1'; } catch (e) { return false; } }
  function sonucGunuOlanlar() {
    return (kayitlar || []).filter(function (k) {
      return acikMi(k) && k.sonuc_tarihi && gunFarki(k.sonuc_tarihi) <= 0 && !ertelenmis(k);
    }).sort(function (a, b) { return gunFarki(b.sonuc_tarihi) - gunFarki(a.sonuc_tarihi); });
  }
  function sonucOgrenLink(k) {
    return k.ilan_link || ('https://www.google.com/search?q=' + encodeURIComponent(k.kurum + ' ' + (k.pozisyon || '') + ' sonuç'));
  }
  function buyukUyari() {
    if (uyariGosterildi || GIRIS || oturumdaKapali() || document.querySelector('dialog[open]')) return;
    var l = sonucGunuOlanlar(); if (!l.length) return;
    uyariGosterildi = true;
    var bugunku = l.filter(function (k) { return gunFarki(k.sonuc_tarihi) === 0; }).length;
    var d = document.createElement('dialog');
    d.className = 'sonuc-dlg'; d.setAttribute('aria-labelledby', 'sonuc-baslik');
    function oge(k) {
      var g = gunFarki(k.sonuc_tarihi);
      return '<div class="oge" data-id="' + esc(k.id) + '"><b>' + esc(k.kurum) + '</b>' +
        (k.pozisyon ? '<div class="ne">' + esc(k.pozisyon) + '</div>' : '') +
        '<div class="ne' + (g < 0 ? ' gecti' : '') + '">' + (g === 0 ? 'Sonuç bugün açıklanıyor (' + trTarih(k.sonuc_tarihi) + ')'
          : 'Sonuç tarihi ' + (-g) + ' gün önce geçti (' + trTarih(k.sonuc_tarihi) + '), sonucu girmedin') + '</div>' +
        '<div class="dg"><a class="btn dolu" href="' + esc(sonucOgrenLink(k)) + '" target="_blank" rel="noopener">' + ik('dis') + 'Sonucu öğren</a>' +
        '<button type="button" class="btn iyi" data-is="olumlu">' + ik('tik') + 'Olumlu</button>' +
        '<button type="button" class="btn kotu" data-is="olumsuz">' + ik('carpi') + 'Olumsuz</button>' +
        '<button type="button" class="btn sade" data-is="ertele">Henüz açıklanmadı · yarın hatırlat</button></div></div>';
    }
    d.innerHTML = '<div class="bas"><div class="zil">' + ik('zil') + '</div>' +
      '<h2 id="sonuc-baslik">' + (bugunku ? 'Bugün sonuç günü!' : 'Sonucunu öğrendin mi?') + '</h2>' +
      '<p>' + (bugunku ? 'Hadi sonucunu öğren' : 'Sonuç tarihi geçti') + (l.length > 1 ? ' · ' + l.length + ' başvuru' : '') + '</p></div>' +
      '<div class="govde">' + l.map(oge).join('') + '</div>' +
      '<div class="alt"><button type="button" class="btn sade" data-is="sonra">Sonra</button></div>';
    document.body.appendChild(d);
    d.addEventListener('close', function () { d.remove(); });
    d.addEventListener('cancel', function () { try { sessionStorage.setItem('kamu_sonuc_sonra', '1'); } catch (e) {} });
    d.addEventListener('click', function (e) {
      var b = e.target.closest('button[data-is]'); if (!b) return;
      var is = b.getAttribute('data-is');
      if (is === 'sonra') { try { sessionStorage.setItem('kamu_sonuc_sonra', '1'); } catch (e2) {} d.close(); return; }
      var o = b.closest('.oge'), id = o && o.getAttribute('data-id');
      function bitir() { o.remove(); if (!d.querySelector('.oge')) d.close(); }
      if (is === 'ertele') { depo('kamu_ertele_' + id, bugunISO()); bitir(); toast('Tamam, yarın tekrar hatırlatırım.'); return; }
      b.disabled = true;
      kaydetKayit(id, { durum: is }).then(function () {
        bitir();
        toast(is === 'olumlu' ? 'Tebrikler! Olumlu olarak kaydedildi.' : 'Olumsuz olarak kaydedildi. Sıradakine!');
      }, function (err) { b.disabled = false; toast('Kaydedilemedi: ' + err.message); });
    });
    if (d.showModal) d.showModal(); else d.setAttribute('open', '');
  }

  function basvuruRenkleri() {
    [].forEach.call(document.querySelectorAll('article.card.basv'), function (c) {
      var k = (kayitlar || []).filter(function (x) { return 'b-' + x.id === c.id; })[0];
      if (k) kurumRengi(c, k.kurum + ' ' + (k.pozisyon || ''));
    });
  }
  function degisti() { rozetCiz(); hatirlatmaCiz(); kartDugmeleri(); sayfaCiz(); basvuruRenkleri(); buyukUyari(); }

  /* ---------- giriş sayfası ---------- */
  function girisSayfasi() {
    var q = new URLSearchParams(location.search), hedef = guvenliHedef(q.get('d'));
    var f = document.getElementById('giris-form'), hata = document.getElementById('giris-hata'), uyari = document.getElementById('kurulum-uyari');
    if (!HAZIR) { if (uyari) uyari.hidden = false; if (f) f.hidden = true; return; }
    if (oturum) { location.replace(hedef || (KUL[oturum.kadi] && KUL[oturum.kadi].rapor) || 'index.html'); return; }
    if (q.get('s') === 'sure' && hata) hata.textContent = 'Oturumun süresi doldu, tekrar giriş yap.';
    if (!f) return;
    f.addEventListener('submit', function (e) {
      e.preventDefault();
      var b = f.querySelector('[type=submit]'); b.disabled = true; hata.textContent = '';
      girisYap(f.kadi.value, f.sifre.value).then(function () {
        if (!oturumOku()) { b.disabled = false; hata.textContent = 'Tarayıcı oturumu saklayamıyor (gizli sekme / çerezler kapalı olabilir).'; return; }
        location.replace(hedef || (KUL[oturum.kadi] && KUL[oturum.kadi].rapor) || 'index.html');
      }, function (err) { b.disabled = false; hata.textContent = err.message; f.sifre.select(); });
    });
  }

  /* ---------- başlat ---------- */
  function basla() {
    if (GIRIS) { girisSayfasi(); return; }
    var kok = document.getElementById('basvuru-app');
    if (!HAZIR) {
      if (kok) kok.innerHTML = '<p class="empty">Üyelik henüz bağlanmadı. <code>docs/ayarlar.js</code> dosyasına Supabase adresini ve anahtarını yazın (README → “Üyelik ve başvuru takibi”).</p>';
      return;
    }
    hesapCiz();
    var sekme = sekmeCiz(), nav = sekme && sekme.parentNode, on = nav && nav.querySelector('a.on');
    if (on && nav.scrollWidth > nav.clientWidth) nav.scrollLeft = on.offsetLeft - nav.offsetLeft - 8;
    if (BASV) sayfaBagla();
    if (dosya === 'arsiv.html') {         // arşivde kullanıcının kendi profil bölümü açılır
      var benim = { 'onlisans.html': 'arsiv-b', 'ortaogretim.html': 'arsiv-y' }[(KUL[oturum.kadi] || {}).rapor] || 'arsiv-v';
      document.dispatchEvent(new CustomEvent('kamu:sekme', { detail: benim }));
    }
    yukle().then(function () { degisti(); if (BASV) hedefeKaydir(); }, function (err) {
      kartDugmeleri();
      if (kok) {
        kok.innerHTML = '<p class="empty">Başvurular yüklenemedi: ' + esc(err.message) + ' <button type="button" class="btn kucuk sade" id="tekrar">Tekrar dene</button></p>';
        document.getElementById('tekrar').addEventListener('click', function () { kok.innerHTML = '<p class="empty">Yükleniyor…</p>'; basla(); });
      }
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', basla); else basla();
})();
