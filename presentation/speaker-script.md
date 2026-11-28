# Bench2Paper — Speaker Script (all 12 slides)

**Total talk:** ~7 minutes of slides + ~2 minutes live demo.
**How to use:** each slide has **Say** (plain words, read or paraphrase),
**Do** (what to point at / click), and **If they ask** (ready answers).
Every number quoted here is computed by the pipeline — nothing is hand-typed.

| Slide | Title | Time |
|---|---|---|
| 1 | Cover: Bench2Paper | ~20s |
| 2 | Agenda: What we'll cover | ~15s |
| 3 | The problem: The last mile of science is manual | ~45s |
| 4 | Why this approach: Three decisions that make it trustworthy | ~45s |
| 5 | How it works: One pipeline, streamed end to end | ~35s |
| 6 | Wow #1: Three tiers, zero silent guesses | ~50s |
| 7 | Wow #2: Your n is a lie | ~60s |
| 8 | The honesty engine: A real decision tree, with receipts | ~40s |
| 9 | Journal output: Figures a reviewer can trust | ~35s |
| 10 | Reproducibility: Determinism or it didn't happen | ~35s |
| 11 | Live demo: Two minutes, end to end | ~20s + 2 min live |
| 12 | Close: Thank you | ~15s |

---

## Slide 1 — Cover: Bench2Paper

**Time:** ~20 seconds
**Goal:** Land the one-line promise before anything else.

### Say

"Hi — this is Bench2Paper. Every lab instrument spits out a messy export file.
Getting from that file to a figure you can actually submit takes hours of manual
work, and the statistics along the way are often quietly wrong.

We built a pipeline that does that last mile automatically: submission-ready
figures, honest statistics, a methods paragraph, and the code that reproduces
all of it. Everything you'll see today is computed live from real demo data —
no number on these slides was hand-typed."

### Do

- Stand on the cover while you say the opening line.
- Click to the agenda as soon as you finish.

### If they ask

- **"Is this a chatbot wrapper?"** — "No. The LLM only writes file parsers, and
  even those must pass a validation test before we trust them. Every statistic
  comes from standard scientific libraries, computed deterministically."

---

## Slide 2 — Agenda: What we'll cover

**Time:** ~15 seconds
**Goal:** Give the room a map so they know the demo is coming.

### Say

"Quick roadmap: the problem, why we built it this way, how the pipeline works,
the two moments we're proudest of — an ingestion system that proves its own
parsers, and a statistics engine that catches a mistake most labs make every
day. Then journal-grade output, and a live demo at the end."

### Do

- Sweep your hand across the six cards once. Do not read them all out loud.
- Move on quickly — this slide is a signpost, not content.

### If they ask

- Nothing usually comes here. If someone interrupts with a question, answer in
  one sentence and say "there's a slide for that in a minute."

---

## Slide 3 — The problem: The last mile of science is manual

**Time:** ~45 seconds
**Goal:** Make the room feel the pain before you show the cure.

### Say

"Three things go wrong between the instrument and the paper.

First, every instrument speaks its own dialect. Semicolons instead of commas,
commas instead of decimal points, junk header rows, five timepoint sheets
stacked in one workbook. Just parsing the file eats hours.

Second — and this is the big one — Excel statistics get the sample size wrong.
Look at the export on the right: 24 wells, but they come from only 6 mice,
4 wells per mouse. If you treat those 24 wells as 24 independent samples,
your p-value is a lie. We'll show exactly that in a minute.

Third, the figures are manual clicks with unstated settings. When a reviewer
asks 'can you re-run this?', the honest answer is usually no."

### Do

- Point at the mock spreadsheet on the right when you say "junk header rows."
- Point at the four A1/A2/A3 rows when you say "4 wells per mouse — not 4 mice."
- Pause half a beat after "your p-value is a lie." It sets up slide 7.

### If they ask

- **"Isn't this just a formatting problem?"** — "Formatting is the visible part.
  The expensive part is that the wrong analysis silently produces confident,
  wrong conclusions."

---

## Slide 4 — Why this approach: Three decisions that make it trustworthy

**Time:** ~45 seconds
**Goal:** Explain why we chose this architecture, not a generic AI wrapper.

### Say

"We made three deliberate choices.

One: the bottleneck is structure, not intelligence. The hard part is messy
files and wrong experimental designs — so deterministic parsers and design
inference do the heavy lifting. A chatbot would just hallucinate your sample
size more confidently.

Two: LLMs write parsers, never numbers. When we do use a model, it produces a
small YAML recipe for reading a file — at temperature zero — and that recipe
must prove itself on a held-out file the model has never seen. Every p-value
you'll see comes from scipy and statsmodels, not from a language model.

Three: determinism is the product. Frozen test fixtures, byte-stable exports,
pixel-hash verification, and a logged decision — what, why, and how confident —
for every automated inference."

### Do

- Count the three cards on your fingers as you go. One, two, three.
- Tap the bottom strip line ("one contract, one engine per layer") once — it's
  the engineering discipline behind the whole repo.

### If they ask

- **"Why not let the LLM do the stats too?"** — "Because a number that passes
  through a language model can't be audited. Reviewers need to recompute it,
  not trust it."
- **"What's a held-out file?"** — "A third example file we keep away from the
  model. The parser it writes must work on that unseen file before we use it."

---

## Slide 5 — How it works: One pipeline, streamed end to end

**Time:** ~35 seconds
**Goal:** Show the shape of the system in one breath.

### Say

"Here's the whole system. You upload files. Ingest reads them — that's the
three-tier part we'll zoom into next. Schema types the columns and extracts
units. Design infers the experiment: factors, pairing, which replicates are
biological and which are technical. Stats picks and runs the right test.
Figures renders journal-grade plots. Paper writes the methods and captions,
and the bundle packages everything needed to reproduce it.

Two things to notice: the API only orchestrates — it never re-implements a
layer — and every stage streams its decisions to the UI live, so you watch
the analysis think."

### Do

- Trace the seven boxes left to right with your hand as you name them.
- Don't linger on each box; the next two slides zoom into the interesting ones.

### If they ask

- **"Why one contract?"** — "Every layer speaks the same serializable data
  shape, so any stage can be swapped or tested without touching the others."

---

## Slide 6 — Wow #1: Three tiers, zero silent guesses

**Time:** ~50 seconds
**Goal:** Show that unknown formats are handled without guessing.

### Say

"How do you read a file you've never seen? Three tiers.

Tier one: typed adapters for formats we know — plate readers, qPCR, scope
traces. They recognize the format and apply domain knowledge at high
confidence.

Tier two: generic inference for everything else. It detects the container,
scores delimiters, finds the header row, harvests the junk rows into metadata
instead of throwing them away, handles comma decimals, and extracts units.
If confidence is low, it asks one targeted question — it never silently guesses.

Tier three is the fun one. An LLM writes a YAML parsing recipe from examples
only. But here's the gate at the bottom: that recipe must pass validation on
a held-out third file the model never sees — row counts, data types, units,
well coverage. Up to three retries with feedback. And even cached adapters
re-validate before reuse.

The chip top-right is a real receipt from our demo run: a synthesized adapter,
confidence 0.95, validated."

### Do

- Point at each tier card in order.
- Point at the dark "THE GATE" banner when you say "held-out third file."
- Point at the receipt chip last — it's proof, not decoration.

### If they ask

- **"What if validation fails three times?"** — "We fall back to a deterministic
  structural parser and report the failure loudly. We never ship a guess."
- **"Does the LLM see the validation file?"** — "Never. That's the whole point —
  it's an honest test of generalization."

---

## Slide 7 — Wow #2: Your n is a lie

**Time:** ~60 seconds (slow down here — this is the money slide)
**Goal:** Make the room feel the pseudo-replication trap viscerally.

### Say

"This is the moment the whole project exists for.

Our demo plate has 24 wells. But those wells come from 6 mice — 3 per treatment
arm, 4 technical wells per mouse. A technical well is just a repeated measurement
of the same animal. It is not a new sample.

Run the naive analysis — a t-test on all 24 wells — and you get p equals 0.0072.
Looks significant. Publishable, even. It's wrong.

Now run the honest analysis: a mixed model with a random effect for each mouse.
p equals 0.202. Not significant. Same data, same question — the only thing that
changed is the sample size we're allowed to claim.

Why such a big swing? The ICC is 0.987 — wells from the same mouse are almost
copies of each other. They add almost no independent information, but the naive
test counts them as if they do.

And notice the caption: this flip is computed from the frozen fixture every
time. We never typed these numbers into a slide."

### Do

- Point at the red bar (0.0072), pause, then point at the blue bar (0.202).
- Point at the dashed 0.05 line: "the naive result crosses it; the honest one
  doesn't."
- Let the silence sit for a beat after "not significant."

### If they ask

- **"What's ICC?"** — "Intraclass correlation: how similar wells within the same
  mouse are. 0.987 means nearly identical — so counting them separately is
  counting the same mouse four times."
- **"Is the drug effect real then?"** — "With 6 mice, this dataset can't tell us.
  That's exactly the honest answer a reviewer wants — not a fake yes."
- **"Where do the numbers come from?"** — "The stats engine computes both results
  on every run and keeps the naive one as a contrast. You'll see it live in the
  demo."

---

## Slide 8 — The honesty engine: A real decision tree, with receipts

**Time:** ~40 seconds
**Goal:** Show the flip isn't a party trick — it's one branch of a real engine.

### Say

"The flip is just one branch of a real decision tree. Two independent groups?
We check normality and equal variance, then choose t-test or Mann-Whitney.
Paired samples? Paired t or Wilcoxon. More than two groups? ANOVA with Tukey,
or Kruskal with Dunn, plus a multiple-comparison correction. Repeated or nested
designs? Mixed models. Dose-response? A four-parameter logistic fit with an
EC50 and a confidence interval — not a correlation coefficient pretending to
be a dose model.

Whatever branch runs, you always get the receipts: exact p, the statistic,
degrees of freedom, an effect size with a confidence interval, and the
assumption checks that justified the choice.

And the engine tests itself: 60 synthetic ground-truth cases across designs,
asserting the right test family and reference p-values. That 60-out-of-60 badge
is measured at runtime — it's not a sticker.

Bottom line: real outputs from the demo — qPCR paired t of 7 equals minus 20,
p around 2 times 10 to the minus 7; dose EC50 0.94 micromolar with a tight
confidence interval and R-squared 0.997."

### Do

- Sweep the five tree rows quickly — don't read every cell.
- Tap the 60/60 badge when you say "measured at runtime."

### If they ask

- **"Why not always use the non-parametric test?"** — "Because when assumptions
  hold, the parametric test has more power. The point is choosing honestly,
  not choosing defensively."
- **"What's BH correction?"** — "Benjamini-Hochberg: controls the false discovery
  rate when you run many comparisons, so one lucky p-value doesn't become a
  paper."

---

## Slide 9 — Journal output: Figures a reviewer can trust

**Time:** ~35 seconds
**Goal:** Prove the output is submission-grade, not dashboard-grade.

### Say

"These three figures are real outputs of the pipeline on the demo data — a
time course with error bars, an endpoint box plot with the raw points shown,
and a dose-response curve with a confidence band around the fit.

They render in journal presets: Nature single and double column widths, ACS,
IEEE. The palette is Okabe-Ito — colorblind-safe by construction. Every export
is deterministic: PNG, SVG, PDF, and 600-dpi TIFF.

A compliance card audits each figure: minimum font size, axis units, error bars
defined, sample size and replicate type stated, physical width, resolution —
plus a colorblind simulation check.

And the methods paragraph is templates with numbers injected straight from the
design and stats objects. No language model ever touches the number path."

### Do

- Point at each figure left to right as you name it.
- If you have the live app open later, the Paper tab shows the same figures
  switching between journal presets.

### If they ask

- **"Why show raw points on the box plot?"** — "Reviewers increasingly ask for
  them: they reveal sample size and distribution that a box alone can hide."
- **"Can I change the journal?"** — "Yes — one selector, and the figures and
  captions re-render from the same computed results."

---

## Slide 10 — Reproducibility: Determinism or it didn't happen

**Time:** ~35 seconds
**Goal:** Show the bundle is a real reproducibility artifact, not a zip of files.

### Say

"Every run ships a bundle: the original inputs with their SHA-256 hashes, pinned
dependencies, the full decision log, the contract and stage code, and a
reproduce.py script.

One command — python reproduce.py — re-runs the analysis and checks three things:
the input hashes match, the core statistics match, and every figure's rendered
pixels match.

Why pixels and not file bytes? Because PNG and PDF metadata — timestamps, font
encodings — differ across platforms even when the picture is identical. Hashing
the rendered pixel buffer makes reproducibility survive machines. And no emitted
artifact ever contains a 'generated right now' timestamp."

### Do

- Point at the terminal card when you say "one command."
- This is a good place to mention: "you'll download this bundle in the demo."

### If they ask

- **"What if a dependency changes?"** — "Requirements are pinned transitively,
  so the bundle recreates the exact environment, not 'whatever pip feels like
  today.'"
- **"Does it really re-run the stats?"** — "Yes — it recomputes the core results
  and compares, then re-renders figures and compares pixel hashes."

---

## Slide 11 — Live demo: Two minutes, end to end

**Time:** ~20 seconds on the slide, then ~2 minutes live
**Goal:** Set expectations, then switch to the browser and drive.

### Say (on the slide)

"Now let's do it for real. I'll load the example files, run the analysis, and
show you the flip, the adapter validation receipt, the journal switching, and
the reproducibility bundle — all live."

### Do (in the browser — http://127.0.0.1:5173)

1. Open the workbench. Click **Load example files**, then **Run analysis**.
   (Or drag files from `presentation/upload-files/` or
   `C:\Users\amir\Desktop\bench2paper\` — plate, qPCR, and unknown_a are the
   canonical trio.)
2. While it runs: narrate the seven stages streaming in the progress panel.
   Prewarmed runs replay in under two seconds.
3. **Plate tab:** show the naive p = 0.0072 next to the honest p = 0.202.
   Say: "there's the flip from slide 7, computed live."
4. **Unknown tab:** show the synthesized adapter and its held-out validation
   receipt. Say: "the LLM wrote this parser; the unseen file proved it."
5. **Paper tab:** switch Nature → ACS → IEEE. Show the methods paragraph and
   the compliance card.
6. Download the bundle. If time allows, extract and run `python reproduce.py`
   in a terminal — hashes verify.

### Fallbacks (if anything misbehaves)

- **Offline HTML:** open `bench2paper-demo.html` at the repo root in any
  browser — 21 prewarmed replays, English/Chinese, works with no server.
- **Video:** the recorded demo video is already produced — play it and narrate
  over it.
- Never debug live. Switch to a fallback within 10 seconds and keep talking.

### If they ask

- **"Can I upload my own file?"** — "Yes — the running app analyzes new inputs
  live; the offline HTML replays the built-in examples."
- **"What's unknown_holdout.txt for?"** — "It's the validator's file. It never
  goes to the model — that's what makes the adapter test honest."

---

## Slide 12 — Close: Thank you

**Time:** ~15 seconds
**Goal:** End on the one-liner, then open the floor or the demo.

### Say

"Bench2Paper: instrument exports to submission-ready science. Statistics that
survive peer review, figures that reproduce, and decisions you can audit.

Thank you — happy to take questions, or we can go straight back to the live
demo."

### Do

- Deliver the first sentence slowly, looking at the room, not the screen.
- Leave this slide up during Q&A — it has the demo URL and the three proof
  points (60/60 self-tests, 3-tier ingestion, pixel-hash repro).

### Quick answers for Q&A

- **"How is this different from GraphPad / Prism?"** — "Prism assumes you already
  cleaned the data and chose the design. We start at the raw instrument export,
  infer the design, log every decision, and ship the code that reproduces the
  result."
- **"Where does the AI add value?"** — "Exactly one place: writing parsers for
  unseen formats, gated by held-out validation. Everything numerical is
  deterministic."
- **"What's the hardest part?"** — "Knowing when not to trust a result. The
  pseudo-replication correction and the confidence-gated questions are the
  features we'd defend first."
- **"Is it open / reproducible?"** — "Every run ships a bundle with pinned deps,
  input hashes, the decision log, and a one-command reproduce script verified
  by pixel hash."
