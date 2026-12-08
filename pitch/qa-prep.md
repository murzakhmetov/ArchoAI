# Questions the judges may ask, with short honest answers

After 5:00 the judges ask questions for about 5 minutes. This block is scored too (technical understanding,
quick thinking, team spirit). **Both of you answer**; the coach stays silent unless a judge asks the coach directly.

**Who answers:** Alikhan: scanner, AI, app, software. Sauran: TidalSpike, box, sensors, parts, cost.
Either of you: why, who uses it, what is next. If the other one is stuck, add one sentence, do not take over.

**Rules for every answer:** one to three sentences. Numbers only with their source. Never invent. If you do not
know: "We have not measured that yet. It is our next test." Every claim below is checked against the code and
the evidence on GitHub; if your robot now does more, change the answer and push the code.

**To show the proof on the phone:** [proof-links.md](proof-links.md) gives, for each question, the GitHub link
that opens the exact code lines, measurement or test log.

## The scan and the AI (Alikhan)

**How long does one scan take?**
About 3 minutes: 191 and 218 seconds in our last two measured scans. Two minutes of that is the cloud building
the 3D model. ([evidence](../docs/evidence/2026-12-03-oak-turntable/README.md#timing-requirement-whole-scan-within-4-minutes))

**How accurate is the 3D model?**
The shape: the median error is 2.6 mm on a 99 mm vessel, so about 97 %. The absolute size is less accurate:
the model came out about 17.5 % too tall (116 mm; the vessel is 99 mm), because the scale comes from the depth camera. We are working on that.

**Did you train the crack AI yourselves?**
No. We use DeepCrack with public pretrained weights. We tested it ourselves on 237 hand-labelled crack photos:
F1 85 %. Next we want to train it on photos of real finds.
([evidence](../docs/evidence/2026-12-05-deepcrack-metrics/README.md))

**Does the crack AI work on pottery?**
The test photos were concrete, asphalt and walls. We have not measured it on ceramics yet: that is our next test.

**Which AI makes the passport? Can it be wrong?**
Gemini, a cloud AI, suggests the name, material, period and condition from one photo, using the size we
measured. Yes, it can be wrong: it is a suggestion, and the archaeologist checks it.

**What is your own work, and what are cloud services?**
Our own: the box and Spike design in Fusion 360, the electronics, the firmware, the turntable, the scanner
program (photos, cut-out, size, saving to two servers) and the app. Cloud services: Tripo (3D model), Gemini
(passport, AI chat). The crack model is public. *(Add the AI assistants you declared in your report; say the
same thing as the report.)*

**What if there is no internet?**
The photos, the size and the crack map are made on the Pi, and the scan is saved on the Pi. The 3D model and the
passport need the internet. If no server can be reached, the scan waits on the Pi and is sent later.

**Where is the data stored?**
On the Raspberry Pi's own database, and a copy in the Supabase cloud. The app uses the Pi when it can reach it,
and the cloud otherwise.

**How do you know your code works?**
We measured the results above, and GitHub runs our automated tests on every code change: 1172 tests passed in the run
of 7 December, all green. ([that run](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044))

## The TidalSpike and the box (Sauran)

**What does the TidalSpike measure?**
Soil moisture, soil temperature, air temperature, air humidity and air quality (a gas sensor). It shows them on
its screen and sends them to our server about every 6 seconds; the app shows them live.

**How accurate are the sensors?**
They are low-cost sensors. The DHT11 is about ±2 °C and ±5 % humidity. That is enough to see big changes, but
for a real product we would use better sensors. *(Check the datasheets of your exact parts before the event.)*

**Does the box copy the soil conditions?**
*(Honest answer for the code on GitHub.)* Not yet. Today the box measures its own temperature and humidity and
switches its fans on by itself when it gets too warm or too humid. Using the Spike's
numbers as the box's target is our next step.

**Don't fans dry out a wet find?**
Fans bring in room air, so they can lower the humidity. They stop heat and damp air from building up (very damp
air means mould). A wet find needs moisture added, so the mist maker is our next step.

**Iron wants dry air, but wet wood must stay wet. How do you choose?**
You are right: different materials need different conditions. That is why we measure the soil: the find is used
to it, and sudden change is the danger. Next, the app could suggest a target for each material.

**Why a Peltier element?**
*(If it works.)* It heats and cools without refrigerant gas, and it is small. It uses electricity (about 60 W)
and needs a heat sink. *(If it is not working yet, say it is the next step.)*

**What does it cost?**
Parts: the TidalSpike about $80; the box and the scanner $310–370 plus the OAK-D Lite camera (about $269 in 2026).
One scan uses about 15–30 US cents of cloud credits. *(Check your Tripo dashboard and update the price slide.)*

**What power does it need in the field?**
*(Your answer: battery, power bank, or the solar panel of your first version. Know the hours it runs.)*

## The problem and the impact (either)

**Who will use it?**
Archaeologists in the field, small expeditions and museums with no conservator on site. In Kazakhstan many
digs are far from a laboratory.

**What is new compared with what exists?**
Today finds are protected with passive tools (bags with silica gel, damp cloths, cool shade) and recorded by
hand. Cheap desktop 3D scanners cost about 560 to 2,000 US dollars, professional portable ones about 9,800 to 29,800, and
they are mainly scanners. ArchoAI measures the soil, keeps the find in a monitored box and makes a digital record in about
3 minutes, for roughly 700 dollars in parts (our estimate, not yet checked against receipts).

**Where are your facts from?**
Terracotta Army: National Geographic and the Technical University of Munich. Mary Rose: the Mary Rose Trust.
Ötzi: the South Tyrol Museum of Archaeology. Urysay-2: the excavation report (Lukpanova 2022) and the study of the box (2024). Drawing time: TU Wien.
*(Have the links on the backup "Sources" slide.)*

**Did an archaeologist check your project?**
*(Only if true:)* We showed it to B. M. Khasenova and we have her written review. *(Use the exact title and date
from the letter, and bring the letter.)*

**Did you test it in the field?**
*(Your honest answer. If not:)* Not yet: we tested it in our school laboratory. A field test with an expedition
is our next step.

**What would you do with more time?**
Use the Spike's numbers to set the box; add the mist maker and the Peltier element; train the crack AI on photos
of real finds; make the size measurement more accurate; test it on a real dig.

## Hard questions: stay calm

- **"Your slide says X, but the code does not do it."** "You are right, that part is our next step. Today the
  box does … Let us show you what works."
- **"Is this number from a real source?"** Name the source. If you cannot: "We could not confirm it, so we do not
  use it any more."
- **"What did the AI write for you?"** Say what you declared in the report. Explain one part of the code you wrote
  yourselves, for example the scanner's six-photo turn or the fan rules in the box firmware.
