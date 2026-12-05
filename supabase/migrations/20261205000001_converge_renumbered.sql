-- 20261205000001_converge_renumbered.sql
--
-- Repeats the two migrations whose version number was later given to a different file.
--
-- The Supabase CLI (`supabase migration up`, `supabase db push`) matches applied migrations by VERSION
-- only. A database that applied an older file under a number therefore never runs the newer file with
-- the same number, and nothing reports it:
--   20261128000002  was soil_and_air_ppm on the soil branch (e86b474) and is now pi_large_models (soil
--                   became 000003 in bdd9282). Such a Pi keeps the 50 MiB model limit, so a Tripo Ultra
--                   model (about 60 MB) is refused with 54000.
--   20261203000001  was box_data on the Box branch (1069651) and is now artifact_dimensions (box_data
--                   became 000003 in 62f256b). Such a server has no length_mm / width_mm / height_mm:
--                   the scanner drops the sizes, and server/replicate.py cannot copy artifacts to it
--                   (PGRST204).
-- Never give a version number to another file: a file that moves gets a new, later timestamp.
--
-- For BOTH servers (the Pi and the cloud). Where both files already ran, nothing changes:
--   * the size columns and their CHECK are added only when they are missing (the same definitions as
--     20261203000001_artifact_dimensions.sql);
--   * the 200 MiB model limit of 20261128000002_pi_large_models.sql is set only where
--     20261126000001_pi_local_server.sql raised the storage cap above the 1 GB Free-plan quota (the
--     Pi), and only over the shipped 50 MiB value. A Free-plan cloud project keeps 50 MiB, its
--     platform limit.
--
-- Idempotent, one transaction. Revert: as in 20261203000001_artifact_dimensions.sql and
-- 20261128000002_pi_large_models.sql (see their headers).

begin;

alter table public.artifacts
  add column if not exists length_mm real,
  add column if not exists width_mm real,
  add column if not exists height_mm real;

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conrelid = 'public.artifacts'::regclass and conname = 'artifacts_dimensions_range_check'
  ) then
    alter table public.artifacts
      add constraint artifacts_dimensions_range_check check (
        (length_mm is null or (length_mm > 0 and length_mm < 5000)) and
        (width_mm is null or (width_mm > 0 and width_mm < 5000)) and
        (height_mm is null or (height_mm > 0 and height_mm < 5000)));
  end if;
end
$$;

update public.app_limits
   set value_bigint = 209715200,
       note = 'Raspberry Pi server: 200 MiB per model file (Tripo Ultra quality). Must match file_size_limit of the model buckets in supabase/config.toml.',
       updated_at = now()
 where key = 'model_max_file_bytes'
   and value_bigint = 52428800
   and exists (select 1 from public.app_limits cap
               where cap.key = 'storage_total_cap_bytes' and cap.value_bigint > 1000000000);

commit;

notify pgrst, 'reload schema';
