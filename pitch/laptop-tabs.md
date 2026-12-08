# Laptop tabs for the judges' questions

During the judges' questions nobody searches. Say the short answer first, then switch to the tab and point at the marked lines. **A = Alikhan, S = Sauran.** Tabs 1–8 answer the questions judges ask most and have keyboard shortcuts; the last tab is always the full list of judge questions. If the venue has no internet, every GitHub tab also has an offline copy (see the end of this page).

## Set up the laptop

1. **Put the new pitch files on GitHub first.** Tabs 2, 11 and 14 show the reviewed text only after that.
2. Use Chrome or Edge with a separate profile called *Pitch*, and **sign in to GitHub** in it: the test logs (tab 10) need it.
3. Open the tabs: either Ctrl+click every link in the table below, in order, or import the bookmarks file from the tab kit (Bookmarks → Import bookmarks and settings → *Bookmarks HTML file*), right-click the folder *ArchoAI pitch tabs* and choose **Open all in new window**. Tab 1 must be the first tab in the window: close any other tab.
4. Add tab 9, the 3D model: drag `offline/09-real-3d-model.html` from the tab kit onto the tab strip, between *Box fan rule* (8) and *Tests* (10). Or open it and drag its tab there. Wait until the vessel appears.
5. Click every tab once so it loads. Set the zoom to 125–150 % (Ctrl and +) so the judges can read it. Check that tabs 4 and 11 jump to the right heading. After that, do not reload the tabs.
6. Practise the keys: **Ctrl+1 … Ctrl+8** go to tabs 1–8, **Ctrl+9 goes to the last tab** (on a Mac: Cmd). Tabs 9–13 you click.
7. Copy the tab kit's `offline` folder to the desktop. Test it once with Wi-Fi off: open `index.html`, two pages and the 3D model.
8. Laptop: notifications off (Do not disturb), sleep off, charger in, other apps closed.
9. Also ready: the phone app showing a real scan and live sensor data, the backup scan video and the build photos in a local folder.

## The tabs

Ctrl+1 … Ctrl+8 jump to tabs 1–8 and Ctrl+9 to the last tab (Cmd on a Mac). Tab 9 is a file from the tab kit. Tabs 10–13: click them.

| Tab | The judge asks | Open | Show | Who |
| --- | --- | --- | --- | --- |
| **1** (Ctrl+1) | “How does one scan work?”<br>“Show us your code.” | [How a scan works (code)](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/turntable_scan.py#L137-L162) | Lines 137–162: photo, turn 60°, six times. Then say the rest: cut-out and size from the depth camera, crack map, Gemini passport, Tripo 3D model from 4 of the 6 photos, saved on the Pi and in the cloud. | A |
| **2** (Ctrl+2) | “Which AI tools did you use?”<br>“GitHub shows commits by Claude. What did the AI write?”<br>“What is new? What does it cost?”<br>“Which parts did you buy, and which did you make?” | [AI use, cost, own work](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/proof-links.md#7-ai-tools-what-is-new-cost-rules) | One short answer per question. Commits: about half are by Claude, an AI assistant; then explain one part yourselves (the six-photo turn or the fan rule). Cost: about 660–720 dollars, our estimate.<br>*Before:* Shows the reviewed text only after the new pitch files are on GitHub (step 1). | A (S: cost and parts) |
| **3** (Ctrl+3) | “Does a scan really take about 3 minutes?” | [Scan time: the real log](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/docs/evidence/2026-12-03-oak-turntable/logs/scan4_pot_191s.log#L35-L46) | Line 46: saved on all servers in 191 s. The scan before took 218 s. About 2 minutes of it is Tripo in the cloud, so it depends on the internet. Line 44: that day the cloud copy had no size columns yet. | A |
| **4** (Ctrl+4) | “How accurate is the 3D model?”<br>“How do you measure the size?” | [3D accuracy: shape 97 %](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-03-oak-turntable/README.md#accuracy-in-percent--точность-в-процентах) | The table: shape 97 % (median error 2.6 mm on a 99 mm vessel); size 83–92 % against a ruler, the model came out 17.5 % too tall. One vessel only: say so.<br>*Before:* Click it once: the link has Russian letters and must jump to the table. | A |
| **5** (Ctrl+5) | “How good is your crack AI?”<br>“Is the test fair? Does it work on pottery?” | [Crack AI: F1 0.853](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-metrics/README.md#results) | F1 0.853 on 237 labelled photos of concrete cracks; 0.55 on the harder asphalt set. Not tested on pottery yet. Fair? The weights are public and we do not know their training photos, so some test photos may have been seen in training. | A |
| **6** (Ctrl+6) | “Did you train the crack AI yourselves?” | [Crack AI: who trained it](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-training/README.md#in-short) | 'In short': our weights file is the same as a public file. We did not train it; we tested it. Next step: train it on photos of real finds. | A |
| **7** (Ctrl+7) | “Which sensors are in the TidalSpike?”<br>“How accurate are they? Did you calibrate them?” | [TidalSpike sensors](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/monitoring.cpp#L39-L72) | Lines 39–51: air temperature and humidity (DHT11), air quality (MQ-135), soil moisture, soil temperature (DS18B20), the screen. Lines 53–72: calibration values. Honest: cheap sensors, good for trends, not checked against a lab instrument; MQ-135 gives an estimate, not real CO2.<br>*Before:* Lines 31–34 show the Pi address and a public key. If asked: it is the public key, and it can only add readings. | S |
| **8** (Ctrl+8) | “How does the box decide when to run the fans?”<br>“What if the sensor fails?”<br>“Can you switch the fans from the app?” | [Box fan rule](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/box_fans/box_fans.ino#L70-L86) | Fans at 60 % from 25 °C or 60 % humidity, 100 % from 28 °C or 70 %; they switch down a little later so they do not flap. The app has no fan switch any more (app 1.1.5): the box decides by itself. Sensor lost, in auto mode: fans at 100 % (line 144). Peltier, mist and oxygen are planned, not built. | S |
| **9** | “Show me the 3D model of a real scan.” | Real 3D model (offline page): `offline/09-real-3d-model.html` in the tab kit | The real scanned vessel; drag to turn it. Tripo made it from 4 of our 6 photos; it is scaled to the height our depth camera measured. The green at the bottom is the turntable's colour that Tripo painted on; the real pot is brown.<br>*Before:* Not a web page: a file in the offline folder. Drag it onto the tab strip between tab 8 and tab 10. | A |
| **10** | “Do you test your code?” | [Tests: 7 of 7 green](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044) | Green check on main: 7 of 7 jobs, 1172 tests passed. They test our logic with a fake camera and a fake cloud; the AI quality is shown in tabs 4–6.<br>*Before:* Sign in to GitHub on the laptop (the job logs need it). The website still shows 1158 from an older run: do not point at it. | A |
| **11** | “Where are your facts from?” | [Facts and their sources](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#9-ten-safe-talking-points) | Ten facts, each with its source link. Urysay-2 from our region is in section 5.1; claims we stopped using are in section 10.<br>*Before:* Shows the corrected Urysay-2 text only after step 1. | A or S |
| **12** | “Where is the data stored?”<br>“What if the Pi breaks?” | [Where the data lives](https://github.com/murzakhmetov/ArchoAI/blob/main/server/README.md#how-it-is-wired) | The diagram: the app, the ESP32 boards and the scanner all use the database on the Pi; a Supabase cloud project can keep a second copy. Live data: show the phone app. 'What if the Pi breaks?': Ctrl+9, section 4. | A |
| **13** | “Show me the database.” | [Supabase cloud tables (optional)](https://supabase.com/dashboard/project/wvhdhfddtusppjmsgmvn/editor) | Table artifacts: one row per scan. Open only the Table Editor.<br>*Before:* Only if you can sign in to the Supabase account that owns this project and it is not paused. Never open Settings or API keys on the projector. Otherwise close this tab and show the phone app. | A |
| **14** (Ctrl+9) | “Any other question.” | [All judge questions](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/proof-links.md) | Find the topic in the contents: every likely question with a short answer, the proof link and what not to say.<br>*Before:* Shows the reviewed version only after step 1. | A and S |

## If something goes wrong

- **No internet at the venue:** open `offline/index.html` from the tab kit. Every GitHub tab has a copy there, and the 3D model works offline too. Only the Supabase tab (13) needs the internet.
- **A page asks you to sign in or shows an error:** say the answer, then open the offline copy of the same tab.
- **A question that no tab answers:** Ctrl+9 and find the topic in the contents. If it is not there, say honestly that you have not measured it; section 8 of that page lists what GitHub cannot prove.
- **"Show me the database":** show the phone app with live readings and a saved scan. The Pi has no database web page (Supabase Studio is switched off there). Use tab 13 only if its conditions are met.

## The tab kit

The tab kit is the zip `ArchoAI-pitch-tabs.zip`. It is not on GitHub because the 3D page alone is 25 MB. It holds `START-HERE.html` (this page), `ArchoAI-pitch-tabs-bookmarks.html` (the 13 web tabs in order, to import) and the folder `offline`: `index.html`, a copy of every GitHub tab made on 7 December, and `09-real-3d-model.html`, the 3D model of the scanned vessel, which works without the internet.

## Never say

- “We trained the AI.” We tested a public crack model; we did not train it.
- “A scan always takes under 3 minutes.” Our measured scans took 191 s and 218 s; Tripo's part depends on the internet.
- “Millimetre-accurate.” Shape about 97 %, size 83–92 %, measured on one vessel.
- “Open source.” Say: the code is public on GitHub.
- “Fully secure.”
- “Cheaper than every scanner.” Our kit is about 660–720 dollars by our estimate.
- “The box copies the soil climate.” The Spike's readings do not set the box.
- “We wrote everything alone.” About half of the commits name the AI assistant Claude as author.
