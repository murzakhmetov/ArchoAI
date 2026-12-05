-- 20261205000002_no_storage_delete.sql
--
-- Signed-in users can no longer delete stored files: the 3D models in models-01..04 and the photos in
-- artifact-images.
--
-- Anyone can register an account that works at once (no e-mail confirmation, see "Open decisions" in
-- supabase/README.md), and the app registers the same account on the other server. With the three
-- DELETE policies below, every such account could delete every model and photo on both servers, one
-- request per file, and the files cannot be brought back. No client needs them: the app only uploads
-- and replaces files (an upsert needs INSERT, SELECT and UPDATE, not DELETE), the scanner only uploads,
-- and server/replicate.py uses the secret key, which bypasses row level security. Uploading, replacing
-- and reading files work as before. To delete a file: Studio (Storage), `supabase storage rm`, or the
-- Storage API with the secret key.
--
-- Idempotent, one transaction. Revert (manual):
--   create policy "models_delete_authenticated" on storage.objects for delete to authenticated
--     using (bucket_id in (select b.bucket_id from public.model_buckets b where b.batch_no > 0));
--   create policy "Allow all for authenticated users cljxsj_3" on storage.objects for delete
--     to authenticated using (bucket_id = 'artifact-images');
--   create policy "Give users authenticated access to folder cljxsj_3" on storage.objects for delete
--     to authenticated using (bucket_id = 'artifact-images' and (storage.foldername(name))[1] = 'private'
--     and auth.role() = 'authenticated');

begin;

drop policy if exists "models_delete_authenticated" on storage.objects;
drop policy if exists "Allow all for authenticated users cljxsj_3" on storage.objects;
drop policy if exists "Give users authenticated access to folder cljxsj_3" on storage.objects;

commit;
