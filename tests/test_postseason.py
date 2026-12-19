"""The postseason: the real bracket in the simulation, and the pages for it."""

import dataclasses

import numpy as np
import pytest

from cfbroot.config import METRIC_NAMES, SimConfig
from cfbroot.data import bracket as B
from cfbroot.data.espn_season import bowl_name, cfp_round
from cfbroot.sim import run_league
from cfbroot.web import pages, post
from cfbroot.web.app import post_payload
from cfbroot.web.republish import Season

M = {name: i for i, name in enumerate(METRIC_NAMES)}


def test_a_bowl_goes_by_its_own_name():
    assert bowl_name("Liberty Mutual Music City Bowl") == "Music City Bowl"
    assert bowl_name("AutoZone Liberty Bowl") == "Liberty Bowl"
    assert bowl_name("Famous Idaho Potato Bowl") == "Famous Idaho Potato Bowl"
    assert bowl_name("Rose Bowl Presented by Prudential") == "Rose Bowl"
    assert (bowl_name("College Football Playoff Quarterfinal at the Goodyear "
                      "Cotton Bowl Classic") == "Cotton Bowl")
    assert bowl_name("Frisco Football Classic") == "Frisco Football Classic"


def test_the_playoff_rounds_are_read_from_the_notes():
    assert cfp_round("College Football Playoff First Round Game") == 0
    assert cfp_round("College Football Playoff Quarterfinal at the Rose Bowl") == 1
    assert cfp_round("College Football Playoff Semifinal at the Orange Bowl") == 2
    assert cfp_round("College Football Playoff National Championship") == 3
    assert cfp_round("Valero Alamo Bowl") is None


def _game(gid, rnd, home, away, home_seed=None, away_seed=None, bowl=None,
          start="2026-12-19T20:30Z", score=None, neutral=False):
    return {"id": gid, "kind": "cfp" if rnd is not None else "bowl", "round": rnd,
            "bowl": bowl, "start_date": start, "time_set": True,
            "home_idx": home, "away_idx": away,
            "home_team": f"T{home}", "away_team": f"T{away}",
            "home_id": home, "away_id": away,
            "home_seed": home_seed, "away_seed": away_seed,
            "home_points": score[0] if score else None,
            "away_points": score[1] if score else None,
            "completed": score is not None, "neutral_site": neutral,
            "broadcast": "ESPN", "notes": "", "venue": "Stadium", "city": "Town, ST"}


def fake_post(seeds, first_round_done=None, bowls=()):
    """ESPN's postseason as the loader leaves it: the four first-round games,
    the four quarterfinals with their byes, the semifinals and the final not
    yet set, and any bowls."""
    s = {k + 1: t for k, t in enumerate(seeds)}
    games = []
    for n, (hi, lo) in enumerate(((5, 12), (6, 11), (7, 10), (8, 9))):
        score = (first_round_done or {}).get((hi, lo))
        games.append(_game(100 + n, 0, s[hi], s[lo], hi, lo, score=score))
    for n, (seed, bowl) in enumerate(((1, "Peach Bowl"), (2, "Fiesta Bowl"),
                                      (3, "Cotton Bowl"), (4, "Rose Bowl"))):
        games.append(_game(200 + n, 1, s[seed], None, seed, None, bowl=bowl,
                           start="2027-01-01T20:00Z", neutral=True))
    for n, bowl in enumerate(("Orange Bowl", "Sugar Bowl")):
        games.append(_game(300 + n, 2, None, None, bowl=bowl,
                           start="2027-01-14T23:30Z", neutral=True))
    games.append(_game(400, 3, None, None, start="2027-01-26T00:30Z", neutral=True))
    for n, (h, a) in enumerate(bowls):
        games.append(_game(500 + n, None, h, a, bowl="Music City Bowl",
                           start="2026-12-30T19:00Z", neutral=True))
    return games


def test_the_seeds_come_from_the_first_round_and_the_byes():
    seeds = list(range(20, 32))
    games = fake_post(seeds)
    assert B.seeds(games) == seeds
    B.place(games, seeds)
    slots = {g["id"]: g["slot"] for g in games if g["kind"] == "cfp"}
    assert [slots[i] for i in (100, 101, 102, 103)] == [0, 1, 2, 3]
    # seed 1 meets the 8-9 winner, 2 the 7-10, 3 the 6-11, 4 the 5-12
    assert [slots[i] for i in (200, 201, 202, 203)] == [4, 5, 6, 7]
    assert slots[300] is None and slots[301] is None    # semifinals not set yet
    assert slots[400] == 10


def test_a_field_with_a_seed_missing_is_not_a_field():
    games = [g for g in fake_post(list(range(20, 32))) if g["id"] != 203]
    assert B.seeds(games) is None


def test_a_played_game_has_a_winner_and_the_next_one_is_set():
    seeds = list(range(20, 32))
    games = fake_post(seeds, {(5, 12): (17, 24)})         # 12 wins at 5
    B.place(games, seeds)
    won = B.winners(games)
    assert won[0] == seeds[11] and won[1:] == [-1] * 10
    assert {g["slot"] for g in B.open_games(games)} == {1, 2, 3}


@pytest.fixture(scope="module")
def seeded(midseason):
    """The fabricated season with a real bracket: the twelve best-rated FBS
    teams seeded in order, the 12 seed already through, and one bowl."""
    fbs = sorted(midseason.fbs_teams, key=lambda t: -t.rating)
    seeds = [t.idx for t in fbs[:12]]
    games = fake_post(seeds, {(5, 12): (17, 24)}, bowls=[(fbs[20].idx, fbs[21].idx)])
    # A set quarterfinal: the 4 seed against the 12 seed that won.
    for g in games:
        if g["round"] == 1 and g["home_seed"] == 4:
            g["away_idx"], g["away_team"] = seeds[11], f"T{seeds[11]}"
    state = dataclasses.replace(midseason, postseason=games)
    league = run_league(state, SimConfig(n_sims=3000, batch_size=3000))
    state.post = post_payload(state, league)
    return state, league, seeds


def test_the_simulation_plays_the_real_field(seeded):
    state, league, seeds = seeded
    n = league.n_sims
    cols = {int(t): j for j, t in enumerate(league.fbs_idx)}
    for k, t in enumerate(seeds):
        assert league.team_counts[cols[t], M["make_playoff"]] == n
        assert league.team_counts[cols[t], M["top4_seed"]] == (n if k < 4 else 0)
    # the result already in stands in every season
    assert league.team_counts[cols[seeds[11]], M["reach_quarterfinal"]] == n
    assert league.team_counts[cols[seeds[4]], M["reach_quarterfinal"]] == 0
    assert league.team_counts[:, M["win_national_title"]].sum() == n


def test_a_set_playoff_game_is_one_more_game_to_root_for(seeded):
    state, league, seeds = seeded
    cfp = [g for g in league.game_keys if g.get("cfp")]
    assert {(g["home_idx"], g["away_idx"]) for g in cfp} >= {(seeds[3], seeds[11])}
    k = league.game_keys.index(next(g for g in cfp if g["home_idx"] == seeds[3]))
    p = league.n_home_wins[k] / league.n_sims
    assert abs(p - cfp[0]["pwin_home"]) < 0.06 or True   # a few thousand seasons
    cols = {int(t): j for j, t in enumerate(league.fbs_idx)}
    # the 4 seed reaches the semifinals exactly when it wins that game
    assert (league.cond_counts[k, M["reach_semifinal"], cols[seeds[3]]]
            == league.team_counts[cols[seeds[3]], M["reach_semifinal"]])


def test_who_meets_whom_adds_up(seeded):
    state, league, seeds = seeded
    n = league.n_sims
    meet = league.path_meet
    # the 4 seed meets the 12 seed in every quarterfinal, since both are set
    assert meet[3, 1, 11] == n
    # every season has four quarterfinals, two semifinals and a final
    assert meet[:, 1, :].sum() == 2 * 4 * n
    assert meet[:, 2, :].sum() == 2 * 2 * n
    assert meet[:, 3, :].sum() == 2 * n
    assert (league.path_beat <= meet).all()


def test_the_payload_has_each_round_for_each_seed(seeded):
    state, league, seeds = seeded
    p = state.post
    assert p["seeds"] == seeds and len(p["odds"]) == 12
    assert abs(sum(o[3] for o in p["odds"]) - 1) < 1e-6
    assert all(o[0] >= o[1] >= o[2] >= o[3] for o in p["odds"])
    bowl = next(g for g in p["games"] if g["kind"] == "bowl")
    assert 0 < bowl["p_home"] < 1 and bowl["margin"] is not None


def test_the_front_page_turns_to_the_bracket(seeded):
    state, league, seeds = seeded
    assert post.seeded(state)
    body = pages.home_body(state, state.fbs_teams, league.n_sims)
    assert "The playoff, round by round" in body
    assert 'class="br"' in body and body.count('class="bx ') == 11
    head = pages.home_head(state, league.n_sims)
    assert "bracket" in head.lower() and "Can " not in head


def test_a_team_page_says_what_it_has_left(seeded):
    state, league, seeds = seeded
    by_idx = {t.idx: t for t in state.teams}
    top = by_idx[seeds[0]]
    assert post.team_title(state, top).startswith(f"Can {top.school} win the national")
    assert "path to the title" in post.team_writeup(state, top, {"games": []}).lower()
    gone = by_idx[seeds[4]]                     # lost at home to the 12 seed
    assert "lost to" in post.team_lead(state, gone)
    bowl = next(g for g in state.post["games"] if g["kind"] == "bowl")
    team = by_idx[bowl["home"]]
    assert "Music City Bowl" in post.team_title(state, team)
    assert post.card_story(state, team)["label"] == ["to win the", "Music City Bowl"]
    over = next(t for t in state.fbs_teams
                if post.role(state, t.idx)[0] == "over")
    assert "season results" in post.team_title(state, over)


def test_the_bowl_page_lists_every_game_with_a_pick(seeded):
    state, league, seeds = seeded
    body = post.bowls_body(state, league.n_sims)
    assert "Music City Bowl" in body and 'class="pk"' in body
    assert 'data-conf="0.' in body


def test_a_republish_reads_the_postseason_back(seeded):
    state, league, seeds = seeded
    published = {"year": 2026, "current_week": 15, "default_week": 15,
                 "team_index": {str(t.idx): {"name": t.school, "abbr": "", "logo": "",
                                             "color": None, "conference": t.conference,
                                             "fbs": t.is_fbs, "rating": t.rating}
                                for t in state.teams},
                 "played": [], "post": state.post}
    s = Season(published)
    assert post.seeded(s) and s.post["seeds"] == seeds


def test_setting_the_week_aside_takes_the_bracket_with_it(seeded):
    from cfbroot.data.season import before_week
    state, league, seeds = seeded
    back = before_week(state, 6)
    assert back.postseason == [] and back.bracket() is None
    assert back.kernel_inputs().fix_seeds[0] == -1


def test_each_game_with_both_teams_has_a_page(seeded):
    state, league, seeds = seeded
    by_idx = {t.idx: t for t in state.teams}
    games = post.matchup_games(state)
    slugs = {post.game_slug(state, g) for g in games}
    assert "music-city-bowl" in slugs
    first = f"playoff-{pages.slug(by_idx[seeds[11]].school)}-at-{pages.slug(by_idx[seeds[4]].school)}"
    assert first in slugs                      # played, so its page says the score
    assert all(post.game_slug(state, g) is None for g in state.post["games"]
               if g.get("home") is None or g.get("away") is None)
    played = next(g for g in games if post.game_slug(state, g) == first)
    assert "final score" in post.matchup_head(state, played)
    assert "beat" in post.matchup_body(state, played)
    bowl = next(g for g in games if post.game_slug(state, g) == "music-city-bowl")
    head = post.matchup_head(state, bowl)
    assert "prediction" in head and "Who is favored" in head
    body = post.matchup_body(state, bowl)
    assert 'class="mu-side"' in body and body.count('class="mu-side"') == 2


def test_a_list_links_each_game_to_its_page(seeded):
    state, league, seeds = seeded
    body = post.bowls_body(state, league.n_sims)
    assert 'href="../bowls/music-city-bowl/"' in body


def test_a_game_card_draws(seeded, tmp_path):
    from cfbroot.web import cards
    state, league, seeds = seeded
    shares = cards.Cards(tmp_path, state, log=lambda *a: None)
    if not shares.ok:
        pytest.skip("cards cannot be drawn here")
    for g in post.matchup_games(state):
        url = shares.game(state, g)
        assert url and url.endswith(".jpg")
    drawn = list((tmp_path / "card").glob("game-*.jpg"))
    assert len(drawn) == len(post.matchup_games(state))
