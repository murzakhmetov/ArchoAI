#!/usr/bin/env bash
# Smoke tests for the Supabase setup. Every check runs inside a transaction that is rolled back, so
# nothing is left behind (storage rows are inserted straight into storage.objects inside that
# transaction: this tests the POLICIES, not the Storage API). Each check creates the rows it needs, so
# it also works on an empty project.
#
#   bash supabase/tests/smoke.sh                 # the server on this Raspberry Pi (local stack)
#   REMOTE=<project ref> bash supabase/tests/smoke.sh   # a Supabase cloud project instead (logged-in CLI;
#                                                       # the CLI asks before it runs statements there)
#
# One CLI call per check: a full run takes several minutes. Do not run other `supabase db query`
# commands at the same time (the CLI logs in with a temporary role per call and calls can collide;
# the script retries such a collision a few times).
# Prints PASS or FAIL per check and exits non-zero if anything failed or could not run.

REMOTE="${REMOTE:-${REF:-}}"   # REF=<ref> is the older name of REMOTE
TARGET=()
[ -n "$REMOTE" ] && TARGET=("--remote=$REMOTE")
fail=0

if [ -n "$REMOTE" ] && ! command -v supabase >/dev/null 2>&1; then
  echo "FAIL  the supabase CLI is not on PATH"
  exit 2
fi
if [ -z "$REMOTE" ] && ! python3 -c 'import psycopg' 2>/dev/null; then
  echo "FAIL  python3-psycopg is missing (sudo apt install python3-psycopg)"
  exit 2
fi
echo "target: ${REMOTE:-local stack on this Pi}"

# Runs SQL through the Management API. Success output contains a "rows" key, an error contains "_tag".
run() {
  local out attempt=0
  while true; do
    if [ -n "$REMOTE" ]; then
      out="$(supabase db query "${TARGET[@]}" "$1" 2>&1)"
    else
      out="$(python3 "$(dirname "${BASH_SOURCE[0]}")/local_sql.py" "$1" 2>&1)"
    fi
    if echo "$out" | grep -qE 'DbConfigConnectTempRoleError|cli_login_postgres' && [ "$attempt" -lt 3 ]; then
      attempt=$((attempt + 1)); sleep 4; continue
    fi
    echo "$out"; return 0
  done
}

ok_rows() {         # name, sql, [extended regex that must match the output]
  out="$(run "$2")"
  if echo "$out" | grep -q '"_tag"' || ! echo "$out" | grep -q '"rows"'; then
    echo "FAIL  $1"; echo "$out" | head -4 | sed 's/^/      /'; fail=1; return
  fi
  if [ -n "$3" ] && ! echo "$out" | tr -d '\n' | grep -Eq "$3"; then
    echo "FAIL  $1 (output did not match $3)"; echo "$out" | head -6 | sed 's/^/      /'; fail=1; return
  fi
  echo "PASS  $1"
}

must_fail() {       # name, sql, extended regex that must appear in the error text
  out="$(run "$2")"
  if echo "$out" | grep -q '"_tag"' && echo "$out" | grep -Eq "$3"; then
    echo "PASS  $1"
  else
    echo "FAIL  $1 (expected an error matching $3)"; echo "$out" | head -4 | sed 's/^/      /'; fail=1
  fi
}

INS="insert into public.sensor_data(temperature,humidity,air_quality) values"
OBJ="insert into storage.objects (bucket_id, name, metadata) values"
# What the Storage API does for an upload with upsert: INSERT ... ON CONFLICT DO UPDATE on the current version.
OC='on conflict (bucket_id, name collate "C") where (archived_at is null) do update set metadata = excluded.metadata'

echo "--- sensor_data (anon = the ESP32 with the public key)"
ok_rows   "anon inserts a valid reading" \
  "begin; set local role anon; $INS (24.5,45,300) returning id; rollback;" '"id"'
must_fail "anon humidity 145 is refused" \
  "begin; set local role anon; $INS (24.5,145,300); rollback;" "row-level security"
ok_rows   "anon raw ADC maximum 4095 is accepted" \
  "begin; set local role anon; $INS (24.5,45,4095) returning id; rollback;" '"id"'
must_fail "anon air_quality 4096 is refused" \
  "begin; set local role anon; $INS (24.5,45,4096); rollback;" "row-level security"
must_fail "anon cannot set created_at" \
  "begin; set local role anon; insert into public.sensor_data(temperature,humidity,air_quality,created_at) values (24.5,45,300,'2100-01-01'); rollback;" "permission denied"
must_fail "anon cannot set id" \
  "begin; set local role anon; insert into public.sensor_data(id,temperature,humidity,air_quality) values (999999999,24.5,45,300); rollback;" "permission denied"
must_fail "anon rate limit: a second insert within 2 s is refused" \
  "begin; set local role anon; $INS (24.5,45,300); $INS (24.5,45,301); rollback;" "at most one anonymous insert"
must_fail "signed-in users cannot insert sensor_data (the app only reads it, the device is anon)" \
  "begin; set local role authenticated; $INS (24.5,45,300); rollback;" "permission denied"
INS6="insert into public.sensor_data(temperature,humidity,air_quality,soil_moisture,soil_temperature,air_ppm) values"
ok_rows   "anon inserts a reading with soil moisture, soil temperature and air ppm" \
  "begin; set local role anon; $INS6 (24.5,45,300,37.5,18.25,612) returning id; rollback;" '"id"'
ok_rows   "anon may leave the soil and ppm values empty (null)" \
  "begin; set local role anon; $INS6 (24.5,45,300,null,null,null) returning id; rollback;" '"id"'
must_fail "anon soil moisture 101 is refused" \
  "begin; set local role anon; $INS6 (24.5,45,300,101,18,612); rollback;" "row-level security"
must_fail "anon soil temperature 126 is refused" \
  "begin; set local role anon; $INS6 (24.5,45,300,40,126,612); rollback;" "row-level security"
must_fail "anon air ppm 10001 is refused" \
  "begin; set local role anon; $INS6 (24.5,45,300,40,18,10001); rollback;" "row-level security"
ok_rows   "a future-dated row written by another role cannot lock the device out" \
  "begin; insert into public.sensor_data(temperature,humidity,air_quality,created_at) values (24.5,45,300,'2100-01-01'); set local role anon; $INS (24.5,45,300) returning id; rollback;" '"id"'

echo "--- artifacts"
# A constant UPDATE without WHERE reads no column, so no SELECT policy is involved: only an UPDATE policy could let it through.
ok_rows   "anon cannot update artifacts" \
  "begin; insert into public.artifacts(name) values ('smoke-keep'); set local role anon; update public.artifacts set name = 'smoke-changed'; reset role; select count(*) as changed from public.artifacts where name = 'smoke-changed'; rollback;" '"changed": *0'
ok_rows   "authenticated updates artifacts (more than 0 rows)" \
  "begin; insert into public.artifacts(name) values ('smoke'); set local role authenticated; with u as (update public.artifacts set name = name returning 1) select count(*) as updated_rows from u; rollback;" '"updated_rows": *[1-9]'
# 20261203000001, repeated by 20261205000001 for databases that recorded that version for another file.
ok_rows   "a measured size is stored (length_mm, width_mm, height_mm)" \
  "begin; set local role authenticated; insert into public.artifacts(name,length_mm,width_mm,height_mm) values ('smoke',81.2,60.4,35.5) returning height_mm; rollback;" '"height_mm": *35.5'
must_fail "a size of 0 mm is refused" \
  "begin; set local role authenticated; insert into public.artifacts(name,height_mm) values ('smoke',0); rollback;" "artifacts_dimensions_range_check"

echo "--- storage policies"
# No RETURNING here: anon has no SELECT policy on storage.objects, and RETURNING needs one.
ok_rows   "anon may upload a .glb into a model batch" \
  "begin; set local role anon; $OBJ ('models-01','smoke-test.glb','{\"size\":24}'); rollback;" '"rows": *\[\]'
must_fail "anon cannot upload a non-.glb into a model batch" \
  "begin; set local role anon; $OBJ ('models-01','smoke-test.txt','{\"size\":24}'); rollback;" "row-level security"
must_fail "anon cannot use a '..' path segment" \
  "begin; set local role anon; $OBJ ('models-01','a/../b.glb','{\"size\":24}'); rollback;" "row-level security"
ok_rows   "signed-in users can upsert a .glb (insert, then replace it): what the app's upload does" \
  "begin; set local role authenticated; $OBJ ('models-01','smoke-upsert.glb','{\"size\":24}') $OC; $OBJ ('models-01','smoke-upsert.glb','{\"size\":25}') $OC; select metadata->>'size' as size from storage.objects where bucket_id='models-01' and name='smoke-upsert.glb'; rollback;" '"size": *"25"'
must_fail "anon cannot upsert into a model batch (an upsert needs SELECT and UPDATE policies)" \
  "begin; set local role anon; $OBJ ('models-01','smoke-upsert-anon.glb','{\"size\":24}') $OC; rollback;" "row-level security"
ok_rows   "signed-in users can replace a model that lives in a FULL batch (no second copy needed)" \
  "begin; $OBJ ('models-01','smoke-full.glb','{\"size\":24}'); update public.model_buckets set capacity_bytes = 0 where bucket_id='models-01'; set local role authenticated; $OBJ ('models-01','smoke-full.glb','{\"size\":25}') $OC; reset role; select metadata->>'size' as size from storage.objects where bucket_id='models-01' and name='smoke-full.glb'; rollback;" '"size": *"25"'
must_fail "a NEW file is still refused in a full batch" \
  "begin; update public.model_buckets set capacity_bytes = 0 where bucket_id='models-01'; set local role authenticated; $OBJ ('models-01','smoke-new.glb','{\"size\":24}'); rollback;" "row-level security"
must_fail "the total cap also stops the OLD image bucket" \
  "begin; update public.app_limits set value_bigint = 0 where key='storage_total_cap_bytes'; set local role anon; $OBJ ('artifact-images','smoke.jpg','{\"size\":24}'); rollback;" "row-level security"
must_fail "the total cap also stops the legacy 3d1 bucket" \
  "begin; update public.app_limits set value_bigint = 0 where key='storage_total_cap_bytes'; set local role anon; $OBJ ('3d1','smoke.glb','{\"size\":24}'); rollback;" "row-level security"
# 20261205000002. Newer Storage versions refuse any DELETE on storage.objects unless storage.allow_delete_query
# is set, which the Storage API does before it deletes as the caller; set here too, so only the policies decide.
ok_rows   "signed-in users cannot delete stored files (models and photos)" \
  "begin; $OBJ ('models-01','smoke-del.glb','{\"size\":24}'), ('artifact-images','artifacts/smoke-del.jpg','{\"size\":24}'), ('artifact-images','private/smoke-del.jpg','{\"size\":24}'); set local storage.allow_delete_query = 'true'; set local role authenticated; with gone as (delete from storage.objects where name in ('smoke-del.glb','artifacts/smoke-del.jpg','private/smoke-del.jpg') returning 1) select count(*) as deleted from gone; rollback;" '"deleted": *0'
# Same idea: a constant UPDATE of every object. The model-batch row must change, the legacy 3d1 row must not.
ok_rows   "signed-in users can update model-batch objects but not objects of the legacy bucket 3d1" \
  "begin; $OBJ ('3d1','smoke-legacy.glb','{\"size\":1}'), ('models-01','smoke-batch.glb','{\"size\":1}'); set local role authenticated; update storage.objects set metadata = '{\"size\":2}'::jsonb; reset role; select (select metadata->>'size' from storage.objects where bucket_id='3d1' and name='smoke-legacy.glb') as legacy_size, (select metadata->>'size' from storage.objects where bucket_id='models-01' and name='smoke-batch.glb') as batch_size; rollback;" '"legacy_size": *"1".*"batch_size": *"2"|"batch_size": *"2".*"legacy_size": *"1"'

echo "--- table privileges (TRUNCATE ignores RLS, so only the privilege protects the data; rolled back either way)"
must_fail "anon cannot TRUNCATE sensor_data" \
  "begin; set local role anon; truncate public.sensor_data; rollback;" "permission denied"
must_fail "authenticated cannot TRUNCATE artifacts" \
  "begin; set local role authenticated; truncate public.artifacts; rollback;" "permission denied"
must_fail "authenticated cannot TRUNCATE model_files" \
  "begin; set local role authenticated; truncate public.model_files; rollback;" "permission denied"

echo "--- model_files and RPCs"
ok_rows   "anon cannot attach a file to an artifact, and cannot read model_files" \
  "begin; $OBJ ('models-01','smoke-reg.glb','{\"size\":24,\"mimetype\":\"model/gltf-binary\"}'); do \$\$ declare a uuid; begin insert into public.artifacts(name) values ('smoke-a') returning id into a; set local role anon; perform public.register_model_file('models-01','smoke-reg.glb', a); begin if (select count(*) from public.model_files) <> 0 then raise exception 'anon can read model_files'; end if; exception when insufficient_privilege then null; end; reset role; if (select artifact_id from public.model_files where object_path='smoke-reg.glb') is not null then raise exception 'anon attached a file to an artifact'; end if; end \$\$; rollback;"
ok_rows   "a recorded file is never re-pointed to another artifact" \
  "begin; $OBJ ('models-01','smoke-repoint.glb','{\"size\":24}'); do \$\$ declare a uuid; b uuid; r uuid; begin insert into public.artifacts(name) values ('smoke-a') returning id into a; insert into public.artifacts(name) values ('smoke-b') returning id into b; perform public.register_model_file('models-01','smoke-repoint.glb', a); perform public.register_model_file('models-01','smoke-repoint.glb', b); select artifact_id into r from public.model_files where object_path='smoke-repoint.glb'; if r is distinct from a then raise exception 're-pointed'; end if; end \$\$; rollback;"
ok_rows   "anon can ask which batch to use" \
  "begin; set local role anon; select public.pick_model_bucket(1000) as bucket; rollback;" '"bucket": *"models-01"'
ok_rows   "a full first batch spills over to the second" \
  "begin; update public.model_buckets set capacity_bytes = 0 where bucket_id='models-01'; select public.pick_model_bucket(24) as bucket; rollback;" '"bucket": *"models-02"'
must_fail "a file over the per-file limit (200 MiB on the Pi) is refused" \
  "select public.pick_model_bucket(250000000);" "54000|larger than"
# 20261128000002 (Pi only), repeated by 20261205000001 where that version was recorded for another file.
if [ -z "$REMOTE" ]; then
  ok_rows "the Pi takes a 100 MB model (200 MiB per file)" \
    "select public.pick_model_bucket(100000000) as bucket;" '"bucket": *"models-0[1-4]"'
else
  must_fail "the cloud refuses a 100 MB model (Free plan: 50 MiB per file)" \
    "select public.pick_model_bucket(100000000);" "54000|larger than"
fi
must_fail "the project cap stops pick_model_bucket" \
  "begin; update public.app_limits set value_bigint = 0 where key='storage_total_cap_bytes'; select public.pick_model_bucket(24); rollback;" "storage_full"
ok_rows   "a missing cap row falls back to the built-in default everywhere" \
  "begin; delete from public.app_limits where key='storage_total_cap_bytes'; select public.pick_model_bucket(24) as bucket, private.storage_under_cap() as under_cap; rollback;" '"bucket": *"models-01".*"under_cap": *true|"under_cap": *true.*"bucket": *"models-01"'
must_fail "anon cannot read usage numbers" \
  "begin; set local role anon; select * from public.model_storage_usage(); rollback;" "permission denied"
must_fail "anon cannot link files" \
  "begin; set local role anon; select public.link_model_files(); rollback;" "permission denied"

# 20261208000001: the scanner (anon) finishes a row it inserted early. Without the file these two fail with PGRST202/42883.
# The id is given as a literal: anon cannot read artifacts, so a sub-select run as anon finds no row.
ok_rows   "anon finishes a processing artifact with a scan model link, once" \
  "begin; insert into public.artifacts(id,name,status) values ('5c0ffee0-0000-4000-8000-00000000f1a1','smoke-fin','processing'); set local role anon; select public.finish_scan_artifact('5c0ffee0-0000-4000-8000-00000000f1a1', 'http://x.test/storage/v1/object/public/models-01/artifact_model_1_ab12cd34.glb') as first, public.finish_scan_artifact('5c0ffee0-0000-4000-8000-00000000f1a1', 'http://x.test/storage/v1/object/public/models-01/artifact_model_1_ab12cd34.glb') as again; rollback;" '"first": *true.*"again": *false|"again": *false.*"first": *true'
ok_rows   "the finish_scan_artifact probe (nil uuid) answers false" \
  "begin; set local role anon; select public.finish_scan_artifact('00000000-0000-0000-0000-000000000000') as probe; rollback;" '"probe": *false'
must_fail "finish_scan_artifact refuses a link that is not a scan model" \
  "begin; set local role anon; select public.finish_scan_artifact('00000000-0000-0000-0000-000000000000', 'http://x.test/evil.glb'); rollback;" "scan model link"

BOX="insert into public.box_data(temperature,humidity) values"
echo "--- box_data (anon = the Box ESP32 with the public key; 20261203000003)"
ok_rows   "anon inserts a valid Box reading" \
  "begin; set local role anon; $BOX (22.5,48) returning id; rollback;" '"id"'
must_fail "anon Box humidity 101 is refused" \
  "begin; set local role anon; $BOX (22.5,101); rollback;" "row-level security"
must_fail "anon Box temperature -41 is refused" \
  "begin; set local role anon; $BOX (-41,40); rollback;" "row-level security"
must_fail "anon cannot set created_at on box_data" \
  "begin; set local role anon; insert into public.box_data(temperature,humidity,created_at) values (22,40,'2100-01-01'); rollback;" "permission denied"
must_fail "anon cannot set id on box_data" \
  "begin; set local role anon; insert into public.box_data(id,temperature,humidity) values (999999,22,40); rollback;" "permission denied"
must_fail "anon Box rate limit: a second insert within 2 s is refused" \
  "begin; set local role anon; $BOX (22,40); $BOX (22,41); rollback;" "at most one anonymous insert"
ok_rows   "a future-dated Box row cannot lock the Box out" \
  "begin; insert into public.box_data(temperature,humidity,created_at) values (22,40,'2100-01-01'); set local role anon; $BOX (22,40) returning id; rollback;" '"id"'
must_fail "signed-in users cannot insert box_data" \
  "begin; set local role authenticated; $BOX (22,40); rollback;" "permission denied"
ok_rows   "signed-in users read box_data (the app's BOX tab)" \
  "begin; $BOX (22,40); set local role authenticated; select count(*) as n from public.box_data; rollback;" '"n": *[1-9]'
ok_rows   "anon reads box_data" \
  "begin; $BOX (22,40); set local role anon; select count(*) as n from public.box_data; rollback;" '"n": *[1-9]'
must_fail "anon cannot update box_data" \
  "begin; set local role anon; update public.box_data set humidity = 1; rollback;" "permission denied"
must_fail "anon cannot delete box_data" \
  "begin; set local role anon; delete from public.box_data; rollback;" "permission denied"
must_fail "anon cannot TRUNCATE box_data" \
  "begin; set local role anon; truncate public.box_data; rollback;" "permission denied"

echo "--- artifact_locations (the phone's GPS position)"
# What supabase_flutter's upsert(onConflict: 'artifact_id').select(...) sends through PostgREST.
UP="insert into public.artifact_locations(artifact_id,latitude,longitude,accuracy) select id, 51.23, 51.37, 8 from public.artifacts where name = 'loc-a' on conflict (artifact_id) do update set artifact_id = excluded.artifact_id, latitude = excluded.latitude, longitude = excluded.longitude, accuracy = excluded.accuracy returning artifact_id, latitude, longitude, accuracy, updated_at"
ok_rows   "signed-in users upsert a location twice (insert, then update) like the app" \
  "begin; insert into public.artifacts(name) values ('loc-a'); set local role authenticated; $UP; $UP; select count(*) as n, max(latitude) as lat from public.artifact_locations; rollback;" '"n": *1'
must_fail "anon cannot read locations" \
  "begin; set local role anon; select * from public.artifact_locations; rollback;" "permission denied"
must_fail "anon cannot write locations" \
  "begin; insert into public.artifacts(name) values ('loc-a'); set local role anon; $UP; rollback;" "permission denied"
must_fail "latitude 91 is refused" \
  "begin; insert into public.artifacts(name) values ('loc-a'); set local role authenticated; insert into public.artifact_locations(artifact_id,latitude,longitude) select id, 91, 0 from public.artifacts where name='loc-a'; rollback;" "artifact_locations_latitude_check|check constraint"
must_fail "signed-in users cannot set updated_at (the database sets it)" \
  "begin; insert into public.artifacts(name) values ('loc-a'); set local role authenticated; insert into public.artifact_locations(artifact_id,latitude,longitude,updated_at) select id, 1, 1, '2000-01-01' from public.artifacts where name='loc-a'; rollback;" "permission denied"
ok_rows   "deleting the artifact deletes its location" \
  "begin; insert into public.artifacts(name) values ('loc-a'); insert into public.artifact_locations(artifact_id,latitude,longitude) select id, 1, 1 from public.artifacts where name='loc-a'; delete from public.artifacts where name='loc-a'; select count(*) as n from public.artifact_locations; rollback;" '"n": *0'

echo "--- artifacts constraints (turntable photos, OAK-D dimensions) and realtime"
must_fail "more than 36 angle photos are refused" \
  "begin; insert into public.artifacts(name, photo_urls) values ('p', array_fill('x'::text, array[37])); rollback;" "artifacts_photo_urls_count_check"
must_fail "a dimension of 0 mm is refused" \
  "begin; insert into public.artifacts(name, height_mm) values ('d', 0); rollback;" "artifacts_dimensions_range_check"
ok_rows   "dimensions may stay empty (webcam scans)" \
  "begin; insert into public.artifacts(name) values ('d') returning id; rollback;" '"id"'
must_fail "an unknown status is refused" \
  "begin; insert into public.artifacts(name, status) values ('s', 'scanning'); rollback;" "artifacts_status_check"
ok_rows   "sensor_data and artifacts are in the realtime publication, box_data is not" \
  "select (bool_or(tablename='artifacts') and bool_or(tablename='sensor_data') and not bool_or(tablename='box_data')) as ok from pg_publication_tables where pubname='supabase_realtime' and schemaname='public';" '"ok": *true'

exit $fail
