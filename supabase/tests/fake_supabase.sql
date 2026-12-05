-- Minimal stand-in for what a NEW Supabase database already has before the files of supabase/migrations
-- run: the API roles (anon, authenticated, service_role with BYPASSRLS like the secret key), auth.role(),
-- the storage tables with row level security and the unique index that an upsert targets,
-- storage.foldername(), the buckets of supabase/config.toml, the supabase_realtime publication and
-- Supabase's default privileges on schema public. test_migrations.py loads it into a throwaway
-- PostgreSQL database; it is never applied to a real server.

do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then
    create role anon nologin noinherit;
    create role authenticated nologin noinherit;
    create role service_role nologin noinherit bypassrls;
  end if;
end
$$;

grant usage on schema public to anon, authenticated, service_role;
alter default privileges in schema public grant all on tables    to anon, authenticated, service_role;
alter default privileges in schema public grant all on functions to anon, authenticated, service_role;
alter default privileges in schema public grant all on sequences to anon, authenticated, service_role;

create schema auth;
create function auth.role() returns text language sql stable
  as $$ select coalesce(nullif(current_setting('request.jwt.claim.role', true), ''), current_setting('role', true)) $$;
grant usage on schema auth to anon, authenticated, service_role;
grant execute on all functions in schema auth to anon, authenticated, service_role;

create schema storage;
grant usage on schema storage to anon, authenticated, service_role;
create table storage.buckets (
  id                 text primary key,
  name               text not null,
  public             boolean default false,
  file_size_limit    bigint,
  allowed_mime_types text[],
  created_at         timestamptz default now(),
  updated_at         timestamptz default now()
);
create table storage.objects (
  id          uuid primary key default gen_random_uuid(),
  bucket_id   text references storage.buckets (id),
  name        text collate "C",
  owner       uuid,
  created_at  timestamptz default now(),
  updated_at  timestamptz default now(),
  metadata    jsonb,
  archived_at timestamptz
);
create unique index bucketid_objname on storage.objects (bucket_id, name collate "C") where archived_at is null;
alter table storage.buckets enable row level security;
alter table storage.objects enable row level security;
grant all on storage.buckets, storage.objects to anon, authenticated, service_role;

create function storage.foldername(name text) returns text[] language plpgsql as $$
declare
  parts text[] := string_to_array(name, '/');
begin
  return parts[1:array_length(parts, 1) - 1];
end
$$;
grant execute on function storage.foldername(text) to anon, authenticated, service_role;

insert into storage.buckets (id, name, public) values
  ('models-01', 'models-01', true), ('models-02', 'models-02', true),
  ('models-03', 'models-03', true), ('models-04', 'models-04', true),
  ('artifact-images', 'artifact-images', true), ('3d1', '3d1', true);

create publication supabase_realtime;
