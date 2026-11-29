"""The committee's own ranking, carried into the simulation.

Once the committee has published a ranking, its next one is that ranking moved
by the week's results, not a fresh look at the season. A team's gap is where
the committee has it against the model, in the model's own units: the rating
of the team the model has at the committee's place, less the team's own. From
one ranking to the next most of the gap lasts, and a team moves by a share of
what its games did to its rating: a little for a win, more for beating a
ranked team, all of it and then some for a loss. Every simulated season chains
those weeks from the committee's latest ranking to selection day.

Run ``python -m cfbroot.lean`` to measure the settings in ``selection``
(KEEP, TAKE_*, STEP_SD*) against the committee's polls since 2014: every run
of one to four rankings, scored on places off the later one, on the odds of
finishing inside the cut lines, and on how often two teams that both won swap
places. ``--last`` measures the step into the last ranking.
"""

from __future__ import annotations

import argparse
import collections
import itertools
from dataclasses import dataclass, field

import numpy as np

from . import massey, selection

DEPTH = 25      # the committee publishes a top 25

# A team's week, as the committee reads it.
QUIET, RANKED_WIN, LOSS = 0, 1, 2


def takes() -> tuple[float, float, float]:
    """How much of a week's rating change each kind of week carries."""
    return (selection.TAKE_QUIET, selection.TAKE_RANKED_WIN, selection.TAKE_LOSS)


def step_sds() -> tuple[float, float, float]:
    """A week's committee noise for each kind of week."""
    return (selection.STEP_SD, selection.STEP_SD_RANKED_WIN, selection.STEP_SD_LOSS)


def gaps(vals: dict, poll: dict) -> dict:
    """Each team's gap at one poll, in rating units.

    ``vals`` is the model's rating with the boosts in, ``poll`` the
    committee's place for the teams it ranked. A team it left out that the
    model has in its top 25 is taken to be 26th, the best it can be. One that
    neither ranks has no gap.
    """
    order = sorted(vals, key=lambda t: -vals[t])
    ladder = [vals[t] for t in order]
    mine = {t: i + 1 for i, t in enumerate(order)}
    out = {}
    for t, v in vals.items():
        if t in poll and poll[t] <= len(ladder):
            out[t] = ladder[poll[t] - 1] - v
        elif mine[t] <= DEPTH < len(ladder):
            out[t] = ladder[DEPTH] - v
        else:
            out[t] = 0.0
    return out


def results(games, lo: int, hi: int) -> list[tuple[int, int]]:
    """(winner, loser) team indices for the regular-season games played in
    weeks ``lo`` to ``hi``."""
    out = []
    for g in games:
        if g["is_ccg"] or g["status"] == 0 or not lo <= g["week"] <= hi:
            continue
        h, a = g["home_idx"], g["away_idx"]
        out.append((h, a) if g["status"] == 1 else (a, h))
    return out


def kinds(played, ranked) -> dict:
    """Each team's week from its results: LOSS if it lost a game, RANKED_WIN
    if it beat a team in ``ranked`` and lost none, and QUIET otherwise, which
    is also a team with no game."""
    out = {}
    for _, lost in played:
        out[lost] = LOSS
    for won, lost in played:
        if out.get(won) != LOSS and lost in ranked:
            out[won] = RANKED_WIN
    return out


def update(base: dict, before: dict, after: dict, kind: dict, rng=None,
           keep: float | None = None, take=None, sd=None) -> dict:
    """The committee's next ranking, as a rating per team.

    ``base`` is each team's rating at the committee's last ranking, its gap
    included; ``before`` is the model's rating then and ``after`` the model's
    now. A team keeps ``keep`` of its gap and takes the share of its rating
    change that its week's kind says, plus that kind's noise when ``rng`` is
    given. The settings default to selection's.
    """
    keep = selection.KEEP if keep is None else keep
    take = takes() if take is None else take
    sd = step_sds() if sd is None else sd
    out = {}
    for t, now in after.items():
        was = before.get(t, now)
        k = kind.get(t, QUIET)
        v = was + keep * (base.get(t, was) - was) + take[k] * (now - was)
        if rng is not None and sd[k] > 0:
            v += sd[k] * rng.normal()
        out[t] = v
    return out


@dataclass
class Lean:
    """What the committee's latest ranking says about a season in progress."""

    week: int | None = None                     # the poll's week, None without one
    gap: dict = field(default_factory=dict)     # team index -> gap
    left: int = 0                               # polls still to come after it
    poll: dict = field(default_factory=dict)    # team index -> the committee's place
    final: bool = False                         # it is the one the field came from
    rated: dict = field(default_factory=dict)   # team index -> the model's rating then
    # (winner, loser) schools of games the committee had seen and still ranked
    # the loser higher; the head to head pass leaves those alone.
    kept: frozenset = frozenset()

    @property
    def holds(self) -> bool:
        """Only the title games are left before the last ranking. The
        committee does not rank the rest again that week, so a team without a
        title game keeps the place it has, and the two teams in each game move
        by what the game does to their ratings."""
        return self.week is not None and self.left == 1 and not self.final

    @property
    def chained(self) -> bool:
        """Selection day comes from this ranking, moved week by week."""
        return self.week is not None and not self.final

    def weeks(self) -> list[int]:
        """The weeks of games between this ranking and the last one before
        the title games, each of which moves the ranking once."""
        if self.week is None or self.final:
            return []
        return list(range(self.week, self.week + self.left - 1))

    def base(self) -> dict:
        """Each team's rating as the committee ranked it: the model's then,
        plus its gap."""
        return {i: v + self.gap.get(i, 0.0) for i, v in self.rated.items()}

    def settle(self, order: list, names: dict) -> list:
        """``order`` with the committee's own top 25 put first, as it ranked
        them. ``names`` turns a team index into whatever ``order`` holds."""
        top = [names[i] for i in sorted(self.poll, key=self.poll.get) if i in names]
        held = set(top)
        return top + [t for t in order if t not in held]

    def sd(self, base: float) -> float:
        """The committee noise drawn once for a season, which is only there
        before the committee has ranked anyone: after that every week has its
        own. ``base`` is the setting without a poll."""
        return base if self.week is None else 0.0

    def title_sd(self, base: float) -> float:
        """What a title game adds to a team's noise. ``base`` scales it, so a
        caller that switched the committee noise off keeps it off."""
        if self.week is None or self.final or selection.COMMITTEE_SD <= 0:
            return 0.0
        return base * selection.TITLE_GAME_SD / selection.COMMITTEE_SD


def seen_week(state) -> int:
    """The last week whose games are all in, as the committee counts them.

    A game after selection, Army-Navy, does not hold it back, and the title
    games' week counts once every one of them has been played.
    """
    cut = massey.selection_week(state)
    pending = [g["week"] for g in state.games
               if g["status"] == 0 and not g["is_ccg"]
               and (cut is None or g["week"] < cut)]
    if pending or cut is None:
        return (min(pending) if pending else state.current_week()) - 1
    titles = [g for g in state.games if g["is_ccg"]]
    return cut if titles and all(g["status"] != 0 for g in titles) else cut - 1


def ranked_against(state, poll: dict, through: int) -> frozenset:
    """The games through ``through`` whose loser the committee ranked above
    the winner anyway, as (winner, loser) schools. ``poll`` is by school."""
    return frozenset((w, l) for w, l in selection.head_to_head_pairs(
        state, through_week=through) if w in poll and l in poll and poll[l] < poll[w])


def for_state(state) -> Lean:
    """The gaps from the newest committee ranking the season's results allow.

    A ranking carries the number of the week after the games it has seen, so
    one numbered more than a week past the last finished one has seen results
    this state does not have, and is passed over. That is what keeps the run
    that values last week's games from reading a ranking made after them.
    """
    polls = getattr(state, "cfp_polls", None) or {}
    seen = seen_week(state)
    # Kept on the state, since the rating behind it takes a second to fit.
    key = (seen, tuple(sorted(polls)))
    cached = getattr(state, "_lean", None)
    if cached is not None and cached[0] == key:
        return cached[1]
    out = Lean()
    weeks = [w for w in polls if w <= seen + 1 and polls[w]]
    cut = massey.selection_week(state)
    if weeks and cut is not None:
        week = max(weeks)
        ratings = massey.rate_season(state, extra_games=state.fcs_games,
                                     through_week=week - 1)
        if ratings:
            ranked = selection.rank_teams(state, ratings, through_week=week - 1)
            names = {t.idx: t.school for t in state.teams}
            poll = {names[i]: r for i, r in polls[week].items() if i in names}
            by_school = gaps(ranked.ratings, poll)
            idx = {t.school: t.idx for t in state.fbs_teams}
            out = Lean(week=week,
                       gap={idx[s]: v for s, v in by_school.items() if s in idx and v},
                       left=max(0, cut + 1 - week),
                       poll={i: r for i, r in polls[week].items() if names.get(i) in idx},
                       final=week > cut,
                       rated={idx[s]: v for s, v in ratings.items() if s in idx},
                       kept=ranked_against(state, poll, week - 1))
    state._lean = (key, out)
    return out


# Measurement

CUTS = (4, 8, 12, 16, 25)       # places whose odds the noise is scored on
TITLE_SDS = (0.0, 0.03, 0.04, 0.05, 0.06, 0.08, 0.10, 0.12)
# How the simulation read the committee's ranking before the weekly update, kept
# to score against: a share of the gap by rankings to go, on a fresh rating,
# with this much noise on every team.
OLD_SHARE = (1.0, 0.9, 0.8, 0.8, 0.7, 0.6)
OLD_SD = (0.0, 0.06, 0.07, 0.08, 0.08, 0.10)


def _season(year: int):
    from .backtest import committee_polls, fcs_games_for
    from .data.loader import load_season

    state = load_season(year)
    state.cfp_polls = {}        # the model alone; these are what it is scored against
    polls = committee_polls(year)
    fcs = fcs_games_for(year)
    weeks = sorted(polls)
    rated = {w: massey.rate_season(state, extra_games=fcs, through_week=w - 1)
             for w in weeks[:-1]}
    rated[weeks[-1]], _ = massey.rate_selection_day(state, extra_games=fcs)
    return state, polls, rated


class _Run:
    """One committee ranking and the ones after it, up to the last before the
    title games, laid out once for every setting tried."""

    def __init__(self, year, state, polls, rated, a, weeks):
        self.year, self.state, self.polls, self.rated, self.a = year, state, polls, rated, a
        names = {t.idx: t.school for t in state.teams}
        self.boosted = selection.rank_teams(state, rated[a], through_week=a - 1).ratings
        g = gaps(self.boosted, polls[a])
        self.base = {t: v + g.get(t, 0.0) for t, v in rated[a].items()}
        self.kept = ranked_against(state, polls[a], a - 1)
        self.steps = []
        prev = a
        for w in weeks:
            played = [(names[x], names[y]) for x, y in results(state.games, prev, w - 1)]
            self.steps.append((prev, w, played))
            prev = w

    def chain(self, k, keep, take, sd, rng=None):
        """The ranking ``k`` rankings on, as an order."""
        base, ranked = self.base, set(self.polls[self.a])
        for prev, w, played in self.steps[:k]:
            base = update(base, self.rated[prev], self.rated[w], kinds(played, ranked),
                          rng, keep, take, sd)
            order = selection.rank_teams(self.state, base, through_week=w - 1,
                                         kept=self.kept).order
            ranked = set(order[:DEPTH])
        return order

    def carry(self, k, rng=None):
        w = self.steps[k - 1][1]
        g = gaps(self.boosted, self.polls[self.a])
        vals = {t: v + OLD_SHARE[min(k, 5)] * g.get(t, 0.0) for t, v in self.rated[w].items()}
        return selection.rank_teams(self.state, vals, rng=rng, committee_sd=OLD_SD[min(k, 5)],
                                    through_week=w - 1).order

    def target(self, k):
        return self.polls[self.steps[k - 1][1]]


def _runs(years, horizon=4):
    out = []
    for year in years:
        state, polls, rated = _season(year)
        regular = sorted(polls)[:-1]     # the last ranking is its own case
        for i, a in enumerate(regular[:-1]):
            out.append(_Run(year, state, polls, rated, a, regular[i + 1:i + 1 + horizon]))
        print(f"{year}: {len(polls)} polls", flush=True)
    return out


def _off(order, poll) -> float:
    place = {t: i + 1 for i, t in enumerate(order)}
    return float(np.mean([abs(place.get(t, 99) - r) for t, r in poll.items()]))


def _loss(orders, poll, names) -> float:
    """Log loss of the odds of finishing inside each cut line, over ``names``."""
    col = {t: j for j, t in enumerate(names)}
    hit = np.zeros((len(CUTS), len(names)))
    for order in orders:
        for c, cut in enumerate(CUTS):
            for t in order[:cut]:
                if t in col:
                    hit[c, col[t]] += 1
    n = len(orders)
    p = np.clip(hit / n, 0.5 / n, 1 - 0.5 / n)
    return float(-sum(np.log(p[c, j] if poll.get(t, DEPTH + 1) <= cut else 1 - p[c, j])
                      for c, cut in enumerate(CUTS) for t, j in col.items()))


def _swaps(runs, orders_of) -> tuple[float, float, float, float]:
    """How often two teams that both won, or had no game, swap places from a
    ranking to the next: neighbours, two or three apart, four or more; and
    how often one of them drops three places or more."""
    flip, pairs, down = collections.Counter(), collections.Counter(), []
    for r in runs:
        pa = r.polls[r.a]
        kind = kinds(r.steps[0][2], set(pa))
        quiet = [t for t in pa if kind.get(t, QUIET) == QUIET]
        for order in orders_of(r):
            place = {t: i + 1 for i, t in enumerate(order)}
            for x, y in itertools.combinations(quiet, 2):
                d = abs(pa[x] - pa[y])
                b = 1 if d == 1 else (2 if d <= 3 else 4)
                pairs[b] += 1
                flip[b] += (pa[x] - pa[y]) * (place.get(x, 99) - place.get(y, 99)) < 0
            down += [place.get(t, 99) - pa[t] >= 3 for t in quiet]
    return (flip[1] / pairs[1], flip[2] / pairs[2], flip[4] / pairs[4], float(np.mean(down)))


def measure(years: list[int], draws: int = 40) -> None:
    rng = np.random.default_rng(1)
    runs = _runs(years)
    keep, take, sd = selection.KEEP, takes(), step_sds()
    ks = [k for k in (1, 2, 3, 4) if any(len(r.steps) >= k for r in runs)]

    def places(params):
        kp, tk = params[0], params[1:]
        return {(i, k): _off(r.chain(k, kp, tk, sd), r.target(k))
                for i, r in enumerate(runs) for k in ks if len(r.steps) >= k}

    def mean_over_k(tab, keys):
        return float(np.mean([np.mean([tab[x] for x in keys if x[1] == k]) for k in ks
                              if any(x[1] == k for x in keys)]))

    grid = list(itertools.product((0.85, 0.9, 0.95, 1.0), (0.2, 0.3, 0.4, 0.5),
                                  (0.5, 0.75, 1.0), (1.0, 1.1, 1.2, 1.3)))
    tabs = {p: places(p) for p in grid}
    carry = {(i, k): _off(r.carry(k), r.target(k))
             for i, r in enumerate(runs) for k in ks if len(r.steps) >= k}
    keys = sorted(carry)
    now = (keep, *take)
    print("\nPlaces off the committee's later ranking, rankings on")
    print("                      " + "  ".join(f"{k:>5}" for k in ks) + "   all")
    for name, tab in (("old carry", carry), ("weekly update", tabs.get(now) or places(now))):
        print(f"   {name:18s} " + "  ".join(
            f"{np.mean([tab[x] for x in keys if x[1] == k]):5.2f}" for k in ks)
            + f"  {mean_over_k(tab, keys):5.2f}")
    best = min(grid, key=lambda p: mean_over_k(tabs[p], keys))
    held, picks = [], []
    for y in sorted({r.year for r in runs}):
        rest = [x for x in keys if runs[x[0]].year != y]
        mine = [x for x in keys if runs[x[0]].year == y]
        pick = min(grid, key=lambda p: mean_over_k(tabs[p], rest))
        picks.append(pick)
        held.append((mean_over_k(tabs[pick], mine), mean_over_k(carry, mine)))
    print(f"   best KEEP, TAKE_QUIET, TAKE_RANKED_WIN, TAKE_LOSS {best}; picked on the "
          f"other seasons {np.mean([h[0] for h in held]):.3f} against "
          f"{np.mean([h[1] for h in held]):.3f}, better in "
          f"{sum(a < b for a, b in held)} of {len(held)}; most picked "
          f"{collections.Counter(picks).most_common(1)[0][0]}", flush=True)

    print("\nNoise, log loss on the odds of finishing inside each cut line;")
    print("quiet, then a win over a ranked team, then a loss")
    grid = [(sq, sr, sl) for sq in (0.0, 0.01, 0.02, 0.03, 0.04)
            for sr in (0.02, 0.04, 0.06, 0.08) for sl in (0.06, 0.08, 0.10)]
    loss = collections.defaultdict(dict)
    old = {}
    for i, r in enumerate(runs):
        for k in ks:
            if len(r.steps) < k:
                continue
            names = r.chain(k, keep, take, (0.0, 0.0, 0.0))[:60]
            for g in grid:
                loss[g][(i, k)] = _loss(
                    [r.chain(k, keep, take, g, rng) for _ in range(draws)],
                    r.target(k), names)
            old[(i, k)] = _loss([r.carry(k, rng) for _ in range(draws)], r.target(k), names)
    print("   rankings on      " + "  ".join(f"{k:>6}" for k in ks))
    print("   old carry        " + "  ".join(
        f"{np.mean([old[x] for x in keys if x[1] == k]):6.1f}" for k in ks))
    for g in grid:
        mark = "  <- now" if g == tuple(sd) else ""
        print(f"   {g[0]:.2f} {g[1]:.2f} {g[2]:.2f}   " + "  ".join(
            f"{np.mean([loss[g][x] for x in keys if x[1] == k]):6.1f}" for k in ks) + mark)

    print("\nTwo teams that both won, swapping places from one ranking to the next")
    print("                     neighbours  2-3 apart  4+ apart  dropped 3+")
    one = [r for r in runs if r.steps]
    for name, fn in (("committee", lambda r: [sorted(r.target(1), key=r.target(1).get)]),
                     ("old carry", lambda r: [r.carry(1, rng) for _ in range(8)]),
                     ("weekly update", lambda r: [r.chain(1, keep, take, sd, rng)
                                                  for _ in range(8)])):
        a, b, c, d = _swaps(one, fn)
        print(f"   {name:16s} {a:10.1%} {b:10.1%} {c:9.1%} {d:11.1%}", flush=True)
    print("\nPlaces moved after a win over a ranked team or a loss, by place before")
    print("                                             mean  spread  most")
    for name, fn in (("committee", lambda r: [sorted(r.target(1), key=r.target(1).get)]),
                     ("weekly update", lambda r: [r.chain(1, keep, take, sd, rng)
                                                  for _ in range(8)])):
        for kind_name, which in (("beat a ranked team", RANKED_WIN), ("lost", LOSS)):
            for lo, hi in ((1, 10), (11, 18), (19, 25)):
                v = np.array(_moves(one, fn, which, lo, hi))
                most = v.min() if which == RANKED_WIN else v.max()
                print(f"   {name:14s} {kind_name:18s} {lo:2d}-{hi:<2d} {v.mean():+6.2f}"
                      f" {v.std():6.2f}  {most:+4d}", flush=True)
    measure_last(years, draws, rng)


def _moves(runs, orders_of, which, lo, hi) -> list:
    """How far the teams ranked ``lo`` to ``hi`` that had one kind of week
    moved by the next ranking."""
    out = []
    for r in runs:
        pa = r.polls[r.a]
        kind = kinds(r.steps[0][2], set(pa))
        for order in orders_of(r):
            place = {t: i + 1 for i, t in enumerate(order)}
            out += [min(place.get(t, DEPTH + 1), DEPTH + 1) - pa[t] for t, k in kind.items()
                    if k == which and t in pa and lo <= pa[t] <= hi]
    return out


def measure_last(years: list[int], draws: int, rng) -> None:
    """The step into the last ranking, where only the title games are played:
    every team in no title game held where the committee had it, against the
    committee's ranking left as it was. Then the noise for a title game team,
    from one ranking out and from two, the week before chained as usual.
    Seasons whose title games the data does not mark are left out."""
    same, hold, split, years_in = [], [], [], []
    for year in years:
        state, polls, rated = _season(year)
        weeks = sorted(polls)
        if len(weeks) < 3:
            continue
        a, b = weeks[-2], weeks[-1]
        played = {t for pair in selection.title_game_pairs(state, b - 1) for t in pair}
        if not played:
            continue
        years_in.append(year)
        same.append(float(np.mean([abs(polls[a].get(t, DEPTH + 1) - r)
                                   for t, r in polls[b].items()])))
        loss_by_sd = []
        for sd in TITLE_SDS:
            total = 0.0
            for start in (a, weeks[-3]):
                run = _Run(year, state, polls, rated, start, [a] if start != a else [])
                orders = []
                for _ in range(draws):
                    base = run.base
                    if run.steps:
                        base = update(base, rated[start], rated[a],
                                      kinds(run.steps[0][2], set(polls[start])), rng)
                    vals = {t: base.get(t, v) + ((v - rated[a].get(t, v))
                                                 + sd * rng.normal() if t in played else 0.0)
                            for t, v in rated[b].items()}
                    orders.append(selection.rank_teams(state, vals, through_week=b - 1,
                                                       kept=run.kept).order)
                if start == a and sd == TITLE_SDS[0]:
                    hold.append(_off(orders[0], polls[b]))
                names = orders[0][:60]
                total += _loss(orders, polls[b], names)
            loss_by_sd.append(total)
        split.append(loss_by_sd)
    print(f"\nInto the last ranking, places off it ({len(same)} seasons with title games marked)")
    print(f"   the ranking before it, left as it was   {np.mean(same):.2f}")
    print(f"   teams without a title game held         {np.mean(hold):.2f}")
    total = np.sum(split, axis=0)
    held_out = [TITLE_SDS[int(np.argmin(np.sum([r for y, r in zip(years_in, split)
                                                 if y != out], axis=0)))]
                for out in years_in]
    print("Title game noise, log loss from one ranking out and two")
    print("   title game noise " + "  ".join(f"{s:.2f}" for s in TITLE_SDS))
    print("   loss             " + "  ".join(f"{v:5.1f}" for v in total)
          + f"   best {TITLE_SDS[int(np.argmin(total))]:.2f}, "
          f"picked on the other seasons {np.mean(held_out):.3f}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cfbroot.lean", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    # 2020 is left out: a shortened season the model ranks 8.8 places off.
    ap.add_argument("--years", type=int, nargs="+",
                    default=[y for y in range(2014, 2026) if y != 2020])
    ap.add_argument("--draws", type=int, default=40)
    ap.add_argument("--last", action="store_true",
                    help="only the step into the last ranking")
    args = ap.parse_args(argv)
    if args.last:
        measure_last(args.years, args.draws, np.random.default_rng(1))
    else:
        measure(args.years, args.draws)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
