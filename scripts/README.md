#  ArchoAI - AI-Powered Archaeological Conservation

ArchoAI is a comprehensive ecosystem designed for the digital preservation, analysis, and monitoring of ancient artifacts. It combines AI-driven damage detection, 3D reconstruction, and real-time environment monitoring into a single platform.

##  Project Overview

The project is divided into four main components:

1. ** Mobile Application (`archoai_app`)**: A Flutter-based mobile dashboard for archaeologists to visualize artifact data, monitor environmental conditions, and trigger AI analysis.
2. ** AI & Processing Scripts (`scripts/`)**: Python-based backend tools for:
   - **Damage Detection**: Identifying and measuring cracks on artifacts using DeepCrack models.
   - **3D Reconstruction**: Generating 3D models from images using the Tripo API.
   - **Database Integration**: Synchronizing analysis results with Supabase.
3. ** IoT Monitoring (`monitoring.cpp`)**: ESP32-based firmware for real-time tracking of temperature, humidity, and air quality (VOC/Gas) in storage areas.
4. ** Website (`docs/`)**: the project website (see the main README).

---

##  Tech Stack

- **Mobile**: Flutter, Dart, Supabase-Flutter SDK
- **Backend/AI**: Python, PyTorch, OpenCV, Tripo API
- **Database**: Supabase (PostgreSQL, Realtime, Storage)
- **Embedded**: C++ (Arduino/ESP32), DHT11, MQ-series Gas Sensors, OLED SSD1306
- **Web**: Vanilla JS, CSS (Modern Aurora Design)

---

##  Repository Structure

```tree
.
 archoai_app/          # Flutter mobile application
 docs/                 # Project website and evidence
 scripts/              # AI inference and utility scripts
    main.py           # Main processing script
    withbutton.py     # Tripo 3D generation integration
    util/             # AI model utilities and networks
 monitoring.cpp        # ESP32 IoT Monitoring Firmware
 README.md             # This file
```

---

##  Setup & Installation

### AI Scripts
1. Navigate to the `scripts` folder.
2. Create a virtual environment: `python -m venv venv`.
3. Install dependencies: `pip install -r requirements.txt`.
4. Ensure your `pretrained_net_G.pth` model is in the root of the scripts folder.

### Turntable scanner: no terminal, and scans kept on the Pi
`scripts/scripts/turntable_scan.py` also runs without a terminal (systemd, cron `@reboot`, `nohup`): the
start button (GPIO17) and the camera window, if there is one, start a scan. With neither of them it stops
at once with an error. A systemd unit (change the user and the paths; the user needs the `gpio`,
`dialout` and `video` groups, which the first Pi user has):

```ini
# /etc/systemd/system/archoai-scanner.service
[Unit]
Description=ArchoAI turntable scanner
Wants=network-online.target
After=network-online.target

[Service]
User=pi
WorkingDirectory=/home/pi/ArchoAI/scripts/scripts
Environment=PYTHONUNBUFFERED=1
ExecStart=/home/pi/ArchoAI/scripts/scripts/venv/bin/python turntable_scan.py
Restart=on-failure
RestartSec=30

[Install]
WantedBy=multi-user.target
```

`sudo systemctl enable --now archoai-scanner` starts it now and at every boot, `journalctl -u archoai-scanner -f`
shows its output, `sudo systemctl stop archoai-scanner` stops it.

A scan that no server took (network down, or the Pi stack and the cloud both unreachable) is not lost:
it stays in `scripts/scripts/scans/outbox/<scan id>/` (the artifact row, the photos and, once Tripo
delivers it, the 3D model). The scanner sends it at its next start (in a separate process, so the
scanner is ready at once); to send it now (also while the scanner runs), in `scripts/scripts`:

```bash
./venv/bin/python turntable_scan.py --send-outbox   # exit code 1: scans still wait for a server
```

Every attempt uses the scan's own artifact id and file paths, so a scan is never saved twice, and a
server that has the scan is enough (`server/replicate.py` copies it to the other one). Right after a
boot the servers may not answer yet: then the scans wait for the next start or for the command above.
Delete a folder in the outbox only if that scan is not wanted. A test scan of `server/check_all.sh`
that could not be saved also lands there (its `scan.json` says "Selftest scan"): delete that folder.

The webcam scanners (`withbutton.py`, `withbutton_manual.py`) pick the server again before every scan:
with `SUPABASE_FALLBACK_URL` set, a Pi stack that went down after the start is not used for the next scan.

### Mobile App
1. Ensure Flutter is installed.
2. Run `flutter pub get` inside `archoai_app`.
3. Run the app: `flutter run`.

### IoT Monitoring
1. Compile and flash `monitoring.cpp` using the Arduino IDE or PlatformIO.
2. Ensure you have the `Adafruit_SSD1306`, `DHT`, and `WiFi` libraries installed.
3. Copy `secrets.example.h` (repository root) to `secrets.h` next to the `monitoring.cpp` you compile and fill in `WIFI_SSID` and `WIFI_PASSWORD` (`secrets.h` is git-ignored). `SUPABASE_URL` and `SUPABASE_KEY` are in the source code.

---

##  Database Schema (Supabase)

To enable artifact processing, create the following table:

```sql
create table public.artifacts (
  id uuid not null default gen_random_uuid (),
  name text not null,
  image_path text not null default ''::text,
  model_url text null,
  created_at timestamp with time zone null default now(),
  status text null default 'pending'::text,
  type text null default 'Unknown'::text,
  material text null default 'Unknown'::text,
  era text null default 'Unknown'::text,
  purpose text null default 'Unknown'::text,
  condition text null default 'Stable'::text,
  crack_percentage double precision null default 0.0,
  constraint artifacts_pkey primary key (id)
);
```

---

##  License

This project is developed for archaeological research and conservation purposes. All rights reserved.
