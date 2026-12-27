---
paths:
  - "src/cfbroot/web/clinch.py"
  - "src/cfbroot/data/conference_rules.py"
  - "tests/test_clinch.py"
  - "tests/test_tiebreakers.py"
---

# Conference races and clinching

- **A team two tied teams finish ahead of is out for both spots** in the SEC,
  Big Ten and MAC (`ELIMINATE` in conference_rules, "eliminated from
  contention" in the SEC and Big Ten policies): when a step leaves two or more
  level at the top, every team below them is out, and does not come back for
  the second spot. The kernel (`elim` in `_order_conference`) and clinch.py
  (`_pick` returns the teams put out with each winner) both carry it. Without
  it, on 2026-11-28 the page said Indiana only had to win: in the four-way
  tie at 7-2, UCLA came back for the second spot and made a three-team tie
  Indiana won, where the Big Ten sends Oregon and Iowa.
- **Clinching is worked out from the results, not simulated.** `web/clinch.py`
  plays the games left out against each conference's real tiebreakers, a port
  of `kernels._break_tie` that `tests/test_clinch.py` checks against the kernel.
  A team has clinched when it is in however they go and is out when it is in
  under none of them. A step the results cannot settle (the last rating step,
  the Big 12's total wins) could go any way, so no claim rests on it. A search
  past `MAX_NODES` makes no claim either, except that a week's scenario
  that runs out is asked again with `MAX_WEEK_NODES`, since a way to
  clinch left out is one a reader misses. A week small enough
  (`MAX_SCENARIO_GAMES`) is played whole, not just the games of teams that
  can catch the team: a game between two teams out of reach can still
  settle a tie on common opponents, which is how Ohio State's clinching
  scenario before rivalry week 2026 (Maryland and Rutgers winning) was
  missed. For the same reason `_help` plays every game left while there are
  few, and counts the teams already level with it as well as those catching
  up. `_cover` turns the outcomes that do it into the fewest conditions that
  say exactly those outcomes: every one as broad as it can be, and none that
  the others already cover (the greedy cover once listed "Purdue and
  Washington" beside the two ways that already said it). It folds a table of
  the outcomes once per set of games, so a whole week takes well under a
  second. A tie that can go either way is worked out the same way
  (`_tie_ways`), with the outcomes that cannot reach the tie left free, so
  its condition names only what decides it. `Race.path()` says what each final
  record takes, with the results spelled out once few enough games are in play
  (`MAX_HELP_GAMES`). "In if no more than one of these finishes 7-2 or better"
  is only the sure thing, so each row also says what happens past it
  (`Race._beyond`): tiebreakers can still put the team in, or it is out. Once
  few enough teams can reach a finish (`MAX_TIE_TEAMS`), `Race._ties` works out
  each tie by name instead: who is level, in or out, and on which step. The conference page draws it as a grid, with
  every record a team can finish with folded under its row (`_clinch_rows`, shared with the team's panel). A week that
  can settle a team is drawn as results to look for (`pages._recipe`): what every way needs said once, then a dashed
  box of the ones any one of which finishes it (Kai asked for the factoring). `pages._gather` says ways together where
  it can: every two of a few results as "any two of" (only where that is exactly true; a result and its opposite are
  never two of a kind), and ways the same but for one result as what they share plus "one of". `Race.out_this_week()`
  is the same for a team the week can put out, and uses the same `_cover`. A team's page
  writes it into the written section, and `placeClinch()` in app.js moves it up
  beside the team's season; a team that is in, is out or has no race gets no
  panel, and only a clinched team gets a question. `state.json` carries
  `conf_status` for the team line; a republish works it out again. Army-Navy is
  in ESPN's data as a conference game, and `counts_in_standings()` takes it out,
  in the simulation too.
