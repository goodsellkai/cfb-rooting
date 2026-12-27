---
paths:
  - "src/cfbroot/web/**"
---

# The pages

- **Every published number passes a guard.** `export.py` refuses to publish if the
  playoff probabilities do not add up to the field size.
- **Payload size is deliberate.** `GAME_KEYS`, `SWING_KEYS`, `SWING_METRICS` and
  `_clean()` exist to keep a team's JSON near 150 KB gzipped. The bracket rounds
  are still simulated and in the league table, but no page switches the guide
  to them, so their per-game swings are left out until the playoff is seeded,
  when the rounds are the measures and few games are left to carry them. `_clean()` also turns NaN into
  null, and keeps a chance too small for six places at 1e-6 rather than zero;
  anything added to a payload must go through it.
- **Zero means never.** A chance that rounds to nothing shows as `<0.01%`. Only
  conference title and title game odds show `0.00%`, and only when no simulated
  season produced it (Kai's rule): `pct(x, d, zero)` and `pctOf()` in app.js,
  `_pct(x, digits, zero)` in pages.py. Once the
  field is seeded the bracket's rounds do too, since a team that lost is out.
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
- **The front page and `/this-week/` go out after the team pages.** They rank
  the week's games by the playoff places each is expected to move, which is
  gathered from every team's guide as the loop writes it (`pages.Stakes`). Each
  simulated season fills the same twelve places, so the swings over all teams
  sum to zero and half their absolute sum is the share of the field that
  changes hands; times 2p(1-p), a lopsided game counts for less than a toss-up.
- **The sitemap is read off the disk.** `export.page_urls()` lists every
  `index.html` the build wrote, at the end of `write_front()`, which the full
  build and the republish both run. A new kind of page needs no sitemap edit,
  and one the build skipped is not listed. The methodology carries no
  `lastmod`, since its text does not change with each build.
- **Every page has the strip of links under the masthead.** `pages.subnav()`
  fills `<!--SUBNAV-->` through `load_template()` in the build and `_shell()` in
  the local app, so a new conference appears without editing the template.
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
- **`pages.py` only reads nine things off a season** (the ninth is `post`) and nine off a team, which
  is what makes the republish possible. `tests/test_republish.py` pins that list.
  Reading something new there means adding it to `republish.Season` too, or the
  republished page quietly loses a sentence.
