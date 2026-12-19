"""The postseason: the bracket, the bowls, and what a team's page says once
the regular season is over.

Everything here reads ``state.post``, the block `app.post_payload` puts in
state.json, so a republish writes these pages from the published numbers the
way it does every other page. Until the committee has seeded the field the
site stays as it is in the season; ``seeded()`` is the switch.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone

from ..data import bracket as B
from . import pages as P

# Rounds as a page heads them, with when they are played.
ROUND_HEAD = ("First round", "Quarterfinals", "Semifinals", "National championship")
ROUND_WHERE = ("At the higher seed", "", "", "")
# What a round's chance is a chance of: the payload's odds are, in order,
# reaching the quarterfinals, the semifinals, the title game and winning it.
REACH = ("Quarterfinal", "Semifinal", "Title game", "Champion")
# A candidate this unlikely to win a game is folded into "others".
SHOW_FLOOR = 0.03
# The week a page calls "this week": the games in the next this many days.
WEEK_DAYS = 7


def view(state) -> dict | None:
    post = getattr(state, "post", None)
    return post if post and post.get("games") else None


def seeded(state) -> bool:
    """Whether the playoff field is set, which is what switches the site to
    its postseason pages."""
    post = view(state)
    return bool(post and post.get("seeds") and post.get("odds"))


# Reading the payload

def _teams(state) -> dict:
    return {t.idx: t for t in state.teams}


def _name(g, side, by_idx) -> str:
    i = g.get(side)
    if i is not None and i in by_idx:
        return by_idx[i].school
    return g.get(f"{side}_name") or "TBD"


def games_of(state, idx) -> list:
    post = view(state) or {}
    return [g for g in post.get("games") or () if idx in (g.get("home"), g.get("away"))]


def role(state, idx) -> tuple:
    """``("playoff", games)``, ``("bowl", game)`` or ``("over", None)``."""
    post = view(state) or {}
    mine = games_of(state, idx)
    if idx in (post.get("seeds") or ()):
        return "playoff", sorted([g for g in mine if g["kind"] == "cfp"],
                                 key=lambda g: g["round"])
    bowls = [g for g in mine if g["kind"] == "bowl"]
    if bowls:
        return "bowl", bowls[0]
    return "over", None


def won(g, idx) -> bool | None:
    if not g.get("done") or g.get("home_points") is None:
        return None
    home = g["home"] == idx
    mine = g["home_points"] if home else g["away_points"]
    theirs = g["away_points"] if home else g["home_points"]
    return mine > theirs


def chance(g, idx) -> float | None:
    """The team's chance to win a game, from the build's ratings."""
    p = g.get("p_home")
    if p is None:
        return None
    return p if g["home"] == idx else 1 - p


def margin(g, idx) -> float | None:
    m = g.get("margin")
    if m is None:
        return None
    return m if g["home"] == idx else -m


def full_record(state, idx) -> tuple:
    """Wins and losses with the title game and any bowl or playoff game in."""
    w = l = 0
    for g in state.games:
        if not g.get("completed") or idx not in (g["home_idx"], g["away_idx"]):
            continue
        home = g["home_idx"] == idx
        mine = g["home_points"] if home else g["away_points"]
        theirs = g["away_points"] if home else g["home_points"]
        w, l = w + (mine > theirs), l + (mine < theirs)
    for g in games_of(state, idx):
        r = won(g, idx)
        if r is not None:
            w, l = w + r, l + (not r)
    return w, l


def seed_of(state, idx) -> int | None:
    seeds = (view(state) or {}).get("seeds") or []
    return seeds.index(idx) + 1 if idx in seeds else None


def odds_of(state, idx) -> list | None:
    """Reaching the quarterfinals, semifinals, title game, and winning it."""
    post = view(state) or {}
    s = seed_of(state, idx)
    return post["odds"][s - 1] if s and post.get("odds") else None


def out_of_it(state, idx) -> dict | None:
    """The playoff game a team lost, once it has."""
    for g in games_of(state, idx):
        if g["kind"] == "cfp" and won(g, idx) is False:
            return g
    return None


def _rank(state, idx) -> int | None:
    return ((getattr(state, "polls", None) or {}).get("cfp") or {}).get(idx)


# Dates and times

def _start(g) -> str | None:
    return g.get("start") or g.get("start_date")


def kickoff(g, day=True) -> str:
    """The kickoff in Eastern time, with the date. The page says it again in
    the reader's zone."""
    start = _start(g)
    if not start:
        return ""
    et = P._eastern(start)
    date = f"{et:%a}, {et:%b} {et.day}"
    if g.get("time_set") is False:
        text = f"{date}, time TBA"
    else:
        hour = et.hour % 12 or 12
        text = (f"{date if day else et.strftime('%a')}, {hour}:{et.minute:02d} "
                f"{'AM' if et.hour < 12 else 'PM'} ET")
    tv = g.get("tv") or g.get("broadcast")
    return f"{text}, {tv}" if tv else text


def when_phrase(g) -> str:
    """When a game is, for a sentence: "on Wednesday, December 30 at 3:00 PM
    ET on ESPN"."""
    start = _start(g)
    if not start:
        return ""
    et = P._eastern(start)
    out = f"on {et:%A}, {et:%B} {et.day}"
    if g.get("time_set") is not False:
        hour = et.hour % 12 or 12
        out += f" at {hour}:{et.minute:02d} {'AM' if et.hour < 12 else 'PM'} ET"
    tv = g.get("tv") or g.get("broadcast")
    return out + (f" on {tv}" if tv else "")


def kick_html(g, state, day=True) -> str:
    """The kickoff as a crawler reads it, carrying the exact time so the
    page can show the reader's zone, and the teams so it can show the score
    once the game starts."""
    start = _start(g)
    if not start:
        return '<span class="kick"></span>'
    by_idx = _teams(state)
    tba = ' data-tba="1"' if g.get("time_set") is False else ""
    tv = g.get("tv") or g.get("broadcast")
    tvs = f' data-tv="{html.escape(tv)}"' if tv else ""
    both = g.get("home") is not None and g.get("away") is not None
    game = (f' data-game="{html.escape(_name(g, "home", by_idx))}|'
            f'{html.escape(_name(g, "away", by_idx))}"' if both and not g.get("done") else "")
    days = ' data-day="1"' if day else ""
    return (f'<time class="kick" datetime="{html.escape(start)}"{tba}{tvs}{game}{days}>'
            f'{html.escape(kickoff(g, day))}</time>')


def _et_date(g):
    start = _start(g)
    return P._eastern(start).date() if start else None


def _day_head(d) -> str:
    return f"{d:%A}, {d:%B} {d.day}"


# Pieces

def _logo(t, size=22) -> str:
    if t is not None and t.logo:
        return f'<img src="{html.escape(t.logo)}" alt="" width="{size}" height="{size}">'
    return '<span class="noart"></span>'


def _link(state, idx, depth, name=None) -> str:
    by_idx = _teams(state)
    t = by_idx.get(idx)
    if t is None:
        return html.escape(name or "TBD")
    return P._team_link(t.school, {x.school for x in state.fbs_teams}, depth)


def _short_conf(c) -> str:
    return P._SHORT_CONF.get(c, c) if c else ""


def game_name(g) -> str:
    """A bowl by its name, a playoff game by its round and bowl."""
    if g["kind"] == "cfp":
        rnd = B.ROUND_SHORT[g["round"]] if g.get("round") is not None else "Playoff"
        if g.get("round") == 0:
            return "Playoff first round"
        return f"{g['bowl']}, {rnd.lower()}" if g.get("bowl") else rnd
    return g.get("bowl") or "Bowl game"


def game_phrase(g) -> str:
    """A game as a sentence names it: "the Rose Bowl quarterfinal"."""
    if g["kind"] != "cfp":
        return f"the {g.get('bowl') or 'bowl game'}"
    rnd = g.get("round")
    if rnd == 0:
        return "the first round"
    if rnd == 3:
        return "the national championship game"
    name = B.ROUND_SHORT[rnd].lower()
    return f"the {g['bowl']} {name}" if g.get("bowl") else f"a {name}"


def _pct0(p) -> str:
    """A chance to a whole percent, for the bracket's crowded boxes."""
    if p is None:
        return "-"
    if 0 < p < 0.005:
        return "<1%"
    if 0.995 < p < 1:
        return ">99%"
    return f"{100 * p:.0f}%"


def _margin_text(state, g) -> str:
    """The model's margin, as the favorite by so many points."""
    m = g.get("margin")
    if m is None or g.get("done"):
        return ""
    fav = g["home"] if m > 0 else g["away"]
    pts = round(abs(m) * 2) / 2
    if pts < 0.5:
        return "Even"
    by_idx = _teams(state)
    return f"{html.escape(by_idx[fav].school)} by {pts:g}"


# The bracket

def _side_team(state, side):
    """The team on one side of a bracket game, once it is known."""
    post = view(state)
    seeds = post["seeds"]
    if isinstance(side, int):
        return seeds[side - 1]
    k = side[1]
    for g in post["games"]:
        if g.get("slot") == k and g.get("done"):
            r = won(g, g["home"])
            return g["home"] if r else g["away"]
    return None


def _slot_game(state, k) -> dict | None:
    for g in view(state)["games"]:
        if g.get("slot") == k:
            return g
    return None


def _box(state, k, depth) -> str:
    """One bracket game: its result once played, its two teams and their
    chances once both are known, and before that every team that could win
    it, as a strip of their colours and the likeliest few by name."""
    post = view(state)
    seeds, odds = post["seeds"], post["odds"]
    by_idx = _teams(state)
    rnd = B.ROUND[k]
    g = _slot_game(state, k)
    a, b = B.GAMES[k]
    ta, tb = _side_team(state, a), _side_team(state, b)

    def line(idx, p=None, cls="", score=None):
        t = by_idx.get(idx)
        s = seeds.index(idx) + 1 if idx in seeds else ""
        val = (f'<b class="sc">{score}</b>' if score is not None
               else f"<b>{_pct0(p)}</b>" if p is not None else "")
        return (f'<li class="{cls}"><span class="sd">{s}</span>{_logo(t, 20)}'
                f'<span class="nm">{_link(state, idx, depth)}</span>{val}</li>')

    if g and g.get("done"):
        hw = won(g, g["home"])
        rows = (line(g["away"], cls="" if not hw else "lost", score=g["away_points"])
                + line(g["home"], cls="lost" if not hw else "", score=g["home_points"]))
        strip = ""
        kind = "done"
    elif ta is not None and tb is not None:
        pa, pb = odds[seeds.index(ta)][rnd], odds[seeds.index(tb)][rnd]
        tot = pa + pb or 1.0
        rows = line(ta, pa / tot) + line(tb, pb / tot)
        strip = _strip(state, [(ta, pa / tot), (tb, pb / tot)])
        kind = "set"
    else:
        cands = sorted(((seeds[s - 1], odds[s - 1][rnd]) for s in B.game_seeds(k)),
                       key=lambda x: -x[1])
        cands = [c for c in cands if c[1] > 0]
        shown = [c for c in cands if c[1] >= SHOW_FLOOR][:4] or cands[:1]
        rest = sum(p for _, p in cands) - sum(p for _, p in shown)
        others = len(cands) - len(shown)
        rows = "".join(line(i, p) for i, p in shown)
        if others and rest > 0:
            rows += (f'<li class="othr"><span class="sd"></span><span class="nm">'
                     f'{others} other{"s" if others > 1 else ""}</span><b>{_pct0(rest)}</b></li>')
        strip = _strip(state, cands)
        kind = "open"
    head = _box_head(state, k, g, depth)
    return (f'<div class="bx {kind}" data-k="{k}">{head}{strip}'
            f'<ol class="bx-t">{rows}</ol></div>')


def _box_head(state, k, g, depth=0) -> str:
    rnd = B.ROUND[k]
    if g is None:
        name = {2: "Semifinal", 3: "National championship"}.get(rnd, "")
        return f'<div class="bx-h"><b>{name}</b></div>'
    if rnd == 0:
        by_idx = _teams(state)
        host = by_idx.get(g["home"])
        name = f"At {html.escape(host.school)}" if host else "First round"
    else:
        name = html.escape(g.get("bowl") or B.ROUND_SHORT[rnd])
    href = game_href(state, g, depth)
    if href:
        name = f'<a href="{href}">{name}</a>'
    when = ("Final" if g.get("done") else kick_html(g, state))
    return f'<div class="bx-h"><b>{name}</b>{when}</div>'


def _strip(state, cands) -> str:
    """Who wins a game, as one bar split by each team's chance, in its
    colours."""
    by_idx = _teams(state)
    parts, rest = "", 1.0
    for idx, p in cands:
        if p < 0.01:
            continue
        col = by_idx[idx].color if idx in by_idx and by_idx[idx].color else "var(--ink-2)"
        parts += f'<i style="flex-grow:{p:.4f};--c:{html.escape(col)}"></i>'
        rest -= p
    if rest > 0.005:
        parts += f'<i class="rest" style="flex-grow:{rest:.4f}"></i>'
    return f'<span class="strip" aria-hidden="true">{parts}</span>'


# Where each game sits on a wide screen: the four quarters of the bracket top
# to bottom (1 v 8-9, 4 v 5-12, 3 v 6-11, 2 v 7-10), the semifinals beside
# their two quarters and the final beside the semifinals.
_PLACE = {3: "c1 ra", 0: "c1 rb", 1: "c1 rc", 2: "c1 rd",
          4: "c2 ra", 7: "c2 rb", 6: "c2 rc", 5: "c2 rd",
          8: "c3 rab", 9: "c3 rcd", 10: "c4 rad"}
_ORDER = (3, 0, 1, 2, 4, 7, 6, 5, 8, 9, 10)


def _round_dates(state, rnd) -> str:
    days = sorted({_et_date(g) for g in view(state)["games"]
                   if g["kind"] == "cfp" and g.get("round") == rnd and _start(g)})
    if not days:
        return ""
    a, b = days[0], days[-1]
    if a == b:
        return f"{a:%b} {a.day}"
    if a.month == b.month:
        return f"{a:%b} {a.day}-{b.day}"
    return f"{a:%b} {a.day} to {b:%b} {b.day}"


def bracket_html(state, depth=0, heading="The bracket", note=True) -> str:
    if not seeded(state):
        return ""
    cells = ""
    for rnd in range(4):
        when = _round_dates(state, rnd)
        sub = ", ".join(x for x in (when, ROUND_WHERE[rnd].lower() if rnd == 0 else "") if x)
        cells += (f'<h3 class="br-r c{rnd + 1}">{ROUND_HEAD[rnd]}'
                  f'{f"<span>{html.escape(sub)}</span>" if sub else ""}</h3>')
        for k in _ORDER:
            if B.ROUND[k] == rnd:
                cells += f'<div class="cell {_PLACE[k]}">{_box(state, k, depth)}</div>'
    post = view(state)
    lead = (f'<p class="note">Each game\'s teams with their chance to win it, from '
            f'{P._sims(post.get("n_sims") or 0)} simulated brackets; before a game is set, '
            f'every team that could win it.</p>' if note else "")
    return (f'<section class="cfpb"><h2>{html.escape(heading)}</h2>{lead}'
            f'<div class="br">{cells}</div></section>')


def odds_table(state, depth=1) -> str:
    """Every playoff team's chance of each round, best title chance first."""
    post = view(state)
    seeds, odds = post["seeds"], post["odds"]
    by_idx = _teams(state)
    rows = sorted(range(12), key=lambda k: (-odds[k][3], -odds[k][2], k))
    body = ""
    for k in rows:
        idx = seeds[k]
        t = by_idx[idx]
        w, l = full_record(state, idx)
        gone = out_of_it(state, idx)
        cells = "".join(P._bar_cell(p, strong=(j == 3), digits=1) for j, p in enumerate(odds[k]))
        if k < 4:
            cells = '<td class="num bye">Bye</td>' + cells[cells.index("</td>") + 5:]
        body += (f'<tr{" class=\"gone\"" if gone else ""}><td class="rk">{k + 1}</td>'
                 f'<td><a href="{"../" * depth}team/{P.slug(t.school)}/">{_logo(t)}'
                 f'{html.escape(t.school)}</a></td><td class="num">{w}-{l}</td>{cells}</tr>\n')
    head = ('<tr><th class="rk">Seed</th><th>Team</th><th class="num">Record</th>'
            + "".join(f'<th class="num">{h}</th>' for h in REACH) + "</tr>")
    return (f'<div class="tablewrap"><table class="rounds"><thead>{head}</thead>'
            f'<tbody>{body}</tbody></table></div>')


def title_board(state, depth=0) -> str:
    """The twelve by their chance of the title, for the front page."""
    post = view(state)
    seeds, odds = post["seeds"], post["odds"]
    by_idx = _teams(state)
    order = sorted(range(12), key=lambda k: (-odds[k][3], k))
    best = max(odds[k][3] for k in order) or 1.0
    items = ""
    for k in order:
        t = by_idx[seeds[k]]
        p = odds[k][3]
        width = max(2, round(100 * p / best)) if p > 0 else 0
        items += (f'<li><span class="pos">{k + 1}</span>{_logo(t)}'
                  f'<a href="{"../" * depth}team/{P.slug(t.school)}/">{html.escape(t.school)}</a>'
                  f'<span class="odds"><span class="barline"><i style="width:{width}%"></i></span>'
                  f'<b>{P._pct(p, 1)}</b></span></li>')
    return f'<ol class="race seeded">{items}</ol>'


# Bowl games as a list

def _team_cell(state, g, side, depth) -> str:
    by_idx = _teams(state)
    idx = g.get(side)
    t = by_idx.get(idx)
    if t is None:
        return '<span class="gtm"><span class="noart"></span><span class="nm">TBD</span></span>'
    w, l = full_record(state, idx)
    rank = _rank(state, idx)
    seed = g.get(f"{side}_seed")
    tag = (f'<span class="rk">{seed}</span>' if seed else
           f'<span class="rk">{rank}</span>' if rank and rank <= 25 else "")
    score = ""
    cls = ""
    if g.get("done"):
        pts = g.get(f"{side}_points")
        mine_won = won(g, idx)
        cls = " won" if mine_won else " lost"
        score = f'<b class="sc">{pts}</b>'
    return (f'<span class="gtm{cls}">{tag}{_logo(t, 20)}<span class="nm">'
            f'{_link(state, idx, depth)}</span><span class="rec">{w}-{l}</span>{score}</span>')


def _pick_cell(state, g) -> str:
    """The model's favorite and its chance, or the final once it is over."""
    if g.get("done"):
        return '<span class="pk done">Final</span>'
    p = g.get("p_home")
    if p is None:
        return '<span class="pk"></span>'
    by_idx = _teams(state)
    fav = g["home"] if p >= 0.5 else g["away"]
    q = max(p, 1 - p)
    t = by_idx[fav]
    return (f'<span class="pk" title="The model\'s favorite and its chance to win">'
            f'{_logo(t, 18)}<span class="pn">{html.escape(t.abbreviation or t.school)}</span>'
            f'<span class="barline"><i style="width:{100 * q:.0f}%"></i></span>'
            f'<b>{_pct0(q)}</b><small>{_margin_text(state, g)}</small></span>')


def game_slug(state, g) -> str | None:
    """Where a game's own page is, once both its teams are known: its bowl,
    or for a first-round playoff game its two teams, which is how each is
    searched for."""
    by_idx = _teams(state)
    h, a = by_idx.get(g.get("home")), by_idx.get(g.get("away"))
    if h is None or a is None:
        return None
    if g["kind"] == "cfp" and g.get("round") == 0:
        return f"playoff-{P.slug(a.school)}-at-{P.slug(h.school)}"
    if g["kind"] == "cfp" and g.get("round") == 3:
        return "national-championship"
    return P.slug(g["bowl"].replace("'", "")) if g.get("bowl") else None


def game_href(state, g, depth) -> str | None:
    slug = game_slug(state, g)
    return f'{"../" * depth}bowls/{slug}/' if slug else None


def game_row(state, g, depth, day=False, mine=None) -> str:
    """One bowl or playoff game: when, which, the two teams, the pick.
    ``mine`` marks the row of that team's game."""
    conf = (max(g["p_home"], 1 - g["p_home"]) if g.get("p_home") is not None
            and not g.get("done") else "")
    where = html.escape(", ".join(x for x in (g.get("venue"), g.get("city")) if x))
    kind = (" cfp" if g["kind"] == "cfp" else "") + (
        " mine" if mine is not None and mine in (g.get("home"), g.get("away")) else "")
    when = ("" if g.get("done") and not day else kick_html(g, state, day=day))
    href = game_href(state, g, depth)
    name = (f'<a href="{href}">{html.escape(game_name(g))}</a>' if href
            else html.escape(game_name(g)))
    return (f'<li class="gm{kind}" data-conf="{conf if conf == "" else f"{conf:.4f}"}" '
            f'data-start="{html.escape(_start(g) or "")}">'
            f'<span class="gw"><b>{name}</b>{when}'
            f'<small>{where}</small></span>'
            f'<span class="gteams">{_team_cell(state, g, "away", depth)}'
            f'{_team_cell(state, g, "home", depth)}</span>'
            f'{_pick_cell(state, g)}</li>')


def games_by_day(state, games, depth) -> str:
    """Games under a heading for each day, in Eastern time."""
    out, day = "", None
    for g in sorted(games, key=lambda g: (_start(g) or "", g["id"])):
        d = _et_date(g)
        if d != day:
            if day is not None:
                out += "</ol>\n"
            out += f'<h3 class="dayh">{_day_head(d)}</h3>\n<ol class="games">'
            day = d
        out += game_row(state, g, depth)
    return out + ("</ol>\n" if day is not None else "")


def conf_records(state) -> list:
    """Each conference in the postseason: its teams, the record so far and
    the wins its games left are worth."""
    post = view(state)
    by_idx = _teams(state)
    seeds, odds = post.get("seeds") or [], post.get("odds") or []
    rows: dict = {}
    for g in post["games"]:
        for side in ("home", "away"):
            idx = g.get(side)
            t = by_idx.get(idx)
            if t is None or not P.has_conference(t):
                continue
            r = rows.setdefault(t.conference, {"conf": t.conference, "teams": set(),
                                               "w": 0, "l": 0, "exp": 0.0, "left": 0.0})
            r["teams"].add(idx)
            res = won(g, idx)
            if res is not None:
                r["w"], r["l"] = r["w"] + res, r["l"] + (not res)
            elif g["kind"] == "bowl" and g.get("p_home") is not None:
                r["exp"] += chance(g, idx)
                r["left"] += 1
    # A playoff team's wins to come are its chances of each round it has
    # left, which is a sum of its odds past the rounds already played.
    for k, idx in enumerate(seeds):
        t = by_idx.get(idx)
        if t is None or t.conference not in rows or not odds:
            continue
        done_rounds = {g["round"] for g in games_of(state, idx)
                       if g["kind"] == "cfp" and g.get("done")}
        if out_of_it(state, idx):
            continue
        first = 1 if k < 4 else 0
        wins = sum(odds[k][r] for r in range(first, 4) if r not in done_rounds)
        # It plays until it loses, which every team but the champion does once.
        rows[t.conference]["exp"] += wins
        rows[t.conference]["left"] += wins + (1 - odds[k][3])
    out = list(rows.values())
    for r in out:
        r["n"] = len(r["teams"])
        r["pw"] = r["w"] + r["exp"]
        r["pl"] = r["l"] + r["left"] - r["exp"]
        games = r["pw"] + r["pl"]
        r["proj"] = r["pw"] / games if games else 0.0
    out.sort(key=lambda r: (-r["proj"], -r["n"], r["conf"]))
    return out


def conf_table(state, depth=1) -> str:
    rows = conf_records(state)
    if not rows:
        return ""
    body = ""
    for r in rows:
        body += (f'<tr><td><a href="{"../" * depth}conference/{P.conf_slug(r["conf"])}/">'
                 f'{html.escape(r["conf"])}</a></td><td class="num">{r["n"]}</td>'
                 f'<td class="num">{r["w"]}-{r["l"]}</td>'
                 f'<td class="num">{r["pw"]:.1f}-{r["pl"]:.1f}</td>'
                 f'{P._bar_cell(r["proj"], digits=0)}</tr>\n')
    return ('<div class="tablewrap"><table class="confpost"><thead><tr><th>Conference</th>'
            '<th class="num">Teams</th><th class="num">Record</th>'
            '<th class="num">Projected record</th><th class="num">Projected win share</th>'
            '</tr></thead>'
            f'<tbody>{body}</tbody></table></div>')


def upcoming(state, days=None, limit=None) -> list:
    """Games still to play, soonest first, within ``days`` of the build."""
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days) if days else None
    out = []
    for g in view(state)["games"]:
        if g.get("done") or not _start(g):
            continue
        t = datetime.fromisoformat(_start(g).replace("Z", "+00:00"))
        if t < now - timedelta(hours=6) or (end and t > end):
            continue
        if g.get("home") is None and g.get("away") is None:
            continue
        out.append(g)
    out.sort(key=lambda g: _start(g))
    return out[:limit] if limit else out


def latest(state, days=3) -> list:
    """Games finished in the last few days, latest first."""
    now = datetime.now(timezone.utc)
    out = [g for g in view(state)["games"] if g.get("done") and _start(g)
           and datetime.fromisoformat(_start(g).replace("Z", "+00:00"))
           >= now - timedelta(days=days)]
    return sorted(out, key=lambda g: _start(g), reverse=True)


def week_ahead(state) -> tuple:
    """The next week of games, and whether it starts now. Before the bowls
    begin it is the first week of them rather than an empty list."""
    games = upcoming(state)
    if not games:
        return [], True
    now = datetime.now(timezone.utc)
    first = datetime.fromisoformat(_start(games[0]).replace("Z", "+00:00"))
    soon = first <= now + timedelta(days=WEEK_DAYS)
    begin = now if soon else first
    end = begin + timedelta(days=WEEK_DAYS)
    return ([g for g in games
             if datetime.fromisoformat(_start(g).replace("Z", "+00:00")) <= end], soon)


def next_board(state, depth=0, limit=8) -> str:
    """The next few postseason games, for the front page."""
    rows = ""
    for g in upcoming(state, limit=limit):
        rows += game_row(state, g, depth, day=True)
    return f'<ol class="games compact">{rows}</ol>' if rows else ""


# Pages

def _faq(pairs):
    return P._faq_html(pairs)


def home_head(state, n_sims, card=None):
    title = (f"College Football Playoff {state.year}: bracket odds by round and "
             f"bowl picks | {P.SITE_NAME}")
    desc = (f"Every playoff team's chance to win the {state.year} national title, "
            f"round by round, from {P._sims(n_sims)} simulated brackets, and the "
            f"model's pick in every bowl game.")
    page = P._page_ld(title, desc, P.SITE_URL + "/")
    return P._head(title, desc, P.SITE_URL + "/", extra="\n" + P.IMPACT_VERIFY,
                   card=card, card_alt="The College Football Playoff, round by round",
                   ld=[page, P._faq_ld(home_questions(state, n_sims, plain=True))])


def _fav_line(state, plain=False) -> str:
    post = view(state)
    seeds, odds = post["seeds"], post["odds"]
    by_idx = _teams(state)
    order = sorted(range(12), key=lambda k: -odds[k][3])[:3]
    return ", then ".join(f"{by_idx[seeds[k]].school} at {P._pct(odds[k][3])}"
                          for k in order)


def home_questions(state, n_sims, plain=False):
    post = view(state)
    seeds = post["seeds"]
    by_idx = _teams(state)
    first = [g for g in post["games"] if g["kind"] == "cfp" and g.get("round") == 0]
    when = _round_dates(state, 0)
    pairs = "; ".join(
        f"No. {g['away_seed']} {_name(g, 'away', by_idx)} at No. {g['home_seed']} "
        f"{_name(g, 'home', by_idx)}" for g in sorted(first, key=lambda g: g["home_seed"] or 0))
    byes = ", ".join(by_idx[i].school for i in seeds[:4])
    n_bowls = sum(1 for g in post["games"] if g["kind"] == "bowl")
    return [
        ("Who is most likely to win the College Football Playoff?",
         f"{_fav_line(state, plain)}, from {P._sims(n_sims)} simulated brackets "
         f"played from the real seeds."),
        ("Who plays in the first round of the College Football Playoff?",
         f"{pairs}, {when}, at the higher seed. {byes} have first-round byes."
         if pairs else f"{byes} have first-round byes."),
        ("How many bowl games are there?",
         f"{n_bowls} bowl games besides the playoff's eleven. Each one has the "
         f"model's pick on the bowl page."),
        ("How are the playoff odds worked out?",
         "Every game left is played out from each team's power rating, and the "
         "bracket is played with it, a few million times over. A game already "
         "played keeps its result."),
    ]


def home_body(state, teams, n_sims):
    post = view(state)
    bowls, soon = week_ahead(state)
    bowls_html = games_by_day(state, bowls, 0) if bowls else ""
    recent = latest(state)
    results = (f'<h3 class="dayh">Latest results</h3>\n<ol class="games">'
               + "".join(game_row(state, g, 0, day=True) for g in recent)
               + "</ol>") if recent else ""
    week_head = ("This week's bowl and playoff games" if soon
                 else "The first week of bowl games")
    return f"""<div class="hero">
<div>
<h1>The playoff, round by round</h1>
<p class="lead">Every playoff team's chances in every round, and the model's
pick in every bowl game.</p>
<p class="simstat"><b>{P._sims(n_sims)}</b><span>simulated brackets, played from
the real seeds, with every result kept as it comes in.
<a href="how-it-works/">Methodology</a></span></p>
<p class="cta"><a href="#team">Pick your team</a> for its path and who to root
for, or start with one of these.</p>
</div>

<div class="boards">
  <div>
    <h2>Title odds</h2>
{title_board(state, 0)}
    <p class="foot"><a href="playoff/">Odds by round</a>
    <a href="cfp-rankings/">Final CFP rankings</a></p>
  </div>
  <div>
    <h2>Next up</h2>
{next_board(state, 0, 7)}
    <p class="foot"><a href="bowls/">Every bowl game</a></p>
  </div>
</div>
</div>

{bracket_html(state, 0)}

<section class="bowls-home">
<h2>{week_head}</h2>
{results}
{bowls_html or '<p class="foot">No games in the next week.</p>'}
<p class="foot"><a href="bowls/">All {sum(1 for g in post["games"] if g["kind"] == "bowl")} bowl games, with picks</a></p>
</section>

<section class="confpost-home">
<h2>Conference records in the postseason</h2>
{conf_table(state, 0)}
</section>
{_faq(home_questions(state, n_sims))}"""


def playoff_head(state, n_sims, card=None):
    url = f"{P.SITE_URL}/playoff/"
    title = (f"College Football Playoff {state.year} bracket: every team's odds, "
             f"round by round")
    desc = (f"The {state.year} College Football Playoff bracket with each team's "
            f"chance to reach the quarterfinals, the semifinals and the title game, "
            f"and to win it, from {P._sims(n_sims)} simulated brackets.")
    return P._head(title, desc, url, card=card, card_alt="The playoff, round by round",
                   ld=[P._page_ld(title, desc, url),
                       P._crumbs([(P.SITE_NAME, P.SITE_URL + "/"), ("Playoff", url)]),
                       P._faq_ld(playoff_questions(state, n_sims))])


def playoff_questions(state, n_sims):
    post = view(state)
    seeds, odds = post["seeds"], post["odds"]
    by_idx = _teams(state)
    best = max(range(12), key=lambda k: odds[k][3])
    final = _round_dates(state, 3)
    return [
        ("Who is favored to win the national championship?",
         f"{by_idx[seeds[best]].school}, the No. {best + 1} seed, wins it in "
         f"{P._pct(odds[best][3])} of {P._sims(n_sims)} simulated brackets. "
         f"Next: {_fav_line(state)}."),
        ("When is the national championship game?",
         f"{final}." if final else "After the semifinals."),
        ("How does the 12-team playoff bracket work?",
         "Seeds 1 to 4 have byes. In the first round 12 plays at 5, 11 at 6, 10 "
         "at 7 and 9 at 8. The winners meet seeds 4, 3, 2 and 1 in the "
         "quarterfinals, which are bowl games, as are the semifinals."),
    ]


def playoff_body(state, n_sims):
    post = view(state)
    first = [g for g in post["games"] if g["kind"] == "cfp" and not g.get("done")
             and g.get("home") is not None and g.get("away") is not None]
    nxt = (f'<h2>Playoff games set</h2>\n<ol class="games">'
           + "".join(game_row(state, g, 1, day=True) for g in sorted(first, key=_start))
           + "</ol>") if first else ""
    now = datetime.now(timezone.utc)
    return f"""<h1>College Football Playoff bracket and odds</h1>
<p class="foot">Updated {now:%B} {now.day}, from {P._sims(n_sims)} simulated brackets.</p>
{bracket_html(state, 1, heading="The bracket", note=True)}
<h2>Odds by round</h2>
<p>Each team's chance to reach each round and to win it all.</p>
{odds_table(state, 1)}
{nxt}
{_faq(playoff_questions(state, n_sims))}
<p><a href="../bowls/">Every bowl game</a> &middot;
<a href="../cfp-rankings/">Final CFP rankings</a> &middot;
<a href="../how-it-works/">Methodology</a></p>"""


def bowls_head(state, n_sims, card=None):
    url = f"{P.SITE_URL}/bowls/"
    n = sum(1 for g in view(state)["games"] if g["kind"] == "bowl")
    title = (f"Bowl games {state.year}-{(state.year + 1) % 100:02d}: schedule, "
             f"picks and odds for all {n} bowls")
    desc = (f"Every {state.year} bowl game and playoff game with its date, TV, "
            f"the model's favorite and its chance to win, and each conference's "
            f"bowl record.")
    return P._head(title, desc, url, card=card, card_alt="Every bowl game, with picks",
                   ld=[P._page_ld(title, desc, url),
                       P._crumbs([(P.SITE_NAME, P.SITE_URL + "/"), ("Bowls", url)]),
                       P._faq_ld(bowl_questions(state))])


def bowl_questions(state):
    post = view(state)
    games = [g for g in post["games"] if g.get("p_home") is not None]
    bowls = [g for g in games if g["kind"] == "bowl"]
    by_idx = _teams(state)
    out = []
    if bowls:
        close = min((g for g in bowls if not g.get("done")),
                    key=lambda g: abs(g["p_home"] - 0.5), default=None)
        sure = max((g for g in bowls if not g.get("done")),
                   key=lambda g: abs(g["p_home"] - 0.5), default=None)
        if close:
            out.append(("Which bowl game is the closest call?",
                        f"The {game_name(close)}, {_name(close, 'away', by_idx)} against "
                        f"{_name(close, 'home', by_idx)}: "
                        f"{P._pct(max(close['p_home'], 1 - close['p_home']), 0)} for the "
                        f"favorite."))
        if sure:
            fav = sure["home"] if sure["p_home"] >= 0.5 else sure["away"]
            out.append(("Which bowl team is the biggest favorite?",
                        f"{by_idx[fav].school} in the {game_name(sure)}, at "
                        f"{P._pct(max(sure['p_home'], 1 - sure['p_home']), 0)}."))
    first = min((g for g in bowls), key=_start, default=None)
    if first:
        out.append(("When do the bowl games start?",
                    f"{_day_head(_et_date(first))}, with the {game_name(first)}."))
    out.append(("How are the picks made?",
                "From each team's power rating and where the game is played, the "
                "same model behind the site's playoff odds. The favorite is the "
                "team with the better chance."))
    return out


def bowls_body(state, n_sims):
    post = view(state)
    games = [g for g in post["games"] if g.get("home") is not None or g.get("away") is not None]
    toggle = ('<div class="seg pickseg" role="group" aria-label="Order">'
              '<button type="button" data-v="date" aria-pressed="true">By date</button>'
              '<button type="button" data-v="conf" aria-pressed="false">By confidence</button></div>')
    now = datetime.now(timezone.utc)
    return f"""<h1>Bowl games and picks</h1>
<p class="foot">Updated {now:%B} {now.day}.</p>
<p class="lead">Every bowl and playoff game, with the model's favorite and its
chance to win. By confidence puts the surest pick first, the order a
confidence pool ranks them in.</p>
{toggle}
<div class="bowllist" data-order="date">
{games_by_day(state, games, 1)}
</div>
<h2>Conference records</h2>
<p>Each conference's bowl and playoff record so far, and what its games left
are worth.</p>
{conf_table(state, 1)}
{_faq(bowl_questions(state))}
<p><a href="../playoff/">The playoff bracket</a> &middot;
<a href="../">Back to the guide</a></p>"""


def this_week_head(state, n_sims, card=None):
    url = f"{P.SITE_URL}/this-week/"
    title = f"College football this week: bowl games and playoff picks ({state.year})"
    desc = ("This week's bowl and College Football Playoff games, with times, TV, "
            "the model's favorite in each and what the playoff games mean for "
            "the title.")
    return P._head(title, desc, url, card=card, card_alt="This week's bowl games",
                   ld=[P._page_ld(title, desc, url),
                       P._crumbs([(P.SITE_NAME, P.SITE_URL + "/"), ("This week", url)])])


def this_week_body(state, n_sims):
    games, soon = week_ahead(state)
    listed = (games_by_day(state, games, 1) if games
              else "<p>The postseason is over.</p>")
    h1 = "Bowl and playoff games this week" if soon else "The first week of bowl games"
    return f"""<h1>{h1}</h1>
<p class="lead">The next {WEEK_DAYS} days of the postseason, with the model's
favorite in each.</p>
{listed}
<p><a href="../bowls/">Every bowl game</a> &middot;
<a href="../playoff/">The playoff bracket</a> &middot;
<a href="../">Back to the guide</a></p>"""


# A team's page

def _path_rows(state, idx) -> list:
    """Each round the team has left: who it could meet, how often, and its
    chance against each."""
    post = view(state)
    seeds = post["seeds"]
    k = seeds.index(idx)
    meet, beat = post.get("meet"), post.get("beat")
    odds = post["odds"][k]
    by_idx = _teams(state)
    if not meet:
        return []
    rows = []
    for rnd in range(4):
        if k < 4 and rnd == 0:
            continue
        opps = [(seeds[j], meet[k][rnd][j], beat[k][rnd][j]) for j in range(12)
                if meet[k][rnd][j] > 0]
        reach = sum(m for _, m, _ in opps)
        if reach <= 0:
            continue
        opps.sort(key=lambda x: -x[1])
        g = next((x for x in games_of(state, idx) if x["kind"] == "cfp"
                  and x.get("round") == rnd), None)
        rows.append({"round": rnd, "reach": reach, "win": odds[rnd],
                     "opps": [(by_idx[o], m / reach, b) for o, m, b in opps],
                     "game": g})
    return rows


def path_html(state, team, depth=2) -> str:
    rows = _path_rows(state, team.idx)
    if not rows:
        return ""
    out = ""
    for r in rows:
        g = r["game"]
        name = ROUND_HEAD[r["round"]] if r["round"] != 3 else "Title game"
        when = ""
        if g is not None:
            when = ("Final" if g.get("done") else kick_html(g, state))
            if g.get("bowl"):
                name += f", {html.escape(g['bowl'])}"
        opps = ""
        for t, m, b in r["opps"][:4]:
            opps += (f'<li>{_logo(t, 18)}<span class="nm">{_link(state, t.idx, depth)}</span>'
                     f'<span class="m">{_pct0(m)}</span><b>{_pct0(b)}</b></li>')
        more = len(r["opps"]) - 4
        if more > 0:
            opps += f'<li class="othr">{more} more</li>'
        out += (f'<tr><th scope="row"><b>{name}</b>{when}</th>'
                f'{P._bar_cell(r["reach"], digits=0)}'
                f'<td><ol class="opps">{opps}</ol></td>'
                f'{P._bar_cell(r["win"], strong=True, digits=1)}</tr>\n')
    return ('<div class="tablewrap"><table class="pathtab"><thead><tr><th>Round</th>'
            '<th class="num">Gets there</th><th>Opponent: chance to meet, to win</th>'
            '<th class="num">Wins it</th></tr></thead>'
            f'<tbody>{out}</tbody></table></div>')


def team_title(state, team) -> str:
    kind, g = role(state, team.idx)
    school = team.school
    if kind == "playoff" and not out_of_it(state, team.idx):
        return (f"Can {school} win the national championship? {state.year} playoff "
                f"odds, path and who to root for")
    if kind == "bowl":
        opp = _name(g, "away" if g["home"] == team.idx else "home", _teams(state))
        tail = "final score" if g.get("done") else "prediction and odds"
        return f"{school} bowl game {state.year}: {g['bowl']} vs {opp}, {tail}"
    return f"{school} football {state.year}: season results and final record"


def team_lead(state, team) -> str:
    """What the season has come to, in a few sentences."""
    kind, g = role(state, team.idx)
    by_idx = _teams(state)
    school = html.escape(team.school)
    w, l = full_record(state, team.idx)
    conf = html.escape(team.conference or "")
    rank = _rank(state, team.idx)
    ranked = f", No. {rank} in the final CFP rankings" if rank and rank <= 25 else ""
    if kind == "playoff":
        k = seed_of(state, team.idx)
        o = odds_of(state, team.idx)
        gone = out_of_it(state, team.idx)
        if gone:
            opp = gone["away"] if gone["home"] == team.idx else gone["home"]
            mine = gone["home_points"] if gone["home"] == team.idx else gone["away_points"]
            theirs = gone["away_points"] if gone["home"] == team.idx else gone["home_points"]
            return (f"<p>{school} finished {w}-{l}. The No. {k} seed lost to "
                    f"{_link(state, opp, 2)} {theirs}-{mine} in "
                    f"{html.escape(game_phrase(gone))}.</p>")
        nxt = next((x for x in g if not x.get("done")), None)
        out = (f"<p>{school} ({w}-{l}) is the No. {k} seed in the College Football "
               f"Playoff{' and has a first-round bye' if k <= 4 else ''}. It wins the "
               f"national title in {P._pct(o[3])} of simulated brackets, reaches the "
               f"title game in {P._pct(o[2])} and the semifinals in {P._pct(o[1])}.</p>")
        if nxt and nxt.get("home") is not None and nxt.get("away") is not None:
            opp = nxt["away"] if nxt["home"] == team.idx else nxt["home"]
            at = ("hosts" if nxt["home"] == team.idx and not nxt.get("neutral")
                  else "plays")
            out += (f"<p>Next it {at} No. {seed_of(state, opp)} {_link(state, opp, 2)} in "
                    f"{html.escape(game_phrase(nxt))} ({html.escape(kickoff(nxt))}), and "
                    f"wins in {P._pct(chance(nxt, team.idx))} of simulations.</p>")
        return out
    if kind == "bowl":
        home = g["home"] == team.idx
        opp = g["away"] if home else g["home"]
        ow, ol = full_record(state, opp)
        where = ", ".join(x for x in (g.get("venue"), g.get("city")) if x)
        if g.get("done"):
            r = won(g, team.idx)
            mine = g["home_points"] if home else g["away_points"]
            theirs = g["away_points"] if home else g["home_points"]
            return (f"<p>{school} {'beat' if r else 'lost to'} {_link(state, opp, 2)} "
                    f"{max(mine, theirs)}-{min(mine, theirs)} in the "
                    f"{html.escape(g['bowl'])} and finished {w}-{l}{ranked}.</p>")
        m = margin(g, team.idx)
        edge = ""
        if m is not None:
            pts = round(abs(m) * 2) / 2
            edge = (" The model has it even." if pts < 0.5 else
                    f" The model has {school} by {pts:g}." if m > 0 else
                    f" The model has {_link(state, opp, 2)} by {pts:g}.")
        venue = html.escape(g.get("venue") or "")
        city = html.escape(g.get("city") or "")
        place = (f" at {venue}" if venue else "") + (f" in {city}" if city else "")
        href = game_href(state, g, 2)
        bowl = html.escape(g["bowl"])
        bowl = f'<a href="{href}">{bowl}</a>' if href else bowl
        return (f"<p>{school} ({w}-{l}{ranked}) plays {_link(state, opp, 2)} ({ow}-{ol}) "
                f"in the {bowl} {html.escape(when_phrase(g))}{place}. "
                f"{school} wins in {P._pct(chance(g, team.idx))} of simulations."
                + f"{edge}</p>")
    six = " It did not reach the six wins a bowl takes." if w < 6 else ""
    _, _, cw, cl, _ = P.record(state, team.idx)
    return (f"<p>{school} finished {w}-{l}"
            + (f", {cw}-{cl} in the {conf}" if conf and P.has_conference(team) else "")
            + f".{six} Its season is over.</p>")


def team_questions(state, team, payload=None, plain=False):
    kind, g = role(state, team.idx)
    school = team.school
    by_idx = _teams(state)
    w, l = full_record(state, team.idx)
    out = []

    def name(i):
        return by_idx[i].school if plain else _link(state, i, 2)

    if kind == "playoff" and not out_of_it(state, team.idx):
        k = seed_of(state, team.idx)
        o = odds_of(state, team.idx)
        out.append((f"Can {school} win the national championship?",
                    f"{school} wins the title in {P._pct(o[3])} of simulated brackets. "
                    f"It reaches the semifinals in {P._pct(o[1])} and the title game "
                    f"in {P._pct(o[2])}."))
        rows = _path_rows(state, team.idx)
        if rows:
            nxt = rows[0]
            opps = ", ".join(f"{name(t.idx)} ({P._pct(m, 0)})" for t, m, _ in nxt["opps"][:3])
            what = "first-round" if nxt["round"] == 0 else ROUND_HEAD[nxt["round"]].lower().rstrip("s")
            if nxt["round"] == 1:
                what = "quarterfinal"
            out.append((f"Who does {school} play in the playoff?",
                        f"As the No. {k} seed, its {what} opponent is "
                        + (opps if len(nxt["opps"]) > 1 else name(nxt["opps"][0][0].idx))
                        + "."))
        if payload:
            roots = _root_games(payload, "win_national_title")
            if roots:
                a, b, d = roots[0]
                out.append((f"Who should {school} fans root for in the playoff?",
                            f"{name(a)} over {name(b)}, worth {P._pct(d, 2)} in "
                            f"{school}'s title odds."))
    elif kind == "bowl":
        home = g["home"] == team.idx
        opp = g["away"] if home else g["home"]
        out.append((f"What bowl game is {school} playing in?",
                    f"The {g['bowl']} against {name(opp)}, {kickoff(g)}."))
        if not g.get("done"):
            p = chance(g, team.idx)
            fav = school if p >= 0.5 else by_idx[opp].school
            out.append((f"Is {school} favored against {by_idx[opp].school}?",
                        f"{'Yes' if p >= 0.5 else 'No'}. {fav} wins in "
                        f"{P._pct(max(p, 1 - p))} of simulations."))
    else:
        out.append((f"Is {school} going to a bowl game?",
                    f"No. {school} finished {w}-{l}"
                    + (", short of the six wins a bowl takes." if w < 6 else
                       " and was not picked for a bowl.")
                    if kind == "over" else f"{school}'s season is over."))
    out.append((f"What was {school}'s record in {state.year}?",
                f"{w}-{l}, with the title game and postseason counted."))
    if plain:
        out = [(q, re.sub(r"<[^>]+>", "", a)) for q, a in out]
    return out


def _root_games(payload, key) -> list:
    """The playoff games that move a team's measure most, rooted side first."""
    games = [x for x in payload.get("games") or ()
             if (x.get("swings") or {}).get(key, {}).get("sig_all")]
    games.sort(key=lambda x: -abs(x["swings"][key]["delta"]))
    out = []
    for x in games[:4]:
        s = x["swings"][key]
        root, other = (x["home_idx"], x["away_idx"]) if s["home"] else (x["away_idx"], x["home_idx"])
        out.append((root, other, abs(s["delta"])))
    return out


def team_head(state, team, payload, card=None, story_alt=""):
    url = f"{P.SITE_URL}/team/{P.slug(team.school)}/"
    title = team_title(state, team)
    lead = re.sub(r"<[^>]+>", "", team_lead(state, team)).replace("\n", " ").strip()
    desc = lead[:300]
    middle = ((team.conference, f"{P.SITE_URL}/conference/{P.conf_slug(team.conference)}/")
              if P.has_conference(team) else ("Teams", P.SITE_URL + "/teams/"))
    page = P._page_ld(title, desc, url)
    page["about"] = {"@type": "SportsTeam", "name": team.school,
                     "sport": "American football", "url": url}
    article = {"@context": "https://schema.org", "@type": "Article",
               "headline": title, "description": desc, "url": url,
               "mainEntityOfPage": url, "dateModified": P._now(),
               "author": P.AUTHOR, "publisher": P._publisher(),
               "about": {"@type": "SportsTeam", "name": team.school}}
    if card:
        article["image"] = [card]
    return P._head(title, desc, url, card=card, card_alt=story_alt or title,
                   ld=[page, article,
                       P._crumbs([(P.SITE_NAME, P.SITE_URL + "/"), middle,
                                  (team.school, url)]),
                       P._faq_ld(team_questions(state, team, payload, plain=True))])


def team_body(state, team):
    return (f"<h2>{html.escape(team.school)}</h2>\n"
            f"<p>{re.sub(r'<[^>]+>', '', team_lead(state, team))}</p>")


def team_writeup(state, team, payload):
    kind, g = role(state, team.idx)
    school = html.escape(team.school)
    now = datetime.now(timezone.utc)
    fbs = {t.school for t in state.fbs_teams}
    if kind == "playoff":
        h1 = f"{school} in the College Football Playoff"
    elif kind == "bowl":
        h1 = f"{school} in the {html.escape(g['bowl'])}"
    else:
        h1 = f"{school}'s {state.year} season"
    parts = [f"<h1>{h1}</h1>",
             f'<p class="foot">Updated {now:%B} {now.day}.</p>',
             team_lead(state, team)]
    if kind == "playoff" and not out_of_it(state, team.idx):
        parts.append(f"<h2>{school}'s path to the title</h2>\n"
                     "<p>Each round left, how often it gets there, who it meets and "
                     "its chance against each.</p>\n" + path_html(state, team))
        roots = _root_games(payload, "win_national_title")
        if roots:
            items = "".join(f"<li>{_link(state, a, 2)} over {_link(state, b, 2)}, worth "
                            f"{P._pct(d, 2)}</li>" for a, b, d in roots)
            parts.append(f"<h2>Who {school} fans should root for</h2>\n"
                         f"<p>The playoff games that move {school}'s title odds most.</p>\n"
                         f"<ul>{items}</ul>")
    if P.has_conference(team):
        by_idx = _teams(state)
        mates = [x for x in view(state)["games"]
                 if any(by_idx.get(x.get(s)) is not None
                        and by_idx[x[s]].conference == team.conference
                        for s in ("home", "away"))]
        if mates:
            parts.append(f"<h2>The {html.escape(team.conference)} in the postseason</h2>\n"
                         f'<ol class="games">'
                         + "".join(game_row(state, x, 2, day=True, mine=team.idx)
                                   for x in sorted(mates, key=lambda x: _start(x) or ""))
                         + "</ol>")
    w, l, cw, cl, results = P.record(state, team.idx)
    if results:
        played = "; ".join(
            f"week {r['week']}, {'beat' if r['won'] else 'lost to'} "
            f"{P._link(r['opponent'], fbs)} {r['score']}" for r in results)
        parts.append(f"<h2>{school}'s regular season</h2>\n<p>{played}.</p>")
    parts.append(P._faq_html(team_questions(state, team, payload)))
    parts.append(f'<p><a href="../../playoff/">The playoff bracket</a> &middot;\n'
                 f'<a href="../../bowls/">Every bowl game</a> &middot;\n'
                 f'<a href="../../teams/">All teams</a></p>')
    return "\n".join(parts)


def card_story(state, team):
    """The share card's one number for a team after the regular season."""
    kind, g = role(state, team.idx)
    w, l = full_record(state, team.idx)
    rec = f"{w}-{l}"
    rank = _rank(state, team.idx)
    if rank and rank <= 25:
        rec += f", CFP No. {rank}"
    by_idx = _teams(state)
    if kind == "playoff" and not out_of_it(state, team.idx):
        o = odds_of(state, team.idx)
        number, unit, label = f"{100 * o[3]:.2f}", "%", ["to win the", "national title"]
        nxt = next((x for x in g if not x.get("done") and x.get("home") is not None
                    and x.get("away") is not None), None)
        if nxt:
            opp = nxt["away"] if nxt["home"] == team.idx else nxt["home"]
            p = chance(nxt, team.idx)
            line = [("t", f"{game_name(nxt)}: vs "), ("logo", opp),
                    ("t", f"{by_idx[opp].school}, {100 * p:.0f}% to win")]
            said = f"{game_name(nxt)}: vs {by_idx[opp].school}, {100 * p:.0f}% to win."
        else:
            line, said = [("t", "The playoff, round by round")], ""
    elif kind == "bowl" and not g.get("done"):
        opp = g["away"] if g["home"] == team.idx else g["home"]
        p = chance(g, team.idx)
        number, unit, label = f"{100 * p:.0f}", "%", ["to win the", g["bowl"]]
        line = [("t", "vs "), ("logo", opp), ("t", f"{by_idx[opp].school}, {kickoff(g)}")]
        said = f"vs {by_idx[opp].school}, {kickoff(g)}."
    else:
        number, unit, label = f"{w}-{l}", "", ["final record", str(state.year)]
        line, said = [("t", "Every bowl game, with picks")], ""
        g = out_of_it(state, team.idx) if kind == "playoff" else (g if kind == "bowl" else None)
        if g and g.get("done"):
            opp = g["away"] if g["home"] == team.idx else g["home"]
            mine = g["home_points"] if g["home"] == team.idx else g["away_points"]
            theirs = g["away_points"] if g["home"] == team.idx else g["home_points"]
            verb = "Beat" if mine > theirs else "Lost to"
            score = f"{max(mine, theirs)}-{min(mine, theirs)}"
            line = [("t", f"{verb} "), ("logo", opp),
                    ("t", f"{by_idx[opp].school} {score}, {game_name(g)}")]
            said = f"{verb} {by_idx[opp].school} {score} in {game_phrase(g)}."
    alt = f"{team.school}, {rec}: {number}{unit} {' '.join(label)}. {said}"
    return {"abbr": team.abbreviation or team.school[:3].upper(),
            "record": rec, "number": number, "unit": unit, "label": label,
            "line": line, "alt": alt.strip()}


def conference_section(state, conf, heading=True) -> str:
    """A conference's bowl and playoff games, at the top of its page."""
    if not seeded(state):
        return ""
    by_idx = _teams(state)
    games = [g for g in view(state)["games"]
             if any(by_idx.get(g.get(s)) is not None and by_idx[g[s]].conference == conf
                    for s in ("home", "away"))]
    if not games:
        return ""
    rec = next((r for r in conf_records(state) if r["conf"] == conf), None)
    said = ""
    if rec:
        said = (f'<p>{rec["n"]} teams, {rec["w"]}-{rec["l"]} so far, projected to finish '
                f'{rec["pw"]:.1f}-{rec["pl"]:.1f}.</p>')
    head = f"<h2>The {html.escape(conf)} in the postseason</h2>" if heading else ""
    return (f'<section class="confpost-sec">{head}'
            f'{said}<ol class="games">'
            + "".join(game_row(state, g, 2, day=True) for g in sorted(games, key=lambda g: _start(g) or ""))
            + "</ol></section>")


def conference_head(state, conf, rows, card=None):
    url = f"{P.SITE_URL}/conference/{P.conf_slug(conf)}/"
    title = f"{conf} bowl games {state.year}: schedule, picks and bowl record"
    rec = next((r for r in conf_records(state) if r["conf"] == conf), None)
    lead = (f"{rec['n']} {conf} teams in the postseason, {rec['w']}-{rec['l']} so far. "
            if rec else "")
    desc = (f"{lead}Every {conf} bowl and playoff game with its date, TV and the "
            f"model's pick, and the final {conf} standings.")
    page = P._page_ld(title, desc, url)
    page["about"] = {"@type": "SportsOrganization", "name": conf,
                     "sport": "American football"}
    return P._head(title, desc, url, card=card, card_alt=f"The {conf} in the postseason",
                   ld=[page, P._crumbs([(P.SITE_NAME, P.SITE_URL + "/"),
                                        ("Teams", P.SITE_URL + "/teams/"), (conf, url)])])


def conference_body(state, conf, rows):
    """A conference's page once the regular season is over: its bowl and
    playoff games first, then how the season finished."""
    by_idx = _teams(state)
    now = datetime.now(timezone.utc)
    champ = None
    body = ""
    for r in sorted(rows, key=lambda r: (-r["conf_pct"], -r["p"]["win_conference"], r["team"])):
        idx = r["idx"]
        t = by_idx.get(idx)
        if r["p"]["win_conference"] >= 0.999:
            champ = idx
        kind, g = role(state, idx)
        if kind == "playoff":
            where = f"Playoff, No. {seed_of(state, idx)} seed"
        elif kind == "bowl":
            where = html.escape(g["bowl"])
        else:
            where = ""
        w, l = full_record(state, idx)
        mark = ' <span class="cl in">Champion</span>' if idx == champ else ""
        body += (f'<tr><td><div class="tm"><a href="../../team/{P.slug(r["team"])}/">'
                 f'{_logo(t, 20)}{html.escape(r["team"])}</a>{mark}</div></td>'
                 f'<td class="num">{r["conf_record"]}</td><td class="num">{w}-{l}</td>'
                 f'<td>{where}</td></tr>\n')
    table = ('<div class="tablewrap"><table class="confrace final"><thead><tr><th>Team</th>'
             '<th class="num">Conf</th><th class="num">Overall</th><th>Postseason</th>'
             f'</tr></thead><tbody>{body}</tbody></table></div>')
    others = " ".join(f'<a href="../{P.conf_slug(c)}/">{html.escape(c)}</a>'
                      for c in P.conferences(state.fbs_teams) if c != conf)
    return f"""<h1>The {html.escape(conf)} in the postseason</h1>
<p class="foot">Updated {now:%B} {now.day}.</p>
{conference_section(state, conf, heading=False)}
<h2>Final standings</h2>
{table}
<p class="otherconfs">Other conferences: {others}</p>
<p><a href="../../bowls/">Every bowl game</a> &middot; <a href="../../">Back to the guide</a></p>"""



# A game's own page

def matchup_games(state) -> list:
    """Every bowl and playoff game with both teams known, which is every
    game with a page of its own."""
    return [g for g in (view(state) or {}).get("games") or () if game_slug(state, g)]


def _title(state, g) -> str:
    by_idx = _teams(state)
    a, h = by_idx[g["away"]].school, by_idx[g["home"]].school
    rnd = g.get("round")
    if g["kind"] == "cfp":
        what = {0: "College Football Playoff first round",
                3: "national championship"}.get(rnd) or f"{g.get('bowl')}, playoff {B.ROUND_SHORT[rnd].lower()}"
    else:
        what = g["bowl"]
    if g.get("done"):
        return f"{a} vs {h} final score: {what} {state.year}"
    return f"{a} vs {h} prediction: {what} {state.year}, odds and pick"


def _pick_sentence(state, g, link=True) -> str:
    by_idx = _teams(state)
    if g.get("done"):
        hw = won(g, g["home"])
        w, l = (g["home"], g["away"]) if hw else (g["away"], g["home"])
        wp = g["home_points"] if hw else g["away_points"]
        lp = g["away_points"] if hw else g["home_points"]
        name = (lambda i: _link(state, i, 2)) if link else (lambda i: html.escape(by_idx[i].school))
        return f"{name(w)} beat {name(l)} {wp}-{lp}."
    p = g.get("p_home")
    if p is None:
        return ""
    fav = g["home"] if p >= 0.5 else g["away"]
    q = max(p, 1 - p)
    pts = round(abs(g.get("margin") or 0) * 2) / 2
    name = _link(state, fav, 2) if link else html.escape(by_idx[fav].school)
    by = f", by {pts:g} points" if pts >= 0.5 else ", though the margin is even"
    return f"The model has {name} winning in {P._pct(q)} of simulations{by}."


def matchup_questions(state, g):
    by_idx = _teams(state)
    a, h = by_idx[g["away"]].school, by_idx[g["home"]].school
    name = game_name(g)
    where = ", ".join(x for x in (g.get("venue"), g.get("city")) if x)
    out = []
    if not g.get("done") and g.get("p_home") is not None:
        out.append((f"Who is favored in {a} vs {h}?", _pick_sentence(state, g, link=False)))
    else:
        out.append((f"Who won {a} vs {h}?", _pick_sentence(state, g, link=False)))
    when = when_phrase(g)[3:]
    out.append((f"When is the {name}?", f"{when[:1].upper() + when[1:]}." if when else "Not set yet."))
    if g.get("tv"):
        out.append((f"What channel is {a} vs {h} on?", f"{g['tv']}."))
    if where:
        out.append((f"Where is the {name} played?", f"{where}."))
    return out


def matchup_head(state, g, card=None):
    slug = game_slug(state, g)
    url = f"{P.SITE_URL}/bowls/{slug}/"
    title = _title(state, g)
    by_idx = _teams(state)
    a, h = by_idx[g["away"]].school, by_idx[g["home"]].school
    desc = (f"{a} and {h} in {game_phrase(g)} {when_phrase(g)}. "
            + _pick_sentence(state, g, link=False))
    return P._head(title, desc, url, card=card, card_alt=title,
                   ld=[P._page_ld(title, desc, url),
                       P._crumbs([(P.SITE_NAME, P.SITE_URL + "/"),
                                  ("Bowls", P.SITE_URL + "/bowls/"), (game_name(g), url)]),
                       P._faq_ld(matchup_questions(state, g))])


def _results_list(state, idx) -> str:
    """A team's season, game by game, title game and postseason in."""
    by_idx = _teams(state)
    rows = []
    for x in state.games:
        if not x.get("completed") or idx not in (x["home_idx"], x["away_idx"]):
            continue
        home = x["home_idx"] == idx
        opp = x["away_idx"] if home else x["home_idx"]
        mine = x["home_points"] if home else x["away_points"]
        theirs = x["away_points"] if home else x["home_points"]
        rows.append((x["week"], "Title game" if x.get("is_ccg") else f"Week {x['week']}",
                     opp, home or x.get("neutral"), mine, theirs))
    for x in games_of(state, idx):
        if x.get("done"):
            home = x["home"] == idx
            opp = x["away"] if home else x["home"]
            mine = x["home_points"] if home else x["away_points"]
            theirs = x["away_points"] if home else x["home_points"]
            rows.append((99, game_name(x), opp, True, mine, theirs))
    rows.sort(key=lambda r: r[0])
    items = ""
    for _, label, opp, vs, mine, theirs in rows:
        t = by_idx.get(opp)
        name = _link(state, opp, 2) if t else "?"
        res = "W" if mine > theirs else "L"
        items += (f'<li><span class="wk">{html.escape(label)}</span>'
                  f'<span class="op">{"vs" if vs else "at"} {_logo(t, 16)}{name}</span>'
                  f'<b class="{res.lower()}">{res} {mine}-{theirs}</b></li>')
    return f'<ol class="results">{items}</ol>'


def _side_panel(state, g, side) -> str:
    by_idx = _teams(state)
    idx = g[side]
    t = by_idx[idx]
    w, l = full_record(state, idx)
    seed = g.get(f"{side}_seed")
    rank = _rank(state, idx)
    tags = []
    if seed:
        tags.append(f"No. {seed} seed")
    elif rank and rank <= 25:
        tags.append(f"CFP No. {rank}")
    if t.conference:
        tags.append(html.escape(t.conference))
    p = chance(g, idx)
    stake = ""
    o = odds_of(state, idx) if g["kind"] == "cfp" else None
    if o and not g.get("done") and g.get("round") is not None:
        r = g["round"]
        if o[r] > 0:
            stake = (f'<p class="stake">National title odds {P._pct(o[3])} now, '
                     f'{P._pct(o[3] / o[r])} with a win.</p>')
    big = ""
    if not g.get("done") and p is not None:
        big = (f'<span class="mu-p">{100 * p:.0f}<small>%</small></span>'
               f'<span class="mu-l">to win</span>')
    elif g.get("done"):
        pts = g[f"{side}_points"]
        big = f'<span class="mu-p">{pts}</span><span class="mu-l">{"Won" if won(g, idx) else "Lost"}</span>'
    return (f'<section class="mu-side"><div class="mu-top">{_logo(t, 44)}'
            f'<div><h2><a href="../../team/{P.slug(t.school)}/">{html.escape(t.school)}</a></h2>'
            f'<p class="mu-tag">{w}-{l}{", " if tags else ""}{", ".join(tags)}</p></div>'
            f'<div class="mu-big">{big}</div></div>{stake}'
            f'<h3>Season</h3>{_results_list(state, idx)}</section>')


def matchup_body(state, g):
    by_idx = _teams(state)
    a, h = by_idx[g["away"]], by_idx[g["home"]]
    venue = html.escape(g.get("venue") or "")
    city = html.escape(g.get("city") or "")
    place = (f" at {venue}" if venue else "") + (f" in {city}" if city else "")
    now = datetime.now(timezone.utc)
    if g.get("done"):
        lead = (f"<p>{_pick_sentence(state, g)} The {html.escape(game_name(g))} was played "
                f"{html.escape(when_phrase(g))}{place}.</p>")
    else:
        lead = (f"<p>{_link(state, a.idx, 2)} plays {_link(state, h.idx, 2)} in "
                f"{html.escape(game_phrase(g))} {html.escape(when_phrase(g))}{place}. "
                f"{_pick_sentence(state, g)}</p>")
    p = g.get("p_home")
    strip = ""
    if p is not None and not g.get("done"):
        strip = _strip(state, [(a.idx, 1 - p), (h.idx, p)])
    day = _et_date(g)
    same = [x for x in matchup_games(state) if x is not g and _et_date(x) == day]
    others = (f"<h2>Other games {_day_head(day)}</h2>\n<ol class=\"games\">"
              + "".join(game_row(state, x, 2) for x in sorted(same, key=lambda x: _start(x) or ""))
              + "</ol>") if same and day else ""
    links = (f'<p><a href="../">Every bowl game</a> &middot; <a href="../../playoff/">The playoff '
             f'bracket</a> &middot; <a href="../../team/{P.slug(a.school)}/">{html.escape(a.school)}</a>'
             f' &middot; <a href="../../team/{P.slug(h.school)}/">{html.escape(h.school)}</a></p>')
    return f"""<p class="mu-k">{html.escape(game_name(g))}</p>
<h1>{html.escape(a.school)} vs {html.escape(h.school)}</h1>
<p class="foot">{"Final" if g.get("done") else html.escape(kickoff(g))}. Updated {now:%B} {now.day}.</p>
{lead}
<div class="matchup">{strip}
<div class="mu-grid">{_side_panel(state, g, "away")}{_side_panel(state, g, "home")}</div>
</div>
{others}
{P._faq_html(matchup_questions(state, g))}
{links}"""



# Every team

def _status_cell(state, t) -> str:
    """Where a team's season stands, in a few words."""
    kind, g = role(state, t.idx)
    if kind == "playoff":
        gone = out_of_it(state, t.idx)
        k = seed_of(state, t.idx)
        if gone:
            return f"Playoff, No. {k} seed: out in {html.escape(game_phrase(gone))}"
        o = odds_of(state, t.idx)
        return f"Playoff, No. {k} seed: {P._pct(o[3])} to win the title"
    if kind == "bowl":
        href = game_href(state, g, 1)
        name = f'<a href="{href}">{html.escape(g["bowl"])}</a>' if href else html.escape(g["bowl"])
        r = won(g, t.idx)
        if r is not None:
            return f"{name}: {'won' if r else 'lost'}"
        return f"{name}: {P._pct(chance(g, t.idx), 0)} to win"
    return "Season over"


def teams_head(state, card=None):
    url = f"{P.SITE_URL}/teams/"
    title = (f"Every FBS team's {state.year} postseason: the playoff, bowl games "
             f"and final records")
    desc = (f"Where all {len(state.fbs_teams)} FBS teams' {state.year} seasons stand: "
            f"each playoff team's title odds, each bowl team's game and its chance, "
            f"and the records of the rest.")
    return P._head(title, desc, url, card=card, card_alt="Every team's postseason",
                   ld=[P._page_ld(title, desc, url),
                       P._crumbs([(P.SITE_NAME, P.SITE_URL + "/"), ("Teams", url)])])


def teams_body(state, teams):
    by_conf: dict = {}
    for t in teams:
        by_conf.setdefault(t.conference or "Independent", []).append(t)
    order = {"playoff": 0, "bowl": 1, "over": 2}
    out = ""
    for conf in sorted(by_conf):
        rows = ""
        for t in sorted(by_conf[conf], key=lambda t: (order[role(state, t.idx)[0]],
                                                       -(full_record(state, t.idx)[0]),
                                                       t.school)):
            w, l = full_record(state, t.idx)
            rows += (f'<tr><td><a href="../team/{P.slug(t.school)}/">{_logo(t, 20)}'
                     f'{html.escape(t.school)}</a></td><td class="num">{w}-{l}</td>'
                     f'<td>{_status_cell(state, t)}</td></tr>\n')
        head = (f'<a href="../conference/{P.conf_slug(conf)}/">{html.escape(conf)}</a>'
                if conf in P.conferences(teams) else html.escape(conf))
        out += (f'<section>\n<h2>{head}</h2>\n<table><thead><tr>'
                f'<th>Team</th><th class="num">Record</th><th>Postseason</th></tr></thead>\n'
                f'<tbody>{rows}</tbody></table>\n</section>\n')
    return f"""<h1>Every FBS team's postseason</h1>
<p class="foot">Records count the title game and any bowl or playoff game played.</p>
<div class="confs">
{out}</div>
<p><a href="../playoff/">The playoff bracket</a> &middot; <a href="../bowls/">Every bowl game</a></p>"""



def llms_txt(state, teams, n_sims) -> str:
    """The plain text map of the site, once it is about the postseason."""
    url = P.SITE_URL
    lines = [
        f"# {P.SITE_NAME}",
        "",
        f"> The {state.year} College Football Playoff round by round, from "
        f"{P._sims(n_sims)} simulated brackets played from the real seeds, and "
        f"every bowl game with the model's favorite and its chance to win.",
        "",
        "Each playoff team's page has its chance of every round, who it is "
        "likely to meet in each and its chance against each, and which other "
        "playoff games to root for. Each bowl team's page is about its bowl.",
        "",
        "## Pages",
        "",
        f"- [Home]({url}/): the bracket, the title odds and the week's games",
        f"- [Playoff]({url}/playoff/): the bracket and each team's odds by round",
        f"- [Bowls]({url}/bowls/): every bowl and playoff game with a pick, "
        f"in date order or by confidence, and each conference's bowl record",
        f"- [This week]({url}/this-week/): the next week of bowl and playoff games",
        f"- [CFP rankings]({url}/cfp-rankings/): the committee's final top 25",
        f"- [Methodology]({url}/how-it-works/): how the bracket and the bowls "
        f"are worked out",
        f"- [Every team]({url}/teams/): where each team's season stands",
        "",
        "## Games",
        "",
    ]
    for g in sorted(matchup_games(state), key=lambda g: _start(g) or ""):
        by_idx = _teams(state)
        lines.append(f"- [{by_idx[g['away']].school} vs {by_idx[g['home']].school}, "
                     f"{game_name(g)}]({url}/bowls/{game_slug(state, g)}/)")
    lines += ["", "## Conferences", ""]
    for c in P.conferences(teams):
        lines.append(f"- [{c} in the postseason]({url}/conference/{P.conf_slug(c)}/)")
    lines += ["", "## Teams", ""]
    for t in sorted(teams, key=lambda t: t.school):
        lines.append(f"- [{t.school}]({url}/team/{P.slug(t.school)}/): "
                     f"{re.sub(r'<[^>]+>', '', _status_cell(state, t))}")
    return "\n".join(lines) + "\n"
