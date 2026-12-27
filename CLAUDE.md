# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Monte Carlo college football playoff simulator. It plays the rest of the season
2.5 million times and tells a fan which games to root for, published as a static
site at https://cfbroot.com. There is no server at runtime: a GitHub Actions build
simulates the season, writes HTML and JSON, and uploads it to Cloudflare Pages.

## Commands

```bash
pip install -e .                      # the package, editable
pytest -q                             # the whole suite, about a minute
pytest tests/test_selection.py -q     # one file
pytest -q -k tiebreak                 # one pattern
cfbroot serve --sims 100000          # local app on 127.0.0.1:8000, quick to start
cfbroot export --out site --sims 50000   # a static build, small
cfbroot republish --out site             # the pages again, numbers as published
cfbroot guide --team "Texas Tech"     # a rooting guide in the terminal
cfbroot massey --top 25               # the model's ratings
cfbroot refresh                       # re-pull scores and ratings into the cache
python -m cfbroot.track report <dir>  # the model's record, from a clone of the tracking repo
```

Calibration modules print the numbers that are hard-coded in `config.py`, and are
how those numbers are justified. They are slow and hit ESPN:

```bash
python -m cfbroot.spread        # sigma and the rating-error curve
python -m cfbroot.carry         # carry_gain and carry_offset
python -m cfbroot.calibration   # home field, against closing lines
python -m cfbroot.backtest      # the model against real committee polls
python -m cfbroot.lean          # LEAN_SHARE and LEAN_SD, the committee's ranking carried in
python -m cfbroot.preseason     # AP_PRIOR_*, the preseason poll in a sample season's early rankings
```

Environment: `CFBROOT_SIMS`, `CFBROOT_REPLAY_SIMS`, `CFBROOT_SAMPLES`,
`CFBROOT_SITE_URL` steer a build. `CFBD_API_KEY` in `.env` is only a fallback
source; ESPN is primary and needs no key.

### In a cloud session

A cloud session starts from a fresh Linux checkout: no virtualenv, no cached
simulator, no `.env`, and the hooks in `.claude/settings.json` do not run.

```bash
pip install -e . pytest
```

The first test run compiles the simulator, which takes a minute or two. On Kai's
Windows laptop the interpreter is `.venv/Scripts/python.exe` instead of `python`.

Builds read `site.api.espn.com`, `site.web.api.espn.com` and
`sports.core.api.espn.com`, logos come from `a.espncdn.com`, and a republish
reads `cfbroot.com`. If one is blocked, say which and stop rather than working
around it.

## Architecture

Data in, simulations in the middle, a static site out.

**`data/`** turns ESPN's scoreboard and power index into a `SeasonState`: teams,
conferences, games, ratings. `loader.py` is the entry point and the only place
that fetches. `season.py` builds the state and holds `kernel_inputs()`, which
flattens everything into numpy arrays once so the kernel never touches Python
objects. `conference_rules.py` encodes each league's real tiebreakers as step
codes. `cache.py` keeps responses on disk and falls back to a stale copy rather
than failing a build. ESPN lists a title game before both teams are known, with
the open side as "TBD" and a negative id; `build_season` drops it
(`unset_side`), since the simulation plays that title game from the standings.
Kept, it was an extra game against an FCS team named TBD, which New Mexico and
UTSA carried on 28 November 2026 as an 11-2 record.

**`sim/`** is the engine. `kernels.py` is numba, compiled once and cached, and
runs every simulated season in parallel: play the games, rate the teams, order
the conferences, fill the bracket. `engine.py` wraps it and returns
`LeagueResults`, one simulation that serves every team. `leverage.py` slices that
per team and turns it into a rooting guide, with Wilson intervals, Newcombe
differences and a false discovery rate correction over the whole slate.
`sample.py` replays a single season in full for the Sim a season tab.

**Rating and selection.** `massey.py` fits a probit power rating plus a Bayesian
win-loss correction to each simulated season, the same way the real one would be
rated. `selection.py` models the committee on top of that rating: its own noise,
best-win and worst-loss boosts, a head-to-head rule, a title-game jump, then the
2026 field rules (four power champions, the best other champion, Notre Dame if
top 12, at-large for the rest). A conference title game loss counts for a
quarter of a regular-season loss (`CCG_LOSS_SHARE` in `config.py`, Kai's
choice rather than a measured value): the loser's rating moves that share of
the way from the fit without the title game toward the fit with it, never
up, in the kernel, in `sample.py` and in `massey.rate_selection_day()` alike.

**`web/`** has two faces that share everything underneath. `app.py` is a FastAPI
dev server. `export.py` writes the same thing as files, and is what runs in CI.
`pages.py` builds every page's head and body as strings, including the written
section that stays on screen after the app loads and is what crawlers read.
`static/app.js` and `static/season.js` are vanilla JavaScript, no build step.

### Rules that hold everywhere

- `kernels.py` and `sample.py` play the same rules twice. A rule changed in one
  changes in the other.
- Anything added to a payload goes through `_clean()`, and `export.py` refuses
  to publish if the playoff probabilities do not add up to the field size.
- Editing anything under `sim/` recompiles the kernel, about a minute and a half.
- A template, stylesheet or script change needs a republish, not a simulation.
  A model change needs the full build.
- Stylesheet class names are global and several short ones are taken (`.bracket`,
  `.gt`, `.tm`, `.more`). Search `app.css` before naming anything new.
- The model's record is private: nothing on the site reads or links it.

### Notes by topic

Each file says why the code is the way it is, with the bug or the request behind
it. Read the one for the part you are changing before you change it.

| Changing | Read |
|---|---|
| The simulation, ratings, loading a season | `.claude/rules/simulation.md` |
| The committee's ranking, selection, `lean.py` | `.claude/rules/committee.md` |
| Tiebreakers, title races, clinching | `.claude/rules/clinching.md` |
| Bowls, the bracket, the playoff pages | `.claude/rules/postseason.md` |
| Pages, titles, payloads, analytics, republishing | `.claude/rules/site.md` |
| Live scores in the browser | `.claude/rules/live-scores.md` |
| Workflows, build times, the tracking record | `.claude/rules/builds.md` |

## Conventions

- **Shipping**: `main` is what the scheduled builds publish, so nothing goes
  straight to it. Work on a branch, open a pull request, and Kai decides when
  it merges. The `publish` skill has the steps.
- **Commits**: author Kai Goodsell <goodsellkai@gmail.com>, and no Claude
  co-author trailer. The `authorship` check on a pull request says if one
  slipped through.
- **Writing**: plain and short, in READMEs, comments, commit messages and UI
  text. No em dashes, no "comprehensive", no "seamlessly", no stock AI phrasing.
  Comments explain why, not what, and never over-explain. Site text is direct
  and a little formal, without hedges ("the games that move the odds most",
  not "by more than the simulations can put down to chance"), and it does not
  describe what the reader can already see on the page.
- **Tests and checks** run with a few thousand seasons, not millions. Do not
  benchmark unless asked.
- **Dev servers** on Kai's laptop go through `preview_start` and
  `.claude/launch.json`, never a backgrounded Bash process. Anywhere else, use
  the `verify-site` skill's `check_pages.py`, which serves and stops by itself.
- **Model parameters** live in `config.py` and are measured, not guessed. Each
  one names the module that produces it. Changing one means re-running that
  module and reporting what moved.
- **The site already has a look**: the picked team's colour across the band,
  with one of the header photos greyed and blended into it; one self-hosted
  typeface (Archivo, condensed for numbers, normal for prose); and yellow, the
  first-down line, used only for the side to root for and the measure chosen
  (the logo is a yellow ball on the turf green). Each game is one row led by
  the side to root for, with the other side under it marked @ or vs.
  Keep it unless Kai asks for a redesign. Several installed design skills will
  offer to replace it.
- **Data pages show charts, not sentences** (Kai's call, 2026-10-27). The
  site green (`--chart`) is for amounts and `--up`/`--down` for a game's two
  results. The band is one bar chart of the measures, its labels drawn as
  buttons since each bar switches the guide; a team's games are dumbbells on a
  shared scale, zoomed to the stretch the results sit in; every final record
  the team reaches gets a column, its odds above the line and how often below,
  so even losing out has a number (six wins, which the record settles, and a
  chance under 0.01% get how often alone); the slate is a tornado, each side's change
  from a centre line every game shares. A heading can be a sentence; a number
  the chart already shows should not be repeated in words.
