---
paths:
  - "src/cfbroot/web/static/**"
---

# Live scores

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
