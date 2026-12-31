"""What the coach's AI is handed to read a student: about ten whole games.

Why this exists (measured 2026-12-10, `WHAT_THE_AI_SEES_2026-12-10.md`): the
coaching AI has exactly one briefing about a student, `StudentContext`, and it
has never contained a game. For the game under review it receives a handful of
positions as FENs with engine numbers attached. Mohit's brief asks for whole
games -- every move, both clocks, the score, the better move, what came before
and after -- because a coach forms an opinion by reading games, not by reading
a summary of games.

No new store and no new detectors. Three collections already hold all of it:

  - `games`           the PGN, the ratings, the result, the time control
  - `game_analyses`   the engine's verdict per move (`move_evaluations`)
  - `move_observations` what our detectors found, and the clock

Cost discipline. A `game_analyses` document runs to ~300 KB, so they are never
scanned: the games are CHOSEN first from `games` plus one bounded aggregation
over `move_observations`, and only the chosen ten have their analysis read.

Choosing for variety, not for the habit. Selecting games that match what the
coach file already says would hand the coach its own old opinion back as
evidence; ad was explicit about this on 2026-12-10. The buckets below are
about the SHAPE of the game -- won, lost, thrown away, saved, short of time,
plenty of time, stronger and weaker opponent -- and each block says why that
game was picked, so the reader can see the selection rather than trust it.
"""
from __future__ import annotations

import io
import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import chess
import chess.pgn

from services import move_clock as mc

logger = logging.getLogger(__name__)

# Nothing here is a caption. Every sentence this module builds goes into a
# model prompt as evidence and is never rendered to a student, so the central
# caption layer does not own it -- hence the `allow-noncentral-caption` marks
# below. If any of this text ever reaches a page, that stops being true.

#: How many games the reader is handed, unless asked for fewer.
GAMES_FOR_A_READING = 10

#: How many of the student's recent games the buckets choose from. Bounded so a student
#: with 3,000 games costs the same as one with 40.
SCAN_GAMES = 60

#: A move the engine scores this much worse than its own choice is an error
#: for bucket purposes. Same number as the decision profile uses, on purpose.
ERROR_CP = 100

#: "Clearly ahead" / "clearly behind", from the student's side.
WINNING_CP = 200

#: Below this on the clock a decision was taken short of time. move_clock
#: owns the number; this names which of its two it uses.
PRESSED_SECONDS = mc.VERY_LOW_CLOCK_SECONDS

#: A rating gap worth calling stronger or weaker.
RATING_GAP = 50

#: How many of the most recent games go in as a RUN, before variety is
#: considered. Four, so what one game did to the next is visible at all.
CONSECUTIVE_GAMES = 4


# --------------------------------------------------------------- detector names

_SENTENCES: Optional[Dict[str, Any]] = None


def detector_sentences() -> Dict[str, Any]:
    """The plain sentence for each detector, from data/detector_sentences.json.

    Mohit's brief asks for every detector's finding to reach the AI, and asked
    where the behavioural ones are. They reach it as SENTENCES, never as
    catalogue names: "Overconfidence" and "Rating intimidation" are motives,
    and a model handed a motive repeats it as though someone had observed it.
    Each sentence says what was seen at that move, which a coach can check
    against the board above.

    A detector with no sentence yet is still pointed at -- the move, the
    clock, the engine's disagreement -- but is not named, because a name we
    have not turned into an observation is exactly the thing we are avoiding.
    """
    global _SENTENCES
    if _SENTENCES is None:
        loaded: Dict[str, Any] = {}
        try:
            path = Path(__file__).resolve().parents[1] / "data" / "detector_sentences.json"
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:                           # noqa: BLE001
            logger.warning("detector sentences unavailable: %s", exc)
        _SENTENCES = loaded
    return _SENTENCES


def _behaviour_first(detector_id: str) -> int:
    """Sort key: the behaviour families lead, as ad asked."""
    order = detector_sentences().get("_behaviour_first") or []
    for i, prefix in enumerate(order):
        if detector_id.startswith(prefix):
            return i
    return len(order)


def what_each_detector_saw(observation: Mapping[str, Any]) -> List[str]:
    """One plain sentence per detector that fired here, behaviour ones first."""
    fired = ((observation.get("detectors") or {}) or {}).get("fired") or {}
    if not isinstance(fired, Mapping):
        return []
    sentences = detector_sentences().get("sentences") or {}
    found = []
    for did in fired:
        said = sentences.get(str(did))
        if said:
            found.append((_behaviour_first(str(did)), str(did), said))
    found.sort()
    out: List[str] = []
    for _, _, said in found:
        if said not in out:
            out.append(said)
    return out


def fired_count(observation: Mapping[str, Any]) -> int:
    """How many detectors fired on this move."""
    fired = ((observation.get("detectors") or {}) or {}).get("fired") or {}
    return len(fired) if isinstance(fired, Mapping) else 0


def what_was_seen(observation: Mapping[str, Any],
                  move: Optional[Mapping[str, Any]] = None,
                  engine_row: Optional[Mapping[str, Any]] = None) -> str:
    """What the software actually saw here, in plain words. Never a label.

    93, 2026-12-10: names like "Overconfidence" or "Impulsive move" state a
    MOTIVE, and a model handed a motive will repeat it as though it were
    observed. The detector catalogue is full of them. So the section reports
    only things the board and the clock settle -- how long the move took, and
    that the engine wanted another move -- and leaves the reason to the coach.
    """
    bits: List[str] = []
    spent = (move or {}).get("spent_seconds")
    if isinstance(spent, (int, float)):
        bits.append(f"took {int(round(spent))}s")
    try:
        loss = int((engine_row or {}).get("cp_loss") or 0)
    except (TypeError, ValueError):
        loss = 0
    if loss >= 20:
        bits.append("the engine wanted a different move")
    return ", ".join(bits)


# ------------------------------------------------------------------- the clocks

def increment_seconds(time_control: Any) -> int:
    """The increment from a time control like "600+5". 0 when there is none."""
    match = re.search(r"\+(\d+)", str(time_control or ""))
    return int(match.group(1)) if match else 0


def _clock_pairs(pgn: str, increment: int) -> List[Dict[str, Any]]:
    """One row per move of the game: who moved, the move, the clock, the think.

    Both clocks, which is what the brief asks for: each side's remaining time
    comes from that side's own `[%clk]`, and the seconds spent are that side's
    previous clock minus this one plus the increment. 294 of 300 sampled prod
    PGNs carry `[%clk]`; when a game does not, the clock fields are left out
    rather than guessed.
    """
    try:
        game = chess.pgn.read_game(io.StringIO(pgn or ""))
    except Exception as exc:                               # noqa: BLE001
        logger.debug("pgn unreadable: %s", exc)
        return []
    if game is None:
        return []

    rows: List[Dict[str, Any]] = []
    board = game.board()
    last: Dict[bool, Optional[float]] = {True: None, False: None}
    for node in game.mainline():
        move = node.move
        if move is None:
            continue
        mover = board.turn                      # True = white, before the move
        try:
            san = board.san(move)
        except Exception:                                  # noqa: BLE001
            break
        fen_before = board.fen()
        uci = move.uci()
        board.push(move)
        fen_after = board.fen()
        left = None
        try:
            left = node.clock()
        except Exception:                                  # noqa: BLE001
            left = None
        # The clock BEFORE the move, which is the one a decision was taken
        # with. Every clock we store -- the PGN's `[%clk]` and
        # `move_observations.time_left_seconds` alike -- is the clock AFTER
        # the move, so bucketing on it mislabels exactly the long thinks that
        # matter. 93 flagged this on 2026-12-10 and it had already bitten my
        # own measurement that morning. The increment is added when the move
        # completes, so the clock a side starts thinking with is simply its
        # previous recorded value.
        before = last[mover]
        spent = None
        if left is not None and before is not None:
            spent = round(before - left + increment, 1)
            if spent < 0:
                spent = None                    # a clock we cannot trust
        if left is not None:
            last[mover] = left
        rows.append({
            "ply": len(rows) + 1,
            "move_number": (len(rows) // 2) + 1,
            "white": mover,
            "san": san,
            "before_seconds": None if before is None else round(before, 1),
            "left_seconds": None if left is None else round(left, 1),
            "spent_seconds": spent,
            # The engine's rows are matched on the POSITION, never on their
            # order: move_evaluations has two storage shapes in prod -- some
            # games keep the opponent's rows and some do not
            # (analysis_worker.py:168-182, which exists for exactly this) --
            # so indexing by position attaches a verdict to the wrong move in
            # every user-only game. 93 surfaced this on 2026-12-10.
            "fen_before": fen_before,
            "fen_after": fen_after,
            # For the board to draw the move as an arrow (93, 2026-12-10).
            "uci": uci,
        })
    return rows


def clock_text(before: Optional[float], spent: Optional[float]) -> str:
    """"(4:12 on the clock, took 8s)" -- the clock they decided with, then the think."""
    bits = []
    if before is not None:
        minutes, seconds = divmod(int(before), 60)
        bits.append(f"{minutes}:{seconds:02d} on the clock")
    if spent is not None:
        bits.append(f"took {int(round(spent))}s")
    return f" ({', '.join(bits)})" if bits else ""


# ----------------------------------------------------------------- the selection

#: The bucket key, and why a game in it was picked, in the coach's words.
BUCKETS: Tuple[Tuple[str, str], ...] = (
    # Most particular first. "Plenty of time" now matches almost any calm
    # game, so it sits last: ahead of the others it claimed games that showed
    # something rarer, and the pack lost the shape it was picked for.
    ("threw_away_a_win", "the student was winning and lost it"),
    ("saved_it", "the student was losing and did not lose"),
    ("short_of_time", "the student was short of time"),
    ("stronger_opponent", "the opponent was stronger than the student"),  # allow-noncentral-caption
    ("weaker_opponent", "the opponent was weaker than the student"),
    ("won", "the student won"),
    ("lost", "the student lost"),
    ("plenty_of_time", "the student had plenty of time to think"),
)


def user_is_white(game: Mapping[str, Any]) -> Optional[bool]:
    colour = str(game.get("user_color") or "").strip().lower()
    if colour in ("white", "w"):
        return True
    if colour in ("black", "b"):
        return False
    return None


def outcome(game: Mapping[str, Any]) -> str:
    """won / lost / drew / unknown, from the student's side.

    `game_outcome` is the canonical field and needs the colour to be read;
    `result` is the raw PGN result. Neither is trusted without the colour.
    """
    stored = str(game.get("game_outcome") or "").strip().lower()
    if stored in ("won", "win"):
        return "won"
    if stored in ("lost", "loss"):
        return "lost"
    if stored in ("drew", "draw"):
        return "drew"
    white = user_is_white(game)
    result = str(game.get("result") or "").strip()
    if white is None or result not in ("1-0", "0-1", "1/2-1/2"):
        return "unknown"
    if result == "1/2-1/2":
        return "drew"
    return "won" if (result == "1-0") == white else "lost"


def ratings(game: Mapping[str, Any]) -> Tuple[Optional[int], Optional[int]]:
    """(the student's rating, the opponent's), or Nones."""
    white = user_is_white(game)
    if white is None:
        return None, None
    try:
        mine = game.get("white_rating") if white else game.get("black_rating")
        theirs = game.get("black_rating") if white else game.get("white_rating")
        return (int(mine) if mine else None, int(theirs) if theirs else None)
    except (TypeError, ValueError):
        return None, None


def _signal_pipeline(user_id: str, game_ids: Sequence[str]) -> List[Dict[str, Any]]:
    """Per-game signals from the student's own observations. One pass, no eval scan."""
    student_eval = {"$cond": [{"$eq": ["$color", "white"]},
                              "$eval_before",
                              {"$multiply": ["$eval_before", -1]}]}
    return [
        {"$match": {"user_id": user_id, "game_id": {"$in": list(game_ids)}}},
        {"$group": {
            "_id": "$game_id",
            "moves": {"$sum": 1},
            "best_eval": {"$max": student_eval},
            "worst_eval": {"$min": student_eval},
            "errors": {"$sum": {"$cond": [
                {"$gte": [{"$ifNull": ["$cp_loss", 0]}, ERROR_CP]}, 1, 0]}},
            "pressed": {"$sum": {"$cond": [{"$ifNull": ["$time_flag", False]}, 1, 0]}},
            # Short of time means the clock he STARTED THINKING with, which is
            # left + spent. A `$min` over `time_left_seconds` would have been
            # the after-clock -- it calls a two-minute think that ends on 8
            # seconds a rush. 93's services/move_clock.py owns that rule and
            # this asks it rather than keeping a second copy.
            "rushed": {"$sum": {"$cond": [
                mc.low_clock_expression(PRESSED_SECONDS), 1, 0]}},
        }},
    ]


async def game_signals(db, user_id: str,
                       game_ids: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    if not game_ids:
        return {}
    try:
        rows = await db.move_observations.aggregate(
            _signal_pipeline(user_id, game_ids)).to_list(length=len(game_ids))
    except Exception as exc:                               # noqa: BLE001
        logger.debug("game signals unavailable: %s", exc)
        return {}
    return {str(r.pop("_id")): r for r in rows if r.get("_id")}


def buckets_for(game: Mapping[str, Any], signal: Mapping[str, Any]) -> List[str]:
    """Every bucket this game belongs to. A game can sit in several."""
    out: List[str] = []
    result = outcome(game)
    best = signal.get("best_eval")
    worst = signal.get("worst_eval")
    if isinstance(best, (int, float)) and best >= WINNING_CP and result == "lost":
        out.append("threw_away_a_win")
    if isinstance(worst, (int, float)) and worst <= -WINNING_CP and result in ("won", "drew"):
        out.append("saved_it")
    # Decisions he took with little time, counted by move_clock's own rule.
    short = bool((signal.get("pressed") or 0) or (signal.get("rushed") or 0))
    if short:
        out.append("short_of_time")
    elif (signal.get("moves") or 0) >= 20:
        # Calm games are in whether or not they went wrong (93, 2026-12-10):
        # a clean one shows the player at their best, and it is the game that
        # breaks a wrong first impression. An earlier version here kept only
        # calm games with errors in them, which quietly made the pack a
        # catalogue of mistakes.
        out.append("plenty_of_time")
    student_rating, theirs = ratings(game)
    if student_rating and theirs:
        if theirs - student_rating >= RATING_GAP:
            out.append("stronger_opponent")
        elif student_rating - theirs >= RATING_GAP:
            out.append("weaker_opponent")
    if result in ("won", "lost"):
        out.append(result)
    return out


def choose_games(games: Sequence[Mapping[str, Any]],
                 signals: Mapping[str, Mapping[str, Any]],
                 limit: int = GAMES_FOR_A_READING) -> List[Dict[str, Any]]:
    """One game per bucket where the data allows, then filled out by recency.

    `games` arrives newest first. Returns `{"game": ..., "why": ...}` in the
    order they will be read, oldest first, so the reading runs forwards in
    time the way a coach going through a student's recent play would.
    """
    picked: Dict[str, Dict[str, Any]] = {}       # game_id -> {game, why}

    # A run of games played one after another, before anything is chosen for
    # variety. 93's best finding came from a run: a player stalemated a won
    # game, then underpromoted in the next two. Picking only for variety takes
    # one game from here and one from there and loses every such thread.
    run = [g for g in games[:CONSECUTIVE_GAMES] if g.get("game_id")]
    for game in run:
        picked[str(game.get("game_id"))] = {
            "game": game, "why": "it is one of a run the student played in a row"}

    for key, why in BUCKETS:
        if len(picked) >= limit:
            break
        for game in games:
            gid = str(game.get("game_id") or "")
            if not gid or gid in picked:
                continue
            if key in buckets_for(game, signals.get(gid) or {}):
                picked[gid] = {"game": game, "why": why}
                break
    for game in games:                            # fill up by recency
        if len(picked) >= limit:
            break
        gid = str(game.get("game_id") or "")
        if gid and gid not in picked:
            picked[gid] = {"game": game, "why": "one of the student's most recent games"}
    order = {str(g.get("game_id")): i for i, g in enumerate(games)}
    return sorted(picked.values(),
                  key=lambda p: -order.get(str(p["game"].get("game_id")), 0))


# -------------------------------------------------------------------- rendering

def _position(fen: Any) -> str:
    """A FEN without its clocks, so two spellings of one position match."""
    parts = str(fen or "").split()
    return " ".join(parts[:4]) if len(parts) >= 4 else str(fen or "")


def _evaluations(analysis: Optional[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """position before the move -> the engine's row about that move.

    Keyed on the position and NOT on the row's place in the array. Prod holds
    two shapes of `move_evaluations`: with the opponent's rows and without
    them. Position-keyed, both shapes give the same answer and a game whose
    opponent rows are missing simply has no verdict on those moves, which is
    true -- we never analysed them.
    """
    rows = ((analysis or {}).get("stockfish_analysis") or {}).get("move_evaluations") or []
    out: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if isinstance(row, Mapping) and row.get("fen_before"):
            out.setdefault(_position(row.get("fen_before")), dict(row))
    return out


def _observation_key(row: Mapping[str, Any]) -> Optional[Tuple[int, bool]]:
    """(move number, True for White) of the move an observation is about.

    Never the stored `ply`. The deriver writes White's move N as ply 2N and
    Black's as 2N-1 (move_observation_deriver.py, the "ply" field), while the
    move rows here count ply 1 = White's first move. Joining the two on ply
    put every note on the OPPONENT's move beside the student's -- a black
    student's note landed on the move before, a white student's on the reply
    after. Seen on a real reading, 2026-12-29: the opponent's 486-second
    think was handed to the AI as the student's, and the letter warned the
    student about a clock they had not used.
    """
    colour = str(row.get("color") or "").lower()
    if colour not in ("white", "black"):
        return None
    white = colour == "white"
    number = row.get("move_number")
    if number is None:
        # Only the stored ply: undo the deriver's own formula, nothing else.
        try:
            ply = int(row.get("ply"))
        except (TypeError, ValueError):
            return None
        number = ply // 2 if white else (ply + 1) // 2
    try:
        number = int(number)
    except (TypeError, ValueError):
        return None
    return (number, white) if number >= 1 else None


def _observations(rows: Iterable[Mapping[str, Any]]) -> Dict[Tuple[int, bool], Dict[str, Any]]:
    out: Dict[Tuple[int, bool], Dict[str, Any]] = {}
    for row in rows or []:
        key = _observation_key(row)
        if key is None:
            continue               # a row we cannot place is left out, never guessed
        out[key] = dict(row)
    return out


def score_text(engine: Mapping[str, Mapping[str, Any]], move: Mapping[str, Any],
               white: Optional[bool], next_own: Optional[Mapping[str, Any]] = None) -> str:
    """The score after this move, from the STUDENT's side, as "+1.2".

    Read from the NEXT move's `eval_before`, not from this move's
    `eval_after`: the stored after-frame is inconsistent between rows
    ([[project_eval_after_frame_is_inconsistent]]), while `eval_before` is
    white-relative on every row. Without a colour nothing is printed rather
    than a number that might have the sign backwards -- reading a
    white-relative score as the student's was a real bug in an earlier
    selector, and it fired on every black player.
    """
    if white is None:
        return ""
    # Best: the engine's own row for the position this move created. That is
    # the score straight after the move, before the opponent answers.
    raw = (engine.get(_position(move.get("fen_after"))) or {}).get("eval_before")
    after_reply = False
    if not isinstance(raw, (int, float)):
        # The opponent's rows are missing in this game's shape. The next thing
        # we know is the student's OWN next decision, which is after the
        # opponent has replied -- so it is labelled, or the coach would blame
        # the student for the opponent's move (93, 2026-12-10).
        raw = (engine.get(_position((next_own or {}).get("fen_before")))
               or {}).get("eval_before")
        after_reply = True
    if not isinstance(raw, (int, float)):
        return ""
    cp = int(raw) if white else -int(raw)
    return f"  [{cp / 100:+.1f} after their reply]" if after_reply \
        else f"  [{cp / 100:+.1f}]"


def engine_moves(analysis: Optional[Mapping[str, Any]]) -> List[str]:
    """Every move the ENGINE named in this game: its choices and its lines.

    The letter is allowed to mention these. A coach writing "Nxe5 would have
    won the pawn back" is quoting the engine's own suggestion, and a check
    that only knew moves actually PLAYED would call that an invention and
    throw away a true letter (ad, 2026-12-10).
    """
    out: List[str] = []
    rows = ((analysis or {}).get("stockfish_analysis") or {}).get("move_evaluations") or []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        best = str(row.get("best_move") or "").strip()
        if best and best not in out:
            out.append(best)
        for san in punishment_line(row).split():
            if san and san not in out:
                out.append(san)
    return out


def punishment_line(row: Mapping[str, Any], how_many: int = 5) -> str:
    """The engine's line after the move the student played, in notation.

    This is the half that says WHY the move was bad, which the better move
    alone does not. The stored entries are not reliably SAN -- the shipped
    reader at `analysis_interpreter.py:922` tries SAN and then UCI -- so the
    line is replayed on the board and written out as SAN whatever was stored.
    """
    pv = row.get("pv_after_played") or []
    fen = str(row.get("fen_before") or "")
    if not pv or not fen:
        return ""
    try:
        board = chess.Board(fen)
        played = str(row.get("move_uci") or "")
        if played:
            board.push(chess.Move.from_uci(played))
        else:
            board.push(board.parse_san(str(row.get("move") or "")))
    except Exception:                                      # noqa: BLE001
        return ""
    out: List[str] = []
    for entry in list(pv)[:how_many]:
        pushed = False
        for parse in (board.parse_san, chess.Move.from_uci):
            try:
                move = parse(str(entry))
                out.append(board.san(move))
                board.push(move)
                pushed = True
                break
            except Exception:                              # noqa: BLE001
                continue
        if not pushed:
            break
    return " ".join(out)


def _engine_note(row: Mapping[str, Any]) -> str:
    """What the engine says about this move, or "" when it agreed.

    cp_loss, never `eval_after`: the stored after-frame must not be used for
    severity. Mate scores inflate cp_loss, so the number is reported as what
    it is -- a distance from the engine's choice -- and never ranked here.
    """
    try:
        loss = int(row.get("cp_loss") or 0)
    except (TypeError, ValueError):
        return ""
    if loss < 20:
        return ""
    better = str(row.get("best_move") or "").strip()
    quality = str(row.get("evaluation") or "").strip()
    bits = []
    if better:
        bits.append(f"{better} was better")  # allow-noncentral-caption
    if quality:
        bits.append(quality)
    # No centipawn number (93, 2026-12-10): the scores on each line already
    # show the damage, and a number here can leak into the letter, which is
    # written for a twelve-year-old.
    note = "  <- " + "; ".join(bits) if bits else ""
    line = punishment_line(row)
    if line:
        note += f"; the engine then plays {line}"
    return note


def printed_line(engine: Mapping[str, Any], row: Mapping[str, Any],
                 student_white: Optional[bool]) -> List[str]:
    """The engine line game_text printed after this move, as SAN, or [].

    Same rule as game_text: only the student's own moves carry an engine note,
    and only when _engine_note printed one."""
    if row.get("white") is not student_white:
        return []
    engine_row = engine.get(_position(row.get("fen_before"))) or {}
    if "the engine then plays" not in _engine_note(engine_row):
        return []
    return punishment_line(engine_row).split()


def printed_verdict(engine: Mapping[str, Any], row: Mapping[str, Any],
                    student_white: Optional[bool]) -> Dict[str, Optional[str]]:
    """{"better": the move the text called better, "verdict": the word it
    printed (mistake, blunder, good...)} for this move, each None when the
    text printed none. "noted" says whether the move had an engine note at
    all; a student move without one was within a fifth of a pawn of the
    engine's choice. Same rule as game_text and _engine_note."""
    out: Dict[str, Optional[str]] = {"better": None, "verdict": None, "noted": None}
    if row.get("white") is not student_white:
        return out
    engine_row = engine.get(_position(row.get("fen_before"))) or {}
    if not engine_row:
        return out
    note = _engine_note(engine_row)
    out["noted"] = "yes" if note else "no"
    if note:
        better = str(engine_row.get("best_move") or "").strip()
        quality = str(engine_row.get("evaluation") or "").strip()
        out["better"] = better or None
        out["verdict"] = quality.lower() or None
    return out


def game_text(entry: Mapping[str, Any],
              analysis: Optional[Mapping[str, Any]] = None,
              number: Optional[int] = None,
              moves: Optional[Sequence[Mapping[str, Any]]] = None,
              observations: Optional[Sequence[Mapping[str, Any]]] = None) -> str:
    """One game as text a model can read: the header, then every move.

    The real game id never appears here. 4f needs the ids to check the facts
    and gets them from `game_ids`; the AI is given a game NUMBER, because an
    id in the text is something it can neither use nor verify.
    """
    game = entry.get("game") or {}
    white = user_is_white(game)
    student_rating, theirs = ratings(game)
    if moves is None:
        moves = _clock_pairs(str(game.get("pgn") or ""),
                             increment_seconds(game.get("time_control")))
    engine = _evaluations(analysis)

    head = f"GAME {number}" if number else "GAME"
    lines = [f"{head} -- picked because {entry.get('why') or 'it is recent'}"]
    side = "white" if white else "black" if white is False else "an unknown colour"
    played = str(game.get("played_at_utc") or "")[:10]
    lines.append(
        f"The student played {side}"
        + (f", rated {student_rating}" if student_rating else "")
        + (f", against {theirs}" if theirs else "")
        + (f". {game.get('time_control')}" if game.get("time_control") else "")
        + (f". {played}" if played else "")
        + f". They {outcome(game)}"
        + (f" by {game.get('termination')}" if game.get("termination") else "")
        + "."
    )
    if game.get("opening"):
        lines.append(f"Opening: {game.get('opening')}.")
    if not moves:
        lines.append("(The moves of this game could not be read.)")
        return "\n".join(lines)

    # The student's own moves in order, so a move can find their NEXT decision
    # when the opponent's engine row is missing from this game's shape.
    own = [i for i, r in enumerate(moves) if r["white"] is white]
    next_own = {}
    for a, b in zip(own, own[1:]):
        next_own[a] = moves[b]

    opponent = opponent_notes(observations or [], moves, white)
    for i, row in enumerate(moves):
        theirs = row["white"] is white
        prefix = (f"{row['move_number']}." if row["white"]
                  else f"{row['move_number']}...")
        engine_row = engine.get(_position(row.get("fen_before"))) or {}
        note = _engine_note(engine_row) if theirs else ""
        ply_id = move_id(number, row["ply"])
        lines.append(f"[{ply_id}] {prefix} {row['san']}"
                     + clock_text(row["before_seconds"], row["spent_seconds"])
                     + score_text(engine, row, white, next_own.get(i))
                     + note)
        for fact_id, text in board_facts(number, row):
            lines.append(f"    {fact_id} {text}")
        said = opponent.get(row["ply"])
        if said:
            lines.append(f"    {ply_id}.opp {said}")
    return "\n".join(lines)


# ------------------------------------------------- the board facts, with their ids
#
# SCOPE_1_4_2 (HUMAN_COACHING_INTELLIGENCE, signed 30 Dec). Every move gets an
# id, [G2:P19], and every board fact printed under it gets one too, G2:P19.3.
# The AI has to cite them, and coach_reading checks each cited claim against
# the very facts and positions behind the id. The facts come from
# services/position_change.py, the same function that stores them on the move
# rows (schema 29), so the pack and the rows cannot disagree; they are
# computed here from the moves rather than read from the rows so a game whose
# rows predate schema 29 still gets them.

#: Which facts the AI is shown. All of them would bury the game: a coach
#: points at a piece that is loose, a line that opened onto a piece, a piece
#: that lost its guard -- not at every pawn that can now be attacked.
_SHOWN = ("line_opened", "now_winnable", "still_winnable", "no_longer_winnable",
          "now_undefended")


def move_id(number: Optional[int], ply: int) -> str:
    return f"G{number or 1}:P{ply}"


def board_facts(number: Optional[int], row: Mapping[str, Any]) -> List[Tuple[str, str]]:
    """[(id, text)] for the facts shown under this move, numbered 1.. in order."""
    from services.position_change import changes
    out: List[Tuple[str, str]] = []
    for fact in changes(str(row.get("fen_before") or ""), str(row.get("uci") or "")):
        if not _shown(fact, row):
            continue
        out.append((f"{move_id(number, row['ply'])}.{len(out) + 1}", fact["text"]))
    return out


def _shown(fact: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    kind = fact.get("kind")
    if kind not in _SHOWN:
        return False
    if kind in ("line_opened", "now_undefended", "no_longer_winnable"):
        # Onto, or about, a piece -- not a pawn.
        square = fact.get("target") or fact.get("square")
        board = row.get("fen_after") if kind != "no_longer_winnable" else row.get("fen_before")
        try:
            piece = chess.Board(str(board)).piece_at(chess.parse_square(str(square)))
        except Exception:                                  # noqa: BLE001
            return False
        if piece is None or piece.piece_type == chess.PAWN:
            return False
        if kind == "no_longer_winnable" and "now safe" not in str(fact.get("text")):
            return False                    # a piece that was taken is in the moves
    return True


def opponent_notes(observations: Sequence[Mapping[str, Any]],
                   moves: Sequence[Mapping[str, Any]],
                   student_white: Optional[bool]) -> Dict[int, str]:
    """{ply of the opponent's move: what our records say about it}.

    The student's row keeps the opponent's move just before it as
    `opponent_previous` (move_observation_deriver.py). For a Black student
    that is White's move with the same number; for a White student, Black's
    move one number lower. The stored SAN must match the move in the game,
    or the note is left out rather than put on the wrong move.
    """
    if student_white is None:
        return {}
    by_key = {(m["move_number"], bool(m["white"])): m for m in moves}
    out: Dict[int, str] = {}
    for row in observations or []:
        key = _observation_key(row)
        prev = row.get("opponent_previous")
        if key is None or not isinstance(prev, Mapping) or key[1] != student_white:
            continue
        number = key[0] if not student_white else key[0] - 1
        move = by_key.get((number, not student_white))
        if move is None or bare_san(prev.get("move_san")) != bare_san(move.get("san")):
            continue
        side = "White" if move["white"] else "Black"
        bits = []
        if prev.get("blundered"):
            bits.append(f"the engine calls this a blunder by {side}")
        squares = [str(s) for s in (prev.get("threat_squares") or []) if s]
        if prev.get("created_threat") and squares:
            bits.append(f"it made a new threat on {', '.join(squares)}")
        if bits:
            out[move["ply"]] = "Our records: " + "; ".join(bits) + "."
    return out


def bare_san(san: Any) -> str:
    return str(san or "").rstrip("+#")


def detector_text(entries: Sequence[Mapping[str, Any]],
                  observations: Mapping[str, Sequence[Mapping[str, Any]]],
                  moves: Mapping[str, Sequence[Mapping[str, Any]]],
                  engines: Optional[Mapping[str, Mapping[str, Any]]] = None) -> str:
    """Which moves our software stopped on, as its own section after the games.

    Kept out of the moves on purpose (93, 2026-12-10): under the moves it
    reads as fact while the coach is forming its own view. 210 of the 222
    registered detectors are in shadow precisely because they are not trusted
    to speak to a student yet, so the heading says what this is.

    And no detector NAMES. "Overconfidence" is a motive, not an observation,
    and a model given a motive repeats it as though someone had seen it. The
    move is pointed at, with what the board and the clock say about it; the
    reason is the coach's to find.
    """
    # 93's words, kept verbatim: they wanted this heading whatever else changed.
    lines = [detector_sentences().get("_heading")
             or ("Notes from our software. Often wrong: look at the board "
                 "before believing one, and leave out any that don't help.")]
    any_found = False
    engines = engines or {}
    for i, entry in enumerate(entries, start=1):
        gid = str((entry.get("game") or {}).get("game_id") or "")
        rows = _observations(observations.get(gid) or [])
        by_move = {(m["move_number"], bool(m["white"])): m
                   for m in (moves.get(gid) or [])}
        engine = engines.get(gid) or {}
        found_here: List[str] = []
        for key in sorted(rows, key=lambda k: (k[0], not k[1])):
            if not fired_count(rows[key]):
                continue
            move = by_move.get(key) or {}
            where = (f"{move.get('move_number')}{'.' if move.get('white') else '...'} "
                     f"{move.get('san')}" if move.get("san")
                     else f"{key[0]}{'.' if key[1] else '...'} (move not in the game text)")
            said = what_each_detector_saw(rows[key])
            facts = what_was_seen(
                rows[key], move,
                engine.get(_position(move.get("fen_before"))) if move else None)
            if said:
                found_here.append(f"  {where}: " + "; ".join(said)
                                  + (f" ({facts})" if facts else ""))
            else:
                found_here.append(f"  {where}" + (f": {facts}" if facts else ""))
        if found_here:
            any_found = True
            lines.append(f"Game {i}:")
            lines.extend(found_here)
    if not any_found:
        return ""
    return "\n".join(lines)


def student_text(student: Any) -> str:
    """The student summary the AI already gets, as text above the games."""
    if student is None:
        return ""
    get = (student.get if isinstance(student, Mapping)
           else lambda k, d=None: getattr(student, k, d))
    lines = ["THE STUDENT"]
    if get("rating"):
        lines.append(f"Rating about {get('rating')}.")
    if get("wants"):
        lines.append(f"They say: \"{get('wants')}\"")
    for item in (get("past_answers") or ())[:6]:
        said = (item or {}).get("said")
        about = (item or {}).get("about")
        if said:
            lines.append(f"They said about {about}: \"{said}\"")
    for item in (get("known_difficulties") or ())[:4]:
        lines.append(f"They have agreed before to having trouble {item}.")
    read = get("game_read") or {}
    if read.get("games_read"):
        lines.append(f"Their file was built from {read['games_read']} analysed games.")
    for play in (read.get("plays") or [])[:4]:
        line = play.get("line")
        if line:
            lines.append(
                f"As {play.get('side')} they play {line}"
                + (f"; there they played {play.get('his_move')} where "  # allow-noncentral-caption
                   f"{play.get('better')} was better"  # allow-noncentral-caption
                   if play.get("his_move") else ""))
    if len(lines) == 1:
        return ""
    return "\n".join(lines)


HEADER = (
    "What follows is {n} of one student's own games, chosen for variety, not "
    "to fit anything already believed about them. Each game says why it was "
    "picked. On every move: the clock that side had when it started thinking, "
    "how long it took, and in [ ] the score after the move from the STUDENT's "
    "side. Where that score says \"after their reply\" it is the position at "
    "the student's NEXT turn, so some of it is the opponent's doing and not "
    "theirs. \"<-\" is the engine disagreeing with the STUDENT's move, with the "
    "move it preferred and the line it then plays. Under the opponent's move, "
    "\"Our records\" says when the engine called it a blunder or when it made "
    "a new threat; otherwise the opponent's moves carry no engine verdict. "
    "Every move has an id in [ ], such as [G1:P19], and the board facts printed "
    "under a move have ids such as G1:P19.2. Those facts were worked out by a "
    "program from the position and are true; cite the ids of the facts and "
    "moves that support each fact you state. Read the games first. "
    "What we already believe about the student comes after them, and so does "
    "what our own software guessed."
)


# ----------------------------------------------------------------------- the API

async def gather_for_reading(db, user_id: str,
                             limit: int = GAMES_FOR_A_READING,
                             student: Any = None) -> Dict[str, Any]:
    """About ten whole games of one student, as text, with who they are below them.

    `student` is an existing `StudentContext`; when it is not passed this
    reads it from the one place it already lives, so there is no second
    answer to "what do we know about this student".
    """
    projection = {
        "_id": 0, "game_id": 1, "pgn": 1, "user_color": 1, "result": 1,
        "game_outcome": 1, "white_rating": 1, "black_rating": 1,
        "time_control": 1, "played_at_utc": 1, "opening": 1, "termination": 1,
    }
    try:
        games = await db.games.find(
            {"user_id": user_id, "is_analyzed": True}, projection
        ).sort("played_at_utc", -1).limit(SCAN_GAMES).to_list(length=SCAN_GAMES)
    except Exception as exc:                               # noqa: BLE001
        logger.debug("games unavailable: %s", exc)
        games = []
    if not games:
        return {"text": "", "games": [], "chars": 0, "game_ids": []}

    signals = await game_signals(db, user_id, [str(g.get("game_id")) for g in games])
    chosen = choose_games(games, signals, limit=limit)
    ids = [str(c["game"].get("game_id")) for c in chosen]

    # Only now, and only for these: a game_analyses document is ~300 KB.
    analyses: Dict[str, Dict[str, Any]] = {}
    try:
        rows = await db.game_analyses.find(
            {"game_id": {"$in": ids}},
            {"_id": 0, "game_id": 1, "stockfish_analysis.move_evaluations": 1},
        ).to_list(length=len(ids))
        analyses = {str(r.get("game_id")): r for r in rows}
    except Exception as exc:                               # noqa: BLE001
        logger.debug("analyses unavailable: %s", exc)

    observations: Dict[str, List[Dict[str, Any]]] = {}
    try:
        rows = await db.move_observations.find(
            {"user_id": user_id, "game_id": {"$in": ids}},
            {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1, "color": 1,
             "detectors.fired": 1,
             # SCOPE_1_4_2 change 1: the opponent's move as the row keeps it.
             "opponent_previous.move_san": 1, "opponent_previous.blundered": 1,
             "opponent_previous.created_threat": 1,
             "opponent_previous.threat_squares": 1},
        ).to_list(length=4000)
        for row in rows:
            observations.setdefault(str(row.get("game_id")), []).append(row)
    except Exception as exc:                               # noqa: BLE001
        logger.debug("observations unavailable: %s", exc)

    if student is None:
        try:
            from services.coaching_conversation_runtime import build_student_context
            student = await build_student_context(db, user_id)
        except Exception as exc:                           # noqa: BLE001
            logger.debug("student context unavailable: %s", exc)

    # Games first, then our labels: the coach should form its own view before
    # it meets anything we already decided about him (93, 2026-12-10).
    blocks = [HEADER.format(n=len(chosen))]
    move_rows: Dict[str, List[Dict[str, Any]]] = {}
    for i, entry in enumerate(chosen, start=1):
        gid = str(entry["game"].get("game_id"))
        increment = increment_seconds(entry["game"].get("time_control"))
        move_rows[gid] = _clock_pairs(str(entry["game"].get("pgn") or ""), increment)
        blocks.append(game_text(entry, analyses.get(gid), number=i,
                                moves=move_rows[gid],
                                observations=observations.get(gid)))
    said = student_text(student)
    if said:
        blocks.append(said)
    guessed = detector_text(chosen, observations, move_rows,
                            {gid: _evaluations(analyses.get(gid))
                             for gid in move_rows})
    if guessed:
        blocks.append(guessed)
    text = "\n\n".join(blocks)
    return {
        "text": text,
        "chars": len(text),
        "game_ids": ids,
        # `moves` is what the fact checker reads. It must be the SAME rows the
        # text was rendered from, or the check would be against a second
        # reading of the game rather than against what the AI was shown.
        "games": [{
            "game_id": str(c["game"].get("game_id")),
            "why": c["why"],
            "moves": [{"move_number": m["move_number"], "white": m["white"],
                       "san": m["san"], "uci": m["uci"],
                       "fen_before": m["fen_before"],
                       "ply": m["ply"], "fen_after": m["fen_after"],
                       "before_seconds": m["before_seconds"],
                       "spent_seconds": m["spent_seconds"],
                       # The engine line the text printed after this move
                       # ("the engine then plays ..."), as SAN, or []. The
                       # checker proves "who takes what in the line" on it.
                       "line": printed_line(
                           _evaluations(analyses.get(str(c["game"].get("game_id")))),
                           m, user_is_white(c["game"])),
                       # The "<- X was better; mistake" note, when printed.
                       **printed_verdict(
                           _evaluations(analyses.get(str(c["game"].get("game_id")))),
                           m, user_is_white(c["game"]))}
                      for m in move_rows.get(str(c["game"].get("game_id")), [])],
            # Every id the text printed, and what it says: the checker reads
            # these and nothing else (SCOPE_1_4_2 change 4).
            "evidence": evidence_for(n, move_rows.get(str(c["game"].get("game_id")), []),
                                     observations.get(str(c["game"].get("game_id"))),
                                     user_is_white(c["game"])),
            "student_is_white": user_is_white(c["game"]),
            # Both ratings, because the text prints them and so the AI can
            # quote them. 93's second Sonnet run put the student at "1693 or
            # lower" in a game whose header says 1704; without the number
            # here the checker has nothing to compare against (2026-12-10).
            "student_rating": ratings(c["game"])[0],
            "opponent_rating": ratings(c["game"])[1],
            # What the engine itself proposed here, so a letter quoting the
            # better move is not mistaken for an invented one.
            "engine_moves": engine_moves(analyses.get(str(c["game"].get("game_id")))),
        } for n, c in enumerate(chosen, start=1)],
    }


def evidence_for(number: int, moves: Sequence[Mapping[str, Any]],
                 observations: Optional[Sequence[Mapping[str, Any]]],
                 student_white: Optional[bool]) -> Dict[str, Dict[str, Any]]:
    """{id: {"ply": n, "text": ...}} for every id game_text printed."""
    out: Dict[str, Dict[str, Any]] = {}
    opponent = opponent_notes(observations or [], moves, student_white)
    for row in moves:
        ply_id = move_id(number, row["ply"])
        out[ply_id] = {"ply": row["ply"], "text": row["san"]}
        for fact_id, text in board_facts(number, row):
            out[fact_id] = {"ply": row["ply"], "text": text}
        if row["ply"] in opponent:
            out[f"{ply_id}.opp"] = {"ply": row["ply"], "text": opponent[row["ply"]]}
    return out
