"""The player file: one document per player that the coach pages read.

docs/coach_pages_scope.md. Every coach page (Home, Games, Learn, Progress,
Play, and the academy view of a student) reads this one document by player id,
so no page computes anything when it opens. It is a CACHE derived from `games`,
`game_analyses` and `move_observations`; it is never a source of truth, and
deleting it loses nothing (the next build writes it again).

Who writes it:
  - the analysis worker, after every analysed game, for players who already
    have a file (`refresh_if_present_sync`);
  - the page endpoint, in the background, the first time a player is opened
    (`build_and_store`).

What is in it (schema 2):
  - `openings`: his costliest opening HABITS. A habit is the same move idea
    (same piece to the same square) in the same opening family, in three or
    more games, where the SAME better move was there every time (2026-11-16:
    grouping by move name alone mixed positions with different answers). Only real opening CHOICES count:
    when the better move was a capture or a check (a missed shot) or his move
    left a piece hanging (a safety slip), that instance belongs to the
    tactics and safety coaching, not the opening file. Measured 2026-11-12 on
    50 players: those were 40% of the instances under 1000 and 10-35% above.
  - `traps`: his traps in four cases (caught him / waiting for him / he could
    set it / he sprang it), read from the analysis worker's stored trap scan
    (game_analyses.trap_fires), with the side each trap wins for decided by
    Stockfish (data/trap_roles_verified.json); each links to the trap school.
  - `last_game`: the newest analysed game's deciding move (his costliest move,
    150+), and whether it repeats one of his opening habits. "Same as before"
    is said ONLY through a habit key (side + opening + move idea): that key
    beat the other-player control in three bands of four (q: coach_measure.py,
    2026-11-12); pattern ids did not (scope Q4).
  - `habit`, `habit_check`, `progress`: the problem he trains and whether each
    trusted problem is changing (services/player_coach_habit.py).
  - `play_positions`: positions from his own games to spar from.
  - `sitting`: whether long sittings cost THIS player, from his own history
    with a permutation test. Across 53 players the game's number in a sitting
    barely moves the score (0.47-0.56), so it is never said as a general rule.

Player-facing sentences carry no digits. Chess notation lives in separate
fields (`line`, `san`, `better_san`) that the page renders as notation.
"""
from __future__ import annotations

import io
import json
import logging
import os
import random
import re
import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import chess
import chess.pgn

from services import play_advice as pa
from services import player_coach_habit as pch
from services import player_coach_plan as ppl
from services.standard_chess import without_variants

logger = logging.getLogger(__name__)

COLLECTION = "player_coach_files"
# 6 (2026-11-16): opening habits share one better move; plan steps ordered by
# points at stake. A version change makes the next page open rebuild the file.
# 7 (same day): the plan lists `opening_keys`, so a week locked to a vanished
# opening step is dropped (player_plan_week.gone_step).
# 9 (2026-12-08): the opening window and the behaviour window are separate
# constants. Openings read 240 games, not 60; 61 of 82 stored files had
# `openings: []` under one shared number. The bump makes every file rebuild.
# 10 (2026-12-18): king labels stored before they had to show the engine going
# at the king no longer count (cognitive_gap_subtypes.king_label_is_backed).
# The bump makes every stored file, and the week step it carries, rebuild.
SCHEMA_VERSION = 10
FLAG_ENV = "BETWEEN_GAMES_USERS"
# Opens the Learn page alone. BETWEEN_GAMES_USERS also swaps Home for the plan
# Home and changes Games and Progress, so it cannot be the switch that opens
# Learn to every student. Same format: user ids, or "*".
LEARN_FLAG_ENV = "LEARN_PAGE_USERS"

# --- Evidence windows: one per purpose, not one number for all of them ----
#
# These were a single constant. `analysed_ids` was sliced once at
# [:OPENING_GAMES] and every other window was carved out of that slice, so one
# number named after openings also bounded the habit, progress, behaviour-axis
# and rate windows. The sub-windows are all narrower than 60 (habit 30,
# progress 20 now + 40 then, axes <=30, rates 10), so the cap was never what
# limited them -- but nothing in the code said so, and moving the number would
# have moved all of them silently.
#
# What the single number DID limit is the dimension it is named for.
# Measured 2026-12-08 over prod: 61 of the 82 stored player files hold
# `openings: []` -- 74% of students are told nothing about their repertoire,
# including accounts with 455 and 578 analysed games. An opening habit needs
# three games sharing the same first-two-move family AND the same better move
# inside the first twelve moves, and that conjunction does not fill in sixty
# games.
#
# Locked on the curve, 12 users with >=120 analysed games, same code and same
# band at every width -- only the window changed:
#   window        60   120   180   240   360   600
#   users with >0  2     5     6    11    11    11   (of 12)
#   median habits  0     0   0.5   2.0   3.0   3.0
#   median secs 0.53  0.95  1.45  1.78  2.42  3.83
# 240 takes the whole coverage gain (6 -> 11 of 12); 360 and 600 add no
# further user and only raise the count against a HABITS_SHOWN=3 cap, for
# twice the read. One of the twelve yields nothing at any width: openings is
# genuinely silent for that player, which is a legitimate answer.
#
# The cost lands in a background build -- build_and_store is an asyncio task
# on first open, and the analysis worker's refresh_if_present_sync after each
# analysed game. Nothing heavy runs on a page request. +1.25s median beside a
# multi-minute Stockfish analysis.
#
# Lifetime knowledge, not current behaviour: a repertoire accumulates, and
# what a player knows about the Caro-Kann does not expire because the last
# sixty games were Sicilians. That is why this window is wide and the
# behaviour windows stay short. Still bounded -- never a full scan: the games
# read itself is capped at SITTING_GAMES_READ.
OPENING_GAMES = 240

# Current playing behaviour: the ceiling for every recent-evidence window.
# 60 is kept deliberately, not inherited -- progress asks for exactly
# PROGRESS_NOW (20) + PROGRESS_THEN (40), so a narrower ceiling would starve
# it and a wider one would change nothing.
BEHAVIOUR_GAMES = 60

# The opening is the player's first twelve moves.
OPENING_LAST_MOVE = 12
PLIES_READ = 30
HABIT_MIN_GAMES = 3
HABITS_SHOWN = 3

# Average Stockfish loss a habit must reach to be shown, per rating band.
# Locked 2026-11-12 from the 90th percentile of the average loss of every habit
# seen in 3+ games, newest 60 games of 53 players (q234.py): <1000 p90 140,
# 1000-1399 p90 86, 1400-1799 p90 73, 1800+ p90 64. One cut for every band
# would be wrong: a typical repeated move costs 31 under 1000 and 19 at 1800+.
HABIT_CUT_BY_BAND = {"<1000": 140, "1000-1399": 86, "1400-1799": 73, "1800+": 64}

# The deciding move of a game: his costliest move, at least this much. At
# every band 86-91% of games have one (53 players, 2026-11-12).
DECIDING_CP = 150

# Traps shown per case (caught / waiting / could set / sprang).
TRAPS_SHOWN = 2
TRAP_ROLES_PATH = Path(__file__).resolve().parent.parent / "data" / "trap_roles_verified.json"

PLAY_POSITIONS_SHOWN = 4

# Sittings. A new sitting starts after a gap of more than 45 minutes between
# game starts (the median start-to-start gap is 10-16 minutes at every band).
SITTING_GAP_MIN = 45
# "Later in a sitting" means the seventh game onwards.
SITTING_LATE_FROM = 7
SITTING_MIN_GAMES_EACH_SIDE = 20
SITTING_PERMUTATIONS = 300
SITTING_GAMES_READ = 600
# The live "good place to stop" line needs him to be mid-sitting right now.
SITTING_ACTIVE_WITHIN_MIN = 60


# --------------------------------------------------------------------------
# Flag
# --------------------------------------------------------------------------
def _listed(env: str, user_id: str) -> bool:
    ids = {x.strip() for x in os.environ.get(env, "").split(",") if x.strip()}
    return "*" in ids or user_id in ids


def is_enabled_for(user_id: str) -> bool:
    return _listed(FLAG_ENV, user_id)


def learn_open_for_request(request: Any, user_id: str) -> bool:
    """May this student open Learn? Whoever has the coach pages, plus everyone
    LEARN_PAGE_USERS names."""
    return _listed(LEARN_FLAG_ENV, user_id) or is_enabled_for_request(request, user_id)


def is_enabled_for_request(request: Any, user_id: str) -> bool:
    """The flag, or a super-admin viewing this player through view-as.

    View-as lets Mohit review the coach pages on any player at any level
    without anyone else seeing them: the player himself still gets the old
    pages until his id is in the flag. `request.state.view_as` is set only by
    routes/auth._resolve_view_as after it re-checks the super-admin session.
    """
    if is_enabled_for(user_id):
        return True
    state = getattr(request, "state", None)
    session = getattr(state, "view_as", None) if state is not None else None
    return bool(session) and session.get("target_user_id") == user_id


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def _band(rating: Optional[int]) -> str:
    if rating is None:
        return "1000-1399"
    if rating < 1000:
        return "<1000"
    if rating < 1400:
        return "1000-1399"
    if rating < 1800:
        return "1400-1799"
    return "1800+"


def _score(result: Any, colour: Any) -> Optional[float]:
    result, colour = str(result or ""), str(colour or "")
    if result == "1/2-1/2":
        return 0.5
    if result in ("1-0", "0-1") and colour in ("white", "black"):
        return 1.0 if (result == "1-0") == (colour == "white") else 0.0
    return None


def _when(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _rating(games_newest_first: Sequence[Mapping[str, Any]]) -> Optional[int]:
    """Median of the three newest game ratings: the window the rating
    resolver's 2026-09-01 bake-off chose (services/rating_resolver.py)."""
    from services.rating_resolver import get_game_user_rating

    found: List[int] = []
    for game in games_newest_first:
        value = get_game_user_rating(dict(game))
        if value:
            found.append(int(value))
        if len(found) == 3:
            break
    return int(statistics.median(found)) if found else None


def _squares(fen: str, san: str) -> Optional[Tuple[str, str]]:
    try:
        board = chess.Board(fen)
        move = board.parse_san(san)
    except (ValueError, AssertionError):
        return None
    return chess.square_name(move.from_square), chess.square_name(move.to_square)


def _idea(san: str) -> str:
    return san.replace("x", "").replace("+", "").replace("#", "")


def instance_kind(fen: str, san: str, best: str) -> Optional[str]:
    """'shot' when the better move was a capture or a check; 'safety' when his
    move left one of his pieces hanging that was not hanging before (or the
    moved piece itself); otherwise 'choice'. None when the move is unreadable."""
    from services.first_steps import is_hanging

    try:
        board = chess.Board(fen)
        move = board.parse_san(san)
    except (ValueError, AssertionError):
        return None
    if best:
        try:
            better = board.parse_san(best)
            if board.is_capture(better) or board.gives_check(better):
                return "shot"
        except (ValueError, AssertionError):
            pass
    me = board.turn
    before = {sq for sq, p in board.piece_map().items() if p.color == me and is_hanging(board, sq)}
    after_board = board.copy(stack=False)
    after_board.push(move)
    after = {sq for sq, p in after_board.piece_map().items() if p.color == me and is_hanging(after_board, sq)}
    if (after - before) or move.to_square in after:
        return "safety"
    return "choice"


def _mate_is_forced(board: chess.Board) -> bool:
    """He has just given check. Is it mate, or mate they cannot stop?

    Board facts, two plies deep and no further: mate now, or every legal
    answer leaves him mating at once. Deeper than that is an engine's job and
    this module does not have one. Written here rather than borrowed because
    student_evidence.king_under_attack answers the other side's question (is
    something aimed at the king of the player to move), and bending it to this
    one would make both harder to read.
    """
    if board.is_checkmate():
        return True
    replies = list(board.legal_moves)
    if not replies:
        return False                  # stalemate: not a shot
    for reply in replies:
        board.push(reply)
        mates = False
        for finish in board.legal_moves:
            board.push(finish)
            mates = board.is_checkmate()
            board.pop()
            if mates:
                break
        board.pop()
        if not mates:
            return False
    return True


def did_well_on(fen: str, san: str, want: str) -> bool:
    """Is this move him DOING the thing he is working on, rather than failing it?

    `instance_kind` above answers "what kind of moment is this", and its
    "safety" means his move LEFT a piece takeable -- it labels the mistake.
    Asking it whether he got something right returns the wrong answer, which
    is how the first version of this read every quiet move as a success.

    So the test here is the inverse, and it has to be non-trivial: "nothing of
    mine is hanging" is true of most moves ever played and is not an
    achievement. What counts:

      safety  something of his WAS takeable before he moved, and after his
              move nothing of his is -- he saw it and dealt with it.
      moved_piece_safe
              the piece he MOVED was takeable where it stood, and is not
              takeable where it lands. This is the objective "can they take
              the piece I just moved" in its own words, and it is NOT the
              same question as `safety`: Mohit flagged a card praising
              2...Nc6 in 1.e4 e5 2.Nf3 as him keeping a piece safe, because
              `safety` was answered by the e5 PAWN being guarded while the
              knight it praised had never been in danger. Measured on that
              position: `safety` counts 6 of the 29 legal moves, this counts
              0 of them, and on a real rescue (his knight on e5 under a d4
              pawn) this still counts every move that steps it to safety.
      king_threat_answered
              something was aimed at his KING before he moved and is not
              after. Also not `safety`, and mismapped for a different reason
              than landing was: `safety` asks about MATERIAL, so a student
              working on "not answering something aimed at him" was being
              praised for guarding a loose pawn with nothing near his king.
              The test is student_evidence.king_under_attack -- in check, or
              his opponent mates in one if he passes -- true before, false
              after. That is the existing primitive, not a second one.
      shot    his move WON something: a capture that still nets material once
              both sides have taken back, or a check that is mate or forces
              it. "A capture or a check" was the first version and it counted
              an even trade as taking the thing that was there -- 225 of 659
              picks over 466 local games (Game Review, 21 Dec), plus 8 that
              lost on the swap and 18 that were checks alone. The caller also
              checks it was the best move.

    Board facts only, using the same `is_hanging` the rest of this module
    uses. No detector, no engine.
    """
    from services.first_steps import is_hanging

    try:
        board = chess.Board(fen)
        move = board.parse_san(san)
    except (ValueError, AssertionError):
        return False

    if want == "shot":
        if board.is_capture(move):
            from services.caption_rules import swap_for_taker

            # Taking is not winning. Game Review counted the picks under this
            # kind over 466 local games: 225 of the 659 were EVEN trades and 8
            # lost material on the swap. swap_for_taker plays the whole swap
            # with legal moves, so a pinned taker and a king that takes are
            # counted properly.
            return swap_for_taker(board, move) > 0
        if not board.gives_check(move):
            return False
        after_board = board.copy(stack=False)
        after_board.push(move)
        # A check that wins nothing is not a shot either -- 18 of those 659
        # were checks alone. Mate, or mate they cannot stop, is.
        return _mate_is_forced(after_board)

    if want == "moved_piece_safe":
        me = board.turn
        if not is_hanging(board, move.from_square):
            return False        # the piece he moved was never in danger
        after_board = board.copy(stack=False)
        after_board.push(move)
        landed = after_board.piece_at(move.to_square)
        return bool(landed and landed.color == me
                    and not is_hanging(after_board, move.to_square))

    if want == "king_threat_answered":
        from services.student_evidence import king_under_attack

        me = board.turn
        if not king_under_attack(board):
            return False        # nothing was aimed at his king
        after_board = board.copy(stack=False)
        after_board.push(move)
        if after_board.is_check():
            if after_board.is_checkmate():
                return True
            # Giving check is not answering anything by itself: a spite check
            # on a weak back rank is blocked or stepped out of, and the mate is
            # still standing. So every answer of theirs has to leave nothing
            # aimed at his king. After their answer it is HIS move again, which
            # is the side king_under_attack reads, so nothing has to be handed
            # back here. (This arm used to return True for any check, which
            # praised exactly the spite check it now refuses.)
            for reply in list(after_board.legal_moves):
                after_board.push(reply)
                still_aimed = king_under_attack(after_board)
                after_board.pop()
                if still_aimed:
                    return False
            return True
        # king_under_attack reads "his king" as the side to move's. After his
        # own move it is their turn, so the move is handed back before asking
        # -- the same step is_hanging takes for "if it were their move".
        after_board.turn = me
        after_board.ep_square = None
        return not king_under_attack(after_board)

    if want == "safety":
        me = board.turn
        before = {sq for sq, p in board.piece_map().items()
                  if p.color == me and is_hanging(board, sq)}
        if not before:
            return False            # nothing was in danger: nothing to praise
        after_board = board.copy(stack=False)
        after_board.push(move)
        after = {sq for sq, p in after_board.piece_map().items()
                 if p.color == me and is_hanging(after_board, sq)}
        return not after

    return False


# --------------------------------------------------------------------------
# Openings
# --------------------------------------------------------------------------
def opening_habits(
    analyses: Iterable[Mapping[str, Any]], band: str
) -> List[Dict[str, Any]]:
    """The costliest opening habits, most expensive first.

    `analyses` are {game_id, rows}; `rows` are the first plies of
    move_evaluations in game order (fen_before, move, cp_loss,
    is_opponent_move, best_move).
    """
    cut = HABIT_CUT_BY_BAND.get(band, HABIT_CUT_BY_BAND["1000-1399"])
    habits: Dict[Tuple[str, str, str], Dict[str, Dict[str, Any]]] = defaultdict(dict)
    for doc in analyses:
        rows = list(doc.get("rows") or [])
        if len(rows) < 2:
            continue
        family = " ".join(str(r.get("move") or "") for r in rows[:2]).strip()
        game_id = doc.get("game_id")
        for row in rows:
            if row.get("is_opponent_move"):
                continue
            cp = row.get("cp_loss")
            fen = row.get("fen_before") or ""
            san = str(row.get("move") or "")
            parts = fen.split()
            if not isinstance(cp, (int, float)) or len(parts) < 6 or not san:
                continue
            try:
                if int(parts[5]) > OPENING_LAST_MOVE:
                    continue
            except ValueError:
                continue
            idea = _idea(san)
            # Castling is never the idea to replace: when castling is
            # expensive, something else was left loose, which is a safety
            # habit and belongs to the safety coaching, not the opening file.
            if idea.startswith("O-O"):
                continue
            key = (parts[1], family, idea)
            # One instance per game: the same idea twice in one game is one game.
            if game_id in habits[key]:
                continue
            best = str(row.get("best_move") or "")
            # A missed shot or a piece left hanging is not opening knowledge.
            if instance_kind(fen, san, best) != "choice":
                continue
            habits[key][game_id] = {
                "cp": min(float(cp), 1000.0),
                "fen": fen,
                "position": " ".join(parts[:4]),
                "san": san,
                "best": best,
                "game_id": game_id,
                "move_number": int(parts[5]),
            }

    found: List[Dict[str, Any]] = []
    for (side, family, idea), by_game in habits.items():
        # One habit = one lesson: the same better move every time. Measured
        # 2026-11-16 on the 67 live plans: 26 of 27 opening steps grouped
        # positions whose better moves all differed (one even had his move as
        # the best), so "You play Be2 there. Better is Ne5" was true in one
        # game of three. Instances are kept only when they share the most
        # common better move (same from and to square) and that move is not
        # the one he played.
        better_of: Dict[str, Optional[Tuple[str, str]]] = {}
        for gid, inst in by_game.items():
            mv = _squares(inst["fen"], inst["best"]) if inst["best"] and inst["best"] != inst["san"] else None
            better_of[gid] = mv
        counts: Dict[Tuple[str, str], int] = defaultdict(int)
        for mv in better_of.values():
            if mv:
                counts[mv] += 1
        if not counts:
            continue
        common = max(counts, key=counts.get)
        instances = [inst for gid, inst in by_game.items() if better_of[gid] == common]
        if len(instances) < HABIT_MIN_GAMES:
            continue
        average = statistics.mean(i["cp"] for i in instances)
        if average < cut:
            continue
        # The clearest picture of the cost: the instance that cost most and
        # whose better move is legal on its board.
        example = None
        for inst in sorted(instances, key=lambda i: -i["cp"]):
            played = _squares(inst["fen"], inst["san"])
            better = _squares(inst["fen"], inst["best"]) if inst["best"] else None
            if played and better and inst["best"] != inst["san"]:
                example = (inst, played, better)
                break
        if example is None:
            continue
        inst, played, better = example
        colour = "white" if side == "w" else "black"
        found.append(
            {
                "side": colour,
                "line": family,
                "idea": idea,
                "san": inst["san"],
                "fen": inst["fen"],
                "played_from": played[0],
                "played_to": played[1],
                "better_san": inst["best"],
                "better_from": better[0],
                "better_to": better[1],
                "game_id": inst["game_id"],
                "review_url": f"/game/{inst['game_id']}?move={inst['move_number']}",
                "headline": (
                    f"As {colour.capitalize()}, you keep playing this move early, "
                    "and it keeps costing you."
                ),
                "detail": "Here is the clearest time it went wrong, and the better move.",
                # For review and tests. Never rendered.
                "measured": {
                    "games": len(instances),
                    "positions": len({i["position"] for i in instances}),
                    "average_cp": round(average, 1),
                    "band_cut_cp": cut,
                    "example_cp": inst["cp"],
                    "game_ids": [i["game_id"] for i in instances],
                    "instances": [{"game_id": i["game_id"], "move_number": i["move_number"], "fen": i["fen"]}
                                  for i in sorted(instances, key=lambda i: -i["cp"])[:5]],
                },
                "_rank": len(instances) * average,
            }
        )
    found.sort(key=lambda h: -h["_rank"])
    for habit in found:
        habit.pop("_rank", None)
    return found[:HABITS_SHOWN]


# --------------------------------------------------------------------------
# Traps
# --------------------------------------------------------------------------
_TRAP_ROLES: Optional[Dict[str, Dict[str, Any]]] = None


def trap_roles() -> Dict[str, Dict[str, Any]]:
    """Each trap with the side it wins for, decided by Stockfish (depth 18,
    eval after the setup vs after the trap line, 150+). Traps the engine could
    not decide, and opening-plan lessons, are left out."""
    global _TRAP_ROLES
    if _TRAP_ROLES is None:
        try:
            raw = json.loads(TRAP_ROLES_PATH.read_text(encoding="utf-8")).get("traps") or {}
        except (OSError, ValueError):
            logger.warning("trap roles file missing: %s", TRAP_ROLES_PATH)
            raw = {}
        _TRAP_ROLES = {k: v for k, v in raw.items()
                       if v.get("setter") in ("white", "black") and v.get("lesson_kind") != "opening_plan"
                       and v.get("setup_san")}
    return _TRAP_ROLES


def _practice_link(practice_key: Optional[str]) -> Optional[str]:
    """A trap lesson exists only for keys the trick library knows."""
    if not practice_key:
        return None
    try:
        from trick_library_service import TRAPS_DATABASE
    except Exception:  # pragma: no cover - library import trouble: no link
        return None
    return f"/play-with-coach?trap={practice_key}" if practice_key in TRAPS_DATABASE else None


TRAP_SCHOOL_PATH = TRAP_ROLES_PATH.parent / "trap_school.json"
_TRAP_SCHOOL_KEYS: Optional[set] = None

TRAP_WORDS = {
    "caught": ("This trap has caught you.", "Learn the line, so you see it coming next time."),
    "waiting": ("This trap was waiting for you, and your opponent missed it.",
                "Next time they may not. Learn the line."),
    "could_set": ("You could have set this trap.", "Your games reach the position. Learn the line and set it."),
    "sprang": ("You sprang this trap. Well played.", "It keeps working, so keep it in your games."),
}


def trap_slug(key: str) -> str:
    """The trap school's address for a trap key ("italian-game#0" -> "italian-game-0")."""
    return key.replace("#", "-")


def _school_keys() -> set:
    global _TRAP_SCHOOL_KEYS
    if _TRAP_SCHOOL_KEYS is None:
        try:
            from services.trap_school import traps as school_traps
            _TRAP_SCHOOL_KEYS = {t["key"] for t in school_traps()}
        except (OSError, ValueError):
            _TRAP_SCHOOL_KEYS = set()
    return _TRAP_SCHOOL_KEYS


def trap_record(fires: Iterable[Mapping[str, Any]], practice_keys: Mapping[str, str]) -> Dict[str, List[Dict[str, Any]]]:
    """His traps, in four cases, from the analysis worker's stored trap scan.

    ONE source: `game_analyses.trap_fires`, written for every analysed game by
    services/trap_scanner.py (2026-11-12 census: 532 games). An earlier version
    of this file re-scanned PGNs itself and found traps for 5 of 78 players.
    The scanner's setter/victim role comes from move-count parity, which is
    wrong on some traps, so the side is the engine's (trap_roles_verified.json).
    "Sprang" and "caught" need the whole line (`full_sprung`), not its first move.

    `fires`: {game_id, user_color, fire}, newest game first.
    """
    by_name = {t.get("name"): (k, t) for k, t in trap_roles().items()}
    tally: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    for f in fires or ():
        fire = f.get("fire") or {}
        hit = by_name.get(fire.get("trap_name"))
        colour = f.get("user_color")
        if not hit or colour not in ("white", "black"):
            continue
        key, trap = hit
        # Every case shows the trap's line with "Learn the line": a trap
        # quarantined in traps.json (it teaches a losing move) is not shown.
        from services.trap_school import is_publishable
        if not is_publishable(key.split("#")[0], trap.get("name") or ""):
            continue
        full = bool(fire.get("full_sprung"))
        if trap["setter"] == colour:
            case = "sprang" if full else "could_set"
        else:
            case = "caught" if full else "waiting"
        if f.get("game_id") not in tally[(case, key)]:
            tally[(case, key)].append(f.get("game_id"))

    out: Dict[str, List[Dict[str, Any]]] = {case: [] for case in TRAP_WORDS}
    for (case, key), games in tally.items():
        trap = trap_roles()[key]
        setter = trap["setter"]
        side = setter if case in ("sprang", "could_set") else ("black" if setter == "white" else "white")
        headline, detail = TRAP_WORDS[case]
        out[case].append({
            "key": key, "name": trap.get("name"), "side": side,
            "setup_san": trap["setup_san"], "trap_line_san": trap.get("trap_line_san") or [],
            "setup_fen": trap.get("setup_fen"),
            "school_url": f"/learn/traps/{trap_slug(key)}" if key in _school_keys() else None,
            "practice_url": _practice_link(practice_keys.get(key)),
            "headline": headline, "detail": detail,
            "game_id": games[0],
            "measured": {"games": len(games)},
        })
    for rows in out.values():
        rows.sort(key=lambda r: -r["measured"]["games"])
        del rows[TRAPS_SHOWN:]
    return out


def _practice_keys() -> Dict[str, str]:
    try:
        raw = json.loads((TRAP_ROLES_PATH.parent / "traps.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: Dict[str, str] = {}
    for family, recs in raw.items():
        recs = recs if isinstance(recs, list) else [recs]
        for i, r in enumerate(recs):
            if r.get("practice_key"):
                out[f"{family}#{i}"] = r["practice_key"]
    return out


# --------------------------------------------------------------------------
# The last game
# --------------------------------------------------------------------------
def last_game_read(game: Optional[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]],
                   habits: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The newest analysed game's deciding move, and whether it is one of his
    opening habits. `rows` are that game's move_evaluations."""
    if not game:
        return None
    own = [r for r in rows if not r.get("is_opponent_move") and isinstance(r.get("cp_loss"), (int, float))
           and r.get("fen_before") and r.get("move")]
    family = " ".join(str(r.get("move") or "") for r in rows[:2]).strip()
    base = {"game_id": game.get("game_id"), "user_color": game.get("user_color"),
            "result": _score(game.get("result"), game.get("user_color")),
            "played_at": game.get("played_at_utc")}
    worst = max(own, key=lambda r: r["cp_loss"], default=None)
    if worst is None or worst["cp_loss"] < DECIDING_CP:
        return {**base, "clean": True, "headline": "No single move decided your last game.",
                "detail": "Nothing big to fix from it."}
    fen, san, best = worst["fen_before"], str(worst["move"]), str(worst.get("best_move") or "")
    played = _squares(fen, san)
    better = _squares(fen, best) if best and best != san else None
    if not played:
        return {**base, "clean": True, "headline": "No single move decided your last game.",
                "detail": "Nothing big to fix from it."}
    side = fen.split()[1]
    try:
        move_number = int(fen.split()[5])
    except (IndexError, ValueError):
        move_number = None
    repeat = None
    if move_number is not None and move_number <= OPENING_LAST_MOVE:
        colour = "white" if side == "w" else "black"
        for h in habits:
            if h["side"] == colour and h["line"] == family and h["idea"] == _idea(san):
                repeat = {"line": h["line"], "idea": h["idea"],
                          "words": "You have played this move in this opening before, and it cost you then too."}
                break
    return {
        **base,
        "clean": False,
        "fen": fen,
        "san": san,
        "better_san": best if better else None,
        "played_from": played[0], "played_to": played[1],
        "better_from": better[0] if better else None, "better_to": better[1] if better else None,
        "move_number": move_number,
        "review_url": f"/game/{game.get('game_id')}" + (f"?move={move_number}" if move_number else ""),
        "headline": "One move decided your last game.",
        "repeat": repeat,
        "measured": {"cp_loss": worst["cp_loss"]},
    }


# --------------------------------------------------------------------------
# Sittings
# --------------------------------------------------------------------------
def _sitting_slots(games_oldest_first: Sequence[Mapping[str, Any]]) -> List[Tuple[int, float]]:
    """(index in its sitting, score) per finished game, oldest first."""
    slots: List[Tuple[int, float]] = []
    previous: Optional[datetime] = None
    index = 0
    for game in games_oldest_first:
        started = _when(game.get("played_at_utc"))
        score = _score(game.get("result"), game.get("user_color"))
        if started is None or score is None:
            continue
        if previous is not None and (started - previous) <= timedelta(minutes=SITTING_GAP_MIN):
            index += 1
        else:
            index = 1
        previous = started
        slots.append((index, score))
    return slots


def sitting_finding(games_oldest_first: Sequence[Mapping[str, Any]], seed: str) -> Dict[str, Any]:
    """Does a long sitting cost THIS player, beyond chance?"""
    slots = _sitting_slots(games_oldest_first)
    early = [s for i, s in slots if i < SITTING_LATE_FROM]
    late = [s for i, s in slots if i >= SITTING_LATE_FROM]
    result: Dict[str, Any] = {
        "proven": False,
        "measured": {"early_games": len(early), "late_games": len(late)},
    }
    if len(early) < SITTING_MIN_GAMES_EACH_SIDE or len(late) < SITTING_MIN_GAMES_EACH_SIDE:
        result["measured"]["why_not"] = "not enough games on both sides"
        return result
    drop = statistics.mean(early) - statistics.mean(late)
    scores = [s for _, s in slots]
    is_late = [i >= SITTING_LATE_FROM for i, _ in slots]
    rng = random.Random(f"sitting:{seed}")
    null: List[float] = []
    for _ in range(SITTING_PERMUTATIONS):
        shuffled = scores[:]
        rng.shuffle(shuffled)
        e = [s for s, late_slot in zip(shuffled, is_late) if not late_slot]
        l = [s for s, late_slot in zip(shuffled, is_late) if late_slot]
        null.append(statistics.mean(e) - statistics.mean(l))
    null.sort()
    p95 = null[int(len(null) * 0.95) - 1]
    result["measured"].update(
        {
            "early_score": round(statistics.mean(early), 3),
            "late_score": round(statistics.mean(late), 3),
            "drop": round(drop, 3),
            "chance_p95": round(p95, 3),
        }
    )
    result["proven"] = drop > 0 and drop > p95
    return result


def sitting_now(
    finding: Mapping[str, Any],
    recent_games_newest_first: Sequence[Mapping[str, Any]],
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """The sitting lines for this moment. Computed when the page asks, from a
    small indexed read of his latest game start times."""
    if not finding.get("proven"):
        return {"show": False}
    now = now or datetime.now(timezone.utc)
    starts = [t for t in (_when(g.get("played_at_utc")) for g in recent_games_newest_first) if t]
    length = 0
    if starts and now - starts[0] <= timedelta(minutes=SITTING_ACTIVE_WITHIN_MIN):
        length = 1
        for newer, older in zip(starts, starts[1:]):
            if newer - older <= timedelta(minutes=SITTING_GAP_MIN):
                length += 1
            else:
                break
    if length >= SITTING_LATE_FROM - 1:
        # Six games in, the next one is where his results drop.
        return {
            "show": True,
            "live": True,
            "headline": "You've played a long sitting today.",
            "detail": "Your games go worse late in a long sitting. This is a good place to stop.",
        }
    return {
        "show": True,
        "live": False,
        "headline": "Long sittings cost you.",
        "detail": "Your games go worse after many in a row. Take a break before that point.",
    }


# --------------------------------------------------------------------------
# Play positions
# --------------------------------------------------------------------------
def play_positions(openings: Sequence[Mapping[str, Any]], last_game: Optional[Mapping[str, Any]],
                   habit: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Positions from his own games to spar from, with the side he played."""
    out: List[Dict[str, Any]] = []
    seen = set()

    def add(fen: Optional[str], colour: Optional[str], title: str, detail: str, game_id: Any) -> None:
        if not fen or colour not in ("white", "black"):
            return
        position = " ".join(fen.split()[:4])
        if position in seen:
            return
        try:
            board = chess.Board(fen)
        except ValueError:
            return
        # He must be the side to move, and the game must not be over.
        if (board.turn == chess.WHITE) != (colour == "white") or board.is_game_over():
            return
        seen.add(position)
        out.append({"fen": fen, "user_color": colour, "title": title, "detail": detail,
                    "source_game_id": game_id})

    if last_game and not last_game.get("clean"):
        add(last_game.get("fen"), last_game.get("user_color"), "Your last game, from the move that decided it",
            "Play it again from here and find a better way.", last_game.get("game_id"))
    for h in openings:
        add(h.get("fen"), h.get("side"), f"Your opening as {str(h.get('side')).capitalize()}",
            "The position where your habit costs you. Play it the better way.", h.get("game_id"))
    for m in (habit or {}).get("moments") or []:
        add(m.get("fen_before"), m.get("color"), f"A moment from your games: {str(habit.get('label') or '').lower()}",
            "Play on from the position where it happened.", m.get("game_id"))
    return out[:PLAY_POSITIONS_SHOWN]


# --------------------------------------------------------------------------
# Building the file
# --------------------------------------------------------------------------
def _game_key(game: Mapping[str, Any]) -> str:
    """The same game imported twice has two game_ids but one platform game.

    The PGN's Site tag is the reliable key: the 2026-11-11 duplicates of
    user_65360395020a share it while their platform_game_id and url differ
    or are missing."""
    pgn = game.get("pgn") or ""
    # Chess.com puts the constant "Chess.com" in Site and the game's address
    # in Link; Lichess puts the address in Site. Only a real address is a key.
    for marker in ('[Link "', '[Site "'):
        start = pgn.find(marker)
        if start >= 0:
            end = pgn.find('"', start + len(marker))
            value = pgn[start + len(marker):end].strip()
            if value.startswith("http"):
                return value.rstrip("/")
    platform_id = game.get("platform_game_id")
    if platform_id:
        return f"{game.get('platform')}:{platform_id}"
    url = game.get("url")
    if url:
        return str(url).rstrip("/")
    return str(game.get("game_id"))



def _shows_the_habit(habit: Mapping[str, Any], moment: Mapping[str, Any]) -> bool:
    """Whether a stored moment may be told as an instance of the habit.

    The coach reads it as "a real instance from his own game: he played
    Qa4". For the king-attack habit that sentence says his king was under
    attack, so the board has to show it (student_evidence.king_under_attack,
    the check the chat's own examples use). Cohort check, 17 Dec: G-S09-26
    36...Qa4, stored ignored_king_attack, had nothing aimed at his king, and
    the chat still named it as an instance of the habit.
    The other habits' moments are told as they are."""
    if habit.get("kind") != "king_attack":
        return True
    from services.student_evidence import king_under_attack

    try:
        return king_under_attack(chess.Board(moment["fen_before"]))
    except (KeyError, TypeError, ValueError):
        return False

def dedupe_games(games: Sequence[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """Keep the first copy of each platform game. Duplicate imports exist in
    prod (two records of one game); counted twice they look like two games
    played seconds apart and inflate every sitting they fall in."""
    seen = set()
    kept = []
    for game in games:
        key = _game_key(game)
        if key in seen:
            continue
        seen.add(key)
        kept.append(game)
    return kept


def cp_ranked(games: Mapping[str, Mapping[str, Any]], observations: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    from services import coach_plan_service as cp
    return cp.rank_problems(games, observations)


def deciding_moves(rows: Sequence[Mapping[str, Any]], games: Mapping[str, Mapping[str, Any]],
                   window: set) -> List[Dict[str, Any]]:
    """Per lost or drawn game in the window, his costliest move (DECIDING_CP+)."""
    out = []
    for doc in rows:
        gid = doc.get("game_id")
        if gid not in window or (games.get(gid) or {}).get("outcome") not in ("loss", "draw"):
            continue
        own = [m for m in doc.get("m") or [] if not m.get("o") and isinstance(m.get("c"), (int, float)) and m.get("f")]
        worst = max(own, key=lambda m: m["c"], default=None)
        if worst and worst["c"] >= DECIDING_CP:
            out.append({"fen": worst["f"], "move_number": worst.get("n") or 0, "cp": worst["c"], "game_id": gid})
    return out


def coach_lines(
    games_newest_first: Sequence[Mapping[str, Any]],
    last_rows: Sequence[Mapping[str, Any]] = (),
    skipped: Sequence[Mapping[str, Any]] = (),
    slips_per_game: Optional[Mapping[str, Tuple[int, int]]] = None,
) -> Dict[str, Any]:
    """How he played as a person in his last analysed game, and which clock to
    play (docs/home_behaviour_and_clock_scope.md). The one function behind both
    the player file and the Home of every other player (home_lines)."""
    games = dedupe_games(games_newest_first)
    analysed = [g for g in games if g.get("is_analyzed")]
    return {
        "behaviour": pa.behaviour_line(analysed[0] if analysed else None, last_rows),
        "clock_advice": pa.clock_advice(
            pa.clock_rows(games, skipped),
            pa.slips_from(slips_per_game) if slips_per_game is not None else None,
        ),
    }


def build_file(
    user_id: str,
    games_newest_first: Sequence[Mapping[str, Any]],
    analyses: Iterable[Mapping[str, Any]],
    observations: Sequence[Mapping[str, Any]] = (),
    last_rows: Sequence[Mapping[str, Any]] = (),
    previous: Optional[Mapping[str, Any]] = None,
    fires: Sequence[Mapping[str, Any]] = (),
    deciding_rows: Sequence[Mapping[str, Any]] = (),
    moments_fn: Optional[Callable[[Dict[str, Any], Dict[str, Dict[str, Any]]], List[Dict[str, Any]]]] = None,
    now: Optional[datetime] = None,
    skipped: Sequence[Mapping[str, Any]] = (),
    slips_per_game: Optional[Mapping[str, Tuple[int, int]]] = None,
    reliability: Optional[Mapping[str, Mapping[str, Any]]] = None,
    behaviour: Optional[Mapping[str, Mapping[str, Any]]] = None,
    axes: Optional[Mapping[str, Mapping[str, Any]]] = None,
    focus: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Pure: everything is read by the caller. `moments_fn(habit, games_by_id)`
    builds the habit's board moments with the engine (None in tests)."""
    games_newest_first = dedupe_games(games_newest_first)
    kept_ids = {g.get("game_id") for g in games_newest_first}
    rating = _rating(games_newest_first)
    band = _band(rating)
    analyses = [a for a in analyses if a.get("game_id") in kept_ids]
    # `analyses` carry the opening window (OPENING_GAMES, lifetime); `analysed`
    # is the current-behaviour window (BEHAVIOUR_GAMES) that habit, progress
    # and the ranked problems are taken from. Two windows, not one.
    analysed = [g for g in games_newest_first if g.get("is_analyzed")][:BEHAVIOUR_GAMES]
    analysed_ids = [g["game_id"] for g in analysed]
    by_id = {g["game_id"]: g for g in games_newest_first}

    openings = opening_habits(analyses, band)
    traps = trap_record(fires, _practice_keys())
    last = last_game_read(analysed[0] if analysed else None, last_rows, openings)

    observations = [o for o in observations if o.get("game_id") in set(analysed_ids)]
    gmap = pch.games_map(analysed)
    habit = pch.choose_habit(analysed_ids, gmap, observations, (previous or {}).get("habit"), now=now,
                             focus=focus)
    habit_check = None
    if habit:
        evidence = habit.pop("_evidence", [])
        cached = {m.get("key"): m for m in ((previous or {}).get("habit") or {}).get("moments") or []}
        moments: List[Dict[str, Any]] = []
        if moments_fn and evidence:
            games_with_pgn = {gid: {**gmap[gid], "pgn": by_id[gid].get("pgn") or ""} for gid in gmap}
            try:
                moments = moments_fn({"evidence": evidence, "cached": cached}, games_with_pgn)
            except Exception:
                logger.exception("habit moments failed for %s", user_id)
                moments = list(cached.values())
        habit["moments"] = moments[:pch.HABIT_MOMENTS]
        habit_check = pch.habit_check(habit, analysed_ids, gmap, observations)

    progress = pch.progress(analysed_ids, gmap, observations)
    sitting = sitting_finding(list(reversed(list(games_newest_first))), seed=user_id)
    window = analysed_ids[:pch.HABIT_GAMES]
    window_set = set(window)
    ranked = cp_ranked({gid: gmap[gid] for gid in window if gid in gmap},
                       [o for o in observations if o.get("game_id") in window_set])
    plan = ppl.build_plan(
        habit=habit, ranked=ranked, openings=openings, sitting=sitting, progress=progress, games=gmap,
        deciding=deciding_moves(deciding_rows, gmap, window_set), habit_check=habit_check,
        newest_game_id=analysed_ids[0] if analysed_ids else None, observations=observations,
        analysed_games=len(analysed_ids), window=window,
        # His whole record, not the 60-game window these observations hold.
        reliability=reliability,
        behaviour=behaviour,
    )
    return {
        "user_id": user_id,
        "schema_version": SCHEMA_VERSION,
        "built_at": now or datetime.now(timezone.utc),
        "rating": rating,
        "band": band,
        "last_game": last,
        "openings": openings,
        "traps": traps,
        "habit": habit,
        "habit_check": habit_check,
        "progress": progress,
        "plan": plan,
        "play_positions": play_positions(openings, last, habit),
        "sitting": sitting,
        # Tracked behaviour: a rate out of chances per axis, over the rate
        # window. Mohit, 2026-11-27: "chess is also focus and behavioral
        # tactics, so that's what we want to track." Recorded for every
        # player the coach file is built for; surfacing it to a PARENT or
        # COACH is the academy half of section 4 and is not built.
        "behaviour_axes": dict(axes or {}),
        **coach_lines(games_newest_first, last_rows, skipped, slips_per_game),
        "source": {
            "games": len(games_newest_first),
            "analysed_games_read": len(analyses),
            "observations_read": len(observations),
        },
    }


# --------------------------------------------------------------------------
# Reading and writing
# --------------------------------------------------------------------------
# `opening` too: is_variant_game reads the pgn OR the opening label ("Racing
# Kings - None"), and the label is the one a game without a variant header has.
_GAME_FIELDS = {"_id": 0, "game_id": 1, "played_at_utc": 1, "result": 1, "user_color": 1,
                "is_analyzed": 1, "user_rating": 1, "user_rating_at_time": 1, "opening": 1,
                "white_rating": 1, "black_rating": 1, "pgn": 1, "platform": 1,
                "platform_game_id": 1, "url": 1, "termination": 1, "game_outcome": 1,
                "rated": 1}

# What the student is officially working on (services/focus_bridge.py owns it).
FOCUS_COLLECTION = "user_active_focus"
_FOCUS_FILTER = {"status": "active", "$or": [{"type": {"$exists": False}}, {"type": "weakness"}]}
_FOCUS_FIELDS = {"_id": 0, "topic_key": 1, "detector_quality_id": 1}

_OBS_FILTER_OR = [{"missed_pattern": {"$ne": None}}, {"development_decision": "missed"}]
_OBS_FIELDS = {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1, "fen_before": 1, "move_uci": 1,
               "missed_pattern": 1, "subtype": 1, "eval_before": 1, "time_spent_seconds": 1,
               "development_decision": 1,
               # cognitive_gap_subtypes.king_label_is_backed reads it.
               "deriver_identity.dependencies.cognitive_gap_subtypes": 1}


# Detector verdicts that record an opportunity count. Each carries
# quality_id + eligible + fires, so they can answer "how often did he face
# this decision, and how often did it go wrong". `missed_pattern` cannot:
# it is set only when he missed, giving a numerator with no denominator.
RELIABILITY_FIELDS = ["destination_safety_exact", "piece_safety_decision",
                      "development_decision", "decision_register"]


def _reliability_pipeline(user_id: str, game_ids: Sequence[str]) -> List[Dict[str, Any]]:
    """Opportunity exists vs opportunity taken, over his last ten games.

    Mohit's rule, 2026-11-27: a rate, not a count. At or above 25% he drills;
    below it the error is real but the answer is a circumstance, so the
    behavioural reading is owed instead.

    Ten games is enough for THIS question because the effect is large --
    measured across 65 users, a ten-game window holds a median of 44
    piece-safety opportunities, so the bar is about eleven fires against about
    three for a typical player. It is NOT enough to prove a habit has gone;
    see player_coach_habit.change_state, where twenty games cannot clear a
    one-sided p<0.10 for any habit rarer than about one game in nine.
    """
    return [
        {"$match": {"user_id": user_id, "game_id": {"$in": list(game_ids)}}},
        {"$project": {"d": [f"${f}" for f in RELIABILITY_FIELDS]}},
        {"$unwind": "$d"},
        {"$match": {"d.quality_id": {"$ne": None}, "d.eligible": True}},
        {"$group": {"_id": "$d.quality_id",
                    "eligible": {"$sum": 1},
                    "fired": {"$sum": {"$cond": [{"$eq": ["$d.fires", True]}, 1, 0]}}}},
    ]


# The behavioural reading needs EVERY one of his moves in the window, not
# just the errors: "unravelling" is about the move BEFORE the error, and
# _OBS_FILTER_OR keeps only rows that already went wrong. It also needs
# time_left_seconds and cp_loss, which _OBS_FIELDS does not carry.
_AXIS_PAIR_FIELDS = ["ignored_opponent_threat", "responded_to_threat",
                     "missed_opponent_blunder", "punished_opponent_blunder"]
_BEHAVIOUR_FIELDS = {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1,
                     "cp_loss": 1, "time_left_seconds": 1,
                     # pbr.lost_to_a_standing_threat checks these on the board
                     "fen_before": 1, "move_uci": 1, "opponent_previous.move_san": 1,
                     **{f: 1 for f in RELIABILITY_FIELDS},
                     **{f: 1 for f in _AXIS_PAIR_FIELDS}}


def _behaviour_query(user_id: str, game_ids: Sequence[str]) -> Dict[str, Any]:
    return {"user_id": user_id, "game_id": {"$in": list(game_ids)}}


def behaviour_axes(rows: Sequence[Mapping[str, Any]],
                   game_order: Optional[Sequence[str]] = None,
                   band: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Tracked behaviour: a rate out of chances per axis, each over its own
    window and compared against players at his own level.

    Mohit, 2026-11-27: "chess is also focus and behavioral tactics, so that's
    what we want to track." `game_order` is his games newest first; each axis
    takes the games it needs from the front of it (ten, or twenty for
    punishing mistakes, which offers too few chances in ten to speak at all).
    `band` is his rating band, without which the rates are reported but do
    not judge. See player_behaviour_reading.PEER_RATES.
    """
    from services import player_behaviour_reading as pbr

    return pbr.axis_rates(list(rows), game_order=game_order, band=band)


def axis_window_games() -> int:
    """The widest window any axis needs, so one read covers them all."""
    from services import player_behaviour_reading as pbr

    return max([pbr.window_games(k) for k in pbr.PEER_RATES] or [10])


def behaviour_readings(rows: Iterable[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """quality_id -> why those errors happened, over the rate window.

    Mohit's rule: under the drill bar the player is owed a circumstance. See
    services/player_behaviour_reading.py for what earned a place and what the
    data refused (moving fast is protective, tilt is dead, board region is
    dead), and for the ceiling: about half of these errors have no
    explanation we can stand behind, and that stays visible.
    """
    from services import player_behaviour_reading as pbr

    by_game: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows:
        by_game.setdefault(row.get("game_id"), []).append(row)
    for game_rows in by_game.values():
        game_rows.sort(key=lambda r: r.get("ply") or 0)

    fired_by_qid: Dict[str, List[tuple]] = {}
    for game_rows in by_game.values():
        for row in game_rows:
            for field in RELIABILITY_FIELDS:
                verdict = row.get(field)
                if not isinstance(verdict, Mapping):
                    continue
                qid = verdict.get("quality_id")
                if qid and verdict.get("fires"):
                    fired_by_qid.setdefault(str(qid), []).append(
                        (row.get("game_id"), row.get("ply")))

    out: Dict[str, Dict[str, Any]] = {}
    for qid, keys in fired_by_qid.items():
        got = pbr.reading(by_game, keys)
        if got:
            out[qid] = got
    return out


def reliability_from_rows(rows: Iterable[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Aggregation output -> the shape player_coach_plan.already_reliable reads."""
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        qid, elig, fired = r.get("_id"), int(r.get("eligible") or 0), int(r.get("fired") or 0)
        if not qid or elig <= 0:
            continue
        out[str(qid)] = {"eligible": elig, "fired": fired, "error_rate": fired / elig}
    return out


def _analysis_pipeline(game_ids: List[str]) -> List[Dict[str, Any]]:
    return [
        {"$match": {"game_id": {"$in": game_ids}}},
        {"$project": {"_id": 0, "game_id": 1, "rows": {"$map": {
            "input": {"$slice": [{"$ifNull": ["$stockfish_analysis.move_evaluations", []]}, PLIES_READ]},
            "as": "m",
            "in": {"fen_before": "$$m.fen_before", "move": "$$m.move", "cp_loss": "$$m.cp_loss",
                   "is_opponent_move": "$$m.is_opponent_move", "best_move": "$$m.best_move"},
        }}}},
    ]


def _deciding_pipeline(game_ids: List[str]) -> List[Dict[str, Any]]:
    return [
        {"$match": {"game_id": {"$in": game_ids}}},
        {"$project": {"_id": 0, "game_id": 1, "m": {"$map": {
            "input": {"$ifNull": ["$stockfish_analysis.move_evaluations", []]}, "as": "x",
            "in": {"o": "$$x.is_opponent_move", "c": "$$x.cp_loss", "f": "$$x.fen_before", "n": "$$x.move_number"},
        }}}},
    ]


def _last_rows_pipeline(game_id: str) -> List[Dict[str, Any]]:
    return [
        {"$match": {"game_id": game_id}},
        {"$limit": 1},
        {"$project": {"_id": 0, "rows": {"$map": {
            "input": {"$ifNull": ["$stockfish_analysis.move_evaluations", []]},
            "as": "m",
            "in": {"fen_before": "$$m.fen_before", "move": "$$m.move", "cp_loss": "$$m.cp_loss",
                   "is_opponent_move": "$$m.is_opponent_move", "best_move": "$$m.best_move",
                   "eval_before": "$$m.eval_before", "evaluation": "$$m.evaluation",
                   "move_number": "$$m.move_number"},
        }}}},
    ]


def _fires(games: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Stored trap fires as {game_id, user_color, fire}, newest game first.
    Duplicate imports of one game count once (dedupe_games)."""
    kept = dedupe_games(games)
    order = {g["game_id"]: i for i, g in enumerate(kept)}
    colour = {g["game_id"]: g.get("user_color") for g in kept}
    out = []
    for r in sorted((r for r in rows if r.get("game_id") in order), key=lambda r: order[r["game_id"]]):
        for fire in r.get("trap_fires") or []:
            out.append({"game_id": r["game_id"], "user_color": colour[r["game_id"]], "fire": fire})
    return out


# The stored engine line after each of his moves, for the old king rows only.
_KING_LINE_FIELDS = {"_id": 0, "game_id": 1,
                     "stockfish_analysis.move_evaluations.move_number": 1,
                     "stockfish_analysis.move_evaluations.move_uci": 1,
                     "stockfish_analysis.move_evaluations.pv_after_played": 1}


def _old_king_game_ids(observations: Sequence[Mapping[str, Any]]) -> List[str]:
    from services.cognitive_gap_subtypes import king_label_is_backed

    return sorted({o["game_id"] for o in observations if not king_label_is_backed(dict(o))})


def _king_lines(docs: Iterable[Mapping[str, Any]]) -> Dict[tuple, Any]:
    out: Dict[tuple, Any] = {}
    for doc in docs:
        for m in (doc.get("stockfish_analysis") or {}).get("move_evaluations") or []:
            out[(doc.get("game_id"), m.get("move_number"), m.get("move_uci"))] = m.get("pv_after_played")
    return out


def recheck_old_king_rows_sync(db, observations: List[Dict[str, Any]]) -> int:
    """Old ignored_king_attack rows count only if today's rule, run on their own
    stored engine line, still finds the king attacked
    (cognitive_gap_subtypes.recheck_unbacked_king_rows). Background build only:
    it reads move_evaluations of the few games that hold such a row."""
    from services.cognitive_gap_subtypes import recheck_unbacked_king_rows

    ids = _old_king_game_ids(observations)
    if not ids:
        return 0
    return recheck_unbacked_king_rows(
        observations, _king_lines(db.game_analyses.find({"game_id": {"$in": ids}}, _KING_LINE_FIELDS)))


async def recheck_old_king_rows(db, observations: List[Dict[str, Any]]) -> int:
    from services.cognitive_gap_subtypes import recheck_unbacked_king_rows

    ids = _old_king_game_ids(observations)
    if not ids:
        return 0
    docs = await db.game_analyses.find({"game_id": {"$in": ids}}, _KING_LINE_FIELDS).to_list(None)
    return recheck_unbacked_king_rows(observations, _king_lines(docs))


def _mark_development(observations: List[Dict[str, Any]], dev_rows: Sequence[Mapping[str, Any]]) -> None:
    """Lock A1 of the coach plan: development counts only for a player whose
    development rate over his last 80 analysed games passed the cut-off."""
    from services import coach_plan_service as cp

    if cp.development_rate(dev_rows)["eligible"]:
        for o in observations:
            o["_development_eligible"] = True


def engine_moments(job: Mapping[str, Any], games: Mapping[str, Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Runs in a worker thread (or the worker itself): one engine for the few
    moments of one player. Same builder as the academy plan."""
    import chess.engine
    from config import STOCKFISH_PATH
    from services import coach_plan_service as cp

    out: List[Dict[str, Any]] = []
    engine = None
    try:
        for o in job.get("evidence") or []:
            key = cp.moment_key(o)
            if key in (job.get("cached") or {}):
                out.append(job["cached"][key])
            else:
                game = games.get(o["game_id"])
                if not game:
                    continue
                if engine is None:
                    engine = chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH)
                m = cp.build_moment(o, game, engine)
                if not m:
                    continue
                out.append({**cp.public_moment(m), "game_id": o["game_id"],
                            "move_number": o.get("move_number")})
            if len(out) >= pch.HABIT_MOMENTS:
                break
    finally:
        if engine is not None:
            engine.quit()
    return out


def _store_fields(doc: Mapping[str, Any]) -> Dict[str, Any]:
    return dict(doc)


_SKIPPED_FIELDS = {"_id": 0, "base_seconds": 1, "increment_seconds": 1, "result": 1, "ending": 1,
                   "rated": 1, "played_at_utc": 1}
_SLIP_FIELDS = {"_id": 0, "game_id": 1, "cp_loss": 1, "eval_before": 1}


def _slips_per_game(observations: Iterable[Mapping[str, Any]]) -> Dict[str, Tuple[int, int]]:
    out: Dict[str, List[int]] = {}
    for o in observations:
        row = out.setdefault(o["game_id"], [0, 0])
        row[1] += 1
        if pa.is_slip(o.get("cp_loss"), o.get("eval_before")):
            row[0] += 1
    return {gid: (s, m) for gid, (s, m) in out.items()}


def build_and_store_sync(db, user_id: str) -> Dict[str, Any]:
    games = without_variants(db.games.find({"user_id": user_id}, _GAME_FIELDS)
                             .sort("played_at_utc", -1).limit(SITTING_GAMES_READ))
    all_analysed = [g["game_id"] for g in dedupe_games(games) if g.get("is_analyzed")]
    # Two windows. `opening_ids` is the lifetime repertoire read; everything
    # about what he is doing NOW stays on `analysed_ids`.
    opening_ids = all_analysed[:OPENING_GAMES]
    analysed_ids = all_analysed[:BEHAVIOUR_GAMES]
    analyses = list(db.game_analyses.aggregate(_analysis_pipeline(opening_ids))) if opening_ids else []
    last_rows: List[Dict[str, Any]] = []
    if analysed_ids:
        found = list(db.game_analyses.aggregate(_last_rows_pipeline(analysed_ids[0])))
        last_rows = (found[0].get("rows") if found else None) or []
    observations = list(db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": analysed_ids}, "$or": _OBS_FILTER_OR}, _OBS_FIELDS)) if analysed_ids else []
    dev_ids = [g["game_id"] for g in games if g.get("is_analyzed")][:80]
    dev_rows = list(db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": dev_ids}, "development_decision": {"$in": ["applied", "missed"]}},
        {"_id": 0, "development_decision": 1, "missed_pattern": 1})) if dev_ids else []
    _mark_development(observations, dev_rows)
    recheck_old_king_rows_sync(db, observations)
    previous = db[COLLECTION].find_one({"user_id": user_id}, {"_id": 0, "habit": 1})
    fires = _fires(games, list(db.game_analyses.find(
        {"game_id": {"$in": [g["game_id"] for g in games if g.get("is_analyzed")]}, "trap_fires.0": {"$exists": True}},
        {"_id": 0, "game_id": 1, "trap_fires": 1})))
    deciding_rows = list(db.game_analyses.aggregate(_deciding_pipeline(analysed_ids[:pch.HABIT_GAMES]))) if analysed_ids else []
    skipped = list(db.skipped_game_records.find({"user_id": user_id}, _SKIPPED_FIELDS))
    # Mistake rates are read only when a clock already passed the first two gates.
    check_ids = pa.ids_for_mistake_check(pa.clock_rows(dedupe_games(games), skipped))
    slips = _slips_per_game(db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": check_ids}}, _SLIP_FIELDS)) if check_ids else None
    # His whole counted record per quality_id, so a step is never opened on
    # something he already has. Deliberately NOT limited to analysed_ids:
    # see _reliability_pipeline.
    rate_window = analysed_ids[:ppl.RATE_WINDOW_GAMES]
    # One read covers every axis's window; the readings and the reliability
    # stay on Mohit's ten games, and only the axes that need more take more.
    axis_window = analysed_ids[:axis_window_games()]
    reliability = reliability_from_rows(db.move_observations.aggregate(
        _reliability_pipeline(user_id, rate_window)))
    beh_rows = list(db.move_observations.find(
        _behaviour_query(user_id, axis_window), _BEHAVIOUR_FIELDS)) if axis_window else []
    _rate_ids = set(rate_window)
    behaviour = behaviour_readings([r for r in beh_rows if r.get("game_id") in _rate_ids])
    _band = ppl.rating_band_of(
        [g for g in dedupe_games(games) if g.get("game_id") in set(axis_window)])
    axes = behaviour_axes(beh_rows, game_order=axis_window, band=_band)
    doc = build_file(user_id, games, analyses, observations, last_rows, previous, fires, deciding_rows, engine_moments,
                     skipped=skipped, slips_per_game=slips, reliability=reliability,
                     behaviour=behaviour, axes=axes,
                     focus=db[FOCUS_COLLECTION].find_one({"user_id": user_id, **_FOCUS_FILTER}, _FOCUS_FIELDS))
    from services import player_plan_week as ppw
    # A week is locked only for a player who can see the plan: 78 of the first
    # 92 weeks belonged to players who could not (docs/coaching_intelligence_scope.md, 1a).
    row = ppw.ensure_week_sync(db, user_id, week_start(), doc.get("plan"), games,
                               {a["game_id"]: a.get("rows") or [] for a in analyses}, observations,
                               (doc.get("habit") or {}).get("baseline")) if is_enabled_for(user_id) else None
    if row:
        doc["plan"] = ppw.apply_week(doc.get("plan"), row)
    db[COLLECTION].update_one({"user_id": user_id}, {"$set": _store_fields(doc)}, upsert=True)
    return doc


async def build_and_store(db, user_id: str) -> Dict[str, Any]:
    import asyncio

    games = without_variants(await (db.games.find({"user_id": user_id}, _GAME_FIELDS)
                                    .sort("played_at_utc", -1).limit(SITTING_GAMES_READ).to_list(None)))
    all_analysed = [g["game_id"] for g in dedupe_games(games) if g.get("is_analyzed")]
    # Two windows -- see OPENING_GAMES / BEHAVIOUR_GAMES. Must match
    # build_and_store_sync: the worker uses that one and the page uses this one.
    opening_ids = all_analysed[:OPENING_GAMES]
    analysed_ids = all_analysed[:BEHAVIOUR_GAMES]
    analyses: List[Dict[str, Any]] = []
    last_rows: List[Dict[str, Any]] = []
    observations: List[Dict[str, Any]] = []
    dev_rows: List[Dict[str, Any]] = []
    if analysed_ids:
        analyses = await db.game_analyses.aggregate(_analysis_pipeline(opening_ids)).to_list(None)
        found = await db.game_analyses.aggregate(_last_rows_pipeline(analysed_ids[0])).to_list(1)
        last_rows = (found[0].get("rows") if found else None) or []
        observations = await db.move_observations.find(
            {"user_id": user_id, "game_id": {"$in": analysed_ids}, "$or": _OBS_FILTER_OR}, _OBS_FIELDS).to_list(None)
        dev_ids = [g["game_id"] for g in games if g.get("is_analyzed")][:80]
        dev_rows = await db.move_observations.find(
            {"user_id": user_id, "game_id": {"$in": dev_ids}, "development_decision": {"$in": ["applied", "missed"]}},
            {"_id": 0, "development_decision": 1, "missed_pattern": 1}).to_list(None)
    _mark_development(observations, dev_rows)
    await recheck_old_king_rows(db, observations)
    previous = await db[COLLECTION].find_one({"user_id": user_id}, {"_id": 0, "habit": 1})
    fires = _fires(games, await db.game_analyses.find(
        {"game_id": {"$in": [g["game_id"] for g in games if g.get("is_analyzed")]}, "trap_fires.0": {"$exists": True}},
        {"_id": 0, "game_id": 1, "trap_fires": 1}).to_list(None))
    deciding_rows = (await db.game_analyses.aggregate(_deciding_pipeline(analysed_ids[:pch.HABIT_GAMES])).to_list(None)
                     if analysed_ids else [])
    skipped = await db.skipped_game_records.find({"user_id": user_id}, _SKIPPED_FIELDS).to_list(None)
    check_ids = pa.ids_for_mistake_check(pa.clock_rows(dedupe_games(games), skipped))
    slips = _slips_per_game(await db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": check_ids}}, _SLIP_FIELDS).to_list(None)) if check_ids else None
    rate_window = analysed_ids[:ppl.RATE_WINDOW_GAMES]
    # See the sync build: one read, each axis takes only the window it needs.
    axis_window = analysed_ids[:axis_window_games()]
    reliability = reliability_from_rows(await db.move_observations.aggregate(
        _reliability_pipeline(user_id, rate_window)).to_list(None))
    beh_rows = (await db.move_observations.find(
        _behaviour_query(user_id, axis_window), _BEHAVIOUR_FIELDS).to_list(None)) if axis_window else []
    _rate_ids = set(rate_window)
    behaviour = behaviour_readings([r for r in beh_rows if r.get("game_id") in _rate_ids])
    _band = ppl.rating_band_of(
        [g for g in dedupe_games(games) if g.get("game_id") in set(axis_window)])
    axes = behaviour_axes(beh_rows, game_order=axis_window, band=_band)
    # The build may run the engine: keep it off the event loop.
    doc = await asyncio.to_thread(build_file, user_id, games, analyses, observations, last_rows,
                                  previous, fires, deciding_rows, engine_moments, None, skipped, slips,
                                  reliability, behaviour, axes,
                                  await db[FOCUS_COLLECTION].find_one({"user_id": user_id, **_FOCUS_FILTER}, _FOCUS_FIELDS))
    from services import player_plan_week as ppw
    row = (await ppw.ensure_week(db, user_id, week_start(), doc.get("plan"), games,
                                 {a["game_id"]: a.get("rows") or [] for a in analyses}, observations,
                                 (doc.get("habit") or {}).get("baseline"))
           if is_enabled_for(user_id) else None)
    if row:
        doc["plan"] = ppw.apply_week(doc.get("plan"), row)
    await db[COLLECTION].update_one({"user_id": user_id}, {"$set": _store_fields(doc)}, upsert=True)
    return doc


# The two Home lines for a player without the coach pages. Building his whole
# file would also lock a plan week he never sees (player_plan_weeks), so only
# the reads the two lines need run, and the answer is kept until his games change.
LINES_COLLECTION = "home_coach_lines"
_LINE_GAME_FIELDS = {"_id": 0, "game_id": 1, "played_at_utc": 1, "result": 1, "user_color": 1,
                     "is_analyzed": 1, "pgn": 1, "opening": 1, "platform": 1, "platform_game_id": 1, "url": 1,
                     "termination": 1, "game_outcome": 1}


async def _lines_key(db, user_id: str) -> str:
    """Changes when a game arrives, a game is analysed, or a skipped game is recorded."""
    newest = await db.games.find_one({"user_id": user_id}, {"_id": 0, "game_id": 1}, sort=[("played_at_utc", -1)])
    analysed = await db.games.count_documents({"user_id": user_id, "is_analyzed": True})
    skipped = await db.skipped_game_records.count_documents({"user_id": user_id})
    return f"{SCHEMA_VERSION}|{(newest or {}).get('game_id') or ''}|{analysed}|{skipped}"


async def home_lines(db, user_id: str) -> Dict[str, Any]:
    key = await _lines_key(db, user_id)
    cached = await db[LINES_COLLECTION].find_one({"user_id": user_id}, {"_id": 0})
    if cached and cached.get("key") == key:
        return {"behaviour": cached.get("behaviour"), "clock_advice": cached.get("clock_advice")}
    games = dedupe_games(without_variants(await (
        db.games.find({"user_id": user_id}, _LINE_GAME_FIELDS)
        .sort("played_at_utc", -1).limit(SITTING_GAMES_READ).to_list(None))))
    analysed = [g for g in games if g.get("is_analyzed")]
    last_rows: List[Dict[str, Any]] = []
    if analysed:
        found = await db.game_analyses.aggregate(_last_rows_pipeline(analysed[0]["game_id"])).to_list(1)
        last_rows = (found[0].get("rows") if found else None) or []
    skipped = await db.skipped_game_records.find({"user_id": user_id}, _SKIPPED_FIELDS).to_list(None)
    check_ids = pa.ids_for_mistake_check(pa.clock_rows(games, skipped))
    slips = _slips_per_game(await db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": check_ids}}, _SLIP_FIELDS).to_list(None)) if check_ids else None
    lines = coach_lines(games, last_rows, skipped, slips)
    await db[LINES_COLLECTION].update_one(
        {"user_id": user_id},
        {"$set": {"user_id": user_id, "key": key, "built_at": datetime.now(timezone.utc), **lines}},
        upsert=True)
    return lines


def refresh_if_present_sync(db, user_id: str) -> bool:
    """Called by the analysis worker after every game. Rebuilds only for a
    player who already has a file, so the cost lands where the page is used."""
    if not db[COLLECTION].find_one({"user_id": user_id}, {"_id": 1}):
        return False
    build_and_store_sync(db, user_id)
    return True


VISITS_COLLECTION = "coach_pages_visits"


async def record_visit(db, user_id: str, surface: str, now: Optional[datetime] = None) -> None:
    """A player with the coach pages loaded them (docs/coaching_intelligence_scope.md, 1a).

    Recorded on the server so exposure never depends on browser analytics.
    One document per player: first seen, last seen, the days seen, and the
    surfaces seen. Never called during view-as."""
    now = now or datetime.now(timezone.utc)
    await db[VISITS_COLLECTION].update_one(
        {"user_id": user_id},
        {"$setOnInsert": {"user_id": user_id, "first_seen_at": now},
         "$set": {"last_seen_at": now},
         "$addToSet": {"days": now.date().isoformat(), "surfaces": str(surface)[:40]}},
        upsert=True)


async def recent_starts(db, user_id: str, limit: int = 16) -> List[Dict[str, Any]]:
    games = await (db.games.find({"user_id": user_id},
                                 {"_id": 0, "game_id": 1, "played_at_utc": 1, "platform": 1,
                                  "platform_game_id": 1, "url": 1, "pgn": 1})
                   .sort("played_at_utc", -1).limit(limit).to_list(None))
    return dedupe_games(without_variants(games))


# --------------------------------------------------------------------------
# What the pages receive
# --------------------------------------------------------------------------
def _public_habit(habit: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    if not habit:
        return None
    keep = ("quality_id", "label", "kind", "pattern", "warning_sign", "rule", "practice_key",
            "started_at", "moments", "measured")
    return {k: habit.get(k) for k in keep}


# --------------------------------------------------------------------------
# What the COACH receives: the same file, read as understanding of a person
# --------------------------------------------------------------------------
def student_read(doc: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """What this file says about the student, for the coach to coach from.

    `payload` above is for the pages, which render cards. This is for the AI
    coach, which needs to know who it is talking to.

    Why it exists: measured on production 2026-12-09, the coach's own
    understanding store (StudentContext) has nine fields, and eight of them
    are fed only by things the student said or did inside our product -- a
    form, a conversation, a practice attempt. Exactly **1 of 60** accounts
    with 20 or more analysed games had any of them. All **60 of 60** had one
    of these files, built from their games, and the coach read none of it.
    So for 59 of 60 students the coach knew a rating and nothing else, while
    the evidence sat here. See [[project_eight_understanding_stores_measured]].

    Everything returned is already-computed and carries where it came from.
    Nothing is inferred here: this function reads, it does not decide.
    """
    if not doc:
        return {}

    out: Dict[str, Any] = {}

    # What he opens with, and -- in that same line -- a move of his that the
    # engine improved on. Both halves matter: the line is his repertoire, the
    # slip is why the coach is looking at it.
    # One entry per line he plays, not one per slip in it. The store holds a
    # row per moment, so a student who plays e4 Nf3 and slipped three times
    # in it appeared three times -- and the briefing read "e4 Nf3 as white;
    # e4 Nf3 as white; e4 Nf3 as white", which tells the coach nothing it did
    # not already know and reads like a stutter.
    plays: List[Dict[str, Any]] = []
    seen: set = set()
    for o in (doc.get("openings") or []):
        if not isinstance(o, Mapping):
            continue
        line = str(o.get("line") or "").strip()
        if not line:
            continue
        key = (str(o.get("side") or ""), line)
        if key in seen:
            continue
        seen.add(key)
        plays.append({"side": o.get("side"), "line": line,
                      "his_move": o.get("san"), "better": o.get("better_san"),
                      "fen": o.get("fen")})
        if len(plays) >= 4:
            break
    if plays:
        out["plays"] = plays

    # The one habit this file is tracking, with its own rule. The rule is
    # already written for the student (services/coach_plan_service) and is
    # specific to the habit, not to the gap category -- so the student who
    # misses mates and the student who misses skewers are told different
    # things. Measured 2026-12-09 across 70 files: 5 distinct habits, 6
    # distinct rules, and 62 of 70 in two of them. Real separation, but
    # modest, which is why the coach gets the openings and the peer
    # comparison too and does not lean on the habit alone.
    habit = doc.get("habit") or {}
    if habit.get("label"):
        moments = [m for m in (habit.get("moments") or []) if isinstance(m, Mapping)]
        example = None
        for m in moments:
            if m.get("san") and m.get("fen_before") and _shows_the_habit(habit, m):
                example = {"san": m.get("san"), "date": m.get("date"),
                           "colour": m.get("color"), "fen": m.get("fen_before")}
                break
        out["habit"] = {
            "label": habit.get("label"),
            "rule": (habit.get("rule") or "").strip() or None,
            "pattern": habit.get("pattern"),
            "kind": habit.get("kind"),
            # Which practice this habit's positions come from. Carried so that
            # an objective taking its WORDS from the habit also takes its
            # PRACTICE from the habit: an objective that says "look at every
            # check" while serving king-safety positions is one the student
            # would feel as incoherent.
            "practice_key": habit.get("practice_key"),
            # How often, over WHAT. The `moments` array is a short list of
            # examples, not a tally: it held 2 entries for a student whose
            # measured count was 6, and reading its length as the count --
            # against the file's 600-game read rather than the habit's own
            # 30-game window -- told the coach "2 times in the games we read"
            # about something that happened 6 times in his last 30. Caught by
            # reading the rendered briefing against the store, 2026-12-09.
            "times": (habit.get("measured") or {}).get("moments") or len(moments),
            "in_games": (habit.get("measured") or {}).get("games"),
            "of_games": (habit.get("measured") or {}).get("window_games"),
            "examples": len(moments),
            "example": example,
            "since": habit.get("started_at"),
        }

    # How he compares with players at his own level, on the axes that have a
    # measured peer rate. Both directions: a coach that can only find fault
    # is not a coach.
    from services import player_behaviour_reading as pbr

    better: List[Dict[str, Any]] = []
    worse: List[Dict[str, Any]] = []
    for key, row in (doc.get("behaviour_axes") or {}).items():
        if not isinstance(row, Mapping):
            continue
        wrong, chances = row.get("wrong"), row.get("chances")
        if not isinstance(wrong, int) or not isinstance(chances, int):
            continue
        peer_key = (pbr.AXES.get(key) or {}).get("peer_key") or key
        band = row.get("band")
        entry = {"title": row.get("title"), "rate": row.get("rate"),
                 "peer_rate": row.get("peer_rate"), "chances": chances}
        if pbr.praise_allowed(key, row):
            better.append(entry)
        elif pbr.worse_than_peers(peer_key, wrong, chances, band):
            worse.append(entry)
    if better:
        out["better_than_peers"] = better
    if worse:
        out["worse_than_peers"] = worse

    last = doc.get("last_game") or {}
    if last.get("game_id"):
        out["last_game"] = {
            "result": last.get("result"), "colour": last.get("user_color"),
            "clean": last.get("clean"), "played_at": last.get("played_at"),
            "headline": last.get("headline"), "detail": last.get("detail"),
            "his_move": last.get("san"), "better": last.get("better_san"),
            "fen": last.get("fen"),
        }

    if out:
        out["built_at"] = doc.get("built_at")
        # `source.games` is a flat cap -- 600 for every user, so it says
        # nothing about this one. `analysed_games_read` is what was actually
        # read: 60 for a student with 2,552 analysed games, because of the
        # OPENING_GAMES cap. The coach is told the true figure; a coach that
        # believes it has seen 600 games when it has seen 60 will overstate
        # what it knows. See [[project_coach_file_capped_at_60_games]].
        source = doc.get("source") if isinstance(doc.get("source"), Mapping) else {}
        out["games_read"] = source.get("analysed_games_read")
    return out


# --------------------------------------------------------------------------
# How he decides: board facts about his own moves, over a bounded window
# --------------------------------------------------------------------------
# Measured on prod 2026-12-09 over all 827,259 `move_observations` rows. These
# are what a typical move looks like in this corpus, kept as constants so one
# student's read needs one query instead of two. Same pattern as PEER_RATES.
TYPICAL = {
    "forcing": 0.304,      # the move was a check, a capture or otherwise forcing
    "capture": 0.240,
    "check": 0.093,
    "critical": 0.187,     # the position was a moment that decided something
    "seconds": 7.9,
}
# Below this relative distance from typical, a rate is just ordinary and must
# not be read as a preference. A rule of thumb for legibility, not a
# significance test: the reviewer's instruction is that outperforming a group
# is not a prerequisite for saying anything, and equally that an active move
# is not by itself an attacking preference.
STANDS_OUT = 0.25
# Measured 2026-12-09, five students with 28,818 to 91,457 moves each:
#   forcing  28.7 / 29.6 / 29.7 / 31.1 / 33.0 %   (typical 30.4)
#   capture  22.0 / 24.1 / 24.3 / 24.8 / 24.8 %   (typical 24.0)
#   check     8.1 /  8.5 /  9.1 /  9.3 / 11.3 %   (typical  9.3)
#   seconds   5.3 /  5.4 /  7.6 /  7.7 /  9.9     (typical  7.9)
# So forcing and capture rates DO NOT separate students -- everybody plays
# about three forcing moves in ten. Checks and time per move do. The read
# below reports all of them with `typical` beside each, and the prompt tells
# the coach that a rate close to typical says nothing about this person.
DECISION_WINDOW_ROWS = 2000     # about 25-30 recent games; bounds the query
QUICK_MOVE_SECONDS = 3.0
ERROR_CP = 100                  # the label this codebase already uses
CLEARLY_AHEAD_CP = 200


def _share(part: Any, whole: Any) -> Optional[float]:
    try:
        part, whole = int(part), int(whole)
    except (TypeError, ValueError):
        return None
    return round(part / whole, 4) if whole else None


def _reading(rate: Optional[float], typical: float) -> Dict[str, Any]:
    """A rate, what typical looks like, and whether it is worth a word."""
    out: Dict[str, Any] = {"rate": rate, "typical": typical}
    if rate is None or not typical:
        out["verdict"] = "unknown"
        return out
    gap = (rate - typical) / typical
    out["verdict"] = ("higher" if gap >= STANDS_OUT
                      else "lower" if gap <= -STANDS_OUT
                      else "typical")
    return out


def _decision_pipeline(user_id: str) -> List[Dict[str, Any]]:
    """One bounded pass over his recent moves.

    `eval_before` is WHITE-relative, so it is flipped by the row's colour
    before it can mean "he was ahead". Reading it as the student's made "he
    was winning" backwards for every black game once already.
    """
    student_eval = {"$cond": [{"$eq": ["$color", "white"]},
                              "$eval_before",
                              {"$multiply": ["$eval_before", -1]}]}
    is_error = {"$gte": [{"$ifNull": ["$cp_loss", 0]}, ERROR_CP]}
    ahead = {"$gte": [student_eval, CLEARLY_AHEAD_CP]}
    behind = {"$lte": [student_eval, -CLEARLY_AHEAD_CP]}
    # The clock itself, not `time_flag`. That flag is only ever put on a mistake,
    # so using it here compared "his mistakes" with "his mistakes" and told
    # everyone they always go wrong when short of time. The clock is stored on
    # good moves too, which is what makes this a rate.
    from services.move_clock import low_clock_expression
    pressed = low_clock_expression()
    return [
        {"$match": {"user_id": user_id}},
        {"$sort": {"derived_at": -1}},
        {"$limit": DECISION_WINDOW_ROWS},
        {"$group": {
            "_id": None,
            "moves": {"$sum": 1},
            "games": {"$addToSet": "$game_id"},
            "forcing": {"$sum": {"$cond": ["$was_forcing", 1, 0]}},
            "capture": {"$sum": {"$cond": ["$was_capture", 1, 0]}},
            "check": {"$sum": {"$cond": ["$was_check", 1, 0]}},
            "critical": {"$sum": {"$cond": ["$was_critical_moment", 1, 0]}},
            "critical_best": {"$sum": {"$cond": ["$found_best_in_critical", 1, 0]}},
            "seconds_total": {"$sum": {"$ifNull": ["$time_spent_seconds", 0]}},
            "seconds_known": {"$sum": {"$cond": [
                {"$gt": [{"$ifNull": ["$time_spent_seconds", 0]}, 0]}, 1, 0]}},
            "quick": {"$sum": {"$cond": [{"$and": [
                {"$gt": [{"$ifNull": ["$time_spent_seconds", 0]}, 0]},
                {"$lt": ["$time_spent_seconds", QUICK_MOVE_SECONDS]}]}, 1, 0]}},
            "errors": {"$sum": {"$cond": [is_error, 1, 0]}},
            "pressed": {"$sum": {"$cond": [pressed, 1, 0]}},
            "pressed_errors": {"$sum": {"$cond": [
                {"$and": [pressed, is_error]}, 1, 0]}},
            "ahead": {"$sum": {"$cond": [ahead, 1, 0]}},
            "ahead_errors": {"$sum": {"$cond": [
                {"$and": [ahead, is_error]}, 1, 0]}},
            "behind": {"$sum": {"$cond": [behind, 1, 0]}},
            "behind_errors": {"$sum": {"$cond": [
                {"$and": [behind, is_error]}, 1, 0]}},
            "threat_ignored": {"$sum": {"$cond": ["$ignored_opponent_threat", 1, 0]}},
            "threat_answered": {"$sum": {"$cond": ["$responded_to_threat", 1, 0]}},
        }},
    ]


async def recent_decision_profile(db, user_id: str) -> Dict[str, Any]:
    """How he has been deciding lately, from board facts about his own moves.

    Deliberately NOT a classifier and NOT a score. Every number here is a
    count of something the board or the clock settles -- was the move a check,
    did it capture, how long did it take, was he ahead -- divided by the moves
    we looked at, with the corpus-typical rate beside it. The reasoning about
    what any of it means belongs to the coach, not here.

    Bounded to the most recent `DECISION_WINDOW_ROWS` observations so that a
    student with 91,457 of them costs the same as one with 400.
    """
    try:
        rows = await db.move_observations.aggregate(
            _decision_pipeline(user_id)).to_list(length=1)
    except Exception as exc:                               # noqa: BLE001
        logger.debug("decision profile unavailable: %s", exc)
        return {}
    if not rows:
        return {}
    r = rows[0]
    moves = r.get("moves") or 0
    if moves < 100:
        # Too little to say anything about how he decides. Saying it anyway is
        # how "you are impulsive" gets written from four fast moves.
        return {"moves_read": moves, "too_few": True}

    seconds_known = r.get("seconds_known") or 0
    average_seconds = (round((r.get("seconds_total") or 0) / seconds_known, 1)
                       if seconds_known else None)

    out: Dict[str, Any] = {
        "moves_read": moves,
        "games_read": len(r.get("games") or []),
        "forcing": _reading(_share(r.get("forcing"), moves), TYPICAL["forcing"]),
        "captures": _reading(_share(r.get("capture"), moves), TYPICAL["capture"]),
        "checks": _reading(_share(r.get("check"), moves), TYPICAL["check"]),
        "error_rate": _share(r.get("errors"), moves),
    }
    if average_seconds is not None:
        out["seconds_per_move"] = _reading(average_seconds, TYPICAL["seconds"])
        out["seconds_per_move"]["average"] = average_seconds
        out["quick_moves"] = _share(r.get("quick"), seconds_known)

    # Circumstances. Each is reported only when there were enough moves in it
    # to divide by, and always beside his own overall rate, because "he errs
    # 12% of the time when behind" means nothing without what he usually does.
    circumstances: List[Dict[str, Any]] = []
    for key, label, n_key, e_key in (
            ("time_pressure", "when his clock was short", "pressed", "pressed_errors"),
            ("ahead", "when he was clearly ahead", "ahead", "ahead_errors"),
            ("behind", "when he was clearly behind", "behind", "behind_errors")):
        n = r.get(n_key) or 0
        if n >= 30:
            circumstances.append({
                "key": key, "label": label, "moves": n,
                "error_rate": _share(r.get(e_key), n),
                "his_usual": out["error_rate"]})
    if circumstances:
        out["circumstances"] = circumstances

    chances = (r.get("threat_ignored") or 0) + (r.get("threat_answered") or 0)
    if chances >= 20:
        out["answering_threats"] = {
            "chances": chances,
            "missed_rate": _share(r.get("threat_ignored"), chances)}

    critical = r.get("critical") or 0
    if critical >= 30:
        out["critical_moments"] = {
            "moments": critical,
            "found_best_rate": _share(r.get("critical_best"), critical)}
    return out


KING_ATTACK_QID = "gap:king_safety:ignored_king_attack"
# The first schema whose king habit rests only on backed king labels.
KING_LABEL_BACKED_SCHEMA = 10


def without_unbacked_king_habit(doc: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """A stored file from before schema 10, with its king-attack habit removed.

    Such a file may rest "Not answering an attack on the king" on labels made
    before the label had to show the engine going at the king
    (cognitive_gap_subtypes.king_label_is_backed). Home rebuilds it on the
    next open (routes/home.coach_file_for); every reader that serves the
    stored file without that check reads it through here until then. The rest
    of the file is unchanged."""
    if not doc or (doc.get("schema_version") or 0) >= KING_LABEL_BACKED_SCHEMA:
        return dict(doc) if doc else doc
    out = dict(doc)
    if (out.get("habit") or {}).get("quality_id") == KING_ATTACK_QID:
        out["habit"], out["habit_check"] = None, None
    plan = out.get("plan")
    if isinstance(plan, Mapping) and plan.get("steps"):
        out["plan"] = {**plan, "steps": [s for s in plan["steps"]
                                         if s.get("key") != f"habit:{KING_ATTACK_QID}"]}
    if isinstance(out.get("progress"), list):
        out["progress"] = [p for p in out["progress"]
                           if not (isinstance(p, Mapping) and p.get("quality_id") == KING_ATTACK_QID)]
    return out


async def read_student(db, user_id: str) -> Dict[str, Any]:
    """`student_read` for one user, straight from the store."""
    doc = await db[COLLECTION].find_one({"user_id": user_id}, {"_id": 0})
    return student_read(without_unbacked_king_habit(doc))


# --------------------------------------------------------------------------
# Adherence: the plan work he does, per week (the one source of "did he do it")
# --------------------------------------------------------------------------
ACTIVITY = "plan_activity"
ACTIVITY_ACTIONS = ("learn", "find", "play")


def week_start(now: Optional[datetime] = None) -> str:
    """Monday of this week, UTC, as an ISO date: the plan's week."""
    now = now or datetime.now(timezone.utc)
    return (now - timedelta(days=now.weekday())).date().isoformat()


async def record_activity(db, user_id: str, step_key: str, action: str, ref: str,
                          now: Optional[datetime] = None) -> bool:
    """One row per (week, step, action, ref): doing the same thing twice counts once."""
    if action not in ACTIVITY_ACTIONS or not step_key or len(step_key) > 200 or len(ref or "") > 200:
        return False
    now = now or datetime.now(timezone.utc)
    key = {"user_id": user_id, "week_start": week_start(now), "step_key": step_key, "action": action, "ref": ref or ""}
    await db[ACTIVITY].update_one(key, {"$setOnInsert": {**key, "at": now}}, upsert=True)
    return True


async def week_activity(db, user_id: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    ws = week_start(now)
    done: Dict[str, Dict[str, Any]] = {}
    async for r in db[ACTIVITY].find({"user_id": user_id, "week_start": ws},
                                     {"_id": 0, "step_key": 1, "action": 1, "ref": 1}):
        d = done.setdefault(r["step_key"], {"learn": False, "find": [], "play": []})
        if r["action"] == "learn":
            d["learn"] = True
        elif r.get("ref") not in d[r["action"]]:
            # The index on this store is not unique, so two taps at the same
            # moment can leave two rows for one ref; the plan card ticks a step
            # when the count of refs reaches the count of positions, so a
            # repeat must not count twice.
            d[r["action"]].append(r.get("ref"))
    return {"week_start": ws, "done": done}


def payload(doc: Optional[Mapping[str, Any]], recent: Sequence[Mapping[str, Any]],
            now: Optional[datetime] = None, week: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """What the pages receive. `measured` blocks stay in for review; the pages
    never render them."""
    if not doc:
        return {"enabled": True, "state": "building"}
    band = doc.get("band")
    source = doc.get("source") if isinstance(doc.get("source"), Mapping) else {}
    return {
        "enabled": True,
        "state": "ready",
        # There is nothing for the coach to read yet.
        #
        # Measured 2026-12-09: 63 of 146 accounts have no analysed game at
        # all. `build_and_store` has no minimum, so each of them gets a
        # perfectly current file in which every section is empty -- an empty
        # page wearing a fresh version number. A surface could only tell "the
        # coach found nothing to say about you" apart from "the coach has not
        # read anything about you" by inspecting several empty lists, and none
        # of the five did, so all five showed empty sections.
        #
        # Said once here so every surface branches on one field and they
        # cannot disagree. `state` deliberately stays "ready": the file IS
        # built, and a new state value would blank the pages that wait for
        # exactly that one.
        "no_games": not source.get("analysed_games_read"),
        "schema_version": doc.get("schema_version"),
        "built_at": doc.get("built_at"),
        "band": band,
        # The daily plan picks new material at this level (services/daily_plan.py).
        "rating": doc.get("rating"),
        # Under 1000 the boards carry the moves; notation stays off the page.
        "notation": band != "<1000",
        "last_game": doc.get("last_game"),
        "openings": list(doc.get("openings") or []),
        "traps": doc.get("traps") or {case: [] for case in TRAP_WORDS},
        "habit": _public_habit(doc.get("habit")),
        "habit_check": doc.get("habit_check"),
        "progress": doc.get("progress") or {"habits": [], "kept": []},
        "plan": doc.get("plan"),
        "week": week or {"week_start": week_start(now), "done": {}},
        "play_positions": list(doc.get("play_positions") or []),
        "sitting": sitting_now(doc.get("sitting") or {}, recent, now=now),
        "sitting_measured": (doc.get("sitting") or {}).get("measured"),
        "behaviour": doc.get("behaviour"),
        "clock_advice": doc.get("clock_advice"),
        "source": doc.get("source"),
    }


# ---------------------------------------------------------------------------
# A stored file holds game ids from when it was built
# ---------------------------------------------------------------------------
_GAME_URL = re.compile(r"^/game/([^/?#]+)")


def _url_game(url: Any) -> Optional[str]:
    found = _GAME_URL.match(str(url or ""))
    return found.group(1) if found else None


async def without_variant_games(db, out: Dict[str, Any]) -> Dict[str, Any]:
    """The served file with every moment, link and last game from a variant
    game taken out, checked again now by standard_chess (the one rule). A
    file built before the check, or from a game whose pgn has no variant
    header, can still hold one (tester, 14 Dec: the plan's "find" item and so
    Home 3's FIX card opened a Racing Kings game). The stored file is not
    changed; the next build reads the games with the check."""
    from services.standard_chess import variant_ids

    plan = out.get("plan") or {}
    steps = plan.get("steps") or []
    last = out.get("last_game") or {}
    ids = {last.get("game_id")}
    for step in steps:
        work = step.get("work") or {}
        ids.update(i.get("game_id") for i in work.get("find") or [])
        ids.update(i.get("source_game_id") for i in work.get("play") or [])
        ids.add(_url_game(step.get("review_url")))
    try:
        bad = await variant_ids(db, ids)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coach file: variant check failed (%s)", str(exc)[:120])
        return out
    if not bad:
        return out
    clean_steps = []
    for step in steps:
        step = dict(step)
        work = dict(step.get("work") or {})
        if work:
            if "find" in work:
                work["find"] = [i for i in work["find"] or [] if str(i.get("game_id")) not in bad]
            if "play" in work:
                work["play"] = [i for i in work["play"] or [] if str(i.get("source_game_id")) not in bad]
            step["work"] = work
        if _url_game(step.get("review_url")) in bad:
            step["review_url"] = None
        clean_steps.append(step)
    out = dict(out, plan=dict(plan, steps=clean_steps))
    if str(last.get("game_id")) in bad:
        out["last_game"] = None
    return out
