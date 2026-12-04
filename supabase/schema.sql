-- ============================================================================
-- RouteSure – Mangaluru City Bus Journey Planner
-- Supabase Postgres Schema (with RLS enabled on all public tables)
-- ============================================================================

-- 1. Bus Routes Table (Public read-only transit metadata)
create table if not exists public.bus_routes (
  id text primary key,
  route_no text not null unique,
  source_name text not null,
  destination_name text not null,
  frequency_minutes integer not null default 30,
  total_run_minutes integer not null default 45,
  is_demo_data boolean not null default true,
  created_at timestamptz not null default now()
);

alter table public.bus_routes enable row level security;

drop policy if exists "Allow public read access to bus_routes" on public.bus_routes;
create policy "Allow public read access to bus_routes"
  on public.bus_routes
  for select
  to anon, authenticated
  using (true);

-- 2. Bus Stops Table (Public read-only stop coordinates & route sequence)
create table if not exists public.bus_stops (
  id bigserial primary key,
  stop_id text not null,
  stop_name text not null,
  route_id text not null references public.bus_routes(id) on delete cascade,
  stop_order integer not null,
  lat double precision not null,
  lng double precision not null,
  coord_quality text not null default 'anchor',
  base_arrival text,
  unique (route_id, stop_order)
);

create index if not exists idx_bus_stops_stop_id on public.bus_stops(stop_id);
create index if not exists idx_bus_stops_route_id on public.bus_stops(route_id);

alter table public.bus_stops enable row level security;

drop policy if exists "Allow public read access to bus_stops" on public.bus_stops;
create policy "Allow public read access to bus_stops"
  on public.bus_stops
  for select
  to anon, authenticated
  using (true);

-- 3. Saved Journeys Table (Authenticated users own their saved plans)
create table if not exists public.saved_journeys (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  source_label text not null,
  destination_label text not null,
  required_arrival_time text not null,
  routes_used text[] not null default '{}',
  reliability_label text not null,
  summary_text text not null,
  created_at timestamptz not null default now()
);

create index if not exists idx_saved_journeys_user_id on public.saved_journeys(user_id);

alter table public.saved_journeys enable row level security;

drop policy if exists "Users can view their own saved journeys" on public.saved_journeys;
create policy "Users can view their own saved journeys"
  on public.saved_journeys
  for select
  to authenticated
  using ((select auth.uid()) = user_id);

drop policy if exists "Users can insert their own saved journeys" on public.saved_journeys;
create policy "Users can insert their own saved journeys"
  on public.saved_journeys
  for insert
  to authenticated
  with check ((select auth.uid()) = user_id);

drop policy if exists "Users can delete their own saved journeys" on public.saved_journeys;
create policy "Users can delete their own saved journeys"
  on public.saved_journeys
  for delete
  to authenticated
  using ((select auth.uid()) = user_id);

-- Grant Data API access explicitly (RLS still enforces row-level rules)
grant select on public.bus_routes to anon, authenticated;
grant select on public.bus_stops to anon, authenticated;
grant select, insert, delete on public.saved_journeys to authenticated;
grant usage, select on sequence public.bus_stops_id_seq to anon, authenticated;
