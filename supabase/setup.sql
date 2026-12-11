-- Run once in Supabase: SQL Editor -> New query -> paste -> Run.
-- Accounts live in auth.users (Supabase Auth). These tables record who uses the map.

create table if not exists public.admins (email text primary key);
insert into public.admins (email) values ('nickrogers280@gmail.com') on conflict do nothing;

create table if not exists public.profiles (
  id uuid primary key references auth.users on delete cascade,
  email text not null,
  name text,
  company text,
  created_at timestamptz not null default now(),
  last_seen timestamptz
);

create table if not exists public.visits (
  id bigint generated always as identity primary key,
  user_id uuid references auth.users on delete cascade,
  email text,
  page text,
  at timestamptz not null default now()
);

create or replace function public.is_admin() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.admins where lower(email) = lower(auth.jwt() ->> 'email'));
$$;

alter table public.admins enable row level security;
alter table public.profiles enable row level security;
alter table public.visits enable row level security;

drop policy if exists "own profile" on public.profiles;
create policy "own profile" on public.profiles for all
  using (auth.uid() = id) with check (auth.uid() = id);
drop policy if exists "admins read profiles" on public.profiles;
create policy "admins read profiles" on public.profiles for select using (public.is_admin());

drop policy if exists "log own visit" on public.visits;
create policy "log own visit" on public.visits for insert with check (auth.uid() = user_id);
drop policy if exists "admins read visits" on public.visits;
create policy "admins read visits" on public.visits for select using (public.is_admin());

drop policy if exists "admins read admins" on public.admins;
create policy "admins read admins" on public.admins for select using (public.is_admin());

-- Every new account, with its sign-up date (also covers accounts that never opened the map).
create or replace view public.user_report with (security_invoker = true) as
  select p.email, p.name, p.company, p.created_at as signed_up, p.last_seen,
         (select count(*) from public.visits v where v.user_id = p.id) as visits
  from public.profiles p order by p.last_seen desc nulls last;

-- Record every sign-up right away (even before the email is confirmed).
create or replace function public.on_signup() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, email, name, company, created_at)
  values (new.id, new.email, new.raw_user_meta_data ->> 'name', new.raw_user_meta_data ->> 'company', now())
  on conflict (id) do nothing;
  return new;
end $$;
drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created after insert on auth.users
  for each row execute function public.on_signup();

-- ---------------------------------------------------------------- town update alerts
-- "Email me when towns are updated": set at sign-up (checkbox) or later from the account menu.
-- alert_counties empty / null = every county. unsub_token powers the one-click unsubscribe link.
alter table public.profiles add column if not exists alerts boolean not null default false;
alter table public.profiles add column if not exists alert_counties text[];
alter table public.profiles add column if not exists unsub_token uuid not null default gen_random_uuid();

create or replace function public.on_signup() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, email, name, company, alerts, created_at)
  values (new.id, new.email, new.raw_user_meta_data ->> 'name', new.raw_user_meta_data ->> 'company',
          coalesce((new.raw_user_meta_data ->> 'alerts')::boolean, false), now())
  on conflict (id) do nothing;
  return new;
end $$;

-- One-click unsubscribe from the email link, no sign-in needed.
create or replace function public.unsubscribe(token uuid) returns boolean
language plpgsql security definer set search_path = public as $$
declare n int;
begin
  update public.profiles set alerts = false where unsub_token = token;
  get diagnostics n = row_count;
  return n > 0;
end $$;
grant execute on function public.unsubscribe(uuid) to anon, authenticated;

drop view if exists public.user_report;
create view public.user_report with (security_invoker = true) as
  select p.email, p.name, p.company, p.created_at as signed_up, p.last_seen, p.alerts,
         coalesce(array_to_string(p.alert_counties, ', '), case when p.alerts then 'All' end) as alert_counties,
         (select count(*) from public.visits v where v.user_id = p.id) as visits
  from public.profiles p order by p.last_seen desc nulls last;
