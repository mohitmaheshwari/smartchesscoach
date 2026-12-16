"""AI lesson builder: the AI chooses what to teach and writes the words; the
board and the engine supply every move.

Smallest working version (Milestone 1, Step 3, part L).

Flow:
  1. candidates_from_games(): every teachable position comes from the
     student's stored games (fen_before, stored engine best move, stored
     score) or from the repo's verified endgame lessons (data/endgames.json).
     Each candidate carries board-computed facts and one or more need tags.
  2. evidence_summary(): counts per tag, so the writer sees what the games
     show (e.g. "N of M games reached +3 and were not won").
  3. A writer (the backend LLM via llm_service.call_llm, or any callable
     returning the same JSON) picks the need, the candidate ids and writes
     the English. It never writes a move: the expected answer of every step
     is taken from the candidate, not from the writer.
  4. validate_lesson() board-checks every step and drops what fails. A step
     whose English contains chess notation is dropped (the writer may not
     state chess). A lesson with fewer than MIN_STEPS steps is not shown.

No new store: the lesson is returned as JSON; answers go to the existing
coach memory under memory_topic_key (owned by the coach-memory part).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

import chess
import chess.pgn

AI_LESSON_BUILDER_VERSION = "ai_lesson_builder.v1"
MIN_STEPS = 3
MAX_STEPS = 5

# Tag thresholds. Scores are centipawns from the student's side.
WON_SCORE_CP = 300          # "winning" for convert_won_games
CONVERT_DROP_CP = 150       # the move that let the win go
ENDGAME_MAX_PIECE_POINTS = 16  # both sides' N/B/R/Q points together
ENDGAME_MIN_CP_LOSS = 100
QUIET_MOVE_RANGE = (12, 35)
QUIET_CP_RANGE = (60, 200)
QUIET_MAX_ABS_SCORE = 150   # roughly balanced positions only
LOW_CLOCK_SECONDS = 60
# R129: name a better move only when ONE search shows it at least half a pawn
# better (fast_eval_service.MIN_NAMING_GAP_CP). The stored best move flips
# between searches in calm positions, so a two-search cp_loss is not enough.
MIN_ONE_SEARCH_GAP_CP = 50
# Grading: the existing verified grader accepts any move one search scores
# within MIN_NAMING_GAP_CP of the answer (R133), never only the exact move.
GRADER = ("POST /api/lab/evaluate-move (routes/lab.py:1234) -> "
          "verified_puzzle_runtime.grade_resolved_puzzle (:361): accepted set, else one "
          "search; within fast_eval_service.MIN_NAMING_GAP_CP=50 (:511) counts as right")
LOW_CLOCK_MIN_CP_LOSS = 100

TAGS = {
    "convert_won_games": "a winning position (engine +3 or more) in a game that was not won",
    "endgame_technique": "an endgame position where the move played cost 100 cp or more",
    "quiet_plan": "a balanced middlegame where the engine's move is quiet (no capture, no check)",
    "clock_pressure": "a costly move played with under a minute on the clock",
}

TOOL_FOR_TAG = {
    "convert_won_games": "play_from_position",
    "endgame_technique": "find_better_move",
    "quiet_plan": "find_better_move",
    "clock_pressure": "find_better_move",
}

_ENDGAMES_PATH = Path(__file__).resolve().parent.parent / "data" / "endgames.json"
# Which verified endgame lessons serve which need.
_ENDGAME_LESSON_TAGS = {
    "queen_checkmate": ("convert_won_games", "endgame_technique"),
    "rook_checkmate": ("convert_won_games", "endgame_technique"),
    "opposition": ("endgame_technique",),
    "rule_of_square": ("endgame_technique",),
    "lucena_position": ("endgame_technique",),
    "philidor_position": ("endgame_technique",),
}

_PIECE_POINTS = ((chess.KNIGHT, 3), (chess.BISHOP, 3), (chess.ROOK, 5), (chess.QUEEN, 9))

# Chess notation the writer may not use: moves (e4, Nf3, exd5, O-O, e8=Q)
# and bare squares. Checked case-sensitively; English words do not match.
_NOTATION_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    r"O-O(?:-O)?"
    r"|[KQRBN][a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?"
    r"|[a-h]x[a-h][1-8](?:=[QRBN])?[+#]?"
    r"|[a-h][1-8](?:=[QRBN])?[+#]?"
    r")(?![A-Za-z0-9])"
)
FACT_KEYS = (
    ("best_is_capture", "is_capture"), ("best_gives_check", "gives_check"), ("best_is_mate", "is_mate"),
    ("best_is_pawn_move", "is_pawn_move"), ("best_pawn_is_passed", "pawn_is_passed"),
    ("best_is_king_move", "is_king_move"), ("best_is_pawn_break", "is_pawn_break"),
)
# Words in a step's question or hint that make a claim about the expected
# move. Each must match the board facts, or the step is dropped.
WORD_CLAIMS = (
    (re.compile(r"\bcheck(s|ing)?\b", re.I), lambda f: f.get("best_gives_check")),
    (re.compile(r"\b(capture|captures|capturing|take|takes|taking)\b", re.I), lambda f: f.get("best_is_capture")),
    (re.compile(r"\bpassed pawn|\bpasser\b", re.I), lambda f: f.get("best_pawn_is_passed")),
    (re.compile(r"\bpawn break", re.I), lambda f: f.get("best_is_pawn_break")),
    (re.compile(r"\bedge\b", re.I), lambda f: f.get("best_to_file") in ("a", "h")),
    (re.compile(r"\b(centre|center|central)\b", re.I), lambda f: f.get("best_to_file") in ("d", "e")),
    (re.compile(r"\bpawn\b", re.I), lambda f: f.get("best_is_pawn_move")),
    (re.compile(r"\bking\b", re.I), lambda f: f.get("best_is_king_move")),
    (re.compile(r"\b(quiet|no capture|not a capture)\b", re.I),
     lambda f: not f.get("best_is_capture") and not f.get("best_gives_check")),
    (re.compile(r"\bmate\b|\bcheckmate", re.I), lambda f: f.get("best_is_mate")),
    (re.compile(r"\btwo ways\b", re.I), lambda f: f.get("best_capturers_on_target") == 2),
    (re.compile(r"\bno tactics?\b", re.I), lambda f: f.get("no_tactic_chance") is True),
    (re.compile(r"\bgains? space\b|\bgaining space\b", re.I), lambda f: bool(f.get("best_gains_space"))),
    (re.compile(r"\bopens? (a|the) (line|file|diagonal)\b|\bopening a line\b", re.I),
     lambda f: bool(f.get("best_opens_line"))),
    (re.compile(r"\bwinning\b", re.I),
     lambda f: f.get("student_score_cp") is not None and f["student_score_cp"] >= WON_SCORE_CP),
    (re.compile(r"\b(ending|endgame)\b", re.I),
     lambda f: f.get("piece_points") is not None and f["piece_points"] <= ENDGAME_MAX_PIECE_POINTS),
    (re.compile(r"\bcalm\b", re.I),
     lambda f: f.get("student_score_cp") is not None and abs(f["student_score_cp"]) <= QUIET_MAX_ABS_SCORE),
    (re.compile(r"\blittle time\b|\bshort of time\b|\bseconds left\b", re.I),
     lambda f: f.get("clock_seconds_left") is not None and f["clock_seconds_left"] <= LOW_CLOCK_SECONDS),
    (re.compile(r"\bwhere you are stronger\b|\byour stronger (side|wing)\b", re.I),
     lambda f: bool(f.get("best_stronger_on_wing"))),
    (re.compile(r"\bwhere you want to attack\b", re.I), lambda f: False),
    (re.compile(r"\bqueen\b", re.I), lambda f: f.get("best_piece") == "queen"),
    (re.compile(r"\brook\b", re.I), lambda f: f.get("best_piece") == "rook"),
    (re.compile(r"\bknight\b", re.I), lambda f: f.get("best_piece") == "knight"),
    (re.compile(r"\bbishop\b", re.I), lambda f: f.get("best_piece") == "bishop"),
)
# Mohit's standing rule for anything a player reads: simple English, no
# numbers, ever (memory feedback_published_text_simple_english; pattern of
# tests/test_punish_rate_coaching.py::test_words_stay_simple). Counts choose a
# word ("often"); they are never rendered.
JARGON = ("material", "initiative", "prophylaxis", "tempo", "zwischenzug",
          "fianchetto", "outpost", "counterplay", "compensation", "engine", "centipawn")
MAX_SENTENCE_WORDS = 12
MAX_WORD_LETTERS = 10


def often_word(share: float) -> str:
    return "often" if share >= 0.25 else ("sometimes" if share >= 0.10 else "now and then")


def plain_text_failures(text: Any) -> List[str]:
    text = str(text or "")
    out = []
    if re.search(r"[0-9%]", text):
        out.append("a number reaches the player")
    low = text.lower()
    out += [f"jargon '{t}'" for t in JARGON if t in low]
    for sentence in [x for x in re.split(r"[.?!]", text) if x.strip()]:
        if len(sentence.split()) > MAX_SENTENCE_WORDS:
            out.append(f"sentence over {MAX_SENTENCE_WORDS} words")
            break
    for word in re.findall(r"[A-Za-z'\-]+", text):
        if len(word.strip("'-")) > MAX_WORD_LETTERS:
            out.append(f"word over {MAX_WORD_LETTERS} letters: {word}")
            break
    return out


_PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)(?:\.([a-z0-9_]+))?\}")
_DIGIT_RE = re.compile(r"\d")
_NEED_KEY_RE = re.compile(r"^[a-z][a-z_]{2,39}$")


# ---------------------------------------------------------------- helpers

def has_chess_notation(text: Any) -> bool:
    return bool(_NOTATION_RE.search(str(text or "")))


def piece_points(board: chess.Board) -> int:
    return sum(
        len(board.pieces(p, c)) * v for p, v in _PIECE_POINTS for c in (chess.WHITE, chess.BLACK)
    )


def student_score(move_eval: Mapping[str, Any], color: str) -> Optional[int]:
    """Stored eval_before is White-relative; flip for Black. None on mate."""
    if move_eval.get("mate_info"):
        return None
    e = move_eval.get("eval_before")
    if not isinstance(e, (int, float)):
        return None
    return int(e) if color == "white" else -int(e)


def game_won(game: Mapping[str, Any]) -> bool:
    res, col = game.get("result"), game.get("user_color")
    return (res == "1-0" and col == "white") or (res == "0-1" and col == "black")


def clocks_by_move(pgn: str) -> Dict[tuple, float]:
    """(move_number, colour) -> seconds left after that move, from %clk."""
    out: Dict[tuple, float] = {}
    try:
        game = chess.pgn.read_game(__import__("io").StringIO(pgn or ""))
    except Exception:
        return out
    if game is None:
        return out
    node = game
    while node.variations:
        nxt = node.variation(0)
        board = node.board()
        clk = nxt.clock()
        if clk is not None:
            out[(board.fullmove_number, "white" if board.turn else "black")] = float(clk)
        node = nxt
    return out


def pawn_is_passed(board: chess.Board, square: int) -> bool:
    """True if no enemy pawn stands ahead on the same or an adjacent file."""
    piece = board.piece_at(square)
    if piece is None or piece.piece_type != chess.PAWN:
        return False
    f, r = chess.square_file(square), chess.square_rank(square)
    for ep in board.pieces(chess.PAWN, not piece.color):
        ef, er = chess.square_file(ep), chess.square_rank(ep)
        if abs(ef - f) <= 1 and ((er > r) if piece.color == chess.WHITE else (er < r)):
            return False
    return True


def one_search_gap(move_eval: Mapping[str, Any], best_san: str, played_san: Optional[str]) -> Dict[str, Any]:
    """Gap between the stored best move and the played move inside ONE stored
    search (the row's multipv candidates, mover-relative eval_cp).

    played in candidates      -> exact gap
    played below the top N    -> lower bound: best minus the last candidate
    no candidates             -> None (only the two-search cp_loss exists)
    best_is_top is False when the stored best move is not first in its own
    search: the identity is unstable and the step is not used."""
    cands = [c for c in (move_eval.get("candidates") or []) if isinstance(c, Mapping)
             and isinstance(c.get("eval_cp"), (int, float)) and c.get("move_san")]
    if not cands:
        return {"gap_cp": None, "basis": "no one-search candidates stored", "best_is_top": None}
    top = cands[0]
    best_is_top = top["move_san"] == best_san
    for c in cands:
        if c["move_san"] == played_san:
            return {"gap_cp": int(top["eval_cp"] - c["eval_cp"]), "basis": "played move is in the stored search",
                    "best_is_top": best_is_top}
    return {"gap_cp": int(top["eval_cp"] - cands[-1]["eval_cp"]),
            "basis": f"played move is below the stored top {len(cands)} (lower bound)",
            "best_is_top": best_is_top}


def no_tactic_chance(fen: str) -> Optional[bool]:
    """True if tactic_opportunity finds no chance (mate in one, free material,
    fork, skewer) for the side to move. None if it could not read the board."""
    try:
        from services.tactic_opportunity import opportunities
        ops = opportunities(fen, None)
    except Exception:
        return None
    if ops is None:
        return None
    return not any(v.get("eligible") for v in ops.values())


def pawn_gains_space(board: chess.Board, move: chess.Move) -> bool:
    """A pawn move into the opponent's half: rank 5+ for White, 4- for Black."""
    if board.piece_type_at(move.from_square) != chess.PAWN:
        return False
    rank = chess.square_rank(move.to_square) + 1
    return rank >= 5 if board.turn == chess.WHITE else rank <= 4


def pawn_opens_line(board: chess.Board, move: chess.Move) -> bool:
    """A pawn move that captures a pawn, or after which one of the mover's
    long-range pieces (bishop, rook, queen) sees through the square the pawn
    left: a file or diagonal through it is now open for the student."""
    if board.piece_type_at(move.from_square) != chess.PAWN:
        return False
    if board.is_capture(move) and board.piece_type_at(move.to_square) == chess.PAWN:
        return True
    after = board.copy()
    after.push(move)
    me = board.turn
    for sq in after.pieces(chess.BISHOP, me) | after.pieces(chess.ROOK, me) | after.pieces(chess.QUEEN, me):
        if move.from_square in after.attacks(sq):
            return True
    return False


def wing_of(file_letter: str) -> Optional[str]:
    return "queenside" if file_letter in "abc" else ("kingside" if file_letter in "fgh" else None)


def _stronger_on_wing(board: chess.Board, move: chess.Move) -> bool:
    """True if the mover has more pawn+piece points than the opponent on the
    wing (files a-c or f-h) the move goes to. Centre files: False."""
    wing = wing_of(chess.square_name(move.to_square)[0])
    if wing is None:
        return False
    return wing_material(board, wing, board.turn) > wing_material(board, wing, not board.turn)


def wing_material(board: chess.Board, wing: str, color: chess.Color) -> int:
    files = "abc" if wing == "queenside" else "fgh"
    vals = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
    return sum(vals[pc.piece_type] for sq, pc in board.piece_map().items()
               if pc.color == color and pc.piece_type in vals and chess.square_name(sq)[0] in files)


def board_facts(fen: str, move_uci: str) -> Optional[Dict[str, Any]]:
    """Facts about one move, computed on the board. None if illegal."""
    try:
        board = chess.Board(fen)
        move = chess.Move.from_uci(move_uci)
    except Exception:
        return None
    if move not in board.legal_moves:
        return None
    after = board.copy()
    after.push(move)
    piece = board.piece_at(move.from_square)
    is_pawn = piece is not None and piece.piece_type == chess.PAWN
    return {
        "is_pawn_move": is_pawn,
        "pawn_is_passed": is_pawn and pawn_is_passed(after, move.to_square),
        "is_king_move": piece is not None and piece.piece_type == chess.KING,
        "piece": chess.piece_name(piece.piece_type) if piece else None,
        "is_pawn_break": is_pawn and (
            (board.is_capture(move) and board.piece_type_at(move.to_square) == chess.PAWN)
            or any(after.piece_type_at(q) == chess.PAWN and after.color_at(q) != board.turn
                   for q in after.attacks(move.to_square))),
        "to_file": chess.square_name(move.to_square)[0],
        "capturers_on_target": (sum(1 for x in board.legal_moves if x.to_square == move.to_square
                                    and board.is_capture(x)) if board.is_capture(move) else 0),
        "wing": wing_of(chess.square_name(move.to_square)[0]),
        "gains_space": pawn_gains_space(board, move),
        "opens_line": pawn_opens_line(board, move),
        "stronger_on_wing": _stronger_on_wing(board, move),
        "san": board.san(move),
        "uci": move.uci(),
        "is_capture": board.is_capture(move),
        "gives_check": board.gives_check(move),
        "is_mate": after.is_checkmate(),
        "side_to_move": "white" if board.turn else "black",
    }


# ------------------------------------------------------------- candidates

def candidates_from_games(
    games: Sequence[Mapping[str, Any]],
    analyses: Mapping[str, Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    """Own-game candidates. games: stored games docs (with pgn for clocks);
    analyses: game_id -> game_analyses doc."""
    out: List[Dict[str, Any]] = []
    for g in games:
        gid, col = g.get("game_id"), g.get("user_color")
        a = analyses.get(gid) or {}
        mevs = ((a.get("stockfish_analysis") or {}).get("move_evaluations")) or []
        if not gid or col not in ("white", "black") or not mevs:
            continue
        won = game_won(g)
        clocks = clocks_by_move(g.get("pgn") or "")
        for m in mevs:
            if m.get("is_opponent_move"):
                continue
            fen, best_uci = m.get("fen_before"), m.get("best_move_uci")
            if not fen or not best_uci:
                continue
            facts = board_facts(fen, best_uci)
            if not facts or facts["side_to_move"] != col:
                continue
            played = None
            if m.get("move_uci"):
                pf = board_facts(fen, m["move_uci"])
                played = pf["san"] if pf else None
            if played is None or played == facts["san"]:
                continue  # only positions where the student did not find it
            cp = int(m.get("cp_loss") or 0)
            score = student_score(m, col)
            mn = int(m.get("move_number") or 0)
            clock = clocks.get((mn, col))
            tags = []
            if score is not None and score >= WON_SCORE_CP and cp >= CONVERT_DROP_CP and not won:
                tags.append("convert_won_games")
            if piece_points(chess.Board(fen)) <= ENDGAME_MAX_PIECE_POINTS and cp >= ENDGAME_MIN_CP_LOSS:
                tags.append("endgame_technique")
            if (QUIET_MOVE_RANGE[0] <= mn <= QUIET_MOVE_RANGE[1]
                    and QUIET_CP_RANGE[0] <= cp <= QUIET_CP_RANGE[1]
                    and score is not None and abs(score) <= QUIET_MAX_ABS_SCORE
                    and not facts["is_capture"] and not facts["gives_check"]):
                tags.append("quiet_plan")
            if clock is not None and clock <= LOW_CLOCK_SECONDS and cp >= LOW_CLOCK_MIN_CP_LOSS:
                tags.append("clock_pressure")
            if not tags:
                continue
            gap = one_search_gap(m, facts["san"], played)
            out.append({
                "id": f"{gid}:m{mn}",
                "source": "own_game",
                "game_id": gid,
                "move_number": mn,
                "color": col,
                "fen": fen,
                "played_san": played,
                "expected": {"move_san": facts["san"], "move_uci": facts["uci"], "source": "engine (stored best move)"},
                "facts": {
                    "student_score_cp": score,
                    "cp_loss": cp,
                    "best_is_capture": facts["is_capture"],
                    "best_gives_check": facts["gives_check"],
                    "best_is_mate": facts["is_mate"],
                    "best_is_pawn_move": facts["is_pawn_move"],
                    "best_pawn_is_passed": facts["pawn_is_passed"],
                    "best_is_king_move": facts["is_king_move"],
                    "best_piece": facts["piece"],
                    "best_is_pawn_break": facts["is_pawn_break"],
                    "best_to_file": facts["to_file"],
                    "best_capturers_on_target": facts["capturers_on_target"],
                    "best_stronger_on_wing": facts["stronger_on_wing"],
                    "best_gains_space": facts["gains_space"],
                    "best_opens_line": facts["opens_line"],
                    "no_tactic_chance": no_tactic_chance(fen),
                    "piece_points": piece_points(chess.Board(fen)),
                    "one_search_gap_cp": gap["gap_cp"],
                    "one_search_gap_basis": gap["basis"],
                    "best_is_top_of_search": gap["best_is_top"],
                    "clock_seconds_left": clock,
                    "game_result": g.get("result"),
                    "game_won": won,
                },
                "tags": tags,
            })
    return out


def endgame_lesson_candidates(path: Path = _ENDGAMES_PATH) -> List[Dict[str, Any]]:
    """Verified outside positions: the repo's endgame lessons. The expected
    answer is the lesson's own first solution move, checked legal here."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return []
    out = []
    for key, tags in _ENDGAME_LESSON_TAGS.items():
        lesson = data.get(key) or {}
        fen = lesson.get("setup_fen")
        sol = lesson.get("solution_moves") or []
        if not fen or not sol:
            continue
        try:
            board = chess.Board(fen)
            move = board.parse_san(sol[0])
        except Exception:
            continue
        facts = board_facts(fen, move.uci())
        if not facts:
            continue
        out.append({
            "id": f"endgame:{key}",
            "source": "endgame_lesson",
            "lesson_key": key,
            "lesson_name": lesson.get("name"),
            "color": facts["side_to_move"],
            "fen": fen,
            "played_san": None,
            "expected": {"move_san": facts["san"], "move_uci": facts["uci"], "source": "endgame lesson (data/endgames.json)"},
            "facts": {
                "best_is_capture": facts["is_capture"],
                "best_gives_check": facts["gives_check"],
                "best_is_mate": facts["is_mate"],
                "best_is_pawn_move": facts["is_pawn_move"],
                "best_pawn_is_passed": facts["pawn_is_passed"],
                "best_is_king_move": facts["is_king_move"],
                "best_piece": facts["piece"],
                "best_is_pawn_break": facts["is_pawn_break"],
                "best_to_file": facts["to_file"],
                "best_capturers_on_target": facts["capturers_on_target"],
                "best_stronger_on_wing": facts["stronger_on_wing"],
                "best_gains_space": facts["gains_space"],
                "best_opens_line": facts["opens_line"],
                "no_tactic_chance": no_tactic_chance(fen),
                "piece_points": piece_points(board),
            },
            "tags": list(tags),
        })
    return out


def evidence_summary(games: Sequence[Mapping[str, Any]], candidates: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    own = [c for c in candidates if c["source"] == "own_game"]
    summary: Dict[str, Any] = {"games": len(games), "by_tag": {}}
    for tag, meaning in TAGS.items():
        rows = [c for c in own if tag in c["tags"]]
        summary["by_tag"][tag] = {
            "meaning": meaning,
            "positions": len(rows),
            "games": len({c["game_id"] for c in rows}),
            "games_lost": len({c["game_id"] for c in rows if _lost(c)}),
            "best_is_pawn_move": sum(1 for c in rows if c["facts"].get("best_is_pawn_move")),
            "clock_under_60s": sum(1 for c in rows if (c["facts"].get("clock_seconds_left") is not None
                                                       and c["facts"]["clock_seconds_left"] <= 60)),
            "best_pawn_played_piece": sum(1 for c in rows if c["facts"].get("best_is_pawn_move")
                                          and str(c.get("played_san") or "")[:1] in ("K", "Q", "R", "B", "N", "O")),
            "best_is_check_or_capture": sum(
                1 for c in rows if c["facts"].get("best_gives_check") or c["facts"].get("best_is_capture")),
        }
    total = max(summary["games"], 1)
    for tag, row in summary["by_tag"].items():
        pos = max(row["positions"], 1)
        row["often"] = often_word(row["games"] / total)
        row["games_lost_often"] = often_word(row["games_lost"] / total)
        for k in ("best_is_pawn_move", "best_is_check_or_capture", "clock_under_60s", "best_pawn_played_piece"):
            row[f"{k}_often"] = often_word(row[k] / pos)
    return summary


def _lost(c: Mapping[str, Any]) -> bool:
    res, col = c["facts"].get("game_result"), c.get("color")
    return (res == "0-1" and col == "white") or (res == "1-0" and col == "black")


def fill_numbers(text: Any, summary: Mapping[str, Any]) -> tuple:
    """Replace {games} / {tag.field} with evidence numbers. The writer may not
    type a digit itself: every number shown comes from the evidence.
    Returns (filled_text, failures)."""
    text = str(text or "")
    fails = []
    if _DIGIT_RE.search(_PLACEHOLDER_RE.sub("", text)):
        fails.append("contains a number not taken from the evidence")

    def sub(m):
        a, b = m.group(1), m.group(2)
        val = ((summary.get("by_tag") or {}).get(a) or {}).get(b) if b else None
        if isinstance(val, str) and b.endswith("often"):
            return val
        if isinstance(val, int) or (b is None and a in summary):
            fails.append(f"{m.group(0)} would put a number in front of the player; use a *_often word")
            return m.group(0)
        fails.append(f"unknown evidence field {m.group(0)}")
        return m.group(0)

    return _PLACEHOLDER_RE.sub(sub, text), fails


_CLAIM_EVIDENCE = {
    "two ways": "best_capturers_on_target", "little time": "clock_seconds_left",
    "short of time": "clock_seconds_left", "winning": "student_score_cp", "ending": "piece_points",
    "endgame": "piece_points", "calm": "student_score_cp",
    "no tactics": "no_tactic_chance", "no tactic": "no_tactic_chance",
    "gains space": "best_gains_space", "gain space": "best_gains_space",
    "opens a line": "best_opens_line", "seconds left": "clock_seconds_left", "where you are stronger": "best_stronger_on_wing",
}


def word_claim_failures(text: Any, facts: Mapping[str, Any], evidence: Optional[List] = None) -> List[str]:
    """Failures for claim words in text. Passing claims are appended to
    evidence as {phrase, fact, value} so the JSON cites what proved them."""
    out = []
    for rx, ok in WORD_CLAIMS:
        m = rx.search(str(text or ""))
        if not m:
            continue
        if not ok(facts):
            out.append(f"says '{m.group(0)}' but the board does not agree")
        elif evidence is not None:
            key = _CLAIM_EVIDENCE.get(m.group(0).lower())
            rec = {"phrase": m.group(0).lower(), "fact": key or "board fact of the expected move",
                   "value": facts.get(key) if key else True}
            if rec not in evidence:
                evidence.append(rec)
    return out


# ----------------------------------------------------------------- writer

WRITER_SYSTEM = (
    "You are a chess coach planning ONE short lesson (3-5 steps) for one student. "
    "Choose the single most useful thing to teach from the evidence, even if it is "
    "strategy, endgame, converting won games, clock handling or planning. "
    "You write only plain English for the student. You NEVER write a chess move, a "
    "square name or a line: the board supplies those. Pick positions only by their id "
    "from the candidate list. Reply with JSON only."
)


def writer_prompt(profile_lines: Sequence[str], summary: Mapping[str, Any],
                  candidates: Sequence[Mapping[str, Any]]) -> str:
    slim = [
        {"id": c["id"], "source": c["source"], "tags": c["tags"],
         "facts": {k: v for k, v in c["facts"].items() if k in (
             "student_score_cp", "cp_loss", "best_is_capture", "best_gives_check",
             "best_is_mate", "clock_seconds_left", "game_won")},
         "lesson_name": c.get("lesson_name")}
        for c in candidates
    ]
    return json.dumps({
        "profile": list(profile_lines),
        "evidence": summary,
        "candidates": slim,
        "reply_shape": {
            "need_key": "snake_case name of what you teach",
            "need_title": "short plain-English title",
            "position_tag": "one of " + ", ".join(TAGS),
            "why": "short sentences, simple words, why this student. No numbers ever: say how often with {tag.often} or {tag.<count>_often}",
            "idea": "the idea in plain words, 2-3 sentences, no moves",
            "steps": [{"candidate_id": "id from candidates", "question": "what to ask", "hint": "a nudge, no moves; words like check, capture, pawn, passed pawn, king, quiet, mate are checked against the expected move"}],
        },
    })


async def llm_writer(system: str, user: str) -> str:
    from llm_service import call_llm  # backend's existing LLM path
    return await call_llm(system, user, max_tokens=1500)


Writer = Callable[[str, str], Awaitable[str]]


# ------------------------------------------------------------- validation

def check_step(cand: Mapping[str, Any]) -> List[str]:
    """Board checks for one candidate; returns failures (empty = pass)."""
    fails = []
    facts = board_facts(cand["fen"], cand["expected"]["move_uci"])
    if not facts:
        return ["expected move is not legal in the position"]
    if facts["san"] != cand["expected"]["move_san"]:
        fails.append("expected move SAN does not match the board")
    if facts["side_to_move"] != cand["color"]:
        fails.append("side to move is not the student's colour")
    f = cand["facts"]
    for key, fk in FACT_KEYS:
        if bool(f.get(key)) != bool(facts[fk]):
            fails.append(f"{key} does not match the board")
    for key, fk in (("best_capturers_on_target", "capturers_on_target"),
                    ("best_stronger_on_wing", "stronger_on_wing"),
                    ("best_gains_space", "gains_space"), ("best_opens_line", "opens_line")):
        if key in f and f[key] != facts[fk]:
            fails.append(f"{key} does not match the board")
    if cand["source"] == "own_game":
        gap = f.get("one_search_gap_cp")
        if f.get("best_is_top_of_search") is False:
            fails.append("stored best move is not first in its own search (unstable)")
        if gap is None:
            fails.append("no one-search gap stored (R129 needs one search)")
        elif gap < MIN_ONE_SEARCH_GAP_CP:
            fails.append(f"one-search gap {gap} cp is under {MIN_ONE_SEARCH_GAP_CP} cp (R129)")
    if "no_tactic_chance" in f and f["no_tactic_chance"] != no_tactic_chance(cand["fen"]):
        fails.append("no_tactic_chance does not match tactic_opportunity")
    if "piece_points" in f and f["piece_points"] != piece_points(chess.Board(cand["fen"])):
        fails.append("piece_points does not match the board")
    if f.get("best_to_file") != facts["to_file"]:
        fails.append("best_to_file does not match the board")
    if f.get("best_piece") != facts["piece"]:
        fails.append("best_piece does not match the board")
    return fails


def validate_lesson(draft: Mapping[str, Any], candidates: Sequence[Mapping[str, Any]],
                    student_id: str, own_game_ids: Iterable[str],
                    summary: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    by_id = {c["id"]: c for c in candidates}
    own_ids = set(own_game_ids)
    dropped: List[Dict[str, Any]] = []
    need_key = str(draft.get("need_key") or "")
    tag = draft.get("position_tag")
    head_fail = []
    if not _NEED_KEY_RE.match(need_key):
        head_fail.append("need_key is not snake_case")
    if tag not in TAGS:
        head_fail.append("position_tag is not a known tag")
    summary = summary or {}
    head_text = {}
    for field in ("need_title", "why", "idea"):
        filled, nfails = fill_numbers(draft.get(field), summary)
        head_text[field] = filled
        head_fail += [f"{field}: {f}" for f in nfails]
        head_fail += [f"{field}: {f}" for f in plain_text_failures(filled)]
        if not filled.strip():
            head_fail.append(f"{field} is empty")
        elif has_chess_notation(filled):
            head_fail.append(f"{field} contains chess notation")
    steps_out = []
    seen = set()
    for i, st in enumerate((draft.get("steps") or [])[:MAX_STEPS + 3]):
        cid = st.get("candidate_id")
        why_drop = []
        cand = by_id.get(cid)
        if cand is None:
            why_drop.append("candidate id not in the verified list")
        elif cid in seen:
            why_drop.append("same position twice")
        else:
            if tag not in cand["tags"]:
                why_drop.append(f"position is not tagged {tag}")
            if cand["source"] == "own_game" and cand.get("game_id") not in own_ids:
                why_drop.append("game is not the student's")
            why_drop += check_step(cand)
        texts = {}
        evidence: List[Dict[str, Any]] = []
        for field in ("question", "hint"):
            filled, nfails = fill_numbers(st.get(field), summary)
            texts[field] = filled.strip()
            why_drop += [f"{field}: {f}" for f in nfails]
            why_drop += [f"{field}: {f}" for f in plain_text_failures(filled)]
            if has_chess_notation(filled):
                why_drop.append(f"{field} contains chess notation")
            if cand is not None:
                why_drop += [f"{field}: {f}" for f in word_claim_failures(filled, cand["facts"], evidence)]
        if not str(st.get("question") or "").strip():
            why_drop.append("question is empty")
        if why_drop:
            dropped.append({"candidate_id": cid, "reasons": why_drop})
            continue
        seen.add(cid)
        delivery = step_delivery(cand, tag)
        steps_out.append({
            "step": len(steps_out) + 1,
            "candidate_id": cid,
            "source": cand["source"],
            "delivery": delivery,
            "fen": cand["fen"],
            "student_played": cand.get("played_san"),
            "question": texts["question"],
            "hint": texts["hint"],
            "expected_answer": dict(cand["expected"], graded_by=delivery["graded_by"]),
            "facts": cand["facts"],
            "claims_checked": evidence,
            "board_checks": "pass",
        })
        if len(steps_out) >= MAX_STEPS:
            break
    shown = not head_fail and len(steps_out) >= MIN_STEPS
    return {
        "version": AI_LESSON_BUILDER_VERSION,
        "student": student_id,
        "shown": shown,
        "not_shown_reasons": head_fail + ([] if len(steps_out) >= MIN_STEPS else [f"only {len(steps_out)} steps passed (need {MIN_STEPS})"]),
        "need_key": need_key,
        "need_title": head_text["need_title"],
        "position_tag": tag,
        "why": head_text["why"],
        "idea": head_text["idea"],
        "steps": steps_out,
        "dropped": dropped,
        "memory_topic_key": memory_topic_key(need_key) if need_key else None,
    }


def step_delivery(cand: Mapping[str, Any], tag: Optional[str]) -> Dict[str, Any]:
    """Which existing tool delivers a step, its link, and who grades it."""
    if cand["source"] == "endgame_lesson":
        return {
            "tool": "endgame_lesson",
            "lesson_key": cand["lesson_key"],
            "url": "/play-with-coach",
            "note": "Play with Coach teaching mode (teaching_engine, POST /api/coach/play/teaching/start "
                    "lesson_type=endgame); no deep link for one endgame lesson yet",
            "graded_by": "teaching_engine: the lesson's own expected moves (exact)",
        }
    gid, mn = cand["game_id"], cand["move_number"]
    out = {
        "tool": "find_better_move",
        "game_id": gid, "move_number": mn, "color": cand["color"],
        "puzzle_id": f"{gid}_m{mn}",
        "url": f"/game/{gid}?move={mn}&find=1",
        "graded_by": GRADER,
    }
    if tag == "convert_won_games":
        out["then_play_from"] = {
            "url": "/play-with-coach?mode=practice",
            "practice_position": {"fen": cand["fen"], "user_color": cand["color"], "game_id": gid,
                                  "target_moves": [cand["expected"]["move_uci"]]},
            "note": "frontend lib/coachFile.js playFrom() puts practice_position in sessionStorage; a plain link cannot",
        }
    return out


def memory_topic_key(need_key: str) -> str:
    """Agreed with the coach-memory part: "lesson:ai:<need>" keeps AI lessons
    apart from the curriculum's lesson:theme / lesson:skill / lesson:steps."""
    return f"lesson:ai:{need_key}"


def answer_record_args(lesson: Mapping[str, Any], step: Mapping[str, Any], correct: Optional[bool],
                       help_state: str = "none") -> Dict[str, Any]:
    """Arguments for answer_memory.record_answer (coach-memory part). This
    module never writes events itself. item_id names the position, so a
    second answer to the same step is a retry, never fresh proof."""
    return {
        "topic_key": lesson["memory_topic_key"],
        "item_id": f"{lesson['need_key']}:{step['candidate_id']}",
        "correct": correct,
        "help_state": help_state,
        "surface": "ai_lesson",
        "ref_kind": "lesson",
    }


def parse_writer_reply(text: str) -> Dict[str, Any]:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1]) if start >= 0 else {}


async def build_lesson(student_id: str, games: Sequence[Mapping[str, Any]],
                       analyses: Mapping[str, Mapping[str, Any]], profile_lines: Sequence[str],
                       writer: Writer = llm_writer, include_outside: bool = True) -> Dict[str, Any]:
    cands = candidates_from_games(games, analyses)
    if include_outside:
        cands += endgame_lesson_candidates()
    summary = evidence_summary(games, cands)
    reply = await writer(WRITER_SYSTEM, writer_prompt(profile_lines, summary, cands))
    try:
        draft = parse_writer_reply(reply)
    except Exception:
        draft = {}
    lesson = validate_lesson(draft, cands, student_id, [g.get("game_id") for g in games], summary)
    lesson["evidence"] = summary
    return lesson
