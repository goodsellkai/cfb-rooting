---
paths:
  - "src/cfbroot/sim/**"
  - "src/cfbroot/data/**"
  - "src/cfbroot/massey.py"
  - "src/cfbroot/model.py"
  - "src/cfbroot/config.py"
---

# The simulation

- **One simulation serves every team.** Conditioning on a game's result is a
  slice of counts already collected, not a second run, which is why a guide is
  instant and why `cond_counts` is shaped `(games, metrics, teams)`.
- **Ratings are carried forward between FPI updates.** FPI publishes daily, so a
  Saturday result is not in it until Sunday. `carry_ratings()` moves both teams
  by the share of the surprise FPI itself would move them. Without it a team that
  just won is simulated at the strength it had on Friday.
- **A second, smaller run values games already played.** `before_week()` sets the
  latest week's results aside and `run_replay()` simulates from there, so a
  finished game gets the same two numbers an upcoming one has. Older weeks are
  not replayed; with Include played on, the page shows their scores only.
- **A set title game is a game to root for.** Once both sides are known,
  `kernel_inputs()` gives it a win chance and its conference's name
  (`ccg_open`, `ccg_games`), and the kernel records its result as one more
  column after the regular games, so it gets a guide row, a slate place and a
  stake like any other. `default_week` counts it, so championship week is a
  week of its own, and `before_week()` sets it aside once played. That week
  the front page and This week rank games by playoff spots and first-round
  byes together (`Stakes.week(byes=True)`): the SEC and ACC games of 2026
  moved byes and almost no spots, and ranked by spots alone they looked
  like nothing.
- **The kernel is compiled and cached by source hash.** Editing anything under
  `sim/` invalidates it and costs a minute and a half on the next run.
- **What a team needs comes from three tallies.** Its own games' two results
  are already in its guide. The kernel also keeps every measure by
  regular-season win total (`h_rec`), and `run_league()` splits the seasons by
  the team's title game (won, lost, not in it) and counts each conference's
  title game pairings. A team's JSON carries `by_record` and `title_game`;
  `state.json` carries `ccg_pairs` and `projection`, which is what lets a
  republish write the conference and ranking pages again. The game named as
  deciding the most is the one that spreads the odds furthest, the gap
  between its results times the square root of p(1-p), so a contender's is a
  hard game it has to win rather than the easy one whose upset would hurt
  most; the square root keeps a coin flip that barely moves the odds from
  outranking it (Kai found 2p(1-p) leaned on likelihood too much). A team opens on the
  race it is in (`fitMetric()` in app.js), not on a measure stuck at 0 or 100.
- **Six wins is a measure like the rest** (`M_SIX`, every regular-season win
  counted), so the band, the guide and the record chart treat it as they
  treat the playoff. Kai named it for the wins rather than a bowl, since a
  five-win team can still get a bowl.
