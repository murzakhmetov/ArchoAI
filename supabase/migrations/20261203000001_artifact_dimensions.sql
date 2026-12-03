-- Real size of scanned artifacts, measured by the OAK-D Lite depth camera on the turntable.
--
-- scripts/scripts/turntable_scan.py measures every view of one turn (stereo depth + accelerometer):
-- height, and the largest / smallest horizontal width over the views (length / width), in
-- millimetres. The 3D model is scaled to the same height. Empty for webcam scans and older rows.
--
-- Revert: alter table public.artifacts drop column if exists length_mm, drop column if exists width_mm,
--         drop column if exists height_mm;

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

commit;
