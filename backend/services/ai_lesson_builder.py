"""AI lesson builder: the AI chooses what to teach and writes the words; the
board and the engine supply every move.

Smallest working version (Milestone 1, Step 3, part L).

Flow:
  1. candidates_from_games(): every teachable position comes from the
     student's stored games (fen_before, stored engine best move, stored
     score) or from the live endgame theory tree (data/coaching/endgame_theory_tree.json).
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
MIN_PRACTICE = 2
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

# Mohit, Step 6 (16 Dec): a winning score is either an advantage the student
# already had, or a chance the opponent's last move just handed over. The two
# need different teaching (CG-16-18 vs CG-05-10). Measured on the student's own
# stored scores, never on material (Mohit rejected a material rule):
#   after_previous = score before the student's previous move - that move's cp loss
#                    (the position the opponent faced)
#   gift           = score now - after_previous (what the opponent's move added)
# "handed_by_opponent" when the gift is larger than what the student already had;
# else "established". No threshold of its own: on S04 + S12 (35 positions) a single
# score line has no gap where +200 and +300 disagree, but every position under +200
# had a gift larger than it (FOUNDATION\m6\S04_opportunity.md section 2b).
ORIGIN_ESTABLISHED = "established"
ORIGIN_HANDED = "handed_by_opponent"


def advantage_origin(score: Optional[int], after_previous: Optional[int]) -> Optional[str]:
    """Only for a winning score; None when either score is unknown (mate, first move)."""
    if score is None or after_previous is None or score < WON_SCORE_CP:
        return None
    return ORIGIN_HANDED if score - after_previous > after_previous else ORIGIN_ESTABLISHED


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

# Endgame steps come ONLY from the live, validated theory tree (coordinator,
# 16 Dec: data/endgames.json is unused by live code and broken). Served at
# /endgames/<category>/<lesson> by endgame_theory_service.
_THEORY_TREE_PATH = Path(__file__).resolve().parent.parent / "data" / "coaching" / "endgame_theory_tree.json"
# Which need each theory-tree category serves. basic_mates finish a won
# game; the rest are endgame technique.
_THEORY_CATEGORY_TAGS = {
    "basic_mates": ("convert_won_games", "endgame_technique"),
    "king_and_pawn": ("endgame_technique",),
    "rook_endgames": ("endgame_technique",),
    "queen_vs_pawn": ("endgame_technique",),
    "bishop_endgames": ("endgame_technique",),
    "knight_endgames": ("endgame_technique",),
    "practical_endgames": ("endgame_technique",),
}

_PIECE_POINTS = ((chess.KNIGHT, 3), (chess.BISHOP, 3), (chess.ROOK, 5), (chess.QUEEN, 9))

# Chess notation: moves (e4, Nf3, exd5, O-O, e8=Q) and bare squares.
# Allowed in text (Mohit, Step 3b) but every move must be legal there
# (san_failures). Case-sensitive; English words do not match.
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
    # Concrete claims only (Step 3b: no keyword gates on strategy words).
    (re.compile(r"\bcheck(s|ing)?\b", re.I), lambda f: f.get("best_gives_check")),
    (re.compile(r"\b(capture|captures|capturing|take|takes|taking)\b", re.I), lambda f: f.get("best_is_capture")),
    (re.compile(r"\bpassed pawn|\bpasser\b", re.I), lambda f: f.get("best_pawn_is_passed")),
    (re.compile(r"\bmate\b|\bcheckmate", re.I), lambda f: f.get("best_is_mate")),
    (re.compile(r"\btwo ways\b", re.I), lambda f: f.get("best_capturers_on_target") == 2),
    (re.compile(r"\bwinning\b", re.I),
     lambda f: f.get("student_score_cp") is not None and f["student_score_cp"] >= WON_SCORE_CP),
    (re.compile(r"\blittle time\b|\bshort of time\b|\bseconds left\b", re.I),
     lambda f: f.get("clock_seconds_left") is not None and f["clock_seconds_left"] <= LOW_CLOCK_SECONDS),
    # The AI may not explain a position (Step 3b, binding): an explanation
    # word in its own text drops the step. Reasons come only from evidence.
    (re.compile(r"\bbecause\b|\bso that\b|\bin order to\b|\bwins?\b|\bthreat", re.I), lambda f: False),
)
# Mohit's standing rule for anything a player reads: simple English, no
# numbers, ever (memory feedback_published_text_simple_english; pattern of
# tests/test_punish_rate_coaching.py::test_words_stay_simple). Counts choose a
# word ("often"); they are never rendered.
JARGON = ("centipawn", "engine")
MAX_SENTENCE_WORDS = 12
MAX_WORD_LETTERS = 10


def often_word(share: float) -> str:
    return "often" if share >= 0.25 else ("sometimes" if share >= 0.10 else "now and then")


def plain_text_failures(text: Any) -> List[str]:
    text = str(text or "")
    out = []
    prose = _SQUARE_RE.sub(" ", _NOTATION_RE.sub(" ", text))
    if re.search(r"[0-9%]", prose):
        out.append("a number reaches the player")
    low = text.lower()
    out += [f"jargon '{t}'" for t in JARGON if t in low]
    for sentence in [x for x in re.split(r"[.?!]", prose) if x.strip()]:
        if len(sentence.split()) > MAX_SENTENCE_WORDS:
            out.append(f"sentence over {MAX_SENTENCE_WORDS} words")
            break
    for word in re.findall(r"[A-Za-z'\-]+", prose):
        if len(word.strip("'-")) > MAX_WORD_LETTERS:
            out.append(f"word over {MAX_WORD_LETTERS} letters: {word}")
            break
    return out


_PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)(?:\.([a-z0-9_]+))?\}")
_DIGIT_RE = re.compile(r"\d")
_SQUARE_RE = re.compile(r"(?<![A-Za-z0-9])[a-h][1-8](?![A-Za-z0-9])")
_NEED_KEY_RE = re.compile(r"^[a-z][a-z_]{2,39}$")


# ---------------------------------------------------------------- helpers

def san_failures(text: Any, fen: str) -> List[str]:
    """Every move the writer names must be legal in the step position."""
    out = []
    try:
        board = chess.Board(fen)
    except Exception:
        return ["position unreadable"]
    for m in _NOTATION_RE.finditer(str(text or "")):
        token = m.group(1)
        if re.fullmatch(r"[a-h][1-8]", token):
            continue  # a square, not a move
        try:
            board.parse_san(token)
        except Exception:
            out.append(f"names {token}, which is not a legal move there")
    return out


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
        own_moves = {int(m.get("move_number") or 0): m for m in mevs if not m.get("is_opponent_move")}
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
            prev = own_moves.get(mn - 1)
            prev_score = student_score(prev, col) if prev else None
            after_previous = (prev_score - int(prev["cp_loss"])
                              if prev_score is not None and isinstance(prev.get("cp_loss"), (int, float)) else None)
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
                "pv_after_best": [str(x) for x in (m.get("pv_after_best") or [])][:16],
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
                    "score_after_previous_cp": after_previous,
                    "opponent_gift_cp": (score - after_previous
                                         if score is not None and after_previous is not None else None),
                    "advantage_origin": advantage_origin(score, after_previous),
                },
                "tags": tags,
            })
    return out




def moved_piece_hangs(fen: str, move_uci: str) -> bool:
    """After a move from a non-engine source, can the moved piece simply be
    taken? (free-material prover on the reply side, or a king capture of an
    undefended piece.) Catches 1.Re4+ Kxe4."""
    try:
        board = chess.Board(fen)
        move = chess.Move.from_uci(move_uci)
        board.push(move)
    except Exception:
        return True
    to = move.to_square
    try:
        from services.tactic_opportunity import free_material_moves
        if any(m.to_square == to for m in free_material_moves(board)):
            return True
    except Exception:
        return True  # cannot prove it safe: refuse (fail closed)
    defended = board.is_attacked_by(not board.turn, to)
    return any(m.to_square == to and board.is_capture(m) for m in board.legal_moves) and not defended


def _theory_position_ok(pos: Mapping[str, Any]) -> Optional[chess.Move]:
    """One theory-tree position: a valid board, the stated side to move, and
    the lesson's correct move legal and matching its SAN. None if any fails."""
    try:
        board = chess.Board(pos["fen"])
    except Exception:
        return None
    if not board.is_valid():
        return None
    if pos.get("side_to_move") and pos["side_to_move"] != ("white" if board.turn else "black"):
        return None
    try:
        move = chess.Move.from_uci(pos["correct_move_uci"])
        if move not in board.legal_moves or board.parse_san(pos["correct_move_san"]) != move:
            return None
    except Exception:
        return None
    return move


def endgame_lesson_candidates(path: Path = _THEORY_TREE_PATH,
                              publishable: Optional[Callable[[str], bool]] = None) -> List[Dict[str, Any]]:
    """Outside positions: lessons of the live endgame theory tree. A lesson is
    offered only if the curriculum validator publishes it, EVERY position of
    it has a valid board and a legal correct move, and the first move does not
    simply hang the moved piece. The step is the whole lesson (its page);
    the first position is the one the question is about."""
    try:
        tree = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return []
    if publishable is None:
        from services.curriculum_content_validator import get_publishable_content_ids
        published = get_publishable_content_ids("endgames")  # one validator run
        publishable = published.__contains__
    out = []
    for cat, tags in _THEORY_CATEGORY_TAGS.items():
        for key, lesson in ((tree.get(cat) or {}).get("lessons") or {}).items():
            lesson_id = f"{cat}/{key}"
            positions = (lesson or {}).get("positions") or []
            if not positions or not publishable(lesson_id):
                continue
            moves = [_theory_position_ok(pos) for pos in positions]
            if any(m is None for m in moves):
                continue
            fen, move = positions[0]["fen"], moves[0]
            facts = board_facts(fen, move.uci())
            if not facts or moved_piece_hangs(fen, move.uci()):
                continue
            board = chess.Board(fen)
            out.append({
                "id": f"endgame:{lesson_id}",
                "source": "endgame_lesson",
                "lesson_key": lesson_id,
                "lesson_name": lesson.get("title") or lesson.get("name") or key,
                "color": facts["side_to_move"],
                "fen": fen,
                "played_san": None,
                "expected": {"move_san": facts["san"], "move_uci": facts["uci"],
                             "source": "endgame theory tree (data/coaching/endgame_theory_tree.json)"},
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
    bare = _SQUARE_RE.sub(" ", _NOTATION_RE.sub(" ", _PLACEHOLDER_RE.sub("", text)))
    if _DIGIT_RE.search(bare):  # moves and squares are notation, not numbers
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
    "You choose the objective, the positions and the questions, and you write plain English. "
    "You NEVER explain why a move works: the board, the provers and the stored engine line "
    "supply every reason. Any move you name must be legal in that position. Pick positions "
    "only by their id from the candidate list. Reply with JSON only."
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
            "concept": "the general idea in short sentences; no moves, no squares, no claim about a position",
            "worked_example": {"candidate_id": "id of one of the student's OWN positions", "intro": "one short sentence that sets the scene; no question; the board then shows the move, the line and the reasons"},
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
    try:
        if not chess.Board(cand["fen"]).is_valid():
            return ["start position is not a valid chess position"]
    except Exception:
        return ["position unreadable"]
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
    for field in ("need_title", "why", "concept"):
        filled, nfails = fill_numbers(draft.get(field), summary)
        head_text[field] = filled
        head_fail += [f"{field}: {f}" for f in nfails]
        head_fail += [f"{field}: {f}" for f in plain_text_failures(filled)]
        if not filled.strip():
            head_fail.append(f"{field} is empty")
        elif field == "concept" and (has_chess_notation(filled) or _SQUARE_RE.search(filled)):
            head_fail.append("concept names a move or square (it must be general)")
    steps_out = []
    seen = set()
    worked = draft.get("worked_example") or {}
    queue = ([dict(worked, role="worked_example")] if worked.get("candidate_id") else []) + \
        [dict(x, role="practice") for x in (draft.get("steps") or [])[:MAX_STEPS + 3]]
    for i, st in enumerate(queue):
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
        fields = ("intro",) if st["role"] == "worked_example" else ("question", "hint")
        for field in fields:
            filled, nfails = fill_numbers(st.get(field), summary)
            texts[field] = filled.strip()
            why_drop += [f"{field}: {f}" for f in nfails]
            why_drop += [f"{field}: {f}" for f in plain_text_failures(filled)]
            if cand is not None:
                why_drop += [f"{field}: {f}" for f in san_failures(filled, cand["fen"])]
            if cand is not None:
                why_drop += [f"{field}: {f}" for f in word_claim_failures(filled, cand["facts"], evidence)]
        if st["role"] == "worked_example":
            if "?" in texts.get("intro", ""):
                why_drop.append("intro asks a question (the worked example shows; practice asks)")
        elif not str(st.get("question") or "").strip():
            why_drop.append("question is empty")
        if why_drop:
            dropped.append({"candidate_id": cid, "role": st["role"], "reasons": why_drop})
            continue
        why = why_evidence(cand) if st["role"] == "worked_example" else None
        broken = [w for w in (why or []) if w.get("error")]
        if broken:  # a verifier crashed: fix it, do not ship a half-proved example
            dropped.append({"candidate_id": cid, "role": st["role"],
                            "reasons": [f"{w['source']}: {w['error']}" for w in broken]})
            continue
        if why is not None:
            if cand["source"] != "own_game":
                dropped.append({"candidate_id": cid, "role": st["role"],
                                "reasons": ["the worked example must be the student's own position"]})
                continue
            shown_ex = worked_show(cand, why)
            bad = plain_text_failures(shown_ex["note"])
            if bad:
                dropped.append({"candidate_id": cid, "role": st["role"],
                                "reasons": [f"note: {f}" for f in bad]})
                continue
            seen.add(cid)
            steps_out.append({
                "step": len(steps_out) + 1,
                "candidate_id": cid,
                "source": cand["source"],
                "role": "worked_example",
                "intro": texts.get("intro", ""),
                "fen": cand["fen"],
                "student_played": cand.get("played_san"),
                "expected_answer": dict(cand["expected"], graded_by="shown, not graded"),
                "facts": cand["facts"],
                "claims_checked": evidence,
                "board_checks": "pass",
                "why": why,
                "show": shown_ex,
                "delivery": {"tool": "home_line_board", "url": shown_ex["turn"]["href"],
                             "turn": shown_ex["turn"], "graded_by": "shown, not graded"},
            })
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
            "role": st["role"],
            # an endgame-tree step gives its own reviewed feedback (on_correct /
            # on_wrong) on its page; the reason pick is for own positions
            "reason_check": reason_check(cand) if cand["source"] == "own_game" else None,
        })
        if len(steps_out) >= MAX_STEPS:
            break
    has_worked = bool(steps_out) and steps_out[0]["role"] == "worked_example"
    practice = [x for x in steps_out if x["role"] == "practice"]
    if not has_worked:
        head_fail.append("no worked example passed the checks")
    if len(practice) < MIN_PRACTICE:
        head_fail.append(f"only {len(practice)} practice positions passed (need {MIN_PRACTICE})")
    shown = not head_fail
    return {
        "version": AI_LESSON_BUILDER_VERSION,
        "student": student_id,
        "shown": shown,
        "not_shown_reasons": head_fail,
        "need_key": need_key,
        "need_title": head_text["need_title"],
        "position_tag": tag,
        "why": head_text["why"],
        "concept": {"text": head_text["concept"],
                    "source": draft.get("concept_source") or "AI general teaching sentence (no position claims)"},
        "worked_example": steps_out[0] if has_worked else None,
        "practice": practice,
        "steps": steps_out,
        "dropped": dropped,
        "memory_topic_key": memory_topic_key(need_key) if need_key else None,
    }


def worked_show(cand: Mapping[str, Any], why: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """What the worked example shows, all from verified sources: the position,
    the stored best move as an arrow, the stored engine line replayed legally
    (one board per move, so a page can play it out), and the tool reasons.
    `turn` is the Home talk's line-board shape (moment_reason.lesson_board:
    a still board, the move drawn, "One way it goes: ..." under it)."""
    fen, uci = cand["fen"], cand["expected"]["move_uci"]
    board = chess.Board(fen)
    line = []
    for w in why:
        if str(w.get("source", "")).startswith("stored engine line"):
            line = w["text"][len("The best line goes "):-1].split()
    if not line:
        line = [board.san(chess.Move.from_uci(uci))]
    frames, b = [], board.copy()
    for san in line:
        b.push(b.parse_san(san))
        frames.append({"san": san, "fen": b.fen()})
    reasons = [w["text"] for w in why if w.get("text") and not str(w.get("source", "")).startswith("stored engine")]
    note = " ".join(reasons)
    if len(line) > 1:
        note = (note + " " if note else "") + "One way it goes: " + ", ".join(line) + "."
    gid, mn = cand.get("game_id"), cand.get("move_number")
    turn = {"id": "ai_lesson_worked", "kind": "moment", "fen": fen,
            "orientation": "black" if cand.get("color") == "black" else "white",
            "arrows": [[uci[:2], uci[2:4], "green"]], "note": note,
            "href": f"/game/{gid}?move={mn}" if gid else None}
    return {"move_san": line[0], "line": line, "frames": frames, "reasons": reasons,
            "note": note, "turn": turn}


def _fork_targets(board: chess.Board, move: chess.Move) -> List[str]:
    """Names of the enemy pieces (not pawns) the moved piece attacks after the
    move, read off the board."""
    after = board.copy()
    after.push(move)
    me = board.turn
    names = []
    for sq in after.attacks(move.to_square):
        pc = after.piece_at(sq)
        if pc and pc.color != me and pc.piece_type != chess.PAWN:
            names.append(f"the {chess.piece_name(pc.piece_type)} on {chess.square_name(sq)}"
                         if pc.piece_type != chess.KING else "the king")
    return sorted(names, key=lambda n: (n != "the king", n))


_MOTIF_WORDS = {
    "mate_in_one": "{san} is checkmate.",
    "free_material": "{san} takes something for free.",
    "fork": "{san} attacks two pieces at once.",
    "skewer": "{san} is a skewer.",
}


def _material_words(cp: Optional[int]) -> Optional[str]:
    """Settled material (stored_line_verifier is a material count, not an
    engine score). A forced mate found while settling is not material."""
    from services.stored_line_verifier import _MATERIAL_MATE_SCORE_CP
    if cp is None or cp < 100:
        return None
    if cp >= _MATERIAL_MATE_SCORE_CP // 2:
        return "The line goes on to checkmate."
    for floor, word in ((900, "a queen"), (500, "a rook"), (300, "a piece"), (100, "a pawn")):
        if cp >= floor:
            return f"This line wins {word} or more."  # gain over the line, not the lead
    return None


def why_evidence(cand: Mapping[str, Any]) -> List[Dict[str, str]]:
    """Why the expected move works, from verified evidence only (Step 3b,
    binding): the board describer, the tactic provers, the stored engine line
    replayed legally and settled by the material verifier. No AI words. When
    nothing proves a reason, only the verified line is shown."""
    out: List[Dict[str, str]] = []
    fen, uci = cand["fen"], cand["expected"]["move_uci"]
    board = chess.Board(fen)
    move = chess.Move.from_uci(uci)
    san = board.san(move)
    try:
        from services.said_on_board import describe
        line = describe(board.copy(), move)
        if line and "is possible there." not in line:  # says nothing about why
            out.append({"source": "said_on_board.describe (board)", "text": line})
    except Exception as e:  # never silent: the reviewer sees it, the student does not
        out.append({"source": "said_on_board.describe failed", "error": repr(e)[:200]})
    try:
        from services.tactic_opportunity import opportunities
        ops = opportunities(fen, uci) or {}
        for motif, v in ops.items():
            if v.get("eligible") and uci in (v.get("chances") or []):
                text = _MOTIF_WORDS[motif].format(san=san)
                if motif == "fork":
                    hit = _fork_targets(board, move)
                    if len(hit) >= 2:
                        text = f"{san} attacks {' and '.join(hit[:2])}."
                out.append({"source": f"tactic_opportunity prover ({motif})", "text": text})
    except Exception as e:
        out.append({"source": "tactic_opportunity failed", "error": repr(e)[:200]})
    pv = cand.get("pv_after_best") or []
    if pv:
        try:
            from services.stored_line_verifier import replay_stored_line, settled_material_gain_cp
            rep_ = replay_stored_line(board, uci, pv[:8])
            shown = list(rep_.replayed_san)[:7]
            if shown:
                out.append({"source": "stored engine line (pv_after_best), replayed legally",
                            "text": "The best line goes " + " ".join(shown) + "."})
                gain = settled_material_gain_cp(rep_) if rep_.complete else None
                words = _material_words(gain)
                if rep_.checkmate and rep_.checkmating_color == board.turn:
                    out.append({"source": "stored_line_verifier (checkmate in the line)",
                                "text": "The line ends in checkmate."})
                elif words:
                    out.append({"source": "stored_line_verifier.settled_material_gain_cp", "text": words})
        except Exception as e:
            out.append({"source": "stored_line_verifier failed", "error": repr(e)[:200]})
    if not any(o.get("text") for o in out):
        # nothing proves a reason: show the verified move itself (R129-checked)
        out.append({"source": "stored engine best move (one-search gap checked)",
                    "text": f"The best move here is {san}."})
    return out


REASON_OPTIONS = (
    "It gives check.",
    "It takes a piece.",
    "It attacks two pieces at once.",
    "It sets up checkmate.",
) + tuple(f"It attacks their {p}." for p in ("pawn", "knight", "bishop", "rook", "queen")) \
  + tuple(f"It protects my {p}." for p in ("pawn", "knight", "bishop", "rook", "queen"))
MAX_REASON_OPTIONS = 5
MAX_TRUE_REASONS = 3


def reason_check(cand: Mapping[str, Any]) -> Dict[str, Any]:
    """Feedback on the student's reasoning, settled on the board by the
    existing typed-claim checker (said_on_board.claim, used by Home 2's
    read_said). Options are kept only where the checker gives a verdict; the
    reply is the checker's own words (home_two_student._said_line)."""
    from services.said_on_board import claim  # a missing checker must fail loudly
    from services.home_two_student import _said_line
    opts = []
    for text in REASON_OPTIONS:
        c = claim(cand["fen"], cand["expected"]["move_uci"], text)
        if c.get("true") is None:
            continue
        opts.append({"text": text, "board_says": bool(c["true"]), "code": c.get("code"),
                     "reply": _said_line(c.get("code") or "", c)})
    # true ones first (each the checker's own verdict), then false ones
    # up to MAX_TRUE_REASONS true ones (check/take/fork first, the list order),
    # then false ones, so the pick is a real choice
    true_ = [o for o in opts if o["board_says"]][:MAX_TRUE_REASONS]
    opts = (true_ + [o for o in opts if not o["board_says"]])[:MAX_REASON_OPTIONS]
    line = [w["text"] for w in why_evidence(cand) if w.get("source", "").startswith("stored engine")]
    return {
        "options": opts,
        # a typed reason the checker cannot read ("unread"): no AI 'because';
        # show the verified continuation instead (Step 3b binding note)
        "unread_reply": "The board cannot check that idea. " + (line[0] if line else ""),
        "typed": "said_on_board.claim(fen, expected_uci, said) -> home_two_student._said_line(code, c)",
    }


def step_delivery(cand: Mapping[str, Any], tag: Optional[str]) -> Dict[str, Any]:
    """Which existing tool delivers a step, its link, and who grades it."""
    if cand["source"] == "endgame_lesson":
        return {
            "tool": "endgame_lesson",
            "lesson_key": cand["lesson_key"],
            "url": f"/endgames/{cand['lesson_key']}",
            "note": "VerifiedEndgameLesson page; GET /api/endgames/lesson/{category}/{lesson}",
            "graded_by": "POST /api/endgames/check-move (endgame_theory_service: the lesson's own correct moves)",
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


# ------------------------------------------------------------------ needs
# Direction change (Mohit via coordinator, 16 Dec): the AI's part is student
# intelligence. It names learning NEEDS as ids from the closed canonical list
# (data/detector_catalogue_v1.csv, 523 rows) and cites the student's own
# verified positions. The code checks every citation and sets the confidence
# by a fixed rule; lesson content comes from the deterministic mapping.

CATALOGUE_PATH = Path(__file__).resolve().parent.parent / "data" / "detector_catalogue_v1.csv"


def catalogue() -> Dict[str, Dict[str, str]]:
    import csv
    with CATALOGUE_PATH.open(encoding="utf-8-sig", newline="") as fh:
        return {r["detector_id"]: r for r in csv.DictReader(fh)}


# Which catalogue ids this builder's evidence can stand behind, and the test
# a cited position must pass. comparison=True: the catalogue row asks for a
# comparison (e.g. with adequate-clock decisions) this builder does not
# compute, so the need never rises above tentative.
NEED_EVIDENCE: Dict[str, Dict[str, Any]] = {
    "CG-16-18": {"test": lambda c: "convert_won_games" in c["tags"]
                 and c["facts"].get("advantage_origin") == ORIGIN_ESTABLISHED, "comparison": False,
                 "shows": "a winning score (+3 or more) the student already had before the opponent's "
                          "last move, in a game not won, and a costly move"},
    "CG-05-10": {"test": lambda c: c["facts"].get("advantage_origin") == ORIGIN_HANDED
                 and int(c["facts"].get("cp_loss") or 0) >= CONVERT_DROP_CP, "comparison": False,
                 "shows": "the opponent's last move handed over a winning chance (more than the student "
                          "had before it), and a costly move"},
    "CG-14-40": {"test": lambda c: {"convert_won_games", "endgame_technique"} <= set(c["tags"])
                 and c["facts"].get("advantage_origin") == ORIGIN_ESTABLISHED,
                 "comparison": False, "shows": "an established winning endgame not converted, and a costly move"},
    "CG-12-06": {"test": lambda c: "endgame_technique" in c["tags"] and bool(c["facts"].get("best_is_pawn_move"))
                 and bool(c["facts"].get("best_pawn_is_passed")), "comparison": False,
                 "shows": "in an endgame, the best move pushed a passed pawn and another move was played"},
    "CG-17-09": {"test": lambda c: "quiet_plan" in c["tags"], "comparison": False,
                 "shows": "a balanced middlegame, the best move quiet, a costly other move played"},
    "CG-12-11": {"test": lambda c: "quiet_plan" in c["tags"] and bool(c["facts"].get("best_is_pawn_break")),
                 "comparison": False, "shows": "a quiet position where the best move was a pawn break"},
    "CG-03-01": {"test": lambda c: "clock_pressure" in c["tags"], "comparison": True,
                 "shows": "a costly move with under a minute left (no adequate-clock comparison computed)"},
}
OBSERVED_MIN_POSITIONS = 3
OBSERVED_MIN_GAMES = 3
MIN_NEED_POSITIONS = 2


def _citation(c: Mapping[str, Any]) -> Dict[str, Any]:
    f = c["facts"]
    return {"candidate_id": c["id"], "game_id": c.get("game_id"), "move_number": c.get("move_number"),
            "color": c.get("color"), "played_san": c.get("played_san"),
            "best_san": c["expected"]["move_san"], "student_score_cp": f.get("student_score_cp"),
            "cp_loss": f.get("cp_loss"), "one_search_gap_cp": f.get("one_search_gap_cp"),
            "clock_seconds_left": f.get("clock_seconds_left")}


def validate_needs(draft_needs: Sequence[Mapping[str, Any]], cands: Sequence[Mapping[str, Any]],
                   student_id: str, own_game_ids: Iterable[str],
                   profile_text: str = "") -> Dict[str, Any]:
    """Check the AI's needs. Each draft need: {"need_id", "evidence": [candidate ids]}.
    Kept only if the id is canonical, has an evidence rule here, and at least
    MIN_NEED_POSITIONS cited positions are the student's own, show the need,
    and pass the board checks (incl. the R129 one-search gap). Confidence:
    observed = OBSERVED_MIN_POSITIONS+ positions in OBSERVED_MIN_GAMES+ games
    and no comparison needed; else tentative. The AI never sets it."""
    cat = catalogue()
    own = set(own_game_ids)
    by_id = {c["id"]: c for c in cands}
    kept, dropped = [], []
    for n in draft_needs or []:
        nid = str(n.get("need_id") or "")
        reasons, bad, cited = [], [], []
        rule = NEED_EVIDENCE.get(nid)
        if nid not in cat:
            reasons.append("not an id in the canonical catalogue")
        elif rule is None:
            reasons.append("no evidence rule for this id in the builder (closed map)")
        else:
            for cid in n.get("evidence") or []:
                c = by_id.get(cid)
                if c is None or c["source"] != "own_game" or c.get("game_id") not in own:
                    bad.append({"candidate_id": cid, "reason": "not one of the student's verified positions"})
                elif not rule["test"](c):
                    bad.append({"candidate_id": cid, "reason": "does not show this need"})
                elif check_step(c):
                    bad.append({"candidate_id": cid, "reason": "; ".join(check_step(c))})
                elif all(x["id"] != cid for x in cited):
                    cited.append(c)
            if len(cited) < MIN_NEED_POSITIONS:
                reasons.append(f"fewer than {MIN_NEED_POSITIONS} verified positions cited")
        if reasons:
            dropped.append({"need_id": nid, "reasons": reasons, "rejected_citations": bad})
            continue
        refs = [r for r in n.get("profile_refs") or [] if f'id="{r}"' in (profile_text or "")]
        games = {c["game_id"] for c in cited}
        pool = [c for c in cands if c["source"] == "own_game" and c.get("game_id") in own
                and rule["test"](c) and not check_step(c)]
        observed = (len(cited) >= OBSERVED_MIN_POSITIONS and len(games) >= OBSERVED_MIN_GAMES
                    and not rule["comparison"])
        kept.append({
            "need_id": nid,
            # coach memory's valid_topic allows lower case only (1D, 16 Dec);
            # the exact id rides in the event's concepts field
            "memory_topic_key": memory_topic_key(nid.lower()),
            "concepts": [nid],
            "name": cat[nid]["detector"],
            "category": cat[nid]["category"],
            "confidence": "observed" if observed else "tentative",
            "confidence_rule": (f"observed = {OBSERVED_MIN_POSITIONS}+ verified positions in "
                                f"{OBSERVED_MIN_GAMES}+ games, and no comparison the catalogue asks for"
                                + ("; this row asks for a comparison not computed" if rule["comparison"] else "")),
            "a_position_shows": rule["shows"],
            "evidence": [_citation(c) for c in cited],
            "evidence_available": {"positions": len(pool), "games": len({c["game_id"] for c in pool})},
            "rejected_citations": bad,
            # Step 1 profile lines the AI read for this need; kept only if the
            # anchor exists in that profile. Support only: never sets confidence.
            "profile_refs": refs,
        })
    return {"version": AI_LESSON_BUILDER_VERSION, "student": student_id,
            "catalogue": "backend/data/detector_catalogue_v1.csv", "needs": kept, "dropped": dropped}
