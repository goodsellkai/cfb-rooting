---
paths:
  - ".github/workflows/**"
  - "src/cfbroot/track.py"
---

# Builds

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
- **The model's record is private.** Each full build runs `cfbroot.track` into
  a private repository (`TRACK_TOKEN` secret, `TRACK_REPO` variable, default
  `goodsellkai/cfbroot-tracking`): every game's last chance before kickoff,
  its score, and each build's odds table. Nothing on the site reads or links
  it, and Kai asked that it stay that way. Without the token the build skips it.
