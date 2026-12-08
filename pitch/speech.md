# ArchoAI pitch script (5 minutes)

WRO Future Innovators, Junior. **A = Alikhan, S = Sauran.** Slide numbers are the deck numbers.
Times count from the first second of the pitch. Speak slowly (about 110–120 words a minute).
The timeline for printing is in [run-sheet.md](run-sheet.md).

**The one big change:** Alikhan presses the scan button **at the end of the opening scene (about 0:22)**,
not on slide 15. One full analysis took **191 s and 218 s** in our last two recorded scans
([scan-timing.md](scan-timing.md)). Started on slide 15 (about 2:26), it would finish at about 5:45, after
the judges stop you at 5:00. Started at 0:22, it is ready at about 3:35–4:00, and you show it at 4:25.
On slide 15 Sauran still does the TidalSpike demo, and you point at the scan that is already running.

Lines in *italics* are actions. Lines in **bold** after a name are spoken.

---

## Opening scene (0:00–0:30)

*Sauran kneels at a tray of soil with a brush. He finds an artifact, gives it a light shake and puts it in
a plain box. It falls apart (use a find that is already broken and loosely put together).*

**S:** Finally, I found one! *(it breaks)* Oh no! I just registered this find. Don't tell me you're broken!

*Alikhan comes in and stands at the ArchoAI box. Its screen shows the same kind of find inside, whole.*

**S:** Oh, what's that? Is your artifact undamaged?

**A:** Of course! Thanks to ArchoAI. *(presses the start button at about 0:22; the turntable starts turning)*
Watch: it starts scanning now. Let me show you how we got here.

## Slide 1, title (0:30–0:33)

**Both:** We are team ArchoAI!

## Slide 2, our team (0:33–0:40)

**S:** I'm Sauran. I build the hardware.

**A:** I'm Alikhan. I write the software.

## Slide 3, 30 minutes (0:40–0:50), Sauran

**S:** What if history disappears thirty minutes after it is found? For some finds, it takes only minutes.

## Slide 4, heritage at risk (0:50–1:02), Sauran

**S:** Finds are in danger for four reasons: the wrong climate, rough handling, mistakes in the first care,
and too little money.

## Slide 5, famous cases (1:02–1:17), Alikhan

**A:** A famous example: the Terracotta Army. Reports say its paint began to curl fifteen seconds after
the dig, and flaked off in four minutes.

> Pause after "four minutes" and let the judges look at the picture.
> Slide 5 still shows the Copper Scroll. Do not read its text: it is wrong. Fix the slide
> ([slide-fixes.md](slide-fixes.md)): keep only the Terracotta box. If you show the Mary Rose instead, also say
> its sentence (about 8 s more): "And the ship Mary Rose was sprayed for thirty years, so its wood would not crack."

## Slide 6, our region (1:17–1:29), Alikhan

**A:** Fragile finds are here too. In our region, a 2,500-year-old wooden box had to be lifted out in one block
of soil.

> This is the wooden box from the **Urysay-2** burial mound. The slide says "Orasai": check the name.
> If you have a source that says the Taksai or Urysay wood started to rot in the air, you may keep that line
> and name the source in the questions.

## Slide 7, old solutions (1:29–1:40), Sauran

**S:** Today people use plastic bags with silica gel, damp cloths and cool shade. They help, but they don't
measure anything.

> The old line was "none of them copies the conditions in the soil". Our box does not copy them either (yet),
> so do not set up that promise.

## Slide 8, recording (1:40–1:55), Alikhan

**A:** Recording is slow too. Drawing one piece of pottery by hand can take up to an hour. Our scanner
records a find in about three minutes.

> The slide's numbers (70,000 finds, more than 50 %, 6 hours) have no source we could find. Do not say them.
> See [slide-fixes.md](slide-fixes.md).

## Slide 9, ArchoAI (1:55–2:10), Sauran

**S:** ArchoAI is one robot system for the dig. It measures the soil, protects the find and records it in about
three minutes. Our slogan: preserving history with intelligence.

## Slide 10, UN goal (2:10–2:21), Alikhan

**A:** This is our answer to Robots Meet Culture. It supports UN goal 11.4: protect the world's cultural heritage.

## Slides 11–14, how we worked (2:21–2:26), Sauran

**S:** Four teams: engineering, *(click)* research, *(click)* software *(click)* and testing.
*(click)*

## Slide 15, how it works: the live demo (2:26–3:11)

*Alikhan speaks. Sauran does each step while Alikhan says it.*

**A:** Step one: Sauran puts the TidalSpike into the soil.

*Sauran pushes the spike into the soil tray and turns its screen to the judges.*

**A:** It sends the soil and air numbers to our app.

**A:** Step two: the box protects the find. Its own sensor watches the air. If it gets too warm or humid,
the fans switch on by themselves.

*Alikhan points at the box.*

> The fans start only from 25 °C or 60 % humidity. In a cool hall they stay off, and that is fine: do not
> promise the judges that they will see them spin. The app has no fan switch any more (version 1.1.5).

**A:** Step three: the find goes inside. Step four: the scanner records it. Look, our find is
being scanned right now.

*Sauran points at the scanner screen, for example "3D model (Tripo): 60%".*

> **Read this before you change step two.** In the code on GitHub the box only runs its fans, from its own
> sensor (60 % power from 25 °C or 60 % humidity, 100 % from 28 °C or 70 %). The Spike's numbers do not set
> the box. If your Peltier element and mist maker really work today, from the Spike's numbers, you may say
> instead: "Step two: the box warms, cools or adds moisture to match the soil, and keeps it stable." Judges
> can ask you to show it, so say only what works.

## Slide 16, three parts (3:11–3:28), Alikhan

**A:** ArchoAI is a robot in three parts, each with its own controller: a scanner with a motor and a depth
camera, a climate box with fans, and the TidalSpike with sensors.

> This line shows the judges a real robot: sensors, a motor, fans and a controller in each part. Say it clearly.
> If they ask which controllers: a Raspberry Pi 5 with an Arduino Uno for the turntable, and an ESP32 in the box
> and in the TidalSpike. If the slide still shows the mist disc and the Peltier module, call them the next version.

## Slide 17, smart digitization (3:28–3:49), Alikhan

**A:** The scanner turns the find and takes six photos. The depth camera measures the size, a public AI model
marks cracks, and a cloud AI builds a 3D model: 97 percent accurate in shape, on one test vessel.

## Slide 18, the app (3:49–3:52), Alikhan

**A:** Everything goes to our app.

> One sentence is enough: you show the app live at the end. The slide's screenshots may still be in Russian.

## Slide 19, climate system (3:52–4:08), Alikhan

**A:** In the box, a sensor checks temperature and humidity, and fans keep the air fresh. Next: a mist maker
for moisture, and a Peltier element to heat and cool.

> If the mist maker and the Peltier element already work (see the note on slide 15), say instead: "Fans move
> the air, a mist maker adds moisture, and a Peltier element heats or cools without any refrigerant gas."

## Slide 20, project development (4:08–4:25), Sauran

**S:** Our box got better at each stage. Clear walls let in sunlight, which can damage finds, so we made them
solid.

> Say the next sentence only if both things work on the robot today ([README.md](README.md), question 1): "We
> added a camera screen, and glove ports let us work without opening the box."
> Speak slowly and point at the box: Alikhan needs this time to open the new find in the app.

## The live result (4:25–4:45)

*Alikhan holds the phone up to the judges. The new find is at the top of the collection: it appeared by
itself when the scan finished.*

**S:** Remember my broken find? This one is safe, and its scan is ready.

**A:** Here is its passport, its size, its cracks and its 3D model. All made while we were talking.

> **Not ready yet?** The scanner screen shows "3D model (Tripo): …%". Say: "The 3D model is almost ready. We
> will show it to you in a minute." Show this morning's test scan now, and the new one in the questions.

## Slide 24, closing (4:45–4:50)

**Both:** ArchoAI: preserving history with intelligence. Thank you!

*(10 seconds spare until 5:00.)*

---

## If you are late: cuts, in this order

1. Slides 11–14: just click through, say nothing (saves 4 s).
2. Slide 18: click through, say nothing; the live result shows the app (saves 3 s).
3. Slide 16: say only "ArchoAI has three parts: the scanner, the climate box and the TidalSpike." (saves 8 s).
4. Slide 6: skip it (saves 12 s), but only if you already know before slide 6 that you are late.

Never cut so much that the live result starts before 4:25: the scan may still be running.

## Words to say slowly

Terracotta (te-ra-KO-ta) · Urysay (oo-ry-SAI) · Peltier (PEL-tee-ay) · Robots Meet Culture ·
heritage (HE-ri-tij) · millimetres.
