"""Static pages for the exported site.

Every team gets its own address, so a search engine has something to index
and a link to a team lands on that team. The app takes over once its script
runs; what is written here is what a crawler and a cold visitor see first.
"""

from __future__ import annotations

import html
import json
import os
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import combinations
from math import comb

SITE_NAME = "CFB Rooting Guide"
# The basketball guide, which every page points to, and the name it goes by.
CBB_URL = "https://cbb.cfbroot.com"
CBB_NAME = "CBB Rooting Guide"
# What a page shows before its script runs, which the intro replaces.
INTRO_BLOCK = "<!--INTRO--><h2>Choose a team</h2><!--/INTRO-->"
# An unset variable arrives as an empty string from the build, which would
# leave every address relative: legal for a link, useless in a sitemap.
SITE_URL = (os.environ.get("CFBROOT_SITE_URL")
            or "https://goodsellkai.github.io/cfb-rooting").rstrip("/")


def slug(school: str) -> str:
    """A team's piece of the address: "Texas A&M" becomes texas-am."""
    s = unicodedata.normalize("NFKD", school).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s or "team"


def _sims(n: int) -> str:
    return f"{n / 1e6:g} million" if n >= 1_000_000 else f"{n:,}"


def _pct(x, digits=1, zero=False):
    """A chance as a percentage. One that rounds to nothing reads as under
    the smallest step shown, since a simulation cannot rule a thing out;
    ``zero`` lets a true zero through, for the conference measures."""
    if x is None:
        return "-"
    x = float(x)
    step = 10 ** -digits
    if abs(100 * x) < step / 2 and not (zero and x == 0):
        return f"<{step:.{digits}f}%"
    return f"{100 * x:.{digits}f}%"


# The conferences as the strip under the masthead names them.
_SHORT_CONF = {"American Athletic": "American", "Conference USA": "C-USA",
               "Mid-American": "MAC"}


def is_title_week(state, week) -> bool:
    """Whether ``week`` holds the conference title games and nothing else."""
    games = [g for g in state.games if g["week"] == week]
    return bool(games) and all(g["is_ccg"] for g in games)


def week_name(state, week) -> str:
    """How a page names a week: "week 9", or "championship week"."""
    return "championship week" if is_title_week(state, week) else f"week {week}"


def week_games(state, week) -> str:
    """A week's games, as a page names them."""
    return "title games" if is_title_week(state, week) else f"week {week} games"


def played_through(state) -> int:
    """The last week whose games are all in. While the title games are still
    to play that is the week before them, though only Army-Navy is left on
    the schedule after them."""
    week = state.current_week() - 1
    for g in state.games:
        if g["is_ccg"] and not g["completed"]:
            week = min(week, g["week"] - 1)
    return week


def subnav(teams, post=False) -> str:
    """Links to every page beyond a team's guide, for the strip under the
    masthead. The paths are from the site root; the build rewrites them for
    each page's depth. ``post`` leads with the bracket and the bowls once
    the playoff is seeded."""
    from ..config import POWER_CONFERENCES
    confs = sorted(conferences(teams),
                   key=lambda c: (c not in POWER_CONFERENCES, _SHORT_CONF.get(c, c)))
    links = [("/this-week/", "This week"), ("/cfp-rankings/", "CFP rankings")]
    if post:
        links = [("/playoff/", "Playoff"), ("/bowls/", "Bowls"),
                 ("/this-week/", "This week"), ("/cfp-rankings/", "CFP rankings")]
    links += [(f"/conference/{conf_slug(c)}/", _SHORT_CONF.get(c, c)) for c in confs]
    links.append(("/teams/", "All teams"))
    return "".join(f'<a href="{href}">{html.escape(name)}</a>' for href, name in links)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="minutes")


def _site() -> dict:
    return {"@type": "WebSite", "name": SITE_NAME, "url": SITE_URL + "/"}


def _publisher() -> dict:
    return {"@type": "Organization", "name": SITE_NAME, "url": SITE_URL + "/",
            "logo": {"@type": "ImageObject",
                     "url": f"{SITE_URL}/static/icon-512.png"}}


def _page_ld(title, description, url) -> dict:
    return {"@context": "https://schema.org", "@type": "WebPage",
            "name": title, "description": description, "url": url,
            "dateModified": _now(), "isPartOf": _site(),
            "publisher": _publisher()}


def _crumbs(trail) -> dict:
    """``[(name, url), ...]`` from the front page down to this one."""
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": i, "name": name, "item": url}
                for i, (name, url) in enumerate(trail, 1)]}


def _faq_ld(pairs) -> dict:
    return {"@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [
                {"@type": "Question", "name": q,
                 "acceptedAnswer": {"@type": "Answer", "text": a}}
                for q, a in pairs]}


def _faq_html(pairs) -> str:
    out = "<h2>Questions</h2>\n<dl class=\"faq\">\n"
    for q, a in pairs:
        out += (f"<dt>{html.escape(q)}</dt>\n"
                f"<dd>{a}</dd>\n")
    return out + "</dl>"


# Google Analytics, for the ad networks that ask for its numbers. Off until a
# build is given the property's id (CFBROOT_GA_ID, the repository's GA_ID).
GA_ID = os.environ.get("CFBROOT_GA_ID", "").strip()
# Where analytics cookies need consent first: the EU, Iceland, Liechtenstein,
# Norway, the United Kingdom and Switzerland. There it runs without them,
# which is what lets the site go without a consent banner.
GA_NO_COOKIES = ("AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT "
                 "RO SK SI ES SE IS LI NO GB CH").split()
GA_HOSTS = {
    "script-src": "https://www.googletagmanager.com",
    "connect-src": ("https://*.google-analytics.com https://*.analytics.google.com "
                    "https://*.googletagmanager.com"),
    "img-src": "https://*.google-analytics.com https://*.googletagmanager.com",
}


def _ga() -> str:
    """The Analytics tag for a page's head, or nothing while it is off.

    Opening any page with ``?me`` stops that browser being counted, so Kai's
    own visits stay out of the numbers; ``?me=off`` counts it again. The front
    page holds its view while app.js brings back a saved team, so the visit
    counts once, as the team's page (``CFBROOT_HELD``, released by app.js if
    no team comes).
    """
    if not re.fullmatch(r"G-[A-Z0-9]+", GA_ID):
        return ""
    denied = "ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied'"
    return (f'\n<script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}">'
            "</script>\n<script>window.dataLayer=window.dataLayer||[];"
            "function gtag(){dataLayer.push(arguments);}"
            "(function(){var p=location.pathname,q=location.search,h=false;try{"
            "if(/[?&]me=off\\b/.test(q))localStorage.removeItem('cfbroot.me');"
            "else if(/[?&]me\\b/.test(q))localStorage.setItem('cfbroot.me','1');"
            f"if(localStorage.getItem('cfbroot.me'))window['ga-disable-{GA_ID}']=true;"
            "h=p==='/'&&!!localStorage.getItem('cfbroot.team')"
            "&&!sessionStorage.getItem('cfbroot.home');}catch(e){}"
            "window.CFBROOT_HELD=h;"
            f"gtag('consent','default',{{{denied},analytics_storage:'denied',"
            f"region:{json.dumps(GA_NO_COOKIES, separators=(',', ':'))}}});"
            f"gtag('consent','default',{{{denied},analytics_storage:'granted'}});"
            "gtag('js',new Date());"
            f"gtag('config','{GA_ID}',{{send_page_view:!h}});}})();</script>")


# Where questions go: the privacy page and every footer.
CONTACT = "goodsellkai@gmail.com"

# Who writes the pages, for the markup that asks for an author.
AUTHOR = {"@type": "Person", "name": "Kai Goodsell",
          "url": "https://github.com/goodsellkai"}

# Impact (the affiliate network) checks the front page for this tag, written
# exactly as Impact gave it.
IMPACT_VERIFY = ("<meta name='impact-site-verification' "
                 "value='6568a9c6-9439-48bf-8608-35318a6709f8'>")


def _head(title, description, url, extra="", ld=None, card=None, card_alt="",
          index=True):
    t, d = html.escape(title), html.escape(description)
    # A drawn share card when the build made one; the header photo otherwise.
    size = (1200, 630) if card else (1280, 720)
    card = card or f"{SITE_URL}/static/header/1.jpg"
    alt = html.escape(card_alt or title)
    blocks = ld if ld is not None else [_page_ld(title, description, url)]
    robots = ('<meta name="robots" content="index, follow, max-snippet:-1, '
              f'max-image-preview:large">\n<link rel="canonical" href="{url}">'
              if index else '<meta name="robots" content="noindex">')
    scripts = "".join(
        '\n<script type="application/ld+json">'
        + json.dumps(b, separators=(",", ":")) + "</script>"
        for b in blocks)
    return f"""<title>{t}</title>
<meta name="description" content="{d}">
{robots}
<meta property="og:type" content="website">
<meta property="og:site_name" content="{SITE_NAME}">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{card}">
<meta property="og:image:width" content="{size[0]}">
<meta property="og:image:height" content="{size[1]}">
<meta property="og:image:alt" content="{alt}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:image" content="{card}">
<meta name="twitter:image:alt" content="{alt}">{scripts}{extra}{_ga()}"""


def home_questions(state, n_sims, race=()):
    week = state.default_week() or state.current_week()
    leader = (f"{race[0][0]} at {_pct(race[0][1])}, then "
              + ", ".join(f"{t} at {_pct(o)}" for t, o in race[1:3])
              if race else "")
    return [
        ("Which games should I root for this week?",
         f"Pick your team to see the {week_games(state, week)}, each ranked by its effect "
         f"on your team's playoff odds, from {_sims(n_sims)} simulated "
         f"seasons. The most important game is often one your team is not "
         f"playing in."),
        ("Who is most likely to make the College Football Playoff?",
         f"{leader}." if leader else
         "The teams on the front page, in order of their odds."),
        ("How are these playoff odds calculated?",
         f"The rest of the season is simulated {_sims(n_sims)} times. Each "
         f"simulated season is rated with Kenneth Massey's model, ranked by a "
         f"model of the selection committee and played through the 12-team "
         f"bracket."),
        ("Can I simulate the rest of the season?",
         "Yes. The season simulator plays out one simulated season at a "
         "time, week by week, through the conference title games, selection "
         "day and the 12-team bracket."),
    ]


def home_head(state, n_sims, race=(), card=None):
    from . import post
    if post.seeded(state):
        return post.home_head(state, n_sims, card)
    week = state.default_week() or state.current_week()
    desc = (f"College Football Playoff odds for all 138 teams, and which "
            f"{week_games(state, week)} move them. Every remaining {state.year} game "
            f"scored on {_sims(n_sims)} simulated seasons.")
    title = (f"College Football Playoff odds {state.year} and who to root for "
             f"| {SITE_NAME}")
    page = _page_ld(title, desc, SITE_URL + "/")
    site = dict(_site())
    site["@context"] = "https://schema.org"
    site["description"] = desc
    app = {"@context": "https://schema.org", "@type": "WebApplication",
           "name": SITE_NAME, "url": SITE_URL + "/", "description": desc,
           "applicationCategory": "SportsApplication", "operatingSystem": "Any",
           "browserRequirements": "Requires JavaScript",
           "isAccessibleForFree": True, "author": AUTHOR,
           "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}}
    return _head(title, desc, SITE_URL + "/", extra="\n" + IMPACT_VERIFY,
                 card=card, card_alt=f"Who to root for, week {week}",
                 ld=[site, page, app,
                     _faq_ld(home_questions(state, n_sims, race))])


def record(state, idx):
    """``(wins, losses, conference wins, conference losses, results)``."""
    w = l = cw = cl = 0
    results = []
    for g in state.games:
        if not g["completed"] or g["is_ccg"]:
            continue
        if idx not in (g["home_idx"], g["away_idx"]):
            continue
        home = g["home_idx"] == idx
        mine = g["home_points"] if home else g["away_points"]
        theirs = g["away_points"] if home else g["home_points"]
        won = mine > theirs
        w, l = w + won, l + (not won)
        if g["conference_game"]:
            cw, cl = cw + won, cl + (not won)
        results.append({"week": g["week"], "won": won,
                        "opponent": g["away"] if home else g["home"],
                        "at": "" if home else "at ",
                        "score": f"{mine}-{theirs}"})
    results.sort(key=lambda r: r["week"])
    return w, l, cw, cl, results


def _link(school, fbs, depth=1):
    """A team's name, linked to its page when it has one."""
    name = html.escape(school)
    if school not in fbs:
        return name
    return f'<a href="{"../" * depth}{slug(school)}/">{name}</a>'


def _root_lines(payload, week, fbs):
    """The games this week that move this team's playoff odds most."""
    games = [g for g in payload["games"]
             if g["week"] == week and g["swings"]["make_playoff"]["sig_week"]]
    games.sort(key=lambda g: -abs(g["swings"]["make_playoff"]["delta"]))
    out = []
    for g in games[:6]:
        sw = g["swings"]["make_playoff"]
        root = g["home"] if sw["home"] else g["away"]
        other = g["away"] if sw["home"] else g["home"]
        out.append((root, other, abs(sw["delta"])))
    return out


# What a team needs: each game it has left with its odds after a win and
# after a loss, its title game, and its odds at each final record. Every
# measure has a phrase, so the app can say the same for any of them.
PHRASES = {
    "make_playoff": "makes the playoff",
    "win_conference": "wins the {c}",
    "make_conf_title_game": "reaches the {c} title game",
    "top4_seed": "earns a first-round bye",
    "reach_quarterfinal": "reaches the quarterfinals",
    "reach_semifinal": "reaches the semifinals",
    "reach_title_game": "reaches the national title game",
    "win_national_title": "wins the national title",
    "finish_ranked": "finishes ranked",
    "six_wins": "wins six games",
}
# A final record that comes up in fewer seasons than this is left out, and
# one needs this many seasons behind it before it decides what a team needs.
RECORD_FLOOR = 0.005
RECORD_SEASONS = 1000
GOALS = {
    "make_playoff": "make the playoff",
    "win_conference": "win the {c}",
    "make_conf_title_game": "reach the {c} title game",
    "top4_seed": "earn a first-round bye",
    "reach_quarterfinal": "reach the quarterfinals",
    "reach_semifinal": "reach the semifinals",
    "reach_title_game": "reach the national title game",
    "win_national_title": "win the national title",
    "finish_ranked": "finish ranked",
    "six_wins": "win six games",
}


def conf_slug(conference: str) -> str:
    return slug(conference)


def has_conference(team) -> bool:
    c = team.conference or ""
    return bool(c) and "independent" not in c.lower()


def own_rows(team, payload, key="make_playoff"):
    """The team's games left, with its chance in each, the measure after a
    win and after a loss, and how widely the game spreads it: the gap times
    the square root of p(1-p), as app.js has it."""
    rows = []
    for g in sorted(payload.get("own_games") or (),
                    key=lambda g: (g["week"], g.get("start_date") or "")):
        s = (g.get("swings") or {}).get(key) or {}
        home = g["home"] == team.school
        win = s.get("p_if_home") if home else s.get("p_if_away")
        lose = s.get("p_if_away") if home else s.get("p_if_home")
        ph = g.get("p_home_win")
        if win is None or lose is None or ph is None:
            continue
        chance = ph if home else 1 - ph
        # too few seasons with the unlikely result to measure it
        sure = s.get("reliable") is not False
        rows.append({"week": g["week"], "home": home,
                     "where": "vs" if home or g.get("neutral") else "at",
                     "opponent": g["away"] if home else g["home"],
                     "chance": chance, "win": win, "lose": lose, "game": g,
                     "sure": sure,
                     # the gap between the results, weighted by how likely
                     # each is: the toughest game, not the easiest one to lose
                     "move": (chance * (1 - chance)) ** 0.5 * abs(win - lose)
                             if sure else 0.0})
    return rows


def record_rows(payload):
    """Final records worth showing, best first."""
    return [r for r in payload.get("by_record") or () if r["p"] >= RECORD_FLOOR]


def _record_at(payload, wins):
    for r in payload.get("by_record") or ():
        if r["wins"] == wins and r["n"] >= RECORD_SEASONS:
            return r
    return None


def needs_text(state, team, payload, key="make_playoff", name=None):
    """What the team needs: whether it can afford a loss, has to win out or
    needs help, the game that decides the most, its title game and its bowl
    chances where those are in doubt. ``name`` links an opponent."""
    name = name or html.escape
    school = html.escape(team.school)
    conf = html.escape(team.conference or "conference")
    phrase = PHRASES[key].format(c=conf)
    goal = GOALS[key].format(c=conf)
    games = own_rows(team, payload, key)
    left = len(payload.get("own_games") or ())
    w, _, _, _, _ = record(state, team.idx)
    out = []

    def rec(r):
        return f"{r['wins']}-{r['losses']}"

    def odds(r):
        return _pct(r["odds"][key])

    if left:
        r0, r1, r2 = (_record_at(payload, w + left - k) for k in range(3))
        o0, o1, o2 = (r["odds"][key] if r else None for r in (r0, r1, r2))
        if r2 and o2 >= 0.6:
            out += [f"{school} can lose twice and still {goal}.",
                    f"At {rec(r2)} it {phrase} in {odds(r2)}."]
        elif r1 and o1 >= 0.6:
            out += [f"{school} can afford one loss.",
                    f"At {rec(r1)} it {phrase} in {odds(r1)}"
                    + (f", at {rec(r2)} in {odds(r2)}." if r2 else ".")]
        elif r0 and o0 >= 0.5 and (not r1 or o1 < 0.25):
            out += [f"{school} has to win out.",
                    f"At {rec(r0)} it {phrase} in {odds(r0)}"
                    + (f", at {rec(r1)} in {odds(r1)}." if r1 else ".")]
        elif r0 and o0 >= 0.25:
            out.append(f"Winning out puts {school} at {odds(r0)}."
                       + (f" At {rec(r1)} it {phrase} in {odds(r1)}." if r1 else ""))
        elif r0 and o0 >= 0.005:
            out += [f"{school} needs help even if it wins out.",
                    f"At {rec(r0)} it {phrase} in {odds(r0)}."]
        elif r0:
            out.append(f"Even at {rec(r0)}, {school} {phrase} in {odds(r0)} of seasons.")

    sure = [r for r in games if r["move"] > 0]
    if sure and left > 1:
        big = max(sure, key=lambda r: r["move"])
        where = "at" if big["where"] == "at" else "against"
        out.append(f"The game that decides the most is {where} "
                   f"{name(big['opponent'])} in week {big['week']}: "
                   f"{_pct(big['win'])} with a win, {_pct(big['lose'])} with a loss.")
    elif sure:
        r = sure[0]
        where = "at" if r["where"] == "at" else "against"
        out.append(f"Its last game is {where} {name(r['opponent'])}: "
                   f"{_pct(r['win'])} with a win, {_pct(r['lose'])} with a loss.")

    tg = payload.get("title_game")
    if tg and key not in ("win_conference", "make_conf_title_game"):
        reach = tg["p"][0] + tg["p"][1]
        won, lost, missed = tg["odds"][key]
        if reach >= RECORD_FLOOR and won is not None and lost is not None:
            out.append(f"It reaches the {conf} title game in {_pct(reach)} of "
                       f"seasons. Winning it puts {school} at {_pct(won)} and "
                       f"losing it at {_pct(lost)}"
                       + (f"; missing it leaves {_pct(missed)}." if missed is not None
                          else "."))

    bowl = sum((payload.get("wins_distribution") or [])[6:])
    if 0.02 <= bowl <= 0.98:
        out.append(f"It reaches six wins and a bowl in {_pct(bowl)} of seasons.")
    return " ".join(out)


def _needs_html(state, team, payload, fbs):
    """The written version of the app's What X needs block."""
    school = html.escape(team.school)
    games = own_rows(team, payload)
    summary = needs_text(state, team, payload, name=lambda s: _link(s, fbs))
    out = f"<h2>What {school} needs to make the playoff</h2>\n"
    if summary:
        out += f"<p>{summary}</p>\n"
    if games:
        rows = "".join(
            f"<tr><td>Week {r['week']}</td>"
            f"<td>{r['where']} {_link(r['opponent'], fbs)}</td>"
            f"<td>{_pct(r['chance'])}</td>"
            f"<td>{_pct(r['win']) if r['sure'] or r['chance'] >= 0.5 else '-'}</td>"
            f"<td>{_pct(r['lose']) if r['sure'] or r['chance'] < 0.5 else '-'}</td></tr>\n"
            for r in games)
        out += ("<table><thead><tr><th>Week</th><th>Opponent</th>"
                "<th>Win probability</th><th>Playoff odds after a win</th>"
                "<th>After a loss</th></tr></thead>\n"
                f"<tbody>{rows}</tbody></table>\n")
    else:
        out += "<p>The regular season is over.</p>\n"
    recs = record_rows(payload)
    if games and len(recs) > 1:
        rows = "".join(
            f"<tr><td>{r['wins']}-{r['losses']}</td><td>{_pct(r['p'])}</td>"
            f"<td>{_pct(r['odds']['make_playoff'])}</td></tr>\n" for r in recs)
        out += (f"<h3>{school}'s playoff odds by final record</h3>\n"
                "<table><thead><tr><th>Regular season</th>"
                "<th>Chance of that record</th><th>Playoff odds</th></tr></thead>\n"
                f"<tbody>{rows}</tbody></table>\n")
    return out


# From this week, a team's title asks whether it can still make the playoffs.
STILL_WEEK = 9


def team_head(state, team, payload, week, card=None):
    from . import post
    if post.seeded(state):
        return post.team_head(state, team, payload, card,
                              post.card_story(state, team)["alt"])
    h = payload["headline"]
    w, l, _, _, _ = record(state, team.idx)
    p = _pct(h["make_playoff"]["p"])
    url = f"{SITE_URL}/team/{slug(team.school)}/"
    # Worded as the searches that find the page are. They are questions, "can
    # oklahoma still make the playoffs", and "still" once the season is well
    # along; "playoff odds" goes to sportsbooks. No percentage: Google can show
    # a title for days after the odds have moved.
    still = " still" if (week or 0) >= STILL_WEEK else ""
    title = (f"Can {team.school}{still} make the playoffs? {state.year} chances, "
             f"scenarios, who to root for")
    desc = (f"{team.school}'s playoff chances are {p} at {w}-{l} going into week "
            f"{week}, from {_sims(payload['n_sims'])} simulated seasons. What it "
            f"needs, its scenarios and which games to root for.")
    faq = _faq_ld(team_questions(state, team, payload, week, plain=True))
    middle = ((team.conference, f"{SITE_URL}/conference/{conf_slug(team.conference)}/")
              if has_conference(team) else ("Teams", SITE_URL + "/teams/"))
    crumbs = _crumbs([(SITE_NAME, SITE_URL + "/"), middle, (team.school, url)])
    about = {"@type": "SportsTeam", "name": team.school,
             "sport": "American football", "url": url}
    if team.conference and "independent" not in team.conference.lower():
        about["memberOf"] = {"@type": "SportsOrganization",
                             "name": team.conference}
    # No games as events: Google reads those as events to attend and wants a
    # venue for each, which the build does not keep.
    page = _page_ld(title, desc, url)
    page["about"] = about
    # The writeup is an article that is rewritten every build, so it says
    # when, and who by. No first-published date: the site does not keep one.
    article = {"@context": "https://schema.org", "@type": "Article",
               "headline": title, "description": desc, "url": url,
               "mainEntityOfPage": url, "dateModified": _now(),
               "author": AUTHOR, "publisher": _publisher(),
               "about": {"@type": "SportsTeam", "name": team.school}}
    if card:
        article["image"] = [card]
    story = card_story(state, team, payload, week)
    return _head(title, desc, url, card=card, card_alt=story["alt"],
                 ld=[page, article, crumbs, faq])


def card_story(state, team, payload, week):
    """What a team's share card says, and the same in words for its alt text.

    One number, for the race the team is really in: the playoff, or failing a
    real chance of that, its conference title, then a place in the title
    game. A team with none of those gets its expected wins rather than a
    0.00%. Then this week's call for that same number: the game to root for,
    or failing one worth calling, the team's own game.
    """
    from . import post
    if post.seeded(state):
        return post.card_story(state, team)
    h = payload["headline"]
    conf = team.conference or ""
    indie = not conf or "independent" in conf.lower()
    races = [("make_playoff", ["to make the", "playoff"])]
    if not indie:
        races += [("win_conference", ["to win the", conf]),
                  ("make_conf_title_game", ["to reach the", f"{conf} title game"])]
    key, label = next(((k, lab) for k, lab in races if h[k]["p"] >= 0.005),
                      (None, ["wins expected", "this season"]))
    if key:
        number, unit = f"{100 * h[key]['p']:.2f}", "%"
    else:
        number, unit = f"{payload['expected_wins']:.1f}", ""

    w, l, cw, cl, _ = record(state, team.idx)
    rec = f"{w}-{l}" + (f" ({cw}-{cl} {conf})" if cw + cl and not indie else "")
    # The committee's rank once it ranks anyone, and the AP's only before.
    kind, name = ("cfp", "CFP") if state.polls.get("cfp") else ("ap", "AP")
    rank = state.polls.get(kind, {}).get(team.idx)
    if rank:
        rec += f", {name} No. {rank}"

    games = [g for g in payload["games"] if key and g["week"] == week
             and g["swings"][key].get("sig_week")]
    games.sort(key=lambda g: -abs(g["swings"][key]["delta"]))
    own = [g for g in payload["own_games"] if g["week"] == week]
    if games:
        g = games[0]
        home = g["swings"][key]["home"]
        root, other = (g["home"], g["away"]) if home else (g["away"], g["home"])
        ri, oi = ((g["home_idx"], g["away_idx"]) if home
                  else (g["away_idx"], g["home_idx"]))
        line = [("t", f"Week {week}: root for "), ("logo", ri), ("hl", root),
                ("t", " over "), ("logo", oi), ("t", other)]
        said = f"Week {week}: root for {root} over {other}."
    elif own:
        g = own[0]
        at_home = g["home"] == team.school
        opp = g["away"] if at_home else g["home"]
        oi = g["away_idx"] if at_home else g["home_idx"]
        chance = g["p_home_win"] if at_home else 1 - g["p_home_win"]
        where = "vs " if at_home or g.get("neutral") else "at "
        line = [("t", f"Week {week}: {where}"), ("logo", oi),
                ("t", f"{opp}, {100 * chance:.0f}% to win")]
        said = f"Week {week}: {where}{opp}, {100 * chance:.0f}% to win."
    else:
        line = [("t", "Who to root for, week by week")]
        said = ""
    alt = f"{team.school}, {rec}: {number}{unit} {' '.join(label)}. {said}"
    return {"abbr": team.abbreviation or team.school[:3].upper(),
            "record": rec, "number": number, "unit": unit, "label": label,
            "line": line, "alt": alt.strip()}


def team_questions(state, team, payload, week, plain=False):
    """The questions a fan arrives with, and the model's answers."""
    h = payload["headline"]
    school = team.school
    w, l, _, _, _ = record(state, team.idx)
    conf = team.conference or "conference"
    fbs = {t.school for t in state.fbs_teams}
    roots = _root_lines(payload, week, fbs)
    own = sorted(payload["own_games"], key=lambda g: g["week"])

    def name(school_name):
        return html.escape(school_name) if plain else _link(school_name, fbs)

    playoff = (f"{html.escape(school)} is {w}-{l} and makes the playoff in "
               f"{_pct(h['make_playoff']['p'])} of "
               f"{_sims(payload['n_sims'])} simulated seasons, with "
               f"{payload['expected_wins']:.1f} projected wins. It wins the "
               f"{html.escape(conf)} in {_pct(h['win_conference']['p'])} and "
               f"the national title in "
               f"{_pct(h['win_national_title']['p'], 2)}.")

    if roots:
        top = roots[0]
        rooting = (f"{name(top[0])} over {name(top[1])}, worth "
                   f"{_pct(top[2], 2)} in playoff odds")
        if len(roots) > 1:
            rooting += f", then {name(roots[1][0])} over {name(roots[1][1])}"
        rooting += "."
    else:
        rooting = (f"No other game this week has a significant effect on "
                   f"{html.escape(school)}'s playoff odds.")

    hardest = ""
    if own:
        game = min(own, key=lambda g: g["p_home_win"] if g["home"] == school
                   else 1 - g["p_home_win"])
        at_home = game["home"] == school
        mine = game["p_home_win"] if at_home else 1 - game["p_home_win"]
        other = game["away"] if at_home else game["home"]
        hardest = (f"{'Hosting' if at_home else 'At'} {name(other)} in "
                   f"week {game['week']}, with a {_pct(mine)} chance to win.")

    how = (f"The rest of the season is simulated {_sims(payload['n_sims'])} "
           "times. Each simulated season is rated, ranked by a model of the "
           "selection committee and played through the bracket. A game's "
           f"impact is the difference in {html.escape(school)}'s playoff odds "
           "between the simulations each team wins it.")

    out = [(f"Can {school} make the College Football Playoff, and what are its chances?",
            playoff)]
    needs = needs_text(state, team, payload, name=name)
    if needs:
        out.append((f"What does {school} need to make the playoff?", needs))
    race = clinch_question(state, team, week, name)
    if race:
        out.append(race)
    out.append((f"Who should {school} fans root for in {week_name(state, week)}?", rooting))
    if hardest:
        out.append((f"What is {school}'s toughest game left?", hardest))
    if h["make_playoff"]["p"] >= 0.005:
        out.append((f"What are {school}'s national championship odds?",
                    f"{html.escape(school)} wins the national title in "
                    f"{_pct(h['win_national_title']['p'], 2)} of simulated seasons. "
                    f"It reaches the semifinals in {_pct(h['reach_semifinal']['p'])} "
                    f"and the title game in {_pct(h['reach_title_game']['p'])}."))
    six = (h.get("six_wins") or {}).get("p")
    if w >= 6:
        out.append((f"Is {school} bowl eligible?",
                    f"Yes. {html.escape(school)} has {w} wins, and six make a team "
                    f"bowl eligible."))
    elif six is not None:
        out.append((f"Will {school} be bowl eligible?",
                    f"{html.escape(school)} is {w}-{l} and reaches six wins, which "
                    f"makes a team bowl eligible, in {_pct(six)} of simulated seasons."
                    if six > 0 else
                    f"No. {html.escape(school)} is {w}-{l} and can no longer reach "
                    f"six wins."))
    out.append((f"How are {school}'s playoff odds calculated?", how))
    if plain:
        out = [(q, re.sub(r"<[^>]+>", "", a)) for q, a in out]
    return out


def team_body(state, team, payload, week):
    """The line shown while the page is still loading."""
    from . import post
    if post.seeded(state):
        return post.team_body(state, team)
    h = payload["headline"]
    return f"""<h2>{html.escape(team.school)} playoff odds</h2>
<p>{html.escape(team.school)} makes the College Football Playoff in
{_pct(h["make_playoff"]["p"])} of {_sims(payload["n_sims"])} simulated
{state.year} seasons. Loading the week {week} guide&hellip;</p>"""


def team_writeup(state, team, payload, week):
    """The written page, which stays on screen once the app has loaded."""
    from . import post
    if post.seeded(state):
        return post.team_writeup(state, team, payload)
    h = payload["headline"]
    school = html.escape(team.school)
    conf = html.escape(team.conference or "")
    fbs = {t.school for t in state.fbs_teams}
    w, l, cw, cl, results = record(state, team.idx)
    espn = (getattr(team, "espn_odds", None) or {}).get("make_playoff")
    league = sorted(payload["league"], key=lambda r: -r["p"]["make_playoff"])
    place = next((i for i, r in enumerate(league, 1)
                  if r["team"] == team.school), None)
    now = datetime.now(timezone.utc)
    day = f"{now:%B} {now.day}"

    lead = (f"<p>{school} is {w}-{l}"
            + (f" ({cw}-{cl} in the {conf})" if cw + cl else "")
            + f" through week {played_through(state)} of the {state.year} "
            f"season. It makes the College Football Playoff in "
            f"{_pct(h['make_playoff']['p'])} of {_sims(payload['n_sims'])} "
            f"simulated seasons"
            + (f" (ESPN's FPI: {_pct(espn)})" if espn is not None else "")
            + f", wins the {conf or 'conference'} in "
            f"{_pct(h['win_conference']['p'])}"
            + (f", earns a top-four seed and first-round bye in "
               f"{_pct(h['top4_seed']['p'])}"
               if h["top4_seed"]["p"] >= 0.001 else "")
            + f" and wins the national title in "
            f"{_pct(h['win_national_title']['p'], 2)}, with "
            f"{payload['expected_wins']:.1f} projected wins.</p>")
    if place:
        lead += (f"<p>That is the {_ordinal(place)}-best playoff chance among "
                 f"the {len(league)} FBS teams.")
        rank = payload.get("cfp_rank") or {}
        if rank.get("rank") and rank["rank"] <= 25:
            lead += (f" In the model's <a href=\"../../cfp-rankings/\">projected "
                     f"CFP rankings</a> after week {rank['week']}, it is No. "
                     f"{rank['rank']}.")
        lead += "</p>"

    roots = _root_lines(payload, week, fbs)
    if roots:
        lines = "\n".join(
            f"<li>{_link(a, fbs)} over {_link(b, fbs)}, worth "
            f"{_pct(d, 2)}</li>" for a, b, d in roots)
        rooting = (f"<h2>Who {school} fans should root for in {week_name(state, week)}</h2>\n"
                   f"<p>The {week_games(state, week)} that move {school}'s playoff "
                   f"odds the most.</p>\n<ul>{lines}</ul>")
    else:
        rooting = (f"<h2>Who {school} fans should root for in {week_name(state, week)}</h2>\n"
                   f"<p>No other game this week has a significant effect on "
                   f"{school}'s playoff odds.</p>")

    schedule = _needs_html(state, team, payload, fbs)
    title_path = clinch_panel(state, team, week)

    if results:
        played = "; ".join(
            f"week {r['week']}, {'beat' if r['won'] else 'lost to'} "
            f"{_link(r['opponent'], fbs)} {r['score']}" for r in results)
        so_far = f"<h2>{school}'s results</h2>\n<p>{played}.</p>"
    else:
        so_far = ""

    mates = [r for r in payload["league"]
             if r["conference"] == team.conference and team.conference]
    race = ""
    if has_conference(team) and len(mates) > 1:
        mates.sort(key=lambda r: -r["p"]["win_conference"])
        rows = ""
        for r in mates[:10]:
            mark = ' class="mine"' if r["team"] == team.school else ""
            rows += (f"<tr{mark}><td>{_link(r['team'], fbs)}</td>"
                     f"<td>{_pct(r['p']['win_conference'])}</td>"
                     f"<td>{_pct(r['p']['make_playoff'])}</td></tr>\n")
        race = (f"<h2>The {conf} race</h2>\n"
                f"<table><thead><tr><th>Team</th><th>Wins the {conf}</th>"
                f"<th>Makes the playoff</th></tr></thead>\n"
                f"<tbody>{rows}</tbody></table>\n"
                f"<p><a href=\"../../conference/{conf_slug(team.conference)}/\">"
                f"The {conf} title race</a>: every team, the likeliest title "
                f"games and how ties are broken.</p>")

    faq = _faq_html(team_questions(state, team, payload, week))
    return f"""<h1>{school} playoff odds and who to root for</h1>
<p class="foot">Updated {day}, after week {played_through(state)}.</p>
{lead}
{rooting}
{schedule}
{title_path}
{so_far}
{race}
<p>Play out the rest of {school}'s season, through selection day and the
bracket, in the <a href="../../{SIM_PATH}">season simulator</a>.</p>
{faq}
<p><a href="../../teams/">All {len(league)} teams</a> &middot;
<a href="../../{SIM_PATH}">Season simulator</a> &middot;
<a href="../../how-it-works/">Methodology</a></p>"""


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def _team_row(school, logo, odds=None, best=1.0, pos=None):
    art = (f'<img src="{html.escape(logo)}" alt="" width="22" height="22">'
           if logo else '<span class="noart"></span>')
    bar = ""
    if odds is not None:
        width = max(2, round(100 * odds / best)) if best else 2
        bar = (f'<span class="odds"><span class="barline">'
               f'<i style="width:{width}%"></i></span>'
               f'<b>{_pct(odds, 2)}</b></span>')
    rank = f'<span class="pos">{pos}</span>' if pos else ""
    return (f'<li>{rank}{art}<a href="team/{slug(school)}/">'
            f'{html.escape(school)}</a>{bar}</li>')


def home_body(state, teams, n_sims, race=(), bubble=(), stakes=None,
              league=None, projection=None):
    from . import post
    if post.seeded(state):
        return post.home_body(state, teams, n_sims)
    week = state.current_week()
    logos = {t.school: t.logo for t in teams}
    best = race[0][1] if race else 1.0
    top = "\n".join(_team_row(s, logos.get(s), o, best, i)
                    for i, (s, o) in enumerate(race, 1))
    edge = "\n".join(_team_row(s, logos.get(s), o, best)
                     for s, o in bubble)
    return f"""<div class="hero">
<div>
<h1>Root for the right team</h1>
<p class="lead">The game that matters most is often one your team is not
playing in.</p>
<p class="simstat"><b>{_sims(n_sims)}</b><span>simulated seasons behind every
number, each one rated, ranked the way the selection committee works and
played through the 12-team bracket. <a href="how-it-works/">Methodology</a></span></p>
<p class="cta"><a href="#team">Pick your team</a> or start with one of these.</p>
</div>

<div class="boards">
  <div>
    <h2>The race, {week_name(state, state.default_week() or week)}</h2>
    <ol class="race">
{top}
    </ol>
  </div>
  <div>
    <h2>On the bubble</h2>
    <ol class="race">
{edge}
    </ol>
    <p class="foot"><a href="teams/">All {len(teams)} teams</a>
    <a href="cfp-rankings/">CFP rankings</a>
    <a href="{SIM_PATH}">Season simulator</a></p>
  </div>
</div>
</div>

<div class="home-two">
{_stakes_home(state, stakes)}
{_field_home(state, projection)}
</div>
{_races_home(state, league)}
{_faq_html(home_questions(state, n_sims, race))}"""


def teams_head(state, n_sims=None, card=None):
    from . import post
    if post.seeded(state):
        return post.teams_head(state, card)
    return _teams_head(state, n_sims, card)


def _teams_head(state, n_sims=None, card=None):
    desc = (f"Playoff odds and a rooting guide for all 138 FBS teams, "
            f"updated through week {state.current_week()} of the {state.year} "
            f"season.")
    url = f"{SITE_URL}/teams/"
    title = (f"Playoff chances for every FBS team ({state.year}): odds to make "
             f"the playoff")
    sims = f"{_sims(n_sims)} simulated" if n_sims else "simulated"
    dataset = {"@context": "https://schema.org", "@type": "Dataset",
               "name": f"{state.year} College Football Playoff odds for every "
                       f"FBS team",
               "description": (
                   f"How often each FBS team reaches the College Football "
                   f"Playoff across {sims} {state.year} seasons, as of week "
                   f"{state.current_week()}, by conference. Each simulated "
                   f"season is rated and ranked by a model of the selection "
                   f"committee, which picks the field."),
               "url": url, "creator": AUTHOR, "dateModified": _now(),
               "temporalCoverage": str(state.year), "isAccessibleForFree": True,
               "keywords": ["college football", "College Football Playoff",
                            "playoff odds", "simulation", "FBS"],
               "variableMeasured": "Chance of making the College Football "
                                   "Playoff"}
    return _head(title, desc, url, card=card,
                 card_alt=f"Playoff odds for every team, week "
                          f"{state.current_week()}",
                 ld=[_page_ld(title, desc, url), dataset,
                     _crumbs([(SITE_NAME, SITE_URL + "/"), ("Teams", url)])])


def teams_body(state, teams, odds=()):
    """Every team, by conference, with what the simulations give it."""
    from . import post
    if post.seeded(state):
        return post.teams_body(state, teams)
    chance = dict(odds)
    by_conf: dict[str, list] = {}
    for t in teams:
        by_conf.setdefault(t.conference or "Independent", []).append(t)
    out = ""
    for conf in sorted(by_conf):
        rows = ""
        for t in sorted(by_conf[conf],
                        key=lambda t: (-chance.get(t.school, 0), t.school)):
            art = (f'<img src="{html.escape(t.logo)}" alt="" width="20" '
                   f'height="20">' if t.logo else "")
            p = chance.get(t.school)
            odds = (_bar_cell(p, digits=2) if p is not None
                    else '<td class="num">-</td>')
            rows += (f'<tr><td><a href="../team/{slug(t.school)}/">{art}'
                     f'{html.escape(t.school)}</a></td>{odds}</tr>\n')
        head = (f'<a href="../conference/{conf_slug(conf)}/">{html.escape(conf)}</a>'
                if conf in conferences(teams) else html.escape(conf))
        out += (f'<section>\n<h2>{head}</h2>\n<table><thead><tr>'
                f'<th>Team</th><th class="num">Makes the playoff</th></tr></thead>\n'
                f'<tbody>{rows}</tbody></table>\n</section>\n')
    return f"""<h1>Playoff odds for every FBS team</h1>
<p class="foot">Updated after week {played_through(state)} of the {state.year} season.</p>
<div class="confs">
{out}</div>
<p><a href="../">Back to the guide</a></p>"""


# The games that matter most
#
# Every simulated season fills the same twelve playoff places, so whatever
# one result adds to some teams' odds it takes from others: the swings across
# all teams sum to zero. Half the sum of their sizes is how much of the field
# changes hands between a game's two results. A game worth 0.40 moves four
# tenths of a playoff place from one set of teams to another.

class Stakes:
    """Each game left, with the places in play and who they go to, gathered
    from every team's guide as the build writes it. Playoff places by
    default; a conference's title game places with that measure and only its
    own teams added."""

    def __init__(self, metric: str = "make_playoff"):
        self.metric = metric
        self.games: dict = {}

    def add(self, school: str, guide: dict) -> None:
        for g in list(guide.get("games") or ()) + list(guide.get("own_games") or ()):
            s = (g.get("swings") or {}).get(self.metric) or {}
            ph, pa = s.get("p_if_home"), s.get("p_if_away")
            if ph is None or pa is None:
                continue
            row = self.games.setdefault((g["week"], g["home"], g["away"]),
                                        {"game": g, "spots": 0.0, "byes": 0.0, "teams": []})
            row["spots"] += abs(ph - pa) / 2
            # The four byes too, which is most of what a title game between
            # two teams already in decides.
            b = (g.get("swings") or {}).get("top4_seed") or {}
            bh, ba = b.get("p_if_home"), b.get("p_if_away")
            bye = (bh - ba) if bh is not None and ba is not None else 0.0
            row["byes"] += abs(bye) / 2
            row["teams"].append((school, ph - pa, bye))

    def week(self, week, expected=False, byes=False) -> list:
        """That week's games, the one moving most of the field first.
        ``None`` for every week left. Each row's ``value`` is what is shown:
        the places that change hands between the two results, or with
        ``expected`` the places the game is expected to move, which is that
        times 2p(1-p). A result all but settled moves almost nothing however
        much its upset would. With ``byes`` the first-round byes count as
        places too, and a team is listed by what it has riding on either."""
        rows = [r for (w, _, _), r in self.games.items()
                if week is None or w == week]
        for r in rows:
            r["teams"].sort(key=lambda t: -(abs(t[1]) + (abs(t[2]) if byes else 0.0)))
            p = r["game"].get("p_home_win")
            p = 0.5 if p is None else p
            places = r["spots"] + (r["byes"] if byes else 0.0)
            r["value"] = places * 2 * p * (1 - p) if expected else places
            r["with_byes"] = byes
        return sorted(rows, key=lambda r: (-r["value"], r["game"]["week"],
                                           r["game"]["home"]))


def _eastern(iso: str) -> datetime:
    """A UTC time in US Eastern. Daylight time runs from the second Sunday in
    March to the first Sunday in November; a season crosses only the second.
    Worked out here because Windows has no time zone database to ask."""
    t = datetime.fromisoformat(iso.replace("Z", "+00:00"))

    def sunday(month, nth):
        first = datetime(t.year, month, 1, tzinfo=timezone.utc)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (nth - 1))

    summer = (sunday(3, 2) + timedelta(hours=7) <= t
              < sunday(11, 1) + timedelta(hours=6))
    return t - timedelta(hours=4 if summer else 5)


def _kickoff(g) -> str:
    start = g.get("start_date")
    if not start:
        return ""
    et = _eastern(start)
    day = et.strftime("%a")
    if g.get("time_set") is False:
        return f"{day}, time TBA"
    hour = et.hour % 12 or 12
    when = f"{day} {hour}:{et.minute:02d} {'AM' if et.hour < 12 else 'PM'} ET"
    return f"{when}, {g['broadcast']}" if g.get("broadcast") else when


def _team_link(school, fbs, depth):
    """A team's name, linked to its page from a page ``depth`` folders down."""
    name = html.escape(school)
    if school not in fbs:
        return name
    return f'<a href="{"../" * depth}team/{slug(school)}/">{name}</a>'


def _kick_html(g) -> str:
    """The kickoff as Eastern time for a crawler, with the exact time on the
    element so the page can say it in the reader's own zone."""
    text = html.escape(_kickoff(g))
    if not g.get("start_date"):
        return '<span class="kick"></span>'
    tba = ' data-tba="1"' if g.get("time_set") is False else ""
    tv = f' data-tv="{html.escape(g["broadcast"])}"' if g.get("broadcast") else ""
    # The teams, so the page can put the score in its place once it starts.
    game = (f' data-game="{html.escape(g["home"])}|{html.escape(g["away"])}"'
            if g.get("home") and g.get("away") else "")
    return (f'<time class="kick" datetime="{html.escape(g["start_date"])}"{tba}{tv}{game}>'
            f'{text}</time>')


PLAYOFF_STAKE = "Playoff places that change hands between its two results"
EXPECTED_STAKE = ("Playoff places the game is expected to move: what changes "
                  "hands between its two results, weighted by how likely each is")
EXPECTED_BYES = ("Playoff places and first-round byes the game is expected to "
                 "move: what changes hands between its two results, weighted "
                 "by how likely each is")


def _stake_chip(name, d, logos, fbs, depth, metric="playoff", bye=None):
    """A team with something on a game: the gap between its odds after the
    two results, as a bar on a 0 to 100 point scale and as a number. With
    ``bye``, a team whose bye odds ride on it more than its playoff odds is
    shown by those, and says so."""
    art = (f'<img src="{html.escape(logos[name])}" alt="" width="18" height="18">'
           if logos.get(name) else "")
    if bye is not None and abs(bye) > abs(d):
        d, metric, tag = bye, "bye", '<small>bye</small>'
    else:
        tag = ""
    gap = 100 * abs(d)
    return (f'<span class="st" title="{html.escape(name)}: {gap:.1f} points of '
            f'{metric} odds ride on this game">{art}{_team_link(name, fbs, depth)}'
            f'<b>{gap:.1f}</b>{tag}'
            f'<span class="stb"><i style="width:{max(gap, 1.5):.1f}%"></i></span></span>')


def _stake_row(row, logos, fbs, best, depth, pos, detail, weeks=False,
               what=PLAYOFF_STAKE, metric="playoff"):
    g = row["game"]
    value = row.get("value", row["spots"])

    def side(name):
        art = (f'<img src="{html.escape(logos[name])}" alt="" width="22" height="22">'
               if logos.get(name) else '<span class="noart"></span>')
        return f'<span class="side">{art}{_team_link(name, fbs, depth)}</span>'

    where = "vs" if g.get("neutral") else "at"
    width = max(2, round(100 * value / best)) if best else 2
    most = ""
    if detail:
        byes = row.get("with_byes")
        chips = "".join(_stake_chip(name, d, logos, fbs, depth, metric,
                                    bye if byes else None)
                        for name, d, bye in row["teams"][:3]
                        if max(abs(d), abs(bye) if byes else 0.0) >= 0.0005)
        if chips:
            most = f'<span class="most"><span class="mk">Most at stake</span>{chips}</span>'
    # A list across several weeks says which week each game is in, and a
    # title game says which one it is; the kickoff on its own names only a
    # day.
    title = g.get("title_game")
    if title:
        # Inside the kickoff's own cell, so every layout places it as one.
        kick = (f'<span class="kick ttlk"><b>'
                f'{html.escape(_SHORT_CONF.get(title, title))} title game</b>'
                f'{_kick_html(g)}</span>')
    elif weeks:
        kick = (f'<span class="when"><span class="wk">Week {g["week"]}</span>'
                f'{_kick_html(g)}</span>')
    else:
        kick = _kick_html(g)
    return (f'<li><span class="pos">{pos}</span>'
            f'<span class="match">{side(g["away"])}<i>{where}</i>{side(g["home"])}</span>'
            f'{kick}'
            f'<span class="stake" title="{html.escape(what)}"><span class="barline">'
            f'<i style="width:{width}%"></i></span>'
            f'<b>{value:.2f}</b></span>{most}</li>')


def _stakes_list(rows, state, depth, detail, weeks=False, what=PLAYOFF_STAKE,
                 metric="playoff"):
    logos = {t.school: t.logo for t in state.teams}
    fbs = {t.school for t in state.fbs_teams}
    best = max((r.get("value", r["spots"]) for r in rows), default=1.0)
    return "\n".join(_stake_row(r, logos, fbs, best, depth, i, detail, weeks, what,
                                metric)
                     for i, r in enumerate(rows, 1))


def _stakes_head(value, when="Kickoff") -> str:
    """The column names over a ranked list of games."""
    return (f'<div class="stakehead" aria-hidden="true"><span></span><span>Game</span>'
            f'<span>{when}</span><span class="sv">{html.escape(value)}</span></div>')


def _stakes_home(state, stakes) -> str:
    """The week's five biggest games, under the race on the front page."""
    week = state.default_week() or state.current_week()
    title = is_title_week(state, week)
    rows = stakes.week(week, expected=True, byes=title)[:5] if stakes else []
    if not rows:
        return ""
    return f"""<section class="stakes-home">
<h2>The games that matter most, {week_name(state, week)}</h2>
{_stakes_head("Playoff spots and byes expected to move" if title else "Playoff spots expected to move")}
<ol class="stakes">
{_stakes_list(rows, state, 0, False, what=EXPECTED_STAKE)}
</ol>
<p class="foot"><a href="this-week/">{"What every title game decides" if is_title_week(state, week) else f"Every week {week} game, ranked"}</a></p>
</section>"""


def this_week_head(state, n_sims, card=None):
    from . import post
    if post.seeded(state):
        return post.this_week_head(state, n_sims, card)
    week = state.default_week() or state.current_week()
    if is_title_week(state, week):
        title = (f"Conference championship games {state.year}: what each "
                 f"title game means for the playoff")
        desc = (f"Every {state.year} conference title game, ranked by how much "
                f"of the College Football Playoff field it moves across "
                f"{_sims(n_sims)} simulated seasons, and which teams have the "
                f"most riding on each.")
    else:
        title = (f"Week {week} college football rooting guide: playoff "
                 f"implications of every game")
        desc = (f"Every week {week} game, ranked by how much it moves the "
                f"{state.year} College Football Playoff race across "
                f"{_sims(n_sims)} simulated seasons, and which teams have the "
                f"most at stake in each.")
    url = f"{SITE_URL}/this-week/"
    return _head(title, desc, url, card=card,
                 card_alt=f"The games that matter most, {week_name(state, week)}",
                 ld=[_page_ld(title, desc, url),
                     _crumbs([(SITE_NAME, SITE_URL + "/"),
                              (week_name(state, week).capitalize(), url)])])


def this_week_body(state, n_sims, stakes):
    from . import post
    if post.seeded(state):
        return post.this_week_body(state, n_sims)
    week = state.default_week() or state.current_week()
    title = is_title_week(state, week)
    rows = stakes.week(week, expected=True, byes=title) if stakes else []
    what = EXPECTED_BYES if title else EXPECTED_STAKE
    listed = _stakes_list(rows, state, 1, True, what=what) if rows else ""
    body = (f'{_stakes_head("Playoff spots and byes expected to move" if title else "Playoff spots expected to move")}\n'
            f'<ol class="stakes detail">\n{listed}\n</ol>' if rows
            else f"<p>No games left in week {week}.</p>")
    if is_title_week(state, week):
        return f"""<h1>What each title game means for the playoff</h1>
<p class="lead">Every conference title game, ranked by how much of the 12-team
field it is expected to move across {_sims(n_sims)} simulated seasons, with the
teams that have the most riding on it. Each team's page has its odds after
either result.</p>
{body}
<p><a href="../">Back to the guide</a></p>"""
    return f"""<h1>The games that matter most for the playoff, week {week}</h1>
<p class="lead">Every week {week} game, ranked by how much of the 12-team field
it is expected to move, across {_sims(n_sims)} simulated seasons.</p>
{body}
<p><a href="../">Back to the guide</a></p>"""


def _allow_ga(rules: str) -> str:
    """The headers with Google's origins let through, when Analytics is on."""
    if not _ga():
        return rules
    for part, hosts in GA_HOSTS.items():
        rules = re.sub(rf"({part} [^;]*)", rf"\1 {hosts}", rules, count=1)
    return rules


def privacy_head():
    desc = (f"What {SITE_NAME} keeps in your browser, how visits are counted and "
            f"who else sees a request. It has no accounts.")
    url = f"{SITE_URL}/privacy/"
    title = f"Privacy | {SITE_NAME}"
    return _head(title, desc, url,
                 ld=[_page_ld(title, desc, url),
                     _crumbs([(SITE_NAME, SITE_URL + "/"), ("Privacy", url)])])


def privacy_body() -> str:
    google = ""
    if _ga():
        google = (" The site also uses Google Analytics to measure traffic. Google "
                  "Analytics uses cookies, except for visitors in the European "
                  "Economic Area, the United Kingdom and Switzerland, for whom it "
                  "operates without them. Google describes its use of this data in "
                  "its <a href=\"https://policies.google.com/technologies/"
                  "partner-sites\" rel=\"noopener\">policy for partner sites</a>.")
    return f"""<h1>Privacy</h1>
<p class="lead">{SITE_NAME} does not have accounts and does not collect names,
email addresses or other personal information.</p>
<h2>Information stored on your device</h2>
<p>Your selected team and display preferences are stored in your browser so that
the site can restore them on your next visit. This information remains on your
device.</p>
<h2>Analytics</h2>
<p>The site is hosted on Cloudflare, which processes each request in order to
deliver the page. Page views are counted with Cloudflare Web Analytics, which
does not use cookies or identify individual visitors.{google}</p>
<h2>Third-party requests</h2>
<p>Live scores and team logos are retrieved by your browser directly from ESPN.
As with any request, ESPN receives your IP address and browser details when
they are loaded.</p>
<h2>Changes</h2>
<p>This page will be updated if these practices change.</p>
<h2>Contact</h2>
<p>Questions about this policy or the site can be sent to
<a href="mailto:{CONTACT}">{CONTACT}</a>.</p>
<p><a href="../">Back to the guide</a></p>"""


def how_head(state, n_sims, card=None):
    desc = (f"How the playoff odds are made: the rest of the season played "
            f"{_sims(n_sims)} times, every season rated and ranked the way the "
            f"selection committee works, and every game's effect tested.")
    url = f"{SITE_URL}/how-it-works/"
    title = f"Methodology: how the playoff odds are calculated | {SITE_NAME}"
    return _head(title, desc, url, card=card,
                 card_alt=f"{SITE_NAME}: College Football Playoff odds",
                 ld=[_page_ld(title, desc, url),
                     _crumbs([(SITE_NAME, SITE_URL + "/"),
                              ("Methodology", url)])])


def _post_method(state) -> str:
    """What changes once the committee has seeded the field."""
    from . import post
    if not post.seeded(state):
        return ""
    return """<h2>After selection Sunday</h2>
<p>Once the committee has seeded the field, every simulated season plays the
real bracket: the twelve teams in their seeds, the first round at the higher
seed and the rest at neutral sites. A playoff game already played keeps its
result, so the odds move as soon as a game ends. A team's chance of each
round is the share of brackets in which it gets there, and who it meets in
each round is counted the same way.</p>
<p>Bowl games are not simulated, since none of them changes the playoff.
Each gets the chance a single game has from the two teams' ratings and
where it is played, the same calculation behind every game's win chance on
this site, and the margin that goes with it.</p>
"""


def how_body(state, n_sims):
    from ..config import CCG_LOSS_SHARE, ModelParams
    p = ModelParams()
    quarter = {0.25: "a quarter", 0.5: "half"}.get(CCG_LOSS_SHARE,
                                                  f"{CCG_LOSS_SHARE:.0%}")
    return f"""<h1>Methodology</h1>
<p class="lead">Every number on this site comes from playing the rest of the
{state.year} season {_sims(n_sims)} times. Each time, every remaining game is
played, the teams are ranked the way the selection committee ranks them, and
the 12-team bracket is played to a champion. A team's playoff odds are the
share of those seasons in which it made the field.</p>

<dl class="facts">
<div><dt>Simulated seasons</dt><dd>{_sims(n_sims)}</dd></div>
<div><dt>Scoring spread</dt><dd>{p.sigma:.1f} points</dd></div>
<div><dt>Home-field edge</dt><dd>{p.hfa:.2f} points</dd></div>
<div><dt>Playoff field</dt><dd>12 teams</dd></div>
</dl>
{_post_method(state)}
<h2>One simulated season</h2>
<ol class="steps">
<li><h3>The games</h3>
<p>Each game gets a score. The expected margin is the gap between the two
teams' ratings in ESPN's Football Power Index, plus {p.hfa:.2f} points for
the home team, a figure taken from closing betting lines. The simulated
margin lands around that the way real ones do, with a spread of
{p.sigma:.1f} points.</p>
<p>A team's strength is set once for the whole simulated season. A team that
plays above its rating in October tends to do it in November too, and the
simulation keeps that.</p>
<p>FPI is published once a day. When a game ends before the next update,
both teams' ratings move by the amount FPI itself would move them, so a
Saturday result counts on Saturday.</p></li>
<li><h3>The rating</h3>
<p>When the regular season is over, the simulated season is rated from
scratch with Kenneth Massey's method: a fit of every score, then an
adjustment for wins and losses against the schedule each team played. Margin
of victory counts, with diminishing returns past a comfortable win.</p></li>
<li><h3>The committee</h3>
<p>The committee does not sort teams by one rating, and neither does the model.
Starting from the rating, wins over good teams earn credit, losses to weak
teams cost, a team stays above a close rival it beat, and conference
champions move up. A conference title game loss counts for {quarter} of a
regular-season loss. Once the committee has published a ranking, where it
places a team against the model is carried into every simulated season, less
of it the more rankings are still to come. Each simulated season also draws
its own version of the committee's judgment.</p></li>
<li><h3>The field</h3>
<p>Standings are settled with each conference's published tiebreakers and
the title games are played. The field follows the {state.year} rules: the
four power conference champions, the highest-ranked Group of Six team, Notre
Dame if it is in the top 12, and at-large teams for the rest. Seeds 1 to 4
get byes.</p></li>
<li><h3>The bracket</h3>
<p>Seeds 5 to 8 host the first round, and every later game is at a neutral
site. A national champion here has won the bracket: three games for a team
with a bye, four for everyone else.</p></li>
</ol>
<p>The <a href="../{SIM_PATH}">season simulator</a> plays out seasons like
these one at a time, stage by stage.</p>

<h2>What a game is worth</h2>
<p>Every remaining game is played in every simulated season, so one game's
effect can be read straight from the results. Split the seasons by who won
that game and compare a team's odds in the two halves. Everything else that
happened is shared between the halves, so the difference belongs to that
game alone.</p>
<p>A team's guide weighs several hundred games at once. Each difference is
tested, and the whole set is corrected together for false discoveries. A
game is marked significant when its effect survives that correction.</p>

<h2>Data</h2>
<p>Schedules, scores and live games come from ESPN, and team ratings from
ESPN's Football Power Index. Rankings come from the AP poll and the College
Football Playoff committee.</p>

<p>The code is on <a href="https://github.com/goodsellkai/cfb-rooting">GitHub</a>.</p>
<p><a href="../">Back to the guide</a></p>"""


# The season simulator
#
# Sim a season at an address of its own, so a search can find it. Every page
# has it as a tab, which on the app's own pages switches in place.

SIM_PATH = "season-simulator/"


def simulator_questions(state, n_sims):
    return [
        ("How does the college football season simulator work?",
         f"It plays out one simulated {state.year} season. Every game left "
         "gets a score, the standings are settled with each conference's "
         "tiebreakers, the title games are played, the committee ranks the "
         "teams, and selection day fills the 12-team bracket, which is played "
         "to a national champion."),
        ("Where do the simulated seasons come from?",
         f"From the model behind the playoff odds on this site, which plays "
         f"the rest of the season {_sims(n_sims)} times. Each season in the "
         "simulator is a draw from it, rated and ranked the same way, so a "
         "likely result comes up often and an upset now and then."),
        ("Can I simulate the College Football Playoff?",
         "Yes. Step past selection day to see the field and its seeds, then "
         "play the first round, the quarterfinals, the semifinals and the "
         "national championship game."),
        ("Can I replay the season from week 1?",
         "Yes. Tick From week 1 and every game is simulated from the start, "
         "ignoring the real results. Leave it off and the games already "
         "played keep their real scores."),
        ("Can I follow my team?",
         "Pick your team at the top. The simulator shows its results and "
         "record in each season, and where it finishes."),
    ]


def simulator_head(state, n_sims, card=None):
    url = f"{SITE_URL}/{SIM_PATH}"
    title = (f"College football season simulator {state.year}: sim the season "
             f"and the playoff")
    desc = (f"Play out the rest of the {state.year} college football season: "
            f"every game's score, the conference title games, the committee's "
            f"top 25, selection day and the 12-team playoff bracket. Free, in "
            f"the browser, from the model behind the playoff odds.")
    app = {"@context": "https://schema.org", "@type": "WebApplication",
           "name": "College football season simulator", "url": url,
           "description": desc, "applicationCategory": "SportsApplication",
           "operatingSystem": "Any", "browserRequirements": "Requires JavaScript",
           "isAccessibleForFree": True, "author": AUTHOR,
           "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}}
    return _head(title, desc, url, card=card,
                 card_alt="College football season simulator",
                 ld=[_page_ld(title, desc, url), app,
                     _crumbs([(SITE_NAME, SITE_URL + "/"),
                              ("Season simulator", url)]),
                     _faq_ld(simulator_questions(state, n_sims))])


def simulator_top(state) -> str:
    """The page's name, over the player."""
    return (f'<div class="s-intro">\n<h1>College football season simulator</h1>\n'
            f'<p>One simulated {state.year} season, played week by week through '
            f'the title games, selection day and the playoff. Press Play, step '
            f'through it, or start a new one.</p>\n</div>')


def simulator_writeup(state, n_sims) -> str:
    """What the page says under the player, which is what a crawler reads."""
    return f"""<h2>What each season shows</h2>
<ul>
<li>Every game's score, week by week, with the upsets marked.</li>
<li>The conference standings, settled with each conference's tiebreakers.</li>
<li>Championship week and its title games.</li>
<li>The committee's top 25 as the season goes.</li>
<li>Selection Sunday: the 12-team field and its seeds.</li>
<li>The bracket, through the national championship game.</li>
</ul>
{_faq_html(simulator_questions(state, n_sims))}
<p><a href="../teams/">All teams</a> &middot;
<a href="../cfp-rankings/">CFP rankings</a> &middot;
<a href="../how-it-works/">Methodology</a></p>"""


def simulator_shell(page: str, state, n_sims: int) -> str:
    """The app's page opened on Sim a season, with the simulator's own words
    in it. Run on the template before ``export.render``, which writes the two
    slots empty on every other page."""
    return (page
            .replace("<body>", '<body class="seasontab">')
            .replace('<div id="guideview">', '<div id="guideview" hidden>')
            .replace('<div id="seasonview" hidden>', '<div id="seasonview">')
            .replace('class="tab active" role="tab" aria-selected="true">',
                     'class="tab" role="tab" aria-selected="false">')
            .replace(f'class="tab" role="tab" aria-selected="false" href="/{SIM_PATH}">',
                     f'class="tab active" role="tab" aria-selected="true" '
                     f'href="/{SIM_PATH}">')
            .replace("<!--SEASONHEAD-->", simulator_top(state))
            .replace("<!--SEASONWRITEUP-->", simulator_writeup(state, n_sims))
            .replace('<script src="/static/app.js',
                     '<script>window.CFBROOT_TAB = "season";</script>'
                     '<script src="/static/app.js'))


def not_found_head() -> str:
    return _head(f"Page not found | {SITE_NAME}",
                 "That address is not part of this site.", SITE_URL + "/",
                 ld=[], index=False)


def not_found(base: str = "/") -> str:
    """The page for any address the site does not have. Its links are from
    the site's root, since it is served at whatever depth was asked for. A
    mistyped team address gets the nearest team offered by the script."""
    return f"""<h1>Page not found</h1>
<p class="lead">This page does not exist or has moved.</p>
<p id="didyoumean" class="didyoumean" hidden></p>
<ul class="lost">
<li><a href="{base}">Pick your team</a> and see which games to root for</li>
<li><a href="{base}this-week/">The games that matter most this week</a></li>
<li><a href="{base}teams/">Playoff odds for every team</a></li>
<li><a href="{base}cfp-rankings/">CFP rankings</a></li>
<li><a href="{base}how-it-works/">Methodology</a></li>
</ul>"""


def sitemap(urls, cards=None) -> str:
    """The pages at ``urls``, each with the share card that goes with it where
    there is one. ``cards`` maps an address to its card.

    The numbers on a page change with every build, so the build's day is true
    for all of them but the methodology, whose text only moves when the model
    does. It goes without a date rather than with a false one, which search
    engines take as a reason to stop trusting the rest.
    """
    cards = cards or {}
    day = datetime.now(timezone.utc).date().isoformat()
    undated = {SITE_URL + "/how-it-works/", SITE_URL + "/privacy/"}

    def entry(u):
        art = (f"<image:image><image:loc>{html.escape(cards[u])}</image:loc>"
               f"</image:image>" if cards.get(u) else "")
        when = "" if u in undated else f"<lastmod>{day}</lastmod>"
        return f"  <url><loc>{u}</loc>{when}{art}</url>"

    body = "\n".join(entry(u) for u in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n'
            f"{body}\n</urlset>\n")


def headers() -> str:
    """How long each kind of file may be held, for hosts that read _headers.

    The security headers are the ones a site with no accounts and no cookies
    can usefully set: where images, styles and scripts may come from, who may
    frame it, and https from here on. Scripts are the page's own, except for
    the few lines the build writes into the head, which is what the inline
    allowance covers.

    Cloudflare injects its analytics beacon into the served HTML, so the two
    cloudflareinsights origins have to be allowed or the page blocks it and
    every visit goes uncounted.
    """
    # One rule per path, since a host that matches several applies them all.
    return _allow_ga("""/*
  Content-Security-Policy: default-src \'self\'; img-src \'self\' data: https://a.espncdn.com https://*.espncdn.com; style-src \'self\' \'unsafe-inline\'; script-src \'self\' \'unsafe-inline\' https://static.cloudflareinsights.com; connect-src \'self\' https://site.api.espn.com https://cloudflareinsights.com https://cbb.cfbroot.com; frame-ancestors \'none\'; base-uri \'self\'; form-action \'none\'
  Strict-Transport-Security: max-age=31536000
  X-Frame-Options: DENY
/data/*
  Cache-Control: public, max-age=600
/static/header/*
  Cache-Control: public, max-age=604800
/card/*
  Cache-Control: public, max-age=604800, immutable
/static/*
  Cache-Control: public, max-age=86400
/
  Cache-Control: public, max-age=300
/team/*
  Cache-Control: public, max-age=300
/conference/*
  Cache-Control: public, max-age=300
""")


def robots() -> str:
    # The data files are for the page, not for crawlers: they are hundreds of
    # megabytes and hold nothing a search result would show. The assistants
    # are named rather than left to the wildcard so there is no doubt they
    # may read and quote the pages.
    bots = ("Googlebot", "Google-Extended", "Bingbot", "OAI-SearchBot",
            "GPTBot", "ChatGPT-User", "ClaudeBot", "Claude-User",
            "PerplexityBot", "Perplexity-User", "Applebot", "Applebot-Extended")
    named = "".join(f"User-agent: {bot}\nAllow: /\nDisallow: /data/\n\n"
                    for bot in bots)
    return ("User-agent: *\n"
            "Allow: /\n"
            "Disallow: /data/\n\n"
            + named
            + f"Sitemap: {SITE_URL}/sitemap.xml\n")


def llms_txt(state, teams, n_sims) -> str:
    """A plain text map of the site, for assistants that look for one."""
    from . import post
    if post.seeded(state):
        return post.llms_txt(state, teams, n_sims)
    week = state.current_week()
    lines = [
        f"# {SITE_NAME}",
        "",
        f"> Playoff odds and a weekly rooting guide for all {len(teams)} FBS "
        f"college football teams, from {_sims(n_sims)} simulations of the rest "
        f"of the {state.year} season. Updated through week {week - 1}.",
        "",
        "Each team page carries that team's odds of making the College "
        "Football Playoff, winning its conference and winning the national "
        "title, its remaining schedule with a win probability for every game, "
        "and the games elsewhere in the country whose result moves its odds "
        "most.",
        "",
        "## Pages",
        "",
        f"- [Home]({SITE_URL}/): the playoff race this week",
        f"- [This week]({SITE_URL}/this-week/): the week's games ranked by "
        f"their effect on the playoff race",
        f"- [CFP rankings]({SITE_URL}/cfp-rankings/): the committee's top "
        f"25, or its next one as the model expects it once games have been "
        f"played since, and the field if the season ended today",
        f"- [Season simulator]({SITE_URL}/{SIM_PATH}): plays out one "
        f"simulated season week by week: every score, the standings, the "
        f"title games, the committee's top 25, selection day and the bracket",
        f"- [Methodology]({SITE_URL}/how-it-works/): the simulation, the "
        f"rating, the committee model and the bracket",
        f"- [Every team]({SITE_URL}/teams/): links to all {len(teams)} team "
        f"pages",
        "",
        "## Conferences",
        "",
    ]
    for c in conferences(teams):
        lines.append(f"- [{c} title race]({SITE_URL}/conference/{conf_slug(c)}/): "
                     f"clinching scenarios, title game and championship odds, "
                     f"likeliest matchups, tiebreakers")
    lines += ["", "## Teams", ""]
    for t in sorted(teams, key=lambda t: t.school):
        lines.append(f"- [{t.school} playoff odds]"
                     f"({SITE_URL}/team/{slug(t.school)}/): "
                     f"{t.conference or 'Independent'}")
    return "\n".join(lines) + "\n"


# Conference pages
#
# One page per conference: who wins it and who reaches the title game, the
# pairings that game is likeliest to have, the games left that move the race
# most and the order ties are broken in.

def conferences(teams) -> list[str]:
    """Conferences with a page, which is every one with a title to win."""
    seen = sorted({t.conference for t in teams if has_conference(t)})
    return [c for c in seen if sum(t.conference == c for t in teams) >= 2]


# The tiebreak steps: a short name, and what each one looks at in plain words.
_STEP_TITLE = {
    1: "Head-to-head",
    2: "Common opponents",
    3: "Best common opponent",
    4: "Opponents' record",
    5: "Total wins",
    6: "Division record",
}
_STEP_TEXT = {
    2: "Record against the conference opponents all the tied teams played.",
    3: ("Record against the highest-placed common opponent, then the next, down "
        "the standings until one team is ahead. Opponents level in the standings "
        "count as one."),
    4: "Combined conference winning percentage of each team's conference opponents.",
    5: "Wins in the regular season, with no more than one against an FCS team.",
    6: "Record against the other teams in the division.",
}
_STEP_TITLE_DIVISIONS = {2: "Other division", 3: "Next in the division"}
_STEP_TEXT_DIVISIONS = {
    2: "Record against the opponents from the other division that all the tied teams played.",
    3: ("Record against the highest-placed team left in the division, then the "
        "next, down the standings until one team is ahead."),
}
# The last step, which only the end of the season can settle: what it is called
# and what it looks at.
_RATING_STEP = {
    "SEC": ("Capped scoring margin",
            "Scoring margin in conference games, with points capped and measured "
            "against each opponent's average. A random draw follows if still level."),
    "Big Ten": ("SportSource rating",
                "SportSource Analytics' team rating score after the regular season. "
                "A random draw follows if still level."),
    "Big 12": ("SportSource rating",
               "SportSource Analytics' team rating score after the regular season. "
               "A coin toss follows if still level."),
    "ACC": ("SportSource ranking",
            "SportSource Analytics' team success ranking after the regular season."),
    "Mid-American": ("SportSource rating",
                     "SportSource Analytics' team rating score after the regular season. "
                     "A draw by the commissioner follows if still level."),
    "American Athletic": ("Rankings",
                          "The CFP ranking of a team that does not lose its last conference "
                          "game, then a composite of SP+, SportSource, ESPN SOR and KPI."),
    "Mountain West": ("Computer rankings",
                      "A composite of SP+, SportSource, ESPN SOR and KPI."),
    "Sun Belt": ("Rankings",
                 "The CFP ranking of a team that wins its last game, then a composite of "
                 "SportSource, KPI, SP+ and ESPN SOR."),
}
_RATING_DEFAULT = ("Rankings", "The CFP ranking or a composite of computer rankings.")


def _step_title(conf, code, divisions=False) -> str:
    if code == 7:
        return _RATING_STEP.get(conf, _RATING_DEFAULT)[0]
    return (divisions and _STEP_TITLE_DIVISIONS.get(code)) or _STEP_TITLE[code]


def _steps_html(conf, steps, divisions, two_only=False) -> str:
    items = ""
    for code in steps:
        if code == 7:
            title, text = _RATING_STEP.get(conf, _RATING_DEFAULT)
        elif code == 1:
            title = _STEP_TITLE[1]
            text = ("The game between them." if two_only else
                    "Record in games among the tied teams. If they have not all played "
                    "each other, a team that beat all the others goes through and a "
                    "team that lost to all of them drops out.")
        else:
            title = _step_title(conf, code, divisions)
            text = (divisions and _STEP_TEXT_DIVISIONS.get(code)) or _STEP_TEXT[code]
        items += f"<li><b>{html.escape(title)}</b><span>{html.escape(text)}</span></li>"
    return f'<ol class="tiebreak">{items}</ol>'


def _tiebreak_lead(conf, year) -> str:
    from ..data.conference_rules import HOSTED, title_rules
    rules = title_rules(conf, year)
    if rules.divisions:
        who = (f"The {' and '.join(rules.divisions)} division winners meet in the "
               f"title game, each decided by conference winning percentage.")
    else:
        who = ("The two teams with the best conference winning percentage meet in "
               "the title game.")
    where = (" It is played at the higher seed's stadium." if rules.flags & HOSTED
             else " It is played at a neutral site.")
    return who + where


def _tie_rules(conf, year) -> list[str]:
    """How the steps are run, which is the part a list of them leaves out."""
    from ..data.conference_rules import ELIMINATE, RESTART, UNEQUAL, title_rules
    rules = title_rules(conf, year)
    out = []
    if rules.flags & UNEQUAL:
        out.append("Teams play eight or nine conference games. A team a game short "
                   "of another is level with it on the same wins or the same losses.")
    if not rules.divisions:
        out.append("Two teams level at the top both go, and no step is needed.")
    out.append("A tie for a spot runs through the steps until one team is left. It "
               "takes the spot, and the rest start again for the next one.")
    if rules.flags & ELIMINATE:
        out.append("A step that leaves two or more teams level at the top puts every "
                   "team below them out for both spots, so it does not come back for "
                   "the second one.")
    if rules.flags & RESTART:
        out.append("Whenever a step cuts a tie down, the teams left start again at "
                   "step 1.")
    else:
        out.append("When a step cuts a tie to two teams, they start again at step 1. "
                   "Three or more left go on to the next step.")
    return out


def _today_html(conf, race, by_idx, fbs) -> str:
    """The rules at work: how the title game would be set if the season ended
    today, with every step of any tie."""
    if race is None or race.fixed:
        return ""

    def name(t):
        return _team_link(by_idx[t].school, fbs, 2)

    def art(t):
        logo = by_idx[t].logo
        return (f'<img src="{html.escape(logo)}" alt="" width="22" height="22">'
                if logo else '<span class="noart"></span>')

    def step_html(step):
        title = html.escape(_step_title(conf, step["code"], race.spots == 1))
        keep = step["keep"]
        vals = ""
        # A row of 0-0 only says they have no such games between them.
        if step.get("shown") and set(step["shown"].values()) != {"0-0"}:
            vals = "".join(
                f'<span class="tt-val{" on" if t in keep else ""}">'
                f'{html.escape(by_idx[t].school)} <b>{html.escape(v)}</b></span>'
                for t, v in step["shown"].items())
        note = step.get("note")
        if step["code"] == 7:
            said = "Level on every step so far, so this one decides it."
        elif note == "beat":
            said = f"{name(keep[0])} beat all the others and goes through."
        elif note == "lost":
            said = f"{name(step['dropped'])} lost to all the others and drops out."
        elif note == "unmet":
            said = ("They have not played each other." if len(step["teams"]) == 2 else
                    "They have not all played each other, and no team beat all the others.")
        elif len(keep) == len(step["teams"]):
            said = "Still level."
        elif len(keep) == 1:
            said = f"{name(keep[0])} takes the spot."
        else:
            said = f"{_and(name(t) for t in keep)} go on."
        if isinstance(note, list) and note:
            said = f"Against {_and(name(t) for t in note)}. {said}"
        return (f'<li><b class="tt-step">{title}</b>'
                + (f'<span class="tt-vals">{vals}</span>' if vals else "")
                + f'<span class="tt-said">{said}</span></li>')

    out = ""
    for part in race.today():
        head = f"{html.escape(part['division'])}: " if part["division"] else ""
        seats = part["in"]
        if seats:
            line = " and ".join(f'<span class="tt-team">{art(t)}{name(t)}</span>' for t in seats)
            spot = ('<span>and a spot still to settle</span>' if part["open"] else "")
            out += f'<p class="tt-seats">{head}{line}{spot}</p>\n'
        elif head:
            out += f'<p class="tt-seats">{head}still to settle</p>\n'
        for tie in part["ties"]:
            if tie["all_in"] or len(tie["teams"]) > 6:
                continue
            records = {_rec(race.conf_record(t)) for t in tie["teams"]}
            at = f" at {records.pop()}" if len(records) == 1 else ""
            place = ("the division" if race.spots == 1 else
                     {1: "the first spot", 2: "the second spot"}[tie["place"]])
            steps = "".join(step_html(st) for st in tie["steps"])
            out += (f'<div class="tt"><p class="tt-head">Tied{at} for {place}: '
                    f'{_and(name(t) for t in tie["teams"])}</p><ol>{steps}</ol></div>\n')
    if not out:
        return ""
    return f'<div class="tb-now"><h3>If the season ended today</h3>\n{out}</div>'


def _tiebreak_html(conf, year, race=None, by_idx=None, fbs=None) -> str:
    from ..data.conference_rules import title_rules
    rules = title_rules(conf, year)
    divisions = bool(rules.divisions)
    if tuple(rules.two) == tuple(rules.multi):
        steps = _steps_html(conf, rules.two, divisions)
    else:
        steps = ('<div class="tb-two"><div><h3>Two teams tied</h3>'
                 + _steps_html(conf, rules.two, divisions, two_only=True)
                 + "</div><div><h3>Three or more tied</h3>"
                 + _steps_html(conf, rules.multi, divisions) + "</div></div>")
    runs = "".join(f"<li>{html.escape(r)}</li>" for r in _tie_rules(conf, year))
    last = html.escape(_RATING_STEP.get(conf, _RATING_DEFAULT)[0])
    today = _today_html(conf, race, by_idx, fbs) if race is not None else ""
    return (f"<p>{html.escape(_tiebreak_lead(conf, year))}</p>\n{steps}\n"
            f'<ul class="tb-runs">{runs}</ul>\n'
            f'<p class="foot">{last} cannot be known until the regular season ends, so '
            f"a team is only called in on this page when it does not depend on it.</p>\n"
            f"{today}")


def conference_rows(state, conf, league):
    """The conference's teams, with their records and odds, title favourite
    first."""
    rows = []
    for r in league or ():
        if r["conference"] != conf:
            continue
        w, l, cw, cl, _ = record(state, r["idx"])
        rows.append({"idx": r["idx"], "team": r["team"], "p": r["p"],
                     "record": f"{w}-{l}", "conf_record": f"{cw}-{cl}",
                     "conf_pct": cw / max(cw + cl, 1)})
    rows.sort(key=lambda r: (-r["p"]["win_conference"],
                             -r["p"]["make_conf_title_game"], r["team"]))
    return rows


def conference_questions(state, conf, rows, pairs):
    names = {t.idx: t.school for t in state.teams}
    year = state.year
    out = []
    if rows:
        lead = rows[0]
        rest = " and ".join(f"{r['team']} ({_pct(r['p']['win_conference'])})"
                            for r in rows[1:3])
        out.append((f"Who is favored to win the {conf} in {year}?",
                     f"{lead['team']} wins the {conf} in "
                     f"{_pct(lead['p']['win_conference'])} of simulated seasons"
                     + (f", ahead of {rest}." if rest else ".")))
    if pairs:
        a, b = names.get(pairs[0]["a"], "?"), names.get(pairs[0]["b"], "?")
        reach = {r["idx"]: r["p"]["make_conf_title_game"] for r in rows}
        out.append((f"Who will play in the {conf} championship game?",
                    f"The likeliest pairing is {a} against {b}, in "
                    f"{_pct(pairs[0]['p'])} of seasons. {a} reaches the game in "
                    f"{_pct(reach.get(pairs[0]['a']))} and {b} in "
                    f"{_pct(reach.get(pairs[0]['b']))}."))
    out += _race_questions(state, conf)
    if rows:
        expect = sum(r["p"]["make_playoff"] for r in rows)
        best = sorted(rows, key=lambda r: -r["p"]["make_playoff"])[:3]
        out.append((f"How many {conf} teams will make the College Football Playoff?",
                    f"{expect:.1f} on average across the simulated seasons. "
                    + ", ".join(f"{r['team']} makes it in {_pct(r['p']['make_playoff'])}"
                                for r in best) + "."))
    return out


def _race_questions(state, conf):
    """Who is in, who can get in this week and how ties break, in plain text
    since a page's questions are also its structured data."""
    from . import clinch
    from ..data.conference_rules import title_rules
    out = []
    race = clinch.conference_race(state, conf)
    names = {t.idx: t.school for t in state.teams}
    week = state.default_week() or state.current_week()
    if race is not None:
        ordered = sorted(race.teams, key=lambda t: names[t])
        locked = [names[t] for t in ordered if race.status(t) == "clinched"]
        if locked:
            out.append((f"Who has clinched a spot in the {conf} championship game?",
                        f"{_and(locked)} {'has' if len(locked) == 1 else 'have'} clinched."))
        ways = []
        for t in ordered:
            path = race.path(t, week)
            if path and path["week"]:
                ways.append(f"{names[t]} clinches this week "
                            + _week_text(path["week"], t, html.escape, names) + ".")
        if ways:
            out.append((f"Who can clinch a spot in the {conf} championship game in "
                        f"week {week}?", " ".join(ways)))
        going = [names[t] for t in ordered
                 if (race.path(t, week) or {}).get("out_week")]
        if going:
            out.append((f"Who can be eliminated from the {conf} title race in week {week}?",
                        f"{_and(going)} can be out of the race with this week's results."))
    rules = title_rules(conf, state.year)
    titles = [_step_title(conf, c, bool(rules.divisions)) for c in rules.multi]
    order = ", then ".join(t if t.startswith(("SportSource", "Head")) else t.lower()
                           for t in titles)
    out.append((f"How does the {conf} break ties for its championship game?",
                f"{_tiebreak_lead(conf, state.year)} Ties are broken by {order[0].lower()}"
                f"{order[1:]}."))
    return out


def _and(items) -> str:
    items = list(items)
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def conference_head(state, conf, rows, n_sims, pairs=None, card=None):
    from . import post
    if post.seeded(state):
        return post.conference_head(state, conf, rows, card)
    url = f"{SITE_URL}/conference/{conf_slug(conf)}/"
    title = (f"{conf} championship game scenarios {state.year}: tiebreakers, "
             f"clinching, odds")
    lead = (f"{rows[0]['team']} wins it in {_pct(rows[0]['p']['win_conference'])}. "
            if rows else "")
    desc = (f"{lead}What every {conf} team needs to reach the championship game, "
            f"who can clinch or be eliminated this week, the {conf} tiebreakers and "
            f"the likeliest matchups, from {_sims(n_sims)} simulated seasons.")
    page = _page_ld(title, desc, url)
    page["about"] = {"@type": "SportsOrganization", "name": conf,
                     "sport": "American football"}
    return _head(title, desc, url, card=card, card_alt=f"The {conf} title race",
                 ld=[page,
                     _crumbs([(SITE_NAME, SITE_URL + "/"),
                              ("Teams", SITE_URL + "/teams/"), (conf, url)]),
                     _faq_ld(conference_questions(state, conf, rows, pairs or []))])


def _pair_html(pair, logos, colors, names, fbs, abbrs=None):
    a, b = pair["a"], pair["b"]
    wa = pair["a_wins"]
    abbrs = abbrs or {}

    def side(idx, right):
        art = (f'<img src="{html.escape(logos[idx])}" alt="" width="22" height="22">'
               if logos.get(idx) else '<span class="noart"></span>')
        # A phone has room for the short name only.
        short = html.escape(abbrs.get(idx) or names[idx])
        nm = (f'<a href="../../team/{slug(names[idx])}/"><span class="nm-full">'
              f'{html.escape(names[idx])}</span><span class="nm-abbr">{short}</span></a>'
              if names[idx] in fbs else html.escape(names[idx]))
        return (f'<span class="pr-side{" r" if right else ""}">'
                + (f"{nm}{art}" if right else f"{art}{nm}") + "</span>")

    ca = colors.get(a) or "var(--ink-2)"
    cb = colors.get(b) or "var(--rule)"
    return (f'<li><span class="often"><b>{_pct(pair["p"])}</b> of seasons</span>'
            f'{side(a, False)}<b class="pr-p">{_pct(wa, 0)}</b>'
            f'<span class="split" title="{html.escape(names[a])} wins '
            f'{_pct(wa, 0)} of these games">'
            f'<i style="width:{100 * wa:.1f}%;background:{html.escape(ca)}"></i>'
            f'<i style="background:{html.escape(cb)}"></i></span>'
            f'<b class="pr-p">{_pct(1 - wa, 0)}</b>{side(b, True)}</li>')


def _bar_cell(p, strong=False, digits=1, zero=False) -> str:
    """A chance as a short bar on a 0 to 100 scale, then the number."""
    v = _pct(p, digits, zero)
    inner = f"<b>{v}</b>" if strong else v
    return (f'<td class="num bc{" strong" if strong else ""}"><span class="bcb" aria-hidden="true">'
            f'<i style="width:{100 * float(p or 0):.1f}%"></i></span>'
            f'<span class="bcv">{inner}</span></td>')


def _title_share(rows, conf, by_idx, fbs) -> str:
    """Every simulated season's champion as one bar: a slice per team in its
    own colour, as wide as its chance, the long tail folded into one."""
    shown = [r for r in rows if r["p"]["win_conference"] >= 0.02][:6]
    rest = max(0.0, 1.0 - sum(r["p"]["win_conference"] for r in shown))
    segs, key = "", ""
    for r in shown:
        t = by_idx[r["idx"]]
        p = r["p"]["win_conference"]
        color = html.escape(t.color or "var(--ink-2)")
        art = (f'<img src="{html.escape(t.logo)}" alt="" width="20" height="20">'
               if t.logo and p >= 0.07 else "")
        segs += (f'<span class="ts-seg" style="flex-grow:{p:.4f};--c:{color}" '
                 f'title="{html.escape(t.school)} {_pct(p)}">{art}</span>')
        key += (f'<li><i style="--c:{color}"></i>{_team_link(t.school, fbs, 2)}'
                f'<b>{_pct(p)}</b></li>')
    if rest >= 0.001:
        segs += (f'<span class="ts-seg rest" style="flex-grow:{rest:.4f}" '
                 f'title="Everyone else {_pct(rest)}"></span>')
        key += f'<li><i class="rest"></i>Everyone else<b>{_pct(rest)}</b></li>'
    said = ", ".join(f"{by_idx[r['idx']].school} {_pct(r['p']['win_conference'])}"
                     for r in shown)
    return (f'<figure class="titleshare"><figcaption>Who wins the '
            f'{html.escape(conf)}</figcaption><div class="ts-bar" role="img" '
            f'aria-label="Who wins the {html.escape(conf)}: {html.escape(said)}">'
            f'{segs}</div><ol class="ts-key">{key}</ol></figure>')


# What a team needs. The same words serve the conference page, the team page
# and the questions, with ``name`` deciding how a team is written.

def _rec(record) -> str:
    return f"{record[0]}-{record[1]}"


MAX_WEEK_WAYS = 4       # ways a week can do it that are spelled out
MAX_WEEK_EITHER = 8     # or single results, any one of which finishes it
_COUNT = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six"}


def _factor(ways, t) -> tuple:
    """A week's ways as the results every one of them needs, the team's own
    game first, then the options past those. Said once, "a win over Duke"
    does not have to open every way.

    Each option is ``(results, any_of, k)``. Plain, it is the results it
    needs. Where several ways differ in one result only, ``any_of`` holds the
    results any one of which will do with them. Where several are every two
    (or three) of a few results, ``k`` says how many and ``any_of`` which."""
    if not ways:
        return [], []
    common = [r for r in ways[0] if all(r in w for w in ways[1:])]
    common.sort(key=lambda r: t not in r)
    rest = [sorted((r for r in w if r not in common), key=lambda r: t not in r)
            for w in ways]
    if not all(rest):
        return common, []
    return common, _gather(rest, t)


def _k_of(options):
    """The biggest set of these options that is every k of some results, for k
    of two or more and at least one more result than k: ``(k, results,
    places)`` with the options' places in the list, or None. A result and its
    opposite are never two of a kind."""
    best = None
    for k in sorted({len(o) for o in options if len(o) >= 2}):
        sized = {frozenset(o): x for x, o in enumerate(options) if len(o) == k}
        seen = Counter(r for o in sized for r in o)
        for p in range(k + 1, len(seen) + 1):
            need = comb(p, k)
            if need > len(sized):
                break
            each = comb(p - 1, k - 1)
            pool = sorted(r for r, n in seen.items() if n >= each)
            for picked in combinations(pool, p):
                if len({frozenset(r) for r in picked}) != p:
                    continue
                subsets = [frozenset(c) for c in combinations(picked, k)]
                if all(c in sized for c in subsets):
                    if best is None or need > len(best[2]):
                        best = (k, list(picked), sorted(sized[c] for c in subsets))
    return best


def _gather(options, t) -> list:
    """Ways said together where they can be: every two of a few results as
    "any two of", then ways the same but for one result as what they share
    and the results any one of which will do. Each keeps the place of its
    first way."""
    left = [list(o) for o in options]
    out = []
    grouped = _k_of(left)
    if grouped:
        k, pool, places = grouped
        out.append((places[0], [], pool, k))
        left = [None if x in places else o for x, o in enumerate(left)]
    while True:
        alike: dict = {}
        for x, o in enumerate(left):
            if o is None or len(o) < 2:
                continue
            for r in o:
                alike.setdefault(frozenset(o) - {r}, []).append((x, r))
        groups = [(k, v) for k, v in alike.items() if len(v) >= 2]
        if not groups:
            break
        shared, members = max(groups, key=lambda kv: (len(kv[1]), len(kv[0]), -kv[1][0][0]))
        out.append((min(x for x, _ in members), sorted(shared, key=lambda r: t not in r),
                    [r for _, r in members], None))
        gone = {x for x, _ in members}
        left = [None if x in gone else o for x, o in enumerate(left)]
    out += [(x, o, None, None) for x, o in enumerate(left) if o is not None]
    return [o[1:] for o in sorted(out, key=lambda o: o[0])]


def _plain(option) -> bool:
    """A single result, with nothing to choose between."""
    results, any_of, _ = option
    return len(results) == 1 and not any_of


def _phrase(common, options, said, others=0) -> str:
    """A week's ways in words, after "with": what every way needs, then the
    options. ``others`` counts options left unsaid."""
    parts = [said(*r) for r in common]
    tail = f"; or in {others} other {'way' if others == 1 else 'ways'}" if others else ""

    def told(results, any_of, k):
        if k:
            return f"any {_COUNT.get(k, k)} of " + _and(said(*r) for r in any_of)
        words = [said(*r) for r in results]
        if any_of:
            words.append("one of " + _or(said(*r) for r in any_of))
        return _and(words)

    if not options:
        return _and(parts) + tail
    alts = [told(*o) for o in options]
    if len(options) == 1:
        either = alts[0]
    elif all(_plain(o) for o in options):
        either = ("either " if len(alts) == 2 and not others else "one of ") + _or(alts)
    elif parts:
        either = "either " + "; or ".join(alts)
    else:
        either = "; or with ".join(alts)
    if not parts:
        return either + tail
    return ", ".join(parts) + f", and {either}{tail}"


def _shown(options):
    """The options worth listing, and how many are left over."""
    single = all(_plain(o) for o in options)
    keep = options[:MAX_WEEK_EITHER if single else MAX_WEEK_WAYS]
    return keep, len(options) - len(keep)


def _week_text(ways, t, name, names) -> str:
    """The results that do it for a team this week: "with a win over X"."""
    def said(w, l):
        if w == t:
            return f"a win over {name(names[l])}"
        if l == t:
            return f"a loss to {name(names[w])}"
        return f"{name(names[w])} beating {name(names[l])}"

    common, options = _factor(ways, t)
    shown, others = _shown(options)
    return "with " + _phrase(common, shown, said, others)


def _or(items) -> str:
    items = list(items)
    return items[0] if len(items) < 2 else ", ".join(items[:-1]) + " or " + items[-1]


def _recipe(ways, t, by_idx, href) -> str:
    """The same week as a row of results to look for: what every way needs,
    then a box of the ones any one of which finishes it. The games it names
    ride along, so the page can put it away once one of them is over."""
    def side(i):
        team = by_idx[i]
        art = (f'<img src="{html.escape(team.logo)}" alt="" width="16" height="16">'
               if team.logo else "")
        short = html.escape(team.abbreviation or team.school)
        return (f'<a href="{href(team.school)}" title="{html.escape(team.school)}">'
                f'{art}{short}</a>')

    def result(w, l):
        return (f'<span class="rs{" own" if t in (w, l) else ""}">{side(w)}'
                f'<i>over</i>{side(l)}</span>')

    def any_box(label, results, extra=""):
        return (f'<span class="rs-any"><em>{label}</em>'
                + "".join(result(*r) for r in results) + f"{extra}</span>")

    def choice(any_of, k, lead=""):
        said = f"any {_COUNT.get(k, k)} of" if k else "one of"
        return any_box(lead + said, any_of)

    def option(results, any_of, k):
        bits = [result(*r) for r in results]
        if any_of:
            bits.append(choice(any_of, k))
        if len(bits) == 1:
            return bits[0]
        return '<span class="rs-all">' + "<b>+</b>".join(bits) + "</span>"

    common, options = _factor(ways, t)
    out = "".join(result(*r) for r in common)
    if len(options) == 1:
        results, any_of, k = options[0]
        out += "".join(result(*r) for r in results)
        if any_of:
            out += choice(any_of, k, "and " if common or results else "")
    elif options:
        shown, others = _shown(options)
        extra = f"<small>or {others} more</small>" if others else ""
        label = ("and " if common else "") + ("either" if len(shown) == 2 and not others
                                              else "one of")
        out += (f'<span class="rs-any"><em>{label}</em>'
                + "".join(option(*o) for o in shown) + f"{extra}</span>")
    games = sorted({"|".join(sorted((by_idx[w].school, by_idx[l].school)))
                    for way in ways for w, l in way})
    return (f'<span class="recipe" data-games="{html.escape(";".join(games))}">'
            f'{out}</span>')


def _out_ways(path) -> list:
    """The ways this week ends a team's race, the shortest first."""
    return sorted(path.get("out_week") or [], key=len)


def _lead_text(path, name, names) -> str:
    """The least its own games can do to put a team in, or that they cannot."""
    games = path["games"]
    n = len(games)
    at = path["safe_at"]
    if at is not None:
        if at < n:
            return (f"Clinches with {at} {'win' if at == 1 else 'wins'} in its last "
                    f"{n} conference games.")
        if n == 1:
            return f"Clinches with a win over {name(names[games[0][1]])}."
        return "Clinches by winning out."
    if path["own"]:
        def beats(term):
            won = _and(name(names[o]) for o, w in term if w)
            lost = _and(name(names[o]) for o, w in term if not w)
            return " and ".join(x for x in (won and f"beating {won}",
                                            lost and f"losing to {lost}") if x)
        return "Clinches by " + "; or by ".join(beats(t) for t in path["own"][:3]) + "."
    if not n:
        return "Its conference games are done, and it needs help."
    return "Needs help even if it wins out."


def _tie_parts(tie, name, names, step_name, values=False) -> tuple:
    """One way a team can tie, in words: who with, and how it comes out."""
    def label(code):
        said = step_name(code) if step_name else "tiebreakers"
        return said if said.startswith("SportSource") else said[0].lower() + said[1:]

    bits = []
    if tie["ahead"]:
        bits.append("behind " + _and(name(names[t]) for t in tie["ahead"]))
    if tie["level"]:
        bits.append("level with " + _and(name(names[t]) for t in tie["level"]))
    who = ", ".join(bits)
    verdict, code = tie["verdict"], tie["step"]
    if verdict == "depends":
        def result(w, l):
            if w == tie["team"]:
                return f"a win over {name(names[l])}"
            if l == tie["team"]:
                return f"a loss to {name(names[w])}"
            return f"{name(names[w])} beating {name(names[l])}"

        if tie["ways"]:
            common, options = _factor(tie["ways"], tie["team"])
            told = _phrase(common, options, result)
            rest = ("otherwise out" if tie["else"] == "out"
                    else "otherwise it comes down to the last step")
            why = f"in with {told}, {rest}"
        else:
            why = "depends on other results"
    elif verdict == "open":
        step = label(code) if code is not None else "other results"
        why = f"comes down to {'the ' if step.startswith('SportSource') else ''}{step}"
    else:
        why = f"{verdict} on {label(code) if code is not None else 'tiebreakers'}"
        if values and tie["shown"] and set(tie["shown"].values()) != {"0-0"}:
            why += ": " + ", ".join(f"{html.escape(names[t])} {html.escape(v)}"
                                    for t, v in tie["shown"].items())
    return who, why


def _ties_html(ties, label, name, names, step_name) -> str:
    """The ties a finish can run into, each worked out, for a team's own page."""
    words = {"in": "In", "out": "Out", "open": "Open", "depends": "Depends"}
    items = ""
    for tie in ties:
        who, why = _tie_parts(tie, name, names, step_name, values=True)
        # The tag already says in or out, or that it depends.
        for said in ("in on ", "out on ", "depends "):
            if why.startswith(said):
                why = why[len(said):]
                break
        items += (f'<li class="{tie["verdict"]}"><b>{words[tie["verdict"]]}</b>'
                  f'<span>{who[0].upper()}{who[1:]}<small>{why}</small></span></li>')
    head = f'<div class="cl-past">{label}:</div>' if label else ""
    listed = f'<ul class="cl-ties">{items}</ul>'
    # A pile-up can tie a lot of ways, and it folds away rather than fill the page.
    if len(ties) > 6:
        listed = (f'<details class="cl-fold"><summary>All {len(ties)} ways it can tie</summary>'
                  f'{listed}</details>')
    return f"{head}{listed}"


def _need_text(row, spots, name, names, chips=None, step_name=None) -> str:
    """What a finish takes that is not in the team's own hands. ``chips`` draws
    the teams to watch; without it they are named. Once few enough teams can get
    there, ``row["ties"]`` has each tie worked out, and ``step_name`` names the
    conference's steps."""
    state = row["state"]
    ties = row.get("ties") or []

    def spelled(label):
        """The ties themselves: a list on a team's page, a clause in a sentence."""
        if not ties:
            return ""
        if chips:
            return _ties_html(ties, label, name, names, step_name)
        if len(ties) > 3:
            return ""
        clauses = "; ".join(", ".join(_tie_parts(t, name, names, step_name)) for t in ties)
        return f" {label or 'That is'}: {clauses}."

    if state == "in":
        if row.get("on_ties"):
            return "In, on tiebreakers." + spelled("")
        return "In, whatever else happens."
    if state == "out":
        return "Out."
    beats = row.get("beats")
    must = _and(name(names[o]) for o in beats) if beats else ""
    if state == "some":
        said = f"In if it beats {must}." if beats else "In with the right wins."
        return said + (" Otherwise it needs help." if row.get("otherwise") else " Otherwise it is out.")
    first = f"Has to beat {must}. " if beats else ""
    chasing = row.get("chasing") or []
    already = row.get("already") or []
    ways = row.get("ways")
    beyond = row.get("beyond")
    if ways:
        watching = set(chasing) | set(already)

        def result(w, l):
            if l in watching:
                return f"{name(names[l])} losing to {name(names[w])}"
            return f"{name(names[w])} beating {name(names[l])}"

        common, options = _factor(ways, None)
        told = _phrase(common, options, result)
        last = " It can also get in if a tie reaches the last step." if beyond else ""
        return f"{first}In with {told}.{last}" + (spelled("How the ties go") if chips else "")
    room = spots - 1 - len(already)
    if room < 0 or not chasing:
        return f"{first}In only through a tiebreaker.{spelled('')}"
    there = ""
    if already:
        have = _and(name(names[a]) for a in already)
        there = f"{have} {'is' if len(already) == 1 else 'are'} already there. "
    mark = _rec(row["record"]) if row.get("same_games") else None
    better = f"{mark} or better" if mark else "level with it or better"
    below = f"below {mark}" if mark else "below it"
    named = [name(names[c]) for c in chasing]
    drawn = chips(chasing) if chips else ""

    def close(sentence, when, shown=""):
        """The sure thing, then what happens if it does not come off: each tie
        worked out where there are few enough, and otherwise what can be said
        of them all."""
        told = spelled(when)
        if told:
            return (f"{first}{there}{sentence}{shown}{told}" if chips
                    else f"{first}{there}{sentence}{told}")
        if beyond is None:
            past = f" {when}, it comes down to tiebreakers."
        elif beyond:
            past = f" {when}, it can still get in on tiebreakers."
        else:
            past = f" {when}, it is out."
        return f"{first}{there}{sentence}{past}{shown}"

    if len(named) == 1:
        return close(f"In if {named[0]} finishes {below}.", "If not")
    if room >= 1 and len(named) == 2:
        if chips:
            return close(f"In if either of these finishes {below}.", "If neither does", drawn)
        return close(f"In if {named[0]} or {named[1]} finishes {below}.", "If neither does")
    few, when = ("no more than one", "If more do") if room >= 1 else ("none", "If any do")
    if chips:
        return close(f"In if {few} of these finishes {better}.", when, drawn)
    if len(named) <= 6:
        return close(f"In if {few} of {_and(named)} finishes {better}.", when)
    return close(f"In if {few} of the {len(named)} teams that can get there does.", when)


_CELL_SAID = {"in": "In, whatever else happens", "some": "In with the right wins",
              "help": "Needs help", "out": "Out"}


def _row_label(row) -> str:
    n = row["losses"]
    if not n:
        return "Wins out" if row["wins"] else "Finishes"
    return f"{n} loss" if n == 1 else f"{n} losses"


def _clinch_group(race, teams, by_idx, fbs, week, names) -> str:
    """One race as a grid: a team a row and a column for how many of its games
    it loses from here, so who controls what reads straight down the first."""
    def name(school):
        return _team_link(school, fbs, 2)

    conf = by_idx[teams[0]].conference
    steps = lambda code: _step_title(conf, code, race.spots == 1)
    paths = {t: race.path(t, week) for t in teams}
    cols = 1
    for p in paths.values():
        if p:
            live = [i for i, r in enumerate(p["rows"]) if r["state"] != "out"]
            cols = max(cols, (live[-1] if live else 0) + 1)
    head = "".join(f'<th class="num">{_row_label({"losses": i, "wins": 1})}</th>'
                   for i in range(cols))
    body = ""
    for t in teams:
        team = by_idx[t]
        art = (f'<img src="{html.escape(team.logo)}" alt="" width="20" height="20">'
               if team.logo else '<span class="noart"></span>')
        abbr = html.escape(team.abbreviation or team.school)
        who = (f'<a href="../../team/{slug(team.school)}/">{art}<span class="nm-full">'
               f'{html.escape(team.school)}</span><span class="nm-abbr">{abbr}</span></a>')
        now = _rec(race.conf_record(t))
        p = paths[t]
        if p is None:
            body += (f'<tr class="cg-team"><td>{who}</td><td class="num cg-now">{now}</td>'
                     f'<td class="cg-c in cg-all" colspan="{cols}">Clinched</td></tr>\n'
                     f'<tr class="cg-say"><td colspan="{cols + 2}">In the title game however '
                     f'the games left go.</td></tr>\n')
            continue
        cells = ""
        for i in range(cols):
            if i >= len(p["rows"]):
                cells += '<td class="cg-c none"></td>'
                continue
            r = p["rows"][i]
            label = _rec(r["record"])
            said = _CELL_SAID[r["state"]]
            cells += (f'<td class="cg-c {r["state"]}" title="{label}: {html.escape(said)}">'
                      f'{label}</td>')
        say = ""
        if not (p["week"] and _last_week(p, week)):
            say = _lead_text(p, name, names)
            if not p["control"]:
                top = next((r for r in p["rows"] if r["state"] != "out"), None)
                if top:
                    need = _need_text(top, race.spots, name, names, step_name=steps)
                    say += f' At {_rec(top["record"])}: {_lower(need)}'
        href = lambda school: f"../../team/{slug(school)}/"
        if p["week"]:
            say += (f'<div class="cg-week"><b>Clinches this week with</b>'
                    f'{_recipe(p["week"], t, by_idx, href)}</div>')
        gone = _out_ways(p)
        if gone:
            say += (f'<div class="cg-week out"><b>Out this week with</b>'
                    f'{_recipe(gone, t, by_idx, href)}</div>')
        rows = _clinch_rows(race, t, p, by_idx, names, name, href, steps)
        say += (f'<details class="cg-more"><summary>Every scenario</summary>'
                f'<ol class="cl-rows">\n{rows}</ol></details>')
        body += (f'<tr class="cg-team"><td>{who}</td><td class="num cg-now">{now}</td>{cells}</tr>\n'
                 f'<tr class="cg-say"><td colspan="{cols + 2}">{say}</td></tr>\n')
    return (f'<div class="tablewrap"><table class="clinchgrid"><thead><tr><th>Team</th>'
            f'<th class="num">Now</th>{head}</tr></thead>\n<tbody>{body}</tbody></table></div>\n')


def _last_week(path, week) -> bool:
    """Whether everything the team has left is this week's."""
    return all(w == week for w, _ in path["games"])


def _lower(text) -> str:
    return text[0].lower() + text[1:] if text.startswith(("In ", "Has ")) else text


def _clinch_html(race, rows, by_idx, fbs, week) -> str:
    """What every team still in the title game race needs, from the results
    alone, with the conference's tiebreakers, and who is out of it."""
    if race is None:
        return ""
    names = {i: t.school for i, t in by_idx.items()}
    order = [r["idx"] for r in rows if r["idx"] in race.ix]
    status = {t: race.status(t) for t in order}

    def line(label, teams):
        return (f'<p class="cp-out">{label}: '
                + _and(_team_link(names[i], fbs, 2) for i in teams) + ".</p>\n"
                if teams else "")

    groups = [(None, order)]
    if race.spots == 1:
        divisions = sorted({d for d in race.div if d})
        groups = [(d, [t for t in order if race.div[race.ix[t]] == d]) for d in divisions]
    out = ""
    for div, teams in groups:
        alive = [t for t in teams if status[t] is None and race.games[t] and race.pools[race.ix[t]]]
        locked = [t for t in teams if status[t] == "clinched"]
        gone = [t for t in teams if status[t] == "out"]
        if div:
            out += f"<h3>{html.escape(div)}</h3>\n"
        if alive:
            out += _clinch_group(race, locked + alive, by_idx, fbs, week, names)
        else:
            out += line("Clinched", locked)
        out += line("Out of the race", gone)
    if not out:
        return ""
    paths = {t: race.path(t, week) for t in order}
    seen = {r["state"] for p in paths.values() if p for r in p["rows"]}
    key = "".join(f'<span class="cg-k {s}"><i></i>{html.escape(_CELL_SAID[s])}</span>'
                  for s in ("in", "some", "help", "out") if s in seen)
    legend = f'<p class="cg-key">{key}</p>\n' if key else ""
    can_in = [t for t in order if paths[t] and paths[t]["week"]]
    can_out = [t for t in order if paths[t] and paths[t].get("out_week")]
    told = "".join(
        f'<span>{label} <b>{_and(_team_link(names[i], fbs, 2) for i in teams)}</b></span>'
        for label, teams in (("Can clinch:", can_in), ("Can be eliminated:", can_out)) if teams)
    this = f'<p class="cg-wk"><b>Week {week}</b>{told}</p>\n' if told else ""
    conf = html.escape(by_idx[order[0]].conference) if order else ""
    return f'<h2 id="clinching">{conf} clinching scenarios</h2>\n{this}{legend}{out}'


def _clinch_rows(race, t, path, by_idx, names, name, href, steps) -> str:
    """Every record a team can finish with and what that record takes, as
    list items. ``href`` is where a team's page is from the page being
    written."""
    school = html.escape(by_idx[t].school)

    def chips(teams):
        out = ""
        for c in teams:
            other = by_idx[c]
            art = (f'<img src="{html.escape(other.logo)}" alt="" width="18" height="18">'
                   if other.logo else "")
            now = _rec(race.conf_record(c))
            won, lost = race.met(t, c)
            mark, said = "", ""
            if won != lost:
                mark = (f'<i class="{"w" if won > lost else "l"}">{"W" if won > lost else "L"}</i>')
                said = f". {school} {'beat them' if won > lost else 'lost to them'}"
            out += (f'<a class="cl-chip" href="{href(other.school)}" '
                    f'title="{html.escape(other.school)}, {now}{said}">{art}'
                    f'{html.escape(other.abbreviation or other.school)}{mark}</a>')
        return f'<span class="cl-chips">{out}</span>'

    rows = ""
    shown = path["rows"]
    last = next((i for i, r in enumerate(shown) if r["state"] == "out"), None)
    for i, r in enumerate(shown):
        if last is not None and i > last:
            break
        rec = _rec(r["record"])
        worse = last is not None and i == last and i < len(shown) - 1
        label = f"{rec} or worse" if worse else rec
        rows += (f'<li class="{r["state"]}"><b class="cl-rec">{label}</b>'
                 f'<span class="cl-when">{_row_label(r)}</span>'
                 f'<div class="cl-need">{_need_text(r, race.spots, name, names, chips, steps)}</div></li>\n')
    return rows


def clinch_panel(state, team, week) -> str:
    """A team's own scenarios: the least it needs, then each record it can
    finish with and what that record takes. Nothing at all for a team that has
    nothing left to clinch, so the page closes up around it."""
    from . import clinch
    if not has_conference(team):
        return ""
    race = clinch.conference_race(state, team.conference)
    if race is None or team.idx not in race.ix:
        return ""
    path = race.path(team.idx, week)
    if path is None:
        return ""
    fbs = {t.school for t in state.fbs_teams}
    by_idx = {t.idx: t for t in state.teams}
    names = {i: t.school for i, t in by_idx.items()}
    conf = html.escape(team.conference)
    school = html.escape(team.school)
    t = team.idx
    steps = lambda code: _step_title(team.conference, code, race.spots == 1)

    def name(school):
        return _link(school, fbs)

    href = lambda other: f"../{slug(other)}/"
    rows = _clinch_rows(race, t, path, by_idx, names, name, href, steps)
    lead = _lead_text(path, name, names)
    gone = _out_ways(path)
    week_line = ""
    if path["week"] or gone:
        week_line = f'<div class="cl-week"><b>Week {week}</b>'
        if path["week"]:
            week_line += (f'<p><span class="cl-wk">Clinches with</span>'
                          f'{_recipe(path["week"], t, by_idx, href)}</p>')
        if gone:
            week_line += (f'<p><span class="cl-wk out">Out with</span>'
                          f'{_recipe(gone, t, by_idx, href)}</p>')
        week_line += "</div>"
    left = len(path["games"])
    games = (f"{left} conference {'game' if left == 1 else 'games'} left" if left
             else "no conference games left")
    div = race.div[race.ix[t]]
    where = f"{html.escape(div)} division, " if div else ""
    now = _rec(race.conf_record(t))
    race_slug = conf_slug(team.conference)
    key = (f'<p class="cl-key">W and L are {school}\'s results against that team. '
           f'Head-to-head is the first tiebreaker.</p>' if 'class="w"' in rows or 'class="l"' in rows
           else "")
    return f"""<section class="clinchpanel">
<div class="blockhead"><h2>Reaching the {conf} title game</h2><span class="muted">{where}{now}, {games}</span></div>
<div class="cl-body">
<ol class="cl-rows">
{rows}</ol>
<div class="cl-side">
<p class="cl-lead">{lead}</p>
{week_line}
{key}
<p class="cl-more"><a href="../../conference/{race_slug}/#clinching">The whole {conf} race</a>
<a href="../../conference/{race_slug}/#tiebreakers">How ties are broken</a></p>
</div>
</div>
</section>"""


def clinch_question(state, team, week, name):
    """The question for a team that has something to clinch or just has. None
    for one out of the race or with no race at all."""
    from . import clinch
    if not has_conference(team):
        return None
    race = clinch.conference_race(state, team.conference)
    if race is None or team.idx not in race.ix:
        return None
    school = html.escape(team.school)
    conf = html.escape(team.conference)
    status = race.status(team.idx)
    if status == "clinched":
        return (f"Has {team.school} clinched a spot in the {team.conference} championship game?",
                f"Yes. {school} is {_rec(race.conf_record(team.idx))} in the {conf} and is in the "
                f"title game however the games left go.")
    path = race.path(team.idx, week)
    if path is None:
        return None
    names = {t.idx: t.school for t in state.teams}
    answer = (f"{school} is {_rec(race.conf_record(team.idx))} in the {conf}. "
              + _lead_text(path, name, names))
    alive = [r for r in path["rows"] if r["state"] != "out"]
    if not path["control"] and alive:
        steps = lambda code: _step_title(team.conference, code, race.spots == 1)
        need = _need_text(alive[0], race.spots, name, names, step_name=steps)
        answer += f" At {_rec(alive[0]['record'])}: {_lower(need)}"
    if path["week"]:
        answer += f" It clinches this week {_week_text(path['week'], team.idx, name, names)}."
    gone = _out_ways(path)
    if gone:
        answer += (f" It is out of the race this week "
                   f"{_week_text(gone, team.idx, name, names)}.")
    if len(alive) > 1:
        answer += f" It can still get in at {_rec(alive[-1]['record'])}."
    return (f"How can {team.school} clinch a spot in the {team.conference} championship game?",
            answer)


def conference_body(state, conf, rows, n_sims, pairs=None, stakes=None):
    from . import clinch, post
    if post.seeded(state):
        return post.conference_body(state, conf, rows)
    fbs = {t.school for t in state.fbs_teams}
    by_idx = {t.idx: t for t in state.teams}
    names = {i: t.school for i, t in by_idx.items()}
    logos = {i: t.logo for i, t in by_idx.items() if t.logo}
    colors = {i: t.color for i, t in by_idx.items() if t.color}
    abbrs = {i: getattr(t, "abbreviation", "") for i, t in by_idx.items()}
    now = datetime.now(timezone.utc)
    pairs = [x for x in pairs or () if x["p"] >= RECORD_FLOOR][:6]
    share = _title_share(rows, conf, by_idx, fbs) if rows else ""
    race = clinch.conference_race(state, conf)
    week = state.default_week() or state.current_week()

    body = ""
    for r in rows:
        art = (f'<img src="{html.escape(logos[r["idx"]])}" alt="" width="20" '
               f'height="20">' if logos.get(r["idx"]) else "")
        p = r["p"]
        status = race.status(r["idx"]) if race and r["idx"] in race.wins else None
        mark = {"clinched": '<span class="cl in">Clinched</span>',
                "out": '<span class="cl out">Out</span>'}.get(status, "")
        body += (f'<tr><td><div class="tm"><a href="../../team/{slug(r["team"])}/">{art}'
                 f'{html.escape(r["team"])}</a>{mark}</div></td>'
                 f'<td class="num">{r["conf_record"]}</td>'
                 f'<td class="num ovr">{r["record"]}</td>'
                 f'{_bar_cell(p["make_conf_title_game"], zero=True)}'
                 f'{_bar_cell(p["win_conference"], True, zero=True)}'
                 f'{_bar_cell(p["make_playoff"])}</tr>\n')
    table = (f'<div class="tablewrap"><table class="confrace"><thead><tr>'
             f'<th>Team</th><th class="num">Conf</th><th class="num ovr">Overall</th>'
             f'<th class="num">Title game</th><th class="num">Wins {html.escape(conf)}</th>'
             f'<th class="num">Playoff</th></tr></thead>\n<tbody>{body}</tbody></table></div>')

    matchups = ""
    if pairs:
        matchups = ("<h2>Likeliest title games</h2>\n<ol class=\"pairs\">"
                    + "".join(_pair_html(x, logos, colors, names, fbs, abbrs)
                              for x in pairs)
                    + "</ol>")

    deciders = ""
    games = [r for r in (stakes.week(None, expected=True) if stakes else [])
             if r["value"] >= 0.005][:8]
    if games:
        what = "Title game places this game is expected to move"
        deciders = (f"<h2>The games that decide the race</h2>\n"
                    f"{_stakes_head('Title game places in play', 'When')}\n"
                    f"<ol class=\"stakes detail weeks\">\n"
                    f"{_stakes_list(games, state, 2, True, weeks=True, what=what, metric='title game')}\n</ol>")

    others = " ".join(f'<a href="../{conf_slug(c)}/">{html.escape(c)}</a>'
                      for c in conferences(state.fbs_teams) if c != conf)
    return f"""<h1>The {html.escape(conf)} title race</h1>
<p class="foot">Updated {now:%B} {now.day}, after week {played_through(state)},
from {_sims(n_sims)} simulated seasons.</p>
{share}
{table}
{_clinch_html(race, rows, by_idx, fbs, week)}
{matchups}
{deciders}
<h2 id="tiebreakers">{html.escape(conf)} tiebreaker rules</h2>
{_tiebreak_html(conf, state.year, race, by_idx, fbs)}
{_faq_html(conference_questions(state, conf, rows, pairs))}
<p class="otherconfs">Other conferences: {others}</p>
<p><a href="../../">Back to the guide</a></p>"""


def ccg_pairs(league, state) -> dict:
    """The title game pairings each conference's simulations produced, as the
    site publishes them: the likeliest first, with how often each side wins."""
    names = league.names
    by_name = {t.school: t.idx for t in state.teams}
    out = {}
    for conf, d in league.ccg_pairs.items():
        cols, tog, beat = d["cols"], d["together"], d["beat"]
        rows = []
        for i in range(cols.size):
            for j in range(i + 1, cols.size):
                n = int(tog[i, j])
                if not n:
                    continue
                a, b = names[cols[i]], names[cols[j]]
                wa = beat[i, j] / n
                # The more likely winner of the pairing goes first.
                if wa < 0.5:
                    a, b, wa = b, a, 1 - wa
                rows.append({"a": by_name[a], "b": by_name[b],
                             "p": n / league.n_sims, "a_wins": float(wa)})
        rows.sort(key=lambda r: -r["p"])
        out[conf] = rows[:10]
    return out


def _races_home(state, league) -> str:
    """Each conference's favourite, under the week's games on the front page."""
    if not league:
        return ""
    logos = {t.idx: t.logo for t in state.teams}
    colors = {t.idx: t.color for t in state.teams if t.color}
    items = ""
    for c in conferences(state.fbs_teams):
        rows = sorted((r for r in league if r["conference"] == c),
                      key=lambda r: -r["p"]["win_conference"])
        if not rows:
            continue
        top = rows[0]
        art = (f'<img src="{html.escape(logos[top["idx"]])}" alt="" width="20" '
               f'height="20">' if logos.get(top["idx"]) else '<span class="noart"></span>')
        # Who wins it, a slice per contender in its own colour.
        strip = "".join(
            f'<i style="flex-grow:{r["p"]["win_conference"]:.4f};'
            f'--c:{html.escape(colors.get(r["idx"]) or "var(--ink-2)")}"></i>'
            for r in rows[:5] if r["p"]["win_conference"] >= 0.02)
        rest = 1 - sum(r["p"]["win_conference"] for r in rows[:5]
                       if r["p"]["win_conference"] >= 0.02)
        if rest >= 0.005:
            strip += f'<i class="rest" style="flex-grow:{rest:.4f}"></i>'
        items += (f'<li><a href="conference/{conf_slug(c)}/">'
                  f'<span class="cn">{html.escape(c)}</span>'
                  f'<span class="fav">{art}{html.escape(top["team"])}'
                  f'<b>{_pct(top["p"]["win_conference"], 0)}</b></span>'
                  f'<span class="strip" aria-hidden="true">{strip}</span></a></li>\n')
    if not items:
        return ""
    return f"""<section class="races-home">
<h2>Conference title races</h2>
<ul class="races">
{items}</ul>
</section>"""


# Projected rankings
#
# The committee's top 25 as the model has it on the results so far. It is
# the ranking a sample season shows for its weeks already played, with the
# real scores and no committee noise. The committee's own ranking takes its
# place while that is current, and gives way again once a week of games has
# finished after it: from then until the next one is published the page shows
# that next one as the model expects it.

def _cfp(state):
    """The committee's latest ranking, by team, and its week, once it has
    published one."""
    ranks = (getattr(state, "polls", None) or {}).get("cfp") or {}
    week = (getattr(state, "poll_weeks", None) or {}).get("cfp")
    return ({int(i): int(r) for i, r in ranks.items()}, week) if ranks else ({}, None)


def _ahead(state, projection) -> bool:
    """Whether games have finished since the committee last ranked."""
    ranks, _ = _cfp(state)
    return bool(ranks and projection and projection.get("since")
                and projection.get("order"))


def _committee_field(state, projection, ranks):
    """The field if the season ended today, picked from the committee's own
    ranking where it ranks a team and the model's below that, with today's
    conference leaders as the champions."""
    from .. import selection
    names = {t.idx: t.school for t in state.teams}
    rest = [i for i in (projection or {}).get("order") or [] if i not in ranks]
    order = [names[i] for i in sorted(ranks, key=ranks.get) + rest if i in names]
    leaders = {names[i] for i in ((projection or {}).get("leaders") or {}).values()
               if i in names}
    fmt = selection.playoff_format(state.year)
    field = selection.pick_field(order, leaders,
                                 {t.school: t.conference for t in state.fbs_teams},
                                 rule=fmt.bids, champion_byes=fmt.champion_byes,
                                 top12=fmt.top12)
    idx = {s: i for i, s in names.items()}
    return {"field": [{"team": idx[s], "seed": k + 1, "bye": s in field.byes,
                       "how": field.auto.get(s, "")} for k, s in enumerate(field.seeds)],
            "out": [idx[s] for s in order if s not in field][:4],
            "final": (projection or {}).get("final")}


def rankings_questions(state, projection):
    """The bracket in words, for the searches that ask who is in."""
    ranks, _ = _cfp(state)
    ahead = _ahead(state, projection)
    if ranks and not ahead:
        field = _committee_field(state, projection, ranks) if projection else None
        basis = "the committee's latest ranking"
    else:
        field = projection
        basis = "the model's projected ranking"
    if not field or len(field.get("field") or []) != 12 or field.get("final"):
        return []
    names = {t.idx: t.school for t in state.teams}
    seed = {f["seed"]: names[f["team"]] for f in field["field"]}
    out = [("Who would make the College Football Playoff if the season ended today?",
            f"On {basis}, with today's conference leaders as champions, "
            f"{_and(seed[s] for s in (1, 2, 3, 4))} would be seeds 1 to 4 with "
            f"first-round byes. The first round would be {seed[12]} at {seed[5]}, "
            f"{seed[11]} at {seed[6]}, {seed[10]} at {seed[7]} and {seed[9]} at "
            f"{seed[8]}.")]
    outs = [names[i] for i in field.get("out") or [] if i in names]
    if outs:
        out.append(("Who are the first teams out of the College Football Playoff?",
                    f"{_and(outs)}, in that order."))
    return out


def rankings_head(state, projection, n_sims, card=None):
    ranks, cfp_week = _cfp(state)
    url = f"{SITE_URL}/cfp-rankings/"
    from . import post
    if ranks and post.seeded(state):
        title = (f"Final CFP rankings {state.year}: the committee's top 25 and the "
                 f"playoff field")
        desc = (f"The College Football Playoff committee's final top 25 of "
                f"{state.year}, the 12-team field it picked and each team's chance "
                f"to win the national title.")
        return _head(title, desc, url, card=card, card_alt="Final CFP rankings",
                     ld=[_page_ld(title, desc, url),
                         _crumbs([(SITE_NAME, SITE_URL + "/"), ("CFP rankings", url)])])
    if ranks and not _ahead(state, projection):
        title = (f"CFP rankings, week {cfp_week} ({state.year}): top 25 and the "
                 f"playoff bracket today")
        desc = (f"The College Football Playoff committee's top 25, week "
                f"{cfp_week}, the field if the season ended today and each "
                f"team's playoff odds from {_sims(n_sims)} simulated seasons.")
        name = f"CFP rankings, week {cfp_week}"
    else:
        week = (projection or {}).get("week") or state.current_week() - 1
        title = (f"Projected CFP rankings after week {week} ({state.year}): top 25 "
                 f"and bracket")
        desc = (f"The College Football Playoff committee's top 25 as the model "
                f"expects it after week {week}, the field if the season ended "
                f"today and each team's playoff odds from {_sims(n_sims)} "
                f"simulated seasons.")
        name = f"Projected CFP rankings, week {week}"
    asked = rankings_questions(state, projection)
    return _head(title, desc, url, card=card, card_alt=name,
                 ld=[_page_ld(title, desc, url),
                     _crumbs([(SITE_NAME, SITE_URL + "/"), ("CFP rankings", url)])]
                 + ([_faq_ld(asked)] if asked else []))


def _field_html(projection, by_idx, fbs, depth=1) -> str:
    field = projection.get("field") or []
    if len(field) != 12:
        return ""
    seed = {f["seed"]: f for f in field}
    # After the title games there are champions, and the season has ended.
    final = projection.get("final")
    title = ("If the season ended today" if not final
             else "The projected playoff field" if projection.get("since")
             else "The playoff field")

    def team(f):
        t = by_idx[f["team"]]
        art = (f'<img src="{html.escape(t.logo)}" alt="" width="20" height="20">'
               if t.logo else '<span class="noart"></span>')
        how = f["how"]
        if how.endswith(" champion"):
            how = how if final else how[:-len(" champion")] + " leader"
        elif how.startswith("highest ranked Group of Six"):
            how = "best Group of Six"
        elif how == "ranked in the top 12":
            how = "top 12"
        else:
            how = ""
        note = f'<small>{html.escape(how)}</small>' if how else ""
        return (f'<span class="ft"><b class="sd">{f["seed"]}</b>{art}'
                f'{_team_link(t.school, fbs, depth)}{note}</span>')

    # Bracket order, top to bottom: each bye waits for the winner of the
    # first-round game it is drawn against, which the higher seed hosts.
    pods = "".join(
        f'<li class="pod"><span class="pod-game">{team(seed[a])}{team(seed[b])}</span>'
        f'<span class="pod-line" aria-hidden="true"></span>'
        f'<span class="pod-bye">{team(seed[bye])}</span></li>'
        for bye, a, b in ((1, 8, 9), (4, 5, 12), (3, 6, 11), (2, 7, 10)))
    out_ = "".join(
        f'<li><img src="{html.escape(by_idx[i].logo)}" alt="" width="20" height="20">'
        f'{_team_link(by_idx[i].school, fbs, depth)}</li>' if by_idx[i].logo
        else f'<li>{_team_link(by_idx[i].school, fbs, depth)}</li>'
        for i in projection.get("out") or [] if i in by_idx)
    return f"""<section class="fieldnow">
<h2>{title}</h2>
<div class="br-head" aria-hidden="true"><span>First round, at the higher seed</span>
<span>First-round byes</span></div>
<ol class="pods">{pods}</ol>
""" + (f'<h3>First teams out</h3>\n<ul class="outs">{out_}</ul>\n' if out_ else "") + "</section>"


def _field_home(state, projection) -> str:
    """The field if the season ended today, on the front page: from the
    committee's ranking once it has one."""
    ranks, _ = _cfp(state)
    ahead = _ahead(state, projection)
    if ranks and projection and not ahead:
        projection = _committee_field(state, projection, ranks)
    if not projection or len(projection.get("field") or []) != 12:
        return ""
    by_idx = {t.idx: t for t in state.teams}
    fbs = {t.school for t in state.fbs_teams}
    link = "Projected CFP rankings" if ahead or not ranks else "CFP rankings"
    return ("<div>" + _field_html(projection, by_idx, fbs, depth=0)
            .replace("<h2>If the season ended today</h2>",
                     "<h2>The playoff if the season ended today</h2>")
            + f'<p class="foot"><a href="cfp-rankings/">{link}</a></p></div>')


def rankings_body(state, projection, odds=()):
    ranks, cfp_week = _cfp(state)
    if not ranks and (not projection or not projection.get("order")):
        return """<h1>Projected CFP rankings</h1>
<p class="lead">The projection returns once enough of the season has been
played for the committee to rank teams.</p>
<p><a href="../">Back to the guide</a></p>"""
    by_idx = {t.idx: t for t in state.teams}
    fbs = {t.school for t in state.fbs_teams}
    chance = dict(odds)
    odds_head = "Final playoff odds"
    from . import post
    if post.seeded(state):
        # The field is set, so what is left to say is who wins it.
        pv = post.view(state)
        chance = {by_idx[i].school: o[3] for i, o in zip(pv["seeds"], pv["odds"])}
        odds_head = "Title odds"
    now = datetime.now(timezone.utc)
    ahead = _ahead(state, projection)
    if ranks and not ahead:
        order = [i for i in sorted(ranks, key=ranks.get) if i in by_idx][:25]
        field = _committee_field(state, projection, ranks) if projection else None
        h1 = "Final CFP rankings" if post.seeded(state) else "CFP rankings"
        said = (f"The selection committee's final top 25 of the {state.year} season, "
                f"with each playoff team's chance to win the title. "
                f'<a href="../playoff/">The bracket, round by round</a>.'
                if post.seeded(state) else
                f"The selection committee's top 25, week {cfp_week} of the "
                f"{state.year} season. Updated {now:%B} {now.day}.")
    else:
        order = [i for i in projection["order"] if i in by_idx][:25]
        field = projection
        h1 = "Projected CFP rankings"
        last = projection.get("final")
        said = (f"The committee's {('final ' if last else 'next ') if ahead else ''}"
                f"top 25 as the model expects it after "
                f"{'the title games' if last else 'week ' + str(projection['week'])} "
                f"of the {state.year} season"
                f"{', against its last ranking' if ahead else ''}. Updated "
                f"{now:%B} {now.day}.")

    asked = [(q, html.escape(a)) for q, a in rankings_questions(state, projection)]

    def move(i, n):
        was = ranks.get(i)
        if was is None:
            return '<td class="mv">new</td>'
        if was == n:
            return '<td class="mv"></td>'
        way, mark = ("up", "&#9650;") if was > n else ("down", "&#9660;")
        return (f'<td class="mv {way}" aria-label="{way} {abs(was - n)}">'
                f'{mark}{abs(was - n)}</td>')

    rows = ""
    for n, i in enumerate(order, 1):
        t = by_idx[i]
        w, l, _, _, _ = record(state, i)
        art = (f'<img src="{html.escape(t.logo)}" alt="" width="22" height="22">'
               if t.logo else '<span class="noart"></span>')
        p = chance.get(t.school)
        odds = (_bar_cell(p, True) if p is not None
                else '<td class="num"><b>-</b></td>')
        rows += (f'<tr><td class="rk">{n}</td>{move(i, n) if ahead else ""}'
                 f'<td><a href="../team/{slug(t.school)}/">{art}{html.escape(t.school)}</a></td>'
                 f'<td class="num">{w}-{l}</td>{odds}</tr>\n')
    head = ('<tr><th class="rk">Rank</th>'
            + ('<th class="mv">Move</th>' if ahead else "")
            + '<th>Team</th><th class="num">Record</th>'
            f'<th class="num">{odds_head}</th></tr>')

    return f"""<h1>{h1}</h1>
<p class="foot">{said}</p>
<div class="rankwrap">
<div class="tablewrap"><table class="rank25"><thead>{head}</thead>
<tbody>{rows}</tbody></table></div>
{_field_html(field, by_idx, fbs) if field else ""}
</div>
{_faq_html(asked) if asked else ""}
<p><a href="../teams/">Playoff odds for every team</a> &middot;
<a href="../how-it-works/">Methodology</a></p>"""
