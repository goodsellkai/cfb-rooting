"""The committee's ranking, carried into the simulation."""

import dataclasses
import itertools

import numpy as np

from cfbroot import lean, massey, selection
from cfbroot.config import METRIC_NAMES, SimConfig
from cfbroot.sim import run_league
from cfbroot.sim.sample import committee_now

PLAYOFF = METRIC_NAMES.index("make_playoff")


def model_order(state, through):
    """The model's own order on the games through a week, as team indices."""
    ratings = massey.rate_season(state, extra_games=state.fcs_games, through_week=through)
    idx = {t.school: t.idx for t in state.fbs_teams}
    return [idx[s] for s in selection.rank_teams(state, ratings, through_week=through).order]


def promoted(state, through, frm=13, to=3):
    """A committee top 25 that is the model's with one team moved up."""
    order = model_order(state, through)[:25]
    team = order.pop(frm - 1)
    order.insert(to - 1, team)
    return team, {i: k + 1 for k, i in enumerate(order)}


def with_poll(state, week, poll):
    return dataclasses.replace(state, cfp_polls={week: poll})


def test_a_gap_is_the_rating_at_the_committees_place_less_the_teams_own():
    vals = {"A": 1.0, "B": 0.8, "C": 0.5, "D": 0.1}
    got = lean.gaps(vals, {"A": 1, "C": 2, "B": 3})
    assert got["A"] == 0.0
    assert np.isclose(got["C"], 0.3) and np.isclose(got["B"], -0.3)
    assert got["D"] == 0.0          # neither ranks it


def test_a_team_the_committee_left_out_is_taken_to_be_26th():
    vals = {f"T{i:02d}": 3.0 - 0.1 * i for i in range(30)}
    poll = {t: i for i, t in enumerate(sorted(vals)[1:26], 1)}      # all but the model's first
    got = lean.gaps(vals, poll)
    assert np.isclose(got["T00"], vals["T25"] - vals["T00"])


def test_the_season_takes_the_committees_newest_ranking(midseason):
    week = midseason.current_week()
    team, poll = promoted(midseason, week - 1)
    known = lean.for_state(with_poll(midseason, week, poll))
    assert known.week == week
    assert known.gap[team] > 0
    assert known.left == massey.selection_week(midseason) + 1 - week
    assert lean.for_state(midseason).week is None


def test_a_ranking_made_after_games_the_season_has_not_seen_is_passed_over(midseason):
    week = midseason.current_week()
    _, poll = promoted(midseason, week - 1)
    assert lean.for_state(with_poll(midseason, week + 1, poll)).week is None
    both = dataclasses.replace(midseason, cfp_polls={week: poll, week + 1: poll})
    assert lean.for_state(both).week == week


def test_a_week_moves_a_team_by_what_kind_of_week_it_had():
    # A, B and C are each 0.1 below where the committee had them, and the
    # week's games moved each one's rating by 0.2.
    base = {"A": 1.1, "B": 1.1, "C": 1.1}
    before = {"A": 1.0, "B": 1.0, "C": 1.0}
    after = {"A": 1.2, "B": 1.2, "C": 1.2}
    kind = {"B": lean.RANKED_WIN, "C": lean.LOSS}
    got = lean.update(base, before, after, kind)
    kept = 1.0 + selection.KEEP * 0.1
    assert np.isclose(got["A"], kept + selection.TAKE_QUIET * 0.2)
    assert np.isclose(got["B"], kept + selection.TAKE_RANKED_WIN * 0.2)
    assert np.isclose(got["C"], kept + selection.TAKE_LOSS * 0.2)
    # a team with nothing to go on keeps the model's rating
    assert np.isclose(lean.update({}, {}, {"D": 0.5}, {})["D"], 0.5)


def test_a_loss_counts_before_a_win_over_a_ranked_team():
    played = [("A", "B"), ("C", "A"), ("D", "E"), ("F", "G")]
    got = lean.kinds(played, ranked={"B", "G"})
    assert got["A"] == lean.LOSS            # beat a ranked team, then lost
    assert got["B"] == lean.LOSS
    assert got["F"] == lean.RANKED_WIN
    assert got.get("D", lean.QUIET) == lean.QUIET
    assert got.get("Z", lean.QUIET) == lean.QUIET   # no game


def test_noise_switched_off_stays_off(midseason):
    known = lean.Lean(week=11, gap={}, left=3)
    assert known.sd(0.05) == 0.0            # every week has its own instead
    assert known.title_sd(0.0) == 0.0
    assert lean.Lean().sd(0.05) == 0.05     # no ranking, no change
    assert lean.Lean().title_sd(0.05) == 0.0
    quiet = dataclasses.replace(midseason, params=dataclasses.replace(
        midseason.params, committee_sd=0.0))
    assert not quiet.kernel_inputs().step_sd.any()


def test_the_ranking_moves_once_a_week_until_the_title_games():
    assert lean.Lean(week=11, gap={}, left=4).weeks() == [11, 12, 13]
    assert lean.Lean(week=13, gap={}, left=2).weeks() == [13]
    held = lean.Lean(week=14, gap={}, left=1)
    assert held.holds and held.chained and held.weeks() == []
    final = lean.Lean(week=15, gap={}, left=0, final=True)
    assert not final.chained and final.weeks() == []
    assert not lean.Lean().chained


def test_a_game_the_committee_ranked_against_is_not_swapped_again(midseason):
    week = midseason.current_week()
    names = {t.idx: t.school for t in midseason.teams}
    # A game already played, ranked the way round its result is not.
    g = next(g for g in midseason.games if g["status"] != 0 and not g["is_ccg"]
             and g["week"] < week and midseason.teams[g["home_idx"]].is_fbs
             and midseason.teams[g["away_idx"]].is_fbs)
    won, lost = ((g["home_idx"], g["away_idx"]) if g["status"] == 1
                 else (g["away_idx"], g["home_idx"]))
    order = [i for i in model_order(midseason, week - 1) if i not in (won, lost)][:23]
    poll = {i: k + 1 for k, i in enumerate(order[:10] + [lost, won] + order[10:])}
    known = lean.for_state(with_poll(midseason, week, poll))
    assert (names[won], names[lost]) in known.kept
    vals = {names[i]: 30.0 - r for i, r in poll.items()}
    plain = selection.rank_teams(midseason, vals, through_week=week - 1).order
    kept = selection.rank_teams(midseason, vals, through_week=week - 1,
                                kept=known.kept).order
    assert plain.index(names[won]) < plain.index(names[lost])
    assert kept.index(names[lost]) < kept.index(names[won])


def test_teams_that_keep_winning_keep_their_order(midseason):
    # The committee's ranking is the model's with one team moved up. In the
    # simulated ranking after the next week's games, two teams that both won
    # without beating a ranked team almost never swap from four or more
    # places apart, and hardly ever drop three places.
    from cfbroot.sim.sample import sample_season, weekly_systems
    week = midseason.current_week()
    _, poll = promoted(midseason, week - 1)
    state = with_poll(midseason, week, poll)
    ki = state.kernel_inputs()
    weekly = weekly_systems(state, ki)
    far = pairs = drops = quiet_n = 0
    for seed in range(12):
        one = sample_season(state, seed=seed, ki=ki, weekly=weekly)
        res = [(g["home"], g["away"]) if g["home_points"] > g["away_points"]
               else (g["away"], g["home"]) for g in one["games"] if g["week"] == week]
        kind = lean.kinds(res, set(poll))
        quiet = [i for i in poll if kind.get(i, lean.QUIET) == lean.QUIET]
        after = {i: k + 1 for k, i in enumerate(one["polls"][str(week)])}
        for x, y in itertools.combinations(quiet, 2):
            if abs(poll[x] - poll[y]) >= 4:
                pairs += 1
                far += (poll[x] - poll[y]) * (after.get(x, 26) - after.get(y, 26)) < 0
        drops += sum(after.get(i, 26) - poll[i] >= 3 for i in quiet)
        quiet_n += len(quiet)
    assert pairs and far / pairs < 0.02
    assert drops / quiet_n < 0.05


def test_in_title_game_week_only_the_title_game_teams_move(midseason):
    # The committee ranked everyone before the title games. The teams in
    # none of them keep their order however the games go, give or take a
    # head to head swap the moved teams open up (with noise on every team
    # they were five places out, up to ten); the teams in one move about.
    from cfbroot.sim.sample import sample_season
    before, cut, order = championship_week(midseason, played=False)
    poll = {i: k + 1 for k, i in enumerate(order[:25])}
    state = dataclasses.replace(before, cfp_polls={cut: poll})
    assert lean.for_state(state).holds
    ki = state.kernel_inputs()
    assert ki.committee_sd == 0.0 and ki.title_sd > 0
    moved = False
    for seed in range(8):
        one = sample_season(state, seed=seed, ki=ki)
        title = {i for g in one["title_games"] for i in (g["home"], g["away"])}
        ranked = [r["team"] for r in one["ranking"]][:30]
        rest = [i for i in ranked if i not in title]
        want = sorted(rest, key=order.index)
        assert max(abs(rest.index(t) - want.index(t)) for t in rest) <= 2
        moved |= [i for i in ranked if i in title] != sorted(
            (i for i in ranked if i in title), key=order.index)
    assert moved


def test_the_projection_gives_the_committees_order_back_until_games_are_played(midseason):
    week = midseason.current_week()
    team, poll = promoted(midseason, week - 1)
    proj = committee_now(with_poll(midseason, week, poll))
    assert proj["since"] is None
    assert proj["order"].index(team) + 1 == poll[team]
    alone = committee_now(midseason)
    assert alone["since"] is None
    assert alone["order"].index(team) + 1 > poll[team]


def test_the_projection_is_ahead_of_the_committee_after_a_week_of_games(midseason):
    week = midseason.current_week() - 1         # a ranking from before the last games
    team, poll = promoted(midseason, week - 1)
    proj = committee_now(with_poll(midseason, week, poll))
    assert proj["since"] == week
    alone = committee_now(midseason)
    assert proj["order"].index(team) < alone["order"].index(team)


def test_the_simulation_follows_the_committee(midseason):
    week = midseason.current_week()
    order = model_order(midseason, week - 1)
    team = order[14]
    poll = {i: k + 1 for k, i in enumerate([team] + [i for i in order[:25] if i != team][:24])}
    state = with_poll(midseason, week, poll)
    ki = state.kernel_inputs()
    assert ki.chain_on and ki.chain_base[team] > ki.chain_r0[team]
    assert not midseason.kernel_inputs().chain_on
    cfg = SimConfig(n_sims=3000, batch_size=3000, seed=5)
    col = {int(i): j for j, i in enumerate(np.flatnonzero(ki.is_fbs))}[team]
    liked = run_league(state, cfg).team_counts[col, PLAYOFF]
    alone = run_league(midseason, cfg).team_counts[col, PLAYOFF]
    assert liked > alone


def championship_week(state, played):
    """The season with its last week made the title games' week: every game
    before it played, one title game between the top two, played or not."""
    cut = massey.selection_week(state)
    games = [dict(g) for g in state.games]
    for g in games:
        if g["status"] == 0:
            g.update(status=1, completed=True, home_points=24, away_points=17)
    order = model_order(dataclasses.replace(state, games=games), cut - 1)
    a, b = state.teams[order[0]], state.teams[order[1]]
    games.append({**games[0], "game_id": -1, "week": cut, "is_ccg": True,
                  "home_idx": a.idx, "away_idx": b.idx, "home": a.school, "away": b.school,
                  "neutral": True, "status": 2 if played else 0, "completed": played,
                  "home_points": 10 if played else None,
                  "away_points": 31 if played else None})
    return dataclasses.replace(state, games=games), cut, order


def test_the_week_the_committee_has_seen_stops_for_the_title_games(midseason):
    assert lean.seen_week(midseason) == midseason.current_week() - 1
    before, cut, _ = championship_week(midseason, played=False)
    after, _, _ = championship_week(midseason, played=True)
    assert lean.seen_week(before) == cut - 1
    assert lean.seen_week(after) == cut


def test_the_projection_goes_on_past_the_title_games(midseason):
    after, cut, order = championship_week(midseason, played=True)
    poll = {i: k + 1 for k, i in enumerate(order[:25])}
    proj = committee_now(dataclasses.replace(after, cfp_polls={cut: poll}))
    assert proj["final"] and proj["since"] == cut and proj["week"] == cut
    # the winner goes past the team it beat, and nobody else moves
    assert proj["order"][:2] == [order[1], order[0]]
    assert proj["order"][2:25] == order[2:25]
    assert order[1] in proj["leaders"].values()


def test_the_final_ranking_stands_once_it_is_out(midseason):
    after, cut, order = championship_week(midseason, played=True)
    final = [order[3], order[1], order[0]] + [i for i in order[4:26]]
    poll = {i: k + 1 for k, i in enumerate(final)}
    state = dataclasses.replace(after, cfp_polls={cut + 1: poll})
    known = lean.for_state(state)
    assert known.final and not known.holds
    proj = committee_now(state)
    assert proj["final"] and proj["since"] is None
    assert proj["order"][:25] == final
    ki = state.kernel_inputs()
    assert ki.committee_sd == 0.0 and ki.h2h_depth == 0
    league = run_league(state, SimConfig(n_sims=400, batch_size=400, seed=2))
    col = {int(i): j for j, i in enumerate(np.flatnonzero(ki.is_fbs))}
    ranks = [int(np.argmax(league.rank_hist[col[i]])) for i in final]
    assert ranks == sorted(ranks) and len(set(ranks)) == len(ranks)
    assert all(league.rank_hist[col[i]].max() == 400 for i in final)


def test_a_sample_season_ranks_the_weeks_played_as_they_were(midseason):
    from cfbroot.sim.sample import sample_season, weekly_systems
    played = lean.seen_week(midseason)            # the last week whose games are in
    order = model_order(midseason, played - 1)
    real = [order[3], order[0], order[2], order[1]] + order[4:25]
    # The committee ranked the teams after the week before; the latest week is played.
    state = with_poll(midseason, played, {i: k + 1 for k, i in enumerate(real)})
    ki = state.kernel_inputs()
    weekly = weekly_systems(state, ki)
    proj = committee_now(state, ki, weekly)
    assert proj["since"] == played
    seasons = [sample_season(state, seed=s, ki=ki, weekly=weekly) for s in (1, 2, 3)]
    for one in seasons:
        assert one["polls_actual"] == [played - 1]
        assert one["polls"][str(played - 1)] == real
        # the week played since is the projection, the same in every season
        assert one["polls"][str(played)] == proj["order"][:25]
    # the weeks after go on from there, and differ from season to season
    later = [str(w) for w in range(played + 1, played + 4) if str(w) in seasons[0]["polls"]]
    assert later and any(seasons[0]["polls"][w] != seasons[1]["polls"][w] for w in later)
    # a season replayed from the start takes none of it
    fresh = sample_season(state, seed=1, from_start=True, ki=ki, weekly=weekly)
    assert fresh["polls_actual"] == []
    assert fresh["polls"][str(played - 1)] != real
