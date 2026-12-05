-- 20261206000001_model_storage_grants.sql
--
-- Table privileges for the three model-storage tables (20261113000002): app_limits, model_buckets and
-- model_files. That file created them and wrote row level security policies, but no GRANT: it counted on
-- Supabase's default privileges (every new table in schema public is granted to anon, authenticated and
-- service_role). A project that no longer exposes new tables to the Data API on its own (see the note in
-- 20260101000000_baseline_tables.sql) gives these tables to nobody, and then
--   * a signed-in user's upload of a .glb into a model bucket fails with 42501: the upload policies read
--     public.model_buckets as the signed-in user, and
--   * the app cannot read public.model_files (the list of stored models) or public.app_limits.
-- The Pi's current stack has the default privileges, so nothing changes there: granting a privilege that
-- is already held is a no-op.
--
-- What is granted (what the policies and the app use, not more):
--   authenticated  SELECT   (the policies app_limits_read, model_buckets_read and model_files_read apply)
--   service_role   ALL      (server/replicate.py, the backup and Studio use the secret key)
-- anon gets nothing: since 20261113000005 anonymous users cannot read model_files, and the others were
-- never for them. Writes to these tables go through the SECURITY DEFINER functions (register_model_file,
-- link_model_files), which do not need a table privilege of the caller.
--
-- Idempotent, one transaction. Revert (manual): revoke select on table <the tables> from authenticated;
-- (service_role keeps ALL on the tables of the other migrations, so only revoke it where it was added).

begin;

grant select on table public.app_limits, public.model_buckets, public.model_files to authenticated;
grant all on table public.app_limits, public.model_buckets, public.model_files to service_role;

commit;

notify pgrst, 'reload schema';
