# fgen: Factorio layout generation, an archived research record

**Status: archived.** This is a one-commit snapshot of a private working repository,
published as a record of what was tried and what came out. It is not maintained; issues
and pull requests will not be answered. The work continues in a private project.

The repository holds two months (2026-10 to 2026-12) of work by one person directing LLM
coding agents (Claude models) on one question that kept getting narrower:

1. Can an agent build Factorio factories by writing *generators and their parameters*
   instead of coordinates? (phases 0–10)
2. Can it then play a persistent world with those generators? (phases 11–20; stopped,
   because with free building no milestone can fail, so reaching one says little)
3. Take one small layout problem that can be stated mathematically, such as "one full belt
   of plates in, 15 items/s of product out, smallest bounding box", and solve it fairly
   completely: a model, an algorithm, a lower bound that holds for any layout, and a
   measurement in the real game. (phases 21–22 and experiments 28–29)

The findings are in **[RESULTS.md](RESULTS.md)** (English) and
**[RESULTS.zh.md](RESULTS.zh.md)** (中文). Start there.

Everything under `docs/` is the working record and is written in Chinese; it was written
for the project owner, day by day, and has been left as it was apart from the removal of
private paths and host names. Code, comments and tests are in English.

## What is here

| path | what |
|---|---|
| `RESULTS.md`, `RESULTS.zh.md` | the write-up: results, what failed, what is open |
| `src/fgen/` | the generator library: blueprint codec, geometry, layout model and validator, generators (smelting, mining, direct-insertion chains, fluid chains, sites), period solvers (exhaustive and CP-SAT), routing, a headless-server harness (`fgen.sim`), a persistent-world layer (`fgen.world`). No third-party runtime dependency |
| `tests/` | 83 test modules; those needing the game are marked `headless` and skip without the binary |
| `scripts/experiments/` | scripts of experiments 28–29 (unit density, gear bounds, flow model). Kept for reading: they import the judge, which is not published (see below), so most of them do not run from this snapshot |
| `docs/` | design, the task briefs `plan-phase*.md`, the dated direction log `direction.md`, the experiment records `experiments/`, prior-art surveys `research/`, and `VERIFY.md`, the register of game rules that were measured rather than assumed. Index in `docs/README.md` |
| `characterization/`, `compare/` | generated result tables (each `.md` is rendered from the `.jsonl` next to it): rates measured in the game, solver times, variant comparisons |
| `blueprints/` | a sample of the generated blueprint library; the full library is rebuilt by `fgen sweep` and `fgen compare` |
| `world/alpha/` | the tracked state of one small persistent world, as a sample; saves are not included |
| `config/` | map and server settings for the test server, variant files, decision files |
| `docs/USAGE.zh.md` | the former README: every command of the `fgen` CLI |

**Not published: the kernel.** The layout problems of item 3 were worked in a second,
smaller tree, called `fgen-kernel` (earlier `fgen-local`) in the documents: a judge that
builds a submitted layout in the game and measures it, the task definitions with their
budgets and ledgers, the solver programs and their best layouts. That task set is still
in use for experiments in the private follow-up project, where design agents must not be
able to find the answers, so the judge, the tasks and the submitted layouts stay private.
What is published about them is the record: the rules of each task, the models, the
bounds and the measured numbers, in `RESULTS.md` and `docs/`. Paths that begin with
`fgen-kernel/` point into that tree.

Left out on purpose: the Factorio binary and its data, all save files, the bulk of the
machine-written process data (per-entity flow pages, exam pools), downloaded community
blueprints that the surveys refer to, and agent session configuration. Where a document
mentions a branch name or a commit hash, it refers to the private history, which is not
published.

## Results at a glance

Area is the bounding box in tiles. An answer is reported as an interval
[lower bound valid for any layout, best layout measured in the game]. "Smallest within a
family of shapes" is never reported as "smallest".

| problem (full belt in, pure output) | rate /s | interval | note |
|---|---|---|---|
| iron gear wheel | 15 | [232, 312] | bound by derivation; 312 measured at 14.870 (pass line 14.85) |
| electronic circuit, yellow belt, hand size 1 | 15 | [303, 528] | 528 is minimal in the row-stack family, exhaustively |
| electronic circuit, red belt parts, hand size 2 | 15 | [—, 450] | hand-designed block, measured 15.000 |
| electronic circuit | 8 | [169, 286] | needed "the feed belt may bend once" |
| iron plate from stone furnaces | 15 | [—, 420] | 482 → 468 → 440 → 420 over four designs; only family-level bounds |
| automation science pack | 1.5 | [129, 180] | area ≈ 15 × machines + 30; row-stack minimum by search |
| logistic science pack | 0.75 | [120, 240] | first build hit the rate; not challenged |

The main qualitative results: whole-grid formalisation stops at about four machines, and
past that the agent supplies a shape assumption by hand; a solver's best use on this
line was to refute the designer's model, not to produce answers; game mechanisms that
the model does not contain can only be added from measurement, and each one that was
missing showed up as a layout that the game rejected or that someone else beat.

## Running it

Requirements: Linux, [uv](https://docs.astral.sh/uv/), Python 3.12+.

```sh
uv sync
uv run --extra solver pytest -m "not slow and not headless"   # no game needed
uv run fgen gen smelting --rate 7.5                           # ASCII drawing, port contract, blueprint string
uv run --extra solver fgen gen direct-chain --recipe electronic-circuit --rate 2

```

OR-Tools is an optional dependency (`--extra solver`); a plain `uv run` removes it again.

### Bring your own Factorio

Nothing from Factorio is distributed here except a table of prototype numbers (sizes,
speeds, recipes) extracted from the game's own `--dump-data` output, in
`src/fgen/data/seed/`. Anything that measures in the game needs a **Factorio headless
server, version 2.1.23**, which you must obtain yourself under Wube's terms:

```sh
export FACTORIO_DIR=~/factorio      # where the headless server is, or will be, unpacked
bin/headless.sh install             # downloads the headless build from factorio.com
bin/headless.sh dump                # writes the data dump that scripts/extract_seed.py reads
uv run --extra solver pytest -m headless
```

The mod set (`FGEN_MODS`) defaults to base + space-age + quality + elevated-rails +
recycler; the Space Age mods are paid content and come with your own copy of the game. The
layout problems of item 3 use the base game only. One server instance at a time; tests and scripts stop
the one they started. The heavy solver runs have no memory cap of their own: an
unbounded search once exhausted memory and swap and took the machine down, so run them under a limit
(`prlimit --as`, a cgroup, or similar).

## Licence

Code (everything under `src/`, `tests/`, `scripts/`, `bin/`, `config/`) is under the MIT licence, see `LICENSE`. Documents, result
tables and generated layouts (`*.md`, `docs/`, `characterization/`, `compare/`,
`blueprints/`, `world/`) are under CC BY 4.0, see
`LICENSE-docs`.

Factorio is a trademark of Wube Software; this project is not affiliated with or
endorsed by Wube. Three test fixtures are blueprint strings copied from the MIT-licensed
[redruin1/factorio-draftsman](https://github.com/redruin1/factorio-draftsman) (see
`tests/fixtures/SOURCES.txt`). Community designs discussed in `docs/research/` belong to their
authors and are cited there, not reproduced.
