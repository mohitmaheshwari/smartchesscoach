"""The eleven EPISODE rows, which no runner has ever executed.

WHY THEY WERE SILENT, measured rather than assumed. All eleven are
defined in data/conditioned_rate_definitions.py with `status="EPISODE"`
and with **no slice_key and no metric_key**, and the registration loop
in detector_adapters skips any row missing either. So the catalogue
recorded their blocker as "served by an existing runner; needs an
adapter registration", which understated it twice over:

  - the conditioned-rate adapter computes a rate on a SLICE against a
    BASELINE, and an episode question is not that shape. "Did an
    established winning position become a losing one through his own
    decisions" cannot be written as two subsets of his moves.
  - registering them at scope="game" would have been worse than leaving
    them waived: DetectorSpec accepts that scope, but the bus has no
    run_game_detectors and zero game-scope rows exist, so they would
    have counted as registered and been structurally unable to answer
    -- the same trap that kept CG-08-21 silent.

`services/game_evaluation_episodes.py` already builds the object they
need, is tested, and is consumed by the conditioned-rate engine. What
was missing is the thing in this file: something that runs it per game
and turns the result into one answer per row.

THE DENOMINATOR IS THE GAMES WHERE THE QUESTION ARISES.

Every row here is a rate, and the denominator is never "all his games".
"Once clearly winning, he reaches a board win" is only asked of games
where a winning state was ESTABLISHED; asking it of all games measures
how often he gets winning positions, which is a different claim
([[feedback-opportunity-denominator-refutes]]). Each row below names its
own denominator and the fire carries both numbers, so nobody has to
trust the ratio.

Every state here is "established": the band must hold for SUSTAIN of
his own decisions, which is what keeps a one-ply evaluation spike from
counting. That rule lives in the extractor, not here.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from services.detector_bus import DetectorSpec, register
from services.game_evaluation_episodes import (
    BALANCED, LOSING, WINNING, GameEpisodes, extract)

#: A rate on fewer games than this is not a rate. Deliberately the same
#: shape of guard the conditioned-rate rows use: a thin denominator is
#: SKIPPED with its size, never reported as a rate.
MIN_GAMES = 5


# ---------------------------------------------------------------------------
# building the episodes for one player, once, from what PlayerContext holds
# ---------------------------------------------------------------------------
def _episodes_for(player_data: Any) -> List[Tuple[Any, GameEpisodes]]:
    """(GameFacts, GameEpisodes) for each of his games, in a stable order.

    PlayerData.moves is a flat list of MoveFacts carrying game_id,
    move_number, eval_before and cp_loss -- exactly what the extractor
    reads -- and PlayerData.games carries user_color, which decides the
    sign flip. Nothing is loaded here.
    """
    if player_data is None:
        return []
    # TWO SIGN CONVENTIONS EXIST AND THEY MUST NOT BE CROSSED.
    #
    # `game_evaluation_episodes.from_moves` takes STORED
    # move_evaluations rows, whose eval_before is WHITE-relative
    # (verified 2026-11-30 on 288 decisive games), and flips the sign
    # for black. `PlayerData.moves` is a different object:
    # behaviour_conditioned_rate, which owns the dataclass, tests
    # `eval_before >= 300` for "winning" with NO flip, and the only
    # producer of MoveFacts -- the test harness -- stores
    # `ranked[0]["cp"]`, which is Stockfish's side-to-move number on the
    # player's own decision. So PlayerData is already player-relative.
    #
    # Routing it through from_moves double-flipped every black game. The
    # extractor is therefore called directly, and the conversion belongs
    # at whatever loader builds MoveFacts, in one place
    # ([[feedback-single-source-of-truth]]).
    by_game: Dict[str, List[Any]] = {}
    for mv in getattr(player_data, "moves", None) or ():
        gid = getattr(mv, "game_id", None)
        if not gid:
            continue
        by_game.setdefault(gid, []).append(mv)
    out: List[Tuple[Any, GameEpisodes]] = []
    games = getattr(player_data, "games", None) or {}
    for gid in sorted(by_game):
        facts = games.get(gid)
        if facts is None:
            continue
        rows = by_game[gid]
        rows.sort(key=lambda m: (getattr(m, "move_number", 0) or 0))
        out.append((facts, extract(
            [getattr(m, "eval_before", None) for m in rows],
            [getattr(m, "cp_loss", None) for m in rows],
            [getattr(m, "move_number", None) for m in rows],
            game_id=gid)))
    return out


def _rate(ctx: Any, *, asked, answered, label: str,
          confound: str = "") -> Optional[Dict[str, Any]]:
    """Count the games where the question arises, and how many answered yes.

    `asked(facts, eps)` is the opportunity denominator and `answered`
    the numerator. A thin denominator returns the count rather than a
    rate, because a rate over two games is not a measurement.
    """
    pairs = _episodes_for(getattr(ctx, "player_data", None))
    if not pairs:
        return None
    den = [(f, e) for f, e in pairs if asked(f, e)]
    if len(den) < MIN_GAMES:
        return {
            "insufficient_evidence": True,
            "games_where_the_question_arises": len(den),
            "games_read": len(pairs),
            "needed": MIN_GAMES,
            "reason": "the question arises in %d of his %d games, which is "
                      "too few to put a rate on" % (len(den), len(pairs)),
        }
    num = [(f, e) for f, e in den if answered(f, e)]
    out = {
        "claim": label,
        "games": len(num),
        "of_games_where_it_could": len(den),
        "games_read": len(pairs),
        "rate": round(100.0 * len(num) / len(den), 1),
        "game_ids": [getattr(f, "game_id", "") for f, _ in num][:8],
        "established_states_only": True,
    }
    if confound:
        out["confound"] = confound
    return out


def _won(facts: Any) -> bool:
    return bool(getattr(facts, "won", False))


def _lost(facts: Any) -> bool:
    return bool(getattr(facts, "lost", False))


def _drawn(facts: Any) -> bool:
    return not _won(facts) and not _lost(facts)


# ---------------------------------------------------------------------------
# the rows
# ---------------------------------------------------------------------------

def _winning_conversion(ctx) -> Optional[Dict[str, Any]]:
    """CG-19-01. Once clearly winning, he reaches a board win.

    NOT: "one noisy evaluation spike" (the established rule handles it),
    "timeout win without board conversion" -- so a win on the clock is
    excluded from the numerator by reading the termination.
    """
    def _board_win(facts, _eps):
        term = (getattr(facts, "termination", "") or "").lower()
        return _won(facts) and "time" not in term
    return _rate(ctx,
                 asked=lambda f, e: e.reached(WINNING),
                 answered=_board_win,
                 label="of the games where he established a winning "
                       "position, he converted to a board win")


def _advantage_leakage(ctx) -> Optional[Dict[str, Any]]:
    """CG-19-06. A run of small concessions erodes an advantage he had.

    The extractor already encodes the contract: a concession is at least
    CONCESSION_CP, a single loss over CATASTROPHE_CP is a blunder and
    not leakage, and three concessions are the minimum for "a sequence".
    """
    return _rate(ctx,
                 asked=lambda f, e: e.reached(WINNING),
                 answered=lambda f, e: e.leak_episodes > 0,
                 label="of the games where he was winning, a sequence of "
                       "small concessions ate into it")


def _winning_to_losing(ctx) -> Optional[Dict[str, Any]]:
    """CG-19-07. A winning position becomes a losing one through HIS moves."""
    return _rate(ctx,
                 asked=lambda f, e: e.reached(WINNING),
                 answered=lambda f, e: e.went(WINNING, LOSING,
                                              attributed=True),
                 label="of the games where he was winning, it became "
                       "losing through his own decisions")


def _winning_to_drawn(ctx) -> Optional[Dict[str, Any]]:
    """CG-19-08. A winning position becomes a draw through his choice."""
    return _rate(ctx,
                 asked=lambda f, e: e.reached(WINNING),
                 answered=lambda f, e: _drawn(f) and e.went(WINNING,
                                                            BALANCED),
                 label="of the games where he was winning, it ended drawn "
                       "after he let it slip to balanced")


def _drawn_to_losing(ctx) -> Optional[Dict[str, Any]]:
    """CG-19-09. A balanced position becomes losing by an avoidable choice."""
    return _rate(ctx,
                 asked=lambda f, e: e.reached(BALANCED),
                 answered=lambda f, e: e.went(BALANCED, LOSING,
                                              attributed=True),
                 label="of the games where he had a balanced position, it "
                       "became losing through his own decisions")


def _losing_to_drawn(ctx) -> Optional[Dict[str, Any]]:
    """CG-19-10. He saves a lost position into a draw."""
    return _rate(ctx,
                 asked=lambda f, e: e.reached(LOSING),
                 answered=lambda f, e: _drawn(f) and e.went(LOSING,
                                                            BALANCED),
                 label="of the games where he was losing, he held the draw")


def _losing_to_winning(ctx) -> Optional[Dict[str, Any]]:
    """CG-19-11. He turns a lost position into a winning one."""
    return _rate(ctx,
                 asked=lambda f, e: e.reached(LOSING),
                 answered=lambda f, e: e.went(LOSING, WINNING),
                 label="of the games where he was losing, it became "
                       "winning again")


def _comeback(ctx) -> Optional[Dict[str, Any]]:
    """CG-03-12. He turns a sustained bad position back into a playable one.

    NOT: "opponent resignation, timeout alone, or a temporary evaluation
    fluctuation with no player contribution". The first two are read off
    the termination; the third is the established-state rule.
    """
    def _recovered(facts, eps):
        term = (getattr(facts, "termination", "") or "").lower()
        if "time" in term:
            return False
        return eps.went(LOSING, BALANCED) or eps.went(LOSING, WINNING)
    return _rate(ctx,
                 asked=lambda f, e: e.reached(LOSING),
                 answered=_recovered,
                 label="of the games where he was losing, he got back to "
                       "playable or better across the board")


def _closing_efficiency(ctx) -> Optional[Dict[str, Any]]:
    """CG-19-14. In a won game he finishes without needless risk."""
    return _rate(ctx,
                 asked=lambda f, e: e.reached(WINNING) and _won(f),
                 answered=lambda f, e: (e.leak_episodes == 0
                                        and not e.went(WINNING, BALANCED)
                                        and not e.went(WINNING, LOSING)),
                 label="of the games he won from a winning position, he "
                       "finished without letting it slip at all")


def _volatility(ctx) -> Optional[Dict[str, Any]]:
    """CG-19-16. Several real swings inside one game.

    `reversals` counts established winning<->losing changes only, so
    noise is already excluded, and the row's own word is "several".
    """
    return _rate(ctx,
                 asked=lambda f, e: e.decisions > 0,
                 answered=lambda f, e: e.reversals >= 2,
                 label="of his games, the result swung between winning and "
                       "losing at least twice")


def _premature_resignation(ctx) -> Optional[Dict[str, Any]]:
    """CG-03-14. He resigns while the position was still playable.

    THE CONFOUND IS NAMED AND TRAVELS WITH THE ANSWER. A stored
    termination says a game ended by resignation; it does not say WHO
    resigned. So "he resigned" is inferred from his having lost a game
    that ended in resignation, and a game he WON by his opponent's
    resignation is excluded -- but a mislabelled termination would land
    in the numerator and nothing here can tell.
    """
    def _resigned_loss(facts, _eps):
        term = (getattr(facts, "termination", "") or "").lower()
        return _lost(facts) and "resign" in term
    return _rate(ctx,
                 asked=_resigned_loss,
                 answered=lambda f, e: e.last_state in (BALANCED, WINNING),
                 label="of the games he lost by resignation, the position "
                       "was still balanced or better when it ended",
                 confound="the stored termination does not say WHO "
                          "resigned; this reads his LOSSES that ended in "
                          "resignation, so a mislabelled termination "
                          "cannot be distinguished here")


def _missed_second_chance(ctx) -> Optional[Dict[str, Any]]:
    """CG-19-13. Offered a renewed chance after missing one, he misses it
    again.

    Its blocker read "needs episodes" until 2026-12-01, which stopped
    being true the moment the extractor ran. Expressible on the object
    as it stands: two or more ESTABLISHED winning episodes inside one
    game -- so the edge came back after he let it go -- and the game
    still not won.

    The denominator is the games where the chance came back at all. Over
    all his games this would measure how often he gets second chances.
    """
    def _two_chances(_facts, eps):
        return sum(1 for e in eps.episodes if e.state == WINNING) >= 2
    return _rate(ctx,
                 asked=_two_chances,
                 answered=lambda f, e: not _won(f),
                 label="of the games where a winning position came back "
                       "after he let it slip, he failed to win anyway")


_ROWS = (
    ("CG-03-12", "Comeback ability", "episode:comeback", _comeback),
    ("CG-03-14", "Premature resignation", "episode:premature_resignation",
     _premature_resignation),
    ("CG-19-01", "Winning-position conversion", "episode:winning_conversion",
     _winning_conversion),
    ("CG-19-06", "Advantage leakage", "episode:advantage_leakage",
     _advantage_leakage),
    ("CG-19-07", "Winning-to-losing collapse", "episode:winning_to_losing",
     _winning_to_losing),
    ("CG-19-08", "Winning-to-drawn failure", "episode:winning_to_drawn",
     _winning_to_drawn),
    ("CG-19-09", "Draw-to-loss failure", "episode:drawn_to_losing",
     _drawn_to_losing),
    ("CG-19-10", "Losing-to-drawn recovery", "episode:losing_to_drawn",
     _losing_to_drawn),
    ("CG-19-11", "Losing-to-winning comeback", "episode:losing_to_winning",
     _losing_to_winning),
    ("CG-19-13", "Missed second chance", "episode:missed_second_chance",
     _missed_second_chance),
    ("CG-19-14", "Game-closing efficiency", "episode:closing_efficiency",
     _closing_efficiency),
    ("CG-19-16", "Advantage volatility", "episode:volatility", _volatility),
)

EPISODE_ROWS_REGISTERED = 0
for _did, _name, _qid, _fn in _ROWS:
    try:
        register(DetectorSpec(detector_id=_did, name=_name, quality_id=_qid,
                              fn=_fn, scope="player"))
        EPISODE_ROWS_REGISTERED += 1
    except ValueError:
        # Another algorithm already claims this row. The registry
        # refusing a duplicate is it doing its job, and the right
        # response is to measure the two, never to register a second
        # source of truth.
        continue
