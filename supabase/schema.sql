-- AI Workstation: collegamento telefono <-> PC. Incolla tutto in Supabase > SQL Editor > Run.
-- Crea solo tabelle con prefisso aiws_ : non tocca le altre applicazioni del progetto.
create table if not exists public.aiws_devices (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  name text not null check (char_length(name) <= 80),
  last_seen timestamptz not null default now(),
  state text not null default '' check (octet_length(state) <= 100000),
  state_signature text not null default ''
);

create table if not exists public.aiws_commands (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  device_id uuid not null references public.aiws_devices(id) on delete cascade,
  kind text not null check (kind in ('prompt', 'reply', 'confirm', 'stop')),
  payload text not null check (octet_length(payload) <= 20000),
  signature text not null check (char_length(signature) = 64),
  created timestamptz not null default now(),
  done boolean not null default false,
  outcome text not null default ''
);
create index if not exists aiws_commands_queue on public.aiws_commands (device_id, done, created);

alter table public.aiws_devices enable row level security;
alter table public.aiws_commands enable row level security;

drop policy if exists aiws_devices_own on public.aiws_devices;
create policy aiws_devices_own on public.aiws_devices for all to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());

drop policy if exists aiws_commands_own on public.aiws_commands;
create policy aiws_commands_own on public.aiws_commands for all to authenticated
  using (user_id = auth.uid())
  with check (user_id = auth.uid() and exists (
    select 1 from public.aiws_devices d where d.id = device_id and d.user_id = auth.uid()));

revoke all on public.aiws_devices, public.aiws_commands from anon;
grant select, insert, update, delete on public.aiws_devices, public.aiws_commands to authenticated;
