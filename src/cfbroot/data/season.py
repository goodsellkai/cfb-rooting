"""Normalise raw API payloads into the arrays the simulator consumes."""

from __future__ import annotations

import dataclasses

import datetime as dt
import re
import unicodedata
from dataclasses import dataclass, field

import numpy as np

from ..config import (MAX_CONF_SIZE, NO_CCG_CONFERENCES, POWER_CONFERENCES,
                      ModelParams)
from ..massey import MasseyParams, SimSystem, selection_week, sim_system
from . import conference_rules as CR
from ..model import Diagnostics, evaluate, win_probability

# status codes on the unified game table
TO_SIMULATE = 0
HOME_WON = 1
AWAY_WON = 2

CCG_PATTERN = re.compile(r"champion", re.IGNORECASE)
_STOPWORDS = re.compile(r"\b(university|univ|college|the|of)\b")
# What ESPN calls a side not settled yet, such as a title game opponent
# before the last week. It gives that side a negative id.
UNSET_SIDE = {"tbd", "tba"}


def unset_side(team_id, name) -> bool:
    """True for a placeholder rather than a team."""
    try:
        if team_id is not None and int(team_id) < 0:
            return True
    except (TypeError, ValueError):
        pass
    return normalise_name(name or "") in UNSET_SIDE


def normalise_name(name: str) -> str:
    """Collapse a school name to a form that matches across data sources."""
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = _STOPWORDS.sub(" ", s.lower())
    return re.sub(r"[^a-z0-9]+", "", s)


@dataclass
class TeamInfo:
    idx: int
    school: str
    team_id: int | None = None
    abbreviation: str = ""
    conference: str | None = None
    conf_idx: int = -1
    division: str | None = None
    div_idx: int = -1
    is_fbs: bool = True
    rating: float = 0.0
    rating_source: str = "default"
    color: str | None = None
    logo: str | None = None
    # ESPN's own odds, for comparison, keyed by the metric they match.
    espn_odds: dict = field(default_factory=dict)


@dataclass
class ConferenceInfo:
    idx: int
    name: str
    abbreviation: str = ""
    is_power: bool = False
    has_ccg: bool = True
    # Independents can't win a conference, so they can't get a champion's bid.
    crowns_champion: bool = True
    divisions: list[str] = field(default_factory=list)
    team_idxs: list[int] = field(default_factory=list)
    # A scheduled or played title game replaces the simulated one:
    # (home_idx, away_idx, status).
    fixed_ccg: tuple[int, int, int] | None = None
    # How the conference breaks ties for its title game, and where it plays
    # it: see data/conference_rules.py.
    tb_two: tuple[int, ...] = (CR.H2H, CR.RATING)
    tb_multi: tuple[int, ...] = (CR.H2H, CR.RATING)
    tb_flags: int = 0


@dataclass
class WeeklySystems:
    """Rating systems for weeks partway through the season, one row each,
    padded to the largest so the kernel can take them as plain arrays."""

    nn: np.ndarray          # (W,) nodes in each
    node: np.ndarray        # (W, n_teams) team -> node
    in_fit: np.ndarray      # (W, n_g)
    hn: np.ndarray          # (W, n_g)
    an: np.ndarray
    nx: np.ndarray          # (W,) extra games in each
    xh: np.ndarray          # (W, max extra games)
    xa: np.ndarray
    xhome: np.ndarray
    xg: np.ndarray
    xwon: np.ndarray
    minv: np.ndarray        # (W, max nodes + 1, max nodes + 1)
    start: np.ndarray       # (W, max nodes + 1), home edge at index nn
    prior: np.ndarray
    prec: np.ndarray

    @classmethod
    def stack(cls, systems: list, n_teams: int, n_g: int) -> "WeeklySystems":
        # At least one row, so the kernel always sees the same array shapes.
        w = max(len(systems), 1)
        n1 = max([s.n_nodes + 1 for s in systems] or [2])
        mx = max([s.x_h.size for s in systems] or [1]) or 1
        out = cls(nn=np.zeros(w, np.int32), node=np.zeros((w, n_teams), np.int32),
                  in_fit=np.zeros((w, n_g), np.uint8), hn=np.zeros((w, n_g), np.int32),
                  an=np.zeros((w, n_g), np.int32), nx=np.zeros(w, np.int32),
                  xh=np.zeros((w, mx), np.int32), xa=np.zeros((w, mx), np.int32),
                  xhome=np.zeros((w, mx)), xg=np.zeros((w, mx)),
                  xwon=np.zeros((w, mx), np.uint8), minv=np.zeros((w, n1, n1)),
                  start=np.zeros((w, n1)), prior=np.zeros((w, n1)), prec=np.zeros((w, n1)))
        for i, s in enumerate(systems):
            n, x = s.n_nodes + 1, s.x_h.size
            out.nn[i], out.nx[i] = s.n_nodes, x
            out.node[i] = s.node
            out.in_fit[i], out.hn[i], out.an[i] = s.g_in_fit, s.g_hnode, s.g_anode
            out.xh[i, :x], out.xa[i, :x], out.xhome[i, :x] = s.x_h, s.x_a, s.x_home
            out.xg[i, :x], out.xwon[i, :x] = s.x_g, s.x_won
            out.minv[i, :n, :n] = s.minv
            out.start[i, :n], out.prior[i, :n], out.prec[i, :n] = s.start, s.prior, s.prec
        return out


@dataclass
class KernelInputs:
    """Flat arrays handed to the numba kernel. All indices are team indices."""

    rating: np.ndarray
    conf_id: np.ndarray
    div_id: np.ndarray
    is_fbs: np.ndarray

    g_home: np.ndarray
    g_away: np.ndarray
    g_neutral: np.ndarray
    g_conf: np.ndarray
    g_pwin: np.ndarray
    g_status: np.ndarray
    g_hpts: np.ndarray                 # real score, for games already played
    g_apts: np.ndarray

    remaining_idx: np.ndarray          # indices into g_* that get simulated
    # Title games whose two teams are set and that are still to play: their
    # conferences, and the games themselves in the same order. The kernel
    # records each one's result like any game left.
    ccg_open: np.ndarray
    ccg_games: list
    # The real bracket once it is seeded: the twelve teams by seed (-1 before
    # then), the winner of each of its eleven games so far (-1 for one still
    # to play), and the games with both teams set, by number and home team,
    # which the kernel records like any game left.
    fix_seeds: np.ndarray
    slot_won: np.ndarray
    cfp_open: np.ndarray
    cfp_home: np.ndarray
    cfp_games: list

    conf_teams_ptr: np.ndarray         # CSR over conferences -> team indices
    conf_teams: np.ndarray
    conf_games_ptr: np.ndarray         # CSR over conferences -> game indices
    conf_games: np.ndarray
    conf_has_ccg: np.ndarray
    conf_crowns: np.ndarray
    conf_n_div: np.ndarray
    conf_is_power: np.ndarray
    conf_fixed_ccg: np.ndarray         # (n_conf, 3): home, away, status; -1 if none
    conf_ccg_pts: np.ndarray           # (n_conf, 2): its score, if played
    conf_ccg_home: np.ndarray          # (n_conf,): 1.0 unless neutral site
    conf_tb2: np.ndarray               # (n_conf, CR.N_STEPS): two-team tiebreak steps
    conf_tbm: np.ndarray               # (n_conf, CR.N_STEPS): three or more
    conf_tbflags: np.ndarray           # (n_conf,): CR flags

    massey: SimSystem               # the rating system fitted to this schedule

    # Before the committee ranks anyone, its noise, drawn once a season; once
    # its last ranking is out, that order as steps far apart (lean). A title
    # game team's noise on selection day.
    lean: np.ndarray
    committee_sd: float
    title_sd: float
    h2h_depth: int
    # In between, the committee's latest ranking moved a week at a time to
    # selection day, as lean.update() does it. Each step is the games of
    # weeks chain_lo to chain_hi; the model's rating after all but the last
    # is fitted with the stacked systems in ``weekly``.
    chain_on: bool
    chain_lo: np.ndarray
    chain_hi: np.ndarray
    g_week: np.ndarray                 # (n_g,) each sim game's week
    chain_base: np.ndarray             # the committee's rating at its ranking
    chain_r0: np.ndarray               # the model's rating then
    chain_ranked: np.ndarray           # 1 for a team in its top 25
    weekly: WeeklySystems
    keep: float                        # lean.update()'s settings
    take: np.ndarray
    step_sd: np.ndarray
    # (winner, loser) games the committee had seen and still ranked the loser
    # higher, which the head to head pass leaves alone.
    h2h_skip: np.ndarray

    n_teams: int
    n_conf: int


@dataclass
class SeasonState:
    year: int
    teams: list[TeamInfo]
    conferences: list[ConferenceInfo]
    games: list[dict]
    params: ModelParams
    massey: MasseyParams = field(default_factory=MasseyParams)
    # CFBD's FCS games. The rating covers all of Division I, the way Massey's
    # does, so the FCS teams' schedules come along.
    fcs_games: list = field(default_factory=list)
    # The published polls, for showing next to the model's own numbers:
    # {"ap": {team index: rank}, "cfp": ...}, and which week each is from.
    polls: dict = field(default_factory=dict)
    poll_weeks: dict = field(default_factory=dict)
    # The committee's last two rankings, {week: {team index: rank}}, which the
    # simulation reads: see cfbroot.lean.
    cfp_polls: dict = field(default_factory=dict)
    # Where the games came from: "ESPN", "CFBD", or "demo" for fake data.
    source: str = "demo"
    diagnostics: Diagnostics | None = None
    as_of: dt.datetime = field(default_factory=lambda: dt.datetime.now(dt.timezone.utc))
    rating_label: str = "FPI"
    ratings_updated: str | None = None
    # Games already finished that the published ratings have not seen.
    carried_games: int = 0
    notes: list[str] = field(default_factory=list)
    # Bowls and playoff games from ESPN (espn_season.postseason), each with
    # its teams' indices, or None for a side not known yet.
    postseason: list = field(default_factory=list)

    # The postseason

    def bracket(self) -> list[int] | None:
        """The twelve playoff teams by seed, once ESPN has them all."""
        from . import bracket
        return bracket.seeds(self.postseason)

    def post_week(self) -> int:
        """The week number the playoff's games go under in a guide: the one
        after the last regular-season week."""
        return max((g["week"] for g in self.games), default=0) + 1

    def playoff_games(self) -> list[dict]:
        """Playoff games with both teams set and still to play, in the shape
        of a regular game, placed in the bracket."""
        from . import bracket
        order = self.bracket()
        if not order:
            return []
        bracket.place(self.postseason, order)
        p = self.params
        out = []
        for g in bracket.open_games(self.postseason):
            h, a = g["home_idx"], g["away_idx"]
            name = bracket.ROUND_SHORT[g["round"]]
            out.append({
                "game_id": g["id"], "week": self.post_week(),
                "home": self.teams[h].school, "away": self.teams[a].school,
                "home_idx": h, "away_idx": a, "neutral": g["neutral_site"],
                "start_date": g["start_date"], "time_set": g.get("time_set", True),
                "broadcast": g.get("broadcast", ""), "status": TO_SIMULATE,
                "is_ccg": False, "conference_game": False, "completed": False,
                "slot": g["slot"], "round": g["round"],
                "cfp": f"{g['bowl']}, {name.lower()}" if g.get("bowl") else name,
                "pwin_home": float(win_probability(
                    self.teams[h].rating, self.teams[a].rating, g["neutral_site"], p)),
            })
        return out

    # Lookups

    def team_by_name(self, name: str) -> TeamInfo | None:
        key = normalise_name(name)
        for t in self.teams:
            if normalise_name(t.school) == key or (
                    t.abbreviation and normalise_name(t.abbreviation) == key):
                return t
        hits = [t for t in self.teams
                if t.is_fbs and key and key in normalise_name(t.school)]
        return hits[0] if len(hits) == 1 else None

    def search_teams(self, query: str, limit: int = 12) -> list[TeamInfo]:
        key = normalise_name(query)
        fbs = [t for t in self.teams if t.is_fbs]
        if not key:
            return sorted(fbs, key=lambda t: t.school)[:limit]
        scored = []
        for t in fbs:
            n = normalise_name(t.school)
            if n == key:
                rank = 0
            elif n.startswith(key):
                rank = 1
            elif key in n:
                rank = 2
            elif t.abbreviation and key in normalise_name(t.abbreviation):
                rank = 3
            else:
                continue
            scored.append((rank, t.school, t))
        scored.sort(key=lambda x: (x[0], x[1]))
        return [t for _, _, t in scored[:limit]]

    @property
    def fbs_teams(self) -> list[TeamInfo]:
        return [t for t in self.teams if t.is_fbs]

    @property
    def remaining_games(self) -> list[dict]:
        return [g for g in self.games if g["status"] == TO_SIMULATE and not g["is_ccg"]]

    @property
    def completed_games(self) -> list[dict]:
        return [g for g in self.games if g["status"] != TO_SIMULATE]

    def current_week(self) -> int:
        """The lowest week that still has an unplayed game."""
        pending = [g["week"] for g in self.games
                   if g["status"] == TO_SIMULATE and not g["is_ccg"]]
        return min(pending) if pending else max((g["week"] for g in self.games), default=0)

    def default_week(self) -> int:
        """First week that is mostly unplayed.

        current_week() can land on a week with only a Monday game left.
        """
        # Title games count, so that their week is this week until they are
        # played, rather than the Army-Navy week after it.
        totals: dict[int, int] = {}
        pending: dict[int, int] = {}
        for g in self.games:
            totals[g["week"]] = totals.get(g["week"], 0) + 1
            if g["status"] == TO_SIMULATE:
                pending[g["week"]] = pending.get(g["week"], 0) + 1
        for wk in sorted(pending):
            if pending[wk] >= 0.5 * totals.get(wk, 1):
                return wk
        return self.current_week()

    # Kernel inputs

    def kernel_inputs(self) -> KernelInputs:
        p = self.params
        n_teams = len(self.teams)
        n_conf = len(self.conferences)

        rating = np.array([t.rating for t in self.teams], dtype=np.float64)
        conf_id = np.array([t.conf_idx for t in self.teams], dtype=np.int32)
        div_id = np.array([t.div_idx for t in self.teams], dtype=np.int32)
        is_fbs = np.array([t.is_fbs for t in self.teams], dtype=np.bool_)

        sim_games = [g for g in self.games if not g["is_ccg"]]
        n_g = len(sim_games)
        g_home = np.empty(n_g, dtype=np.int32)
        g_away = np.empty(n_g, dtype=np.int32)
        g_neutral = np.empty(n_g, dtype=np.bool_)
        g_conf = np.empty(n_g, dtype=np.bool_)
        g_status = np.empty(n_g, dtype=np.uint8)
        g_hpts = np.zeros(n_g, dtype=np.float64)
        g_apts = np.zeros(n_g, dtype=np.float64)
        for i, g in enumerate(sim_games):
            h, a = g["home_idx"], g["away_idx"]
            g_home[i] = h
            g_away[i] = a
            g_neutral[i] = g["neutral"]
            g_status[i] = g["status"]
            if g["status"] != TO_SIMULATE:
                g_hpts[i] = float(g["home_points"])
                g_apts[i] = float(g["away_points"])
            g_conf[i] = bool(conf_id[h] >= 0 and conf_id[h] == conf_id[a]
                             and is_fbs[h] and is_fbs[a])
            g["sim_idx"] = i

        g_pwin = win_probability(rating[g_home], rating[g_away], g_neutral, p)
        g_pwin = np.ascontiguousarray(np.asarray(g_pwin, dtype=np.float64))
        for i, g in enumerate(sim_games):
            g["pwin_home"] = float(g_pwin[i])

        remaining_idx = np.flatnonzero(g_status == TO_SIMULATE).astype(np.int32)

        # Everything about the rating that is the same in every simulated
        # season, laid out once.
        msys = sim_system(self, sim_games, self.fcs_games, g_pwin, self.massey)

        # CSR: teams per conference, and conference games per conference
        conf_teams_list = [c.team_idxs for c in self.conferences]
        biggest = max((len(c.team_idxs) for c in self.conferences), default=0)
        if biggest > MAX_CONF_SIZE:
            raise ValueError(
                f"conference with {biggest} members exceeds the kernel's "
                f"MAX_CONF_SIZE of {MAX_CONF_SIZE}")
        conf_teams_ptr = np.zeros(n_conf + 1, dtype=np.int32)
        conf_teams_ptr[1:] = np.cumsum([len(x) for x in conf_teams_list])
        conf_teams = np.array([i for x in conf_teams_list for i in x] or [0],
                              dtype=np.int32)[:conf_teams_ptr[-1] or None]
        if conf_teams_ptr[-1] == 0:
            conf_teams = np.zeros(0, dtype=np.int32)

        per_conf_games: list[list[int]] = [[] for _ in range(n_conf)]
        for i in range(n_g):
            if g_conf[i]:
                per_conf_games[conf_id[g_home[i]]].append(i)
        conf_games_ptr = np.zeros(n_conf + 1, dtype=np.int32)
        conf_games_ptr[1:] = np.cumsum([len(x) for x in per_conf_games])
        flat = [i for x in per_conf_games for i in x]
        conf_games = np.array(flat, dtype=np.int32) if flat else np.zeros(0, dtype=np.int32)

        conf_has_ccg = np.array([c.has_ccg for c in self.conferences], dtype=np.bool_)
        conf_crowns = np.array([c.crowns_champion for c in self.conferences],
                               dtype=np.bool_)
        conf_n_div = np.array([len(c.divisions) for c in self.conferences], dtype=np.int32)
        conf_is_power = np.array([c.is_power for c in self.conferences], dtype=np.bool_)
        conf_fixed = np.full((n_conf, 3), -1, dtype=np.int32)
        for c in self.conferences:
            if c.fixed_ccg is not None:
                conf_fixed[c.idx] = c.fixed_ccg
        conf_ccg_pts = np.zeros((n_conf, 2), dtype=np.float64)
        conf_ccg_home = np.zeros(n_conf, dtype=np.float64)
        for g in self.games:
            ci = self.teams[g["home_idx"]].conf_idx
            if (g["is_ccg"] and g["status"] != TO_SIMULATE and ci >= 0
                    and tuple(conf_fixed[ci, :2]) == (g["home_idx"], g["away_idx"])):
                conf_ccg_pts[ci] = (g["home_points"], g["away_points"])
                conf_ccg_home[ci] = 0.0 if g["neutral"] else 1.0

        ccg_open, ccg_games = [], []
        for g in self.games:
            ci = self.teams[g["home_idx"]].conf_idx
            if (g["is_ccg"] and g["status"] == TO_SIMULATE and ci >= 0
                    and tuple(conf_fixed[ci, :2]) == (g["home_idx"], g["away_idx"])):
                g["pwin_home"] = float(win_probability(
                    rating[g["home_idx"]], rating[g["away_idx"]], g["neutral"], p))
                g["title"] = self.conferences[ci].name
                ccg_open.append(ci)
                ccg_games.append(g)
        ccg_open = np.array(ccg_open, dtype=np.int32)

        from . import bracket
        order = self.bracket()
        fix_seeds = np.full(12, -1, dtype=np.int32)
        slot_won = np.full(len(bracket.GAMES), -1, dtype=np.int32)
        cfp_games = self.playoff_games() if order else []
        if order:
            fix_seeds[:] = order
            slot_won[:] = bracket.winners(self.postseason)
        cfp_open = np.array([g["slot"] for g in cfp_games], dtype=np.int32)
        cfp_home = np.array([g["home_idx"] for g in cfp_games], dtype=np.int32)

        conf_tb2 =np.array([CR.step_row(c.tb_two) for c in self.conferences]
                            or np.zeros((0, CR.N_STEPS)), dtype=np.int8).reshape(-1, CR.N_STEPS)
        conf_tbm = np.array([CR.step_row(c.tb_multi) for c in self.conferences]
                            or np.zeros((0, CR.N_STEPS)), dtype=np.int8).reshape(-1, CR.N_STEPS)
        conf_tbflags = np.array([c.tb_flags for c in self.conferences], dtype=np.int32)

        from .. import selection          # late: lean reads the rating, which reads this
        from ..lean import for_state, step_sds, takes
        known = for_state(self)
        lean = np.zeros(n_teams, dtype=np.float64)
        h2h_depth = p.h2h_depth
        if known.final:
            # The committee has picked the field, so its order stands: steps
            # far wider than any rating apart, and no head to head pass to
            # turn two of them round.
            for i, place in known.poll.items():
                lean[i] = 1000.0 - 10.0 * place
            h2h_depth = 0

        # The committee's ranking, moved a week at a time. The last week
        # before the title games takes in any other game in their week.
        g_week = np.array([g["week"] for g in sim_games], dtype=np.int32)
        steps = known.weeks()
        cut = selection_week(self)
        chain_lo = np.array(steps or [0], dtype=np.int32)
        chain_hi = np.array(steps or [0], dtype=np.int32)
        if steps and cut is not None:
            chain_hi[-1] = cut
        chain_base = np.zeros(n_teams, dtype=np.float64)
        chain_r0 = np.zeros(n_teams, dtype=np.float64)
        chain_ranked = np.zeros(n_teams, dtype=np.uint8)
        h2h_skip = np.zeros((n_teams, n_teams), dtype=np.uint8)
        if known.chained:
            for i, v in known.base().items():
                chain_base[i] = v
            for i, v in known.rated.items():
                chain_r0[i] = v
            for i in known.poll:
                chain_ranked[i] = 1
            idx = {t.school: t.idx for t in self.teams}
            for w, l in known.kept:
                h2h_skip[idx[w], idx[l]] = 1
        weekly = WeeklySystems.stack(
            [sim_system(self, sim_games, self.fcs_games, g_pwin, self.massey,
                        through_week=w) for w in steps[:-1]], n_teams, n_g)

        return KernelInputs(
            rating=rating, conf_id=conf_id, div_id=div_id, is_fbs=is_fbs,
            g_home=g_home, g_away=g_away, g_neutral=g_neutral, g_conf=g_conf,
            g_pwin=g_pwin, g_status=g_status, g_hpts=g_hpts, g_apts=g_apts,
            remaining_idx=remaining_idx, ccg_open=ccg_open, ccg_games=ccg_games,
            fix_seeds=fix_seeds, slot_won=slot_won, cfp_open=cfp_open,
            cfp_home=cfp_home, cfp_games=cfp_games,
            conf_teams_ptr=conf_teams_ptr, conf_teams=conf_teams,
            conf_games_ptr=conf_games_ptr, conf_games=conf_games,
            conf_has_ccg=conf_has_ccg, conf_crowns=conf_crowns, conf_n_div=conf_n_div,
            conf_is_power=conf_is_power, conf_fixed_ccg=conf_fixed,
            conf_ccg_pts=conf_ccg_pts, conf_ccg_home=conf_ccg_home,
            conf_tb2=conf_tb2, conf_tbm=conf_tbm, conf_tbflags=conf_tbflags,
            massey=msys,
            lean=lean, committee_sd=known.sd(p.committee_sd),
            title_sd=known.title_sd(p.committee_sd), h2h_depth=h2h_depth,
            chain_on=bool(known.chained), chain_lo=chain_lo, chain_hi=chain_hi,
            g_week=g_week, chain_base=chain_base, chain_r0=chain_r0,
            chain_ranked=chain_ranked, weekly=weekly, h2h_skip=h2h_skip,
            take=np.array(takes(), dtype=np.float64),
            # scaled like title_sd, so a caller that switched the committee
            # noise off has none here either
            step_sd=np.array(step_sds(), dtype=np.float64)
            * (p.committee_sd / selection.COMMITTEE_SD if selection.COMMITTEE_SD > 0 else 0.0),
            keep=float(selection.KEEP),
            n_teams=n_teams, n_conf=n_conf,
        )


# Building a SeasonState from raw payloads

def last_played_week(state: SeasonState) -> int:
    """The latest week with a result in it, title games included, or 0
    before the season starts."""
    weeks = [g["week"] for g in state.games if g["completed"]]
    return max(weeks) if weeks else 0


def before_week(state: SeasonState, week: int) -> SeasonState:
    """The season with that week's results, and any after it, set aside.

    Simulating this says what the games already played were worth, on the
    same footing as the games still to come. The ratings are today's, so it
    is not what anyone thought at the time.
    """
    games = []
    for g in state.games:
        g = dict(g)
        if g["week"] >= week and g["completed"]:
            g["status"] = TO_SIMULATE
            g["completed"] = False
            g["home_points"] = g["away_points"] = None
        games.append(g)
    # A title game set aside is still set: the same two teams, to play.
    conferences = [dataclasses.replace(c, fixed_ccg=(c.fixed_ccg[0], c.fixed_ccg[1], TO_SIMULATE))
                   if c.fixed_ccg is not None and any(
                       g["is_ccg"] and g["status"] == TO_SIMULATE
                       and (g["home_idx"], g["away_idx"]) == c.fixed_ccg[:2] for g in games)
                   else c for c in state.conferences]
    # The bracket came from the results being set aside, so it goes with them.
    return dataclasses.replace(state, games=games, conferences=conferences,
                               diagnostics=None, postseason=[])


def _stamp(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        when = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)


def carry_ratings(state: SeasonState) -> int:
    """Move ratings for results the published ratings have not seen.

    FPI comes out once a day, so Saturday's games are not in it until Sunday
    morning. Until then a team that just won is still rated where it was on
    Friday and its remaining games are simulated at that strength, which
    holds its playoff odds down until the ratings catch up.

    Each unseen game moves both teams by the share of the surprise FPI moves
    them itself, carry_gain / (week + carry_offset) per point of margin
    beyond what the ratings predicted. See cfbroot.carry.
    """
    stamp = _stamp(state.ratings_updated)
    if stamp is None:
        return 0
    p = state.params
    rating = [t.rating for t in state.teams]
    move: dict[int, float] = {}
    carried = 0
    for g in state.games:
        if g["status"] == TO_SIMULATE or g["is_ccg"]:
            continue
        kick = _stamp(g.get("start_date"))
        if kick is None or kick < stamp:
            continue
        h, a = g["home_idx"], g["away_idx"]
        if not (state.teams[h].is_fbs and state.teams[a].is_fbs):
            continue
        edge = rating[h] - rating[a] + (0.0 if g["neutral"] else p.hfa)
        share = p.carry_gain / (g["week"] + p.carry_offset)
        shift = share * ((g["home_points"] - g["away_points"]) - edge)
        move[h] = move.get(h, 0.0) + shift
        move[a] = move.get(a, 0.0) - shift
        carried += 1
    for idx, delta in move.items():
        state.teams[idx].rating += delta
    state.carried_games = carried
    return carried


def _pick_rating(team_id, name_key: str, fpi_by_id: dict, fpi_map: dict,
                 sp_map: dict) -> tuple[float, str]:
    """Prefer an exact id join; fall back to a normalised name."""
    if team_id is not None and int(team_id) in fpi_by_id:
        return float(fpi_by_id[int(team_id)]), "FPI"
    if name_key in fpi_map:
        return float(fpi_map[name_key]), "FPI"
    if name_key in sp_map:
        return float(sp_map[name_key]), "SP+"
    return float("nan"), "missing"


def build_season(year: int, teams_raw: list[dict], conferences_raw: list[dict],
                 games_raw: list[dict], fpi_raw: list[dict],
                 sp_raw: list[dict] | None = None,
                 params: ModelParams | None = None,
                 recalibrate: bool = True) -> SeasonState:
    # recalibrate only controls whether diagnostics are computed.
    fixed_params = params is not None
    params = params or ModelParams()
    sp_raw = sp_raw or []
    notes: list[str] = []

    # CFBD uses ESPN team ids, so ratings match on id. Names are a fallback.
    fpi_by_id = {int(r["espn_id"]): r["fpi"] for r in fpi_raw
                 if r.get("fpi") is not None and r.get("espn_id") is not None}
    fpi_map = {normalise_name(r.get("team", "")): r["fpi"]
               for r in fpi_raw if r.get("fpi") is not None}
    sp_map = {normalise_name(r.get("team", "")): r["rating"]
              for r in sp_raw if r.get("rating") is not None}

    conf_meta = {c["name"]: c for c in conferences_raw if c.get("name")}

    teams: list[TeamInfo] = []
    by_id: dict[int, int] = {}
    by_name: dict[str, int] = {}
    conf_names: list[str] = []
    conf_index: dict[str, int] = {}

    def conf_idx_for(name: str | None) -> int:
        if not name:
            return -1
        if name not in conf_index:
            conf_index[name] = len(conf_names)
            conf_names.append(name)
        return conf_index[name]

    div_index: dict[tuple[int, str], int] = {}
    conf_divisions: dict[int, list[str]] = {}

    for t in teams_raw:
        school = t.get("school") or t.get("team") or ""
        if not school:
            continue
        idx = len(teams)
        cname = t.get("conference")
        ci = conf_idx_for(cname)
        division = (t.get("division")
                    or CR.division_of(cname, school, year) or None)
        di = -1
        if division and ci >= 0:
            key = (ci, division)
            if key not in div_index:
                conf_divisions.setdefault(ci, [])
                div_index[key] = len(conf_divisions[ci])
                conf_divisions[ci].append(division)
            di = div_index[key]
        name_key = normalise_name(school)
        rating, src = _pick_rating(t.get("id"), name_key, fpi_by_id, fpi_map,
                                   sp_map)
        teams.append(TeamInfo(
            idx=idx, school=school, team_id=t.get("id"),
            abbreviation=t.get("abbreviation") or "", conference=cname,
            conf_idx=ci, division=division, div_idx=di, is_fbs=True,
            rating=rating, rating_source=src, color=t.get("color"),
            logo=(t.get("logos") or [None])[0]))
        if t.get("id") is not None:
            by_id[int(t["id"])] = idx
        by_name[name_key] = idx

    # Teams with no published rating get the FBS median.
    rated = [t.rating for t in teams if np.isfinite(t.rating)]
    fill = float(np.median(rated)) if rated else 0.0
    missing = [t.school for t in teams if not np.isfinite(t.rating)]
    for t in teams:
        if not np.isfinite(t.rating):
            t.rating = fill
            t.rating_source = "imputed"
    if missing:
        notes.append(
            f"{len(missing)} FBS team(s) had no published rating and were set to the "
            f"FBS median: {', '.join(sorted(missing)[:6])}"
            + (" ..." if len(missing) > 6 else ""))

    def ensure_team(team_id, name, conference, abbr=None, logo=None) -> int:
        """Register a non-FBS opponent on first sight, with its logo and short
        name when the source gave them (ESPN does; CFBD does not)."""
        if team_id is not None and int(team_id) in by_id:
            return by_id[int(team_id)]
        key = normalise_name(name or "")
        if key and key in by_name:
            return by_name[key]
        idx = len(teams)
        teams.append(TeamInfo(idx=idx, school=name or f"Unknown {idx}",
                              team_id=int(team_id) if team_id is not None else None,
                              abbreviation=abbr or "",
                              conference=conference, conf_idx=-1, is_fbs=False,
                              rating=params.fcs_rating, rating_source="fcs-default",
                              logo=logo or None))
        if team_id is not None:
            by_id[int(team_id)] = idx
        if key:
            by_name[key] = idx
        return idx

    # Games
    games: list[dict] = []
    max_week = max((int(g.get("week") or 0) for g in games_raw), default=0)
    for g in games_raw:
        # A title game ESPN lists before both teams are known is not a game
        # yet. Kept, its open side became an FCS team the other side nearly
        # always beat, an extra regular-season win on top of the title game
        # the simulation plays from the standings anyway.
        if (unset_side(g.get("home_id"), g.get("home_team"))
                or unset_side(g.get("away_id"), g.get("away_team"))):
            continue
        hi = ensure_team(g.get("home_id"), g.get("home_team"), g.get("home_conference"),
                         g.get("home_abbr"), g.get("home_logo"))
        ai = ensure_team(g.get("away_id"), g.get("away_team"), g.get("away_conference"),
                         g.get("away_abbr"), g.get("away_logo"))
        if not (teams[hi].is_fbs or teams[ai].is_fbs):
            continue
        hp, ap = g.get("home_points"), g.get("away_points")
        completed = bool(g.get("completed")) and hp is not None and ap is not None
        if completed and hp == ap:
            completed = False  # a tie is not a real outcome; treat as unplayed
        status = HOME_WON if (completed and hp > ap) else (
            AWAY_WON if completed else TO_SIMULATE)
        note_txt = g.get("notes") or ""
        # A title game is a "championship" game between two FBS teams in the
        # same conference. CFBD doesn't set conference_game on these.
        is_ccg = bool(
            CCG_PATTERN.search(note_txt)
            and teams[hi].is_fbs and teams[ai].is_fbs
            and teams[hi].conf_idx >= 0
            and teams[hi].conf_idx == teams[ai].conf_idx)
        games.append({
            "game_id": g.get("id"),
            "week": int(g.get("week") or max_week),
            "season_type": g.get("season_type", "regular"),
            "start_date": g.get("start_date"),
            "time_set": bool(g.get("time_set", True)),
            "home_idx": hi, "away_idx": ai,
            "home": teams[hi].school, "away": teams[ai].school,
            "neutral": bool(g.get("neutral_site")),
            "conference_game": bool(g.get("conference_game")),
            "broadcast": g.get("broadcast") or "",
            "home_points": hp, "away_points": ap,
            "status": status, "completed": completed,
            "is_ccg": is_ccg, "notes": note_txt,
            "sim_idx": -1, "pwin_home": float("nan"),
        })

    # A second regular-season meeting of two conference members does not
    # count in the standings. That is the Pac-12's week-13 flex game, played
    # outside its seven-game round robin; nobody else has one.
    met = set()
    for g in sorted(games, key=lambda g: (g["week"], g["start_date"] or "")):
        if not g["conference_game"] or g["is_ccg"]:
            continue
        pair = frozenset((g["home_idx"], g["away_idx"]))
        if pair in met or not CR.counts_in_standings(g["home"], g["away"]):
            g["conference_game"] = False
        met.add(pair)

    # Conferences
    conferences: list[ConferenceInfo] = []
    for i, name in enumerate(conf_names):
        meta = conf_meta.get(name, {})
        members = [t.idx for t in teams if t.conf_idx == i and t.is_fbs]
        independent = "independent" in name.lower()
        has_ccg = (len(members) >= 4 and name not in NO_CCG_CONFERENCES
                   and not independent)
        rules = CR.title_rules(name, year)
        conferences.append(ConferenceInfo(
            idx=i, name=name, abbreviation=meta.get("abbreviation") or name,
            is_power=name in POWER_CONFERENCES, has_ccg=has_ccg,
            crowns_champion=not independent and len(members) >= 2,
            divisions=conf_divisions.get(i, []), team_idxs=members,
            tb_two=rules.two, tb_multi=rules.multi, tb_flags=rules.flags))

    # A scheduled or played title game replaces the simulated matchup.
    for g in games:
        if not g["is_ccg"]:
            continue
        ci = teams[g["home_idx"]].conf_idx
        if ci >= 0 and teams[g["away_idx"]].conf_idx == ci:
            conferences[ci].fixed_ccg = (g["home_idx"], g["away_idx"], g["status"])

    # FPI's error about a team shrinks as it sees results, so the rating
    # error in use depends on how many weeks have been played. Parameters
    # passed in by the caller are used exactly as given.
    if not fixed_params:
        pending = [g["week"] for g in games
                   if g["status"] == TO_SIMULATE and not g["is_ccg"]]
        current = min(pending) if pending else max((g["week"] for g in games), default=0) + 1
        params = dataclasses.replace(params, rating_sd=params.team_error(current - 1))

    state = SeasonState(year=year, teams=teams, conferences=conferences, games=games,
                        params=params, rating_label="FPI", notes=notes)

    if recalibrate:
        played = [g for g in games
                  if g["status"] != TO_SIMULATE and not g["is_ccg"]
                  and teams[g["home_idx"]].is_fbs and teams[g["away_idx"]].is_fbs]
        state.diagnostics = evaluate(
            [teams[g["home_idx"]].rating for g in played],
            [teams[g["away_idx"]].rating for g in played],
            [g["neutral"] for g in played],
            [g["home_points"] - g["away_points"] for g in played],
            state.params)

    return state
