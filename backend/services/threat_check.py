"""Is the threat call fair? The engine facts behind responded_to_threat /
ignored_opponent_threat.

The board says WHETHER the threat the opponent's last move made is gone after
the student's move (move_observation_deriver._threat_met). It cannot say
whether the threat was worth answering, whether an answer existed, or whether
the answer cost more than it saved. A blind two-rater review of the call
(COACHING_INTELLIGENCE/q6_rulings.json, q6_gr_blind.json, 25 Dec) found it
unfair on most of the hardest boards: praise for getting out of a plain check,
blame for a pawn worth a quarter of a pawn, blame where no move could save the
piece, praise for a move that saved a knight and lost six pawns.

Four rules, the numbers locked on the 3,776 local chances
(chessguru_tasks/THREAT_RULES, lock.py):

  1. A plain check is not a chance. Every legal move gets out of it.
  2. The threat must be real: ignoring it costs at least REAL_CP.
     Not in check: the engine's best move against a pass (null move).
     In check, he cannot pass: his best answer against the best move that
     only gets out of check and leaves the attack in place.
  3. "Missed" only when a move that answers it is within NEAR_CP of the best
     move. "Answers" means every attacked man is safe after it (all_safe),
     not only that each kind of threat is gone. When two things are attacked
     and no move saves both, no answer exists: nothing is called missed, and
     saving one of them is not called answered.
  4. "Answered" only when his move cost under LOST_CP (the stored cp_loss).

The engine part runs where the engine already is: the analysis worker, before
the deriver (annotate_game). The numbers are stored on the move's
evaluation row as `threat_check`, so a re-derive reads them without an engine.
A row without them is not judged: unmeasured, never "missed".
"""
from typing import Any, Dict, List, Mapping, Optional

import chess
import chess.engine

VERSION = 1
DEPTH = 14          # the depth the numbers below were locked at
MATE = 10000
# Locked 25 Dec on the 3,776 local chances (11 students) and the 50 boards two
# raters ruled. Board errors (a board ruled unfair still called, or ruled fair
# dropped) at each value, the others held at the chosen ones:
#   REAL_CP  25:6  50:4  75:3  100:2  125:2  150:3   (S03 g9 m3, 0.78 pawn, drops from 100)
#   NEAR_CP   0:9  25:2  50:2  75:2   100:2  150:1   (25 keeps 110 misses, 50 keeps 124)
#   LOST_CP  50:2  75:2  100:2 150:3  200:4          (50 drops a fair answer, 150 praises a lost one)
# The two left at the chosen values: one fair miss whose only answers cost
# more than half a pawn at depth 14, and one answer the stored depth-18 grade
# calls fine (cp_loss 53) where depth 14 said 1.33.
REAL_CP = 100       # rule 2
NEAR_CP = 50        # rule 3
LOST_CP = 100       # rule 4 (against the stored cp_loss, the analysis depth)


def _score(info: Mapping[str, Any], pov: bool) -> int:
    return info["score"].pov(pov).score(mate_score=MATE)


def _best_of(engine, board: chess.Board, moves: List[chess.Move], limit) -> Optional[int]:
    if not moves:
        return None
    info = engine.analyse(board, limit, root_moves=moves)
    return _score(info, board.turn)


_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5,
          chess.QUEEN: 9, chess.KING: 100}


def all_safe(prev_mv: Mapping[str, Any], fen: str, uci: str) -> bool:
    """Gap (b): does this move leave EVERY man the threat hit safe?

    _threat_met asks whether each KIND of threat is gone, so breaking a fork by
    moving one rook reads "met" while the other rook still hangs. Here each man
    the threat hit (a check aside) is followed to where he stands after this
    move, and the piece that made the threat must not win any of them: it no
    cannot legally take him (it no longer reaches him, it is pinned, or this
    move gave check), or he is defended and the attacker is not cheaper. Other attacks are not this threat; what this move costs
    elsewhere is rule 4's job.
    """
    from services.move_observation_deriver import _threat_met
    from services.opponent_threat_detector import detect_threats

    if _threat_met(prev_mv, {"fen_before": fen, "move_uci": uci}) is not True:
        return False
    before_opp = chess.Board(prev_mv["fen_before"])
    opp = chess.Move.from_uci(str(prev_mv["move_uci"]))
    move = chess.Move.from_uci(uci)
    board = chess.Board(fen)
    mine = board.turn
    after = board.copy(stack=False)
    after.push(move)
    attacker = after.piece_at(opp.to_square)
    if attacker is None or attacker.color == mine:
        return True                       # he took the piece that made the threat
    targets = {chess.parse_square(t["square"])
               for t in detect_threats(before_opp.fen(), opp.uci())
               if t.get("type") != "check" and t.get("square")}
    if move.from_square in targets:
        targets = (targets - {move.from_square}) | {move.to_square}
    for square in targets:
        man = after.piece_at(square)
        if man is None or man.color != mine:
            continue
        # A LEGAL capture only: after a check, or with the attacker pinned,
        # he cannot take, so the man is safe for now.
        if not after.is_legal(chess.Move(opp.to_square, square)):
            continue
        if not after.attackers(mine, square) or _VALUE[attacker.piece_type] < _VALUE[man.piece_type]:
            return False
    return True


def facts(prev_mv: Optional[Mapping[str, Any]], mv: Mapping[str, Any], engine,
          depth: int = DEPTH) -> Optional[Dict[str, Any]]:
    """The engine facts for the threat the opponent's last move made.

    {"v", "none": True} when there is no threat the board can judge, so a
    backfill knows the row is done. None only when something failed: the row
    stays unmarked and a rerun tries it again. Never raises."""
    try:
        from services.move_observation_deriver import _threat_kinds, _threat_met
        from services.opponent_threat_detector import detect_threats
        from services.tactic_opportunity import mate_in_one_moves

        if _threat_met(prev_mv, mv) is None:
            return {"v": VERSION, "none": True}
        board = chess.Board(mv["fen_before"])
        kinds = _threat_kinds(detect_threats(prev_mv["fen_before"], str(prev_mv["move_uci"])))
        passed = None
        if not board.is_check():
            passed = board.copy(stack=False)
            passed.push(chess.Move.null())
            if mate_in_one_moves(passed):
                kinds.add("mate_threat")
        out: Dict[str, Any] = {"v": VERSION, "depth": depth, "in_check": board.is_check(),
                               "plain_check": kinds == {"check"}}
        if out["plain_check"]:
            return out
        legal = list(board.legal_moves)
        answers = [m for m in legal if all_safe(prev_mv, mv["fen_before"], m.uci())]
        others = [m for m in legal if m not in answers]
        limit = chess.engine.Limit(depth=depth)
        out["best_cp"] = _best_of(engine, board, legal, limit)
        out["answer_cp"] = _best_of(engine, board, answers, limit)
        out["other_cp"] = _best_of(engine, board, others, limit)
        out["pass_cp"] = None
        if passed is not None and not passed.is_game_over():
            out["pass_cp"] = -_score(engine.analyse(passed, limit), not board.turn)
        out["answers"] = [m.uci() for m in answers]
        return out
    except Exception:                                              # noqa: BLE001
        return None


def cost_of_ignoring(tc: Mapping[str, Any]) -> Optional[int]:
    """Rule 2's number: what ignoring the threat costs, in centipawns."""
    if tc.get("in_check"):
        if tc.get("answer_cp") is None or tc.get("other_cp") is None:
            return None
        return tc["answer_cp"] - tc["other_cp"]
    if tc.get("best_cp") is None or tc.get("pass_cp") is None:
        return None
    return tc["best_cp"] - tc["pass_cp"]


def verdict(tc: Optional[Mapping[str, Any]], met: Optional[bool], cp_loss: Any,
            good_enough: bool, move_uci: Any = None) -> Optional[str]:
    """"handled", "missed", or None (no call) under the four rules.

    `met` is the board's answer (_threat_met). "Handled" also needs his move to
    be one of the stored answers, which leave every attacked man safe (gap b):
    breaking a fork while a rook still hangs is not answering it."""
    if not isinstance(tc, Mapping) or tc.get("v") != VERSION or met is None:
        return None
    if tc.get("plain_check"):                                       # rule 1
        return None
    drop = cost_of_ignoring(tc)
    if drop is None or drop < REAL_CP:                              # rule 2
        return None
    if met is True:
        if str(move_uci or "") not in (tc.get("answers") or ()):
            return None
        loss = cp_loss if isinstance(cp_loss, (int, float)) else None
        return "handled" if loss is not None and loss < LOST_CP else None   # rule 4
    if good_enough:
        return None
    if tc.get("answer_cp") is None or tc.get("best_cp") is None:    # rule 3
        return None
    return "missed" if max(0, tc["best_cp"] - tc["answer_cp"]) <= NEAR_CP else None


def annotate_game(move_evaluations: List[Dict[str, Any]],
                  opponent_moves: List[Dict[str, Any]], user_color: str, engine,
                  depth: int = DEPTH) -> int:
    """Store `threat_check` on each of the student's move rows whose previous
    opponent move made a threat. Pairs rows the way the deriver does
    (derive_observations_for_game). Returns how many rows got facts."""
    from services.move_observation_deriver import is_users_move

    opp = [m for m in (opponent_moves or []) if isinstance(m, dict)] or \
        [m for m in move_evaluations if not is_users_move(m, user_color)]
    opp_by_mn = {m.get("move_number"): m for m in opp if isinstance(m.get("move_number"), int)}
    done = 0
    for mv in move_evaluations:
        if not is_users_move(mv, user_color) or mv.get("is_opponent_move"):
            continue
        if isinstance(mv.get("threat_check"), dict) and mv["threat_check"].get("v") == VERSION:
            continue
        mn = mv.get("move_number") or 0
        prev = opp_by_mn.get(mn - 1 if user_color == "white" else mn)
        tc = facts(prev, mv, engine, depth) if prev else {"v": VERSION, "none": True}
        if tc is not None:
            mv["threat_check"] = tc
            done += 0 if tc.get("none") else 1
    return done


def needs_facts(move_evaluations: List[Dict[str, Any]], user_color: str) -> bool:
    """Whether any of the student's rows still lacks this version's facts."""
    from services.move_observation_deriver import is_users_move

    return any(is_users_move(mv, user_color) and not mv.get("is_opponent_move")
               and not (isinstance(mv.get("threat_check"), dict)
                        and mv["threat_check"].get("v") == VERSION)
               for mv in move_evaluations or [])


def annotate_analysis(analysis: Dict[str, Any], user_color: str, depth: int = DEPTH) -> int:
    """annotate_game on a stored analysis document, with its own engine (the
    analysis binary). For callers that hold no engine: the coach-game path
    (routes/coach_play._promote_session_to_game) and the backfill. Blocking;
    returns how many rows got facts."""
    from config import ANALYSIS_STOCKFISH_PATH

    sa = analysis.get("stockfish_analysis") or {}
    moves = sa.get("move_evaluations") or []
    if not moves:
        return 0
    engine = chess.engine.SimpleEngine.popen_uci(ANALYSIS_STOCKFISH_PATH)
    try:
        return annotate_game(moves, sa.get("opponent_move_evaluations") or [], user_color, engine, depth)
    finally:
        engine.quit()
