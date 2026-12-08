# How long one full analysis takes, and when to press the button

**Short answer.** One full analysis (6 photos, size, cracks, passport, 3D model, saved on the Pi and in the
cloud) took **191 s (3 min 11 s)** and **218 s (3 min 38 s)** in our last two recorded scans. It is already
close to 3 minutes. The 4 minutes (240 s) is the scanner's time limit. If your scans take about 4 minutes,
the internet or Tripo was slower that day: the plan below still works.

**But 3 minutes does not solve the problem.** If you press the button on slide 15 (about 2:26), even a
3-minute scan ends at 5:26, after the judges stop you at 5:00. Only an analysis of about 2 minutes would fit,
and the 3D model alone takes over 2 minutes in the cloud. So **move the button press, not the slides**:
press it at the end of the opening scene (about 0:22). See [run-sheet.md](run-sheet.md).

All numbers below come from [docs/evidence/2026-12-03-oak-turntable](../docs/evidence/2026-12-03-oak-turntable/README.md)
(logs in its `logs/` folder) and from the code in `scripts/scripts/turntable_scan.py`.

## 1. What happens in one scan (scan 4, the final code, 191 s)

| From | To | Step | Runs at the same time |
| --- | --- | --- | --- |
| 0 s | 23 s | Focus and exposure, then 6 photos, the table turns 60° after each | |
| 23 s | 44 s | Background removed in all 6 views, size measured with the depth camera | |
| 44 s | 178 s | **Tripo builds the 3D model in the cloud** (upload, about 2 minutes of generation, download of a 17.6 MB model) | Crack AI (DeepCrack) on the Pi, the Gemini passport, the photo uploads |
| 178 s | 191 s | Saving: the model and the artifact go to the Pi and to the cloud | |

The 3D model is **134 s of the 191 s**, and it depends on the internet and on how busy Tripo is.
Our own steps (photos, cut-out, measuring, saving) take about 57 s.

| Scan | Settings | Total |
| --- | --- | --- |
| 1 | detailed texture, 1.4 M faces (49 MB) | 366 s |
| 2 | + parallel uploads, 500 k face limit (23 MB) | 271 s |
| 3 | + standard texture, own autofocus (17 MB) | **218 s** |
| 4 | final code (17.6 MB) | **191 s** |

Plan with **about 3.5 minutes** and a worst case of 4.5 minutes. Two scans are not many: time your rehearsal scans.

## 2. What the judges can see while it runs

The scanner screen (the camera window on the Pi's monitor) shows a live picture and one status line:

| Time after the press | Status line on the scanner screen |
| --- | --- |
| 0–3 s | `Focus and exposure...` |
| 3–23 s | `Photo 1/6 (0°)` … `Photo 6/6 (315°)` (the turntable turns; code before 8 December: `(300°)`) |
| 23–44 s | `Removing background, measuring...` |
| ~44 s | `Crack detection (DeepCrack), 3D model in progress...`, then `Artifact analysis (Gemini), 3D model in progress...` |
| ~50–178 s | `3D model (Tripo): N%` (the number grows) |
| ~191 s | `Ready: ENTER, R or the button scans, Q quits` (the scan has ended) |

"Ready" alone does not say whether the scan was saved: a failed scan also ends with "Ready", only earlier.
With the scanner code of 7 December a coloured line under "Ready" says how the last scan ended:

- green: `Last scan saved on all servers (191 s)`, or `on Raspberry Pi` while the cloud cannot be reached;
- green, while the 3D model is still being made (scanner code of 8 December, second update):
  `Last scan in the app (all servers, N s); 3D model in progress` (the find is already in the app);
- amber: `Last scan saved WITHOUT its 3D model …` or `Last scan saved; no 3D model on …`;
- red: `Last scan NOT saved on a server …` or `Last scan FAILED: see the terminal`;
- grey, while a slow scan finishes in the background: `Last scan: the find is added when its 3D model is ready`
  or `Last scan: still being saved (see the terminal)`.

The end of the terminal output says whether the scan is saved, but not whether it has its 3D model (the amber
line tells that, or `3D model: no` in the terminal). A saved scan ends with `SUCCESS! Scan saved on all servers …`,
or, while the cloud cannot be reached, with `Scan saved on Raspberry Pi only …` (older code: `Scan not saved everywhere
(see above)`, also saved). A failed scan ends with `Scan error: …` or `Scan not saved on any server`; a scan that
fails after the time limit shows only `ERROR` lines in the terminal, and the red line on the screen.

**The 3D model on the scanner screen** (scanner code of 8 December): at "Ready", if the 3D model is there,
the camera picture gives way to the find's 3D model turning around its axis, with `3D model of the last scan, N mm tall`
on top. Point at it when you show the result. Any key on the scanner's keyboard, or closing the window, brings the
camera back (ENTER there only closes the model; the button and the terminal start the next scan, which also brings
the camera back). A model that comes after the time limit appears on the screen when it arrives.
`SCAN_MODEL_PREVIEW=0` in `archoai_app/.env` turns it off.

**In the app (scanner code of 8 December, second update, and app 1.1.6):** the new find appears at the top of
the **Artifacts** list **by itself** (no refresh needed) right after the Gemini passport, while the 3D model is
still being made: photos, passport, size and crack map, with the 3D button reading **3D MODEL IN PROGRESS**.
The scanner terminal prints `[N s] Raspberry Pi: the find is in the app now; its 3D model follows.` with the
seconds since the press. We have not timed it in a real scan yet (the passport came between 44 s and 178 s in
scan 4): time it in a rehearsal. When Tripo delivers, the 3D model is added to the same card by itself, and an
open 3D view switches to it. The Pi needs nothing for this (the scanner uses the Pi's own key); the cloud copy
does it only once the migration `20261208000001` is applied there, until then the cloud gets the find together
with its 3D model. Use app 1.1.6 with this scanner code: an older app shows the early find with a **3D MODEL**
button that cannot download the model yet.

With older scanner code the find appears only at the moment the scan is saved, together with its 3D model
(earlier only when Tripo fails: then it appears without a 3D model, see the run sheet).

**If Tripo is slow:** after `SCAN_TIME_LIMIT` (default 240 s, counted from the press) the scanner screen switches
to "Ready" although the 3D model is still coming. With the code of 8 December (second update) the find is already
in the app and its 3D model is added when it arrives; with older code the find appears when the model arrives.
For the pitch, add `SCAN_TIME_LIMIT=330` to `archoai_app/.env` on the Pi and restart the scanner (it reads the
value only at start): the screen then keeps showing `3D model (Tripo): N%` until the end, which is clearer for
the judges.

## 3. Three plans compared

Pitch length 5:00 (the judges stop you then). Scan time: 191 s (fast), 218 s (normal), 270 s (slow Tripo).

| Plan | Press at | Ready at (fast / normal / slow) | Verdict |
| --- | --- | --- | --- |
| **A. Press at the end of the scene** | 0:22 | 3:33 / 4:00 / 4:52 | **Use this.** Show it at 4:25: ready in the fast and normal case. If Tripo is slow, show it in the questions right after 5:00. |
| B. Move slide 15 to right after slide 9, press there | ~2:10 | 5:21 / 5:48 / 6:40 | Too late, and it breaks the story (the solution before the problem). |
| C. Press on slide 15, as planned now | ~2:26 | 5:37 / 6:04 / 6:56 | Too late for the pitch. Only works as "we show you the result in the questions". |

With plan A you still do everything on slide 15: Sauran puts the TidalSpike into the soil, you show its
numbers and the box, and you point at the scanner screen: "the find from our scene is being scanned right now".
The judges see the robot working on slide 15, and the result at the end.

## 4. Can we make it faster?

| Idea | Saves | Risk | Do it before the event? |
| --- | --- | --- | --- |
| Good internet (your own phone hotspot, close to the box) | the most: Tripo upload and download | none | **Yes** |
| Enough Tripo credits, and a test scan 30 minutes before | prevents a failed scan | none | **Yes** |
| `SCAN_SETTLE_SECONDS=0.5` (pause after each turn, default 0.8) | about 2 s | blurry photos if the table shakes | No |
| `TRIPO_FACE_LIMIT=200000` (smaller model) | a few seconds of download and saving | a less detailed model | Only if the venue internet is slow |
| Cut out the 6 views while the table is still turning (code change) | up to about 20 s | new code, no time to test it on the robot | No, after the competition |

The cloud 3D step (about 2 minutes) cannot be made much shorter by us. Starting the scan earlier is the fix.

## 5. Network at the venue (needed for the live demo)

The scan needs the internet (Tripo and Gemini). The ESP32 boards (TidalSpike, box) and the app need to reach
the Pi at the address they were built with:

- Bring your own Wi-Fi: a travel router or a phone hotspot with the **same name and password** as the one in
  the ESP32 firmware (`secrets.h`), so the TidalSpike and the box connect by themselves. It must have internet.
- The Pi must get the **same address** as in the app's `.env` (the scanner prints it at start:
  `Server: Raspberry Pi (http://…)`). Set a fixed address for the Pi in the router, or a static IP on the Pi.
- The app uses the Supabase **cloud** copy (project `wvhdhfddtusppjmsgmvn`) when it cannot reach the Pi. A free
  project pauses after a week without use: check it in the Supabase dashboard with the account that owns it, and
  resume it if it is paused. Then the app works even if the phone cannot reach the Pi. Note: in the 3 December scan the cloud copy had no size columns yet (migration
  `20261203000001` was missing there), so the size shows only from the Pi until that migration is applied.

## 6. Rehearsal checklist

1. Two full rehearsals with a stopwatch: press at 0:22, note when the find appears in the app.
2. One rehearsal where the scan is late on purpose (unplug the hotspot for 30 s during the 3D step) to practise
   the line "The 3D model is almost ready; we will show it to you in a minute."
3. On the day: one test scan 30 minutes before. Keep it in the app as the backup result.
