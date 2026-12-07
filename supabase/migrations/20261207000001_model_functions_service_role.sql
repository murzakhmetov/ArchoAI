-- 20261207000001_model_functions_service_role.sql
--
-- EXECUTE on the model-storage functions for service_role (the secret key). 20261113000002 and
-- 20261113000005 revoke EXECUTE on pick_model_bucket, register_model_file, link_model_files and
-- model_storage_usage from PUBLIC and grant it to anon and authenticated only. service_role got it
-- from Supabase's default privileges (every new function in schema public is granted to it). A project
-- that no longer grants new objects to the API roles on its own (see the note in
-- 20260101000000_baseline_tables.sql, and 20261206000001 for the tables) leaves service_role without
-- it: server/replicate.py then gets 42501 from pick_model_bucket and skips every model copy.
--
-- Where the default privileges exist (the Pi's stack, a normal cloud project) service_role already holds
-- these privileges and this file changes nothing: granting a privilege that is held is a no-op.
--
-- Idempotent, one transaction. Revert (manual): revoke execute on function <the four> from service_role;
-- (only where the default privileges did not give it).

begin;

grant execute on function
  public.pick_model_bucket(bigint),
  public.register_model_file(text, text, uuid, text, text, text),
  public.link_model_files(),
  public.model_storage_usage()
to service_role;

commit;

notify pgrst, 'reload schema';
