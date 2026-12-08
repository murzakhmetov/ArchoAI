# Proof on GitHub: judge questions and the links to open

For the judges' questions after the pitch. For each likely question there is a short answer, links
that open the exact place on GitHub (code lines, a measurement, a test log), and what not to say.
**A = Alikhan, S = Sauran.** Every link was opened and checked on 7 December.

**On the phone**

- Open this page in the phone's browser and **sign in to GitHub before the pitch**. GitHub shows the
  test logs only to signed-in users.
- Say the answer first, then turn the phone to the judge. Show the lines; do not read code aloud.
- Code links point to the version of 7 December (commit `70f56ae`), so the marked lines stay right
  even if the code changes later.
- If the honest answer is "we have not measured that", say so. Section 8 lists what GitHub cannot prove.

## Know these 8 links by heart

| The judge asks | Open |
| --- | --- |
| "Does a scan really take about 3 minutes?" | [The real scan log: saved on all servers in 191 s](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/docs/evidence/2026-12-03-oak-turntable/logs/scan4_pot_191s.log#L35-L46) |
| "How accurate is the 3D model?" | [Accuracy table: shape 97 %, size 83–92 %, one vessel](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-03-oak-turntable/README.md#accuracy-in-percent--точность-в-процентах) |
| "How good is your crack AI?" | [Crack AI test: F1 0.853 on 237 labelled photos](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-metrics/README.md#results) |
| "Did you train the crack AI?" | [No: the weights are a public file](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-training/README.md#in-short) |
| "Do you test your code?" | [GitHub run on main: 7 of 7 jobs green, 1172 tests passed](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044) |
| "Show us your code." | [The scan loop: photo, turn 60°, six times](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/turntable_scan.py#L137-L162) |
| "How does the box decide when to run the fans?" | [The fan rule in the box firmware](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/box_fans/box_fans.ino#L141-L150) |
| "Where are your facts from?" | [Our problem research, every fact with its source](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md) |

All measurements are in three folders: [3D scans and timing](https://github.com/murzakhmetov/ArchoAI/tree/main/docs/evidence/2026-12-03-oak-turntable),
[crack AI test](https://github.com/murzakhmetov/ArchoAI/tree/main/docs/evidence/2026-12-05-deepcrack-metrics),
[who trained the crack AI](https://github.com/murzakhmetov/ArchoAI/tree/main/docs/evidence/2026-12-05-deepcrack-training).

## Contents

1. [Scanner and 3D model](#1-scanner-and-3d-model) (A)
2. [Crack AI and Gemini](#2-crack-ai-and-gemini) (A)
3. [TidalSpike, box, turntable, camera](#3-tidalspike-box-turntable-camera) (S)
4. [App and servers](#4-app-and-servers) (A)
5. [Tests](#5-tests) (A)
6. [Facts in the speech](#6-facts-in-the-speech) (A, S)
7. [AI tools, what is new, cost, rules](#7-ai-tools-what-is-new-cost-rules) (A, S)
8. [Not on GitHub: do not claim it](#8-not-on-github-do-not-claim-it)

## 1. Scanner and 3D model

#### How does one scan work? (A)
One press of the button. The camera takes a photo and the table turns 60°, six times: one full turn.
Then the Pi cuts the find out of the photos, measures its size, marks cracks, asks Gemini for a passport
and Tripo for a 3D model, and saves everything.
- **Show:** [the scan loop](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/turntable_scan.py#L137-L162) · [the real scan log: photo 1/6 to 6/6](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/docs/evidence/2026-12-03-oak-turntable/logs/scan4_pot_191s.log#L10-L25)
- **Do not say:** all 6 photos go into the 3D model (Tripo gets 4), or that 6 is the best number (it is our setting).

#### How long does one scan take? (A)
191 s in our last recorded scan (a glazed vessel, final code) and 218 s in the one before (a cup).
About 134 s of the 191 s is Tripo making the 3D model in the cloud, so it depends on the internet.
- **Show:** [timing table of our 4 scans](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-03-oak-turntable/README.md#timing-requirement-whole-scan-within-4-minutes) · [end of the real 191 s log](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/docs/evidence/2026-12-03-oak-turntable/logs/scan4_pot_191s.log#L35-L46)
- **Do not say:** "always under 3 minutes". We have two recent timed scans.

#### How do you measure the size? (A)
The OAK-D Lite gives a depth map in millimetres for every photo, and its accelerometer tells which way
is up. Each of the 6 views gives a height and a width; from them we take length, width and height.
- **Show:** [how one view is measured](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/depth_scan.py#L249-L258) · [how 6 views become length, width, height](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/depth_scan.py#L321-L339)
- **Do not say:** millimetre-accurate, laser or LiDAR. It is stereo depth, and glaze and glare can fool it.

#### How accurate is the 3D model? (A)
Shape: about 97 % (the model surface is a median 2.6 mm from the depth points, on a 99 mm vessel).
Size: 83–92 % against a ruler (the model was 17.5 % too tall). We tested one vessel.
- **Show:** [accuracy table](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-03-oak-turntable/README.md#accuracy-in-percent--точность-в-процентах) · [how the test works](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/scan_accuracy.py#L1-L21)
- **Do not say:** "97 % accurate" without "shape" and "one vessel".

#### How does the 3D model get its real size? (A)
Tripo's model has no real size. We scale it with one factor so that its height equals the height from
the depth camera. If that height is off, the whole model is off: in our test 17.5 % too tall.
- **Show:** [the scaling code](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/glb_scale.py#L82-L95) · [ruler vs depth vs model](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-03-oak-turntable/README.md#size)
- **Do not say:** the size problem is solved. Next step: calibrate with an object of known size.

#### Who makes the 3D model? (A)
Tripo, a cloud AI service. We send 4 of the 6 cut-out photos (about 0°, 60°, 180° and 240°), wait about
2 minutes and download the model.
- **Show:** [which 4 photos go to Tripo](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/turntable_scan.py#L81-L95) · [upload, wait, download](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/turntable_scan.py#L216-L234)
- **Do not say:** we built our own 3D reconstruction, or that the depth camera makes the 3D model.

#### What runs on the Pi, and what in the cloud? (A)
On the Pi: the turntable, the camera, the size, the cut-out, the crack AI (DeepCrack), our database and
the outbox. In the cloud: Tripo (3D model), Gemini (passport) and the cloud copy of the database.
- **Show:** [timeline of one scan](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/scan-timing.md#1-what-happens-in-one-scan-scan-4-the-final-code-191-s) · [the crack AI is loaded on the Pi](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/withbutton.py#L74-L84)
- **Do not say:** all AI runs on the Pi, or "DeepCrack takes 3.5 s on the Pi" (a code comment, not a measurement).

#### What happens without internet? (A)
Photos, size and crack map are made on the Pi. The 3D model and the passport need the internet: without
it the find is saved without a model and named "not analyzed". If no server answers at all, the scan
waits on the Pi in an outbox and is sent later.
- **Show:** [the outbox](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/turntable_scan.py#L709-L717) · [the test: the scan waits, then is saved once](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/tests/test_turntable_outbox.py#L213-L240)
- **Do not say:** the 3D model is made later when the internet is back, or that we tested a real outage (the test uses a fake network).

#### Where is a scan saved? (A)
On two servers when both are on: the Raspberry Pi's own database and the Supabase cloud, each with its
own copy. When the cloud cannot be reached (for example while it is paused), only on the Pi.
- **Show:** [the two servers in the code](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/turntable_scan.py#L165-L180) · [the real log: saved on the Pi and in the cloud (the cloud without the size)](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/docs/evidence/2026-12-03-oak-turntable/logs/scan4_pot_191s.log#L43-L46)
- **Do not say:** the cloud copy is always there (a free cloud project pauses after a week without use), or that both copies are the same. In the logged scan of 3 December the cloud had no size columns yet (log line 44), so the size was saved on the Pi only. The cloud gets the size once migration `20261203000001` is applied there.

#### What does the start button do? (S)
It is a push button from GPIO17 to ground on the Pi. One press starts one full scan, like ENTER or R on
the keyboard. A press must be steady for 30 ms, so bounce and spikes do nothing.
- **Show:** [the button code](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/scan_button.py#L1-L13) · [its tests](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/tests/test_scan_button.py#L67-L87)
- **Do not say:** it is wireless, or that SPACE starts a scan.

## 2. Crack AI and Gemini

#### Which AI marks the cracks? Did you train it? (A)
DeepCrack, a known crack network, with public pretrained weights. We did not train it: our file is byte
for byte the same as a public file. We tested it ourselves.
- **Show:** [the weights' checksum and origin](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-metrics/README.md#weights-checksum-and-origin) · [our check of who trained it](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-training/README.md#in-short)
- **Do not say:** "we trained it", "our dataset", "Custom Crack500", "90 epochs", "40,000 images" or "3D CNN".

#### What does F1 85 % mean? Is the test fair? (A)
F1 combines precision (86 %) and recall (84 %), pixel by pixel, against cracks drawn by the dataset
authors. We ran the scanner's own crack step on the 237 test photos of the public DeepCrack data set:
F1 0.853. We did not train the weights, so we cannot prove which photos they were trained on. Our check
says these 237 behave like photos the model did not train on, but that is inference, not proof. They are
concrete, not pottery. On a second set (asphalt) it was 0.55.
- **Show:** [results tables](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-metrics/README.md#results) · [is it a fair test? our check](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-training/README.md#in-short) · [the code that was tested](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/util/inference_utils.py#L253-L273)
- **Do not say:** "we labelled the photos" (the dataset authors did), "98.7 % accuracy", or that the model surely never saw these photos (likely, not proven). Do not hide the 0.55.

#### Does it work on pottery? (A)
Not measured. Both test sets are concrete, asphalt and walls. On our glazed vessel it marked small areas
at the edge and in the glare: most likely false alarms. Training on real finds is our next step.
- **Show:** [limitations: not ceramics](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-metrics/README.md#limitations) · [our own vessel](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-metrics/README.md#the-teams-own-artifact-no-ground-truth)
- **Do not say:** it finds cracks in pottery well.

#### The crack picture shows L= and W= in mm. Is that right? (A)
We do not know. We tested only the outlined area, not the length and width in mm. On our vessel, with no
visible crack, it printed a 57 mm crack: a false alarm.
- **Show:** [how the mm are computed](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/scan_views.py#L117-L122) · [limitations](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-05-deepcrack-metrics/README.md#limitations)
- **Do not say:** the crack length is measured accurately.

#### Is the crack percentage in the app from your crack AI? (A)
No. DeepCrack draws the crack map on the photo. The crack percentage in the passport is Gemini's visual
estimate.
- **Show:** [the saved row takes it from Gemini](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/turntable_scan.py#L287-L290) · [what we ask Gemini](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/withbutton.py#L297-L313)
- **Do not say:** "3 % of the vase is cracked, measured by our AI".

#### What does Gemini do? Can it be wrong? (A)
Gemini, a cloud AI, looks at one photo and our measured size and suggests the name, type, material,
era, purpose and condition. Yes, it can be wrong: it must give one answer, so it may guess. It is a
suggestion that a person checks. If Gemini does not answer, the scan is saved as "not analyzed".
- **Show:** [what we ask Gemini](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/withbutton.py#L297-L313) · [saved anyway if Gemini fails](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/turntable_scan.py#L694-L705)
- **Do not say:** Gemini identifies or dates finds correctly. We have not measured its accuracy.

## 3. TidalSpike, box, turntable, camera

#### Which sensors are in the TidalSpike? (S)
An ESP32 with five values: a DHT11 (air temperature and humidity), an MQ-135 (air quality as a ppm
estimate), a capacitive soil moisture sensor and a waterproof DS18B20 (soil temperature). A small OLED
screen shows them.
- **Show:** [sensors and pins in the firmware](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/monitoring.cpp#L39-L51) · [table of the values](https://github.com/murzakhmetov/ArchoAI/blob/main/README.md#iot-monitoring)
- **Do not say:** it measures real CO₂ or oxygen. The ppm is an estimate from a hand-set calibration.

#### How often does it send, and where? (S)
About every 6 seconds (a 5 s pause plus reading and sending), over Wi-Fi to the sensor table on our
Raspberry Pi. The server accepts at most one row per 2 seconds from it.
- **Show:** [the Pi address](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/monitoring.cpp#L26-L31) · [the 5 s pause](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/monitoring.cpp#L248-L252)
- **Do not say:** exactly every 5 seconds, or that it sends to the cloud.

#### What does its screen show? And with no Wi-Fi? (S)
The five values, "WiFi OK" or "No WiFi", and "Sending data..." or "Offline mode". Without Wi-Fi it
keeps measuring and showing the values and tries to connect again every 10 s. Readings taken offline
are not saved.
- **Show:** [the screen](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/monitoring.cpp#L199-L218) · [offline mode and reconnect](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/monitoring.cpp#L156-L177)
- **Do not say:** it stores readings and uploads them later.

#### How accurate are the sensors? (S)
They are low-cost sensors: good for changes and trends, not lab values. We did not test them against a
reference. Soil moisture and the gas sensor need a one-time calibration by hand; the values are in the code.
- **Show:** [the calibration values](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/monitoring.cpp#L53-L72)
- **Do not say:** "±2 °C" or "±5 %" as if we proved it, or that the gas sensor is calibrated: its clean-air value in the code (R0 = 76.63) is the usual default of MQ-135 code. Say it only if you measured your own R0 outdoors, as the code comment says. Read the sensor datasheets before the final.

#### What if a sensor breaks? (S)
A missing soil or gas reading is sent as empty (null), never as a fake 0. The soil probe's 85 °C
power-on value is thrown away. In the box, in auto mode, if the sensor gives no good reading for 30 s,
the fans run at 100 % to be safe.
- **Show:** [the 85 °C check](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/monitoring.cpp#L108-L129) · [the box: sensor counted as lost after 30 s](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/box_fans/box_fans.ino#L283-L294) · [auto mode: lost sensor gives 100 %](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/box_fans/box_fans.ino#L143-L145)
- **Do not say:** the DHT11 is checked the same way (if it fails, the Spike skips that send).

#### How does the box decide when to run the fans? (S)
From its own DHT11. From 25 °C or 60 % humidity the fans run at 60 %; from 28 °C or 70 % at 100 %. They
switch down later (below 27 °C and 68 %; off below 24 °C and 58 %), so they do not flap on and off.
- **Show:** [the thresholds](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/box_fans/box_fans.ino#L70-L80) · [the rule](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/box_fans/box_fans.ino#L141-L150)
- **Do not say:** the box uses the soil numbers, or that it is a smooth control (it has 3 levels: 0, 60 and 100 %).

#### Can you switch the fans from the app? (S)
No. Since app version 1.1.5 the app only shows the box's air temperature and humidity, and the box switches
its fans by itself, from its own sensor. Its code can still take a manual command from a Firebase database
(it checks every 2 s and goes back to auto after 60 s with no answer), but the app no longer sends one.
- **Show:** [the box side](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/box_fans/box_fans.ino#L11-L18) · [back to auto after 60 s](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/box_fans/box_fans.ino#L165-L176)
- **Do not say:** that the app switches the fans, or that the app talks to the box directly.

#### Does the box copy the soil climate, with a Peltier, mist or oxygen? (S)
Not yet. Today it measures its own air temperature and humidity and runs fans. A Peltier element, a mist
maker, oxygen control and using the Spike's numbers as the target are our next steps.
- **Show:** [the box has one sensor and one fan output](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/box_fans/box_fans.ino#L62-L68) · [today and planned](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#64-archoai-today-as-checked-in-the-code-and-what-is-planned)
- **Do not say:** the box mirrors the burial conditions.

#### How does the turntable turn? How precise is it? (S)
An Arduino Uno with a CNC Shield drives a NEMA 17 stepper motor. The Pi sends text commands over USB,
for example `ROT 60`. One turn is 200 steps; our code makes the six moves add up to exactly 200, so
small errors do not add up. Nothing measures the real angle.
- **Show:** [the turntable firmware](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/turntable/turntable.ino#L1-L16) · [the moves add up to one turn](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/turntable.py#L38-L47)
- **Do not say:** encoder, closed loop, or an angle accuracy (we did not measure it).

#### Which camera, and why depth? (S or A)
An OAK-D Lite: colour (we take 12 MP stills), stereo depth and an accelerometer. Depth separates the find
from the table and gives its size in millimetres; the accelerometer gives "up".
- **Show:** [camera set-up](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/oak_camera.py#L1-L15) · [the depth method](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/scripts/scripts/depth_scan.py#L1-L14)
- **Do not say:** the size is exact (see "How accurate is the 3D model?").

#### Can someone send fake data with the key in the firmware? (A)
The key in the firmware is a public (publishable) key, not a secret one, and it is in our public
repository. It can only add, never change or delete: sensor readings inside set ranges (at most one row
per 2 s) and, because the scanner uses the same kind of key, new finds and 3D model files while there is
room. So anyone who has the key and can reach the server can add fake rows: a known trade-off, written in
the code. The Spike sends only to the Pi, which can be reached only on its Wi-Fi. The cloud copy has the
same rules, and its address and key are in the repository too, so it is open to the internet whenever it
is running.
- **Show:** [the trade-off note](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/supabase/migrations/20261113000003_sensor_data_device_insert.sql#L1-L10) · [the current rule with the ranges](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/supabase/migrations/20261128000003_soil_and_air_ppm.sql#L38-L52) · [what the public key may do](https://github.com/murzakhmetov/ArchoAI/blob/main/supabase/README.md#who-may-do-what)
- **Do not say:** the data cannot be faked, or that only people on our network can add data.

#### Did you test the firmware? (S)
The fan rule, empty readings and the 85 °C case are tested on a PC: GitHub compiles the real firmware
files with stand-in Arduino parts and runs them on a fake clock. It does not build them for a real
ESP32, and the newest fixes are not flashed onto the boards yet.
- **Show:** [the fan rule tests](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/server/tests/test_firmware_behaviour.py#L221-L250) · [what the GitHub tests do not cover](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/.github/workflows/ci.yml#L1-L7)
- **Do not say:** the newest firmware fixes were tested on the real boards.

#### Does ArchoAI work in the field with no internet? (S)
In part. With no network the Spike still measures and shows its values, and the box runs its fans in auto
mode. The scanner still makes the photos, the size and the crack map on the Pi and keeps the scan there.
The 3D model (Tripo) and the passport (Gemini) need the internet.
- **Show:** [the box keeps working offline](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/box_fans/box_fans.ino#L296-L307) · [today and planned](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#64-archoai-today-as-checked-in-the-code-and-what-is-planned)
- **Do not say:** the whole system works offline. We have no battery data yet.

## 4. App and servers

#### What does the app show? (A)
Four tabs: Dashboard (SPIKE: the air and soil values; BOX: the box's air temperature and humidity), Artifacts (the
collection with the 3D viewer), AI chat and Profile.
- **Show:** [the four tabs](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/screens/main_shell.dart#L37-L49) · [the five Spike values](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/models/sensor_metric.dart#L9-L14)
- **Do not say:** the app shows oxygen or controls the Spike.

#### How does a new scan appear in the app by itself? (A)
Realtime: the app listens to the artifacts table, so a new card appears without a refresh. If the
connection drops, it reconnects after 5, 10, 20 and 40 s, then every minute.
- **Show:** [the realtime stream](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/supabase_service.dart#L264-L270) · [the reconnect](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/screens/artifacts/artifacts_screen.dart#L165-L185)
- **Do not say:** a number of seconds from the end of the scan to the card (we did not measure it).

#### Are the charts real data? (A)
Yes: the real readings of the last 24 hours. The code never makes up points; with too few readings the
screen says there is not enough data.
- **Show:** [only real rows](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/supabase_service.dart#L194-L200) · ["not enough data"](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/screens/dashboard/metric_detail_screen.dart#L445-L453)
- **Do not say:** weeks of data, or smoothed or predicted values.

#### What if the app cannot reach the Pi? (A)
At start the app asks the Pi and the cloud copy at the same time. It uses the Pi if the Pi answers within
2.5 s, else the cloud if the cloud answers within 6 s, else it stays on the Pi. Sign-in also moves to the
cloud if the Pi does not answer. In Profile you can also pick the server by hand.
- **Show:** [how the server is chosen](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/backend_config.dart#L238-L266) · [the 2.5 s and 6 s waits](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/backend_service.dart#L25-L38) · [sign-in on the other server](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/supabase_service.dart#L95-L122)
- **Do not say:** it switches in the middle of a session, or that the cloud works now, unless you checked it that day (a free cloud project pauses after a week without use).

#### Does the app send the password to a wrong server? (A)
No. Before a password is sent, the app checks that the server gives a real Supabase answer (not a Wi-Fi
login page), and it moves the sign-in only to HTTPS servers.
- **Show:** [the check](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/backend_config.dart#L48-L63) · [only HTTPS for the move](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/backend_config.dart#L273-L282)
- **Do not say:** all traffic is encrypted. The Pi on the local Wi-Fi uses plain http.

#### How do the Pi and cloud copies stay in sync? (A)
Once it is set up, `server/replicate.py` on the Pi copies readings and artifacts (with photos and 3D
models) both ways every 2 minutes. It never deletes; if both sides changed an artifact, the newer one
wins.
- **Show:** [the replicator](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/server/replicate.py#L2-L24) · [what is not copied](https://github.com/murzakhmetov/ArchoAI/blob/main/server/README.md#what-is-not-replicated)
- **Do not say:** sync is instant, or that it runs on the demo Pi (check it first).

#### Which AI answers in the chat? (A)
Gemini first. If it fails, the same question goes to Groq as a backup (when a Groq key is set). The chat
gets the newest sensor reading and the artifact list as context.
- **Show:** [Gemini first, then Groq](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/ai_service.dart#L299-L316) · [the test of the backup](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/test/groq_fallback_test.dart#L113-L127)
- **Do not say:** we trained the AI, or that it is always right.

#### Does the app work in English and Russian? (A)
Yes. Russian is the default; Profile switches the language and the phone remembers it. A test checks that
the English texts contain no Russian letters.
- **Show:** [the switch](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/language_service.dart#L40-L59) · [the test](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/test/english_mode_test.dart#L446-L454)
- **Do not say:** the AI chat always answers in the chosen language.

#### How do you protect keys and user data? (A)
Secret keys and passwords are in files that git ignores (`.env`, `secrets.h`, `replica.env`), and the app
removes keys from error messages. The keys you can find in the code are public (publishable) keys on
purpose: the database has row-level security, and such a key can only add data (readings within the
ranges, new finds, 3D model files), never change or delete it. Honest limits: keys inside a phone app can
be extracted, any signed-in user can edit artifacts, and this is a prototype.
- **Show:** [files git ignores](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/.gitignore#L22-L29) · [key removal](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/redact.dart#L32-L42) · [who may do what](https://github.com/murzakhmetov/ArchoAI/blob/main/supabase/README.md#who-may-do-what)
- **Do not say:** "fully secure", "there are no keys in the code", or that each user sees only their own data.

#### Why a server on a Raspberry Pi? (A)
The Pi runs the Supabase stack in Docker (database, accounts, files, realtime), so the Spike's readings,
the app's data and the saved scans work on a local Wi-Fi without the internet. The 3D model (Tripo), the
passport (Gemini) and the AI chat still need the internet. Only the
API port is open to the network. The cloud copy is for use anywhere.
- **Show:** [how it is wired](https://github.com/murzakhmetov/ArchoAI/blob/main/server/README.md#how-it-is-wired)
- **Do not say:** the Pi can be reached from anywhere, or that the whole system works without the internet.

#### What if the Pi breaks? (A)
`server/backup.py` saves the rows and every file (with checksums) and can restore them into a new
server; it keeps the newest 3 backups. It runs by hand or from a timer you set up.
- **Show:** [backups](https://github.com/murzakhmetov/ArchoAI/blob/main/server/README.md#backups)
- **Do not say:** backups run by themselves.

#### Did you test the real app against the real server? (A)
We have an end-to-end test for that. It drives the real app (a Linux build of the same code) against the
Pi server: it signs up, posts a reading like the ESP32, waits for it to appear live on the dashboard,
then lists the Pi's artifacts. It runs on the Pi, not on GitHub.
- **Show:** [the end-to-end test](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/integration_test/pi_server_test.dart#L118-L144) · [what each Pi test proves](https://github.com/murzakhmetov/ArchoAI/blob/main/server/README.md#tests)
- **Do not say:** it runs on every GitHub push, or that GitHub has a log of it. Say "we ran it and it passed" only if you ran it again (`bash server/tests/run_app_e2e.sh` on the Pi; it removes its test account and reading).

## 5. Tests

#### How many tests, and where do they run? (A)
GitHub runs them on every code change, in 7 jobs (two Python versions, two Flutter versions). In the run
on `main` of 7 December, **1172 tests passed** and all 7 jobs were green. The scanner tests use a fake
camera, Tripo and Gemini: they check our logic, not the AI. The AI is checked by the measurements in
sections 1 and 2.

| Part | Passed | The line in GitHub's log |
| --- | --- | --- |
| Scanner | 493 | [493 passed](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044/job/146641253553#step:7:61) |
| Server, replicator, firmware logic | 210 | [210 passed](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044/job/146641253278#step:8:52) |
| Database migrations | 21 (1 skipped) | [Ran 22 tests, OK (skipped=1)](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044/job/146641253278#step:6:45) |
| Crack AI web service | 4 + 5 | [4 passed](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044/job/146641252745#step:7:21), [5 passed](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044/job/146641252745#step:8:21) |
| App (Flutter) | 439 | [439 tests passed](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044/job/146641253241#step:8:580) |
| **Total** | **1172** | [the whole run: 7 of 7 jobs green](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044) |

- **Show:** the table above · [what the tests do not cover](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/.github/workflows/ci.yml#L1-L7)
- **Do not say:** the tests prove the AI is accurate, or that GitHub tests the real hardware. The website
  still shows 1158 from an earlier run (fewer scanner tests then).

## 6. Facts in the speech

| Fact | Source | Open |
| --- | --- | --- |
| Terracotta Army: the paint began to curl after 15 s and flaked off in 4 min (reports say) | National Geographic, TU Munich | [4.1](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#41-terracotta-army-xian-china) |
| Mary Rose: sprayed for about 30 years (1982–2013) | Mary Rose Trust | [4.2](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#42-mary-rose-tudor-warship-raised-11-october-1982) |
| Ötzi: kept at about −6 °C and 98–99 % humidity | South Tyrol Museum of Archaeology | [4.4](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#44-ötzi-the-iceman-south-tyrol-museum-bolzano) |
| Urysay-2 (West Kazakhstan region): the degraded wooden box was lifted out in one block and scanned by MRI | Lukpanova 2022; Lukpanova et al. 2024 | [5.1](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#51-what-is-known) |
| Drawing one sherd by hand: 10 minutes to 1 hour | Mara and Sablatnig, TU Wien | [8.2](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#82-how-long-manual-recording-takes) |
| UK: 27 % of museums had no room for archaeological archives (2013) | Society for Museum Archaeologists, via DigVentures | [8.1](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#81-archives-running-out-of-space) |
| First aid today: bags with silica gel, damp cloths, cool shade | NPS, WA Museum, Battlefields Trust | [6.1](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#61-what-people-do-now) |
| UN goal 11.4: protect the world's cultural heritage | WRO 2026 theme "Robots Meet Culture" | [wro-judging 1](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/wro-judging.md#1-the-2026-theme-and-why-archoai-fits) |

#### Is "30 minutes" on slide 3 a measured fact? (S)
No, it is a "what if" question. The fact is: some finds start to fall apart within minutes or hours,
depending on the material.
- **Show:** [safe talking points](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#9-ten-safe-talking-points) · [claims we stopped using](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#10-claims-to-stop-using)
- **Do not say:** "80 % is lost in 30 minutes" (we found no source).

#### Your slide says "Orasai". What is it? (A)
We think it is the Urysay-2 burial mound in our West Kazakhstan region (end of the 6th to the beginning
of the 5th century BC), excavated in 2021 by Yana Lukpanova of the regional museum. In kurgan 13 the
wooden box was "strongly degraded wood", so it was lifted out in one block, scanned by MRI, conserved and
rebuilt in 3D.
- **Show:** [the 2024 study of the box, in English](https://en.maiask.ru/data/documents/18_06_Lukpanova_i_drENG.htm) · [the excavation report, in Russian](https://cyberleninka.ru/article/n/issledovaniya-kurgannogo-kompleksa-urysay-2) · [all our sources](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#51-what-is-known)
- **Do not say:** the wood rotted as soon as it met the air (no source), "near Oral" (it is in the region, not near the city), or that there was silk in the box (no source).

#### Is drawing a sherd the same job as your 3-minute scan? (A)
No. The TU Wien number is for drawing the profile of one sherd by hand. Our 3 minutes give photos, size,
a crack map, a passport and a 3D model. We compare them carefully.
- **Show:** [the TU Wien quote](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#82-how-long-manual-recording-takes) · [our scan times](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-03-oak-turntable/README.md#timing-requirement-whole-scan-within-4-minutes)
- **Do not say:** "6 hours of manual work" or "70,000 artifacts" (no source).

## 7. AI tools, what is new, cost, rules

**Before the final:** open your report and check that it names every AI tool below (Tripo, Gemini, Groq,
the DeepCrack weights, and the AI assistants for code, the website and the pitch). Say "as declared in
our report" only if it does.

#### Which AI tools did you use? (A)
Tripo (the 3D model), Gemini (the passport and the chat), Groq (backup for Gemini), the public DeepCrack
weights (the crack map), and AI assistants for code, the website and the pitch, as declared in our
report. As far as we know, the WRO 2026 rules ask teams to declare every use of AI.
- **Show:** [the rule and our list](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/wro-judging.md#4-project-rules) · [Gemini first, Groq backup](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/archoai_app/lib/services/ai_service.dart#L28-L41)
- **Do not say:** we trained an AI model ourselves.

#### GitHub shows commits by "Claude". What did the AI write? (A)
Say what the report declares. About half of the commits in the public history name the AI assistant
Claude as author. Then explain one part you can defend yourselves, for example the six-photo turn or the
fan rule.
- **Show:** [how to answer](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/qa-prep.md#hard-questions-stay-calm)
- **Do not say:** "we wrote everything alone" or "the AI wrote no code".

#### What is new compared with what exists? (A or S)
Today first aid for finds is passive: bags with silica gel, damp cloths, cool shade. It helps, but it
does not measure the soil (our reading of the sources). ArchoAI puts a soil and air sensor, a monitored
box with fans and a scanner into one kit. Today the box runs fans only.
- **Show:** [the limits of first aid](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#62-the-limits) · [today and planned](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#64-archoai-today-as-checked-in-the-code-and-what-is-planned)
- **Do not say:** professionals do nothing, or nobody measures conditions.

#### How are you different from a professional 3D scanner? (A)
Cheap desktop 3D scanners cost about 560 to 2,000 US dollars, professional portable ones about 9,800 to
29,800 (Artec), and they are mainly scanners. ArchoAI is not the cheapest scanner: it is one kit that also
measures the soil, keeps the find in a monitored box, measures its size, marks cracks and writes a
passport, in about 3 minutes per scan. We do not claim a better 3D model.
- **Show:** [prices with sources](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/problem-research.md#84-nearby-technology-and-prices) · [our accuracy](https://github.com/murzakhmetov/ArchoAI/blob/main/docs/evidence/2026-12-03-oak-turntable/README.md#accuracy-in-percent--точность-в-процентах)
- **Do not say:** we are as accurate as Artec, or cheaper than every scanner (our kit is about 660–720 dollars by our estimate).

#### What does it cost? (S)
Our estimate, not yet checked against receipts: TidalSpike about 80 dollars, box and scanner 310–370,
the OAK-D Lite camera about 269: roughly 660–720 dollars, perhaps without the turntable. Each scan uses
Tripo credits: about 15–30 US cents by our estimate.
- **Show:** [Tripo credit settings](https://github.com/murzakhmetov/ArchoAI/blob/70f56aee077c55b47a57b313037c42dadf1ad554/README.md?plain=1#L119-L120)
- **Do not say:** these numbers are measured.

#### Which parts did you buy, and which did you make? (S)
Bought: the Raspberry Pi 5, the OAK-D Lite, ESP32 boards, sensors, the motor and the cloud services. Our
work: the design of the box and the Spike, the wiring, the firmware, the turntable, the scanner program and
the app (with AI assistants).
- **Show:** [the rule: built and coded by the team](https://github.com/murzakhmetov/ArchoAI/blob/main/pitch/wro-judging.md#4-project-rules)
- **Do not say:** the Pi, the camera or the AI models are our own work.

## 8. Not on GitHub: do not claim it

If a judge asks for one of these, say honestly that it is not measured or not built yet.

- **Sensor accuracy:** no accuracy figures in the repository and no test against a reference instrument.
  The MQ-135 ppm formula uses the curve constants of its datasheet, and its clean-air value R0 (76.63) is
  the usual default of MQ-135 code, so most likely not measured on our sensor. Read the DHT11, DS18B20 and MQ-135
  datasheets before the final.
- **3D accuracy:** one vessel and one ruler measurement. No test on real archaeological finds or in the field.
- **Turntable angle:** not measured; only the step arithmetic is proven.
- **Crack AI:** not tested on ceramics; the mm on the crack picture are not tested; its speed on the Pi is
  not measured.
- **Gemini:** the accuracy of the name, material, era and condition is not measured.
- **Internet outage:** tested only with a fake network.
- **Time from the end of a scan to the card in the app:** not measured.
- **Firmware:** the newest fixes are tested on a PC only and are not on the boards yet.
- **Fan commands:** the Firebase security rules are not in the repository.
- **Fans:** the fan model, the number of fans and the power stage are not in the repository.
- **Battery and power:** no data on power use or run time in the field.
- **Peltier, mist maker, oxygen:** not in the code. They are planned.
- **Cost:** no receipts or parts list; the Tripo cost per scan is not checked.
- **WRO rules:** taken from search results and national pages, not from the official PDF. Read the AI
  declaration rule yourselves.
- **Cloud copy:** its state was not checked: the cloud project (`wvhdhfddtusppjmsgmvn`) is on another Supabase
  account, and a free project pauses after a week without use. GitHub cannot show whether copying runs on the demo Pi.
- **Groq backup in the demo app:** it needs a Groq key. Test it before you say it works.
- **Slide 4's four reasons** (climate, handling, first care, money) are our own summary, not a quote.
