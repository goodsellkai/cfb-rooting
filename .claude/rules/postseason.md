---
paths:
  - "src/cfbroot/web/post.py"
  - "src/cfbroot/data/bracket.py"
  - "src/cfbroot/data/espn_season.py"
  - "tests/test_postseason.py"
---

# Bowls and the playoff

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
