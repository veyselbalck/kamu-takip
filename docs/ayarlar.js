/* Üyelik ve başvuru takibi ayarları (Supabase).
 * supabaseUrl ve anonKey: Supabase panelinde Project Settings → API (Data API) bölümünden.
 * anonKey herkese açık olabilecek anahtardır; veriler satır düzeyi güvenlikle (RLS) korunur.
 * service_role / secret anahtarını ASLA buraya yazmayın.
 * Bu iki alan boşken siteye girişsiz erişilir ve başvuru takibi kapalıdır.
 */
window.KAMU_AYAR = {
  supabaseUrl: "https://tfrqgnafirkfoezhvhja.supabase.co",
  anonKey: "sb_publishable_sglxt6TbZ6uGTyINcWhbgw_VxiXVyiq",
  // Kullanıcı adı → Supabase'deki e-posta ve açılışta gösterilecek rapor.
  kullanicilar: {
    mrv:  { eposta: "mrv@kamu-takip.local",  ad: "V", rapor: "index.html" },
    bebi: { eposta: "bebi@kamu-takip.local", ad: "B", rapor: "onlisans.html" },
    mryusuf: { eposta: "mryusuf@kamu-takip.local", ad: "Y", rapor: "ortaogretim.html" }
  }
};
