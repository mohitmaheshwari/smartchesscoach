"""Build a real `PlayerData` from stored games. The missing loader.

Why this exists
---------------
Ruling D, 2026-12-04, section 6: begin with the shared capabilities that
unblock multiple detectors, starting with clock and session reconstruction.
Section 5 asks, for every behavioural row, "whether complete chronological
history was loaded".

Measured 2026-12-04: for every one of them the answer was no, and not for
want of detectors. `PlayerData` was constructed in exactly two
non-test places -- `detector_test_harness.py:914` and
`scripts/simulate_and_review.py:394` -- and both build a SYNTHETIC actor.
Nothing had ever handed a player detector a real person's games. So the
59 player-scope rows were not failing; they had never been asked.

`run_player_detectors` and `services/player_game_sequence` already exist.
This is the piece between them.

What is stored, and what is derived
-----------------------------------
`MoveFacts` carries a docstring claiming "Every field here is stored
today." Measured against prod over 967 moves of one player, that is not
so, and the difference matters because a detector handed `None` abstains:

  stored, 100%     move_number, cp_loss, eval_before, eval_after,
                   is_best, is_critical, is_sacrifice, fen_before,
                   move_uci, best_move_uci
  stored, 97.4%    time_spent_seconds -> MoveFacts.secs
  NOT stored       is_capture, is_check, forcing, best_was_forcing,
                   had_forcing_options, phase, secs_ratio,
                   plies_since_blunder, available_loss

Eight of those nine are derivable here from `fen_before` plus the two
stored UCI moves, with python-chess and no engine: a capture, a check and
a forcing move are facts about the board. They are computed, not guessed,
and `derivation` on each row records which.

`available_loss` is the one that cannot be derived. It needs the engine's
ranked alternatives (multipv), which analysis does not store, so it stays
None and every row conditioning on it abstains rather than answering from
a worse proxy. That is deliberate: it is the field that separates "he errs
more in winning positions" from "winning positions offer bigger errors",
and a 7.0pp artifact was measured on exactly that confusion.

Read-only. No production caller yet.
"""
from __future__ import annotations

import collections
import logging
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import chess

from services.behaviour_conditioned_rate import GameFacts, MoveFacts, PlayerData

logger = logging.getLogger(__name__)

# Only these come back from game_analyses. The documents run to ~300 KB and
# a full read of them is forbidden; see the standing rule about never
# scanning game_analyses.
MOVE_PROJECTION = [
    "move_number", "move_uci", "best_move_uci", "cp_loss", "eval_before",
    "eval_after", "is_best", "is_critical", "is_sacrifice", "fen_before",
    "time_spent_seconds",
]
GAME_PROJECTION = {
    "_id": 0, "game_id": 1, "rating_gap": 1, "time_control": 1, "result": 1,
    "user_color": 1, "played_at_utc": 1, "date_played_iso": 1,
    "opening_name": 1, "termination": 1, "user_rating": 1,
    "move_time_stats": 1,
}


def _analysis_projection() -> Dict[str, Any]:
    proj: Dict[str, Any] = {"_id": 0, "game_id": 1, "user_id": 1}
    for field in MOVE_PROJECTION:
        proj["stockfish_analysis.move_evaluations.%s" % field] = 1
    return proj


def _phase_of(board: chess.Board, move_number: Optional[int]) -> str:
    """Phase from the board, not from the move number alone.

    Counting pieces is the honest test: a 20-move queenless position with
    six pieces left is an endgame whatever the move number says.
    """
    majors = sum(len(board.pieces(piece_type, colour))
                 for piece_type in (chess.QUEEN, chess.ROOK)
                 for colour in (chess.WHITE, chess.BLACK))
    minors = sum(len(board.pieces(piece_type, colour))
                 for piece_type in (chess.KNIGHT, chess.BISHOP)
                 for colour in (chess.WHITE, chess.BLACK))
    if majors + minors <= 6:
        return "endgame"
    if (move_number or 0) <= 12:
        return "opening"
    return "middlegame"


def _is_forcing(board: chess.Board, move: chess.Move) -> bool:
    """A move is forcing when it checks or captures.

    Both are facts about the board, so this needs no engine and no stored
    field. `forcing` was listed as a stored MoveFacts field and is not one.
    """
    if board.is_capture(move):
        return True
    probe = board.copy(stack=False)
    probe.push(move)
    return probe.is_check()


def _had_forcing_options(board: chess.Board) -> bool:
    """Did the position offer any check or capture at all?"""
    for candidate in board.legal_moves:
        if _is_forcing(board, candidate):
            return True
    return False


def _derive_board_facts(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Everything about the decision that the board alone settles."""
    fen = row.get("fen_before")
    played_uci = row.get("move_uci")
    best_uci = row.get("best_move_uci")
    out: Dict[str, Any] = {
        "is_capture": None, "is_check": None, "forcing": None,
        "best_was_forcing": None, "had_forcing_options": None,
        "phase": "middlegame", "mover": None,
    }
    if not fen or not played_uci:
        return out
    try:
        board = chess.Board(str(fen))
        played = chess.Move.from_uci(str(played_uci))
    except Exception:                                          # noqa: BLE001
        return out
    if played not in board.legal_moves:
        # A stored move that is not legal in its own stored position is a
        # data fault, not something to paper over with a default.
        return out
    out["mover"] = "white" if board.turn == chess.WHITE else "black"
    out["is_capture"] = board.is_capture(played)
    after = board.copy(stack=False)
    after.push(played)
    out["is_check"] = after.is_check()
    out["forcing"] = bool(out["is_capture"] or out["is_check"])
    out["had_forcing_options"] = _had_forcing_options(board)
    out["phase"] = _phase_of(board, row.get("move_number"))
    if best_uci:
        try:
            best = chess.Move.from_uci(str(best_uci))
            if best in board.legal_moves:
                out["best_was_forcing"] = _is_forcing(board, best)
        except Exception:                                      # noqa: BLE001
            pass
    return out


def _game_facts(doc: Mapping[str, Any],
                position: Optional[Any] = None) -> GameFacts:
    # `result` is stored PGN-style ("1-0"), so it cannot say whether THIS
    # player won without their colour. Hand-rolling that mapping left
    # won/lost as None on every game, which silently abstains every
    # post-loss, resilience and tilt row -- the exact detectors ruling D
    # section 1 puts in scope. `game_outcome.user_outcome` is the
    # canonical resolver and already reads colour.
    outcome = None
    try:
        from services.game_outcome import user_outcome
        outcome = str(user_outcome(doc) or "").lower()
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("[player-data] outcome resolution failed: %s", exc)
    won = True if outcome == "win" else False if outcome in ("loss", "draw") else None
    lost = True if outcome == "loss" else False if outcome in ("win", "draw") else None
    played_at = doc.get("played_at_utc") or doc.get("date_played_iso")
    kwargs: Dict[str, Any] = {
        "game_id": str(doc.get("game_id")),
        "rating_gap": doc.get("rating_gap"),
        "time_control": doc.get("time_control"),
        "result": doc.get("result"),
        "user_color": doc.get("user_color"),
        "played_at": str(played_at) if played_at else None,
        "opening_name": doc.get("opening_name"),
        "termination": doc.get("termination"),
        "user_rating": doc.get("user_rating"),
        "won": won,
        "lost": lost,
    }
    if position is not None:
        # Session shape comes from services.player_game_sequence, which
        # already reconstructs it. Nineteen catalogue rows condition on a
        # game's POSITION in a session and it is not in the document.
        for field in ("index_in_session", "session_size",
                      "gap_before_minutes", "wins_before", "losses_before"):
            if hasattr(position, field):
                kwargs[field] = getattr(position, field)
    return GameFacts(**kwargs)


def load_player_data(db: Any, user_id: str, *,
                     limit: Optional[int] = None,
                     ) -> Tuple[PlayerData, Dict[str, Any]]:
    """Load one player's real chronological history.

    Returns the PlayerData and a coverage report. The report is the point
    as much as the data: ruling D section 5 asks for the actual eligible
    sample size and whether the required context was available, and a
    loader that silently defaults a missing field answers that question
    wrongly for every row downstream.
    """
    cursor = db.games.find({"user_id": user_id}, GAME_PROJECTION)
    game_docs = list(cursor.limit(limit) if limit else cursor)

    # Chronological order and session shape, from the service that exists.
    positions_by_game: Dict[str, Any] = {}
    try:
        from services.player_game_sequence import positions
        # `positions` returns Dict[game_id, Position]. Iterating it
        # directly yields the KEYS, and every getattr for the session
        # fields then fails into the except below -- losing the session
        # shape silently while reporting success.
        positions_by_game = {
            str(game_id): position
            for game_id, position in positions(game_docs).items()
        }
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("[player-data] session reconstruction failed: %s", exc)

    games: Dict[str, GameFacts] = {}
    for doc in game_docs:
        game_id = str(doc.get("game_id") or "")
        if game_id:
            games[game_id] = _game_facts(doc, positions_by_game.get(game_id))

    colour_of = {
        str(doc.get("game_id")): str(doc.get("user_color") or "").lower()
        for doc in game_docs
    }
    median_secs = {
        str(doc.get("game_id")):
            ((doc.get("move_time_stats") or {}) or {}).get("median_user_move_s")
        for doc in game_docs
    }

    moves: List[MoveFacts] = []
    coverage: collections.Counter = collections.Counter()
    analysed_games = 0
    skipped_other_side = 0

    analysis_cursor = db.game_analyses.find(
        {"user_id": user_id, "game_id": {"$in": list(games)}},
        _analysis_projection(),
    )
    for analysis in analysis_cursor:
        game_id = str(analysis.get("game_id") or "")
        if game_id not in games:
            continue
        rows = ((analysis.get("stockfish_analysis") or {})
                .get("move_evaluations") or [])
        if not rows:
            continue
        analysed_games += 1
        user_colour = colour_of.get(game_id) or ""
        median = median_secs.get(game_id)
        last_blunder_ply: Optional[int] = None

        for ply, row in enumerate(rows):
            derived = _derive_board_facts(row)
            # `is_opponent_move` does not appear on a single one of 967
            # measured rows, so the side cannot be read from a flag. It is
            # read from the board instead: the FEN says who was to move.
            if derived["mover"] and user_colour and \
                    derived["mover"] != user_colour:
                skipped_other_side += 1
                continue

            cp_loss = row.get("cp_loss")
            secs = row.get("time_spent_seconds")
            for field in ("cp_loss", "eval_before", "eval_after", "is_best",
                          "is_critical", "is_sacrifice"):
                if row.get(field) is not None:
                    coverage["stored:%s" % field] += 1
            if secs is not None:
                coverage["stored:time_spent_seconds"] += 1
            for field in ("is_capture", "is_check", "forcing",
                          "best_was_forcing", "had_forcing_options"):
                if derived.get(field) is not None:
                    coverage["derived:%s" % field] += 1
            coverage["moves"] += 1

            plies_since = (None if last_blunder_ply is None
                           else ply - last_blunder_ply)
            moves.append(MoveFacts(
                game_id=game_id,
                move_number=row.get("move_number"),
                cp_loss=cp_loss,
                eval_before=row.get("eval_before"),
                eval_after=row.get("eval_after"),
                is_best=row.get("is_best"),
                is_critical=row.get("is_critical"),
                is_sacrifice=row.get("is_sacrifice"),
                secs=secs,
                is_capture=derived["is_capture"],
                is_check=derived["is_check"],
                forcing=derived["forcing"],
                best_was_forcing=derived["best_was_forcing"],
                had_forcing_options=derived["had_forcing_options"],
                phase=derived["phase"],
                secs_ratio=(float(secs) / float(median)
                            if secs is not None and median else None),
                plies_since_blunder=plies_since,
                # Genuinely absent: needs multipv, which is not stored.
                # A row conditioning on it must abstain, not substitute.
                available_loss=None,
            ))
            if cp_loss is not None and float(cp_loss) >= 100:
                last_blunder_ply = ply

    report = {
        "user_id": user_id,
        "games_found": len(games),
        "games_with_analysis": analysed_games,
        "own_decisions": coverage["moves"],
        "opponent_rows_skipped": skipped_other_side,
        "session_shape_from_sequence": len(positions_by_game),
        "field_coverage_pct": {
            key: round(100.0 * count / max(coverage["moves"], 1), 1)
            for key, count in sorted(coverage.items()) if key != "moves"
        },
        "absent_by_design": {
            "available_loss": "needs engine multipv; not stored. Rows that "
                              "condition on it must abstain.",
        },
    }
    return PlayerData(user_id=user_id, games=games, moves=moves), report
