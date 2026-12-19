"""The real playoff bracket, once the committee has seeded it.

Eleven games, numbered as the kernel plays them: the four first-round games
(5-12, 6-11, 7-10, 8-9), then the quarterfinals with seeds 1 to 4 (1 meets the
8-9 winner, 2 the 7-10 winner, 3 the 6-11 winner, 4 the 5-12 winner), the two
semifinals (the 1 and 4 quarters, the 2 and 3 quarters) and the final.
"""

from __future__ import annotations

# Each game's two sides: a seed, or the winner of an earlier game ("w", k).
GAMES = (
    (5, 12), (6, 11), (7, 10), (8, 9),
    (1, ("w", 3)), (2, ("w", 2)), (3, ("w", 1)), (4, ("w", 0)),
    (("w", 4), ("w", 7)), (("w", 5), ("w", 6)),
    (("w", 8), ("w", 9)),
)
ROUND = (0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 3)
ROUND_NAMES = ("First round", "Quarterfinals", "Semifinals", "National championship")
ROUND_SHORT = ("First round", "Quarterfinal", "Semifinal", "National championship")


def side_seeds(side) -> frozenset:
    """Every seed that can arrive at one side of a game."""
    if isinstance(side, int):
        return frozenset((side,))
    return game_seeds(side[1])


def game_seeds(k: int) -> frozenset:
    """Every seed that can play in game ``k``."""
    a, b = GAMES[k]
    return side_seeds(a) | side_seeds(b)


def seeds(post: list[dict]) -> list[int] | None:
    """The twelve teams by seed, from ESPN's playoff games, or None until
    every one of them is known. A first-round game names four seeds; a
    quarterfinal names the seed with the bye."""
    by_seed: dict[int, int] = {}
    for g in post or ():
        if g.get("kind") != "cfp":
            continue
        for s in ("home", "away"):
            seed, idx = g.get(f"{s}_seed"), g.get(f"{s}_idx")
            if seed and idx is not None and g.get("round") in (0, 1):
                if by_seed.get(seed, idx) != idx:
                    return None             # two teams on one seed: not settled
                by_seed[seed] = idx
    if sorted(by_seed) != list(range(1, 13)) or len(set(by_seed.values())) != 12:
        return None
    return [by_seed[s] for s in range(1, 13)]


def slot(g: dict, seed_of: dict) -> int | None:
    """Which of the eleven games an ESPN playoff game is: the round, and the
    seeds of the teams it names. A game with neither team known yet cannot
    be placed unless its round has only one game."""
    rnd = g.get("round")
    if rnd is None:
        return None
    known = {seed_of[i] for i in (g.get("home_idx"), g.get("away_idx"))
             if i is not None and i in seed_of}
    hits = [k for k in range(len(GAMES)) if ROUND[k] == rnd
            and known <= game_seeds(k)]
    return hits[0] if len(hits) == 1 else None


def place(post: list[dict], order: list[int] | None) -> None:
    """Mark each playoff game with its place in the bracket, and with the
    winner once it is over."""
    seed_of = {t: k + 1 for k, t in enumerate(order or [])}
    for g in post or ():
        if g.get("kind") != "cfp":
            continue
        g["slot"] = slot(g, seed_of) if order else None
        g["winner_idx"] = None
        if g.get("completed") and g.get("home_points") is not None:
            win = g["home_points"] > g["away_points"]
            g["winner_idx"] = g.get("home_idx") if win else g.get("away_idx")


def winners(post: list[dict]) -> list[int]:
    """The winner of each of the eleven games, or -1 for one still to play."""
    out = [-1] * len(GAMES)
    for g in post or ():
        k = g.get("slot")
        if k is not None and g.get("winner_idx") is not None:
            out[k] = g["winner_idx"]
    return out


def open_games(post: list[dict]) -> list[dict]:
    """Playoff games with both teams set and still to play."""
    return [g for g in post or ()
            if g.get("kind") == "cfp" and g.get("slot") is not None
            and not g.get("completed")
            and g.get("home_idx") is not None and g.get("away_idx") is not None]
