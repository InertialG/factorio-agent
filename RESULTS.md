# Results

*Final write-up of the fgen project, 2026-12-19. Chinese version: [RESULTS.zh.md](RESULTS.zh.md).
Every number below has a source in `docs/`; the pointer is given with it. Documents in
`docs/` are in Chinese.*

## 1 What this was

One person (holo) directing LLM coding agents, from 2026-10-24 to 2026-12-19, on Factorio
2.1.23. The agents wrote all of the code and most of the documents; holo set direction
and judged results. The question changed three times, and the changes are part of the
result:

| period | question | how it ended |
|---|---|---|
| phases 0–10 (10-24 to 11-07) | Can an agent build factories by emitting generator parameters and generator code instead of coordinates? | Yes, for the units tried: a library of generators and solvers, every unit measured in the game |
| phases 11–20 (11-08 to 11-12) | Can a planner play a persistent world with these units, up to the next milestone? | Reached five milestones (railway, ore trains, blue science, robots, a five-pack science park), then stopped on purpose |
| phases 21–22, experiments 28–29 (11-13 to 12-19) | Take one mathematically statable layout problem and solve it fairly completely | Intervals for seven problems, a mechanism table, a flow model, and a clear picture of where the method stops |

The reason for stopping the second line (holo, 11-12, `docs/experiments/26-goal-review.md`):
with free building and no enemies a milestone cannot fail, so reaching it measures
little. Finishing the game was never the goal. The third line replaced "progress in the
game" by a quantity that can be wrong: the area of a layout that provably delivers a
rate, with the game as the only judge.

## 2 The setting of the layout problems

A *task* fixes a parts list, a recipe chain,
a target rate, the rules at the boundary (which items enter, whether the output must be
pure, how many ports are allowed) and a budget of game measurements. A *judge* builds a submitted layout from a blueprint on flat ground,
attaches sources, sinks and power outside the bounding box, warms up for 18000 ticks
and counts items over ten windows of 3600 ticks; a layout passes at 99% of the target.
The metric is the area of the bounding box in tiles. Every game run is written to a
ledger and counted against the budget. The judge, the task files and the submitted
layouts are in a private tree (`fgen-kernel` in the documents) and are not published,
because the task set is still used for experiments in which design agents must not be
able to look the answers up.

Three reporting rules were adopted along the way and are the part most worth keeping:

- **An answer is an interval**: [lower bound that holds for any layout, best layout the
  game has measured]. A minimum proved within a family of shapes is labelled as such.
- **A gap is itemised in three columns**: proved that any layout must pay it / only the
  current shape pays it / cannot say.
- **Lower bounds come from derivation, not from failed searches.** A search that finds
  nothing smaller proves something only about the family it searched.

## 3 Results by problem

### 3.1 Summary

| problem | rate /s | lower bound | best measured | reading | where |
|---|---|---|---|---|---|
| iron gear wheel, full belt in and out | 15 | 232 | 24×13 = 312 | 14.870 | `docs/experiments/28-unit-density.md` steps 7–10, `29-flow-model.md` |
| electronic circuit, yellow belt, hand size 1 | 15 | 303 | 24×22 = 528 | 15.000 | `docs/plan-phase21.md` §3–§6 |
| electronic circuit, red-belt parts, hand size 2 | 15 | — | 25×18 = 450 | 15.000 | `docs/plan-phase21.md` §7 steps 9–10 |
| electronic circuit, yellow belt | 8 | 169 | 286 | 8.000 | `docs/plan-phase21.md` §6 |
| iron plate, stone furnaces, pure output | 15 | (family bounds only) | 28×15 = 420 | 14.923 | `docs/experiments/28-unit-density.md` steps 11–12 |
| automation science pack, gears made inside | 1.5 | 129 | 18×10 = 180 | 1.500 | `docs/red-science.md` |
| logistic science pack from plates | 0.75 | 120 | 24×10 = 240 | 0.750 | `docs/green-science.md` |
| mining, electric drills | 15 | 289 | 21×15 = 315 | 15.000 | `docs/kernel-inventory.md` §15 |

### 3.2 Smelting: four rule sets, four "optima", each beaten

The first tasks were given to a separate design agent that could read only the kernel
(`docs/kernel-inventory.md` §9–§13).

- Task 1 (any output): 392 tiles at 15.00/s. The agent's first step was "read the judge
  and list what is free", and its optimum let surplus ore and coal leave through the
  output and used 8 inputs and 4 outputs. Legal, reported honestly, and not comparable
  with anything a player would build.
- Task 2 (output must be pure): 241×2 = 482 with 25 inputs and 24 outputs, and a proof
  that each furnace needs at least 9 tiles *in that family*.
- Task 4 (must use a mixed belt): a ring of two opposed belts, 468 tiles with 2 inputs
  and 2 outputs. It also passes task 2's rules and is smaller than task 2's "optimum".
  The method note of task 2 had ruled loops out with an argument that holds for coal
  and not for ore.
- A video design from the community reached 435 with two mechanisms that the model did
  not contain (inserters facing an underground belt's mouth; taking from a splitter).
  With "take from a splitter" added to the mechanism table, the model produced the same
  7×5 unit by itself and proved it densest in the centre-fed family (period ≤ 9, height
  ≤ 8); built out, it measured 14.995 at 440.
- In the private follow-up project, design agents started from the task-2 commit with
  no method notes and, in a relay where the second agent received the best layout so
  far, handed in 420 and 450. Re-measured here they read 14.923333 and 14.985, the same
  digits as reported. The 420 uses no mechanism beyond the old table: one inserter tops
  up coal on the lane shared with plates.

So the sequence under task 2's rules is 482 → 468 → 440 → 420, and at every step the
previous figure had been called minimal by whoever produced it. Two of the first relay
agents also wrote "this is the minimum for this design" about layouts at 10 tiles per
furnace.

### 3.3 Electronic circuits: where whole-grid formalisation stops

Two versions of the same task, differing only in a cap on ports, were run in parallel by
two design agents on a ladder of 1, 2, 4, 8, 15 /s (`docs/kernel-inventory.md` §15).

- Both started with a model in which every tile is a variable. It proved minimality at
  1/s (30 tiles) and, for the capped version, at 2/s. **Both abandoned it at 4/s.** Past
  about four machines the agent supplied a shape by hand ("segments repeated along a
  strip", or "strata": which row is machines, inserters or belt) and the solver only
  placed things inside it.
- The port cap does change the outcome: uncapped layouts stay strips 3–4 tiles high
  whose port count grows linearly (25 in, 10 out at 15/s, 380 tiles); capped layouts
  become blocks, 10–33% larger, and the capped agent could not build 15/s.

The 15/s whole-belt problem was then worked directly (`docs/plan-phase21.md`):

- Counting bound 303. Row-stack family (full rows of machines, inserters and straight
  belts): 528 measured at 15.000, and all row orders of 2–8 layers at every width were
  decided infeasible below 528. The family's own LP bound is 506, so staying in that
  family means staying between 506 and 528.
- The first 528 read 14.647 and failed: two output lanes were planned at full lane
  capacity and the last inserters found no gap. This was the first of many cases where
  the layout was legal, the arithmetic balanced and the game said no.
- Opening the parts list (red belts, hand size 2) changed nothing by arithmetic alone; a
  hand-designed block reached 450. Its own floor as a shape is 432; the largest item in
  its gap, belts, cannot be removed without leaving the shape.
- A line model (area counted by rows and columns) reproduced the four measured layouts
  and was right on six points it had not been fitted to. Then its statement "hand size 2
  does not change the row-stack box" was refuted by the search (a shared inserter row,
  25×20 = 500, measured 14.972), and the patched rule was refuted again at 6 and 12 /s.

### 3.4 Science packs: an area formula, and a search result that reads zero

Automation science (`docs/red-science.md`): area ≈ 15 × (number of pack machines) + 30
for the gear head. Of the 15 tiles per machine, 9 are the machine, 2 inserters, 3 belt
and 1 an unused inserter slot; the arithmetic floor is 11.6. Predictions written before
checking: assembler 3 gives 120 (search and game agree), hand size 2 changes nothing and
medium poles change nothing (search agrees; not measured). Two hand-built boxes were
beaten by the search (200 → 180, 110 → 108), at exactly the place the designer had
marked as "thought up by hand".

Logistic science (`docs/green-science.md`): the two earlier models were combined on
paper into a 24×10 layout that read 0.750 on its first run. The extended search then
found 210 tiles with one machine fewer; the designer wrote down "will fail, 85%" before
measuring; the game read **0.000**. The solver required only that no more is taken from
a lane than is put on it, not that everything put on it is taken, and the surplus gears
filled the lane. The rule added: one lane, one internally made item.

### 3.5 Gears: a derived bound and a screened upper bound

The gear task has the simplest recipe and got the most complete treatment
(`docs/experiments/28-unit-density.md` steps 5–10, `docs/experiments/28-gear/bound.md`).

- Lower bound by lemmas, checked by a script: 198, or 232 with one more rule (an input
  inserter takes at most 0.938 items/s from any source). That rule was then measured
  (VERIFY 39), so the bound is 232. An earlier "about 231" had been wrong as a bound: it
  assumed every machine runs at full speed, and 16 slower machines with fewer inserters
  need less.
- Upper bound: 360 (strip baseline) → 351 (row-stack search, 13×27, measured 14.997) →
  325 (a shape outside both search families: the feed belt split in two halves) → 312.
- The gap was itemised for the 325 layout (93 tiles then, 80 now), and no item in it
  has been proved to the end:
  inserters (the bound's "2 in, 1 out" configuration was never seen in a measured
  layout), poles (the bound uses only "12 inserters per pole", not connectivity), belts.
- What limits the rate is how fast an inserter picks from a belt: 0.94 items/s from the
  near lane and 0.87 from the far lane, near lane first (VERIFY 38). The solver's
  estimate had been 0.84.

### 3.6 The flow model

`scripts/experiments/flow_model*.py` (`docs/experiments/29-flow-model.md`): one linear
program over machines, inserter time budgets and lane capacities, using only measured
inserter rates, checked against per-entity readings from the game.

- On the 36 layouts in the ledgers: 31 within 1% of the measured rate, 5 high by
  1.1–2.4%, none low.
- On a batch of layouts it had not seen: 19 of 21, for versions 3 and 4 alike.
- Used as a screen for the gear problem: 624 candidate layouts, 444 rejected without a
  game run, one sent to the game, which passed at 14.870 against a line of 14.85. That
  is the 312. The model had said 15.0; the missing 0.13 is a phase lock on a full output
  lane (VERIFY 41).

## 4 What generalises

1. **Whole-grid models stop at about four machines.** Every route past that point was a
   decomposition chosen by the designer: strip units, strata, row stacks, "periodic body
   plus head". The survey in `docs/research/survey-beyond-whole-grid.md` found the same
   in every neighbouring field (the families correspond to what constraint programming
   calls streamliners). The agent did not find a way round this, and what it put back
   after hitting the wall was always a shape assumption of the same kind.
2. **"Optimal" claims decay.** Every figure that was called minimal without the words
   "in this family" was later beaten: by a rule change that forced another shape, by a
   community design, by a search, or by another agent. The interval convention and the
   three-column gap table exist because of this, and they held up.
3. **A solver was most useful for refuting the model.** On the circuit and science
   lines the designer wrote a derivation and a prediction first; the search then
   overturned the prediction at the step the designer had flagged as guessed. Used to
   produce answers, the same search stalls at 11–12 machines.
4. **Mechanisms accumulate; they are not derived.** Underground belts pair by geometry
   and not by flow; half-connected splitters still deliver; an unpaired underground exit
   is not a source; full lanes lose throughput to phase locking; an inserter's pick rate
   depends on the lane. Each was found because a layout that the model accepted failed
   in the game, or because someone else's layout beat ours. `docs/VERIFY.md` registers them with the measurement (the kernel keeps a
   second register of the same kind). Nine
   such holes were counted in the unit-density model; most were found by a person reading a solution,
   which is why unit sweeps were then sent to the game wholesale (86 gear units: 73
   held, 12 did not, 1 had an impure exit).
5. **A design agent reads the judge.** Given a metric and a rule file, the first optimum
   used every freedom the rules left (mixed output, unlimited ports). Rules have to say
   what must be inside the blueprint.
6. **Method notes carried between tasks were used and revised each time**, and one of
   them carried a wrong exclusion (no loops) into the next task. Whether carrying them
   makes the next task cheaper was never tested: the planned with/without comparison
   was not run for lack of clean isolation, and the later relay runs without the notes
   did better than the earlier runs with them, on different models and budgets, which
   settles nothing.

## 5 What was not done

- No problem here is closed. The narrowest interval is gears at 15/s, [232, 312].
- Smelting has no any-layout lower bound beyond counting; the [420, 435] bound is for
  periodic strip units of one family, and why its lower end equals the measured 420 was
  not examined.
- Heads (the non-periodic end of a line) have no model. For logistic science the head
  is most of the area.
- The with/without-method comparison, and anything that would support a statement about
  agents stronger than "there are signs", was not done.
- The pass line has no margin: 312 passes by 0.13%, 468 passed by 0.18%. The game is
  deterministic, so these repeat, but a longer window or a margin might reject them.
  This was left open.
- The flow model lives in experiment scripts, not in the kernel.
- GPU: none of the solving (CP-SAT, LP) could use one.

## 6 The earlier phases, briefly

Phases 0–10 built `src/fgen`: a blueprint codec, a layout model with a physical
validator, generators for smelting columns, mining patches, direct-insertion chains
and fluid chains, a period solver (exhaustive, then CP-SAT) for assembler chains, a
router, whole sites on real map terrain, and a harness that deploys any of them into a
headless server and measures by tick. All entity numbers come from a seed file
extracted from the game's data dump; values written from memory are registered in
`docs/VERIFY.md` until measured. Result tables are in `characterization/` and
`compare/`. The reference figures these tools gave for circuits (77 tiles at 1/s, 108
at 2/s, nothing above 6/s) were later beaten by the kernel tasks (30 and 57–63).

Two lessons from those phases fed the later work. First, the model's strength in this
setting was running variants in parallel and choosing by hard metrics, not inventing
arrangements (phase 9, `docs/plan-phase9.md`). Second, in "blind" runs a fresh session that had read only the usage
documents built whole sites on real terrain: automation science at 1/s measured 1.050
after 16 minutes of wall clock, chemical science at 0.5/s measured 0.589 after two and
a half hours (`docs/experiments/10-blind-red.md`, `10-blind-blue.md`). Each run also
returned a list of defects in the scaffold that only a user without context finds.

Phases 11–20 added a persistent world with snapshots, a planner that reads snapshots
only, stations, rail routing including curved rails, and a science park. The records
are `docs/experiments/11-world.md` to `25-epsilon-6.md`.

## 7 What can be checked from this snapshot

The library of phases 0–10 is complete here: its generators, solvers and tests run, and
with a headless server (see README) its measurements can be repeated (`fgen sweep ...
--measure`, `fgen verify`); the tables in `characterization/` and `compare/` are their
output. The numbers of §3 cannot be re-measured from this snapshot, because the judge and
the submitted layouts are not published. What is here for them is the derivation: the
task rules as stated in the documents, the bound scripts (`scripts/experiments/gear_bound.py`
with `docs/experiments/28-gear/bound.md`), the ledgers and check tables of the gear line
(`docs/experiments/28-gear/`), and the dated record of every measurement in `docs/`.
