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

### Things worth knowing before changing them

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
- **Every published number passes a guard.** `export.py` refuses to publish if the
  playoff probabilities do not add up to the field size.
- **Payload size is deliberate.** `GAME_KEYS`, `SWING_KEYS`, `SWING_METRICS` and
  `_clean()` exist to keep a team's JSON near 150 KB gzipped. The bracket rounds
  are still simulated and in the league table, but no page switches the guide
  to them, so their per-game swings are left out. `_clean()` also turns NaN into
  null, and keeps a chance too small for six places at 1e-6 rather than zero;
  anything added to a payload must go through it.
- **Zero means never.** A chance that rounds to nothing shows as `<0.01%`. Only
  conference title and title game odds show `0.00%`, and only when no simulated
  season produced it (Kai's rule): `pct(x, d, zero)` and `pctOf()` in app.js,
  `_pct(x, digits, zero)` in pages.py.
- **Six wins is a measure like the rest** (`M_SIX`, every regular-season win
  counted), so the band, the guide and the record chart treat it as they
  treat the playoff. Kai named it for the wins rather than a bowl, since a
  five-win team can still get a bowl.
- **Data files are named for the team, not its index.** Indices only mean
  something within one build, and a page open across a rebuild would ask for a
  file that no longer exists.
- **A template or stylesheet change does not need a simulation.** `republish.py`
  reads the live site instead: `data/state.json` carries the season and every
  finished game, and any team's file carries the whole league's table, which is
  everything `pages.py` reads. It writes the pages again from current code and
  copies the numbers through. Twenty seconds against seventy-five minutes, and
  the `Republish site` workflow is manual only. Two things to respect: it shares
  the `pages` concurrency group with the full build, because reading the data
  tree mid-deploy would mix two builds; and published numbers are rounded to six
  decimals, so a figure on a display boundary can land a hundredth of a point
  either way of a fresh build. A model change still goes through `export`.
- **Live scores never touch the build.** The browser reads ESPN's scoreboard
  itself, paused in a hidden tab. `liveOf()` turns ESPN's home and away to
  match the build's, which can differ at a neutral site. The clock is built
  from ESPN's period and clock fields, not its summary line. A live game's win
  chance is the random-walk model of a score (Stern, 1994) on the build's own
  pregame chance and measured `sigma`, so at kickoff it equals the build's.
  "Odds with today's results" moves the build's number to what the
  simulations gave with each game finished since the build, and adds those
  moves as log-odds. Adding the changes themselves ran Ohio State below zero
  after its loss on 21 November 2026 and showed "<0.01%" for about 1%. Games
  still on do not count until they end (Kai asked for that). It is an
  estimate, and the next build replaces it. A finished game also counts at
  once in every record on the page and in projected wins (`recordOf`,
  `projectedWins`), so a record never disagrees with the season row's W or L.
  A week's clinching scenarios hide once a game they name is over
  (`retireScenarios`, which reads the `data-games` on each `.recipe`). Pages
  of words run the same loop: the This week list and a conference's games
  show the score where the kickoff was (`renderKickScores`, `data-game` on
  each `time.kick`). The scoreboard is the whole of FBS, about 80 KB, so it
  is asked every fifteen seconds only while a game the page cares about is
  on, once a minute while other games are, and every three minutes otherwise.
- **The front page and `/this-week/` go out after the team pages.** They rank
  the week's games by the playoff places each is expected to move, which is
  gathered from every team's guide as the loop writes it (`pages.Stakes`). Each
  simulated season fills the same twelve places, so the swings over all teams
  sum to zero and half their absolute sum is the share of the field that
  changes hands; times 2p(1-p), a lopsided game counts for less than a toss-up.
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
- **The sitemap is read off the disk.** `export.page_urls()` lists every
  `index.html` the build wrote, at the end of `write_front()`, which the full
  build and the republish both run. A new kind of page needs no sitemap edit,
  and one the build skipped is not listed. The methodology carries no
  `lastmod`, since its text does not change with each build.
- **Every page has the strip of links under the masthead.** `pages.subnav()`
  fills `<!--SUBNAV-->` through `load_template()` in the build and `_shell()` in
  the local app, so a new conference appears without editing the template.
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
- **After selection Sunday the site is about the postseason.** The loader
  reads ESPN's postseason scoreboard (`espn_season.postseason`, every bowl and
  playoff game in its week 1) into `state.postseason`, with each bowl by its
  own name rather than its sponsor's (`bowl_name`). `data/bracket.py` reads the
  twelve seeds off the first-round games and the byes, numbers the eleven
  games as the kernel plays them, and places each ESPN game in that bracket.
  With the seeds known the kernel plays that field (`fix_seeds`) and keeps
  every playoff result (`slot_won`); a playoff game with both teams set is a
  column like any game left (`cfp_open`), and who meets whom by seed and round
  is tallied (`h_meet`, `h_beat`, `LeagueResults.path_meet`). `before_week()`
  drops the postseason, since the bracket came from the results it sets aside.
  `app.post_payload` puts it all in state.json as `post`: every game with its
  chance and the model's margin, each seed's odds by round and the meetings.
  Bowls are not simulated; nothing in the playoff turns on them. Every page
  reads `post` (`web/post.py`), so a republish writes the postseason pages
  too, and `post.seeded()` is the switch: the front page leads with the
  bracket and the title odds, `/playoff/` and `/bowls/` exist, the strip of
  links leads with them, This week lists the next week of games, a
  conference page lists its teams' games and a team page is about what it has
  left. A playoff team keeps the guide, measured by the bracket's rounds and
  rooting over the playoff games; a bowl team, a team out of the playoff and
  a team whose season is over get a card in the band instead of the bars
  (`postCardHTML`, `body.nopath`). In the bracket each game is a box of
  everyone who could still win it, a strip of their colours sized by their
  chance. Each bowl and playoff game with both teams known has its own page
  at `/bowls/<bowl>/` (a first-round game goes by its teams), written as
  the searches for a game ask, "X vs Y prediction", and linked from every
  list it is in (`game_slug`, `matchup_body`), with a share card of the two
  teams in their colours (`cards.draw_game`). Records count the title game
  and the postseason. ESPN's default
  scoreboard is every bowl at once in December, about 560 KB, so the page
  asks for today's date instead (`scoreboardURLs`). Before the field is set
  none of this shows. Names already taken elsewhere in the stylesheet bit
  twice here (`.bracket` is the simulator's, `.gt` and `.tm` too), hence
  `.cfpb`, `.gteams` and `.gtm`.
- **Once the committee ranks, it is the only ranking shown.** `pollRank()` in
  app.js and the share line in `pages.py` fall back to the AP poll only
  before the committee's first ranking. Liberty showed as 21, its AP rank,
  with no committee ranking on 2026-11-28.
- **A game-day run starts the next one itself.** GitHub starts only a few of
  the half-hourly Saturday runs `pages.yml` asks for, and on 21 November 2026
  the noon games' results sat off the site for two hours between runs. So a
  run that stops on its Saturday budget dispatches the next (`actions:
  write`), until 2am Central on Sunday; it queues behind the running one in
  the `pages` group.
- **Sunday has a build after the AP poll, Tuesday one after the committee's.**
  The AP's is shown and never used; it lands on Sunday afternoon, so
  `pages.yml` runs at 5pm and 6pm Central on Sundays to put it on the site.
  The loader looks for the newest poll from one week past the current one,
  since the poll after a week's games carries the next week's number.
- **Titles and questions are worded as the searches that reach the site are.**
  Search Console on 2026-11-10 had "[team] playoff odds" at position 40 to 65,
  behind the sportsbooks, and "[team] chances of making playoffs", "can X make
  the playoffs" and tiebreaker searches at 6 to 9. On 2026-11-24 most of a
  team page's impressions were questions ("can oklahoma still make the
  playoffs", "does arizona have a chance to make the playoffs") with a click
  rate of 1 to 2% at position 7. So a team's title asks "Can X make the
  playoffs?", with "still" from week `STILL_WEEK`, and never carries a
  percentage, which Google can show for days after it moves. A conference's
  title opens on "championship game scenarios", and the questions include
  bowl eligibility and national championship odds. The week in a title comes
  from the state at build time, like every number.
- **Sim a season has an address of its own, `/season-simulator/`,** so a search
  can land on it. `pages.simulator_shell` turns the template into the app
  opened on that view (`window.CFBROOT_TAB = "season"`, `SIM_PAGE` in app.js),
  with an h1 over the player and a written section under it
  (`<!--SEASONHEAD-->`, `<!--SEASONWRITEUP-->`, which `export.render` empties on
  every other page). The tab is a link there: the app's pages still switch in
  place, written pages follow it. The simulator's page keeps its address and
  title when a team is picked, does not save the tab, and its Rooting guide tab
  goes to the front page.
- **Google Analytics is off until a build is given an id.** `CFBROOT_GA_ID`,
  from the repository variable `GA_ID`, puts the tag in every head and lets
  Google's origins through the Content-Security-Policy; without it neither
  is written. Cookies are denied by default in the EU, the UK and Switzerland
  (`GA_NO_COOKIES`), which is why there is no consent banner. `/privacy/` says
  what is collected and mentions Google only while the tag is on. Analytics
  counts a page view when the address changes, so app.js loads a team's
  title before it changes the address, and the front page holds its own view
  while it brings back a saved team (`CFBROOT_HELD`, `releaseView()`), so a
  visit counts once, as the team's page. `track()` sends `pick_team`,
  `switch_measure`, `share`, `open_tab` and `new_season`. Any page opened with
  `?me` stops that browser being counted; `?me=off` undoes it.
- **Every page points at the basketball guide** (Kai asked, 2026-11-27, to carry
  the football traffic over as the season ends). The CBB Rooting Guide is a
  separate repository and Pages project at `cbb.cfbroot.com`
  (`pages.CBB_URL`). The subnav opens with College basketball, the front page
  has a line about it (`.xsport`), and `cbbBit()` in app.js adds the same
  school's NCAA tournament chance to a team's line in the band, read from
  `cbb.cfbroot.com/data/summary.json` and matched by the ESPN team id in the
  logo's address. The security policy's `connect-src` lets that one origin
  through. Each click over is the `open_cbb` event, with where it was.
- **The model's record is private.** Each full build runs `cfbroot.track` into
  a private repository (`TRACK_TOKEN` secret, `TRACK_REPO` variable, default
  `goodsellkai/cfbroot-tracking`): every game's last chance before kickoff,
  its score, and each build's odds table. Nothing on the site reads or links
  it, and Kai asked that it stay that way. Without the token the build skips it.
- **`pages.py` only reads nine things off a season** (the ninth is `post`) and nine off a team, which
  is what makes the republish possible. `tests/test_republish.py` pins that list.
  Reading something new there means adding it to `republish.Season` too, or the
  republished page quietly loses a sentence.

## Conventions

- **Commits**: author Kai Goodsell <goodsellkai@gmail.com>, and no Claude
  co-author trailer. Push with
  `git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push`.
- **Writing**: plain and short, in READMEs, comments, commit messages and UI
  text. No em dashes, no "comprehensive", no "seamlessly", no stock AI phrasing.
  Comments explain why, not what, and never over-explain. Site text is direct
  and a little formal, without hedges ("the games that move the odds most",
  not "by more than the simulations can put down to chance"), and it does not
  describe what the reader can already see on the page.
- **Tests and checks** run with a few thousand seasons, not millions. Do not
  benchmark unless asked.
- **Dev servers** go through `preview_start` and `.claude/launch.json`, never a
  backgrounded Bash process.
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
