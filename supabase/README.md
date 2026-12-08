# Supabase backend

Runs **on the Raspberry Pi** as a self-hosted Supabase stack (see [`server/README.md`](../server/README.md)): the database and the files live on the Pi. The cloud project `wvhdhfddtusppjmsgmvn` (Free plan) is the second server: the turntable scanner saves every scan to both, and `server/replicate.py` on the Pi copies artifacts and readings between them every 2 minutes, so either one can take over ("Cloud, Pi, or both" in `server/README.md`). Both need the files of `migrations/`, the cloud without the Pi-only ones (see "Apply"). Everything here is plain SQL plus one `config.toml`, applied with the Supabase CLI.

## What is in this folder

| File | Purpose |
| --- | --- |
| `migrations/20260101000000_baseline_tables.sql` | The two original tables (`artifacts`, `sensor_data`) and the policies that existed before the other files, rebuilt from the live catalog. For a **fresh** project; on the live project it changes nothing. |
| `migrations/20261113000001_core_integrity.sql` | `artifacts`: UPDATE policy (the app's updates used to match 0 rows), realtime on `artifacts`, `updated_at`, `tripo_task_id`, CHECKs for `status` and `crack_percentage`, indexes. |
| `migrations/20261113000002_model_storage.sql` | Batched 3D model storage: `app_limits`, `model_buckets`, `model_files`, RPCs `pick_model_bucket()`, `register_model_file()`, `model_storage_usage()`, storage policies for `models-01..04`. |
| `migrations/20261113000003_sensor_data_device_insert.sql` | Lets the ESP32 insert readings again (value ranges, 1 insert per 2 s for `anon`). **Security trade-off**, kept in its own file; the revert statements are in its header. Narrowed to `anon` by `000007`. |
| `migrations/20261113000004_private_helpers.sql` | Moves internal helper functions to the `private` schema so they are not REST endpoints. |
| `migrations/20261113000005_harden.sql` | Total-cap guard on **every** bucket (restrictive policies), `anon` may insert only the three sensor columns, `register_model_file()` cannot attach or re-point a file, `link_model_files()`, path checks on uploads. |
| `migrations/20261113000006_revoke_unused_table_privileges.sql` | Removes TRUNCATE / REFERENCES / TRIGGER from `anon` and `authenticated` (TRUNCATE ignores row level security). |
| `migrations/20261113000007_sensor_data_authenticated_readonly.sql` | Signed-in users can no longer insert into `sensor_data` (a future-dated row locked the ESP32 out), and the device rate limit ignores future-dated rows. |
| `migrations/20261113000008_replace_in_full_batch.sql` | Replacing a model that lives in a full batch is allowed (an upsert of an existing name), so re-generating a model no longer leaves a second copy in the next batch. A new file is still refused in a full batch. |
| `migrations/20261126000001_pi_local_server.sql` | On the Pi: the storage cap becomes 20 GB and each model batch 5 GB (the 1 GB Free-plan quota does not apply). Only the shipped cloud values are changed. Not for a Free-plan project. |
| `migrations/20261128000001_artifact_photo_urls.sql` | `artifacts.photo_urls`: the links of all angle photos of a turntable scan (0, 60, ..., 300 degrees), at most 36; empty for other scans. |
| `migrations/20261128000002_pi_large_models.sql` | On the Pi: a model file may be up to 200 MiB (Tripo Ultra quality), the same as `file_size_limit` in `config.toml`. Only the shipped 50 MiB value is changed. Not for a Free-plan project (its platform limit is 50 MiB). |
| `migrations/20261128000003_soil_and_air_ppm.sql` | New nullable readings in `sensor_data`: `soil_moisture` (%), `soil_temperature` (°C) and `air_ppm` (air quality in ppm, CO2 equivalent). `anon` may insert them within their ranges; null is allowed (older firmware, a sensor that is not connected). |
| `migrations/20261203000001_artifact_dimensions.sql` | `artifacts.length_mm`, `width_mm`, `height_mm`: the real size measured by the OAK-D Lite depth camera on the turntable, in millimetres (above 0 and below 5000); empty for other scans. |
| `migrations/20261203000002_artifact_locations.sql` | New table `artifact_locations`: the phone's GPS position of an artifact (`latitude`, `longitude`, `accuracy` in metres), one row per artifact, deleted with it. Signed-in users read and upsert; `anon` has no access; `updated_at` is set by the database. A table of its own because `server/replicate.py` copies `artifacts` rows with all their columns; this table is not replicated. |
| `migrations/20261203000003_box_data.sql` | New table `box_data` for the Box unit (`box_fans/box_fans.ino`): air `temperature` and `humidity`. Everyone reads; `anon` (the ESP32) inserts only those two columns within the sensor ranges, one row per 2 s; signed-in users only read. Not replicated by `server/replicate.py`. The fans are not here: they go through Firebase. |
| `migrations/20261205000001_converge_renumbered.sql` | Repeats `20261128000002` and `20261203000001` where they were skipped: those version numbers once belonged to other files, and the CLI matches applied migrations by version only. Adds the size columns where they are missing, and sets the 200 MiB model limit only on the Pi (where the storage cap is above the 1 GB Free-plan quota). For both servers; it changes nothing where both files ran. |
| `migrations/20261205000002_no_storage_delete.sql` | Signed-in users can no longer delete stored files (models and photos); only the secret key can. No client deletes files. |
| `migrations/20261206000001_model_storage_grants.sql` | Table privileges for `app_limits`, `model_buckets` and `model_files` (they relied on the default privileges of the project): signed-in users read them, the secret key has all. On a project that no longer exposes new tables on its own, model uploads and the app's list of models failed with 42501 without it; where the defaults exist it changes nothing. For both servers. |
| `migrations/20261207000001_model_functions_service_role.sql` | `EXECUTE` on `pick_model_bucket`, `register_model_file`, `link_model_files` and `model_storage_usage` for the secret key (`service_role`), which the replicator uses: those functions were revoked from `PUBLIC`, and a project without default function privileges left it without access (the replicator got 42501 and skipped every model copy). Where the defaults exist it changes nothing. |
| `migrations/20261208000001_finish_scan_artifact.sql` | New function `finish_scan_artifact(p_id, p_model_url, p_tripo_task_id)`. The scanner saves an artifact early with status `processing` (so the app shows it at once) and finishes it later through this function, because its publishable (`anon`) key may insert artifacts but not read or update them. It changes only a row that is still `processing` and has no model: with a scan model link (`artifact_model_<...>.glb` in a storage bucket, else error `22023`) the row becomes `complete`; without one it becomes `pending` and keeps or sets `tripo_task_id`. It returns `true` when it changed the row, `false` otherwise (also for an unknown id), and nothing else. For both servers. Without it the scanner still works: on the Pi it finishes the row with the Pi's own secret key, on any other server the row is written together with the model, as before. |
| `config.toml` | The stack on the Pi: API gateway on port 54331 of 127.0.0.1 (the network reaches it on 54321 through `server/systemd/archoai-api-lan.service`), its own secrets from `supabase/.env` (`env(...)`), S3 protocol off. Declares the four model buckets `models-01..04` (public, 200 MiB, glTF binary types; the `.glb` name is enforced by the storage policy, not by the bucket) and the two older buckets with limits: `artifact-images` (10 MiB, images) and `3d1` (50 MiB, legacy). |
| `snapshots/` | The state before the changes (policies, columns, buckets, grants) and the Supabase advisor reports before and after. |
| `tests/smoke.sh` | Policy and RPC checks that run inside rolled-back transactions. |
| `tests/local_sql.py` | Runs a multi-statement check on the Pi's database (the CLI cannot send those locally) and prints it like `supabase db query`. |
| `tests/migration_drift.py` | Checks that the migration files still describe the live database (see "Tests"). |
| `tests/test_migrations.py`, `tests/fake_supabase.sql` | Applies the migration files to a throwaway PostgreSQL, with a stand-in for what Supabase provides (see "Tests"). |

## Apply

**On the Pi** nothing is applied by hand: `bash server/setup.sh` (or `sudo systemctl restart archoai-supabase`) starts the
stack; on a new database it applies every file of `migrations/` in name order and creates the buckets from `config.toml`.
A new migration file is applied to the running database with `supabase migration up` (the local migration history
lists every file: `supabase migration list`). If it stops because local files would be inserted before the last
applied migration (the moved `20261128000003` and `20261203000003`), run `supabase migration up --include-all`: both
files are idempotent and nothing in them is replaced by a later file. Then run the checks:

```bash
bash supabase/tests/smoke.sh                 # every line must say PASS
python3 supabase/tests/migration_drift.py    # PASS: the files describe the database
```

**Never give a version number (the 14 digits) to another file**, also not when a branch file is renamed at a
merge. The CLI matches applied migrations by version only and silently skips a new file whose number a database
already recorded for an older one; this happened twice and `20261205000001` repairs it. A file that moves gets a
new timestamp, later than every existing file. `tests/test_migrations.py` checks the folder and the git history.

A new file such as `20261208000001_finish_scan_artifact.sql` is applied on the Pi with `cd supabase && supabase migration up`, then run the smoke test below (its `finish_scan_artifact` checks fail on a database without the file).
Without that file the scanner still works: on the Pi it finishes its rows with the Pi's own key, on other servers the row is written together with the model, as before; the app just shows a new scan a little later.

**On the Supabase cloud project** apply the files **in name order**, one by one. Each file is idempotent and
runs in one transaction. Never re-apply one file from the middle on its own: an older file can put back older code. For
example `000002` re-creates its helper functions in the exposed `public` schema, and `000004` replaces the newer versions
that `000005` installed. To re-apply, run every file from the one you want through the last one, in order. For the new `20261208000001_finish_scan_artifact.sql`, open the SQL editor of the project, paste the file and run it (it is idempotent). Skip the Pi-only files
`20261126000001_pi_local_server.sql` and `20261128000002_pi_large_models.sql` on a Free-plan project. Every other
file is for both servers, `20261205000001` included: it sets the 200 MiB limit only where the storage cap is above 1 GB (the Pi).

```bash
supabase db query --remote=<ref> -f supabase/migrations/<file>.sql
supabase seed buckets --linked --project-ref <ref>          # creates the buckets from config.toml
REMOTE=<ref> bash supabase/tests/smoke.sh
```

* Buckets are created with `seed buckets` (or the dashboard), never with SQL: Supabase protects `storage.buckets`.
* Storage objects cannot be deleted with SQL either; use the Storage API or `supabase storage rm`.

## How the batches work

> On the Pi, migration `20261126000001_pi_local_server.sql` sets the cap to **20 GB** and each batch to **5 GB**; the 1 GB quota and the 900 MB / 225 MB figures below are the values of the old Free-plan cloud project. The mechanism is the same.

Buckets do **not** add capacity. The Free plan gives 1 GB for **all** buckets of the project together, and 50 MB per file. The "batches" are a logical split:

* `model_buckets` lists the batches in order with a capacity each (4 x 225 MB) and an `is_active` flag. The legacy bucket `3d1` is batch 0 and inactive: it is read but never chosen.
* `pick_model_bucket(size)` returns the first active batch that still has room. When `models-01` is full, new files go to `models-02`, and so on. Errors: `53100` (`storage_full`), `54000` (file larger than 50 MB), `22023` (bad size).
* One global cap, `app_limits.storage_total_cap_bytes` (900,000,000 bytes, 10% below the real quota), is counted over **every** bucket, images and the legacy bucket included. When it is reached, uploads stop instead of hitting the plan quota.
* The cap is enforced in the database for every client, not only for ones that call the RPC: two restrictive policies on `storage.objects` (`storage_total_cap_guard_insert` and `_update`) are AND-ed with every other policy for `anon` and `authenticated`. No file size is known at policy time, and an upload that has not finished is not in `storage.objects` yet, so a few uploads in flight together can each go over the cap; the 100 MB of slack is there for that.
* `register_model_file()` records a stored file in `model_files` (bucket, path, real size read from storage, SHA-256, source, Tripo task id). `anon` can register a file but cannot attach it to an artifact, and a recorded file is never re-pointed to another artifact. `link_model_files()` (signed-in users only) links recorded files to the artifacts whose `model_url` points at them; the app calls it once per session after sign-in.
* Bandwidth (egress) is a separate Free plan limit that nothing here controls. The model buckets are public, so every viewer of a model uses it.

The four batches add up to the cap (4 x 225 MB = 900 MB), so models can use all of it; the cap, which also counts images and the legacy bucket, always wins. Do not raise the cap above about 900,000,000 bytes on the Free plan: the 100 MB below the 1 GB quota has to absorb uploads that are still in flight, and the cap only counts what `storage.objects` reports. To get real extra capacity you need a plan upgrade (then raise the cap and the batch capacities together) or a second Supabase project.

Add a batch:

1. Add a `[storage.buckets.models-05]` block to `config.toml` and run `supabase seed buckets --linked`.
2. `insert into public.model_buckets (bucket_id, batch_no, capacity_bytes) values ('models-05', 5, 225000000);`

Batch capacities are only the split between buckets; the cap always wins. If they add up to more than the cap, the last batch simply never fills.

## Who may do what

| Role | `artifacts` | `sensor_data` | model buckets | RPCs |
| --- | --- | --- | --- | --- |
| `anon` (publishable key, public in the repo) | insert | read; insert `temperature`, `humidity`, `air_quality`, `air_ppm`, `soil_moisture`, `soil_temperature` within ranges, 1 per 2 s | upload `.glb` while there is room (no upsert) | `pick_model_bucket`, `register_model_file`, `finish_scan_artifact` (finishes a `processing` row; returns only true/false) |
| `authenticated` (app users) | read, insert, update | read | read, upload, replace (upsert, also in a full batch); no delete: only the secret key deletes files (`20261205000002`) | the same plus `model_storage_usage`, `link_model_files` |

Ranges for `sensor_data`: temperature -40..125, humidity 0..100, `air_quality` 0..4095 (the raw 12-bit ADC value); optional (null allowed): `air_ppm` 0..10000, `soil_moisture` 0..100, `soil_temperature` -55..125. `anon` cannot set `id` or `created_at`, and the rate limit ignores rows dated in the future, so a bad timestamp cannot lock the device out.

## Open decisions

These were found like this and are left as they are. Each one is a product choice, not a bug.

* **Anyone can sign up, and a signed-up user can edit everything.** The project's auth settings (`/auth/v1/settings`, checked on 2026-11-14) have `disable_signup: false` and `mailer_autoconfirm: true`, so a new account works at once, with no e-mail confirmation. The app has a register screen, so this is intended, but the `authenticated` policies are `using (true)`: any account can read, insert and update every artifact, and upload and replace files in `models-01..04` and `artifact-images` (deleting files was removed by `20261205000002`: only the secret key can). Either turn sign-up off in the dashboard (Authentication, "Allow new users to sign up") if the set of users is fixed, or add an owner column to `artifacts` and `model_files` with per-user policies.
* **`anon` can insert artifact rows and upload to `artifact-images` and `3d1`** ("Allow public insert", "Allow public upload ..."). The Python rig uses the publishable key. The total cap, the size limits in `config.toml` and the policy guards bound the damage, but anyone with the key can fill the quota with images. Require sign-in for the rig, or move it to a secret key kept out of the repository, to close this.
* **The ESP32 inserts with the publishable key**, which is public (it is in `monitoring.cpp` and inside the app). On the Pi the gateway the CLI generates even lets any other `sb_...` value through as an anonymous request, so the publishable key is no access control at all: the anonymous role's policies are. Range checks, the column-level grant and the rate limit make abuse cheap to ignore but not impossible. A per-device token behind an Edge Function would close it.
* **Cap versus quota.** The cap counts `storage.objects` metadata sizes. If Supabase counts something else against the 1 GB, lower `storage_total_cap_bytes`.
* **Metadata from `anon` is not authenticated.** The Python rig registers its files as `anon`, so `sha256`, `source` and `tripo_task_id` in `model_files` are whatever the caller sent, and the first writer wins. They are bookkeeping, nothing reads them for access decisions. `anon` can also estimate how full the current batch is by calling `pick_model_bucket(size)` with different sizes.

## Tests

* `tests/smoke.sh` checks the policies and RPCs as `anon` and `authenticated` (69 checks, three of them for `finish_scan_artifact`; also box_data, artifact_locations and the artifact constraints), on the Pi by default (`REMOTE=<ref>` for a cloud project, one CLI call per check, several minutes). Do not run other `supabase db query` commands at the same time: the CLI logs in with a temporary role per call and two calls can collide (the script retries a few times). It prints `PASS` or `FAIL` per check and exits non-zero on any failure. It inserts straight into `storage.objects`, so it tests the policies, not the Storage API: resumable (TUS) and S3 uploads are not covered.
* `tests/migration_drift.py` re-applies all migration files in one rolled-back transaction and compares fingerprints of the schema before and after (about 370 facts: functions with bodies, grants and settings, columns, table and column grants, RLS flags, policies, constraints, indexes, triggers, realtime membership, seed rows). It also lists objects whose names appear in no file. A clean run means the files describe the live project; a hand edit in the dashboard shows up as a difference. It does not see hand-added columns or auto-named indexes. On the Pi it re-applies every file; on a cloud project (`--ref <ref>`, the only case that needs the `supabase` CLI) it leaves out the two Pi-only files and prints `skipped Pi-only: ...` (their seed rows would always show as differences). A cloud project that got the Pi-only files on purpose is therefore not checked against them.
* Verified once on 2026-11-14 in a rolled-back transaction: after dropping every object the migrations create (tables, functions, policies on `storage.objects`, the `private` schema), the nine files rebuilt the schema with all 298 facts identical to the live project (seed rows included). That script is not in the repository on purpose: it drops objects and is only safe because the transaction is rolled back.
* The baseline was also compared with the pre-change snapshot (`snapshots/2026-11-13_before.json`): same columns, same 14 policies, same grants, identity and realtime.
* `tests/test_migrations.py` needs no Supabase server and no key: it starts a throwaway PostgreSQL in a temporary folder (on the Pi: `sudo apt install postgresql`), loads `tests/fake_supabase.sql` in place of what Supabase provides (API roles, `auth.role()`, the storage tables, the realtime publication), applies the files and removes everything at the end. It checks a new Pi and a new cloud database, databases whose history recorded a reused version number for an older file (the size columns, the Pi's 200 MiB limit, the cloud's 50 MiB), that the newest files change nothing when they run again, nor the two moved files when they run late, and the drift check passes, that signed-in users cannot delete stored files but still upload and replace them, that `finish_scan_artifact()` finishes only a `processing` row for `anon` (link checks, grants, no way to read or update rows, a second call changes nothing), and that no version number was given to two files (also in the git history). Run it as a normal user (PostgreSQL refuses root): `python3 -m unittest discover -s supabase/tests -p 'test_migrations.py' -v`. CI runs it in the `server` job with `ARCHOAI_REQUIRE_POSTGRES=1` (a missing PostgreSQL fails there instead of skipping), and `server/check_all.sh` runs it as the step "migrations on a throwaway PostgreSQL" (it shows PASS with the number skipped when PostgreSQL is not installed, or when run as root).

## Known leftovers

* The Supabase advisor reports 8 warnings (`snapshots/2026-11-13_advisors_after.txt`): "leaked password protection" (a dashboard setting), two permissive INSERT policies on `artifacts` (the older ones above), and six notices that the intended RPCs are `SECURITY DEFINER` and callable by `anon` or signed-in users (`pick_model_bucket`, `register_model_file`, `model_storage_usage`, `link_model_files`; `finish_scan_artifact` adds one more of the same kind, limited to rows in `processing`). All of them run with `search_path = ''`; `register_model_file` and `link_model_files` also check the caller's role inside, and the others are limited by their grants.
* The Pi's publishable key is in `monitoring.cpp` (public by design: the policies of `anon` are the access control). The Wi-Fi name and password are no longer in the repository: they live in the git-ignored `secrets.h` next to `monitoring.cpp` (copy `secrets.example.h`). The old password is still in the git history of this public repository, so change it on the hotspot.
* `artifact-images` still carries three redundant "Give users authenticated access to folder ..." policies (select, insert, update) that the dashboard once generated; `20261205000002` removed the fourth (delete). They are harmless and are recreated by the baseline so that a fresh project matches.
* `scripts/scripts/generate_smooth_data.py` seeds 144 invented past readings with `created_at` at once. They are not marked (the replicator copies them to the other server and the app shows them like measured data), so it does nothing unless it is started with `--yes-write-synthetic`: use it only on a test server, never on the Pi that holds the real history. The publishable key cannot write `created_at` and bulk rows, so it needs a secret key: on the Pi it reads `ARCHOAI_SECRET_KEY` from `supabase/.env`, otherwise `SUPABASE_SERVICE_KEY` from the shell environment (never put a secret key in `archoai_app/.env`: that file is bundled into the app).
* A regenerated model replaces its previous file in the same batch. If that batch refuses (the cap is reached, or the batch was retired), the new file goes to another batch and the old object stays until someone removes it.
