# Slide fixes, slide by slide

**MUST** = wrong now, or a judge can catch it. **SHOULD** = makes the pitch clearly stronger. **NICE** = if
there is time. Slide numbers are the deck numbers. Why each fact is wrong, with sources:
[problem-research.md](problem-research.md). What the code really does: [qa-prep.md](qa-prep.md).

## The rules behind the fixes

1. **Say and show only what works today.** WRO judges score the robot, and they can ask you to show any claim.
   In the code on GitHub the box has a temperature and humidity sensor and fans that it switches by itself.
   There is no code for a Peltier element, a mist maker, oxygen, or for using the Spike's numbers in the box.
   If you have these working on the robot, show them and put the code on GitHub. If not, call them "next step".
2. **Every number needs a source you can name.** If a judge asks "where is this from?", the answer must be a
   page you opened, not "from the internet".
3. **English everywhere.** Slide 23 has German words; the app screenshots on slides 17 and 18 are in Russian.
4. **One name for each part.** The deck uses ArchoAI, HighTide, "chamber", "container" and SPIKE/TidalSpike.
   Use **ArchoAI** (the whole system), **the ArchoAI box**, **the scanner** and **the TidalSpike**.
5. **Your own photos, not stock photos.** Judges reward self-built work. Replace stock images with photos of your
   robot, your code and your tests.

## Slide by slide

| Slide | Level | What is wrong | Fix |
| --- | --- | --- | --- |
| 1 | NICE | "All 3D models … were created by hand by our team": the scanned 3D models are made by Tripo (a cloud AI). | "All drawings and 3D renders in this deck were made by our team." |
| 3 | OK | "30 minutes" has no source, but as a "what if" question it is fine. | Keep. Do not present 30 minutes as a measured fact. |
| 4 | SHOULD | "Archaeologists' personal mistakes" blames people (some judges may be archaeologists). | "Wrong climate · Rough handling in the field · Mistakes in the first cleaning and packing · Too little money for conservation". One "!" instead of three. |
| 5 | **MUST** | Terracotta: the cause is the lacquer under the paint drying out, not "the air destroyed the varnish"; the source is a travel agency. Copper Scroll: wrong. It is one scroll, of copper that corroded over 2,000 years (not salt), and it was cut into 23 strips in 1955–56 so it could be read. The photo is parchment, not the copper scroll. | Terracotta: "The lacquer under the paint dried out: reports say the paint began to curl 15 seconds after the dig and flaked off in 4 minutes." Source: National Geographic; TUM press release 2015. Remove the Copper Scroll box: the speech now names only the Terracotta Army. Optional: a **Mary Rose** box instead ("Raised in 1982. Its wet wood was sprayed with cold water, then with PEG wax, for about 30 years, so it would not shrink and crack." Source: Mary Rose Trust; a photo with its credit), but then add its sentence back to the speech (about 8 s). |
| 6 | **MUST** | "Orasai" is not a known site name; it is very likely **Urysay-2** in the West Kazakhstan region (not near the city of Oral). We found no source that the wood "started to rot as soon as it hit the air". Glass cannot "warp" at room temperature, and we found no source about Lebedevka glass. | "Urysay-2, West Kazakhstan region (5th century BC): the wooden box was so fragile that it was lifted out in one block of soil, MRI-scanned and conserved in a laboratory." and "Taksai-1 (found 2012): a wooden comb with a battle scene." Remove the glass sentence, or keep it only if you have the source. |
| 7 | SHOULD | "Plastics wraps": grammar. Do not show foil as a solution: a field guide lists foil as a material not to use. "Cool boxes" has no source. | "Plastic bags with silica gel · Damp cloths · Cool shade" and one line under the photos: "They help, but they don't measure anything." |
| 8 | **MUST** | We found no source for "70,000 artifacts", ">50 %" or "up to 6 hours", and not for the Parcak quote in these words. The PBS and Discover articles are about lost US archaeological data, not about these numbers. | Remove the three numbers, the quote and the logos. Use sourced facts: "Drawing one pottery sherd by hand: 10 minutes to 1 hour (TU Wien)" · "UK: 27 % of museums had no room for new archaeological archives (2013 survey)" · "ArchoAI: a full digital record in about 3 minutes (our scans: 191 s and 218 s)". |
| 9 | NICE | | Add one line: "Measure the soil. Protect the find. Record it in 3 minutes." |
| 10 | SHOULD | Goals 8 and 12 are a weak fit, and the old speech named other goals. | Keep **SDG 11, target 11.4** big. Add SDG 9 (innovation) small. Remove 8 and 12. The speech says only 11.4. |
| 11 | **MUST** | "Boot system" shows the Arduino "Sweep" servo example, written by other people. Judges know it. The robot has no servo. | Show a screenshot of **your** firmware: `turntable/turntable.ino`, `box_fans/box_fans.ino` or `monitoring.cpp`. Show your real parts (DHT11, DS18B20, soil sensor, MQ-135, OLED, ESP32). |
| 12 | SHOULD | The climate table has no source; "2–18 °C" for photo negatives is not a standard; the table is cut off. "Find datasets" shows a stock photo. | Title "Typical museum values" + source line (NPS, CCI). Negatives: "cold storage, about 2 °C, 30–40 % RH". Show your own crack test photos instead of the sphinx. |
| 13 | **MUST** | The camera photo is an OAK-D **Pro W**; you use the OAK-D **Lite**. "Train AI camera": the camera is not trained. The database picture is clip art. | Photo of your OAK-D Lite; "AI camera: photos + depth". A screenshot of your real database table instead of the clip art. |
| 14 | NICE | | Add a photo of a real test, for example the 3D-accuracy check from the evidence folder. |
| 15 | **MUST** | Step 1 "instantly analyzes the artifact's previous environment": the Spike measures, it does not analyse. Step 2 "mirror those exact historical conditions inside the HighTide chamber": no code does this. Step 4 "perfect preservation". | Step 1: "The TidalSpike measures the soil and the air where the find lay." Step 2 (today): "The ArchoAI box protects the find; fans switch on when it gets too warm or humid." Step 4: "The scanner records it: photos, size, cracks, passport, 3D model." If step 2 really works with a Peltier and a mist maker, keep it and show it. |
| 16 | SHOULD | The climate part shows a mist disc and a Peltier module, which the code does not use. | Label them "next version", or show only the DHT sensor and the fans. |
| 17 | **MUST** | The app screenshot is in Russian. | Switch the app to English (Profile → Language) and take new screenshots of a recent scan with its size and 3D model. Add two results: "3D shape: 97 % accurate (median error 2.6 mm on a 99 mm vessel)" and "Full scan: about 3 minutes (191 s)". |
| 18 | **MUST** | Russian screens. | English screenshots with English captions: Collection · 3D model · Climate charts · AI chat. |
| 19 | **MUST** | "Manipulates oxygen concentration": there is no oxygen sensor or part. "Treat the artifact with specialized protective polymers": not in the system, and conservators warn against spraying chemicals on fresh finds. "Zero environmental impact": a Peltier element uses electricity (about 60 W). | If the parts do not work yet, title it "Next step: adaptive climate" and show what works now: sensor + fans (the box switches them by itself). If they work: "A mist maker adds water vapour; a Peltier element heats or cools with no refrigerant gas." No oxygen, no polymers. |
| 20 | SHOULD | "Transparent walls **damaged** the artifacts" (did you see real damage?). "Full visibility via internal camera": in the code, only the scanner's camera window on the Pi's screen exists. | "Clear walls let in sunlight, which can damage finds." Keep the display only if it works on the robot. |
| 21 | **MUST** | "Scans the artifact several times during storage": the scanner scans once per button press. "The CV model analyzes the material … learned from user feedback and selects conditions": the material comes from Gemini (a cloud AI) from one photo; there is no feedback learning, and nothing selects conditions. | "OAK-D Lite + Raspberry Pi 5: 6 photos with depth, size in mm, crack map (DeepCrack), passport (Gemini), 3D model (Tripo)." Move after slide 24 (backup). |
| 22 | SHOULD | The biggest parts are missing: the **OAK-D Lite** (about $269 in 2026) and the **turntable** (Arduino Uno, CNC shield, driver, NEMA 17 motor, 12 V supply). Pi 5 prices changed in 2026. Each scan also costs cloud credits. | Add the camera and the turntable, recheck the total and the $890 price. Add "Cloud cost per scan: about 15–30 US cents" after you check your Tripo dashboard. Move after slide 24. |
| 23 | **MUST** | German words. "Custom Crack500, 90 epochs", "trained on our custom dataset", "40,000 images": not supported; the crack model is a public file you did not train ([evidence](../docs/evidence/2026-12-05-deepcrack-training/README.md)). "Ultralytics": not used. "3D CNN": DeepCrack is a 2D network. | "Crack AI: DeepCrack (2D CNN; PyTorch, OpenCV, NumPy), public pretrained weights. Our test: F1 85 % on 237 hand-labelled crack photos (precision 86 %, recall 84 %) ([evidence](../docs/evidence/2026-12-05-deepcrack-metrics/README.md)). Next: train it on photos of real finds." Move after slide 24. |
| 24 | NICE | | Make the slogan big. Add a QR code to the GitHub repository or the website. |

## New slides worth adding

- **Backup "Results" slide** (after 24): scan time 191 s and 218 s · 3D shape 97 % · crack F1 85 % on 237 photos ·
  1172 automated tests on GitHub (7 December) · data on the Pi and in the cloud. One QR code to the evidence folder.
- **Backup "Sources" slide** (after 24): every source of slides 5, 6, 8 and 12, so the problem slides stay clean.
- **AI use** (in the report, and as a backup slide): WRO 2026 asks teams to declare every AI tool: which one,
  for what, how much. For ArchoAI: Tripo (3D models), Gemini (passport, AI chat), Groq (chat backup), the public
  DeepCrack weights, and every AI assistant you used for code, the website or this pitch. See
  [wro-judging.md](wro-judging.md).

## Order of the deck

Keep 1–20 as they are, then 24, then 21, 22, 23 and the new backup slides. The speech in [speech.md](speech.md)
follows this order.
