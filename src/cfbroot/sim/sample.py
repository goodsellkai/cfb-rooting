"""One simulated season, kept in full so it can be played back.

The Monte Carlo keeps only tallies. This runs a single season through the same
steps and keeps everything: every score, the standings, the title games, the
committee's ranking, the field and the bracket. It uses the same rules as the
kernel and the kernel's own rating code, which reproduces
massey.rate_selection_day() exactly, so a sample season is one draw from the
distribution the odds come from.

Scores here land on totals football actually produces, since they are for
reading. The kernel keeps the unrounded margin.
"""

from __future__ import annotations

import dataclasses
import math

import numpy as np

from .. import massey, selection
from ..config import CCG_LOSS_SHARE, MAX_CONF_SIZE
from ..data.season import TO_SIMULATE, SeasonState
from ..lean import Lean, for_state, kinds, results, seen_week, update
from . import kernels as K
from .kernels import TBF_HOSTED, _order_conference, _title_game_pair

HOME_WON, AWAY_WON = 1, 2

# How often one team finished a game on each score, 0 to 79, over every game
# with an FBS team in 2023-25. A drawn score lands on a nearby total in
# proportion to these, so 1 never comes up and 24, 17 and 31 come up most.
SCORE_FREQ = (
    112, 0, 0, 121, 0, 2, 80, 212, 4, 43, 198, 21, 26, 166, 227, 37, 85, 238,
    31, 66, 221, 219, 46, 114, 311, 49, 72, 205, 172, 51, 117, 237, 30, 53, 180,
    151, 40, 79, 196, 27, 42, 123, 147, 19, 53, 132, 12, 15, 71, 73, 14, 26, 55,
    7, 7, 31, 56, 3, 8, 32, 2, 5, 9, 19, 1, 1, 17, 1, 2, 7, 8, 3, 3, 7, 0, 0, 1,
    4, 1, 0)
SNAP_SD = 2.0      # how far, in points, a drawn score may move to land


def _score_weight(v: int) -> float:
    # Beyond the table, repeat its last two touchdowns' worth of pattern.
    while v >= len(SCORE_FREQ):
        v -= 14
    return float(SCORE_FREQ[v]) + (0.5 if v >= 60 else 0.0)


def _land(rng, x: float) -> int:
    """A score football produces, near the drawn value ``x``."""
    lo, hi = max(0, math.floor(x) - 5), math.ceil(x) + 5
    vs = np.arange(lo, hi + 1)
    w = np.array([_score_weight(v) for v in vs]) * np.exp(-0.5 * ((vs - x) / SNAP_SD) ** 2)
    if w.sum() <= 0:
        return max(0, round(x))
    return int(rng.choice(vs, p=w / w.sum()))


def _score(rng, mu, p) -> tuple[int, int]:
    """A drawn game, as football scores, home side first.

    The margin comes from the same distribution as the kernel's, so the win
    probability is the same; the total is drawn around it the same way. Each
    side's points then land on a real football total. The drawn margin still
    decides the winner: a landing that ties or flips the game is drawn again.
    """
    m = mu + p.sigma * rng.normal()
    if m == 0.0:
        m = 1.0
    t = max(p.total_base + p.total_slope * abs(m) + p.total_sd * rng.normal(), abs(m))
    hx, ax = 0.5 * (t + m), 0.5 * (t - m)
    for _ in range(50):
        hp, ap = _land(rng, hx), _land(rng, ax)
        if hp != ap and (hp > ap) == (m > 0):
            return hp, ap
    # A near tie that keeps landing level: the winner keeps its score and the
    # loser takes the closest real total below it.
    win = max(_land(rng, max(hx, ax)), 3)
    lose = max((v for v in range(win) if _score_weight(v) > 0),
               key=lambda v: -abs(v - min(hx, ax)))
    return (win, lose) if m > 0 else (lose, win)


# The real committee's first poll comes in November. A ranking from week one
# is more use to watch, as long as the early ones are not built on two games
# alone: see AP_PRIOR_WEIGHT.
FIRST_POLL_WEEK = 1
POLL_DEPTH = 25             # it publishes a top 25

# How much the preseason AP poll counts in the early rankings, for how many
# weeks, and the most it can say for any team. It stands in for everything
# known about a team that a game or two cannot show, so it starts as most of
# what a team is judged on and fades to nothing by week nine.
#
# Read off the bell curve, the poll's top few teams sat two and a half to
# three spreads above the mean, so far that a loss barely moved them and they
# then slid while winning as the poll faded. Held to two spreads and faded
# over eight weeks rather than six, the first ten weeks of 2023-26 sit 4.14
# places from the AP's own polls against 4.58, closer in every season. No
# top-six team that lost early stays put (two of eight did), and a ranked
# team that wins slides three places or more 9.2% of the time against 12.2%.
# From python -m cfbroot.preseason.
AP_PRIOR_WEIGHT = 0.85
AP_PRIOR_WEEKS = 8
AP_PRIOR_TOP = 2.0


def _preseason_prior(state, spread: float) -> dict:
    """The preseason AP poll as a rating, by school.

    A rank becomes the rating a team at that place in the order would have,
    held to AP_PRIOR_TOP standard deviations above the mean: the top half
    dozen share that, and 25th sits about one. A team nobody ranked starts at
    the middle, which is what not being ranked says about it.
    """
    from scipy.stats import norm

    ranked = state.polls.get("ap_preseason") or {}
    n = max(len(state.fbs_teams), 2)
    out = {t.school: 0.0 for t in state.fbs_teams}
    for idx, rank in ranked.items():
        if 0 <= idx < len(state.teams):
            out[state.teams[idx].school] = spread * min(
                float(norm.ppf(1.0 - (rank - 0.5) / n)), AP_PRIOR_TOP)
    return out


def _ap_weight(week: int) -> float:
    """How much the preseason poll counts in a given week's ranking."""
    left = AP_PRIOR_WEEKS - (week - 1)
    return AP_PRIOR_WEIGHT * max(0.0, left) / AP_PRIOR_WEEKS


def poll_weeks(state: SeasonState) -> list[int]:
    """The weeks a ranking is published for, as the committee would."""
    cut = massey.selection_week(state)
    weeks = sorted({g["week"] for g in state.games if not g["is_ccg"]})
    last = (cut - 1) if cut is not None else max(weeks, default=0)
    return [w for w in weeks if FIRST_POLL_WEEK <= w <= last]


def weekly_systems(state: SeasonState, ki=None) -> dict:
    """A rating system per poll week, built once and reused by every season.

    Each covers the games up to that week, so a simulated season can be ranked
    as it went along and not only at the end.
    """
    ki = ki if ki is not None else state.kernel_inputs()
    games = [g for g in state.games if not g["is_ccg"]]
    return {w: massey.sim_system(state, games, state.fcs_games, ki.g_pwin,
                                 state.massey, through_week=w)
            for w in poll_weeks(state)}


def _rate(sys, ki, hpts, apts, mp, p):
    """The Massey rating under one system, by node. No title games."""
    n_g, n = ki.g_home.size, sys.n_nodes
    at_home = (~ki.g_neutral).astype(np.float64)
    gval = np.array([K._outcome(hpts[i], apts[i], mp.gof_k, mp.gof_c, mp.gof_q,
                                mp.mov_weight, mp.mov_flat) if sys.g_in_fit[i]
                     else 0.0 for i in range(n_g)])
    none_i, none_f = np.zeros(1, np.int32), np.zeros(1)
    vec, wts = K._fit_work(n, n_g, sys.x_h.size, 1)
    r = sys.start.copy()
    K._fit(n_g, sys.g_in_fit, sys.g_hnode, sys.g_anode, at_home, gval, sys.x_h,
           sys.x_a, sys.x_home, sys.x_g, none_i, none_i, none_f, none_f, 0,
           sys.minv, sys.prior, sys.prec, n, p.fit_tol, p.fit_max_iter, r,
           sys.start, vec, wts)
    out = np.zeros(n)
    need = np.array([1 if k < sys.n_fbs else 0 for k in range(n)], np.uint8)
    K._correct(n_g, sys.g_in_fit, sys.g_hnode, sys.g_anode, at_home, hpts, apts,
               sys.x_h, sys.x_a, sys.x_home, sys.x_won, none_i, none_i, none_f,
               np.zeros(1, np.uint8), 0, False, n, r, r[n],
               mp.correction_abs, mp.correction_passes, sys.gh_t, sys.gh_logw,
               need, np.zeros(n), out, np.zeros((n, sys.gh_t.size)))
    return out


def _step_system(state: SeasonState, ki, weekly, w: int, last: bool = True):
    """The rating system for a ranking after week ``w``. With ``last``, the
    last week before the title games reads selection day's without them,
    which is what the kernel has to hand."""
    cut = massey.selection_week(state)
    if last and cut is not None and w >= cut - 1:
        return ki.massey
    sysw = (weekly or {}).get(w)
    if sysw is None:
        games = [g for g in state.games if not g["is_ccg"]]
        sysw = massey.sim_system(state, games, state.fcs_games, ki.g_pwin,
                                 state.massey, through_week=w)
    return sysw


def _chain(state: SeasonState, ki, known: Lean, games, hpts, apts, through: int,
           weekly=None, rng=None, quiet_through: int = 10**6, ranking=None):
    """The committee's latest ranking moved a week at a time, through week
    ``through``, the way the kernel does it.

    ``games`` holds the season's results, real or simulated, and ``hpts`` and
    ``apts`` their scores in the kernel's order. A week after
    ``quiet_through`` gets the committee's noise from ``rng``; the weeks up
    to it are ones really played, which move the ranking the same way in
    every season. Returns the committee's rating by school and, when
    ``ranking`` is the season to rank, each week's order.
    """
    p, mp = state.params, state.massey
    fbs = state.fbs_teams
    names = {t.idx: t.school for t in state.teams}
    cut = massey.selection_week(state)
    base = {names[i]: v for i, v in known.base().items()}
    before = {names[i]: v for i, v in known.rated.items()}
    ranked = {names[i] for i in known.poll}
    sd = tuple(float(x) for x in ki.step_sd)
    orders = {}
    for w in known.weeks():
        if w > through:
            break
        sysw = _step_system(state, ki, weekly, w)
        vals = _rate(sysw, ki, hpts, apts, mp, p)
        now = {t.school: float(vals[sysw.node[t.idx]]) for t in fbs}
        hi = cut if cut is not None and w >= cut - 1 else w
        played = [(names[a], names[b]) for a, b in results(games, w, hi)]
        base = update(base, before, now, kinds(played, ranked),
                      rng if w > quiet_through else None, keep=ki.keep,
                      take=tuple(float(x) for x in ki.take), sd=sd)
        before = now
        # The next week's ranked teams are this ranking's top 25.
        ranked = set(sorted(base, key=lambda t: -base[t])[:POLL_DEPTH])
        if ranking is not None:
            orders[w] = selection.rank_teams(ranking, base, through_week=w,
                                             kept=known.kept).order
    return base, orders


def committee_now(state: SeasonState, ki=None, weekly=None) -> dict | None:
    """The committee's ranking as the model has it on the results so far, and
    the field it would pick if the season ended there.

    The steps each week of a sample season goes through, on the real scores
    alone and with no committee noise, so there is one answer rather than a
    spread. Only weeks that are over count, so a Saturday half played does
    not move it. Conference leaders stand in for champions. None before the
    committee would rank anyone.

    Once the committee has published, its last ranking is carried in, so this
    is its next one as the model expects it: ``since`` is the week of the
    ranking it starts from when games have been played after it. With none
    played since, it is the committee's own order.

    Once every title game has been played it is the last ranking, the one the
    field comes from: ``final``, with the champions in place of the leaders.
    """
    week = seen_week(state)
    cut = massey.selection_week(state)
    final = cut is not None and week == cut
    if not final and week not in poll_weeks(state):
        return None
    ki = ki if ki is not None else state.kernel_inputs()
    known = for_state(state)
    ahead = None if known.week is None else week + 1 - known.week
    p, mp = state.params, state.massey
    teams = state.teams
    fbs = state.fbs_teams
    n_g = ki.g_home.size
    hpts, apts = np.zeros(n_g), np.zeros(n_g)
    winner = np.zeros(n_g, dtype=np.uint8)
    wins = np.zeros(len(teams), dtype=np.int32)
    for g in state.games:
        if g["is_ccg"] or g["status"] == TO_SIMULATE or g["week"] > week:
            continue
        i = g["sim_idx"]
        hpts[i], apts[i], winner[i] = g["home_points"], g["away_points"], g["status"]
        wins[g["home_idx"] if g["status"] == HOME_WON else g["away_idx"]] += 1

    if known.chained and ahead is not None and ahead >= 0:
        # The committee's own ranking, moved by each week played since.
        by_school, _ = _chain(state, ki, known, state.games, hpts, apts, week, weekly)
        if final:
            sel, _ = massey.rate_selection_day(state, extra_games=state.fcs_games)
            c0 = _rate(ki.massey, ki, hpts, apts, mp, p)
            played = {s for pair in selection.title_game_pairs(state, week) for s in pair}
            by_school = {t.school: by_school[t.school]
                         + (sel[t.school] - float(c0[ki.massey.node[t.idx]])
                            if t.school in played else 0.0) for t in fbs}
    else:
        if final:
            by_school, _ = massey.rate_selection_day(state, extra_games=state.fcs_games)
        else:
            sysw = _step_system(state, ki, weekly, week, last=False)
            vals = _rate(sysw, ki, hpts, apts, mp, p)
            by_school = {t.school: float(vals[sysw.node[t.idx]]) for t in fbs}
        a = _ap_weight(week)
        if a > 0:
            spread = float(np.std(list(by_school.values()))) or 1.0
            prior = _preseason_prior(state, spread)
            mean = float(np.mean(list(by_school.values())))
            by_school = {t: (1 - a) * v + a * (mean + prior[t])
                         for t, v in by_school.items()}
    order = selection.rank_teams(state, by_school, through_week=week,
                                 kept=known.kept).order
    if ahead == 0:
        order = known.settle(order, {t.idx: t.school for t in fbs})

    # Standings with the kernel's own tiebreak code, as in a sample season.
    score = np.zeros(len(teams))
    for t in fbs:
        score[t.idx] = by_school[t.school]
    cw = np.zeros(len(teams), dtype=np.int32)
    cl = np.zeros(len(teams), dtype=np.int32)
    for i in np.flatnonzero(ki.g_conf):
        if not winner[i]:
            continue
        w, l = ((ki.g_home[i], ki.g_away[i]) if winner[i] == HOME_WON
                else (ki.g_away[i], ki.g_home[i]))
        cw[w] += 1
        cl[l] += 1
    order_buf = np.zeros(MAX_CONF_SIZE, dtype=np.int32)
    pct = np.zeros(MAX_CONF_SIZE)
    res = np.zeros((MAX_CONF_SIZE, MAX_CONF_SIZE), dtype=np.int32)
    mark = np.full(len(teams), -1, dtype=np.int32)
    leaders = {}
    for c in state.conferences:
        members = np.array(c.team_idxs, dtype=np.int32)
        if not members.size or not c.crowns_champion:
            continue
        cg_lo, cg_hi = ki.conf_games_ptr[c.idx], ki.conf_games_ptr[c.idx + 1]
        _order_conference(members, members.size, cw, cl, wins, score, ki.div_id,
                          -1, ki.conf_games, cg_lo, cg_hi, ki.g_home, ki.g_away,
                          winner, ki.conf_tb2[c.idx], ki.conf_tbm[c.idx],
                          int(ki.conf_tbflags[c.idx]), min(2, members.size),
                          order_buf, pct, mark, res)
        leaders[c.name] = teams[int(members[order_buf[0]])].school
    if final:
        for won, _ in selection.title_game_pairs(state, week):
            leaders[state.team_by_name(won).conference] = won

    fmt = selection.playoff_format(state.year)
    field = selection.pick_field(order, set(leaders.values()),
                                 {t.school: t.conference for t in fbs},
                                 rule=fmt.bids, n_byes=p.n_byes,
                                 champion_byes=fmt.champion_byes, top12=fmt.top12)
    idx = {t.school: t.idx for t in fbs}
    return _clean({
        "week": week,
        "since": known.week if ahead else None,
        "final": final,
        "order": [idx[s] for s in order],
        "field": [{"team": idx[s], "seed": i + 1, "bye": s in field.byes,
                   "how": field.auto.get(s, "")}
                  for i, s in enumerate(field.seeds)],
        "out": [idx[s] for s in order if s not in field][:4],
        "leaders": {c: idx[s] for c, s in leaders.items()},
    })


def sample_season(state: SeasonState, seed: int | None = None,
                  from_start: bool = False, ki=None, weekly=None) -> dict:
    """Simulate one season from ``state`` and return all of it, JSON ready.

    ``from_start`` replays the whole season from week 1, setting aside the
    games already played. Teams play on their current ratings, which have
    seen those games; there is no preseason rating to go back to.

    ``ki`` is state.kernel_inputs(), which can be passed in to save building
    it again. ``weekly`` is weekly_systems(), which adds a committee ranking
    for each week of the season rather than only the final one.
    """
    rng = np.random.default_rng(seed)
    p = state.params
    ki = ki if ki is not None else state.kernel_inputs()
    m, mp = ki.massey, state.massey
    teams = state.teams
    fbs = [t for t in teams if t.is_fbs]

    # Each team's true strength this season: its rating plus an error that
    # lasts all year, as in the kernel. Games are played on this.
    eff = {t.idx: t.rating + (p.rating_sd * rng.normal() if t.is_fbs else 0.0)
           for t in teams}

    # How this committee sees each team before the real one has ranked
    # anyone, drawn once for the season: a committee that liked a team in
    # October still likes it in November. Once the real one has ranked them,
    # each ranking after is its last moved by the week's results instead. A
    # season replayed from the start is a different season, and takes none
    # of it.
    known = Lean() if from_start else for_state(state)
    sd = p.committee_sd if from_start else ki.committee_sd
    drawn = {t.school: sd * rng.normal() for t in teams if t.is_fbs}

    games = []
    for g in state.games:
        if g["is_ccg"]:
            continue
        g = dict(g)
        g["real"] = g["status"] != TO_SIMULATE and not from_start
        if not g["real"]:
            edge = 0.0 if g["neutral"] else p.hfa
            mu = p.rating_scale * (eff[g["home_idx"]] - eff[g["away_idx"]]) + edge
            g["home_points"], g["away_points"] = _score(rng, mu, p)
            g["status"] = HOME_WON if g["home_points"] > g["away_points"] else AWAY_WON
            g["completed"] = True
        games.append(g)

    cut = massey.selection_week(state)
    ccg_week = cut if cut is not None else max(g["week"] for g in games) + 1
    sim = dataclasses.replace(state, games=list(games),
                              conferences=[dataclasses.replace(c) for c in state.conferences])

    by_name_idx = {t.school: t.idx for t in teams}

    # The power rating before the title games, with the kernel's own code.
    n_g, n = ki.g_home.size, m.n_nodes
    hpts, apts = np.zeros(n_g), np.zeros(n_g)
    for g in games:
        hpts[g["sim_idx"]], apts[g["sim_idx"]] = g["home_points"], g["away_points"]
    at_home = (~ki.g_neutral).astype(np.float64)
    gval = np.array([K._outcome(hpts[i], apts[i], mp.gof_k, mp.gof_c, mp.gof_q,
                                mp.mov_weight, mp.mov_flat) if m.g_in_fit[i] else 0.0
                     for i in range(n_g)])
    n_conf = len(state.conferences)
    cc_h, cc_a = np.zeros(n_conf, np.int32), np.zeros(n_conf, np.int32)
    cc_home, cc_g = np.zeros(n_conf), np.zeros(n_conf)
    cc_won = np.zeros(n_conf, np.uint8)
    vec, wts = K._fit_work(n, n_g, m.x_h.size, n_conf)
    r0 = m.start.copy()
    K._fit(n_g, m.g_in_fit, m.g_hnode, m.g_anode, at_home, gval, m.x_h, m.x_a,
           m.x_home, m.x_g, cc_h, cc_a, cc_home, cc_g, 0, m.minv, m.prior, m.prec,
           n, p.fit_tol, p.fit_max_iter, r0, m.start, vec, wts)

    # Standings, ordered with the kernel's own tiebreak code. The last
    # tiebreak is that power rating, as in the kernel.
    score = np.zeros(len(teams))
    for t in fbs:
        score[t.idx] = r0[m.node[t.idx]]
    winner = np.zeros(ki.g_home.size, dtype=np.uint8)
    for g in games:
        winner[g["sim_idx"]] = g["status"]
    cw = np.zeros(len(teams), dtype=np.int32)
    cl = np.zeros(len(teams), dtype=np.int32)
    wins = np.zeros(len(teams), dtype=np.int32)
    for g in games:
        wins[g["home_idx"] if g["status"] == HOME_WON else g["away_idx"]] += 1
    for i in np.flatnonzero(ki.g_conf):
        w, l = ((ki.g_home[i], ki.g_away[i]) if winner[i] == HOME_WON
                else (ki.g_away[i], ki.g_home[i]))
        cw[w] += 1
        cl[l] += 1

    order_buf = np.zeros(MAX_CONF_SIZE, dtype=np.int32)
    pct = np.zeros(MAX_CONF_SIZE)
    res = np.zeros((MAX_CONF_SIZE, MAX_CONF_SIZE), dtype=np.int32)
    mark = np.full(len(teams), -1, dtype=np.int32)
    champions: set[str] = set()
    conferences = []
    title_games = []
    for c in state.conferences:
        members = np.array(c.team_idxs, dtype=np.int32)
        n_m = members.size
        if n_m == 0:
            continue
        cg_lo, cg_hi = ki.conf_games_ptr[c.idx], ki.conf_games_ptr[c.idx + 1]
        tb2, tbm = ki.conf_tb2[c.idx], ki.conf_tbm[c.idx]
        flags = int(ki.conf_tbflags[c.idx])
        _order_conference(members, n_m, cw, cl, wins, score, ki.div_id, -1,
                          ki.conf_games, cg_lo, cg_hi, ki.g_home, ki.g_away,
                          winner, tb2, tbm, flags, min(2, n_m), order_buf, pct,
                          mark, res)
        order = [int(members[order_buf[k]]) for k in range(n_m)]
        entry = {"name": c.name, "order": order, "champion": None,
                 "title_game": None, "crowns": c.crowns_champion}
        conferences.append(entry)
        if not c.crowns_champion:
            continue
        if c.fixed_ccg is not None and not from_start:
            t1, t2, st = c.fixed_ccg
        elif not c.has_ccg or n_m < 2:
            entry["champion"] = order[0]
            champions.add(teams[order[0]].school)
            continue
        else:
            # The conference's own rules, as in the kernel: top two or
            # division winners, higher seed first.
            t1, t2 = _title_game_pair(
                members, n_m, cw, cl, wins, score, ki.div_id, len(c.divisions),
                ki.conf_games, cg_lo, cg_hi, ki.g_home, ki.g_away, winner,
                tb2, tbm, flags, order_buf, pct, mark, res)
            t1, t2, st = int(t1), int(t2), TO_SIMULATE
        real = None if from_start else next(
            (g for g in state.games if g["is_ccg"] and g["status"] != TO_SIMULATE
             and {g["home_idx"], g["away_idx"]} == {t1, t2}), None)
        if real is not None:
            hp, ap, t1, t2 = (real["home_points"], real["away_points"],
                              real["home_idx"], real["away_idx"])
            neutral = real["neutral"]
        else:
            # Neutral for the power conferences and the MAC; the others play
            # at the higher seed's stadium.
            neutral = (flags & TBF_HOSTED) == 0
            hp, ap = _score(rng, p.rating_scale * (eff[t1] - eff[t2])
                            + (0.0 if neutral else p.hfa), p)
        won, lost = (t1, t2) if hp > ap else (t2, t1)
        entry["champion"] = won
        champions.add(teams[won].school)
        tg = {"conference": c.name, "home": t1, "away": t2, "home_points": hp,
              "away_points": ap, "winner": won, "loser": lost, "neutral": neutral,
              "real": real is not None}
        entry["title_game"] = tg
        title_games.append(tg)
        k = len(title_games) - 1
        cc_h[k], cc_a[k] = m.node[t1], m.node[t2]
        cc_home[k] = 0.0 if neutral else 1.0
        cc_g[k] = K._outcome(hp, ap, mp.gof_k, mp.gof_c, mp.gof_q, mp.mov_weight,
                             mp.mov_flat)
        cc_won[k] = 1 if hp > ap else 0
        sim.games.append({
            "game_id": -1000 - c.idx, "week": ccg_week, "season_type": "regular",
            "home_idx": t1, "away_idx": t2, "home": teams[t1].school,
            "away": teams[t2].school, "neutral": neutral, "conference_game": True,
            "home_points": hp, "away_points": ap,
            "status": HOME_WON if hp > ap else AWAY_WON, "completed": True,
            "is_ccg": True, "notes": f"{c.name} Championship"})

    # The committee's weekly rankings, each from the games up to that week.
    # Early on there is little to go on, so the preseason poll carries part of
    # the weight and fades out by week nine.
    #
    # A week the committee has ranked is shown as it ranked it. From its
    # latest ranking each one after is the one before moved by that week's
    # results, as in the rooting guide's simulations: the weeks already
    # played move it the same way in every season, which is committee_now(),
    # and the weeks after with this season's results and committee noise.
    played = -1 if from_start else seen_week(state)
    real = {w - 1: ranks for w, ranks in (getattr(state, "cfp_polls", None) or {}).items()
            if ranks and w - 1 <= played}
    names = {t.idx: t.school for t in fbs}
    chain, chained = {}, {}
    if known.chained:
        chain, chained = _chain(state, ki, known, games, hpts, apts, 10**6, weekly,
                                rng, quiet_through=played, ranking=sim if weekly else None)
    polls, actual = {}, []
    for w, sysw in (weekly or {}).items():
        if w in chained:
            order = chained[w]
        else:
            vals = _rate(sysw, ki, hpts, apts, mp, p)
            by_school = {t.school: float(vals[sysw.node[t.idx]]) for t in fbs}
            a = _ap_weight(w)
            if a > 0:
                spread = float(np.std(list(by_school.values()))) or 1.0
                prior = _preseason_prior(state, spread)
                mean = float(np.mean(list(by_school.values())))
                by_school = {t: (1 - a) * v + a * (mean + prior[t])
                             for t, v in by_school.items()}
            # A week really played has no season's committee to rank it.
            if w > played:
                by_school = {t: v + drawn[t] for t, v in by_school.items()}
            order = selection.rank_teams(sim, by_school, through_week=w).order
        if w in real:
            order = Lean(poll=real[w]).settle(order, names)
            actual.append(w)
        polls[str(w)] = [by_name_idx[t] for t in order[:POLL_DEPTH]]

    # Selection Sunday: the rating, the committee's noise and rules, the field.
    c0, c1, loser = np.zeros(n), np.zeros(n), np.zeros(n, np.uint8)
    K._selection_rating(n_g, m.g_in_fit, m.g_hnode, m.g_anode, at_home, gval,
                        hpts, apts, m.x_h, m.x_a, m.x_home, m.x_g, m.x_won,
                        cc_h, cc_a, cc_home, cc_g, cc_won, len(title_games),
                        np.full(n, -1, np.int32), loser, m.minv, m.prior, m.start,
                        m.prec.copy(), np.zeros(n + 1), m.played, n, m.n_fbs,
                        mp.prior_sd, mp.prior_games, p.fit_tol, p.fit_max_iter,
                        mp.correction_abs, mp.correction_passes, m.gh_t, m.gh_logw,
                        m.tg_ptr, m.tg_ref, m.tg_home, r0, r0.copy(), c0, c1,
                        np.zeros(n), np.zeros((n, m.gh_t.size)), np.zeros(n, np.uint8),
                        vec, wts, bool(known.chained))
    def rated(k):
        return (c0[k] + CCG_LOSS_SHARE * min(0.0, c1[k] - c0[k])) if loser[k] else c1[k]
    title_sd = 0.0 if from_start else ki.title_sd
    if known.chained:
        # The committee does not rank the teams in no title game again; the
        # teams in one move by what it did to their ratings, and how the
        # committee reads it, as in the kernel.
        in_title = {teams[i].school for g in title_games for i in (g["home"], g["away"])}
        ratings = {}
        for t in fbs:
            k = m.node[t.idx]
            v = chain[t.school]
            if t.school in in_title:
                v += float(rated(k) - c0[k])
                if title_sd > 0:
                    v += title_sd * rng.normal()
            ratings[t.school] = v
    else:
        ratings = {t.school: float(rated(m.node[t.idx])) + drawn[t.school]
                   + known.gap.get(t.idx, 0.0) for t in fbs}
    ranking = selection.rank_teams(sim, ratings, through_week=massey.selection_week(sim),
                                   kept=known.kept)
    if known.final:
        ranking.order = known.settle(ranking.order, {t.idx: t.school for t in fbs})
    fmt = selection.playoff_format(state.year)
    field = selection.pick_field(ranking.order, champions,
                                 {t.school: t.conference for t in fbs},
                                 rule=fmt.bids, n_byes=p.n_byes,
                                 champion_byes=fmt.champion_byes,
                                 top12=fmt.top12)
    seeds = [by_name_idx[s] for s in field.seeds]
    # Once the committee has seeded the real field, that is the field, and
    # the games already played in it keep their scores.
    real = None if from_start else state.bracket()
    played = {}
    if real:
        from ..data import bracket as B
        B.place(state.postseason, real)
        played = {g["slot"]: g for g in state.postseason
                  if g.get("kind") == "cfp" and g.get("slot") is not None
                  and g.get("winner_idx") is not None}
        names_of = {t.idx: t.school for t in fbs}
        seeds = list(real)
        field.seeds = [names_of[i] for i in seeds]
        field.byes = field.seeds[:p.n_byes]

    # The bracket: 5-12, 6-11, 7-10 and 8-9 at the higher seed, then neutral
    # sites, 1 against the 8-9 winner and so on, as in the kernel.
    def play(a, b, home_field, k):
        g = played.get(k)
        if g is not None and {g["home_idx"], g["away_idx"]} == {a, b}:
            hp, ap = g["home_points"], g["away_points"]
            if g["home_idx"] != a:
                hp, ap = ap, hp
            return {"home": a, "away": b, "home_points": hp, "away_points": ap,
                    "winner": a if hp > ap else b, "neutral": not home_field,
                    "real": True}
        edge = p.hfa if home_field else 0.0
        hp, ap = _score(rng, p.rating_scale * (eff[a] - eff[b]) + edge, p)
        return {"home": a, "away": b, "home_points": hp, "away_points": ap,
                "winner": a if hp > ap else b, "neutral": not home_field}

    rounds = []
    if len(seeds) == 12:
        first = [play(seeds[i], seeds[j], True, k)
                 for k, (i, j) in enumerate(((4, 11), (5, 10), (6, 9), (7, 8)))]
        w = [g["winner"] for g in first]
        quarters = [play(seeds[0], w[3], False, 4), play(seeds[1], w[2], False, 5),
                    play(seeds[2], w[1], False, 6), play(seeds[3], w[0], False, 7)]
        q = [g["winner"] for g in quarters]
        semis = [play(q[0], q[3], False, 8), play(q[1], q[2], False, 9)]
        final = [play(semis[0]["winner"], semis[1]["winner"], False, 10)]
        rounds = [{"name": "First round", "games": first},
                  {"name": "Quarterfinals", "games": quarters},
                  {"name": "Semifinals", "games": semis},
                  {"name": "National championship", "games": final}]
    champion = rounds[-1]["games"][0]["winner"] if rounds else None

    out = {
        "seed": seed, "year": state.year, "selection_week": cut,
        "from_start": from_start,
        "conferences": conferences,
        "title_games": title_games,
        "ranking": [{"team": by_name_idx[s], "rating": ranking.ratings[s]}
                    for s in ranking.order],
        "field": [{"team": t, "seed": i + 1, "bye": s in field.byes,
                   "how": field.auto.get(s, "")}
                  for i, (t, s) in enumerate(zip(seeds, field.seeds))],
        "rounds": rounds,
        "champion": champion,
        "polls": polls,
        # The weeks whose ranking is the committee's own.
        "polls_actual": actual,
    }
    out["games"] = [
        {"week": g["week"], "home": g["home_idx"], "away": g["away_idx"],
         "home_points": g["home_points"], "away_points": g["away_points"],
         "neutral": g["neutral"], "conference": bool(ki.g_conf[g["sim_idx"]]),
         "real": g["real"], "p_home": g.get("pwin_home")}
        for g in games]
    return _clean(out)


def _clean(obj):
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return None if not math.isfinite(f) else round(f, 4)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return obj
