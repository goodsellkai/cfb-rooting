---
paths:
  - "src/cfbroot/lean.py"
  - "src/cfbroot/selection.py"
  - "src/cfbroot/backtest.py"
  - "src/cfbroot/sim/sample.py"
  - "src/cfbroot/sim/kernels.py"
---

# The committee's ranking

- **The projected CFP ranking is not simulated.** `committee_now()` rates the
  real results through the last finished week with the same weekly system and
  committee model a sample season uses, with no committee noise, so it is one
  fixed answer. Its "if the season ended today" field gives the automatic
  bids to the current conference leaders. Once the committee publishes, the
  rankings page shows its top 25 instead (`state.polls["cfp"]`), and the
  field is picked from that order, the model's below it. That lasts until a
  week of games has finished after it. From then until the next ranking the
  page is that next ranking as the model expects it, with each team's move
  from the last one (Kai asked for the switch, with as little text as
  possible); `projection["since"]` is what says so, and a republish copies it.
  It goes on past the title games: once every one is played the projection
  is the last ranking (`final`), with champions for leaders, until the
  committee publishes it. `lean.seen_week()` is the last finished week for
  all of this, since `current_week()` jumps to Army-Navy's once the regular
  season ends.
- **The simulation reads the committee's ranking, and moves it a week at a
  time.** `lean.py` turns the latest one into a gap per team, the rating of
  the team the model has at the committee's place less the team's own. Each
  ranking after it is the one before moved by that week's results
  (`lean.update()`): a team keeps `KEEP` of its gap and takes a share of its
  rating change by its kind of week (`TAKE_QUIET` for a win over an unranked
  team or a bye, `TAKE_RANKED_WIN`, `TAKE_LOSS`), with `STEP_SD`,
  `STEP_SD_RANKED_WIN` or `STEP_SD_LOSS` of noise. A ranked win had the loss's
  0.08 until Kai saw Washington jump from 24th to 12th after beating Oregon
  (2026-11-29); at 0.04 the spread of those jumps matches the committee's. The kernel, a sample season and `committee_now()`
  all chain it the same way (`sample._chain`). The kernel fits the model's
  rating for each week in between with stacked weekly systems
  (`WeeklySystems`), and for the last week before the title games uses the
  selection-day fit without them, so with one ranking to go it costs about
  6% and each fitted week about 25% more. Kai asked for this on 2026-11-28:
  rating each week afresh and adding back a share of the gap moved teams that
  kept winning several places for no reason (BYU up seven with everyone ahead
  of it winning). The committee swaps two neighbours that both won 11% of
  the time; the old way did 36%, this does 24%. A head to head result the
  committee had seen and ranked against is not swapped again (`Lean.kept`,
  `h2h_skip`). Championship week (`Lean.holds`): a team in no title game
  keeps its place, the teams in one move by what the game did to their
  ratings plus `TITLE_GAME_SD`, 0.05 rather than the 0.06 to 0.10 the odds
  like best, because Kai found title game losers dropping too far
  (2026-11-28): at 0.10 one dropped eight places or more 3% of the time and
  moved up 8%, where the committee's losers dropped a median of one place
  and never rose. On average the committee drops them further than this
  does, mostly a team upset by a lower-ranked one, which it puts behind the
  winner in 8 of 10; that was left alone, since a title game loss counting
  a quarter (`CCG_LOSS_SHARE`) is Kai's call. Once the last ranking is out (`Lean.final`)
  its order stands. A ranking numbered past the week being played has seen
  games the state has not, so the run that values last week's games takes
  the ranking before it; the loader keeps every published ranking in
  `state.cfp_polls`, and a sample season shows each as the committee's.
  `backtest` empties `cfp_polls`, since it checks the model alone. A new
  ranking needs a full build; a republish only copies the projection.
  `python -m cfbroot.lean` measures it all.
- **Once the committee ranks, it is the only ranking shown.** `pollRank()` in
  app.js and the share line in `pages.py` fall back to the AP poll only
  before the committee's first ranking. Liberty showed as 21, its AP rank,
  with no committee ranking on 2026-11-28.
