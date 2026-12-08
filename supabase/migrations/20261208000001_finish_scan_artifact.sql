-- 20261208000001_finish_scan_artifact.sql
--
-- finish_scan_artifact(): lets the turntable scanner save an artifact early and finish it later.
-- The scanner inserts the row right after Gemini answered, with status 'processing' and no model, so the
-- app shows the scan at once. When the 3D model is ready (or has failed) it calls this function. The
-- scanner uses the publishable (anon) key, which may insert artifacts but may not read or update them
-- (see "Who may do what" in supabase/README.md), so the update runs in a SECURITY DEFINER function.
--
--   * with p_model_url: status 'complete', model_url set, tripo_task_id cleared;
--   * without it: status 'pending' (saved without a model), tripo_task_id set or kept.
--
-- Only a row that is still 'processing' and has no model is changed, so a finished, cataloged or edited
-- row is never touched, and a second call changes nothing. It returns true when this call changed the
-- row, false otherwise (also for an unknown id), and nothing else: it gives no way to read rows.
-- The model link must be a scan model of a storage bucket (artifact_model_<...>.glb, written by the scanner).
--
-- A server without this file still works: the scanner then writes the row together with the model, as before.
-- Idempotent (create or replace), one transaction. Revert (manual): drop function public.finish_scan_artifact(uuid, text, text);

begin;

create or replace function public.finish_scan_artifact(
  p_id            uuid,
  p_model_url     text default null,
  p_tripo_task_id text default null
)
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_changed integer;
begin
  if coalesce(p_model_url, '') <> '' then
    if length(p_model_url) > 2048
       or p_model_url !~ '^https?://[^/?#[:space:]]+/storage/v1/object/public/(models-[0-9]{2}|3d1)/artifact_model_[A-Za-z0-9._-]+[.]glb$' then
      raise exception 'not a scan model link' using errcode = '22023';
    end if;
    update public.artifacts
       set model_url = p_model_url, status = 'complete', tripo_task_id = null
     where id = p_id and status = 'processing' and coalesce(model_url, '') = '';
  else
    if length(coalesce(p_tripo_task_id, '')) > 200 then
      raise exception 'tripo_task_id is too long' using errcode = '22023';
    end if;
    update public.artifacts
       set status = 'pending', tripo_task_id = coalesce(nullif(p_tripo_task_id, ''), tripo_task_id)
     where id = p_id and status = 'processing' and coalesce(model_url, '') = '';
  end if;
  get diagnostics v_changed = row_count;
  return v_changed > 0;
end
$$;

revoke all on function public.finish_scan_artifact(uuid, text, text) from public;
-- service_role is named on purpose: see 20261207000001 (a project without default function privileges).
grant execute on function public.finish_scan_artifact(uuid, text, text) to anon, authenticated, service_role;

commit;

notify pgrst, 'reload schema';
