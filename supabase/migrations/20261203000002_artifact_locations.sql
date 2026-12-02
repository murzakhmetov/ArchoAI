-- 20261203000002_artifact_locations.sql
--
-- Where an artifact was found: the phone's GPS position, set by the app (automatically for an
-- artifact added on the phone, with a button for the others).
--
-- Its own table on purpose, not columns of artifacts: server/replicate.py compares and copies
-- artifacts rows with ALL their columns, so a column that exists on one server only would make
-- every artifact differ and every copy to the other server fail. This table is not replicated:
-- a location stays on the server the phone wrote it to.
--
-- Access as artifacts: signed-in users read; they also insert and update (upsert from the app).
-- anon has no access. Deleting the artifact deletes its location.
--
-- Idempotent, one transaction. Revert (manual):
--   drop table if exists public.artifact_locations;
--   drop function if exists public.artifact_locations_touch();

begin;

create table if not exists public.artifact_locations (
  artifact_id uuid primary key references public.artifacts (id) on delete cascade,
  latitude    double precision not null check (latitude between -90 and 90),
  longitude   double precision not null check (longitude between -180 and 180),
  accuracy    double precision check (accuracy is null or accuracy between 0 and 100000),
  updated_at  timestamptz not null default now()
);

comment on table public.artifact_locations is 'GPS position of an artifact, from the phone (WGS84)';
comment on column public.artifact_locations.accuracy is 'Horizontal accuracy of the fix, metres';

alter table public.artifact_locations enable row level security;

-- New tables get every privilege by default on Supabase; keep only what is needed.
revoke all on table public.artifact_locations from anon, authenticated;
grant select on table public.artifact_locations to authenticated;
grant insert (artifact_id, latitude, longitude, accuracy) on table public.artifact_locations to authenticated;
-- A PostgREST upsert also sets the key column (artifact_id = excluded.artifact_id).
grant update (artifact_id, latitude, longitude, accuracy) on table public.artifact_locations to authenticated;
grant all on table public.artifact_locations to service_role;

drop policy if exists "artifact_locations_read" on public.artifact_locations;
create policy "artifact_locations_read"
  on public.artifact_locations
  for select
  to authenticated
  using (true);

drop policy if exists "artifact_locations_insert" on public.artifact_locations;
create policy "artifact_locations_insert"
  on public.artifact_locations
  for insert
  to authenticated
  with check (true);

drop policy if exists "artifact_locations_update" on public.artifact_locations;
create policy "artifact_locations_update"
  on public.artifact_locations
  for update
  to authenticated
  using (true)
  with check (true);

-- updated_at is the time of the last write, set by the database.
create or replace function public.artifact_locations_touch()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end
$$;

drop trigger if exists artifact_locations_touch_trg on public.artifact_locations;
create trigger artifact_locations_touch_trg
  before insert or update on public.artifact_locations
  for each row execute function public.artifact_locations_touch();

commit;

notify pgrst, 'reload schema';
