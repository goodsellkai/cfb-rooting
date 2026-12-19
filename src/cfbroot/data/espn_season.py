"""Teams, conferences and games from ESPN's public scoreboard.

CollegeFootballData meters its API at 1,000 calls a month, which a site
rebuilt hourly runs through. ESPN has the same games, does not meter them, and
uses the same team ids, so this hands back the shapes CFBDSource does and
nothing downstream can tell the difference.
"""

from __future__ import annotations

import datetime as dt
import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import cache

SCOREBOARD = ("https://site.api.espn.com/apis/site/v2/sports/football/"
              "college-football/scoreboard?dates={year}&week={week}"
              "&seasontype=2&groups={group}&limit=500")
FBS, FCS = 80, 81
WEEKS = range(1, 18)
# Conference championship week. Every regular season runs at least this far,
# and Army-Navy can be the week after.
LAST_FULL_WEEK = 14
LAST_WEEK = 15
# The site API refuses browser-like user agents and accepts plain ones.
_HEADERS = {"User-Agent": "curl/8.9.1"}

# ESPN's conference ids for FBS, under the names CFBD uses for them.
FBS_CONFERENCES = {
    1: ("ACC", "ACC"), 4: ("Big 12", "B12"), 5: ("Big Ten", "B1G"),
    8: ("SEC", "SEC"), 9: ("Pac-12", "PAC"), 12: ("Conference USA", "CUSA"),
    15: ("Mid-American", "MAC"), 17: ("Mountain West", "MWC"),
    18: ("FBS Independents", "IND"), 37: ("Sun Belt", "SBC"),
    151: ("American Athletic", "AAC"),
}

# How long a week's games are kept before asking again. A week that is over
# does not change; one still being played does.
TTL_FINISHED = 7 * 86400
TTL_LIVE = 10 * 60
TTL_IDLE = 3 * 3600


class ESPNSeasonError(RuntimeError):
    pass


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers=_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        raise ESPNSeasonError(f"ESPN scoreboard request failed: {exc}") from exc


def _events(year: int, week: int, group: int, *, live: bool, force: bool) -> list:
    key = {"year": year, "week": week, "group": group}

    def go():
        return _get(SCOREBOARD.format(year=year, week=week, group=group)).get(
            "events") or []

    events = cache.get_or_fetch("espn_scoreboard", key, TTL_FINISHED, go,
                                force=force)
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    unsettled = any(
        not e["competitions"][0]["status"]["type"].get("completed")
        and (e.get("date") or "") < now
        for e in events)
    upcoming = any(not e["competitions"][0]["status"]["type"].get("completed")
                   for e in events)
    # An empty week is more often ESPN answering badly than a week with no
    # games, so it is not kept for long either.
    if unsettled or upcoming or not events:
        # Something here can still change, so the long copy will not do.
        events = cache.get_or_fetch("espn_scoreboard", key,
                                    TTL_LIVE if live else TTL_IDLE, go)
    return events


def _game(e: dict, week: int) -> dict:
    c = e["competitions"][0]
    side = {x["homeAway"]: x for x in c["competitors"]}
    done = bool(c["status"]["type"].get("completed"))

    def team(s):
        t = side[s]["team"]
        conf = FBS_CONFERENCES.get(int(t.get("conferenceId") or -1))
        return int(t["id"]), t.get("location") or t.get("displayName"), (
            conf[0] if conf else None)

    def points(s):
        v = side[s].get("score")
        return int(v) if done and v not in (None, "") else None

    hid, hname, hconf = team("home")
    aid, aname, aconf = team("away")
    # Kept for every side, so an FCS opponent, which never appears in the team
    # list, still gets its logo and short name.
    look = {s: {"abbr": side[s]["team"].get("abbreviation") or "",
                "logo": side[s]["team"].get("logo") or ""} for s in ("home", "away")}
    notes = [n.get("headline") for n in c.get("notes") or [] if n.get("headline")]
    tv = [n for b in c.get("broadcasts") or [] for n in b.get("names") or []]
    return {
        "id": int(e["id"]), "week": week, "season_type": "regular",
        "start_date": e.get("date"),
        "time_set": bool(c.get("timeValid", True)),
        "home_id": hid, "home_team": hname, "home_conference": hconf,
        "away_id": aid, "away_team": aname, "away_conference": aconf,
        "home_abbr": look["home"]["abbr"], "home_logo": look["home"]["logo"],
        "away_abbr": look["away"]["abbr"], "away_logo": look["away"]["logo"],
        "home_points": points("home"), "away_points": points("away"),
        "completed": done, "neutral_site": bool(c.get("neutralSite")),
        "conference_game": bool(c.get("conferenceCompetition")),
        "broadcast": tv[0] if tv else "",
        "notes": notes[0] if notes else "",
    }


def _fill_gaps(year: int, results: list, *, live: bool, tries: int = 3,
               pause: float = 5.0) -> list:
    """Ask again for any FBS week that came back empty but should have games.

    Every week from the first through conference championship week has FBS
    games, and so does any week before one that has them. ESPN sometimes
    answers a week with no events at all, and a season built on that ends
    early with no error. A week still empty after a few tries is an error like
    any failed request, so the loader turns to CFBD instead.
    """
    def missing(res, through):
        have = {w for (w, g), ev in res if g == FBS and ev}
        last = max(have | {through})
        return [w for w in WEEKS if w <= last and w not in have]

    for attempt in range(tries):
        # Army-Navy's week can come after championship week, so it is asked
        # for again too, though a season without it is allowed.
        gaps = missing(results, LAST_WEEK)
        if not gaps:
            return results
        if attempt:
            time.sleep(pause)
        again = {w: _events(year, w, FBS, live=live, force=True) for w in gaps}
        results = [((w, g), again[w] if g == FBS and w in again else ev)
                   for (w, g), ev in results]
    gaps = missing(results, LAST_FULL_WEEK)
    if gaps:
        raise ESPNSeasonError(
            f"ESPN sent no FBS games for week {', '.join(map(str, gaps))} of {year}")
    return results


POSTSEASON = ("https://site.api.espn.com/apis/site/v2/sports/football/"
              "college-football/scoreboard?dates={year}&seasontype=3&week=1"
              "&groups=80&limit=500")

# Bowls go by a sponsor's name and their own, and a reader searches the
# second. A headline ending in one of these is called by it.
BOWLS = (
    "Salute to Veterans Bowl", "San Juan Bowl", "Boca Raton Bowl", "Gasparilla Bowl",
    "Myrtle Beach Bowl", "Famous Idaho Potato Bowl", "Puerto Rico Bowl", "Cure Bowl",
    "Independence Bowl", "New Orleans Bowl", "Armed Forces Bowl", "Poinsettia Bowl",
    "Frisco Bowl", "New Mexico Bowl", "Hawaiʻi Bowl", "Hawaii Bowl", "Pinstripe Bowl",
    "Fenway Bowl", "Duke's Mayo Bowl", "68 Ventures Bowl", "Cactus Bowl",
    "Military Bowl", "Holiday Bowl", "Birmingham Bowl", "Pop-Tarts Bowl",
    "Alamo Bowl", "Gator Bowl", "Music City Bowl", "ReliaQuest Bowl", "Sun Bowl",
    "Las Vegas Bowl", "Texas Bowl", "Citrus Bowl", "First Responder Bowl",
    "Arizona Bowl", "Liberty Bowl", "LA Bowl", "Bahamas Bowl", "Camellia Bowl",
    "Rose Bowl", "Fiesta Bowl", "Cotton Bowl Classic", "Peach Bowl", "Orange Bowl",
    "Sugar Bowl", "GameAbove Sports Bowl", "Rate Bowl", "Mayo Bowl",
)
# The playoff's rounds, in order, as ESPN's notes name them.
CFP_ROUNDS = ("First Round", "Quarterfinal", "Semifinal", "National Championship")


def bowl_name(headline: str) -> str:
    """A bowl as people say it: "Liberty Mutual Music City Bowl" is the
    Music City Bowl. A headline that ends in no bowl known here is kept."""
    text = (headline or "").strip()
    if " at the " in text:
        text = text.split(" at the ", 1)[1]
    text = text.split(" Presented by ")[0].split(" presented by ")[0].strip()
    hit = max((b for b in BOWLS if text.endswith(b)), key=len, default=None)
    if hit == "Cotton Bowl Classic":
        return "Cotton Bowl"
    return hit or text


def cfp_round(headline: str) -> int | None:
    """0 to 3 for the playoff's rounds, None for any other game."""
    if "College Football Playoff" not in (headline or ""):
        return None
    for i, name in enumerate(CFP_ROUNDS):
        if name.lower() in headline.lower():
            return i
    return None


def postseason(year: int, *, live: bool = False, force: bool = False) -> list[dict]:
    """Every bowl and playoff game, in the shape a regular game has, with
    what the postseason adds: the bowl, the playoff round, the seeds and the
    venue. A side not yet known has the id ESPN gives it, which is negative."""
    def go():
        return _get(POSTSEASON.format(year=year)).get("events") or []

    key = {"year": year, "postseason": 1}
    events = cache.get_or_fetch("espn_scoreboard", key,
                                TTL_LIVE if live else TTL_IDLE, go, force=force)
    out = []
    for e in events:
        g = _game(e, 0)
        c = e["competitions"][0]
        side = {x["homeAway"]: x for x in c["competitors"]}
        rnd = cfp_round(g["notes"])

        def seed(s):
            v = (side[s].get("curatedRank") or {}).get("current")
            return int(v) if v and 1 <= int(v) <= 12 else None

        venue = c.get("venue") or {}
        place = venue.get("address") or {}
        g.update({
            "season_type": "post",
            "kind": "cfp" if rnd is not None else "bowl",
            "round": rnd,
            "bowl": (bowl_name(g["notes"]) if rnd is None or " at the " in g["notes"]
                     else None),
            "home_seed": seed("home") if rnd is not None else None,
            "away_seed": seed("away") if rnd is not None else None,
            "venue": venue.get("fullName") or "",
            "city": ", ".join(x for x in (place.get("city"), place.get("state")) if x),
        })
        out.append(g)
    out.sort(key=lambda g: (g["start_date"] or "", g["id"]))
    return out


def season(year: int, *, live: bool = False, force: bool = False) -> dict:
    """``{"teams", "conferences", "games", "fcs_games"}`` in CFBD's shapes."""
    jobs = [(w, g) for g in (FBS, FCS) for w in WEEKS]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(
            lambda job: (job, _events(year, job[0], job[1], live=live, force=force)),
            jobs))
    results = _fill_gaps(year, results, live=live)

    games, fcs_games, teams = [], [], {}
    for (week, group), events in results:
        for e in events:
            g = _game(e, week)
            (games if group == FBS else fcs_games).append(g)
            if group != FBS:
                continue
            for x in e["competitions"][0]["competitors"]:
                t = x["team"]
                conf = FBS_CONFERENCES.get(int(t.get("conferenceId") or -1))
                if conf and int(t["id"]) not in teams:
                    color = t.get("color")
                    teams[int(t["id"])] = {
                        "id": int(t["id"]),
                        "school": t.get("location") or t.get("displayName"),
                        "abbreviation": t.get("abbreviation") or "",
                        "conference": conf[0], "division": None,
                        "color": f"#{color}" if color else None,
                        "logos": [t["logo"]] if t.get("logo") else [],
                        "classification": "fbs",
                    }
    if not games:
        raise ESPNSeasonError(f"ESPN has no FBS games for {year}")
    conferences = [{"name": n, "abbreviation": a, "classification": "fbs"}
                   for n, a in FBS_CONFERENCES.values()]
    return {"teams": sorted(teams.values(), key=lambda t: t["school"]),
            "conferences": conferences, "games": games, "fcs_games": fcs_games}
