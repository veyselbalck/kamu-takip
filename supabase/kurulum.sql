-- Kamu İlan Takip: başvuru takibi tablosu.
-- Supabase panelinde SQL Editor → New query → bu dosyanın tamamını yapıştırıp "Run".
-- Tekrar çalıştırmak güvenlidir.

create table if not exists public.basvurular (
  id                uuid primary key default gen_random_uuid(),
  user_id           uuid not null default auth.uid() references auth.users (id) on delete cascade,
  kurum             text not null check (char_length(kurum) between 1 and 300),
  pozisyon          text check (char_length(pozisyon) <= 500),
  ilan_link         text check (char_length(ilan_link) <= 2000),
  basvuru_tarihi    date not null default current_date,
  sonuc_tarihi      date,                                   -- beklenen sonuç / sınav / mülakat tarihi
  durum             text not null default 'bekliyor'
                    check (durum in ('bekliyor', 'surecte', 'olumlu', 'olumsuz', 'vazgecildi', 'uygunsuz')),
  sonuclandi_tarihi date,                                   -- olumlu/olumsuz işaretlendiği gün
  notlar            text check (char_length(notlar) <= 4000),
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);

create index if not exists basvurular_user_idx on public.basvurular (user_id, sonuc_tarihi);

-- Her kullanıcı yalnız kendi başvurularını görür ve değiştirir.
alter table public.basvurular enable row level security;

drop policy if exists "basvuru_oku" on public.basvurular;
drop policy if exists "basvuru_ekle" on public.basvurular;
drop policy if exists "basvuru_guncelle" on public.basvurular;
drop policy if exists "basvuru_sil" on public.basvurular;

create policy "basvuru_oku" on public.basvurular
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "basvuru_ekle" on public.basvurular
  for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "basvuru_guncelle" on public.basvurular
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "basvuru_sil" on public.basvurular
  for delete to authenticated using ((select auth.uid()) = user_id);

revoke all on public.basvurular from anon;
grant select, insert, update, delete on public.basvurular to authenticated;

create or replace function public.basvurular_guncellendi()
returns trigger language plpgsql set search_path = '' as $$
begin
  new.updated_at := now();
  return new;
end $$;

drop trigger if exists basvurular_guncellendi on public.basvurular;
create trigger basvurular_guncellendi before update on public.basvurular
  for each row execute function public.basvurular_guncellendi();
