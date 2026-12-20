"""student_evidence.py -- what a student's own games prove, for the coach to say.

2026-12-09. Two questions the stored coach file cannot answer:

  * why he loses. Nothing stores a reason for a loss, but the pieces are there:
    the result, the engine's score before each of his moves, and the detectors
    trusted to plan his training. For each lost game, find the last moment he
    still stood about level; the move he played there is the one that turned it.
    If three or more of his lost games, and one in five, turned on the same
    proven thing, that is an answer. If not, there is none, and the coach says so.
  * one true example of what he is working on, so that two students with the same
    objective do not hear the same sentence.

Nothing here guesses. A turning move with no trusted detector on it, and no
piece that could be taken and was, counts as "not known". Read once per chat, a
bounded number of games, never `game_analyses`.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import chess

from services.coach_plan_service import RESULTS_LOST_FLOOR, mover_eval, quality_id
from services.game_outcome import lost_on_time, user_lost
from services.player_coach_file import DECIDING_CP, dedupe_games
from services.player_coach_habit import EVIDENCE_GAMES, HABIT_GAMES
from services.standard_chess import without_variants

LOST_CP = -200            # he is losing from here on
MIN_LOST = 5              # fewer lost games than this say nothing either way
_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}

_WHAT = {
    "piece_safety": "he left a piece where it could be taken.",
    "king_safety": "his king was under attack and he did not deal with it.",
    "missed_tactic": "he had something to win and missed it.",
    "time_management": "his time ran out, and he was not losing on the board.",
}
_TO_FIND = {"fork": "a fork", "skewer": "a skewer", "mate": "a checkmate"}
# The board prover that must agree before a stored label's motif is said
# (tactic_opportunity, Lichess-validated). The label alone is not enough:
# G-S11-02 19...d4 is stored as missed_skewer, and neither the skewer prover
# nor Stockfish 17.1 at depth 22 (best 19...R2xe3 20.fxe3 Ne5) sees one there.
# Pin has no prover that holds up (tactic_opportunity: 50.9% on Lichess), so a
# pin is never named. Mate is proved only in one move.
_PROVERS = {"fork": "fork_moves", "skewer": "skewer_moves", "mate": "mate_in_one_moves"}

_GAME = {"_id": 0, "game_id": 1, "result": 1, "user_color": 1, "termination": 1,
         "platform": 1, "platform_game_id": 1, "url": 1, "pgn": 1, "opening": 1,
         "played_at_utc": 1}
_MOVE = {"_id": 0, "game_id": 1, "ply": 1, "eval_before": 1, "cp_loss": 1, "color": 1,
         "fen_before": 1, "move_uci": 1, "missed_pattern": 1, "subtype": 1,
         # cognitive_gap_subtypes.king_label_is_backed reads it.
         "deriver_identity.dependencies.cognitive_gap_subtypes": 1}


def _piece(board: chess.Board, square: int) -> str:
    piece = board.piece_at(square)
    return chess.piece_name(piece.piece_type) if piece else "piece"


def taken_piece(row: Mapping[str, Any], next_row: Optional[Mapping[str, Any]]) -> Optional[str]:
    """"rook on g8": a piece he left hanging and his opponent then took, for
    clearly more than he got. None when the board does not show exactly that."""
    from services.first_steps import is_hanging

    if not next_row:
        return None
    try:
        board = chess.Board(row["fen_before"])
        move = chess.Move.from_uci(row["move_uci"])
        if move not in board.legal_moves:
            return None
        me, won = board.turn, board.piece_at(move.to_square)
        board.push(move)
        after = chess.Board(next_row["fen_before"])
    except (KeyError, TypeError, ValueError):
        return None
    for square, piece in board.piece_map().items():
        if piece.color != me or piece.piece_type not in _VALUE or not is_hanging(board, square):
            continue
        taker = after.piece_at(square)
        if taker is None or taker.color == me or taker.piece_type not in _VALUE:
            continue
        net = _VALUE[piece.piece_type] - (_VALUE.get(won.piece_type, 0) if won else 0)
        if board.attackers(me, square):              # he takes back
            net -= _VALUE[taker.piece_type]
        if net >= 2:
            return f"{chess.piece_name(piece.piece_type)} on {chess.square_name(square)}"
    return None


def proved_motif(board: chess.Board, subtype: Any, played: Optional[chess.Move] = None) -> Optional[str]:
    """The motif a stored subtype names ("skewer"), only when the board
    proves it now: its prover finds the tactic in this position, and the move
    he played was not it. None otherwise, and on any failure."""
    name = str(subtype or "").replace("missed_", "")
    moves = _proved_moves(board, name)
    return name if moves and played not in moves else None


def _proved_moves(board: chess.Board, name: str) -> List[chess.Move]:
    """The moves the motif's prover finds in this position; [] when it has
    no prover or fails."""
    prover = _PROVERS.get(name)
    if not prover:
        return []
    try:
        from services import tactic_opportunity as to

        return list(getattr(to, prover)(board))
    except Exception:                                           # noqa: BLE001
        return []


def king_under_attack(board: chess.Board) -> bool:
    """His king is under attack on this board: he is in check, or, if he
    passed, his opponent would mate in one. The stored label is not enough:
    in the cohort check (17 Dec) G-S04-01 23.Qh6, G-S06-09 26...Bb7 and
    G-S07-14 18.Nh4 are stored as ignored_king_attack, and on none of those
    boards was anything aimed at his king (Stockfish 17.1, his opponent to
    move again: Rxf8 his queen, Re7 and Rad8 worth nothing)."""
    if board.is_check():
        return True
    passed = board.copy(stack=False)
    passed.push(chess.Move.null())
    return bool(_proved_moves(passed, "mate"))


def shows_the_idea(row: Mapping[str, Any], topic: str) -> bool:
    """Whether this move may be shown as an example under the topic.

    An example shown under a label has to show that label on the board: the
    rule and the check of 1042b9c8a (coach_plan_service.pattern_targets, the
    check the plan's moments use), reused, not a second one. Under
    missed_tactic ("see if there's something to win") the stored motif must
    be proved on this board (proved_motif), and a move that proves it must
    hit two pieces (pattern_targets); a mate is proved by the board in one.
    G-S11-02 19...d4 fails: nothing to win, the point was his rook on e2
    under attack. Under king_safety ("his king was under attack") the board
    must show his king under attack (king_under_attack). piece_safety's words
    are read off the board already."""
    if topic not in ("missed_tactic", "king_safety"):
        return True
    from services.coach_plan_service import PATTERN_MIN_TARGETS, pattern_targets

    try:
        board = chess.Board(row["fen_before"])
        played = chess.Move.from_uci(row["move_uci"])
    except (KeyError, TypeError, ValueError):
        return False
    if topic == "king_safety":
        return king_under_attack(board)
    name = proved_motif(board, row.get("subtype"), played)
    if name is None:
        return False
    if name == "mate":
        return True
    return any(len(pattern_targets(board, m.uci(), name, board.turn)) >= PATTERN_MIN_TARGETS
               for m in _proved_moves(board, name))


def _topic_of(row: Mapping[str, Any]) -> Optional[str]:
    parts = str(quality_id(row) or "").split(":")
    return parts[1] if len(parts) == 3 and parts[1] in _WHAT else None


def _detail(row: Mapping[str, Any], topic: str, taken: Optional[str] = None) -> str:
    """One thing that happened, in words, read off the position."""
    try:
        board = chess.Board(row["fen_before"])
        move = chess.Move.from_uci(row["move_uci"])
        san = board.san(move)
    except (KeyError, TypeError, ValueError, AssertionError):
        return ""
    in_one = f"In one of his games, with {'White' if board.turn == chess.WHITE else 'Black'}, "
    if topic == "piece_safety":
        where = taken or f"{_piece(board, move.from_square)} on {chess.square_name(move.to_square)}"
        return f"{in_one}his {where} could be taken" + (", and it was." if taken else ".")
    if topic == "missed_tactic":
        motif = proved_motif(board, row.get("subtype"), move)
        if motif:
            return f"{in_one}there was {_TO_FIND[motif]} to find and he played {san}."
        return f"{in_one}there was a better move and he played {san}."
    if topic == "king_safety":
        if king_under_attack(board):
            return f"{in_one}his king was under attack and he played {san}."
        return f"{in_one}there was a better move and he played {san}."
    return ""


def _where(row: Mapping[str, Any]) -> Dict[str, Any]:
    """The game and move an example came from, so a page can open it there."""
    try:
        move = int(str(row.get("fen_before") or "").split()[5])
    except (IndexError, ValueError):
        move = None
    return {"game_id": row.get("game_id"), "move": move}


def _turning_move(rows: Sequence[Mapping[str, Any]], color: str) -> Optional[int]:
    """Index of the move after which he never stood level again, or None."""
    evals = [mover_eval(r.get("eval_before"), color) for r in rows]
    if not evals or any(e is None for e in evals):
        return None
    last = max((i for i, e in enumerate(evals) if e >= RESULTS_LOST_FLOOR), default=None)
    if last is None:
        return None
    if last + 1 < len(evals):
        after = evals[last + 1]
    else:
        # His last move of the game: no move of his comes after it, so read the
        # position it left (eval before minus what it cost). Without this a
        # game lost by its final move had no turning move (13 of 86 lost games
        # without one, local cohort).
        after = evals[last] - (rows[last].get("cp_loss") or 0)
    if after > LOST_CP:
        return None
    return last if (rows[last].get("cp_loss") or 0) >= DECIDING_CP else None


def deciding_move(evals: Sequence[Mapping[str, Any]], color: str) -> Optional[Mapping[str, Any]]:
    """His move after which he never stood level again, or None.

    `evals` is a game's stored move_evaluations, both sides; only his own
    moves count. The one answer every line about a game's turning point
    reads: the Games list said "let it slip on move 22" (the biggest single
    drop, 22.Nd2, after which the opponent missed the win), "Winning until
    move 25" (the first move he stood below -1.5) and opened the review on
    move 25, for a game lost by 24.Nxf1 (report, 15 Dec)."""
    rows = [e for e in evals or () if not e.get("is_opponent_move")]
    i = _turning_move(rows, color or "white")
    return rows[i] if i is not None else None


def turning_move(evals: Sequence[Mapping[str, Any]], color: str,
                 result: str) -> Optional[Mapping[str, Any]]:
    """deciding_move, for a page that says "the game turned here".

    Only a lost game has one: he can stand lost on the board and still win on
    the clock (7 of the 466 local games), and that game did not turn there."""
    game = {"user_color": color or "white", "result": result}
    return deciding_move(evals, color) if user_lost(game) else None


def _ran_out_of_time(game: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> bool:
    """He lost on the clock in a game he was not losing."""
    if not lost_on_time(game) or not rows:
        return False
    before = mover_eval(rows[-1].get("eval_before"), game.get("user_color") or "white")
    return before is not None and before - (rows[-1].get("cp_loss") or 0) > LOST_CP


def losses(games: Sequence[Mapping[str, Any]],
           rows: Mapping[str, Sequence[Mapping[str, Any]]]) -> Optional[Dict[str, Any]]:
    """What his lost games turned on. `games` newest first, all read."""
    lost = [g for g in games if user_lost(g)]
    if len(lost) < MIN_LOST:
        return None
    found: Dict[str, List[str]] = defaultdict(list)      # topic -> detail, newest first
    where: Dict[str, Dict[str, Any]] = {}                 # topic -> its newest example
    for game in lost:
        moves = rows.get(game["game_id"]) or []
        if _ran_out_of_time(game, moves):
            found["time_management"].append("")
            continue
        i = _turning_move(moves, game.get("user_color") or "white")
        if i is None:
            continue
        nxt = moves[i + 1] if i + 1 < len(moves) else None   # his last move has none
        topic, taken = _topic_of(moves[i]), taken_piece(moves[i], nxt)
        if taken:                                # what the board shows comes first
            topic = "piece_safety"
        if topic:
            found[topic].append(_detail(moves[i], topic, taken))
            if taken or shows_the_idea(moves[i], topic):
                # The example said and linked is one that shows it (see
                # shows_the_idea); the count is every game it turned on.
                where.setdefault(topic, {"detail": found[topic][-1], **_where(moves[i])})
    out: Dict[str, Any] = {"window": len(games), "lost": len(lost), "cause": None}
    if found:
        topic, details = max(found.items(), key=lambda kv: len(kv[1]))
        if len(details) >= EVIDENCE_GAMES and len(details) * 5 >= len(lost):
            # No example that shows it: no example (the words stay).
            out["cause"] = {"topic": topic, "in_games": len(details), "what": _WHAT[topic],
                            "detail": "", **where.get(topic, {})}
    return out


def own_games(games: Sequence[Mapping[str, Any]],
              rows: Mapping[str, Sequence[Mapping[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """Per objective: in how many of his games it came up, and the newest
    time that shows it on the board (shows_the_idea). A topic with no such
    move is left out: no example is better than one under the wrong label."""
    counted: Dict[str, Dict[str, Any]] = {}
    for game in games:
        seen: set = set()
        for row in rows.get(game["game_id"]) or []:
            topic = _topic_of(row)
            if topic is None:
                continue
            detail = _detail(row, topic)
            if not detail:
                continue
            entry = counted.setdefault(topic, {"in_games": 0, "of_games": len(games)})
            if "detail" not in entry and shows_the_idea(row, topic):
                # The newest move that shows the idea is the example.
                entry.update(detail=detail, **_where(row))
            if topic not in seen:
                seen.add(topic)
                entry["in_games"] += 1
    out = {topic: entry for topic, entry in counted.items() if "detail" in entry}
    flagged = sum(lost_on_time(g) for g in games)
    if flagged:
        out["time_management"] = {
            "in_games": flagged, "of_games": len(games),
            "detail": "In one of his games, his time ran out."}
    return out


async def recent_games(db: Any, user_id: str) -> List[Dict[str, Any]]:
    """His newest analysed games, newest first: the games the coach reads
    (HABIT_GAMES of them, no variants, no repeats, no coach games)."""
    games = await db.games.find(
        {"user_id": user_id, "is_analyzed": True}, _GAME,
    ).sort("played_at_utc", -1).limit(HABIT_GAMES + 10).to_list(None)
    return [g for g in dedupe_games(without_variants(games))
            if g.get("platform") not in ("coach", "chessguru")][:HABIT_GAMES]


def his_moves_named(games: Sequence[Mapping[str, Any]], sans: Iterable[str],
                    number: Optional[int] = None) -> List[Dict[str, Any]]:
    """Every move of his in `games` written as one of `sans` (check signs
    ignored), at full move `number` when one is given: [{"game_id", "move"}],
    newest game first. Only his own moves, read off each game's PGN."""
    import io

    import chess.pgn

    wanted = {str(s).rstrip("+#") for s in sans}
    found: List[Dict[str, Any]] = []
    for game in games:
        try:
            parsed = chess.pgn.read_game(io.StringIO(game.get("pgn") or ""))
        except Exception:                                       # noqa: BLE001
            continue
        if parsed is None:
            continue
        board, white = parsed.board(), game.get("user_color") == "white"
        for move in parsed.mainline_moves():
            if (board.turn == chess.WHITE) == white and board.san(move).rstrip("+#") in wanted \
                    and number in (None, board.fullmove_number):
                found.append({"game_id": game.get("game_id"), "move": board.fullmove_number})
            board.push(move)
    return found


async def read_evidence(db: Any, user_id: str) -> Dict[str, Any]:
    """{"losses", "own_games"} from his newest games that have been read."""
    games = await recent_games(db, user_id)
    if not games:
        return {}
    ids = [g["game_id"] for g in games]
    # Every move of a lost game; of the others, only what went wrong.
    lost = [g["game_id"] for g in games if user_lost(g)]
    found = await db.move_observations.find(
        {"user_id": user_id, "$or": [
            {"game_id": {"$in": lost}},
            {"game_id": {"$in": ids}, "missed_pattern": {"$ne": None}}]}, _MOVE).to_list(None)
    from services.cognitive_gap_subtypes import without_unbacked_king_labels

    return evidence_from(games, without_unbacked_king_labels(found))


def evidence_from(games: Sequence[Mapping[str, Any]],
                  found: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    color = {g["game_id"]: g.get("user_color") for g in games}
    rows: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)
    for row in found:
        if row.get("color") in (None, color.get(row.get("game_id"))):
            rows[row["game_id"]].append(row)
    for moves in rows.values():
        moves.sort(key=lambda r: r.get("ply") or 0)
    out: Dict[str, Any] = {}
    why = losses(games, rows)
    if why:
        out["losses"] = why
    mine = own_games(games, rows)
    if mine:
        out["own_games"] = mine
    return out
