-- "Uygun değil / başvurulamaz" işareti için durum listesine 'uygunsuz' eklenir.
-- Supabase → SQL Editor → New query → yapıştır → Run. Tekrar çalıştırmak güvenlidir.
alter table public.basvurular drop constraint if exists basvurular_durum_check;
alter table public.basvurular add constraint basvurular_durum_check
  check (durum in ('bekliyor', 'surecte', 'olumlu', 'olumsuz', 'vazgecildi', 'uygunsuz'));
