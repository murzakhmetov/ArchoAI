# ArchoAI pitch kit: WRO 2026 Future Innovators (Junior)

Everything for the 5-minute pitch: what to say, when, what to fix on the slides, and the research behind it.
Written on 7 December 2026, the day before the WRO International Final (8–10 December, San Juan, Puerto Rico).

## The 7 most important points

1. **Press the scan button at the end of the opening scene (about 0:22), not on slide 15.** One full analysis
   took 191 s and 218 s in our measured scans. Started on slide 15, it ends at about 5:45, but the judges stop
   you at 5:00. Started at 0:22, it is ready at about 3:35–4:00 and you show it at 4:25. Slide 15 keeps the
   TidalSpike demo. → [scan-timing.md](scan-timing.md)
2. **Fix the network before you travel.** The app's cloud backup is the Supabase project `wvhdhfddtusppjmsgmvn`
   (the paused project `cnauiwdlleovnvurjiuj` is a different one that ArchoAI does not use). A free project pauses
   after a week without use: check it at supabase.com with the account that owns it and click **Resume project**
   if it is paused.
   The TidalSpike, the box and the app only find the Pi on a Wi-Fi with the same name and password, with the Pi at
   the same address. → [run-sheet.md](run-sheet.md#before-the-pitch)
3. **Say only what works today.** In the code on GitHub the box has a temperature and humidity sensor and fans.
   There is no code for oxygen, polymers, a Peltier element or a mist maker, and the Spike's numbers do not set
   the box. Judges can ask you to show any claim. → [slide-fixes.md](slide-fixes.md)
4. **Fix the slides marked MUST: 5, 6, 8, 11, 13, 15, 17, 18, 19, 21 and 23.** Examples: the Copper Scroll story, the
   numbers without a source on slide 8, "3D CNN" and "trained on our dataset" on slide 23. → [slide-fixes.md](slide-fixes.md)
5. **Declare every AI tool you used** (a WRO 2026 rule) and be ready to explain what you built yourselves.
   → [wro-judging.md](wro-judging.md)
6. **English everywhere:** install app **1.1.6** and switch it to English once (Profile → Язык / Language →
   English). Before you install it, switch Auto mode on in the old app's Box tab: since 1.1.5 there is no fan switch. Every screen changes at once and the choice stays after a restart. Use it for the demo and the
   screenshots; remove the German words on slide 23.
7. **Rehearse twice with a stopwatch and a real scan.** Keep a test scan from the morning in the app as a backup.

## Files

| File | What it is | Who needs it |
| --- | --- | --- |
| [run-sheet.md](run-sheet.md) | One printable page: the timeline (who, which slide, how long), who holds what, what to do if something fails, checklists | Both presenters |
| [speech.md](speech.md) | The full script in simple English, about 470 words, with the time of every slide | Both presenters |
| [scan-timing.md](scan-timing.md) | How long the analysis takes, step by step; what the screen shows; plans A, B, C; the network at the venue | Alikhan, coach |
| [slide-fixes.md](slide-fixes.md) | Slide by slide: what is wrong and what to write instead | Whoever edits the Canva deck |
| [qa-prep.md](qa-prep.md) | Likely judge questions with short honest answers, and who answers | Both presenters |
| [proof-links.md](proof-links.md) | For each judge question: the answer and the GitHub link to open on the phone (code lines, measurements, test logs) | Both presenters |
| [laptop-tabs.md](laptop-tabs.md) | The browser tabs to keep open on the laptop: which judge question each answers, what to point at, the offline plan | Both presenters |
| [problem-research.md](problem-research.md) | Research on the problem: what happens to finds after the dig, material by material, famous cases, our region, sources | Both presenters, coach |
| [wro-judging.md](wro-judging.md) | WRO Future Innovators 2026 rules and judging, and ArchoAI against each criterion | Coach |

## Answers to the coach's questions

- **How long does the full analysis take?** About 3 minutes: 191 s and 218 s measured
  ([evidence](../docs/evidence/2026-12-03-oak-turntable/README.md)). Of this, about 2 minutes 15 seconds is the
  cloud 3D model; it depends on the internet and on Tripo. The 4 minutes is only the scanner's time limit.
- **Should we make it 3 minutes?** It is already close to 3 minutes, and 3 minutes would still not fit if you
  press on slide 15 (ready at about 5:26). Only an analysis of under 2 minutes would fit, and the cloud 3D step
  alone takes longer.
- **Move slides?** No. Moving slide 15 earlier breaks the story and is still too late. Move the button press
  to the opening scene instead.
- **Who says what and when?** The timeline is in [run-sheet.md](run-sheet.md), the words in [speech.md](speech.md),
  with your slide split: 2 together, 3–4 Sauran, 5–6 Alikhan, 7 Sauran, 8 Alikhan, 9 Sauran, 10 Alikhan,
  11–14 Sauran (quickly), 15 Alikhan speaks and Sauran acts, 16–19 Alikhan, 20 Sauran.

## Results you can quote (with proof on GitHub)

| Result | Number | Proof |
| --- | --- | --- |
| Full scan time | 191 s and 218 s | [scan evidence](../docs/evidence/2026-12-03-oak-turntable/README.md) |
| 3D shape accuracy | 97 % (median error 2.6 mm on a 99 mm vessel) | same |
| 3D size accuracy (say it if asked) | 83–92 % (the model is too large, mostly in height) | same |
| Crack AI (public DeepCrack weights) | F1 85 % on 237 hand-labelled photos | [crack evidence](../docs/evidence/2026-12-05-deepcrack-metrics/README.md) |
| Automated tests | 1172 passed in the run on `main` of 7 December, 7 of 7 jobs green (the website still shows 1158, an earlier run) | [that run](https://github.com/murzakhmetov/ArchoAI/actions/runs/47822772044), [the log lines](proof-links.md#5-tests), [all runs](https://github.com/murzakhmetov/ArchoAI/actions/workflows/ci.yml) |

## Questions only the team can answer

1. Do the Peltier element, the mist maker, the glove ports and a camera display work on the robot today? Is
   their code anywhere (another laptop, another branch)?
2. Where did the slide 8 numbers, the "80 % in 30 minutes" figure and the Parcak quote come from?
3. "Orasai" on slide 6: is it Urysay-2? Who said the wood started to rot in the air?
4. Which Wi-Fi will the robot use at the venue, and does the Pi get its usual address there?
5. How many Tripo credits are left, and how many does one scan use?

The research notes were made with web search on 7 December 2026. The links were found by search and not every
page could be opened, so open a page before you print a number from it.
