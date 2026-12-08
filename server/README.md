# ArchoAI server on the Raspberry Pi

The database and the file storage of ArchoAI run on the Raspberry Pi itself. They replace the
Supabase cloud project (`wvhdhfddtusppjmsgmvn`) as the main server; the cloud project can stay as an optional
second copy (see [Cloud, Pi, or both](#cloud-pi-or-both)). The Pi runs the
open-source Supabase stack in Docker, so the mobile app, the ESP32 board and the scanner scripts
speak exactly the same API as before; only the address and the key changed.

| Part | Where |
| --- | --- |
| API for phones, the ESP32 and the scripts | `http://<pi address>:54321` (this Pi: `http://192.168.1.61:54321`) |
| Database (PostgreSQL 17) | Docker volume `supabase_db_ArchoAI`, port 54322 on 127.0.0.1 only |
| Files (photos, 3D models) | Docker volume `supabase_storage_ArchoAI`, served under `/storage/v1/object/public/...` |
| Services | auth (accounts), REST, storage, realtime (live dashboard), API gateway |
| Secrets | `supabase/.env` (git-ignored): JWT secret, publishable key, secret key |
| Client settings | `archoai_app/.env` (git-ignored): `SUPABASE_URL`, `SUPABASE_KEY`, `GEMINI_API_KEY`, ... |

## How it is wired

```
phone app ─┐                     ┌─ 127.0.0.1:54331  API gateway (Kong) ── auth, REST, storage, realtime
ESP32 ─────┼─► <pi>:54321 ──────►│
scripts ───┘   archoai-api-lan   └─ 127.0.0.1:54322  PostgreSQL (never reachable from the network)
               (socat forwarder)
```

* Docker publishes every container port on **127.0.0.1 only**: the stack runs on the Docker network
  `archoai_supabase`, created with `com.docker.network.bridge.host_binding_ipv4=127.0.0.1`
  (`/etc/docker/daemon.json` does the same for the default network).
* `archoai-api-lan.service` forwards port **54321** of all network interfaces to the gateway. Nothing
  else is reachable from the Wi-Fi, in particular not the database.
* The stack signs its own tokens (`supabase/.env`). The demo keys that every Supabase CLI install
  knows are not accepted. The S3 protocol of the storage is switched off.

## Setup (already done on this Pi)

```bash
bash server/setup.sh               # idempotent: secrets, Docker network, systemd services, app .env
python3 server/import_from_cloud.py   # once: copies the cloud data (rows, accounts, files) to the Pi
```

`setup.sh` needs Docker (`docker.io`), the Supabase CLI (`.deb` from the GitHub releases), `socat`
and Python 3. The first start downloads about 2.5 GB of images. The import needs `supabase login`
and reads the cloud project only; on 2026-11-26 it copied 66 artifacts, 144 sensor readings, 4
accounts and 74 photos. Users keep their passwords and sign in once more.

## Daily use

```bash
systemctl status archoai-supabase archoai-api-lan     # both start at boot
sudo systemctl restart archoai-supabase               # restart the stack (data is kept)
supabase status                                       # addresses (the gateway shows as 54331)
```

* **Never** run `supabase stop --no-backup` or `supabase db reset`: both delete the database.
  Plain `supabase start` without `--network-id archoai_supabase` would publish the ports on all
  interfaces; use the service instead.
* New migration file: `supabase migration up` applies it to the running database.
* Browse the data: `supabase db query "select ..."` on the Pi, or open the app.

## The clients

* **Mobile app:** `archoai_app/.env` must contain `SUPABASE_URL=http://<pi address>:54321` and the
  Pi's `SUPABASE_KEY` (setup.sh writes both). The file is bundled into the app at build time and is
  git-ignored, so copy it to the computer that builds the APK (`scp parallax@<pi>:ArchoAI/archoai_app/.env archoai_app/`).
  Phones must be on the same Wi-Fi as the Pi. Plain `http` is already allowed by the app
  (Android `usesCleartextTraffic`, iOS `NSAllowsArbitraryLoads`).
* **ESP32 (`monitoring.cpp`):** `SUPABASE_URL` and `SUPABASE_KEY` point at the Pi. The board must
  join the same Wi-Fi network as the Pi: its name and password go into `secrets.h` in the repository
  root (`cp secrets.example.h secrets.h`; git-ignored, so the password is never committed). Flash it
  from the Pi: plug the board into a USB port and run `bash server/esp32.sh upload`, which builds with
  that `secrets.h` (`build` only compiles, `monitor` shows its serial output). The Arduino IDE on a PC
  works too, with `secrets.h` in the sketch folder.
* **Scanner scripts:** read `archoai_app/.env`. `SUPABASE_URL` must be the Pi's network address, not
  127.0.0.1: the photo and model links stored in the database must open on the phones.
  `CAMERA_INDEX` selects the webcam (`0` for the single USB camera; `check_camera.py` lists them).

**Give the Pi a fixed address** (a DHCP reservation in the router). If the address changes anyway:

```bash
bash server/change_address.sh              # the address the Pi has now
bash server/change_address.sh 10.0.0.5     # or a given one
```

It rewrites the photo and model links stored in the database and every address of this Pi in
`archoai_app/.env` (`SUPABASE_URL` or `SUPABASE_FALLBACK_URL`), `server/replica.env`
(`REPLICA_LOCAL_PUBLIC_URL`), both copies of `monitoring.cpp` and, when it pointed at this Pi,
`box_fans/box_fans.ino`; a cloud address is never changed. It checks everything first and changes
nothing when a check fails. Then rebuild the app with the new `.env` and flash the ESP32 boards.

## Storage limits

The cloud's 1 GB Free-plan quota does not apply on the Pi. Migration
`20261126000001_pi_local_server.sql` sets the cap to 20 GB for all files together (4 model batches
of 5 GB). Check the card with `df -h /` and lower the cap when it gets full:
`update public.app_limits set value_bigint = <bytes> where key = 'storage_total_cap_bytes';`.

## Backups

The SD card is the weak point of a Pi. Make backups and copy them to another disk or computer:

```bash
python3 server/backup.py create                       # -> ~/archoai-backups/<date-time>/
python3 server/backup.py restore ~/archoai-backups/<folder>   # into a fresh server (after setup.sh)
```

A backup holds the rows (artifacts, their GPS locations, sensor and Box readings, model files,
accounts) and every stored file with its SHA-256. Every backup is a full copy of all stored files, so
`create` then deletes the oldest backups of the same folder and keeps the newest 3, the new one
included (`--keep N`; `--keep 0` keeps them all). It deletes only complete backups named
`<date-time>`, never other folders, and nothing when the backup fails (a failed backup removes its
own folder). A daily backup, for example: `crontab -e` and add
`30 3 * * * python3 /home/parallax/ArchoAI/server/backup.py create --keep 3`.
The card needs room for one more backup than you keep (`du -sh ~/archoai-backups/*`, `df -h /`).

## Cloud, Pi, or both

ArchoAI runs in one of three deployments. The clients (app, scanner scripts, ESP32) always talk to
**one** server; what changes is which one, and whether a second server is kept in step.

| Deployment | Clients use | Replication |
| --- | --- | --- |
| **Cloud only** | the Supabase cloud project (`SUPABASE_URL` of the project, or `SUPABASE_PROJECT_REF`) | none; no Pi needed |
| **Pi only** (the setup above) | the Pi, `http://<pi address>:54321` | none; leave `server/replica.env` out |
| **Both** | the Pi while it is reachable, otherwise the cloud | `server/replicate.py` on the Pi copies the data both ways |

A Pi that does not have `server/replica.env` behaves exactly as described above: the replicator
prints `replication not configured (server/replica.env)` and does nothing.

### Switch replication on

On the Pi, in the checked-out repository:

```bash
cp server/replica.env.example server/replica.env
nano server/replica.env           # REPLICA_URL, REPLICA_SECRET_KEY, REPLICA_LOCAL_PUBLIC_URL
python3 server/replicate.py --dry-run   # shows what would be written, writes nothing
bash server/setup.sh              # installs archoai-replicate.service + .timer (idempotent)
sudo systemctl start archoai-replicate.service   # first run now, then the timer repeats it
journalctl -u archoai-replicate -n 30     # what the last runs did
```

* `REPLICA_URL` is the cloud project address, `REPLICA_SECRET_KEY` its **secret** key (Dashboard,
  Project Settings, API Keys). Put them only into `server/replica.env`: the file is git-ignored,
  and the secret key must never be written into `archoai_app/.env` (that file is bundled into the app).
* `REPLICA_LOCAL_PUBLIC_URL` is the Pi address that phones use (the `SUPABASE_URL` of
  `archoai_app/.env`). It is written into the photo and model links of artifacts copied to the Pi.
  If it is left out, the replicator takes the address that the Pi's existing artifacts already use;
  a Pi without such artifacts (an empty one) needs it, otherwise artifacts with photos or models
  cannot be copied to it and every run ends with exit code 1.
  `server/change_address.sh` keeps it in step when the Pi's address changes.
* The Pi side uses `ARCHOAI_SECRET_KEY` of `supabase/.env`, as `backup.py` does.
* `archoai-replicate.timer` runs the replicator 2 minutes after boot and then every 2 minutes. The
  service has `ConditionPathExists=server/replica.env`, so it stays inert until the file exists. If
  the Pi has no internet connection the run fails (exit code 2, visible in `systemctl status`) and
  the next run tries again. If a server refuses artifacts for good (HTTP 4xx: a missing migration, a
  policy, a constraint), the run still copies everything else and ends with exit code 1
  ("replication incomplete" in `journalctl -u archoai-replicate`); the timer keeps running and every
  run tries those artifacts again until the cause is fixed.
* The replicator needs only the Pi's `python3` (standard library); nothing to install.
  The state (watermarks, and the readings copied into each server in the last scan window) is kept
  by the service in `/var/lib/archoai/replica_state.json` (systemd `StateDirectory`; it is written
  only when it changed). A manual run uses the same state and the same lock (the lock file sits
  next to it) whenever `/var/lib/archoai` exists and is writable for you, so it cannot overlap
  with the timer; otherwise it falls back to `server/.replica_state.json`. The recommended manual
  run is `sudo systemctl start archoai-replicate.service`. For `--full` or `--dry-run` use the
  shared state: `sudo -u <service user> python3 server/replicate.py --full` (the user of
  `archoai-replicate.service`, normally the one that ran `setup.sh`), or add
  `STATE_DIRECTORY=/var/lib/archoai` if you run it as that user from another shell.
  `REPLICA_STATE_FILE` sets any other file. If the state is lost, the next run rescans everything
  and copies only what is missing, but readings that were deleted on their origin can come back.
  **`--full` has the same effect**: it rescans all readings, and a reading that was deleted on its
  origin before the guard horizon (the watermark minus 1 hour) is copied back from the other server.
  The run prints a warning when `--full` is used.

### What is replicated

* **Sensor readings** (`sensor_data`), both ways. A reading missing on the other server is inserted
  without `id` (the target numbers it) and with its original `created_at`. Two readings are the same
  when time (to the microsecond, UTC), temperature, humidity and air quality are equal. A reading
  that the replicator copied into a server is never copied back out of it (it remembers the copied
  readings for as long as a rescan can reach them: those not older than the watermark minus 1 hour),
  so a reading deleted where it was written is not brought back, however long the pause was. The readings of the app's end-to-end test (humidity
  33.25 and air quality 3999) are skipped.
* **Artifacts**, both ways, matched by `id`. A missing artifact is copied with its photo and 3D
  model (same bucket and path; links are rewritten to the target server's address). If both servers
  have the artifact and the content differs, the version with the newer `updated_at` overwrites the
  other (the Pi wins a tie). Identical content is never rewritten: the database bumps `updated_at`
  on every update, so comparing timestamps alone would make the servers rewrite each other forever.
  `local_model_path` (a path on one device) and `model_file_id` (a row of one server) are not
  compared and not copied. The turntable's angle photos (`photo_urls`) are copied like the main
  photo, and their links are rewritten too. The columns that only the turntable scanner fills
  (`photo_urls`, `length_mm`, `width_mm`, `height_mm`) are never emptied by an update: when the newer
  version has them empty and the other one has them filled (a server that got their migration later),
  the filled values are kept and copied to the other server. The same holds for `model_url`.
* **Scans saved on both servers.** `turntable_scan.py` saves every scan on the Pi and on the cloud
  under one id, each row with its own links and its own copy of the 3D model (named
  `artifact_model_<time>_<sha>.glb` on each server; above 50 MB the cloud gets a smaller copy).
  All scanner models of one artifact count as the same model: each server keeps its own copy (the
  Pi the full-quality original, the cloud its smaller copy), and no model is stored twice. A row
  saved without the model (status `pending`, for example when the smaller copy could not be made)
  does not take the model away from the other server; the model is copied to it instead (over 50 MB
  the cloud then links the Pi's file, as for any model that does not fit). A model attached later in
  the app (`<artifact id>.glb`) is a real change and travels like any other edit.
* **A photo replaced at the same path.** The app stores a replaced photo under the same name and
  adds `?v=<time>` to its link. The rows then look equal, so the replicator compares these tokens:
  the later one wins and its photo is copied (only a file known to be newer replaces the other one).
  Known limit: a 3D model regenerated at the same `<artifact id>.glb` changes no column. It reaches
  the other server only if the replicator sees it together with a new photo token; if the token was
  copied first, the other server keeps the old model until another column of the artifact changes.
  The server the app saved to always has the new model.
* **A column on one server only** (a migration applied to one server only, for example the size
  columns of `20261203000001_artifact_dimensions.sql`) is not compared and not written to the other
  server; everything else is replicated. Every run logs the column names ("... only on local: not
  compared and not copied to remote"). Apply the missing migration to that server to replicate the
  column too.
* **Models and quota.** The replicator first asks the target's `pick_model_bucket(size)` whether the
  target has room (the secret key bypasses the storage policies, so this is the only check of the
  cap). The model goes to the batch the function names, else to the same bucket. The cloud allows
  only 1 GB in total (the Pi 20 GB): if the target has no room, the model is **skipped**, the
  artifact row is still copied and keeps pointing at the source server's file, and the run
  succeeds. Every later run tries again (nothing is written until the file fits) and then rewrites
  the link. Without the function (HTTP 404, `PGRST202`) there is no cap check; any other failure of
  the function (permission, 5xx) skips the artifact until the next run. Copied models are
  recorded in the target's `model_files`. Photos are copied without a quota check.
* **Changed files.** When an artifact row is written, its photo and model are compared with the
  other server's copy (size, and etag only when both are md5 values; other etags say nothing). A
  different file replaces the target's only when the source row won, the row update went through,
  and both servers report `Last-Modified` with the source's file being newer. If a timestamp is
  missing or the target's file is newer, the target's file is kept and the run logs it: the
  replicator never destroys the newer file. A file replaced without any change of the row is not noticed.
* **Failures.** A server hiccup (5xx, 408, 429) or one network failure while copying files skips that
  artifact for this run (retried in 2 minutes); three network failures in a row end the run.
  Uploads are sent in blocks, so the 120 s timeout applies per block, not to a whole 50 MB file.
  An artifact changed on the target between reading and writing is left for the next run. If more
  than 5 artifacts in one run were skipped because of network failures, the run ends with exit
  code 2 (visible in `systemctl status`). An artifact that a server refuses (another 4xx) is logged
  and skipped; the run copies everything else and ends with exit code 1. A 409 (duplicate key: the
  scanner saved the same artifact on that server meanwhile) is not a refusal: the next run compares
  the two rows.
* **Configuration errors.** A 404 without a table error (a wrong `REPLICA_URL`, path `PGRST125`,
  or something that is not PostgREST) and a server with neither table end the run with exit code 2
  and "check REPLICA_URL". A single missing table only skips that part.
* **Readings a server refuses for good** (the reading itself is wrong: a CHECK violation `23514`, a
  missing value `23502`, a data error `22xxx`) are logged once, remembered (at most 1000 per server,
  within the scan window) and skipped from then on, so they do not hold the watermark back. Any other
  failure of a reading insert is about the server, not the reading (5xx, 408, 429, a project switched
  to read-only `25006`, a duplicate key `23505` after an id sequence was set back, a policy): that
  direction stops for the run with one log line, the watermark stays, and the next run tries again,
  so those readings arrive once the server takes them.
  Only links to the buckets `artifact-images`, `3d1` and `models-NN` with a normal path are followed;
  other links are copied as plain text and never requested.

### What is not replicated

* **Deletions.** Nothing is ever deleted on either server; an artifact deleted on one server
  comes back from the other one. Delete it on both.
* App accounts (`auth.users`): each server has its own; users sign in once on each.
* Files that no artifact points to, the tables `app_limits` and `model_buckets` (each server keeps
  its own limits), and the schema (migrations are applied to each server separately).
* Readings written with an old `created_at` after the watermark has passed it (a backfill). Run
  `python3 server/replicate.py --full` once after such a backfill.

Both servers need the tables, functions and buckets of `supabase/migrations` (the replicator uses
`artifacts`, `sensor_data`, `model_files`, `pick_model_bucket` and the buckets of `supabase/config.toml`).
The migration `20261126000001_pi_local_server.sql` is for the Pi only and must not be applied to the cloud project.

## Dashboard window on the Pi

A separate window on the Pi that shows what the mobile app shows, live: the latest scan (its 3D model
appears by itself when it is ready), a grid of all artifacts (click one for its 3D model and photos), and
the sensor cards with sparklines (SPIKE: air and soil, BOX), in Russian or English (RU/EN button).

```bash
bash server/dashboard/run.sh               # starts the server if needed, opens a Chromium app window
bash server/dashboard/run.sh --fullscreen  # the same, full screen (--kiosk)
```

* **What runs:** `server/dashboard/dashboard.py`, standard library only (the Pi's system `python3`), plus the
  page in `server/dashboard/static/` (plain JS, the same `<model-viewer>` file the app ships, nothing from the
  internet). `run.sh` needs `python3` and `chromium` (or `chromium-browser`) and stops the server again when the
  window closes. Port 8780 (`ARCHOAI_DASHBOARD_PORT` for `run.sh`, `--port` for `dashboard.py`).
* **Autostart:** copy `server/dashboard/archoai-dashboard.desktop` to `~/.config/autostart/` (or to the
  desktop as a launcher). The paths inside are for `/home/parallax/ArchoAI`: edit `Exec=` and `Icon=` if the
  repository is elsewhere.
* **Optional systemd unit** (only the web server, without the window; it does not start the stack, it waits
  for `archoai-supabase.service`). `setup.sh` does not install it. Install it by hand with the same
  substitution `setup.sh` uses:

```bash
REPO=$(pwd); RUN_USER=$(id -un)    # run from the repository folder, as the user that set the server up
sed -e "s|@REPO@|$REPO|g" -e "s|@USER@|$RUN_USER|g" server/systemd/archoai-dashboard.service \
  | sudo tee /etc/systemd/system/archoai-dashboard.service >/dev/null
sudo systemctl daemon-reload && sudo systemctl enable --now archoai-dashboard.service
```

* **Safety:** the server listens on `127.0.0.1` only, answers only to the host names `127.0.0.1:PORT` and
  `localhost:PORT`, sets no CORS headers, and accepts GET and HEAD only. Artifacts are not readable with the
  publishable key (no anon policy), so it reads them with `ARCHOAI_SECRET_KEY` from `supabase/.env`; that key stays
  inside the server process (never in a page, URL or log), and the server refuses to start when
  `ARCHOAI_DASHBOARD_SUPABASE_URL` (default `http://127.0.0.1:54331`) is not a loopback address. Photos and models
  are streamed from the stack's public storage through `/media/<bucket>/<path>` (known buckets only), because the
  links stored with an artifact hold the Wi-Fi address of scan time. Run it as the user that set the server up
  (the one that can read `supabase/.env`); without the secret key the sensors still work and the artifacts area
  says what to do.

## Tests

```bash
bash server/check_all.sh            # the whole system, about 10 minutes
QUICK=1 bash server/check_all.sh    # without the app end-to-end run, the web build and the ESP32 build
```

A test suite in which every test was skipped (no Docker access or AI packages) shows SKIP with the
reason, a suite that finds no test at all FAIL, and PASS says how many tests were skipped. `check_all.sh`
sets `ARCHOAI_REQUIRE_SERVER=1`: an unreachable server or missing keys is a FAIL there, not a SKIP
(`ARCHOAI_REQUIRE_SERVER=0 bash server/check_all.sh` on a machine without the Pi's server).

| Test | What it proves |
| --- | --- |
| `server/tests/test_server_api.py` | The API contracts of all clients against the live server: ESP32 readings (ranges, rate limit), scanner uploads and `store_model`, app sign-up / sign-in / updates / model upload / RPCs, realtime delivery; only port 54321 is reachable from the network; demo keys get no more than anonymous access |
| `server/tests/test_scan_pipeline.py` | `withbutton.py` and `withbutton_manual.py` scan end to end (DeepCrack, storage, database real; camera, Tripo and Gemini faked by `scan_harness.py`) |
| `server/tests/run_app_e2e.sh` | The real Flutter app (Linux build of the same code) registers, shows a reading live on the dashboard and lists the collection from the Pi |
| `server/tests/test_dashboard.py` | The dashboard window's server against a fake Supabase (`test_dashboard_fakes.py`): route whitelist and 405, Host check (DNS rebinding), no CORS, a non-loopback Supabase address refused, the secret key never in a response, header, URL or log, the fixed `select=` list, links rewritten to `/media`, `/media` streaming with Range and its bucket and path whitelist, model state (ready / making / none) and NEW, ETag 304, a missing table or column tolerated, sensor online rules, no secret key: sensors still work |
| `server/tests/test_crack_api.py` | The crack detection API used by the web UI |
| `server/tests/test_replicate.py` | The replicator against in-memory fakes of both servers: inert without config, readings and artifacts both ways, no duplicates, a second run writes nothing, deleted readings stay deleted, newer version wins, models refused by a full target are skipped and finished later, changed files, timeouts, races, traversal, `--dry-run` writes nothing |
| `server/tests/test_replicate_drift.py` | A column on one server only (a migration applied to one of them): everything else is still copied both ways, the column is never emptied and its name is logged; artifacts a server refuses end the run with exit code 1, passing failures do not |
| `server/tests/test_replicate_photo_urls.py` | The angle photos (`photo_urls`) are copied and linked to the target's storage, also for scans saved on both servers and for copies finished by a later run |
| `server/tests/test_replicate_dual_save.py` | A scan saved on both servers by `turntable_scan.py` is one model: each server keeps its own copy (the cloud's smaller one above 50 MB, the Pi's original), none is stored twice, and a row saved without the model never takes it from the other server; a model attached later in the app still reaches the other server |
| `server/tests/test_replicate_sensor_errors.py` | Only a reading the server refuses for good (a CHECK, NOT NULL or data error) is skipped from then on; a read-only database, a duplicate id or a 5xx leaves the readings for the next run, with one request and one log line, not one per reading |
| `server/tests/test_backup.py` | A backup holds every row and file, and its SQL rebuilds every row (checked in a rolled-back transaction, which leaves the live id sequence alone) |
| `server/tests/test_backup_offline.py` | Without a server: every table of the migrations is backed up (except the limits they fill themselves); `create` keeps the newest backups (`--keep`), deletes only complete `<date-time>` backups and nothing when it fails, and a failed backup removes its folder |
| `server/tests/test_change_address.py` | `change_address.sh` on a copy of the files: every address of this Pi follows the new one (app `.env`, `replica.env`, firmware), a cloud address never; a failed check says why and changes nothing |
| `server/tests/test_check_all_steps.py` | `check_all.sh` shows SKIP, not PASS, for a suite whose tests were all skipped, and FAIL for one that finds no test (`server/tests/run_suite.py`) |
| `server/tests/test_live_test_cleanup.py` | Without a server: the live tests delete only what they created (a test scan saved without Gemini is found by the id that `scan_harness.py` reports, never by its name), and the restore check never sets the live `sensor_data` ids back |
| `server/tests/test_check_all_services.py` | The "server services" step of `check_all.sh` fails for an unhealthy container, no container at all and a failing `docker`; under `ARCHOAI_REQUIRE_SERVER=1` (set by `check_all.sh`) a live suite with an unreachable server is a FAIL, not a SKIP |
| `server/tests/test_android_manifest.py` | The Android `AndroidManifest.xml` declares INTERNET, CAMERA and the location permissions for what the app code uses (like the iOS test) |
| `server/tests/test_check_all_camera.py` | The camera step of `check_all.sh` reads `CAMERA_INDEX` like the scanner (a number or a device path, default 1) |
| `server/tests/test_check_all_oak.py` | The camera step with an OAK-D Lite unpacks `averaged_depth()` (depth, stale): a stale depth frame is a FAIL, not a crash |
| `server/tests/test_esp32_build.py` | `esp32.sh` and the ESP32 step of `check_all.sh` build with the Wi-Fi settings of `secrets.h`, never with an old copy, and leave no copy in the logs folder |
| `server/tests/test_box_fans_build.py` | The Box fans step of `check_all.sh` compiles `box_fans/box_fans.ino` with `arduino-cli` (the ESP32 core and the libraries ArduinoJson and DHT sensor library must be installed), with a placeholder `secrets.h` when there is none, and leaves no `secrets.h` in the logs folder |
| `server/tests/test_check_all_clock.py` | The clock step of `check_all.sh`: FAIL with the fix when the Pi is not synchronised with network time, SKIP without `timedatectl` |
| `server/tests/test_firmware_credentials.py` | No real Wi-Fi name, password or Firebase auth value in the committed firmware; `secrets.h` is git-ignored and not tracked |
| `server/tests/test_ios_info_plist.py` | The iOS `Info.plist` has a usage description for every camera, photo library, microphone and location use in the app code |
| `supabase/tests/test_migrations.py` | The migration files applied to a throwaway PostgreSQL (needs its server programs and a normal user): a new Pi and a new cloud database, files that run again, grants, no reused version number. CI runs it; `check_all.sh` shows it as "migrations on a throwaway PostgreSQL" |
| `server/esp32.sh build` | The ESP32 firmware compiles (PlatformIO, ESP32 DevKit) |
| `supabase/tests/smoke.sh`, `migration_drift.py` | Database policies (66 checks, including box_data, artifact_locations and the artifact constraints), and that the migrations describe the database exactly (about 370 facts) |

Every test removes what it creates, on the Pi. The live data is never changed. The replicator
does not copy artifacts named `Selftest ...` (the name the live tests give them), so a test artifact
never reaches the cloud; one saved without Gemini is named like a real scan and could be copied
while the test runs, so check the cloud for it after a live run (deletions are not replicated).

## Troubleshooting

| Symptom | Check |
| --- | --- |
| App: "Could not initialize" / no data | Phone on the same Wi-Fi? `curl http://<pi>:54321/auth/v1/health -H "apikey: <SUPABASE_KEY>"` from another computer |
| ESP32 shows `HTTP -1` | Board on the Pi's Wi-Fi? Address in `monitoring.cpp` current? |
| `supabase status` permission denied | Log out and in again once (the user was added to the `docker` group) |
| Readings or new artifacts carry a wrong date; the app's last 24 hours are empty | `timedatectl` (`System clock synchronized`). The Pi has no clock battery: offline (a classroom without internet) it starts with the date of its last shutdown. Online: `sudo timedatectl set-ntp true`. Offline: set it by hand before the demo, `sudo date -s '2026-12-05 10:00:00'`. `check_all.sh` reports it (step "clock") |
| Everything down after a reboot | `systemctl status archoai-supabase` and `journalctl -u archoai-supabase` |
