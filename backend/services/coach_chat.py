"""coach_chat.py -- the student asks, and the same coach answers.

2026-12-09, docs/north_star_coach_scope.md, Milestone D "Coach Chat reads it".

There is one coach. Game Review and Play With Coach already speak from one
StudentContext (services/coaching_conversation_runtime.build_student_context)
and one current objective; this is the same coach when the student speaks
first. Nothing about the student is worked out here.

Two things a student may not be told:

  * a chess claim the board or the engine has not settled. When he asks about
    a move, that move is evaluated and the existing conversation verifier
    (coaching_conversation.verify_act_text) reads the answer. When he does
    not, no engine runs and the coach may name no move and judge no position:
    it may say where a piece stands, what can really be taken, and how to look.
  * a fact about himself that is in no store. Every sentence about what he
    does, how often, or what happened before is read against the same briefing
    the coach was given.

A failed claim is handed back once. If it fails again, or the model is slow or
down, the answer is built here from the verified facts alone (`plain_answer`),
so the fallback still says something true and useful.

During a live game the coach does not hand over the move: asked about a move
he is considering it says whether that move holds up, and never names another.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import time
from datetime import datetime, timezone
from collections import OrderedDict
from dataclasses import dataclass, replace
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import chess
import chess.pgn

from services.coaching_conversation import (
    _ENGINE_NUMBER_RX,
    _SAN_RX,
    _call_within,
    StudentContext,
    parse_act_payload,
    verify_act_text,
)
from services.coaching_moment_facts import (
    MomentFacts,
    MoveOption,
    build_moment_facts,
    material_balance_cp,
)
from services.narrator_claim_verifier import verify_position_text
from services.student_briefing import (
    _HABIT_RX,
    _HE_DOES_RX,
    _NOT_KNOWN_RX,
    _SPOKEN,
    _TOPIC_WORDS,
    _sentences,
    _topic,
    _violation,
    HIS_WORK_RX,
    SHOW_A_GAME_RX,
    HOW_OFTEN_STEPS,
    how_often,
    how_often_words,
    TOUCH_WORDS,
    for_this_question,
    move_verdict,
    second_objective,
    student_briefing,
    topic_of,
    touches_objective,
)

logger = logging.getLogger(__name__)

CHAT_MODEL = os.environ.get("COACH_CHAT_MODEL") or os.environ.get(
    "COACHING_CONVERSATION_MODEL", "gpt-6-luna")
# The review coach thinks hard about whether to speak at all. Here he has been
# asked, so there is nothing to decide.
CHAT_EFFORT = os.environ.get("COACH_CHAT_EFFORT", "low")
CHAT_TIMEOUT_S = float(os.environ.get("COACH_CHAT_TIMEOUT_S", "15"))
CHAT_DEPTH = int(os.environ.get("COACH_CHAT_DEPTH", "12"))
ENGINE_TIMEOUT_S = float(os.environ.get("COACH_CHAT_ENGINE_TIMEOUT_S", "8"))
CONTEXT_TTL_S = 300.0
# An answer without his own game in it beats making him wait for it.
EVIDENCE_TIMEOUT_S = 4.0
MAX_QUESTION = 500
# The coach's own model, then a quicker one if it has not answered in time. He
# is waiting mid-game, and one slow model must not cost him the answer.
FAST_MODEL = os.environ.get("COACH_CHAT_FAST_MODEL", "gpt-4o-mini")
FIRST_TRY_S = float(os.environ.get("COACH_CHAT_FIRST_TRY_S", "9"))
# A runaway client is the only thing this stops; no student types this fast.
MAX_PER_HOUR = int(os.environ.get("COACH_CHAT_PER_HOUR", "60"))

_PIECE_NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
               chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}


# --------------------------------------------------------------- the game he is in

@dataclass(frozen=True)
class ChatMove:
    by_student: bool
    san: str
    fen_before: str
    cost_cp: int = 0
    # What the review measured for this move, when it measured one. Separate
    # from cost_cp because cost_cp falls back to 0, and 0 is "good": a move
    # nobody graded would otherwise be handed to the student as a fine move.
    stored_cp: Optional[int] = None
    # The move number as the board counts it. LAST on purpose: callers pass
    # the first five positionally, and inserting a field above stored_cp
    # silently shifted every one of them.
    move_number: int = 0


@dataclass(frozen=True)
class ChatPosition:
    """The game he is in, read off the session document."""

    fen: str
    student_white: bool
    moves: Tuple[ChatMove, ...] = ()
    over: bool = False

    @property
    def board(self) -> chess.Board:
        return chess.Board(self.fen)

    @property
    def his_turn(self) -> bool:
        return not self.over and (self.board.turn == chess.WHITE) == self.student_white

    def moves_played(self) -> Dict[str, List[str]]:
        mine = [m.san for m in self.moves if m.by_student]
        theirs = [m.san for m in self.moves if not m.by_student]
        return ({"white": mine, "black": theirs} if self.student_white
                else {"white": theirs, "black": mine})


def position_from_session(doc: Optional[Mapping[str, Any]]) -> Optional[ChatPosition]:
    """None when the session holds no readable board."""
    doc = doc or {}
    fen = doc.get("current_fen")
    if not fen:
        return None               # chess.Board(None) is an empty board, not an error
    try:
        board = chess.Board(fen)
    except (TypeError, ValueError, AttributeError):
        return None
    white = str(doc.get("user_color") or "white").lower() != "black"
    moves: List[ChatMove] = []
    for row in doc.get("move_history") or []:
        try:
            before = chess.Board(row.get("fen_before"))
            san = before.san(before.parse_san(str(row.get("move"))))
        except Exception:                                  # noqa: BLE001
            continue
        cost = row.get("cp_loss")
        if not isinstance(cost, (int, float)):
            a, b = row.get("eval_before"), row.get("eval_after")
            cost = 0
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                # Stored in pawns, from White's side.
                cost = (a - b) * 100 * (1 if white else -1)
        moves.append(ChatMove(row.get("by") == "player", san, before.fen(),
                              max(0, int(round(cost)))))
    over = (str(doc.get("status") or "active") != "active"
            or board.is_game_over())
    return ChatPosition(board.fen(), white, tuple(moves), over)


def position_from_game(
    game: Optional[Mapping[str, Any]],
    *,
    ply: Optional[int] = None,
    costs: Optional[Mapping[str, int]] = None,
    tried: Sequence[str] = (),
) -> Optional[ChatPosition]:
    """A game he has finished, read off its own PGN.

    The page sends a move number, never a position: the board is walked here
    from the stored game, so a page that asks about a position this student
    never reached gets nothing to talk about. `ply` is the half-move he is
    looking at, counted from 1, and the board is the one AFTER it -- what he
    sees. `costs` is cp_loss by fen_before, from the stored analysis, so a
    position out of his own game needs no fresh engine run. `tried` are moves
    he has pushed on the board himself, each checked as legal here.

    `over` is always True: the game is finished, so the coach may name the
    best move, which in a live game it must not.
    """
    pgn = str((game or {}).get("pgn") or "").strip()
    if not pgn:
        return None
    try:
        parsed = chess.pgn.read_game(io.StringIO(pgn))
    except Exception:                                      # noqa: BLE001
        return None
    if parsed is None:
        return None
    white = str((game or {}).get("user_color") or "white").lower() != "black"
    costs = costs or {}
    board = parsed.board()
    moves: List[ChatMove] = []
    for node in parsed.mainline():
        if ply is not None and len(moves) >= max(0, int(ply)):
            break
        try:
            san = board.san(node.move)
        except Exception:                                  # noqa: BLE001
            break
        before = board.fen()
        stored = costs.get(before)
        stored = int(stored) if isinstance(stored, (int, float)) else None
        moves.append(ChatMove((board.turn == chess.WHITE) == white, san, before,
                              max(0, stored or 0), stored,
                              move_number=int(board.fullmove_number)))
        board.push(node.move)
    if not moves:
        return None
    # Moves he pushed on the board himself. They are his, whatever the turn:
    # he is the one asking. An illegal one ends the walk rather than being
    # skipped, so what follows it is never read onto the wrong position.
    for token in tried:
        try:
            move = board.parse_san(str(token))
            san = board.san(move)
        except Exception:                                  # noqa: BLE001
            break
        moves.append(ChatMove(True, san, board.fen(), 0))
        board.push(move)
    return ChatPosition(board.fen(), white, tuple(moves), True)


# -------------------------------------------------------- what he is asking about

_MOVE_TOKEN_RX = re.compile(
    r"(?<![A-Za-z0-9])(O-O-O|O-O|0-0-0|0-0|[KQRBNkqrn][a-h]?[1-8]?x?[a-h][1-8][+#]?|"
    r"[a-h](?:x[a-h])?[1-8](?:=?[QRBN])?[+#]?)(?![A-Za-z0-9])")
_PAST_RX = re.compile(
    r"\b(?:was|were|did|played|just|last move|my move|that move|went wrong|"
    r"mistake|blunder|should(?: i)? have|could(?: i)? have)\b", re.I)
_WHOLE_GAME_RX = re.compile(
    r"\b(?:this game|the game|went wrong|do wrong|did i lose|why .*\blost\b|"
    r"biggest mistake|worst move|turning point)\b", re.I)
_LAST_MOVE_RX = re.compile(
    r"\b(?:(?:my|that|the|this) (?:last )?move|last move|i (?:just )?played|"
    r"was (?:that|it|this)|what did i (?:just )?do|did i (?:just )?(?:blunder|miss)|"
    r"good move|bad move)\b", re.I)


@dataclass(frozen=True)
class Subject:
    """The one thing the answer is about."""

    kind: str                     # "played" | "considering" | "board" | "none"
    fen: str = ""
    san: str = ""
    move_number: int = 0
    by_student: bool = True


def _moves_in(question: str) -> List[str]:
    out: List[str] = []
    for m in _MOVE_TOKEN_RX.finditer(question):
        token = m.group(1)
        if token[0] == "0":
            token = token.replace("0", "O")
        if re.fullmatch(r"[a-h][1-8]", token) and re.search(
                r"\b(?:on|to|at|from|square)\s*$", question[:m.start()], re.I):
            continue                                   # "the bishop on e4"
        out.append(token)
        if token[0] in "kqrn":
            out.append(token[0].upper() + token[1:])   # "nf3"
    return out


def subject_of(question: str, pos: Optional[ChatPosition]) -> Subject:
    if pos is None:
        return Subject("none")
    his = [m for m in pos.moves if m.by_student]
    board = pos.board
    named = _moves_in(question)
    past = bool(_PAST_RX.search(question))

    def considering() -> Optional[Subject]:
        if not pos.his_turn:
            return None
        for token in named:
            try:
                return Subject("considering", pos.fen,
                               board.san(board.parse_san(token)))
            except Exception:                              # noqa: BLE001
                continue
        return None

    def played() -> Optional[Subject]:
        wanted = {t.rstrip("+#") for t in named}
        for m in reversed(his):
            if m.san.rstrip("+#") in wanted:
                return Subject("played", m.fen_before, m.san, m.move_number,
                               m.by_student)
        return None

    for look in ((played, considering) if past or not pos.his_turn
                 else (considering, played)):
        found = look()
        if found:
            return found
    if his and not named:
        if _WHOLE_GAME_RX.search(question) and (pos.over or past):
            worst = max(his, key=lambda m: m.cost_cp)
            if worst.cost_cp >= 100:
                return Subject("played", worst.fen_before, worst.san,
                               worst.move_number, worst.by_student)
        if _LAST_MOVE_RX.search(question):
            return Subject("played", his[-1].fen_before, his[-1].san,
                           his[-1].move_number, his[-1].by_student)
    return Subject("board", pos.fen)


# --------------------------------------------------------------- the chess facts

@dataclass(frozen=True)
class BoardRead:
    """What the rules alone settle about the position. No engine."""

    student_white: bool
    his_turn: bool
    over: bool = False
    in_check: bool = False
    mine_loose: Tuple[Tuple[str, str], ...] = ()      # (piece, square)
    # Of those, the squares something of his DOES guard. Loose here means
    # the exchange wins material, which it can with a guard on it, so the
    # words have to tell the two apart.
    mine_guarded: Tuple[str, ...] = ()
    theirs_loose: Tuple[Tuple[str, str], ...] = ()
    checks: int = 0
    captures: int = 0
    last_theirs: str = ""
    last_theirs_hits: bool = False     # his opponent's last move attacks mine_loose
    material: int = 0                  # in pawns, the student's side


def _loose(board: chess.Board, color: bool) -> Tuple[Tuple[str, str], ...]:
    """Pieces of `color` the other side could legally take and come out ahead."""
    from services.first_steps import is_hanging

    probe = board.copy(stack=False)
    if probe.turn == color:
        if probe.is_check():
            return ()             # he must answer the check; do not guess past it
        probe.push(chess.Move.null())
    takeable = {m.to_square for m in probe.legal_moves if probe.is_capture(m)}
    return tuple((_PIECE_NAME[p.piece_type], chess.square_name(sq))
                 for sq, p in board.piece_map().items()
                 if p.color == color and sq in takeable and is_hanging(board, sq))


def read_board(pos: ChatPosition) -> BoardRead:
    board = pos.board
    me = chess.WHITE if pos.student_white else chess.BLACK
    last = next((m for m in reversed(pos.moves) if not m.by_student), None)
    said = last.san if last else ""
    material = round(material_balance_cp(board, pos.student_white) / 100)
    if pos.over:
        return BoardRead(pos.student_white, False, over=True, last_theirs=said,
                         material=material)
    his = pos.his_turn
    mine = _loose(board, me)
    hits = False
    if last and his and mine:
        landed = chess.Board(last.fen_before).parse_san(last.san).to_square
        hits = any(chess.parse_square(sq) in board.attacks(landed) for _, sq in mine)
    return BoardRead(
        pos.student_white, his, in_check=board.is_check() and his,
        mine_loose=mine,
        mine_guarded=tuple(sq for _p, sq in mine
                           if board.attackers(me, chess.parse_square(sq))),
        theirs_loose=_loose(board, not me), material=material,
        checks=sum(board.gives_check(m) for m in board.legal_moves) if his else 0,
        captures=sum(board.is_capture(m) for m in board.legal_moves) if his else 0,
        last_theirs=said, last_theirs_hits=hits)


def _material_words(pawns: int) -> str:
    if pawns == 0:
        return "level on material"
    size = {1: "a pawn", 2: "two pawns"}.get(abs(pawns), "a lot" if abs(pawns) > 5
                                             else "about a piece")
    return f"{'ahead' if pawns > 0 else 'behind'} on material, by {size}"


def describe_board(read: BoardRead) -> str:
    lines = [f"The student has the {'White' if read.student_white else 'Black'} pieces. "
             + ("The game is over." if read.over else
                "It is his move." if read.his_turn else "It is his opponent's move.")]
    if read.last_theirs:
        lines.append(f"His opponent's last move was {read.last_theirs}.")
    if read.in_check:
        lines.append("He is in check and must deal with that first.")
    for piece, square in read.mine_loose:
        lines.append(f"His {piece} on {square} can be taken and it costs him.")
    if read.last_theirs_hits:
        lines.append(f"{read.last_theirs} is the move that attacked it.")
    lines.append(f"Counting the pieces, he is {_material_words(read.material)}.")
    if not read.mine_loose and not read.in_check and not read.over:
        lines.append("None of his pieces can simply be taken right now.")
    if read.theirs_loose and read.his_turn:
        lines.append("Something of his opponent's looks as if it can be taken. "
                     "Tell him to look for it and to check the answer before "
                     "taking. Do NOT tell him which piece or where.")
    if read.his_turn:
        lines.append(f"He has {read.checks} check(s) and {read.captures} "
                     "capture(s) to look at. Do not name them; he finds them.")
    lines.append("That is all you have looked at. You have not judged any move "
                 "here, so do not recommend one, name a tactic or say who is "
                 "better. If he wants the best move, do not say you cannot: tell "
                 "him you want him to find it, and where to start looking."
                 if not read.over else
                 "That is all you have looked at. If he asks where it went wrong, "
                 "ask him which move felt wrong and you will look at it with him.")
    return "\n".join(lines)


def _line_in_words(fen: str, line: Sequence[str], student_white: bool) -> str:
    """An engine line as plain events: who moves, and what gets taken."""
    board = chess.Board(fen)
    said: List[str] = []
    for san in line:
        try:
            move = board.parse_san(str(san))
        except Exception:                                  # noqa: BLE001
            break
        who = "he" if (board.turn == chess.WHITE) == student_white else "his opponent"
        bit = f"{who} plays {san}"
        if board.is_capture(move):
            square = move.to_square
            if board.is_en_passant(move):
                square += -8 if board.turn == chess.WHITE else 8
            victim = board.piece_at(square)
            if victim:
                bit += (f", taking the {_PIECE_NAME[victim.piece_type]} on "
                        f"{chess.square_name(square)}")
        board.push(move)
        if board.is_checkmate():
            bit += ", checkmate"
        elif board.is_check():
            bit += ", check"
        said.append(bit)
    return "; ".join(said)


def settled_material(facts: MomentFacts) -> Optional[int]:
    """His material, in pawns, once the line after his move has gone quiet.

    None when it has not: mid-exchange, a count is not a result.
    """
    board, quiet = chess.Board(facts.fen_before), False
    for step in facts.played.line_san:
        try:
            move = board.parse_san(str(step))
        except Exception:                                  # noqa: BLE001
            return None
        # A capture nobody can take back has settled too.
        capture = board.is_capture(move)
        board.push(move)
        quiet = not capture or not any(
            reply.to_square == move.to_square for reply in board.legal_moves)
    if len(facts.played.line_san) < 2 or not quiet or board.is_check():
        return None
    return round(material_balance_cp(board, facts.mover_is_white) / 100)


def _material_when_told(sentence: str, facts: MomentFacts) -> Optional[int]:
    """The count at the point the sentence has reached: the last move it names.

    "After Kxd8 you're a pawn down" is wrong when the pawn goes a move later.
    """
    claim = _MATERIAL_RX.search(sentence)
    played = facts.played.san.rstrip("+#")
    # The ply the claim hangs off is the move named NEAREST to it, reading
    # left to right -- "...they take back; after Nxe5, you're a pawn down" is
    # about Nxe5, not about the first move the sentence mentions.
    nearest = None
    for found in _SAN_RX.finditer(sentence[:claim.start()] if claim else ""):
        bare = found.group(0).rstrip("+#")
        if bare != played and not _SQUARE_RX.fullmatch(bare):
            nearest = bare
    if nearest is None:
        return settled_material(facts)
    board = chess.Board(facts.fen_before)
    for step in facts.played.line_san:
        try:
            board.push_san(str(step))
        except Exception:                                  # noqa: BLE001
            return None
        # The FIRST time the line reaches that move: an engine line can name
        # the same move twice (this row's own line plays cxb4 at ply 5 and
        # again at ply 8), and the student reads it in order.
        if str(step).rstrip("+#") == nearest:
            return round(material_balance_cp(board, facts.mover_is_white) / 100)
    return None               # it names a move this line never reaches


_VERDICT_WORDS = {
    "near_best": "The move is as good as anything else on the board.",
    "a_bit_worse": "The move is playable; something else was a little better.",
    "much_worse": "The move costs him. Something else was clearly better.",
    "unknown": "The engine could not settle this move. Do not judge it.",
}

# The card's five tiers, in the three words this answer speaks in.
_TIER_VERDICT = {"best": "near_best", "excellent": "near_best",
                 "good": "near_best", "inaccuracy": "a_bit_worse",
                 "mistake": "much_worse", "serious": "much_worse",
                 "blunder": "much_worse"}


def stored_verdict(cost_cp: Optional[int],
                   graded: Optional[str] = None,
                   *,
                   card_best: Optional[str] = None,
                   played_san: Optional[str] = None,
                   card_text: Optional[str] = None) -> Optional[str]:
    """How the review already graded this move, in the chat's own words.

    The card is written from the analysis, which scores the played move and
    the best move in one search at its own depth. The chat runs a fresh,
    shallower search. Two searches of one position disagree, and when they
    do the student reads a card calling his move a blunder next to a coach
    calling it playable. Severity already exists to stop exactly that
    (services/severity.py, after 574 of 10,557 cards contradicted their own
    caption), so a move out of his own game is graded there, not here.

    `graded` is the grade THE CARD shows, off the card record he is looking
    at. The student reads the card and the chat side by side, so the chat
    must not be a third grader (coordinator, 20 Dec). Not the analysis row's
    own `evaluation`, which disagrees with the card both ways: G-S03-28 m24
    is 49cp / "blunder" on the row and 9039cp / "blunder" on the card, and
    G-S10-12 m33 is 397cp / "inaccuracy" on the row where the card says
    blunder and its text says "allows a forced mate".

    `card_best` and `played_san` settle what the word cannot. The card's
    severity says "good" over text that names a better move -- G-S01-26 m5
    d3, 85cp, severity "good", "You played d3; Nd3 was stronger" -- and the
    chat then said "d3 was a good move" and stopped, the opposite of the card
    he is reading (coordinator, 20 Dec). So: a card that names a better move
    is at least a bit worse, and the word may only raise it from there. The
    other way round too -- G-S11-27 m4 fxe5 is the engine's OWN best move at
    31cp and its card says "a small mistake" -- a move that IS the best move
    is never called worse, whatever the card says. That card is wrong and is
    with Game Review.

    None when there is no grade to read: a live game, or a move he tried on
    the board. Those are the engine's to judge, as before.
    """
    bare_best = str(card_best or "").rstrip("+#")
    bare_played = str(played_san or "").rstrip("+#")
    # The card put forward the move he played: nothing was better.
    if bare_best and bare_played and bare_best == bare_played:
        return "near_best"
    word = str(graded or "").strip().lower()
    # The worker writes this as an Enum, so a stored row can read back
    # "Evaluation.BLUNDER" instead of "blunder".
    if "." in word:
        word = word.rsplit(".", 1)[-1]
    # A card that names a better move cannot leave the move called good.
    floor = ("a_bit_worse" if bare_best and bare_played
             and bare_best != bare_played else "near_best")
    # ...but "names a better move" has to mean the CARD says so, not just that
    # the engine's pick differs. Reading the 110-answer run of 21 Dec, 9 answers
    # argued with a card that was praising him -- "Nice move. You bring your
    # knight out with Nc3" answered by "Nf3 was a little better", at move 3,
    # where that is not a correction a coach would make. The floor stays
    # wherever anything else says the move was worse: the card's own text
    # putting a move forward ("Nd3 was stronger", "instead"), or a grade or a
    # cost that is not quiet. All three have to be quiet to let praise stand.
    if floor == "a_bit_worse" and _TIER_VERDICT.get(word) == "near_best" \
            and not _CARD_PUTS_FORWARD.search(str(card_text or "")):
        quiet = cost_cp is None
        if not quiet and isinstance(cost_cp, (int, float)):
            from services.severity import classify_severity
            quiet = _TIER_VERDICT.get(classify_severity(
                int(cost_cp), mover_is_user=True).tier) == "near_best"
        if quiet:
            floor = "near_best"
    order = ["near_best", "a_bit_worse", "much_worse"]
    said = _TIER_VERDICT.get(word)
    if said is None and isinstance(cost_cp, (int, float)):
        # No card for this move: the cost answers, as it did before any card.
        from services.severity import classify_severity
        said = _TIER_VERDICT.get(
            classify_severity(int(cost_cp), mover_is_user=True).tier)
    if said is None:
        return floor if floor != "near_best" else None
    return max(said, floor, key=order.index)


def _stored_cost(pos: Optional[ChatPosition],
                 subject: Subject) -> Optional[int]:
    """The cp_loss the review already measured for the move he asked about.

    Matched on the position it was played in AND the move, never on the move
    alone: Nf3 twice in a game is two moves.
    """
    if pos is None or subject.kind != "played" or not subject.san:
        return None
    want = subject.san.rstrip("+#")
    for move in pos.moves:
        if (move.by_student and move.fen_before == subject.fen
                and move.san.rstrip("+#") == want):
            # 0 is a real grade ("good"); None means nobody graded it.
            return move.stored_cp
    return None



def describe_move(facts: MomentFacts, subject: Subject,
                  student: StudentContext = StudentContext(),
                  graded: Optional[str] = None,
                  card: Optional[str] = None) -> str:
    played = facts.played
    verdict = graded or move_verdict(facts)
    considering = subject.kind == "considering"
    lines = [f"He is asking about his move {played.san}"
             + (" in a game still going on. He has NOT played it yet."
                if considering else ", which he has played."),
             f"Checked with the engine: {_VERDICT_WORDS[verdict]}"]
    shown = [played]
    if not considering:
        shown += [o for o in facts.options if o.is_engine_best and not o.is_played]
    for option in shown:
        if option.is_engine_best and not option.is_played:
            # Whose move it is, written here rather than left to be worked out.
            # "The strongest move was a3." said nothing about ownership, and
            # the model filled the gap wrongly: four answers in the 22 December
            # rerun and three in the one before called the student's OWN best
            # move "your opponent's strongest move" (#5, #15, #66, #96, and
            # #84, #86, #110). It is his move: it is his turn.
            lines.append(f"HIS strongest move was {option.san} -- his own move, "
                         f"not his opponent's. It is his turn in this position.")
        # A good move needs no line recited, and the better move is for him to
        # look at again, not to be lectured on. The line belongs to the move
        # that went wrong, up to the point where he can see it.
        worth_showing = option.is_played and verdict != "near_best"
        steps = option.line_san[:4 if worth_showing else 1] or (option.san,)
        lines.append(f"  {_line_in_words(facts.fen_before, steps, facts.mover_is_white)}.")
        if not worth_showing:
            continue
        if len(steps) < 2:
            lines.append(f"  What would follow {option.san} is not known; do not say.")
        else:
            count = settled_material(facts)
            lines.append("  Do not say who comes out ahead on material."
                         if count is None else
                         f"  When it settles he is {_material_words(count)}.")
    if considering and verdict != "near_best":
        lines.append("There is a stronger move, and you must not tell him what it "
                     "is or hint at the square: it is his game. Tell him what is "
                     "wrong with this one, if the line above shows it.")
    lines += filter(None, [TOUCH_WORDS[touches_objective(facts, student)]])
    if card:
        # The card on the page beside him, in its own words. It is written and
        # checked, so a tactic or an attacked piece named HERE may be repeated
        # -- the sentence below forbids inventing one, not quoting this.
        lines.append(f"The card he is looking at says: \"{card}\" You may say "
                     "that back to him in your own words, but change no square, "
                     "no piece and no move in it.")
    lines.append("Name at most two moves, only from above, each given to the side "
                 "that plays it, and put the stronger move in a sentence of its "
                 "own. Do not name a tactic, and do not say a piece is attacked, "
                 "defended, weak or safe unless the card above says it: nothing "
                 "else of that kind was looked at.")
    return "\n".join(lines)


_facts_cache: "OrderedDict[Tuple[str, str], MomentFacts]" = OrderedDict()


def _move_facts_blocking(fen: str, san: str) -> Optional[MomentFacts]:
    hit = _facts_cache.get((fen, san))
    if hit is not None:
        return hit
    from services.coaching_conversation_runtime import _engine_path
    from stockfish_service import StockfishEngine

    path = _engine_path()
    if not path:
        return None
    board = chess.Board(fen)
    with StockfishEngine(path=path, threads=1, hash_mb=64) as engine:
        facts = build_moment_facts(fen_before=fen, played_san=san,
                                   move_number=board.fullmove_number,
                                   engine=engine, depth=CHAT_DEPTH)
        if len(facts.played.line_san) < 2:
            # Outside the engine's top moves -- the bad moves, which are the
            # ones he asks about -- the shared builder leaves no line, and a
            # coach who cannot say what goes wrong has nothing to teach.
            after = chess.Board(fen)
            after.push_san(facts.played.san)
            reply = engine.get_candidate_lines(after, num=1, depth=CHAT_DEPTH,
                                               pv_length=4) or []
            line = [str(s) for s in ((reply[0] if reply else {}).get("line_san") or [])]
            if line:
                facts = replace(facts, options=tuple(
                    replace(o, line_san=(o.san, *line)) if o.is_played else o
                    for o in facts.options))
    _facts_cache[(fen, san)] = facts
    while len(_facts_cache) > 128:
        _facts_cache.popitem(last=False)
    return facts


def facts_from_stored(row: Mapping[str, Any]) -> Optional[MomentFacts]:
    """The move as the REVIEW saw it: its grade, its best move and both lines.

    The grade alone was not enough. The card and the chat agreed on how bad
    the move was while still naming two different best moves, because only
    the number came from the analysis and the move came from a fresh,
    shallower search. Everything the answer says about his own game now
    comes from the one search the card was written from.

    None when the row is not usable; the caller then runs the engine, as it
    does for a live game and for a move he tries on the board.
    """
    fen, san = str(row.get("fen_before") or ""), str(row.get("move") or "")
    best = str(row.get("best_move") or "")
    if not fen or not san:
        return None
    try:
        board = chess.Board(fen)
        played = board.san(board.parse_san(san))
    except Exception:                                      # noqa: BLE001
        return None
    evals = {str(c.get("move_san")): c.get("eval_cp")
             for c in (row.get("candidates") or [])
             if isinstance(c.get("eval_cp"), (int, float))}
    replies = _replies_after(board, played)

    def option(move: str, line_key: str, is_played: bool) -> Optional[MoveOption]:
        try:
            move = board.san(board.parse_san(move))
        except Exception:                                  # noqa: BLE001
            return None
        line = [move] + [str(s) for s in (row.get(line_key) or [])]
        return MoveOption(san=move, eval_cp=_as_cp(evals.get(move)),
                          line_san=tuple(_legal_prefix(fen, line)),
                          legal_replies=replies if is_played
                          else _replies_after(board, move),
                          is_played=is_played, is_engine_best=not is_played)

    options = [option(played, "pv_after_played", True)]
    if best and best.rstrip("+#") != played.rstrip("+#"):
        options.append(option(best, "pv_after_best", False))
    options = [o for o in options if o is not None]
    if not options or not options[0].is_played:
        return None
    return MomentFacts(
        fen_before=board.fen(), played_san=played,
        mover_is_white=board.turn == chess.WHITE,
        move_number=int(row.get("move_number") or board.fullmove_number),
        options=tuple(options), engine={"source": "stored_analysis"},
        stored=dict(row))


def _as_cp(value: Any) -> Optional[int]:
    return int(value) if isinstance(value, (int, float)) else None


def _replies_after(board: chess.Board, san: str) -> Tuple[str, ...]:
    """Every legal answer to a move. The rules, not the engine."""
    try:
        after = board.copy(stack=False)
        after.push_san(san)
    except Exception:                                      # noqa: BLE001
        return ()
    return tuple(after.san(m) for m in after.legal_moves)


def _legal_prefix(fen: str, line: Sequence[str]) -> List[str]:
    """The part of a stored line the board still accepts, and no more."""
    board, out = chess.Board(fen), []
    for san in line:
        try:
            move = board.parse_san(str(san))
        except Exception:                                  # noqa: BLE001
            break
        out.append(board.san(move))
        board.push(move)
    return out


async def _move_facts(subject: Subject) -> Optional[MomentFacts]:
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_move_facts_blocking, subject.fen, subject.san),
            timeout=ENGINE_TIMEOUT_S)
    except Exception as exc:                               # noqa: BLE001
        logger.warning("coach chat: engine unavailable: %s", type(exc).__name__)
        return None


# ------------------------------------------------------------ checking the chess

_SQUARE_RX = re.compile(r"\b[a-h][1-8]\b")
_PIECE_WORDS = r"(?:pawn|knight|bishop|rook|queen|king|piece)s?"
# Geometry and tactics. No engine line settles these in words, so about this
# position they are guesses whoever is asking.
_GEOMETRY = (
    r"fork(?:s|ed|ing)?|pin(?:s|ned|ning)?|skewer\w*|discovered|double attack|"
    r"back[- ]rank|deflect\w*|overload\w*|decoy|zugzwang|compensation|weak\w*|"
    r"expos\w*|initiative|tempo|attack(?:s|ed|ing)?|threat\w*|defend\w*|"
    r"protect\w*|undefended|unprotected|hanging|loose|trapped|pressure|"
    r"control\w*|develop\w*|cent(?:er|re)")
_UNPROVED_WITH_ENGINE_RX = re.compile(rf"\b(?:{_GEOMETRY})\b", re.I)
# With no engine, nobody has judged the position at all.
_UNPROVED_RX = re.compile(
    rf"\b(?:{_GEOMETRY}|mates?|checkmates?|mating|sacrific\w*|winning|losing|lost|"
    r"better|worse|equal|advantage|ahead|behind|best move|strong(?:er|est)?|"
    r"safe|danger\w*|active|passive|can (?:be taken|take|win|capture)|"
    r"for (?:free|nothing)|forced)\b", re.I)
_ABOUT_HERE_RX = re.compile(
    r"\b(?:here|right now|this position|this move|that move|the board|"
    r"you(?:'re| are)|your (?:position|king|queen|rook|bishop|knight|pawn|piece)s?|"
    r"(?:your|the) opponent(?:'s)?|they(?:'re| are)?|it(?:'s)?|there(?:'s| is| are))\b",
    re.I)
# Telling him how to look is teaching, not a claim -- unless it names a square.
_INSTRUCTION_RX = re.compile(
    r"^\W*(?:so,?\s+|and\s+|then,?\s+|but\s+|now,?\s+|first,?\s+|next time,?\s+)?"
    r"(?:before|look|ask|check|find|see (?:if|whether|what)|count|stop|pause|"
    r"when|whenever|if|start|make sure|take (?:a|one)|compare|remember to|"
    r"scan|work|try to|go through)\b"
    r"|\b(?:ask yourself|look for|look at|check (?:if|whether|what|that|every|for)|"
    r"see (?:if|whether))\b|\?\s*$", re.I)
_LOOSE_WORD_RX = re.compile(
    r"\b(?:can (?:just |simply |now )?be taken|hanging|loose|undefended|"
    r"unprotected|in danger|under attack|attack(?:s|ed|ing)?|"
    r"for (?:free|nothing))\b", re.I)
# "I haven't worked out whether you're winning" claims nothing.
_NOT_JUDGED_RX = re.compile(
    r"\b(?:I|we)(?:'ve| have)?\s*(?:haven['’]t|have not|can['’]t|cannot|don['’]t|"
    r"do not|won['’]t|not)\b|\bhas(?:n['’]t| not) been\b|\bI want you to find\b", re.I)
_MATERIAL_RX = re.compile(
    r"\b(?:material|piece count|pieces? (?:up|down)|pawns? (?:up|down|ahead|behind)|"
    r"(?:up|down) (?:a|two) (?:pawn|piece)s?)\b", re.I)
_NOTHING_LOOSE_RX = re.compile(
    r"\b(?:nothing|none|no pieces?)\b.{0,40}\b(?:taken|hanging|loose|danger)\b", re.I)
_PIECE_WORD_RX = re.compile(r"\b(pawn|knight|bishop|rook|queen|king)s?\b", re.I)
_TAKES_RX = re.compile(
    rf"(?P<san>{_SAN_RX.pattern})[^,.;!?]{{0,24}}?\b(?:takes|taking|took|captures|"
    r"capturing|captured|grabs|wins|winning|picks up)\s+(?:your|their|the|his|a)?\s*"
    r"(?:\w+\s)?(?P<piece>pawn|knight|bishop|rook|queen)\b"
    # "Kxd8 and takes that pawn with Nxe5": Nxe5 is doing the taking
    rf"(?![^,.;!?]{{0,12}}\b(?:with|by)\s+{_SAN_RX.pattern})")
# One move stopping or allowing another is a chess claim nobody worked out.
_STOPS_RX = re.compile(
    r"\b(?:prevents?|preventing|stops?|stopping)\s+(?:your opponent(?:'s)?\s+|your\s+|"
    rf"their\s+)?(?:\w+ing\s+)?{_SAN_RX.pattern}")
_TAKES_WITH_RX = re.compile(
    r"\b(?:takes?|taking|took|captures?|captured|wins?)\s+(?:your|their|the|his|a)\s+"
    r"(?P<piece>pawn|knight|bishop|rook|queen)\b[^.;!?]{0,20}?\b(?:with|by)\s+"
    rf"(?P<san>{_SAN_RX.pattern})")
_TRADE_RX = re.compile(
    r"\b(?:trad(?:e|es|ed|ing)|exchang\w+|swap\w*|tak(?:e|es|ing) back|took back|"
    r"recaptur\w+)\b", re.I)
_PUSH_RX = re.compile(r"\b(?:play|push|try|consider|go)\s+[a-h][1-8]\b", re.I)


# ------------------------------------- a claim belongs to the move it is about
#
# Both false claims in the 21 Dec run on real games were the same fault, and it
# is not "names a move from the middle of the line": a claim that is TRUE
# somewhere was re-attached to a move or a moment where it is not true. The
# checks above ask "is this true?" and never "true of the move this sentence is
# about?" -- #3 offered Rb3+, right at ply 5, as the reply to the move he had
# just played; #102 took "they take the knight on h7 with Qxh7", true after the
# move he played, and glued it to the better move, after which that knight is
# White's own and Qxh7 is not legal at all.
_OPP_WORD = r"(?:they|your opponent|the opponent|black|white)"
_OPP_REPLY_RX = re.compile(
    rf"\b{_OPP_WORD}\b"
    r"(?:\s+(?:can|could|will|would|may|might|then|simply|just|still|now|also))*"
    r"\s+(?:plays?|played|answers?\s+with|replies?\s+with|responds?\s+with)\s+"
    rf"(?P<san>{_SAN_RX.pattern})", re.I)
# A move named as the one he did NOT play is not what the sentence is about.
_INSTEAD_RX = re.compile(
    r"\b(?:instead of|rather than|better than|in place of|not|you played|"
    r"he played|you chose)\s+$", re.I)


def _sentence_subject(sentence: str, facts: MomentFacts) -> Optional[MoveOption]:
    """The move this sentence is about: the first one of ours it names."""
    by_san = {o.san.rstrip("+#"): o for o in facts.options}
    for found in _SAN_RX.finditer(sentence):
        option = by_san.get(found.group(0).rstrip("+#"))
        if option is not None and not _INSTEAD_RX.search(sentence[:found.start()]):
            return option
    return None


def _board_after(facts: MomentFacts, option: MoveOption) -> Optional[chess.Board]:
    board = chess.Board(facts.fen_before)
    try:
        board.push_san(str(option.san))
    except Exception:                                      # noqa: BLE001
        return None
    return board


# "forks the rook on a1 and the bishop on e3", "threatens the knight on e4".
# The board settles these outright, so they are not guesses -- they were held
# as guesses anyway, 28 of the 37 cards the checker and the card disagreed on
# in the 110-answer run of 21 Dec.
_PROVABLE_CLAIM_RX = re.compile(
    r"\b(?:forks?|forking|forked|attacks?|attacking|threatens?|threatening|"
    r"hits?|hitting)\b", re.I)
_ON_SQUARE_RX = re.compile(
    rf"\b(?P<whose>your|their|his|its|the|an?)?\s*"
    rf"(?P<piece>{_PIECE_WORDS})\s+on\s+(?P<sq>[a-h][1-8])\b", re.I)


def _geometry_proved(sentence: str, facts: MomentFacts) -> Optional[bool]:
    """Does the board prove this fork or attack? None when it cannot say.

    Only claims of the shape "<our move> attacks <their piece> on <square>"
    are answered. A claim about what the OPPONENT's move does to US --
    "O-O allows Bxe2 forking your queen on d1" -- names a move that is not
    ours, so the piece that does the attacking is not the one this would put
    on the board. Those return None and are judged as before.

    KNOWN LIMIT, left in deliberately (coordinator, 21 Dec): only the attacks
    of the piece that MOVED are read. A discovered attack is the other case --
    the move steps out of the way and a piece behind it does the hitting -- so
    a true discovered-attack claim comes back False and is refused. That is the
    safe direction to be wrong in, and it is a refusal rather than a false
    claim reaching a student, but it IS wrong. How often it happens is being
    counted on the next 110-answer run before anything is built for it.
    """
    if not facts.options or not _PROVABLE_CLAIM_RX.search(sentence):
        return None
    targets = [(m.group("piece").lower().rstrip("s"), m.group("sq"))
               for m in _ON_SQUARE_RX.finditer(sentence)
               if (m.group("whose") or "").lower() != "your"]
    if not targets or len(targets) != len(_ON_SQUARE_RX.findall(sentence)):
        return None
    option = _sentence_subject(sentence, facts)
    if option is None:
        return None
    board = chess.Board(facts.fen_before)
    try:
        move = board.parse_san(str(option.san))
    except Exception:                                      # noqa: BLE001
        return None
    board.push(move)
    mover = not board.turn
    landed = board.piece_at(move.to_square)
    if landed is None or landed.color != mover:
        return None
    attacked = board.attacks(move.to_square)
    for word, square in targets:
        victim = board.piece_at(chess.parse_square(square))
        if victim is None or victim.color == mover:
            return False              # nothing of theirs stands there
        if chess.parse_square(square) not in attacked:
            return False              # the piece that moved does not hit it
        if word != "piece" and chess.piece_name(victim.piece_type) != word:
            return False              # it is there, but it is not that piece
    return True


def _claims_belong_to_the_move(text: str, facts: MomentFacts) -> List[Dict[str, str]]:
    """Every claim checked against the board its own move makes."""
    out: List[Dict[str, str]] = []
    if not facts.options:
        return out
    subject = facts.played
    for sentence in _sentences(text):
        # The move under discussion carries over: "Ng4 was better. Then they
        # play ..." is two sentences about one move.
        subject = _sentence_subject(sentence, facts) or subject
        line = [str(s).rstrip("+#") for s in (subject.line_san or ())]
        reply = line[1] if len(line) > 1 else None
        for found in _OPP_REPLY_RX.finditer(sentence):
            said = found.group("san")
            if reply and said.rstrip("+#") != reply:
                out.append(_violation(
                    "not_the_reply",
                    f"offers {said} as the answer to {subject.san}. The answer "
                    f"is {reply}. {said} comes later in the line, if at all, "
                    "and by then the board is not this one."))
        named = {m.group("san") for rx in (_TAKES_RX, _TAKES_WITH_RX)
                 for m in rx.finditer(sentence)}
        named = {s for s in named if s.rstrip("+#") not in line}
        if not named:
            continue
        board = _board_after(facts, subject)
        if board is None:
            continue
        legal = {board.san(m).rstrip("+#") for m in board.legal_moves}
        # One ply further down the real line too: "they take back, you recapture
        # with Nxd5" is a fair two-move claim, and the recapture is not legal
        # until the taking back has happened.
        if reply:
            try:
                board.push_san(reply)
                legal |= {board.san(m).rstrip("+#") for m in board.legal_moves}
            except Exception:                              # noqa: BLE001
                pass
        for said in sorted(named):
            if said.rstrip("+#") not in legal:
                out.append(_violation(
                    "claim_on_another_board",
                    f"says {said} where the sentence is about {subject.san}. "
                    f"After {subject.san}, {said} cannot be played at all, so "
                    "that is true of some other move, not this one."))
    return out


def _captured_by(san: str, facts: MomentFacts) -> set:
    """The kinds of piece `san` takes, anywhere in the lines in evidence."""
    out: set = set()
    for option in facts.options:
        board = chess.Board(facts.fen_before)
        for step in option.line_san or (option.san,):
            try:
                move = board.parse_san(str(step))
            except Exception:                              # noqa: BLE001
                break
            if str(step).rstrip("+#") == san.rstrip("+#"):
                if board.is_en_passant(move):
                    out.add("pawn")
                elif board.is_capture(move):
                    out.add(_PIECE_NAME[board.piece_at(move.to_square).piece_type])
            board.push(move)
    return out


_COUNT_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4}
_WORTH = {"pawn": 1, "knight": 3, "bishop": 3, "piece": 3,
          "rook": 5, "queen": 9, "exchange": 2}
_AMOUNT_RX = re.compile(
    r"\b(?:(?P<count>an?|one|two|three|four)\s+)?"
    r"(?P<piece>pawn|knight|bishop|rook|queen|piece|exchange)s?\b", re.I)


def _claimed_amount(sentence: str, claim: "re.Match") -> Optional[int]:
    """How much the sentence says he is up or down, in pawns.

    None when it names no amount -- "well behind", "a lot worse" -- which is
    a direction and nothing more, and is judged as one.
    """
    around = sentence[max(0, claim.start() - 14):claim.end()]
    found = _AMOUNT_RX.search(around)
    if not found:
        return None
    worth = _WORTH.get(found.group("piece").lower())
    if worth is None:
        return None
    return _COUNT_WORDS.get((found.group("count") or "a").lower(), 1) * worth


def _material_claim_is_true(sentence: str, read: BoardRead) -> bool:
    # "ended up behind", "even after": neither is about the count
    sentence = re.sub(r"\bend(?:s|ed|ing)? up\b|\beven (?:after|though|if|when|with)\b",
                      "", sentence, flags=re.I)
    ahead = re.search(r"\b(?:ahead|up|more|extra|winning)\b", sentence, re.I)
    behind = re.search(r"\b(?:behind|down|less|losing|short)\b", sentence, re.I)
    level = re.search(r"\b(?:level|equal|even|same)\b", sentence, re.I)
    if bool(ahead) + bool(behind) + bool(level) != 1:
        return False
    if not (read.material > 0 if ahead else
            read.material < 0 if behind else read.material == 0):
        return False
    # The direction was the whole test until 21 Dec, so "you're a pawn down"
    # passed on a board where he was a PIECE down -- answer #32 of the 110-run,
    # which said it after Nxe5, where the count is -3. The amount has to be
    # read too. One pawn of slack, because the count is rounded and a swap can
    # sit beside the piece the sentence is about.
    claim = _MATERIAL_RX.search(sentence)
    said = _claimed_amount(sentence, claim) if claim else None
    if said is None or level:
        return True
    return abs(said - abs(read.material)) <= 1


def _material_words_are_true(sentence: str, pawns: Optional[int]) -> bool:
    if pawns is None:
        return False
    return _material_claim_is_true(sentence, BoardRead(True, False, material=pawns))


def _mate_is_on_the_board(text: str, facts: MomentFacts) -> bool:
    """Does the board itself show the mate the words name?

    The chat's verifier packet carries no mate branches (`evidence_lines` is
    empty), so under strict_v2 every mate sentence comes back held for want of
    "branch-owned transition evidence" -- including a mate that is simply
    there. Measured on the 22 Dec rerun: #21 said "your opponent has mate with
    Qxh2#" after dxc6, and python-chess agrees it is mate. A true mate is the
    one thing a student must be told, so it is proved here rather than
    believed, and the shared caption verifier is left alone.
    """
    named = [m.group(0) for m in _SAN_RX.finditer(text)
             if not _SQUARE_RX.fullmatch(m.group(0).rstrip("+#"))]
    if not named:
        return False
    bare = {s.rstrip("+#") for s in named}
    board = chess.Board(facts.fen_before)
    try:
        board.push_san(str(facts.played.san))
    except Exception:                                      # noqa: BLE001
        return False
    # The mate as the immediate reply to the move he played.
    for san in bare:
        after = board.copy(stack=False)
        try:
            after.push_san(san)
        except Exception:                                  # noqa: BLE001
            continue
        if after.is_checkmate():
            return True
    # Or further down the line the engine stored.
    walk = board.copy(stack=False)
    for step in facts.played.line_san:
        try:
            walk.push_san(str(step))
        except Exception:                                  # noqa: BLE001
            break
        if walk.is_checkmate() and str(step).rstrip("+#") in bare:
            return True
    # Or the move he played is the mate ("Qe1# was a good move").
    done = chess.Board(facts.fen_before)
    try:
        done.push_san(str(facts.played.san))
    except Exception:                                      # noqa: BLE001
        return False
    return done.is_checkmate() and facts.played.san.rstrip("+#") in bare


# A recapture the words promise -- "their king can take back" -- is a move, and
# a move is legal or it is not. Three of the 110 answers on 22 Dec named one
# that cannot be played: #52 and #75 both said the king takes back on f7 when
# the knight there was defended and Kxf7 was not legal at all, and #12 called a
# rook won for a bishop "an even trade". The claim is read off the board here.
_BACK_VERB_RX = re.compile(
    r"\b(?:tak(?:e|es|ing)|captur(?:e|es|ing)|recaptur(?:e|es|ing))\b", re.I)
_EVEN_TRADE_RX = re.compile(
    r"\b(?:even|equal|level)\s+(?:trade|exchange|swap)\b"
    r"|\btrade\s+is\s+(?:even|equal|level)\b"
    r"|\bso\s+it(?:'s| is)\s+(?:an?\s+)?(?:even|equal|level)\b", re.I)
_BACK_PIECE_RX = re.compile(
    r"\b(king|queen|rook|bishop|knight|pawn)s?\b", re.I)


def _recapture_claim(sentence: str, facts: MomentFacts,
                     subject: Optional[MoveOption] = None
                     ) -> Optional[Dict[str, str]]:
    """A "they take back" sentence, checked on the board for legality and worth."""
    takes_back = [m for m in _BACK_VERB_RX.finditer(sentence)
                  if m.group(0).lower().startswith("recaptur")
                  or re.match(r"[^.;!?]{0,30}?\bback\b", sentence[m.end():], re.I)]
    if not takes_back:
        return None
    option = _sentence_subject(sentence, facts) or subject
    if option is None:
        # "You take the pawn, and your opponent's king can take back, so it's
        # an even trade." names no move at all, so the subject is the move the
        # answer is about. Without this the whole check is slipped by putting
        # the move in the sentence before: that is how #75 kept the same false
        # sentence through the 22 December rerun while #52, the same claim with
        # the move named beside it, was caught.
        if [m for m in _SAN_RX.finditer(sentence)
                if not _SQUARE_RX.fullmatch(m.group(0).rstrip("+#"))]:
            return None
        option = facts.played
    board = chess.Board(facts.fen_before)
    try:
        move = board.parse_san(str(option.san))
    except Exception:                                      # noqa: BLE001
        return None
    if not board.is_capture(move):
        return None
    before = round(material_balance_cp(board, facts.mover_is_white) / 100)
    board.push(move)
    backs = [m for m in board.legal_moves if m.to_square == move.to_square]
    can = {chess.piece_name(board.piece_at(m.from_square).piece_type) for m in backs
           if board.piece_at(m.from_square) is not None}
    # Whose piece the words put on the job: only the clause the verb sits in,
    # so the piece he just TOOK ("you take their bishop, and their knight and
    # pawn can take back") is not mistaken for the one taking back.
    told: set = set()
    for verb in takes_back:
        start = max((sentence.rfind(c, 0, verb.start()) for c in ",;"), default=-1)
        told |= {w.lower().rstrip("s")
                 for w in _BACK_PIECE_RX.findall(sentence[start + 1:verb.start()])}
    missing = sorted(told - can)
    if missing:
        return _violation(
            "recapture_is_not_legal",
            f"says their {' and '.join(missing)} takes back on "
            f"{chess.square_name(move.to_square)}, and that move is not legal"
            + (f" (only their {' or '.join(sorted(can))} can)" if can
               else " (nothing of theirs can take back there)") + ".")
    if not can and not told:
        return _violation(
            "recapture_is_not_legal",
            f"says the piece on {chess.square_name(move.to_square)} is taken "
            "back, and nothing of theirs can take there.")
    if _EVEN_TRADE_RX.search(sentence) and backs:
        evens = []
        for back in backs:
            after = board.copy(stack=False)
            after.push(back)
            evens.append(round(material_balance_cp(after, facts.mover_is_white) / 100))
        if all(abs(end - before) > 1 for end in evens):
            end = min(evens, key=lambda v: abs(v - before))
            return _violation(
                "trade_is_not_even",
                f"calls {option.san} an even trade. Counting the pieces, he goes "
                f"from {before:+d} to {end:+d} once it is taken back, so it is "
                "not even.")
    return None


# ------------------------------------------- the closed list of proved facts
#
# docs/chat_closed_fact_list_scope.md, signed 22 December. Four rounds of
# per-fault checks and the coach still invented chess -- it told a student the
# opponent's king could take a piece back on a square where that move was not
# legal, in two different games. Each check was written after a false sentence
# had already reached someone, which means the next false sentence is always a
# shape nobody has written a check for yet.
#
# So the order is turned round. The board writes down every fact first; the
# coach writes English about those facts; and a move or a square in the answer
# that is not on the list is cut before any check runs. The checks stay behind
# the cut as the second net.
#
# This is not a gag. Measured on the same 110 real positions, 22 December: the
# list holds 66 facts at the median position and 18 at the thinnest, and not
# one of the 110 came out with fewer than three.
#
# What the list deliberately does NOT hold: the best move and the grade. Those
# stay with the card. A fresh search named a different best move in 25 of 110,
# but 16 of those were ties inside 20cp and only 7 were real, all of them late
# endgames -- so the honest reading is that a second opinion is not needed and
# is not wanted, because the student reads the card and the chat side by side.
@dataclass(frozen=True)
class FactList:
    """Every chess fact the answer may use, settled before a word is written."""

    moves: frozenset = frozenset()      # SAN the answer is allowed to name
    squares: frozenset = frozenset()    # squares it is allowed to point at
    counts: frozenset = frozenset()     # material readings, his side, in pawns
    mates: frozenset = frozenset()      # SAN that is mate on the board

    def __bool__(self) -> bool:
        return bool(self.moves or self.squares)


def build_fact_list(facts: Optional[MomentFacts],
                    pos: Optional[ChatPosition]) -> FactList:
    """Read the whole list off the board. No engine call, no model, no store."""
    moves, squares, counts, mates = set(), set(), set(), set()
    # What really happened in his game is a fact: he may ask about any of it.
    for done in (pos.moves if pos else ()):
        moves.add(str(done.san).rstrip("+#"))
    fen = facts.fen_before if facts is not None else (pos.fen if pos else "")
    if fen:
        try:
            start = chess.Board(fen)
        except Exception:                                  # noqa: BLE001
            start = None
        if start is not None:
            # A square with something standing on it can be pointed at. What is
            # claimed about the piece there is still the checks' business.
            squares |= {chess.square_name(sq) for sq in start.piece_map()}
    if facts is None:
        return FactList(frozenset(moves), frozenset(squares),
                        frozenset(counts), frozenset(mates))
    counts.add(round(material_balance_cp(chess.Board(facts.fen_before),
                                         facts.mover_is_white) / 100))
    for option in facts.options:
        board = chess.Board(facts.fen_before)
        for step in (option.line_san or (option.san,)):
            try:
                move = board.parse_san(str(step))
            except Exception:                              # noqa: BLE001
                break
            bare = str(step).rstrip("+#")
            moves.add(bare)
            squares.add(chess.square_name(move.from_square))
            squares.add(chess.square_name(move.to_square))
            board.push(move)
            counts.add(round(
                material_balance_cp(board, facts.mover_is_white) / 100))
            if board.is_checkmate():
                mates.add(bare)
    return FactList(frozenset(moves), frozenset(squares),
                    frozenset(counts), frozenset(mates))


def cut_to_the_list(text: str, flist: FactList) -> Tuple[str, List[Dict[str, str]]]:
    """What is left of the answer once everything off the list is taken out.

    A sentence is dropped whole rather than patched: half a chess sentence is
    not a smaller claim, it is a vaguer one. If every sentence goes, the caller
    is left with nothing and tells him so.
    """
    if not flist:
        return text, []
    kept: List[str] = []
    cut: List[Dict[str, str]] = []
    for sentence in _sentences(text):
        named = {m.group(0).rstrip("+#") for m in _SAN_RX.finditer(sentence)
                 if not _SQUARE_RX.fullmatch(m.group(0).rstrip("+#"))}
        off = sorted(named - flist.moves)
        if off:
            cut.append(_violation(
                "move_is_not_on_the_list",
                f"names {', '.join(off)}, which is not among the moves anything "
                "here has looked at."))
            continue
        stray = sorted(set(_SQUARE_RX.findall(sentence)) - flist.squares)
        if stray:
            cut.append(_violation(
                "square_is_not_on_the_list",
                f"points at {', '.join(stray)}, where nothing stands and no "
                "move we looked at goes."))
            continue
        claim = _MATERIAL_RX.search(sentence)
        said = _claimed_amount(sentence, claim) if claim else None
        if said is not None and flist.counts:
            # Signed, not just the size. Comparing magnitudes let "three pawns
            # down" pass against a line where he was two pawns UP, which is the
            # same mistake the material checks were written for.
            behind = re.search(r"\b(?:down|behind|lost|losing)\b", sentence, re.I)
            ahead = re.search(r"\b(?:up|ahead|winning)\b", sentence, re.I)
            if behind and not ahead:
                wants = [-said]
            elif ahead and not behind:
                wants = [said]
            else:
                wants = [said, -said]        # direction not stated: allow either
            if not any(abs(w - c) <= 1 for w in wants for c in flist.counts):
                cut.append(_violation(
                    "amount_is_not_on_the_list",
                    f"puts the count at {wants[0]:+d}, and no point in any line "
                    "we looked at reads that way."))
                continue
        kept.append(sentence)
    return " ".join(kept), cut


# A move belongs to one side. Four answers on 22 December and three on the run
# before gave the student's OWN best move to his opponent -- "your opponent's
# strongest move was c5" in a position where it is HIS turn, so his opponent
# cannot play c5 at all. The board knows whose move it is; nothing else needs
# to work it out.
_THEIRS_RX = re.compile(r"\byour opponent(?:'s|\u2019s)?\b|\bthey\b", re.I)
_YOURS_RX = re.compile(r"\byou\b(?!r opponent)|\byour\b(?! opponent)", re.I)

# A square-shaped token after one of these is a SQUARE, not a pawn move: "the
# knight comes back to d4", "the pawn on h2". Pawn moves are spelled exactly
# like squares, so the preposition is the only thing that separates them.
_PREPOSITION_END_RX = re.compile(
    r"\b(?:on|to|from|at|into|onto|along|towards?|across|near|over|under|"
    r"behind|beside|around|past|off|via|through)$", re.I)
# The best move on a review card is the student's, always. Giving it to the
# opponent is wrong whatever the move is called.
_OPPONENTS_BEST_RX = re.compile(
    r"\byour opponent(?:'s|\u2019s)?\b[^.;!?]{0,24}?\b"
    r"(?:strongest|stronger|best)\s+(?:move|choice|option)\b"
    r"|\byour opponent had the (?:strongest|stronger|best)\b", re.I)


def _wrong_side_owns_the_move(sentence: str, facts: MomentFacts,
                              subject: Optional[MoveOption] = None
                              ) -> Optional[Dict[str, str]]:
    """Does the side the words name actually have that move to play?

    `subject` is the move this sentence is about, which may have been named in
    an earlier sentence: "You should have been looking at d6. If your opponent
    takes the knight on d4 with Nxd4..." is about d6, and after d6 the opponent
    has no Nxd4 at all (#81, 22 December).
    """
    option = subject or facts.played
    start = chess.Board(facts.fen_before)
    after = chess.Board(facts.fen_before)
    try:
        after.push_san(str(option.san))
    except Exception:                                      # noqa: BLE001
        return None
    his = {start.san(m).rstrip("+#") for m in start.legal_moves}
    theirs = {after.san(m).rstrip("+#") for m in after.legal_moves}

    def named(marker_rx, other_rx):
        """Every move the clause after `marker_rx` hands to that side.

        Scanned over the whole clause, not matched once. A single regex with
        one SAN group stops at the FIRST move-shaped token, and in "your
        opponent takes the knight on d4 with Nxd4" that token is the square
        d4 -- thrown out as the square idiom -- so Nxd4 was never reached and
        #81 passed (22 December).

        The clause ends where the OTHER side is named, because that is where
        the attribution changes hands: in "Nxh7 costs you a pawn: they take
        the knight on h7 with Qxh7" a window that runs past "they" hands the
        opponent's move to the student and refuses a true sentence.

        A pawn move is spelled exactly like a square, and four of the eight
        ownership cases were pawn moves (a3, c5, g3, e5), so square-shaped
        tokens cannot be thrown out wholesale -- only those a preposition
        marks as a square.
        """
        out = set()
        for m in marker_rx.finditer(sentence):
            rest = sentence[m.end():]
            ends = [i for i in (rest.find(c) for c in ".;!?:,") if i >= 0]
            flip = other_rx.search(rest)
            if flip is not None:
                ends.append(flip.start())
            clause = rest[:min(ends + [60])]
            for hit in _SAN_RX.finditer(clause):
                token = hit.group(0).rstrip("+#")
                if _SQUARE_RX.fullmatch(token) and _PREPOSITION_END_RX.search(
                        clause[:hit.start()].rstrip()):
                    continue
                out.add(token)
        return out

    # Settled by the frame, not the notation. "The strongest move" in a card is
    # always HIS: it is his turn, and the engine picked it for him. #5 said
    # "Your opponent had the stronger move, a3" in a position where a3 is legal
    # for BOTH sides -- a black pawn on a4 and a white one on a2 -- so no
    # reading of the notation can catch it, and it needs no reading.
    if _OPPONENTS_BEST_RX.search(sentence):
        return _violation(
            "wrong_side_owns_the_move",
            "calls the strongest move his opponent's. The strongest move here "
            "is his own: it is his turn, and it was picked for him.")
    # Anywhere in the subject's own line counts: "they take back and then play
    # X" is a claim about a later ply, not about the immediate reply.
    deeper = {str(s).rstrip("+#") for s in (option.line_san or ())}
    for san in named(_THEIRS_RX, _YOURS_RX):
        # Only when the board is sure: a move that is legal for him and not for
        # them cannot be theirs. A move legal for both sides says nothing.
        if san in his and san not in theirs:
            return _violation(
                "wrong_side_owns_the_move",
                f"gives {san} to his opponent. It is his own move -- it is his "
                "turn, and his opponent cannot play it here.")
        if san not in theirs and san not in his and san not in deeper:
            return _violation(
                "opponent_cannot_play_it",
                f"has his opponent playing {san} after {option.san}, and that "
                "move is not legal there for either side.")
    for san in named(_YOURS_RX, _THEIRS_RX):
        if san in theirs and san not in his:
            return _violation(
                "wrong_side_owns_the_move",
                f"gives {san} to him. It is his opponent's move, not his.")
    return None


# "Rf1 was the strongest move, and you found it" -- he played Kd1. Telling a
# student he found a move he did not play is a plain falsehood about his own
# game, and it reached one on 22 December (#38).
_HE_PLAYED_RX = re.compile(
    rf"\byou\s+(?:found|played|chose|picked|went\s+with)\s+(?:it|that|"
    rf"(?P<san>{_SAN_RX.pattern}))", re.I)


def _says_he_played_what_he_did_not(sentence: str, facts: MomentFacts
                                    ) -> Optional[Dict[str, str]]:
    played = str(facts.played.san).rstrip("+#")
    for m in _HE_PLAYED_RX.finditer(sentence):
        san = (m.group("san") or "").rstrip("+#")
        if san:
            if san != played:
                return _violation(
                    "says_he_played_what_he_did_not",
                    f"says he played {san}. He played {played}.")
            continue
        # "you found it": whatever move the sentence last named is the "it".
        before = [x.group(0).rstrip("+#")
                  for x in _SAN_RX.finditer(sentence[:m.start()])
                  if not _SQUARE_RX.fullmatch(x.group(0).rstrip("+#"))]
        if before and before[-1] != played:
            return _violation(
                "says_he_played_what_he_did_not",
                f"says he found {before[-1]}. He played {played}.")
    return None


def _is_a_trade(san: str, facts: MomentFacts) -> bool:
    """Is `san` a capture in evidence that is taken straight back, like for like?"""
    for option in facts.options:
        board = chess.Board(facts.fen_before)
        line = list(option.line_san)
        for i, step in enumerate(line):
            try:
                move = board.parse_san(str(step))
            except Exception:                              # noqa: BLE001
                break
            here = str(step).rstrip("+#") == san.rstrip("+#") and board.is_capture(move)
            victim = board.piece_at(move.to_square)
            taker = board.piece_at(move.from_square)
            board.push(move)
            if here and victim and i + 1 < len(line):
                try:
                    back = board.parse_san(str(line[i + 1]))
                except Exception:                          # noqa: BLE001
                    break
                value = {chess.KNIGHT: 3, chess.BISHOP: 3}.get
                if (back.to_square == move.to_square
                        and value(victim.piece_type, victim.piece_type)
                        == value(taker.piece_type, taker.piece_type)):
                    return True
    return False


def _loose_claim_is_true(sentence: str, read: BoardRead, happened: set) -> bool:
    """Is a "this can be taken" sentence what the board says?"""
    mine = set(read.mine_loose)
    if read.last_theirs_hits:
        # "a6 attacks your bishop": a6 is the move, not the piece in question
        sentence = " ".join(w for w in sentence.split()
                            if w.strip(".,;:").rstrip("+#") not in happened)
    squares = set(_SQUARE_RX.findall(sentence))
    pieces = {p.lower() for p in _PIECE_WORD_RX.findall(sentence)}
    if squares or pieces:
        # Naming it is only for his own; theirs he is sent to find.
        return (bool(mine) and squares <= {s for _, s in mine}
                and pieces <= {p for p, _ in mine})
    return bool(mine or (read.theirs_loose and read.his_turn))


def chess_violations(text: str, *, facts: Optional[MomentFacts],
                     read: Optional[BoardRead], pos: Optional[ChatPosition],
                     reveal: bool = True) -> List[Dict[str, str]]:
    """Every chess claim in the answer that nothing here has settled."""
    out: List[Dict[str, str]] = []
    if facts is not None:
        out += verify_act_text({"text": text}, facts,
                               moves_played=pos.moves_played() if pos else None)
        # A mate the board shows is not a guess, whatever the packet carries.
        if (any(v.get("check") == "mate_direction" for v in out)
                and _mate_is_on_the_board(text, facts)):
            out = [v for v in out if v.get("check") != "mate_direction"]
        out += _claims_belong_to_the_move(text, facts)
        # The move a sentence is about is often named in the sentence before
        # ("You should have been looking at d6. If your opponent takes ..."),
        # so it is carried forward. Both false claims left after the 22
        # December rerun were a claim parted from its move by a full stop.
        carried: Optional[MoveOption] = None
        for sentence in _sentences(text):
            here = _sentence_subject(sentence, facts)
            if here is not None:
                carried = here
            subject = here or carried
            bad = _recapture_claim(sentence, facts, subject)
            if bad is not None:
                out.append(bad)
            for check in (_wrong_side_owns_the_move,):
                bad = check(sentence, facts, subject)
                if bad is not None:
                    out.append(bad)
            bad = _says_he_played_what_he_did_not(sentence, facts)
            if bad is not None:
                out.append(bad)
        for m in _TAKES_RX.finditer(text):
            taken = _captured_by(m.group("san"), facts)
            if taken and m.group("piece").lower() not in taken:
                out.append(_violation(
                    "wrong_piece_taken",
                    f"says {m.group('san')} takes a {m.group('piece').lower()}, but "
                    f"it takes a {' or a '.join(sorted(taken))}."))
        for m in _TAKES_RX.finditer(text):
            san = m.group("san")
            if _is_a_trade(san, facts) and not _TRADE_RX.search(text):
                out.append(_violation(
                    "trade_told_as_a_loss",
                    f"tells {san} as if that piece was simply taken. It is a trade: "
                    "the other side takes straight back. Say so."))
        if _STOPS_RX.search(text):
            out.append(_violation("unproved_link",
                                  "says one move stops another, and nobody has "
                                  "worked that out."))
        # "takes your queen with Qxd8+": the same claim, the other way round
        for m in _TAKES_WITH_RX.finditer(text):
            san = m.group("san")
            taken = _captured_by(san, facts)
            if taken and m.group("piece").lower() not in taken:
                out.append(_violation(
                    "wrong_piece_taken", f"says {san} takes a "
                    f"{m.group('piece').lower()}, and it does not."))
            elif _is_a_trade(san, facts) and not _TRADE_RX.search(text):
                out.append(_violation(
                    "trade_told_as_a_loss",
                    f"tells {san} as if that piece was simply taken. It is a trade: "
                    "the other side takes straight back. Say so."))
        if not reveal:
            named = {t.rstrip("+#") for t in _SAN_RX.findall(text)}
            allowed = {str(s).rstrip("+#") for s in facts.played.line_san}
            allowed.add(facts.played.san.rstrip("+#"))
            allowed |= {m.san.rstrip("+#") for m in (pos.moves if pos else ())}
            other = {o.san.rstrip("+#") for o in facts.options} - allowed
            if other & named:
                out.append(_violation("gives_the_move_away",
                                      "names a better move. The game is still "
                                      "going: let him find it."))
    else:
        if _ENGINE_NUMBER_RX.search(text):
            out.append(_violation("engine_numbers_in_student_text",
                                  "uses an engine or rating number. Say it in words."))
        if pos is not None:
            packet = {"fen_before": pos.fen,
                      "user_color": "white" if pos.student_white else "black",
                      "evidence_lines": [], "moves_played": pos.moves_played()}
            out += [{**v, "where": "answer"}
                    for v in verify_position_text(text, packet)]

    happened = {m.san.rstrip("+#") for m in (pos.moves if pos else ())}
    unproved = _UNPROVED_RX if facts is None else _UNPROVED_WITH_ENGINE_RX
    for sentence in _sentences(text):
        has_square = bool(_SAN_RX.search(sentence))
        if facts is None:
            unknown = [t for t in _SAN_RX.findall(sentence)
                       if not _SQUARE_RX.fullmatch(t.rstrip("+#"))
                       and t.rstrip("+#") not in happened]
            if unknown or _PUSH_RX.search(sentence):
                out.append(_violation(
                    "move_not_evaluated",
                    f"names a move ({', '.join(unknown) or 'a pawn move'}) that nobody "
                    "has checked. Say how to look instead of what to play."))
                continue
            if pos is None and has_square:
                out.append(_violation("no_board", "talks about a square, but there is "
                                      "no game on the board."))
                continue
        # Before the instructions are let through: "start by answering the threat
        # to your king" is one, and says there is a threat.
        if read is not None and not read.in_check and _KING_HIT_RX.search(
                sentence.replace("\u2019", "'")) and not re.search(
                r"\b(?:if|when|whether|any)\b", sentence, re.I):
            out.append(_violation("king_is_not_attacked",
                                  "says his king is under threat here. It is not in "
                                  "check, and nobody has looked further."))
            continue
        if _INSTRUCTION_RX.search(sentence) and not has_square:
            continue
        if _NOT_JUDGED_RX.search(sentence) and not has_square:
            continue
        if facts is not None and _MATERIAL_RX.search(sentence):
            if not _material_words_are_true(sentence,
                                            _material_when_told(sentence, facts)):
                out.append(_violation("material_count_is_wrong",
                                      "says who comes out ahead on material, and that "
                                      "is not so after the moves it names."))
                continue
        if facts is None and read is not None:
            claim = _MATERIAL_RX.search(sentence)
            if claim:
                # "After Nxe5, you're a pawn down" is a count at a LATER board.
                # With no engine line there is nothing to play out, so that board
                # was never looked at -- and `read` describes the board as it
                # stands, where the claim can be true while the sentence is
                # false. Answer #32 of the 110-run passed exactly this way.
                later = [m.group(0) for m in _SAN_RX.finditer(sentence[:claim.start()])
                         if not _SQUARE_RX.fullmatch(m.group(0).rstrip("+#"))
                         and m.group(0).rstrip("+#") not in happened]
                if later:
                    out.append(_violation(
                        "count_at_a_ply_we_cannot_see",
                        f"counts the material after {later[-1]}, and nobody has "
                        "played the board out that far. Count where the board is, "
                        "or say you have not checked."))
                    continue
                if not _material_claim_is_true(sentence, read):
                    out.append(_violation("material_count_is_wrong",
                                          "gets the count of the pieces wrong."))
                continue
            if _NOTHING_LOOSE_RX.search(sentence):
                if read.mine_loose or read.in_check or read.over:
                    out.append(_violation("nothing_loose_is_false",
                                          "says nothing of his can be taken. That is "
                                          "not what the board says."))
                continue
            if _LOOSE_WORD_RX.search(sentence) and _loose_claim_is_true(
                    sentence, read, happened):
                continue
        if pos is None:
            continue              # no board, so no square: nothing to be wrong about
        hit = unproved.search(sentence)
        if hit and (has_square or _ABOUT_HERE_RX.search(sentence)):
            proved = _geometry_proved(sentence, facts) if facts is not None else None
            if proved is True:
                continue              # the board says it, so it is not a guess
            if proved is False:
                out.append(_violation(
                    "geometry_is_refuted",
                    f"says \"{hit.group(0)}\" and names the square. Played out on "
                    "the board, the piece it names is not there, is not theirs, or "
                    "is not attacked from where the move lands."))
                continue
            out.append(_violation(
                "unproved_position_claim",
                f"says \"{hit.group(0)}\" about this position, and nothing you were "
                "given settles that. Leave it out, or say you have not checked."))
    return out


# --------------------------------------------------- checking what we say of him

_OPENING_NAME_RX = re.compile(
    r"\b(?:sicilian|french defen[cs]e|caro|london|italian|ruy lopez|spanish|"
    r"scandinavian|pirc|king's indian|queen's gambit|king's gambit|scotch|vienna|"
    r"dutch|slav|nimzo|gr[uü]nfeld|benoni|alekhine|modern defen[cs]e|philidor|"
    r"petrov|petroff|catalan|trompowsky|fried liver)\b", re.I)
# What a sentence about him may bring up, and how the briefing would say it.
_TOPICS = tuple((re.compile(a, re.I), re.compile(b, re.I)) for a, b in (
    (r"\bfork\w*", r"\bfork"), (r"\bpin(?:s|ned|ning)?\b", r"\bpin(?:s|ned|ning)?\b"),
    (r"\bskewer\w*", r"\bskewer"),
    (r"\b(?:check)?mat(?:e|es|ing)\b", r"\b(?:check)?mat(?:e|es|ing)\b"),
    (r"\bendgames?\b", r"\bendgame"), (r"\bcastl\w*", r"\bcastl"),
    (r"\bqueens?\b", r"\bqueen"), (r"\bkings?\b", r"\bking"),
    (r"\b(?:clock|time trouble|rush\w*|too fast|quickly|hurry\w*)\b",
     r"\bclock|seconds|took under"),
    (r"\bchecks\b", r"\bcheck"), (r"\bcaptures?\b", r"\bcaptur"),
    (r"\bthreat\w*", r"\bthreat|coming at|attack"),
    (r"\b(?:hang(?:ing)?|loose|undefended|unprotected|can be taken)\b",
     r"\btake|hang|safe|lands? on|undefended"),
    (r"\bopenings?\b", r"actually plays|opening"),
    (r"\b(?:pawn structure|isolated|doubled pawns?)\b", r"pawn structure|isolated|doubled"),
    (r"\bsacrific\w*", r"\bsacrific"),
))
_ABSOLUTE_RX = re.compile(
    r"\byou(?:'ve)? (?:always|never)\b|\bevery time you\b|"
    # "you can't win every game" is a comfort, not a claim about him
    r"\byou\b(?!\s+(?:can't|cannot|won't|don't (?:have|need) to)\b)"
    r"[^.]*\bevery (?:single )?game\b", re.I)
_INVENTED_RX = re.compile(
    r"\b(?:[Yy]esterday|[Ll]ast (?:week|month|night)|[Tt]he other day|"
    r"[Ee]arlier today)\b|\bgame against [A-Z]\w+")
_GROWTH_RX = re.compile(
    r"\byou(?:'ve| have|'re| are)?\s+(?:really |clearly |already )?(?:improv\w+|"
    r"getting better|fixed|mastered|got much better)\b|"
    r"\byou(?:'re| are) (?:an? |so |very |too )?(?:impulsive|careless|lazy|talented|"
    r"gifted|aggressive|impatient)\b", re.I)
_MEMORY_RX = re.compile(r"\b(?:you (?:told|mentioned)|you(?:'ve| have) (?:told|"
                        r"said|mentioned)|you said|last time we)\b", re.I)
_LAST_GAME_RX = re.compile(r"\byour last game\b", re.I)
_NUMBER_WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
_COUNT_RX = re.compile(
    r"(?<![\w.])(\d+|" + "|".join(_NUMBER_WORDS) + r")(?:\s+(?:of your|of the last|"
    r"recent|last|different|separate))*\s*(?:times|games|percent|%|out of)", re.I)


def student_violations(text: str, *, briefing: str, question: str) -> List[Dict[str, str]]:
    """Every sentence about the student that the briefing does not carry.

    `briefing` is exactly what the coach was told (describe_student). It is the
    only place a fact about him can come from, plus his own question.
    """
    out: List[Dict[str, str]] = []
    said = f"{briefing}\n{question}"
    for sentence in _sentences(text):
        if _NOT_KNOWN_RX.search(sentence) and not _COUNT_RX.search(sentence):
            continue                                   # "I don't know that yet"
        if _ABSOLUTE_RX.search(sentence):
            out.append(_violation("absolute_claim_about_student",
                                  "says he always or never does something. Nothing "
                                  "we know says that."))
        if _INVENTED_RX.search(sentence):
            out.append(_violation("invented_event",
                                  "mentions a day or a person that is not in what "
                                  "you know about him."))
        if _GROWTH_RX.search(sentence):
            out.append(_violation("unmeasured_change",
                                  "says he has improved, or labels his character. "
                                  "Neither was measured."))
        if _MEMORY_RX.search(sentence) and not re.search(r"TOLD US|He said", briefing):
            out.append(_violation("invented_memory",
                                  "says he told you something. He has not."))
        if _LAST_GAME_RX.search(sentence) and not re.search("last game", briefing, re.I):
            out.append(_violation("invented_last_game",
                                  "talks about his last game, which you have not read."))
        for m in _OPENING_NAME_RX.finditer(sentence):
            if m.group(0).lower() not in said.lower():
                out.append(_violation("unknown_opening",
                                      f"brings up the {m.group(0)}, which is in nothing "
                                      "you know about him."))
        for m in _COUNT_RX.finditer(sentence):
            if m.group(1).lower() == "one" and re.match(r"one of\b", m.group(0), re.I):
                continue                               # "in one of your games"
            n = _NUMBER_WORDS.get(m.group(1).lower(), m.group(1))
            if not re.search(rf"(?<!\d){n}(?!\d)", said):
                out.append(_violation("uncounted_number",
                                      f"gives a count ({m.group(0)}) that is not in "
                                      "what you know about him."))
        if _HABIT_RX.search(sentence):
            bad = [m.group(0) for a, b in _TOPICS
                   for m in [a.search(sentence)] if m and not b.search(said)]
            if bad:
                out.append(_violation("ungrounded_student_claim",
                                      f"talks about his {', '.join(bad)}, which is not "
                                      "in what you know about him."))
            elif not briefing.strip():
                out.append(_violation("ungrounded_student_claim",
                                      "describes something he does, and you know nothing "
                                      "about him yet. Say you do not know yet."))
    return out


_HIS_RECORD_RX = re.compile(
    r"\b(?:your (?:last |recent )?games?|games you lost|in (?:that|the last|the|one|a) "
    r"(?:(?:most )?recent |newest |latest )?(?:game|one)\b|you (?:usually |often )?(?:open|start)|openings?|"
    r"repertoire|your own game|times|games we(?:'ve)? (?:read|looked|reviewed)|"
    r"(?:a number|many|most|several|some|a few) (?:of )?games|your rule|your habit|"
    r"(?:has been|been|keeps?|has) cost(?:ing)? you|working on|your focus|"
    r"you (?:already |usually |often )?play\b[^.]*\bas (?:white|black)|"
    # What he told us about one of his moves (the briefing's HE TOLD US line
    # names the move): "you told me that with d4 you did not see ..." was
    # refused as talk about a board on Home (loop check, 17 Dec).
    r"(?:last time )?you (?:told|said to) me|you said)\b", re.I)
_RIGHT_HERE_RX = re.compile(r"\b(?:here|right now|this (?:position|game|move))\b", re.I)


# "right now we're working on keeping your pieces safe" is not about this board
_WORKING_ON_RX = re.compile(
    r"\bright now,? (?=(?:we|you)(?:'re| are) working on)|"
    r"(?<=working on )(?:this|here)", re.I)


_REASON_RX = re.compile(
    r"\b(?:because|since|so that|pawn|knight|bishop|rook|queen|king|attack\w*|"
    r"threat\w*|fork\w*|pin\w*|skewer\w*|mat(?:e|es|ing)|hang\w*|trap\w*|defen\w+|"
    r"protect\w*|loose|material|check)\b", re.I)


def _board_claims(text: str, briefing: str, no_board: bool = False) -> str:
    """The part of the answer that is about a board, for the chess check.

    "You open with e4 and Nf3" and "leaving a piece where it can be taken is
    what keeps costing you" are about his games, and `student_violations`
    reads those. Only a sentence that says so, and only moves the briefing
    carries; a sentence about here and now is never excused.
    """
    known = {t.rstrip("+#") for t in _SAN_RX.findall(briefing)}
    # With no board, the two moves his last game is known by can be named. What
    # is said about them is still read.
    line = re.search(r"His last game.*", briefing) if no_board else None
    his_game = {t.rstrip("+#") for t in _SAN_RX.findall(line.group(0))} if line else set()
    out: List[str] = []
    for sentence in _sentences(text):
        here = _RIGHT_HERE_RX.search(_WORKING_ON_RX.sub("", sentence))
        # The move and the better one, and no reason: nobody gave the coach one.
        if his_game and not _REASON_RX.search(sentence):
            sentence = _SAN_RX.sub(
                lambda m: "that move" if m.group(0).rstrip("+#") in his_game
                else m.group(0), sentence)
        if _HIS_RECORD_RX.search(sentence) and not here:
            sentence = _SAN_RX.sub(
                lambda m: "that move" if m.group(0).rstrip("+#") in known
                else m.group(0), sentence)
            if not _SAN_RX.search(sentence):
                continue          # wholly about his record: no board claim in it
        out.append(sentence)
    return " ".join(out)


def violations_in(text: str, *, question: str, briefing: str,
                  facts: Optional[MomentFacts], read: Optional[BoardRead],
                  pos: Optional[ChatPosition], reveal: bool) -> List[Dict[str, str]]:
    text = text.replace("\u2019", "'")        # a model's apostrophe, for the patterns
    return (chess_violations(_board_claims(text, briefing, pos is None), facts=facts,
                             read=read, pos=pos, reveal=reveal)
            + student_violations(text, briefing=briefing, question=question))


# ------------------------------------------------------- how it talks about his work

_QUOTED_RX = re.compile(r"[\"\u201c][^\"\u201c\u201d]{12,}[\"\u201d]")
_COST_GAMES_RX = re.compile(
    r"\b(?:cost(?:s|ing)?|los(?:t|es|ing)) you (?:the |some |a |several |many )?games?\b|"
    r"\byou(?:'ve| have)? (?:lost|been losing) (?:\w+ )?games\b", re.I)
_COST_A_PIECE_RX = re.compile(
    r"\bcost(?:s|ing)? you (?:a|the|your) (?:piece|queen|rook|bishop|knight|pawn)\b|"
    r"\byou(?:'ve| have) lost (?:\w+ )?pieces?\b", re.I)
# "the threat to your king" says there is one. Looking for one does not.
_KING_HIT_RX = re.compile(
    r"\b(?:the|this|that|their|opponent's) (?:\w+ )?(?:threat|attack|check|danger)\w* "
    r"(?:to|on|against|at) your king\b|\byour king(?:'s| is) (?:\w+ )?(?:attacked|"
    r"threatened|under|in danger|in check)\b", re.I)
_RECIPE_RX = re.compile(
    r"\b(?:your|the|this|that) rule\b|\b(?:keep )?work(?:ing)? on this:|"
    r"\bthe one thing (?:you|we)(?:'re| are) working on:", re.I)


def _words(text: str) -> List[str]:
    return re.findall(r"[a-z']+", text.replace("\u2019", "'").lower())


_MOST_LOSSES_RX = re.compile(
    r"\b(?:most|majority|mostly|main|mainly|biggest|usually|always|every|all|each)\b"
    r"[^.!?]*\b(?:loss(?:es)?|los[et]|losing|games?)\b|"
    r"\bthe reason (?:you|why)\b|\b(?:that's|that is|this is|it's|is) why you(?:'re| are)? "
    r"(?:keep |always )?los(?:e|ing)\b", re.I)


_THE_OTHERS_RX = re.compile(r"\b(?:the (?:others|rest)|other (?:\w+ )?(?:loss(?:es)?|games|ones))\b", re.I)
_LAST_GAME_NOW_RX = re.compile(
    r"\b(?:newest|latest|most recent|last) (?:game|one|loss)\b", re.I)
_EACH_ITS_OWN_RX = re.compile(
    r"\bdifferent (?:reason|thing|cause|mistake)s?\b|\bcost(?:ing)? you\b", re.I)


# How often he hears it happened, in words (student_briefing.how_often). Each
# pattern must reach one of his losses, so "every move" or "most players" is
# not a claim about them.
_OF_HIS_LOSSES = r"[^.!?;:]{0,30}?(?:\bloss(?:es)?\b|\blost\b|\bof (?:them|those)\b)"
_HOW_OFTEN_RX = {
    "every": re.compile(r"\b(?:every|each|all)\b" + _OF_HIS_LOSSES, re.I),
    "most": re.compile(r"\b(?:most|majority|more than half|many|mostly|usually)\b"
                       + _OF_HIS_LOSSES, re.I),
    "some": re.compile(r"\b(?:some|several|a few|a couple|a number|more than once|"
                       r"more than one)\b" + _OF_HIS_LOSSES, re.I),
    "one": re.compile(r"\b(?:one|once)\b" + _OF_HIS_LOSSES + r"|\bone of (?:your|his) games\b",
                      re.I),
}
_SPOKEN_COUNT_WORDS = ("two three four five six seven eight nine ten eleven twelve "
                       "thirteen fourteen fifteen sixteen seventeen eighteen nineteen "
                       "twenty thirty forty fifty dozen hundred").split()
# A digit not on a square or in a move (c6, Nf3, exd5): squares always follow
# a letter. A number word only where it counts games or times.
_COUNT_DIGIT_RX = re.compile(r"(?<![A-Za-z\d])\d+|%")
_COUNT_WORD_RX = re.compile(
    r"\b(?:" + "|".join(_SPOKEN_COUNT_WORDS) + r")\b(?=(?:\s+(?:of|out|the|your|his|"
    r"those|these|last|recent|games?|loss(?:es)?|times|them|you|lost|played|read)\b)+)",
    re.I)


# "I've read one of your games", "from the one game I've looked at": a count
# of how much of his chess the coach has seen, "one" included (coordinator,
# 17 Dec). "In one of your games, ..." brings in a game; it counts nothing.
_SEEN = r"(?:read|looked at|seen|gone through|gone over|analy[sz]ed|studied|watched)"
_HOW_MANY = r"(?:one|a single|just one|only one|\d+|" + "|".join(_SPOKEN_COUNT_WORDS) + r")"
_GAMES_SEEN_RX = re.compile(
    rf"\b{_SEEN}\s+(?:only\s+|just\s+)?{_HOW_MANY}\s+(?:of\s+(?:your|his)\s+)?games?\b|"
    rf"\b{_HOW_MANY}\s+games?\s+(?:that\s+)?(?:I(?:'ve| have)?|we(?:'ve| have)?)\s+"
    rf"(?:only\s+|just\s+)?{_SEEN}\b", re.I)


def games_seen_violations(text: str) -> List[Dict[str, str]]:
    m = _GAMES_SEEN_RX.search(str(text or "").replace("\u2019", "'"))
    if not m:
        return []
    return [_violation("counts_his_games",
                       f"says how many of his games you have seen ({m.group(0)}). Say "
                       "\"I've only seen a little of your chess so far\" instead.")]


def number_violations(text: str) -> List[Dict[str, str]]:
    """No count reaches him as a number (Mohit, 25 Sep: no numbers, ever)."""
    m = _COUNT_DIGIT_RX.search(text) or _COUNT_WORD_RX.search(text)
    if not m:
        return []
    return [_violation("says_a_number",
                       f"says a number ({m.group(0)}). Say how often in words, never "
                       "as a number.")]


def loss_violations(text: str, why: Mapping[str, Any]) -> List[Dict[str, str]]:
    """Why he loses is said as how often, in words, and never more often than counted.

    The count picks the step (student_briefing.how_often). The answer must say
    that step, may not say a higher one, and may not say the number itself."""
    n, lost = why["cause"]["in_games"], why["lost"]
    step, words = how_often(n, lost), how_often_words(n, lost)
    out: List[Dict[str, str]] = []
    spoken = [s for s in HOW_OFTEN_STEPS if _HOW_OFTEN_RX[s].search(text)]
    if step not in spoken:
        out.append(_violation("leaves_out_how_often",
                              f"does not say how often it happened: say \"{words}\"."))
    higher = [s for s in spoken if HOW_OFTEN_STEPS.index(s) > HOW_OFTEN_STEPS.index(step)]
    if higher:
        out.append(_violation("says_more_often_than_counted",
                              f"makes it sound more often than it was. It was \"{words}\"."))
    if 2 * n <= lost and _MOST_LOSSES_RX.search(text) or _THE_OTHERS_RX.search(text):
        out.append(_violation("blames_more_than_was_counted",
                              f"says more than that it happened {words}. Nobody has "
                              "worked out the others."))
    return out


_GOOD_AT = r"\b(?:good|great|strong|solid|really good)\s+at\s+"
_TRAIT_RX = {
    "Answering their threats": re.compile(
        _GOOD_AT + r"(?:answering|handling|dealing with|meeting|spotting|seeing)\b[^.]{0,40}\bthreats?\b|"
        r"\banswer\w*\s+(?:your\s+opponent'?s\s+|their\s+|the\s+)?threats\s+well\b", re.I),
    "Punishing their mistakes": re.compile(
        _GOOD_AT + r"(?:punishing|taking what they give)\b|\bpunish\w*\s+(?:their\s+)?mistakes\s+well\b", re.I),
    "Keeping pieces safe": re.compile(
        _GOOD_AT + r"keeping\s+(?:your\s+)?pieces\s+safe\b|\bkeep\w*\s+(?:your\s+)?pieces\s+safe\s+well\b", re.I),
}


# "I don't know which game it was yet", under a reply that links the game
# (WELCOME's model-on smoke, 17 Dec, /game/G-S11-06?move=18).
_DENIES_GAME_RX = re.compile(
    r"\b(?:don't|do not|can't|cannot|not sure|no idea)\b[^.?!]*\b(?:which|what|show)\b[^.?!]*\bgames?\b",
    re.I)
# "I don't know that yet. I do know that in one of your games ..." as the
# answer to "Show me a game where it happened", with the game linked under it
# (cohort check, 17 Dec, S10). Only for a request to see a game: to "Am I
# getting better?" the same opening is honest.
_OPENS_WITH_NO_RX = re.compile(r"^\s*I\s+(?:don't|do not)\s+know\b|^\s*I\s+can't\s+(?:be sure|say|show)\b",
                               re.I)
SHOWN_GAME_NOTE = (
    "--- shown under your answer ---\n"
    "A link to the game in the example above is shown under your answer, so he can "
    "open it there. If he asks for a game, say something like \"Here is one of those "
    "games.\" Never say you don't know which game it was or that you can't show it. "
    "Do not give the game's id or its date.")


# Our workings, spoken out loud to the student. Two reached real students in
# the 110-answer run of 21 Dec: "your opponent's position after Be4 hasn't been
# checked" and "I can't show you from here what goes wrong after it". The
# impersonal passive is the tell -- a coach who has not worked something out
# says so in the first person, and "I have not checked that" stays allowed.
_INSIDE_WORDS_RX = re.compile(
    r"\b(?:has|have|had|is|are|was|were)(?:n't| not)\s+been\s+"
    r"(?:checked|looked at|worked out|verified|confirmed|proved|proven)\b"
    r"|\bnobody (?:has )?(?:checked|looked|worked)\b"
    r"|\bcan(?:'t|not) show you from here\b"
    r"|\bnothing (?:I|you) (?:was|were) given\b", re.I)


def voice_violations(text: str, *, student: StudentContext, question: str = "",
                     in_a_game: bool = False) -> List[Dict[str, str]]:
    """One objective, in his coach's own words."""
    out: List[Dict[str, str]] = []
    plain = text.replace("\u2019", "'")
    if game_link(student) and (_DENIES_GAME_RX.search(plain) or (
            SHOW_A_GAME_RX.search(question or "") and _OPENS_WITH_NO_RX.search(plain))):
        out.append(_violation(
            "denies_the_game_shown",
            "says you do not know which game, but the game is shown under your answer. "
            "Say something like: here is one of those games."))
    objective = student.current_objective or {}
    stored = [str(r) for r in (
        objective.get("what_to_do"),
        ((student.game_read or {}).get("habit") or {}).get("rule")) if r]
    said = " ".join(_words(text))
    run = 8                    # fewer is ordinary English about chess
    read_out = any(
        " ".join(w[i:i + run]) in said
        for w in map(_words, stored) for i in range(max(0, len(w) - run + 1)))
    if read_out or _QUOTED_RX.search(text) or (
            _RECIPE_RX.search(text) and "rule" not in question.lower()):
        out.append(_violation(
            "reads_out_the_note",
            "reads your note out, or quotes it, or calls it a rule. Say the idea "
            "the way you would say it to him across the board: no quotation marks."))
    plain = text.replace("\u2019", "'")
    if _INSIDE_WORDS_RX.search(plain):
        out.append(_violation(
            "inside_words_not_his_chess",
            "tells him something \"has not been checked\" or that you cannot "
            "show him from here. That is about our workings. Say it as a "
            "person: \"I have not worked that out yet.\""))
    if not in_a_game and _COST_A_PIECE_RX.search(plain):
        out.append(_violation("mistake_called_a_lost_piece",
                              "says it cost him a piece. What is known is that the "
                              "piece could be taken, not that it was."))
    why = (student.game_read or {}).get("losses") or {}
    if ((why.get("cause") or (student.game_read or {}).get("own_game"))
            and _LAST_GAME_NOW_RX.search(plain)):
        out.append(_violation("not_his_last_game",
                              "says it was his newest or last game. It was one of his "
                              "games; say it that way."))
    out += games_seen_violations(plain)
    if why:
        out += number_violations(plain)
    if why.get("cause"):
        out += loss_violations(plain, why)
    elif why and _EACH_ITS_OWN_RX.search(plain):
        out.append(_violation("unproved_reason",
                              "gives a reason for his losses. All that is known is that "
                              "no one thing keeps deciding them."))
    elif _COST_GAMES_RX.search(plain):
        out.append(_violation("mistake_called_a_lost_game",
                              "says the mistake lost him games. It cost him in them; "
                              "nobody has worked out which games it lost."))
    # "You're good at answering threats" is a habit. It is said only when his rate beats
    # players at his level (better_than_peers), never from one good move (18 Dec).
    backed = {str(i.get("title") or "") for i in ((student.game_read or {}).get("better_than_peers") or [])}
    for title, rx in _TRAIT_RX.items():
        if title not in backed and rx.search(plain):
            out.append(_violation("trait_not_backed",
                                  f"calls him good at '{title.lower()}'. His record does not show that "
                                  "against players at his level; praise the one move instead."))
    read = student.game_read or {}
    shown = (why.get("cause") or read.get("own_game") or {}).get("detail") or ""
    for piece, square in re.findall(rf"({_PIECE_WORDS}) on ([a-h][1-8])", shown):
        if any(square in s and (named := _PIECE_WORD_RX.findall(s))
               and piece not in (p.lower() for p in named) for s in _sentences(plain)):
            out.append(_violation("his_own_game_told_wrong",
                                  f"gets his game wrong: it was his {piece} on {square}."))
    own = topic_of(student)
    if own in _TOPIC_WORDS and not (read.get("habit") or read.get("own_game")
                                    or why.get("cause")):
        # "I don't know why, but one thing I've seen is ..." is two statements
        parts = [p for s in _sentences(text.replace("\u2019", "'"))
                 for p in re.split(r"\bbut\b|;", s)]
        for sentence in parts:
            if in_a_game and not re.search(r"\bgames\b|\bsometimes\b|\boften\b",
                                           sentence, re.I):
                continue                               # about this board, not about him
            if (_HE_DOES_RX.search(sentence) and _TOPIC_WORDS[own].search(sentence)
                    and not _NOT_KNOWN_RX.search(sentence)):
                out.append(_violation(
                    "no_evidence_for_it",
                    "says he does this in his games. You have nothing that shows it: "
                    "say what to do, not what he has done."))
                break
    out += second_objective(text, student=student, question=question,
                            in_a_game=in_a_game)
    return out


# ------------------------------------------------------------------ the fallback

def _ended(text: str) -> str:
    text = (text or "").strip()
    return text if not text or text[-1] in ".!?" else text + "."


def _to_him(text: str) -> str:
    for his, yours in (("he was", "you were"), ("he", "you"), ("his", "your")):
        text = re.sub(rf"\b{his}\b", yours, text)
    return text


def what_goes_wrong(facts: MomentFacts) -> Optional[str]:
    """Why the move costs him, proved on the board. None when nothing is.

    "Why is this bad?" asked for a reason. The first version answered with
    the first reply in the line, which is not a reason and can be false
    teaching: after Bxd4, "Then exd4 takes your bishop" calls an even trade
    a loss, and "Then they play Kg1." says nothing at all.

    The provers are the ones Watch already uses, services/watch_session/
    lines.cost_reasons, fed by walk() -- both of which read the board and
    need no engine.

    The MATERIAL claim is this file's own, and deliberately. cost_reasons
    counts over the few plies walk() shows, so a loss the same line wins
    back a few moves later still read as "you lose a pawn and get nothing".
    Measured on 27 reasons from real games: 5 said that about a pawn the
    line gave straight back. A student reads "and get nothing" as final. So
    the claim here is made from the end of the whole stored line, it is not
    made at all while a recapture is waiting, and its words come from the
    numbers with equal pieces cancelled -- not from a list of everything
    that was taken on the way.
    """
    for reason in _cost_reasons(facts):
        return reason
    return None


_COUNT_WORDS = {2: "two", 3: "three", 4: "four", 5: "five"}
# A square on its own ("on d4") or inside a move ("Bf4" -- the f4 there has no
# word boundary in front of it, so a bare square pattern misses every SAN).
_NAMES_A_SQUARE = re.compile(
    r"\b[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?\b|\bO-O(?:-O)?\b")


# Only moves that cannot be read as a bare square: a piece move, a capture or
# castling. "the pawn on e5" and "comes to d8" name squares, not moves, and a
# pattern that took them for pawn pushes threw away good sentences.
_SAN_IN_TEXT = re.compile(
    r"\b(?:[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8])"
    r"(?:=[QRBN])?[+#]?\b|\bO-O(?:-O)?\b")
# "You play 1.e4 and, after 1...e5, ..." is the opening book, not this move.
_NUMBERED_MOVE = re.compile(r"\b\d+\s*\.")

# A card sentence that claims material, and the pieces it names. Counted the
# same way our own sentences are: a claim the board does not back goes, even
# in a card. Stored cards on prod are old until they are re-rendered, and the
# old text called a rook TRADE "a free piece" (G-S10-28 m24, 20 Dec).
_PIECE_WORD = r"(?:pawn|knight|bishop|rook|queen)"
# "a free piece" names no piece, and the control run on 20 Dec showed it
# went through unchecked: a card calling a rook TRADE "a free piece" was
# never tested against the board. With no piece named, the capture the
# sentence points at carries the claim.
_CARD_FREE = re.compile(rf"\bfree\s+(?:{_PIECE_WORD}|piece)\b"
                        rf"|\bnothing guarding it\b|\bhanging\b", re.I)
_CARD_WINS = re.compile(rf"\bwins?\s+(?:a|an|the|two|three)?\s*{_PIECE_WORD}s?\b"
                        rf"|\bwinning\s+(?:a|an)\s+{_PIECE_WORD}\b", re.I)
_CARD_LOSES = re.compile(
    rf"\blos(?:e|es|ing)\s+(?:a|an|the|your|two|three)?\s*{_PIECE_WORD}s?\b"
    rf"|\bdrops?\s+(?:a|an|the|your)\s+{_PIECE_WORD}\b", re.I)
# A sentence that only says the move was fine is not a reason it was worse.
_CARD_PRAISE = re.compile(
    r"\b(?:is|was)\s+(?:the\s+)?(?:calm|strong|best|right|good|solid|natural|"
    r"correct)\b|\bkeeps you winning\b|\bgood (?:move|choice)\b", re.I)
_PIECES_NAMED = re.compile(
    rf"\b(a|an|the|your|two|three)\s+({_PIECE_WORD}s?)\b", re.I)
_HOW_MANY = {"a": 1, "an": 1, "the": 1, "your": 1, "two": 2, "three": 3}


# The piece DOING the taking is not the piece taken. Both callers below read
# the pieces a sentence names as the material the claim is about -- the victim
# -- so a sentence that also names the taker was being read as a claim about
# the wrong piece. "You missed a free piece: with Bxe4, their knight on e4 has
# nothing guarding it, and your bishop takes it" (G-S03-15 m6, 21 Dec) is true
# in every word; it was thrown away because "your bishop" made the filter look
# for a captured bishop, and Bxe4's victim is a knight.
#
# The verb is what tells them apart. A victim is named and then something is
# said ABOUT it -- "your rook on d1 has nothing guarding it", "it wins a rook";
# a taker is named and then TAKES. So only a piece followed by a taking verb is
# dropped, and nothing else about how a sentence is read changes.
#
# The determiners here are deliberately wider than _PIECES_NAMED's, which reads
# only "a/an/the/your/two/three" and so never counts "their knight" at all. The
# extra ones change nothing about what _pieces_named drops -- it can only drop
# a span _PIECES_NAMED itself produced -- but they make _takers_named true to
# its name for any other reader.
# "taking" needs an object of its own, and the other verbs do not. A bare
# gerund right after a piece is usually a participle describing it, not a
# capture -- "the knight taking aim at your queen" would otherwise drop the
# knight and read the sentence as a claim about the queen alone (coordinator,
# 21 Dec). Requiring "it", "them", "back", a square or another piece after it
# keeps "your rook taking on d5" and "taking the bishop" while letting
# "taking aim", "taking over" and "taking control" alone.
_TAKES = (r"(?:takes?|took|captur(?:e|es|ed)|recaptur(?:e|es|ed)"
          rf"|(?:taking|capturing|recapturing)\s+(?:it|them|back|on\s+[a-h][1-8]"
          rf"|(?:a|an|the|your|their|his|her)\s+{_PIECE_WORD}s?))")
_TAKER_RX = re.compile(
    rf"\b(?:a|an|the|your|their|his|her|its|two|three)\s+({_PIECE_WORD}s?)\b"
    r"(?:\s+on\s+[a-h][1-8])?"
    r"(?:\s+(?:simply|just|then|also|still|can|could|will|would|may|might))*"
    rf"\s+{_TAKES}\b", re.I)


def _takers_named(said: str) -> List[str]:
    """The pieces a sentence says do the taking, as "your bishop takes it"."""
    return [m.group(1).lower().rstrip("s") for m in _TAKER_RX.finditer(said)]


def _pieces_named(said: str) -> List[str]:
    """Every piece a sentence names as the one something happens TO.

    "two pawns" -> [pawn, pawn]. A piece the sentence says does the taking is
    not one of these -- see _TAKER_RX above.
    """
    takers = {(m.start(1), m.end(1)) for m in _TAKER_RX.finditer(said)}
    out: List[str] = []
    for found in _PIECES_NAMED.finditer(said):
        if (found.start(2), found.end(2)) in takers:
            continue
        count, piece = found.group(1), found.group(2)
        out += [piece.lower().rstrip("s")] * _HOW_MANY[count.lower()]
    return out


def _captures_in(board: chess.Board, moves: Sequence[chess.Move],
                 mover: chess.Color) -> List[Dict[str, Any]]:
    """Every capture in the line, and whether it was PAID FOR next ply.

    A card names one capture -- "their rook takes it", "Nxe5 wins it" -- and
    that capture is what its claim is about. Cancelling the whole line hides
    it: G-S02-17 m18 loses a rook on d1 at ply 2 and later captures net it
    out, so "a free piece" read as false (coordinator, 20 Dec).
    """
    from services.watch_session.lines import NAME

    out: List[Dict[str, Any]] = []
    replay = board.copy(stack=False)
    for i, move in enumerate(moves):
        if not replay.is_capture(move):
            replay.push(move)
            continue
        square = move.to_square
        if replay.is_en_passant(move):
            square += -8 if replay.turn == chess.WHITE else 8
        victim = replay.piece_at(square)
        san = replay.san(move)
        taker = "mover" if replay.turn == mover else "other"
        replay.push(move)
        # Paid for if the line takes back on that square.
        answered = bool(i + 1 < len(moves)
                        and moves[i + 1].to_square == move.to_square
                        and replay.is_capture(moves[i + 1]))
        # This capture IS the taking back, so it is one half of a trade. A
        # trade is not by itself a free piece -- but it is not by itself
        # harmless either: he can take back and still come out down. So a
        # trade DECIDES NOTHING here; the net count below rules on it.
        # (Calling it answered rejected "Nxc2+ leaves your knight with
        # nothing guarding it" on a line where he really loses the knight --
        # 21 Dec, hand-reading the filter's own reject list.)
        traded = bool(i and moves[i - 1].to_square == move.to_square)
        if victim is not None:
            out.append({"ply": i + 1, "by": taker, "san": san,
                        "square": chess.square_name(move.to_square),
                        "victim": NAME.get(victim.piece_type) or "",
                        "answered": answered, "traded": traded})
    return out


def _card_shows_loss(said: str, material: Optional[Mapping[str, Any]]) -> bool:
    """The sentence names a capture of HIS that the line never pays back.

    A sentence can say what goes wrong without any of the usual words: "Nc5
    moves the knight that was guarding your pawn on e5, and Nxe5 wins it"
    (G-S10-28 m12). The board says it plainly, so the board may vouch for it.
    """
    if not material or not re.search(r"\byour\b", said, re.I):
        return False
    named = _pieces_named(said)
    squares = set(re.findall(r"\b([a-h][1-8])\b", said))
    sans = {m.rstrip("+#") for m in _SAN_IN_TEXT.findall(said)}
    return any(c["by"] == "other" and not c["answered"]
               and not c.get("traded")
               and (c["square"] in squares or c["san"].rstrip("+#") in sans)
               and (not named or c["victim"] in named)
               for c in (material.get("captures") or ()))


def card_is_about(card_move: Optional[str], san: Optional[str],
                  card_number: Optional[int] = None,
                  card_is_his: Optional[bool] = None,
                  subject: Optional[Subject] = None) -> bool:
    """Is the card we were handed about the move we are answering about?

    Name, number and side. A SAN alone is not an identity: Rd1 can be played
    at move 12 and again at move 20, and matching on the name alone takes the
    wrong card (coordinator, 21 Dec). With nothing to go on the old behaviour
    stands -- the caller had no card, or no move to compare.
    """
    if not card_move or not san:
        return True
    if str(card_move).rstrip("+#") != str(san).rstrip("+#"):
        return False
    if subject is None:
        return True
    if card_number is not None and subject.move_number:
        if int(card_number) != int(subject.move_number):
            return False
    if card_is_his is not None:
        return bool(card_is_his) == bool(subject.by_student)
    return True


# Who OWNS the piece the sentence says goes: the possessive attached to the
# piece that is unguarded or taken. Reading "your" anywhere as his loss took
# the wrong side on every sentence that says both, and most of them do:
# "Qa5 allows a free piece: your queen on a5 has nothing guarding it, and
# their knight takes it" and "with Bxe4, their knight on e4 has nothing
# guarding it, and your bishop takes it" are opposite claims (21 Dec).
_VICTIM_OWNER = re.compile(
    r"\b(your|their)\s+(?:\w+\s+)?"
    rf"(?:{_PIECE_WORD}|piece)\b"
    r"(?=[^.]*?(?:nothing\s+(?:guard|defend)|hanging|unprotected|undefended"
    r"|can be taken|takes? it|wins? it|is lost|drops?))",
    re.I)


def _whose_loss(said: str) -> bool:
    """Is this sentence about HIS material going, or about theirs?"""
    owner = _VICTIM_OWNER.search(said)
    if owner:
        return owner.group(1).lower() == "your"
    if _CARD_LOSES.search(said):
        return True
    return bool(re.search(r"\byour\b", said, re.I))


def _card_claim_holds(said: str, material: Optional[Mapping[str, Any]]) -> bool:
    """Does our own count back what this card sentence claims?

    True when the sentence claims nothing about material, or when it does and
    the count agrees. `material` carries both the raw capture lists and the
    cancelled ones, because a TRADE is not a free piece and cancelling hides
    it.
    """
    if not material:
        return True
    named = _pieces_named(said)
    if not (_CARD_FREE.search(said) or _CARD_WINS.search(said)
            or _CARD_LOSES.search(said)):
        return True

    # The capture the sentence is ABOUT: the one it names, by its move, its
    # square or the piece it takes. A capture the line never pays for is what
    # "free", "wins" and "loses" all mean, and it is judged at that moment,
    # not against everything taken later.
    squares = set(re.findall(r"\b([a-h][1-8])\b", said))
    sans = {m.rstrip("+#") for m in _SAN_IN_TEXT.findall(said)}
    # Whose material the sentence is about. "your rook on d1 has nothing
    # guarding it" and anything that says loses is HIS loss, so only captures
    # BY the opponent can bear it out; "wins a bishop" is his gain. Without
    # this, "Rxf5 loses a rook" was borne out by Rxf5 taking a bishop.
    his_loss = _whose_loss(said)
    side = "other" if his_loss else "mover"
    about = [c for c in (material.get("captures") or ())
             if c["by"] == side
             and (c["square"] in squares or c["san"].rstrip("+#") in sans
                  or (named and c["victim"] in named))
             and (not named or c["victim"] in named)]
    settled = [c for c in about if not c.get("traded")]
    if settled:
        return any(not c["answered"] for c in settled)

    # It names no capture the board settles on its own -- it names none at
    # all, or only halves of trades: fall back to the leftover count.
    if his_loss:
        if not material["down"] and material["net"] >= 0:
            return False
        # The sentence pointed at a trade and nothing else. A trade he comes
        # out level on is not a piece left with nothing guarding it, however
        # the card words it: he has to be DOWN on it.
        if about and material["net"] >= 0:
            return False
        return all(n in material["down"] for n in named)
    pool = material["up"] if material["net"] >= material["best_net"] \
        else material["best_up"]
    if max(material["net"], material["best_net"]) <= 0:
        return False
    return all(n in pool for n in named)


# What a sentence has to say if it is ONLY about the move he played: that
# something went wrong. A sentence that names a better move may explain that
# move instead, which is why the test is not applied to those -- an allow-list
# over everything dropped 58 good explanations like "Bd3 was better -- it
# attacks the knight on e4", measured on the 123 faults.
_CARD_WENT_WRONG = re.compile(
    # Plain "lets": a card says "Nxe4 lets Bc2 attack the knight on e4" as
    # often as "lets them". None of the three sentences this filter is for
    # uses the word at all.
    r"\ballows?\b|\blets?\b|\blos(?:e|es|ing)\b"
    r"|\bdrops?\b|\bhang(?:s|ing)?\b|\bfree\s+(?:pawn|knight|bishop|rook|queen)\b"
    r"|\bno(?:thing)? (?:guard|defend)(?:ing|er)?\b|\bunprotected\b|\bundefended\b"
    r"|\balone\b|\b(?:can |could )?takes? your\b|\battacks? your\b"
    r"|\bcan (?:hit|take|capture|win)\b"
    r"|\btraps? your\b|\bpins? your\b|\bforks?\b|\bmate\b|\bcheckmate\b"
    r"|\bwalks? into\b|\bruns? into\b|\bmiss(?:es|ed)\b|\bweak(?:ens|ened)?\b"
    r"|\bleaves? your\b|\bnot safe\b|\bin danger\b|\bout of (?:play|the game)\b"
    r"|\bcannot be stopped\b|\bgives? (?:them|your opponent)\b", re.I)


# "Nf3 was better - it attacks the pawn on e5": a sentence that puts a move
# forward may explain THAT move. Recognised from its own shape as well as
# from best_move, because the shape is what the card actually writes.
_CARD_PUTS_FORWARD = re.compile(
    r"\b(?:[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?|O-O(?:-O)?)\s+"
    r"(?:was|is)\s+(?:better|stronger|the stronger|the better)\b"
    r"|\binstead\b", re.I)


# "You were still winning after both moves, so this changed little." The
# card already says how little a slip changed; the chat repeats that rather
# than saying it cannot show him anything.
_STILL_STANDING = re.compile(
    r"(?:^|\s)(You were (?:still )?(?:winning|losing|fine|better|worse)[^.!?]*)",
    re.I)


def _opens_upper(said: str) -> str:
    """A capital on the first word, unless that word is a move's name.

    "a5 was better" is a pawn move; "A5 was better" renames it, and the
    no-repeat check then misses it and says "a5 was the move" after it.
    Every SAN but castling carries a digit, so a first word with a digit is
    left exactly as the card wrote it.
    """
    head = said.split(" ", 1)[0] if said else ""
    if not said or any(c.isdigit() for c in head) or head.startswith("O-O"):
        return said
    return said[:1].upper() + said[1:]


def _still_standing(caption: Optional[str]) -> Optional[str]:
    """What the card says about how little the move changed, if it says it."""
    found = _STILL_STANDING.search(str(caption or ""))
    if not found:
        return None
    said = found.group(1).strip().rstrip(".")
    return f"{said[:1].upper()}{said[1:]}, so this changed little."


def card_reason(caption: Optional[str],
                allowed: Optional[Sequence[str]] = None,
                rule_name: Optional[str] = None,
                material: Optional[Mapping[str, Any]] = None,
                best_move: Optional[str] = None) -> Optional[str]:
    """The part of the review card that is a REASON about this move.

    The card beside the chat is the written, checked explanation, and the
    student is reading it: where the board proves no material reason, the
    card is a better answer than "I can't show you". Asked for by the
    coordinator on 20 Dec after reading all 27 proved reasons.

    card_parts.gives_a_reason already knows which sentences only grade the
    move or name the better one. It is not enough on its own: on 3 of the
    20 real mistakes in the sample the only surviving sentence was general
    advice -- "Before any tactical move, count attackers and defenders on
    every key square", "7 of your pieces are still on your side of the
    board" -- which is not why THIS move was bad. A sentence that names no
    square and no move is that kind, so it is dropped too. Read by hand
    against all 20: this keeps 15 and drops 5, with no disagreement.

    Reading the other 36 answers the card gave found one more kind, in 4 of
    them: the opening curriculum's lecture. "You play 1.e4 and, after 1...e5,
    you bring the queen's knight out first with 2.Nc3" is not why this move
    was bad, and twice it recommended a move the engine did not pick -- the
    card said "Bc4 is the calm, strong choice" while the answer went on to
    say Nf3 was better. So a sentence quoting numbered theory goes, a card
    the pipeline itself labelled an opening lecture goes whole, and
    `allowed` -- the moves the engine actually looked at, with their lines --
    drops any sentence that puts forward a move from nowhere else.

    `material`, last, is our own count of the two lines. A card sentence that
    says free, wins or loses has to agree with it, piece for piece, or it
    goes -- the same bar our own sentences meet. Asked for by the coordinator
    on 20 Dec: stored cards on prod stay old until they are re-rendered, and
    old text called a rook trade "a free piece". A sentence that only praises
    the move he played goes too: it is not a reason it was worse.
    """
    from services.card_parts import _BARE, _sentences

    if "R_PROMOTED_opening:" in str(rule_name or ""):
        return None
    bare_allowed = {m.rstrip("+#") for m in (allowed or ())}
    better = str(best_move or "").rstrip("+#") or None
    kept = []
    for said in _sentences(caption):
        if _BARE.match(said.rstrip(".!?")) or not _NAMES_A_SQUARE.search(said):
            continue
        if _NUMBERED_MOVE.search(said):
            continue
        if bare_allowed and any(m.rstrip("+#") not in bare_allowed
                                for m in _SAN_IN_TEXT.findall(said)):
            continue
        if _CARD_PRAISE.search(said):
            continue
        # A sentence only about the move he played has to say what went
        # wrong. "Rxd4 trades rooks" says what the move does; "Ng3 uncovers
        # the bishop hitting the knight on g6" is a good point about it; "f4
        # here is the Vienna Gambit, which needs homework" is the
        # curriculum. None of the three is why the move was worse
        # (coordinator, 20 Dec). One that names a better move is left alone.
        names_better = bool(_CARD_PUTS_FORWARD.search(said)) or bool(
            better and re.search(rf"(?<![\w]){re.escape(better)}(?![\w])", said))
        if (not names_better and not _CARD_WENT_WRONG.search(said)
                and not _card_shows_loss(said, material)):
            continue
        if not _card_claim_holds(said, material):
            continue
        kept.append(said)
    return " ".join(kept) if kept else None


def card_says_what_it_did(caption: Optional[str],
                          allowed: Optional[Sequence[str]] = None,
                          rule_name: Optional[str] = None,
                          material: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    """The card's own sentence about a move the engine LIKED.

    `card_reason` is built for a mistake: it demands that a sentence say what
    went wrong, which is the right bar there and the wrong one here. A good
    move has nothing that went wrong, so that gate dropped every sentence and
    the chat fell back to "Nxd5 was a good move." and stopped -- the whole
    answer, three times in the 110 answers measured on 21 Dec, each time with
    a card beside it that said what the move actually did ("Nxd5 takes the
    pawn back to level the material -- an even trade").

    Every other gate card_reason applies is kept, because each is about
    whether a sentence is TRUE or is about THIS move: it must name a square or
    a move, it may not number its moves, it may not put forward a move the
    engine never looked at, and any material claim in it must agree with our
    own count. Pure praise goes too -- "Nice move", "Good job" -- since it
    tells him nothing he did not already read on the card.
    """
    from services.card_parts import _BARE, _sentences

    if "R_PROMOTED_opening:" in str(rule_name or ""):
        return None
    bare_allowed = {m.rstrip("+#") for m in (allowed or ())}
    kept = []
    for said in _sentences(caption):
        if _BARE.match(said.rstrip(".!?")) or not _NAMES_A_SQUARE.search(said):
            continue
        if _NUMBERED_MOVE.search(said):
            continue
        if bare_allowed and any(m.rstrip("+#") not in bare_allowed
                                for m in _SAN_IN_TEXT.findall(said)):
            continue
        if _CARD_PRAISE.search(said):
            continue
        if not _card_claim_holds(said, material):
            continue
        kept.append(said)
    return " ".join(kept) if kept else None


def _left_over(mine: Sequence[str], theirs: Sequence[str]) -> Tuple[List[str], List[str]]:
    """What is left once equal pieces cancel on both sides.

    "You lose pawn, queen, pawn and get pawn, queen" is a queen trade and a
    pawn. True, and no coach would say it.
    """
    mine, theirs = list(mine), list(theirs)
    for name in list(mine):
        if name in theirs:
            mine.remove(name)
            theirs.remove(name)
    return mine, theirs


def _in_words(names: Sequence[str]) -> str:
    """['rook', 'knight'] -> "a rook and a knight"; ['pawn', 'pawn'] -> "two pawns"."""
    if not names:
        return ""
    counted: "OrderedDict[str, int]" = OrderedDict()
    for name in names:
        counted[name] = counted.get(name, 0) + 1
    bits = [(f"{_COUNT_WORDS.get(n, n)} {name}s" if n > 1
             else f"{'an' if name[0] in 'aeiou' else 'a'} {name}")
            for name, n in counted.items()]
    return bits[0] if len(bits) == 1 else ", ".join(bits[:-1]) + " and " + bits[-1]


def _settled_walk(board: chess.Board, moves: Sequence[chess.Move],
                  mover: chess.Color) -> Optional[Tuple[Dict[str, Any], int]]:
    """walk() the line as far as the material SETTLES, the way Watch does.

    A bare walk() stops after a few quiet plies, so a pawn the same line wins
    back five plies later still counted as lost: measured on 27 reasons from
    real games, 5 said "you lose a pawn and get nothing" about a pawn that
    came straight back (G-S10-28 move 22 Re7, the pawn returns with Rxc5).

    The rule for this is already written -- lines.settles_at, which Watch's
    own branch() calls for exactly this reason (18 Dec, "the loss comes after
    the shown line ends", 7 of 32). Game Review owns it and asked us to call
    it rather than keep a second copy, so this is their two lines, not ours.

    Returns the walk and the ply the line settles at -- which can be LATER
    than the walk shows, because walk() also stops at its own cut (a prover
    names a tactic at ply i, and it breaks at i+3). The material is counted
    to the settle ply by lines.py's own walk, with whole=True.
    """
    from services.watch_session.lines import settles_at, walk

    if len(moves) < 2:
        return None
    walked = walk(board, moves, mover)
    shown = int(walked.get("shown_plies") or 0)
    settle = settles_at(board, moves, shown)
    if settle is not None:
        walked = walk(board, moves[:settle], mover, max_plain=settle)
        shown = max(int(walked.get("shown_plies") or 0), settle)
    return walked, shown


def _ends_down(board: chess.Board, moves: Sequence[chess.Move],
               mover: chess.Color) -> Optional[Dict[str, Any]]:
    """What the line really costs him once it settles, or None if nothing.

    None while a recapture is waiting on the last square taken: the stored
    line is cut at 14 half-moves before settles_at sees it, so it can still
    end mid-trade (...Nxc3 with bxc3 to come), and there this refuses to
    make a claim rather than make a wrong one.
    """
    settled = _settled_walk(board, moves, mover)
    if settled is None:
        return None
    walked, shown = settled
    shown = min(shown, len(moves))
    end = board.copy(stack=False)
    for mv in moves[:shown]:
        end.push(mv)
    if shown:
        # Whoever took last: if the other side can take back on that square,
        # the trade is unfinished and nothing about it is settled. Both ways
        # round -- checking only his own recapture let "a5 would have won a
        # pawn" stand on a capture the line never answered (G-S10-28 m22).
        last = moves[shown - 1]
        replay = board.copy(stack=False)
        for mv in moves[:shown - 1]:
            replay.push(mv)
        if replay.is_capture(last) and any(
                m.to_square == last.to_square for m in end.legal_moves
                if end.is_capture(m)):
            return None
    # Counted to the settle ply, by lines.py's own walk. whole=True lifts
    # both of its cuts (R152, lines.py:128), so our own capture count is
    # gone: one copy of the rule, theirs.
    from services.watch_session.lines import walk
    counted = walk(board, moves[:shown], mover, whole=True)
    mine, theirs = _left_over(counted["mover_lost"], counted["other_lost"])
    from services.watch_session.lines import VALUE
    net = sum(VALUE.get(n, 0) for n in theirs) - sum(VALUE.get(n, 0) for n in mine)
    return {"down": mine, "up": theirs, "net": net,
            "mated": bool(walked["ends_in_mate"]) and end.turn == mover}


def _mate_in_one(facts: MomentFacts) -> Optional[str]:
    """The mate he had in one, if the engine named it. Proved on the board.

    The stored cost cannot say it: a mate scores at the cap, so G-S03-28 m24
    came back 49cp and the answer opened "Rad1 was playable" when Rd8# was
    mate in one (Game Review, 20 Dec).
    """
    board = chess.Board(facts.fen_before)
    for option in facts.options:
        if option.is_played:
            continue
        try:
            move = board.parse_san(str(option.san))
        except Exception:                                  # noqa: BLE001
            continue
        after = board.copy(stack=False)
        after.push(move)
        if after.is_checkmate():
            return board.san(move)
    return None


# A mate score, as the analysis stores it (99999 for mate, counting down).
_MATE_SCORE = 90000


def _missed_mate(facts: MomentFacts) -> Optional[str]:
    """What to say about a mate he had, or None. Longest claim first.

    Mate in one is proved here on the board. A longer one is the engine's
    own verdict -- it scores the move at the cap -- and is said as such,
    without naming moves we cannot prove: G-S01-26 m18 Rxd8+ scores 99998
    (mate in two) and the answer talked about material instead.
    """
    # Did the move he played KEEP the mate? mate_info is White-relative and
    # signed, so a mate for him is positive as White and negative as Black.
    # Across the local games 211 of 309 moves that gave up the stored best
    # move still mated by force, and calling those a mistake is wrong
    # (coordinator, 20 Dec).
    mate = facts.stored.get("mate_info") or {}
    after = mate.get("after")
    sign = 1 if facts.mover_is_white else -1
    still = isinstance(after, (int, float)) and after * sign > 0

    one = _mate_in_one(facts)
    if one:
        return (f"This still wins. {one} was checkmate at once."
                if still else f"You had checkmate: {one}.")
    if still:
        # Longer mates: he kept one, so there is nothing to say about mate.
        return None
    for option in facts.options:
        if option.is_played or option.eval_cp is None:
            continue
        if int(option.eval_cp) >= _MATE_SCORE:
            return (f"You had a forced mate here, starting with "
                    f"{option.san}.")
    return None


def _kept_the_mate(facts: MomentFacts) -> bool:
    """He gave up the stored best move but still mates by force."""
    mate = facts.stored.get("mate_info") or {}
    after = mate.get("after")
    sign = 1 if facts.mover_is_white else -1
    return isinstance(after, (int, float)) and after * sign > 0


def _card_material(facts: MomentFacts) -> Optional[Dict[str, Any]]:
    """Our own count of both lines, for checking what a card sentence claims.

    Raw AND cancelled: a rook trade cancels to nothing, so only the raw lists
    can tell a trade from a free piece.
    """
    from services.watch_session.lines import VALUE

    board = chess.Board(facts.fen_before)
    mover = board.turn

    def plies(option: Optional[MoveOption]) -> List[chess.Move]:
        moves: List[chess.Move] = []
        replay = board.copy(stack=False)
        for san in (option.line_san if option else ()) or ():
            try:
                move = replay.parse_san(str(san))
            except Exception:                              # noqa: BLE001
                break
            moves.append(move)
            replay.push(move)
        return moves

    best = next((o for o in facts.options
                 if o.is_engine_best and not o.is_played), None)
    from services.watch_session.lines import walk as _walk
    played_w = _walk(board, plies(facts.played), mover, whole=True)
    best_w = _walk(board, plies(best), mover, whole=True)
    raw_lost, raw_took = played_w["mover_lost"], played_w["other_lost"]
    best_lost, best_took = best_w["mover_lost"], best_w["other_lost"]
    down, up = _left_over(raw_lost, raw_took)
    bdown, bup = _left_over(best_lost, best_took)

    def worth(names: Sequence[str]) -> int:
        return sum(VALUE.get(n, 0) for n in names)

    return {"captures": (_captures_in(board, plies(facts.played), mover)
                         + _captures_in(board, plies(best), mover)),
            "raw_lost": raw_lost, "raw_took": raw_took,
            "best_lost": best_lost, "best_took": best_took,
            "down": down, "up": up, "best_down": bdown, "best_up": bup,
            "net": worth(up) - worth(down),
            "best_net": worth(bup) - worth(bdown)}


def _cost_reasons(facts: MomentFacts) -> List[str]:
    """Every reason the board proves, worst first, said to him."""
    from services.watch_session.lines import (
        EARLY_PLIES, cost_reasons, loss_shows_early, walk)

    board = chess.Board(facts.fen_before)
    mover = board.turn

    def branch(option: Optional[MoveOption]) -> Optional[Dict[str, Any]]:
        if option is None or not option.line_san:
            return None
        moves: List[chess.Move] = []
        walked = board.copy(stack=False)
        for san in option.line_san:
            try:
                move = walked.parse_san(str(san))
            except Exception:                              # noqa: BLE001
                break
            moves.append(move)
            walked.push(move)
        if len(moves) < 2:          # his move alone proves nothing
            return None
        # Settled, not bare: cost_reasons counts material off this walk, so a
        # bare one hands it a mid-trade number (see _settled_walk).
        settled = _settled_walk(board, moves, mover)
        walked = settled[0] if settled else walk(board, moves, mover)
        shown = int(walked.get("shown_plies") or len(moves))
        return {**walked, "san": option.san, "moves": moves,
                "line_san": [str(s) for s in option.line_san[:shown]]}

    bad = branch(facts.played)
    if bad is None:
        return []
    better = branch(next((o for o in facts.options
                          if o.is_engine_best and not o.is_played), None))
    played_san = facts.played.san
    out: List[str] = []

    # Checkmate comes before everything. Nothing else about the move matters
    # next to a mate he had in one.
    mate = _missed_mate(facts)
    if mate:
        out.append(mate)

    # What the whole line costs him. A reason that he came off worse cannot
    # stand in a line he ends up ahead in. Said only when the line SHOWS it
    # early -- lines.loss_shows_early, Game Review's own rule: mated, or two
    # pawns down inside the opponent's first three replies and still down
    # after the next move. G-S10-26 m14 "a rook for only a pawn" needs ten
    # more half-moves to see, and the fork beside it is the lesson
    # (coordinator, 20 Dec). Kept in a list so the tactic can go first.
    cost = _ends_down(board, bad["moves"], mover)
    # The loss is SAID from the early window, not from the end of the line.
    # On G-S10-26 m14 the settled total is a rook for a pawn, which takes ten
    # more half-moves to see; the first six show a knight for a pawn, which
    # is what he can check himself (coordinator, 20 Dec).
    early_cost = _ends_down(board, bad["moves"][:EARLY_PLIES], mover)
    losses: List[str] = []
    # Only ever said when he comes off WORSE. "You give up a bishop for a
    # rook" is him winning material, and reads as a loss.
    try:
        early = loss_shows_early(bad, mover)
    except Exception:                                      # noqa: BLE001
        early = False
    # A loss is said only when the early window and the settled end of the
    # line AGREE. The two reviews pull opposite ways on a line that is still
    # resolving: Game Review want the pawn that comes back nine plies in
    # counted (G-S10-26 m39, "a bishop for a pawn", not "a bishop down"), and
    # the coordinator wants nothing said that he cannot see in the first few
    # moves. Both are right, and where they differ the line has not settled
    # where he can see it, so we say nothing and the tactic carries the
    # answer. Measured: this is what drops the "rook for a pawn" on m14 and
    # the "bishop down" on m39, and it keeps every loss that is both early
    # and final.
    shown = None
    if early and early_cost and cost and (
            sorted(early_cost["down"]) == sorted(cost["down"])
            and sorted(early_cost["up"]) == sorted(cost["up"])):
        shown = early_cost
    if cost and cost["mated"]:
        losses.append(f"After {played_san}, you get mated.")
    elif shown and shown["net"] < 0 and shown["down"] and not shown["up"]:
        losses.append(f"After {played_san}, you end up "
                      f"{_in_words(shown['down'])} down.")
    elif shown and shown["net"] < 0 and shown["down"] and shown["up"]:
        losses.append(f"After {played_san}, you give up "
                      f"{_in_words(shown['down'])} for only "
                      f"{_in_words(shown['up'])}.")
    ahead = bool(cost) and not cost["mated"] and cost["net"] > 0

    try:
        proved = cost_reasons(bad, better, mover="you", other="your opponent")
    except Exception as exc:                               # noqa: BLE001
        logger.warning("coach chat: cost_reasons unavailable: %s", type(exc).__name__)
        proved = []
    tactics: List[str] = []
    for reason in proved:
        why = str(reason.get("why") or "").strip()
        # Its own material sentence is counted over the few plies walk()
        # shows, so it called a pawn lost that the same line won back. The
        # one above is made from the end of the line instead.
        if not why or "lose more than you get" in why:
            continue
        # Every sentence about the better move is said from my own count
        # below instead. Its own better-move arms claim a take on a weak gate
        # -- "Rb8 instead leads to Qxa3 by you, which takes a free knight"
        # where the line is Bxb2+ Rxb2 Qxa3, a bishop for a pawn and a knight
        # (G-S04-24 m15, Game Review, 20 Dec). Nothing unchecked ships.
        if better is not None and why.lstrip().startswith(better["san"]):
            continue
        if "instead leaves you with more" in why:
            continue                      # said from the numbers below
        if ahead:
            continue                      # he ends the line ahead; nothing here stands
        # These all open "it lets ..." or "it allows ...", which after
        # "After Qxd6," reads "After Qxd6, lets your opponent play Qxb2+".
        # Give the clause its own subject instead.
        if why.startswith("in its line "):
            why = why[len("in its line "):]
        elif why.startswith("it allows mate: "):
            rest = why[len("it allows mate: "):]
            why = ("your opponent has mate with "
                   + rest.replace(" by your opponent", ""))
        elif why.startswith("it lets your opponent "):
            why = "your opponent can " + why[len("it lets your opponent "):]
        elif why.startswith("it "):
            why = why[len("it "):]
        # Never recase it: these sentences can open on a move's name, and
        # lowercasing turned "Rxd8+ instead leaves you with more" into
        # "rxd8+", a move that does not exist.
        tactics.append(f"After {played_san}, {why}.")

    # Tactic first -- it is the lesson -- then at most one loss. More than one
    # of each reads as a list, and the second is never the reason he lost.
    out += tactics[:1] + losses[:1]

    # "After Rf4, you get mated" next to "your opponent has mate with Qxg7#"
    # is the same fact twice. The one that names the move stays.
    if any("has mate with" in line for line in out):
        out = [line for line in out if not line.endswith("you get mated.")]

    # What the better move would have left him, said as the DIFFERENCE from
    # what he really got. The total was wrong where the move he played won
    # the same piece: "Bxf5 would have won a bishop" on G-S11-27 m24, where
    # Rxf5 took that bishop too and the whole difference was a pawn (Game
    # Review, 20 Dec). A pawn is not worth a sentence; a piece is.
    if better is not None and not mate:
        gain = _ends_down(board, better["moves"], mover)
        if gain and cost:
            extra, given = _left_over(gain["up"] + cost["down"],
                                      cost["up"] + gain["down"])
        elif gain:
            extra, given = gain["up"], gain["down"]
        else:
            extra, given = [], []
        from services.watch_session.lines import VALUE
        if extra and not given and sum(VALUE.get(n, 0) for n in extra) >= 3:
            out.append(f"{better['san']} would have left you "
                       f"{_in_words(extra)} better off.")
    return out


def _why_he_loses(why: Mapping[str, Any], how: str) -> str:
    cause = why["cause"]
    how = how or _SPOKEN.get(cause["topic"], ("", ""))[1]
    words = how_often_words(cause["in_games"], why["lost"])
    turned = "this" if how_often(cause["in_games"], why["lost"]) == "one" else "the same thing"
    return " ".join(p for p in (
        "I looked at where the games you lost turned. "
        f"{words[:1].upper()}{words[1:]}, the game turned on {turned}: "
        + _to_him(cause["what"]), _to_him(cause["detail"]), how) if p)


def game_link(student: StudentContext) -> Optional[str]:
    """The review of the game this answer brings in, at its move; else None.

    "Can you show me one game where that happened?" got "I can't show you
    which game" (report_2026-12-14, item 10): the chat had the game's words
    but not the game."""
    read = student.game_read or {}
    shown = read.get("own_game") or (read.get("losses") or {}).get("cause") or {}
    game_id = shown.get("game_id")
    if not game_id:
        return None
    move = shown.get("move")
    return f"/game/{game_id}" + (f"?move={move}" if move else "")


def _objective_tail(student: StudentContext, facts: MomentFacts,
                    question: str = "") -> Optional[str]:
    """What he is working on, when this move IS that work -- or he asked.

    The scope asks for it ("If the mistake matches what they are working
    on, it says so"). It asks for it there and where he asks for it, and
    nowhere else: a tail on every answer is what turned "Why is this move
    bad?" into a sentence about having read a little of his chess, which
    answers nothing and leads nowhere.
    """
    # The question is read first, and `facts` guarded: touches_objective reads
    # facts.played, so with no engine line (which happens) and an objective set,
    # asking the board first threw AttributeError instead of answering.
    asked = bool(HIS_WORK_RX.search(question or ""))
    if not asked and (facts is None or not touches_objective(facts, student)):
        return None
    objective = student.current_objective or {}
    about, _how = _SPOKEN.get(_topic(objective.get("topic_key")), ("", ""))
    if not about and objective.get("title"):
        title = str(objective["title"])
        about = title[:1].lower() + title[1:]
    if not about:
        return None
    # "This is the {about} we are working on" was the sentence until 21 Dec,
    # and every objective name is a doing-phrase, so all four read broken:
    # "This is the spotting what you can win we are working on." It reached
    # students 5 times in the 110-answer run. The colon form takes any phrase,
    # and is already the wording curriculum_map.py ships.
    return f"This is part of what we are working on: {about.rstrip('.')}."


def _without_the_move(said: Optional[str], san: str) -> Optional[str]:
    """The card's sentence with its opening naming of the move taken off.

    Cards open three ways -- "Nxd5 - takes the pawn", "You played Nxd5; ...",
    or straight into the sentence -- and the answer has already said the move's
    name in its first words. "It" carries the rest where the name was doing the
    work; where the name is gone entirely the sentence stands as written.
    """
    text = str(said or "").strip()
    if not text:
        return None
    text = re.sub(rf"^You played {re.escape(san)}[;,]\s*", "", text)
    stripped = re.sub(rf"^{re.escape(san)}\s*(?:[-\u2013\u2014:,]\s*)?", "", text)
    if stripped != text:
        # "takes the pawn" on its own is a fragment; "It takes the pawn" is not.
        text = f"It {stripped[:1].lower()}{stripped[1:]}" if stripped else ""
    return _opens_upper(text.strip()) or None


def _only_what_passes(text: str, *, question: str, briefing: str,
                      facts: Optional[MomentFacts], read: Optional[BoardRead],
                      pos: Optional[ChatPosition], reveal: bool,
                      who: StudentContext) -> str:
    """Whatever is left of `text` once the checker has had it, sentence by sentence.

    Checked whole first: several checks read the whole answer (a trade named in
    one sentence is told in the next), so splitting a clean answer would hold
    sentences that are fine together.
    """
    def bad(part: str) -> List[Dict[str, str]]:
        return (violations_in(part, question=question, briefing=briefing,
                              facts=facts, read=read, pos=pos, reveal=reveal)
                + voice_violations(part, student=who, question=question,
                                   in_a_game=pos is not None))

    whole = bad(text)
    if not whole:
        return text
    logger.warning("coach chat: the fallback itself was held for %s",
                   [v["check"] for v in whole])
    kept = [s for s in _sentences(text) if not bad(s)]
    return " ".join(kept) if kept else "I don't know that yet."


def plain_answer(*, student: StudentContext, subject: Subject,
                 facts: Optional[MomentFacts], read: Optional[BoardRead],
                 question: str = "", graded: Optional[str] = None,
                 card: Optional[str] = None,
                 card_did: Optional[str] = None) -> str:
    """What can be said with no model at all. True, and still worth reading."""
    parts: List[str] = []
    if facts is not None:
        san = facts.played.san
        verdict = graded or move_verdict(facts)
        considering = subject.kind == "considering"
        best = next((o.san for o in facts.options
                     if o.is_engine_best and not o.is_played), "")
        if verdict == "near_best":
            parts.append(f"{san} {'is' if considering else 'was'} a good move.")
            # And then what it DID, in the card's own checked words. On its
            # own the line above was the entire answer -- "Nxd5 was a good
            # move." and nothing else, three times in the 110 answers read on
            # 21 Dec, each with a card beside it that said what the move did.
            # The move is named once: a card that opens with its own name
            # ("Nxd5 - takes the pawn") has that name taken off, since the
            # lead has just said it.
            did = None if considering else _without_the_move(card_did, san)
            if did:
                parts.append(did)
        elif verdict != "unknown" and considering:
            parts.append(f"I'd look again before playing {san}. There is something "
                         "stronger here.")
        elif verdict in ("a_bit_worse", "much_worse"):
            little = verdict == "a_bit_worse"
            # The reason comes BEFORE the better move. "Nxd5 was a mistake.
            # b5 was the move. Then Nxf7 takes your pawn." reads as if Nxf7
            # answers b5 -- a line he never played and nobody checked.
            # The board first; the card's own words where the board proves
            # nothing. Measured on 78 answers that said nothing: the card
            # carries a reason for 51 of them, and for 15 of the 20 real
            # mistakes (20 Dec, read by hand).
            why = None if considering else (what_goes_wrong(facts) or card)
            # Said once. With a reason following, "but there was better"
            # repeats what the reason is about to say, and the card's own
            # "You played d3; Nd3 was stronger" repeated the move's name a
            # third time (coordinator, 20 Dec).
            # The move is named once. The card can open with "You played
            # d3; Nd3 was stronger" or with the move itself -- "Rb4 allows a
            # free piece" -- and either way the lead said it already.
            if why:
                # Our own proved reason opens "After Nxc3, ..." and the lead
                # has just said Nxc3. Said once (coordinator, 20 Dec).
                why = re.sub(rf"^After {re.escape(san)}, ", "Then ", why)
                short = re.sub(rf"^You played {re.escape(san)}[;,]\s*", "", why)
                if short != why:
                    why = _opens_upper(short)
            names_it = bool(why) and bool(
                re.match(rf"{re.escape(san)}(?![\w])", why))
            subject = "That" if names_it else san
            lead = ((f"{subject} was playable." if why
                     else f"{san} was playable, but there was better.")
                    if little else f"{subject} was a mistake.")
            instead = (f"{best} was {'a little better' if little else 'the move'}."
                       if best else "")
            # A reason that already works through the better move has named
            # it: "Rxd8+ instead leaves you with more. ... Rxd8+ was the
            # move." said it twice in 6 of the 27 reasons we could prove.
            # No \b after the move: a SAN can end in "+" or "#", which is not
            # a word character, so "Rxd8+\b" never matches.
            if why and best and re.search(rf"(?<![\w]){re.escape(best)}(?![\w])", why):
                instead = ""
            if why:
                parts += [lead, why] + ([instead] if instead else [])
            else:
                parts.append(
                    (f"{san} was playable, but "
                     + (f"{best} was a little better." if best
                        else "there was something a little better."))
                    if little else
                    f"{san} was a mistake." + (f" {best} was the move." if best else ""))
                if not considering:
                    # "I can't show you from here what goes wrong after it"
                    # came 53 times of 122, and on a small slip it reads as
                    # the coach failing rather than as honesty. The card
                    # usually says how little it changed; where it does not,
                    # a small difference is said as one. The honest sentence
                    # stays for a real mistake (coordinator, 20 Dec).
                    stood = _still_standing(card)
                    if stood:
                        parts.append(stood)
                    elif little:
                        parts.append("It is a small difference.")
                    else:
                        # "from here" means "from the rows I was handed", which
                        # is our plumbing, not his chess. Same honesty, said by
                        # a person (21 Dec, from reading the 110-answer run).
                        parts.append("I have not worked out what goes wrong "
                                     "after it yet.")
        if parts:
            # A question about a move is answered about that move. What he is
            # working on comes in only where this move is that work
            # (touches_objective), never as a tail on every answer.
            tail = _objective_tail(student, facts, question)
            return " ".join(parts + ([tail] if tail else []))
    elif read is not None and read.in_check:
        parts.append("You're in check, so start with that.")
    elif read is not None and read.mine_loose:
        piece, square = read.mine_loose[0]
        said = f"Look at your {piece} on {square} first: it can be taken."
        if read.last_theirs and read.last_theirs_hits:
            # "Nothing is guarding it" only where nothing is. is_hanging
            # means the exchange WINS material, which it does with a guard
            # on it too -- a pawn takes a defended knight and comes out
            # ahead. Checked on the board: 15 of 108 board claims said
            # nothing was guarding a square that was guarded (21 Dec).
            said = (f"{read.last_theirs} attacks your {piece} on {square}, "
                    + ("and taking it wins material for them, even after "
                       "you take back." if square in read.mine_guarded
                       else "and nothing is guarding it."))
        parts.append(said)
    elif read is not None and read.theirs_loose:
        # Nothing of his is loose, so the useful true thing is what of THEIRS
        # is. Both come from the rules alone, no engine.
        piece, square = read.theirs_loose[0]
        parts.append(f"Their {piece} on {square} can be taken.")
    elif read is not None and read.last_theirs and not read.over:
        parts.append(f"{read.last_theirs} does not leave anything of yours "
                     "to be taken. Look for your own best square.")
    objective = student.current_objective or {}
    about, how = _SPOKEN.get(_topic(objective.get("topic_key")), ("", ""))
    if not about and objective.get("title"):
        about = str(objective["title"])[:1].lower() + str(objective["title"])[1:]
    why = (student.game_read or {}).get("losses") or {}
    if not parts and why.get("cause"):
        return _why_he_loses(why, how)
    if not parts and why:
        parts.append("I've looked at the games of yours I read that you lost, and no "
                     "one thing keeps deciding them.")
    first_fix = bool((student.game_read or {}).get("why_from_his_objective"))
    if not parts and game_link(student) and SHOW_A_GAME_RX.search(question):
        # The game opens under this answer: never deny it.
        parts.append("Here is one of those games.")
    said_nothing = False
    if not parts and not (about and (HIS_WORK_RX.search(question) or first_fix)):
        said_nothing = True
        parts.append("I can't be sure about that one, so I won't guess."
                     + ("" if subject.kind == "none" else
                        " Ask me about a move and I'll check it."))
    if about:
        parts.append(" ".join(p for p in (
            (f"From your games, the thing I'd fix first is {about.rstrip('.')}."
             if first_fix else f"Right now we're working on {about.rstrip('.')}."), how,
            _to_him(((student.game_read or {}).get("own_game") or {}).get("detail") or "")
        ) if p))
    elif student.game_read and HIS_WORK_RX.search(question):
        # "Here's how we find it" promised a next step that never comes:
        # the route returns a link, and AskYourCoachHere renders no link at
        # all (checked 21 Dec). What the box CAN do is the honest offer.
        parts = ["I've seen some of your chess, and nothing stands out yet as the one "
                 "thing to fix. Ask me about any move and I'll check it with you."]
    elif not student.game_read and (HIS_WORK_RX.search(question)
                                    or not parts or said_nothing):
        # Only where he asked what to work on, or where the answer would
        # otherwise be empty. On the end of a board answer it answers
        # nothing and leads nowhere -- "Re8 attacks your knight on e5...
        # I've only seen a little of your chess so far" was 108 of the 288
        # answers on the sheet (coordinator, 21 Dec).
        parts.append("I've only seen a little of your chess so far, so I haven't picked "
                     "one thing for you yet. Ask me about any move and I'll "
                     "check it with you.")
    return " ".join(parts)


# ---------------------------------------------------------------------- the coach

CHAT_SYSTEM = """You are this student's chess coach. You review his games, you \
set him the one thing he is working on, and now he has asked you something. \
Answer him as the person who knows him.

* Answer the question he asked, first. If what he is working on is the answer, \
or really helps with it, talk about that one thing. Never add a second thing to \
work on, not even in passing, and back it only with evidence listed for it.
* The note on what he is working on is yours. He has read those words before; \
reading them out again sounds like a machine. Put the idea the way you would say \
it to him across the board. Never quote, never use quotation marks, never call it \
a rule, a pattern or a habit. Talk, do not prescribe: no "work on", no "keep \
working on", no "pause and ask yourself".
* What you know about him is listed below. That list is everything. If he asks \
about something that is not on it, say plainly that you do not know yet, and \
say what you do know. His games reach you by themselves, so do not ask him to \
send or share one. Never guess, never round up, never tell him he has \
improved unless the list says so.
* You may say a chess thing only if the checked facts below say it. No other \
move, square, tactic or judgement of the position. If you have not checked it, \
say so; he can ask you about a move and you will check it.
* His game is his. If it is still going on, help him look; do not play it for him.
* Two or three short sentences. Plain words for a club player. No numbers from \
the engine, no ratings, no percentages, no lists. Speak to him as "you"; the \
other side is "your opponent".
* Talk like a person. Do not mention engines, lists, or what was or was not \
checked, except to say "I don't know that yet" when you don't.
* When you have answered, stop. Do not add what you don't know to what you do, and \
never say you have not seen enough of his games.
* Do not open with praise or with "great question".

Reply with what you say to him, and nothing else."""


def _history_block(history: Sequence[Mapping[str, Any]]) -> str:
    lines: List[str] = []
    for turn in list(history or [])[-6:]:
        if not isinstance(turn, Mapping):
            continue
        body = " ".join(str(turn.get("content") or "").split())[:300]
        if body:
            who = "He" if turn.get("role") == "user" else "You"
            lines.append(f"{who}: {body}")
    return "\n".join(lines)


_context_cache: Dict[str, Tuple[float, StudentContext]] = {}
_asked: Dict[str, List[float]] = {}


async def student_context(db: Any, user_id: str) -> StudentContext:
    """The one StudentContext, kept for a few minutes of back-and-forth."""
    now = time.monotonic()
    hit = _context_cache.get(user_id)
    if hit and hit[0] > now:
        return hit[1]
    from services.coaching_conversation_runtime import build_student_context

    async def evidence() -> Dict[str, Any]:
        from services.student_evidence import read_evidence

        try:
            return await asyncio.wait_for(read_evidence(db, user_id), EVIDENCE_TIMEOUT_S)
        except Exception as exc:                           # noqa: BLE001
            logger.warning("coach chat: his games unavailable: %s",
                           type(exc).__name__)
            return {}

    student, proved = await asyncio.gather(build_student_context(db, user_id), evidence())
    if proved:
        student = replace(student, game_read={**(student.game_read or {}), **proved})
    if len(_context_cache) > 500:
        _context_cache.clear()
    _context_cache[user_id] = (now + CONTEXT_TTL_S, student)
    return student


def too_many(user_id: str) -> bool:
    now = time.monotonic()
    recent = [t for t in _asked.get(user_id, ()) if now - t < 3600]
    if len(recent) >= MAX_PER_HOUR:
        _asked[user_id] = recent
        return True
    if len(_asked) > 2000:
        _asked.clear()
    _asked[user_id] = recent + [now]
    return False


# A move he names from his own games (coordinator, 17 Dec, F10 of the loop
# check): all 22 such questions in the cohort check got "I don't know that
# yet", even about the move the coach had just named as the one that decided
# his last game. With no board the chat still does not judge the move: it
# opens it in Game Review, which does, or asks which game it was.
OWN_MOVE_FOUND = "Here is that move in your game. The review goes through it."
OWN_MOVE_WHICH = "Which game was it?"
GAMES_LIST = "/games"
GAMES_LIST_LABEL = "Your games"
_MOVE_NUMBER_RX = re.compile(r"\bmove\s+(\d{1,3})\b", re.I)
# "Do you remember what I told you about d4?" is about what he said, not a
# move to open (a544ffc83 answers it from coach memory).
_ABOUT_WHAT_HE_SAID_RX = re.compile(r"\b(?:told|said|remember)\b", re.I)
# "d4" alone is as often a square as a move: a pawn move counts only when the
# question says it was played ("I played d4", "was d4 on move 6").
_PAWN_ONLY_RX = re.compile(r"^[a-h][1-8]$")
_PLAYED_BEFORE_RX = re.compile(r"\b(?:played|play|playing|was|my move)\s+$", re.I)
_PLAYED_AFTER_RX = re.compile(r"^\s+on\s+move\s+\d", re.I)


def named_own_move(question: str) -> Tuple[List[str], Optional[int]]:
    """The moves a question names (check signs dropped) and the move number
    it gives, or ([], None)."""
    from services.coaching_conversation import _SAN_RX as SAN_RX

    text = str(question or "")
    if _ABOUT_WHAT_HE_SAID_RX.search(text):
        return [], None
    sans: List[str] = []
    for m in SAN_RX.finditer(text):
        token = m.group(0).rstrip("+#")
        if _PAWN_ONLY_RX.match(token) and not (
                _PLAYED_BEFORE_RX.search(text[max(0, m.start() - 12):m.start()])
                or _PLAYED_AFTER_RX.match(text[m.end():m.end() + 16])):
            continue
        sans.append(token)
    number = _MOVE_NUMBER_RX.search(text)
    return sans, (int(number.group(1)) if number and sans else None)


def own_move_reply(found: Sequence[Mapping[str, Any]]) -> Dict[str, Optional[str]]:
    """Exactly one move of his: open it in Game Review. Several or none:
    ask which game, with his games list."""
    if len(found) == 1:
        return {"text": OWN_MOVE_FOUND, "link": f"/game/{found[0]['game_id']}?move={found[0]['move']}",
                "link_label": None}
    return {"text": OWN_MOVE_WHICH, "link": GAMES_LIST, "link_label": GAMES_LIST_LABEL}


async def _own_move_answer(db: Any, user_id: str, question: str) -> Optional[Dict[str, Any]]:
    """The reply to a question naming one of his moves, or None when it
    names none. His games unavailable count as no match."""
    sans, number = named_own_move(question)
    if not sans:
        return None
    from services.student_evidence import his_moves_named, recent_games

    try:
        found = his_moves_named(await recent_games(db, user_id), sans, number)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coach chat: his games unavailable for a named move: %s",
                       type(exc).__name__)
        found = []
    return own_move_reply(found)


async def answer_student(
    db: Any,
    *,
    user_id: str,
    question: str,
    session: Optional[Mapping[str, Any]] = None,
    position: Optional[ChatPosition] = None,
    reviewed: Optional[Mapping[str, Mapping[str, Any]]] = None,
    card: Optional[str] = None,
    card_rule: Optional[str] = None,
    card_grade: Optional[str] = None,
    card_move: Optional[str] = None,
    card_number: Optional[int] = None,
    card_is_his: Optional[bool] = None,
    # The move the WHOLE game turned on, read from every move of it, not from
    # the plies before the one on screen. None where the game was not lost.
    turning: Optional[Mapping[str, Any]] = None,
    turning_known: bool = False,
    game_lost: Optional[bool] = None,
    card_best: Optional[str] = None,
    history: Sequence[Mapping[str, Any]] = (),
    llm: Optional[Callable[..., Awaitable[str]]] = None,
    model: str = CHAT_MODEL,
    student: Optional[StudentContext] = None,
) -> Dict[str, Any]:
    """Answer one question. A model or engine failure is an answer, not an error."""
    started = time.perf_counter()
    question = " ".join(str(question or "").split())[:MAX_QUESTION]
    # A reviewed game comes already built (position_from_game walked its PGN);
    # a live game is read off its session document. One coach either way.
    pos = position if position is not None else position_from_session(session)
    subject = subject_of(question, pos)
    # On the review page the question is about the move he is looking at,
    # even when he does not name it. The page says so above the box ("About
    # 24.Rad1"), and two of the three questions it offers -- "What should I
    # play here?" and "What is the plan here?" -- came back "I can't be sure
    # about that one" because nothing tied them to that move (shot run, 20
    # Dec). A live game keeps the board as its subject: there "here" really
    # is the position in front of him.
    # "Where did I lose this game?" is about the GAME. Reading it off the
    # position on screen made the answer change with the ply -- Nxe5 at move
    # 4, Nxf7 at move 5 (coordinator, 21 Dec). The turning move comes from
    # the same reader the story and the pick use, over every move of the
    # game, so all three name one move.
    whole_game = bool(turning_known and position is not None
                      and _WHOLE_GAME_RX.search(question))
    if whole_game and turning and turning.get("fen_before") and turning.get("move"):
        subject = Subject("played", str(turning["fen_before"]),
                          str(turning["move"]),
                          int(turning.get("move_number") or 0), True)
    elif whole_game:
        # It did not turn on one move, and saying so is the true answer.
        text = ("You did not lose this game, so it did not turn on one move."
                if game_lost is False else
                "I can't point at one move where this game was lost.")
        return {"text": text + " Ask me about any move and I'll check it.",
                "source": "checked_facts", "subject": "board",
                "subject_san": "", "subject_fen": pos.fen if pos else "",
                "attempts": 0, "held": [],
                "timing": {"context_ms": 0, "model_ms": 0, "total_ms": 0},
                "link": None, "link_label": None, "topic": None}
    if not whole_game and position is not None and pos and pos.moves:
        on_screen = pos.moves[-1]
        named_a_move = bool(_moves_in(question))
        if not named_a_move:
            # A question that names no move is about the board in front of
            # him. It must never reach back past it: "Why is this move bad?"
            # with the opponent's e5 on screen was answered about his own e4
            # from the ply before, and "What are they threatening?" about a
            # move of his from earlier still (coordinator, 21 Dec).
            if on_screen.by_student:
                subject = Subject("played", on_screen.fen_before, on_screen.san,
                                  on_screen.move_number, True)
            else:
                # The opponent just moved. There is no engine truth of his to
                # read here, so the answer is about the position and the move
                # he has to find.
                subject = Subject("board", pos.fen)
    if pos is None:
        own = await _own_move_answer(db, user_id, question)
        if own is not None:
            total = int((time.perf_counter() - started) * 1000)
            logger.info("coach chat: own_move link=%s total_ms=%d", own["link"], total)
            return {"text": own["text"], "source": "own_move", "subject": subject.kind,
                    "attempts": 0, "held": [],
                    "timing": {"context_ms": total, "model_ms": 0, "total_ms": total},
                    "link": own["link"], "link_label": own["link_label"], "topic": None}

    async def _facts() -> Optional[MomentFacts]:
        if subject.kind not in ("played", "considering"):
            return None
        # A move out of his own reviewed game: the card's own search, not a
        # fresh shallower one. Both must name one best move.
        row = (reviewed or {}).get(subject.fen)
        if row is not None and subject.kind == "played":
            stored = facts_from_stored(row)
            if stored is not None and stored.played.san.rstrip("+#") == \
                    subject.san.rstrip("+#"):
                return stored
        return await _move_facts(subject)

    async def _student() -> StudentContext:
        if student is not None:
            return student
        try:
            return await student_context(db, user_id)
        except Exception as exc:                           # noqa: BLE001
            logger.warning("coach chat: student context unavailable: %s", exc)
            return StudentContext()

    who, facts = await asyncio.gather(_student(), _facts())
    prepared = time.perf_counter()
    # A review position carries over=True so the coach may name the best
    # move. read_board takes that to mean the game ENDED here and returns an
    # empty read, which is why every question on an opponent's move came back
    # "I can't be sure about that one" (coordinator, 21 Dec). The position in
    # a review is mid-game, so it is read as one.
    read = None
    if pos:
        read = read_board(
            replace(pos, over=False) if position is not None and
            any(pos.board.legal_moves) else pos)
    # A move the board says has nothing to do with his objective is answered
    # without it: a coach who has been handed it hangs it on the end.
    who = for_this_question(
        who, question,
        about_his_work=bool(facts is None or touches_objective(facts, who)
                            or HIS_WORK_RX.search(question)),
        in_a_game=pos is not None and not pos.over)
    briefing = student_briefing(who)

    # The card travels with the move it is about. The chat can land on
    # ANOTHER move of the same game -- "Where did I lose this game?" named
    # Bf4 while holding move 24's card, and offered Rd8#, a mate that does
    # not exist there (shot run, 20 Dec). A card about a different move is
    # not this move's evidence, in its grade or in its words.
    if not card_is_about(card_move, subject.san, card_number, card_is_his,
                         subject):
        card = card_grade = card_best = None
    # A move out of his own reviewed game keeps the grade the review gave it.
    cost = _stored_cost(pos, subject)
    if cost is None and facts is not None and facts.stored:
        # The walked position only reaches the ply on screen, so a move
        # further on -- the move the game turned on -- had no cost and came
        # out "unknown", which is the refusal. Its own review row carries
        # the number: 106 of 130 lost games answered "I can't be sure about
        # that one" for want of it (21 Dec, over the local games).
        raw = facts.stored.get("cp_loss")
        if isinstance(raw, (int, float)):
            cost = int(raw)
    graded = stored_verdict(cost, card_grade,
                            card_best=card_best,
                            played_san=subject.san if subject.kind == "played" else None,
                            card_text=card)
    # A mate he had in one is never "playable", whatever the cost says: a
    # mate scores at the cap, so the cost comes back small. The card's own
    # severity has mate sentinels for this (caption_pipeline.py:1074); here
    # the board settles it, and only where the board settles it.
    if (facts is not None and subject.kind == "played"
            and graded != "much_worse" and _missed_mate(facts)):
        graded = "much_worse"
    # The card beside him on the page, where it carries a reason about this
    # move. It is the written, checked explanation and he is looking at it.
    # The moves the engine actually looked at, so the card cannot put forward
    # one from nowhere ("Bc4 is the calm, strong choice" where Nf3 was best).
    looked_at = [o.san for o in (facts.options if facts else ())]
    looked_at += [s for o in (facts.options if facts else ())
                  for s in (o.line_san or ())]
    said_on_the_card = (
        card_reason(card, looked_at, card_rule,
                    _card_material(facts) if facts else None, card_best)
        if subject.kind == "played" else None)
    # The same card read the other way, for a move the engine liked: what it
    # DID, rather than what went wrong. Only the fallback uses it, so a move
    # the review graded well is not answered with four words and nothing else.
    did_on_the_card = (
        card_says_what_it_did(card, looked_at, card_rule,
                              _card_material(facts) if facts else None)
        if subject.kind == "played" else None)
    if facts is not None:
        chess_part = describe_move(facts, subject, who, graded, said_on_the_card)
    elif read is not None:
        chess_part = describe_board(read)
    else:
        chess_part = ("There is no game on the board. Say nothing about a position, "
                      "a move or a square.")
    talk = _history_block(history)
    prompt = (
        f"--- what you know about this student ---\n"
        f"{briefing or 'Nothing yet. You have not read any of his games.'}\n\n"
        f"--- the chess that has been checked ---\n{chess_part}\n\n"
        + (f"--- the conversation so far ---\n{talk}\n\n" if talk else "")
        + (f"{SHOWN_GAME_NOTE}\n\n" if game_link(who) else "")
        + f"--- he asks ---\n{question}\n")

    from llm_service import usage_context

    if llm is None:
        from llm_service import call_llm

        async def llm(system, user, *, model, max_tokens):  # type: ignore[misc]
            return await call_llm(system, user, model=model, max_tokens=max_tokens,
                                  reasoning_effort=CHAT_EFFORT)

    reveal = subject.kind != "considering"
    # Anything the chat says passes the same checker, whoever wrote it. The card
    # is written and verified elsewhere, and that is not enough: two cards found
    # on 21 Dec disagreed with themselves, and the chat must not repeat a false
    # card in its own voice. Held means one of two bugs -- a wrong card, or a
    # check too strict -- so it is logged with everything needed to find it.
    # Both halves of the card, not just one. `did_on_the_card` was gated here
    # and `said_on_the_card` was not, and the fallback reads both.
    for which in ("did", "said"):
        line = did_on_the_card if which == "did" else said_on_the_card
        if not line:
            continue
        card_held = violations_in(line, question=question, briefing=briefing,
                                  facts=facts, read=read, pos=pos, reveal=reveal)
        card_held += voice_violations(line, student=who, question=question,
                                      in_a_game=pos is not None)
        if card_held:
            logger.warning("coach chat: the card and the checker disagree: "
                           "user=%s move=%s %s sentence=%r checks=%s", user_id,
                           card_number, subject.san, line,
                           [v["check"] for v in card_held])
            if which == "did":
                did_on_the_card = None
            else:
                said_on_the_card = None
    # Read off the board before the coach is asked anything, so the answer is
    # written about facts rather than checked against them afterwards.
    the_list = build_fact_list(facts, pos)
    logger.info("coach chat: fact list moves=%d squares=%d counts=%d mates=%d",
                len(the_list.moves), len(the_list.squares),
                len(the_list.counts), len(the_list.mates))
    text, attempts = "", 0
    held: List[Dict[str, str]] = []
    correction = ""
    with usage_context(surface="coach_chat", user_id=user_id):
        while attempts < 2:
            # One budget for the whole answer: a slow first try leaves less.
            left = CHAT_TIMEOUT_S - (time.perf_counter() - prepared)
            if left < 1.5:
                break
            attempts += 1
            bound = left if attempts > 1 else min(left, FIRST_TRY_S)
            try:
                raw = await _call_within(llm, CHAT_SYSTEM, prompt + correction,
                                         model=model, max_tokens=1200, timeout_s=bound)
            except Exception as exc:                       # noqa: BLE001
                logger.warning("coach chat: %s failed: %s", model, type(exc).__name__)
                model = FAST_MODEL
                continue
            # Plain words are what is asked for; a model that wraps them in
            # JSON anyway has still answered.
            payload = parse_act_payload(raw) if "{" in (raw or "") else None
            said = " ".join(str((payload or {}).get("text")
                                or ("" if payload else raw) or "").split())
            if len(said) > 1 and said[0] in '"“' and said[-1] in '"”':
                said = said[1:-1].strip()
            if not said:
                continue
            # The cut comes first: a move or a square the board never put on
            # the list leaves the answer before any check reads it. What is
            # left is then checked exactly as before.
            whole, cut = said, []
            if the_list:
                said, cut = cut_to_the_list(said, the_list)
                if cut:
                    logger.warning("coach chat: cut to the list: user=%s move=%s "
                                   "%s cut=%s from=%r", user_id, card_number,
                                   subject.san, [v["check"] for v in cut], whole)
            if not said:
                # Everything he wrote was off the list. Asking again with the
                # reason is worth one try; the fallback catches the second.
                held = cut
                correction = (
                    "\n--- you answered:\n" + whole + "\nNone of that can be sent:\n"
                    + "\n".join(f"  - it {v['detail']}" for v in cut[:5])
                    + "\nAnswer again using only the chess above. If that leaves "
                      "nothing on the question, say you don't know that yet. ---\n")
                continue
            held = violations_in(said, question=question, briefing=briefing,
                                 facts=facts, read=read, pos=pos, reveal=reveal)
            held += voice_violations(said, student=who, question=question,
                                     in_a_game=pos is not None)
            if not held:
                text = said
                break
            correction = (
                "\n--- you answered:\n" + whole + "\nThat cannot be sent:\n"
                + "\n".join(f"  - it {v['detail']}" for v in (cut + held)[:5])
                + "\nAnswer again without it. If that leaves nothing on the "
                  "question, say you don't know that yet. ---\n")
            logger.info("coach chat: refused %r for %s", said,
                        [v["check"] for v in held])

    source = "coach" if text else "checked_facts"
    if not text:
        text = plain_answer(student=who, subject=subject, facts=facts, read=read,
                            question=question, graded=graded,
                            card=said_on_the_card, card_did=did_on_the_card)
        # The fallback goes through the same checker as the model's words. It
        # did not, and that was the leak: `card_did` is held above and dropped,
        # but `said_on_the_card` was handed straight to plain_answer unchecked,
        # so 5 of 28 held card sentences reached the student word for word on
        # the 22 Dec rerun (#11, #23, #40, #81, #103). The bar is none.
        # The cut runs on every answer, this one included: the fallback is
        # built from the card, and a card can be wrong about its own game.
        if the_list:
            text, fell = cut_to_the_list(text, the_list)
            if fell:
                logger.warning("coach chat: cut the fallback to the list: %s",
                               [v["check"] for v in fell])
        text = _only_what_passes(text, question=question, briefing=briefing,
                                 facts=facts, read=read, pos=pos, reveal=reveal,
                                 who=who) if text else "I don't know that yet."
    done = time.perf_counter()
    timing = {"context_ms": int((prepared - started) * 1000),
              "model_ms": int((done - prepared) * 1000),
              "total_ms": int((done - started) * 1000)}
    logger.info("coach chat: %s subject=%s attempts=%d held=%s %s", source,
                subject.kind, attempts, [v["check"] for v in held], timing)
    return {"text": text, "source": source, "subject": subject.kind,
            # The move the answer is about, so the page can say "About 14...Nxe4"
            # instead of leaving him to guess which position he just asked about.
            "subject_san": subject.san, "subject_fen": subject.fen,
            "attempts": attempts, "held": [v["check"] for v in held],
            "timing": timing, "link": game_link(who), "topic": named_weakness(text, who)}


# --------------------------------------------------------------------------
# Ask your coach on Home 1 (ASK_YOUR_COACH_HOME1_scope.md, signed 17 Dec)
# --------------------------------------------------------------------------
HOME_SURFACE = "home_chat"
# The limit's words with no game on the board: "play a few moves" is wrong there.
LIMIT_WORDS_GAME = "That's a lot of questions for one hour. Play a few moves and come back to me."
LIMIT_WORDS_NO_GAME = "That's a lot of questions for now. Let's pick this up a little later."


def limit_words(in_a_game: bool) -> str:
    return LIMIT_WORDS_GAME if in_a_game else LIMIT_WORDS_NO_GAME


def named_weakness(text: str, student: StudentContext) -> Optional[str]:
    """The weakness this answer is about, or None: the one topic the answer
    may be about (topic_of), when its words are in the answer. The same words
    the verifiers use to tell one topic from another (_TOPIC_WORDS)."""
    own = topic_of(student)
    rx = _TOPIC_WORDS.get(own)
    return own if rx is not None and rx.search(str(text or "").replace("\u2019", "'")) else None


# The pattern drill (/training/pattern/:pattern) takes a cognitive gap.
PATTERN_DRILLS = ("piece_safety", "missed_tactic", "tactical_oversight", "calculation_depth",
                  "king_safety", "pawn_structure", "piece_activity", "opening_knowledge",
                  "endgame_technique")


def practice_step(tasks: Sequence[Mapping[str, Any]], topic: Optional[str],
                  day_card: bool = True) -> Optional[Dict[str, Any]]:
    """Today's practice for the weakness an answer names (scope point 3:
    naming is not teaching). Code, not the coach's words: the chat may not
    prescribe. Today's day card, in this order, a step not yet done:
      the lead objective's row on that topic, the FIX row of a plan step on
      that topic, any other row on that topic.
    With a weakness named and no row for it: "See today's plan" (kind
    "plan") where Home shows the day card (`day_card`, the coach pages).
    Where it does not, the topic's own drill (kind "pattern"), else a game
    with the coach. No weakness named: None."""
    if not topic:
        return None
    from services.coaching_relationship import counted_topic, same_topic

    def step_topic(step_key: Any) -> str:
        # "habit:<kind>:<pattern>:<sub>" (player_coach_plan): the pattern's
        # topic. The same parse as answer_memory.plan_step_topic.
        parts = str(step_key or "").split(":")
        return counted_topic(parts[2]) if len(parts) >= 4 and parts[0] == "habit" else ""

    def plain(value: Any) -> str:
        # A day card's theme rows name their idea as a puzzle topic
        # ("theme-fork") or in the id ("theme:fork", a look-back's "of"); a
        # lesson as "lesson:<skill>". S11's copy, 17 Dec: the answer named
        # forks and today's "Fork" row carried only topic "theme-fork".
        v = str(value or "")
        for prefix in ("lesson:theme:", "theme:", "theme-", "lesson:"):
            if v.startswith(prefix):
                return counted_topic(v[len(prefix):])
        return v

    def topic_of_row(t: Mapping[str, Any]) -> str:
        return plain(t.get("objective") or step_topic(t.get("step_key")) or t.get("topic")
                     or t.get("topic_key") or t.get("of") or t.get("id"))

    open_rows = [t for t in tasks or () if not t.get("done_at") and t.get("url")]
    ranked = ([t for t in open_rows if t.get("objective") and same_topic(topic_of_row(t), topic)]
              + [t for t in open_rows if t.get("slot") == "fix" and same_topic(topic_of_row(t), topic)]
              + [t for t in open_rows if same_topic(topic_of_row(t), topic)])
    if ranked:
        row = ranked[0]
        return {"kind": "row", "id": row.get("id"), "label": f"Practise it: {row.get('title') or 'today'}",
                "href": row["url"]}
    if day_card:
        return {"kind": "plan", "id": None, "label": "See today's plan", "href": "/home#today"}
    key = counted_topic(topic)
    if key in PATTERN_DRILLS:
        from services.coaching_objective import objective_title

        name = objective_title(key)
        return {"kind": "pattern", "id": None, "href": f"/training/pattern/{key}",
                "label": f"Practise it: {name}" if name else "Practise it"}
    return starter_step("complete")


# A coach always gives the next step (coordinator, 17 Dec: "never end on a
# bare I don't know"). With no weakness picked yet, the step is the one that
# lets the coach pick one: the positions that show how he thinks, while he
# has not done them; after that, a game with the coach.
DIAGNOSTIC_OPEN = ("not_started", "in_progress", "skipped")


def starter_step(diagnostic_status: Optional[str]) -> Dict[str, Any]:
    if diagnostic_status in DIAGNOSTIC_OPEN:
        return {"kind": "start", "id": None, "label": "Show me how I think",
                "href": "/diagnostic"}
    return {"kind": "start", "id": None, "label": "Play a game with me",
            "href": "/play-with-coach"}


def asks_for_a_step(question: str, answer_text: str) -> bool:
    """He asked what to work on or why he loses, or the coach said it does not
    know yet: the answer must not end there."""
    from services.student_briefing import asks_why_he_loses

    return bool(HIS_WORK_RX.search(question or "") or asks_why_he_loses(question or "", False)
                or _NOT_KNOWN_RX.search(str(answer_text or "").replace("\u2019", "'")))


async def after_home_answer(db: Any, user_id: str, answer: Mapping[str, Any],
                            tz_name: Optional[str] = None, question: str = "",
                            diagnostic_status: Optional[Callable[[], Awaitable[Optional[str]]]] = None
                            ) -> Optional[Dict[str, Any]]:
    """What a Home 1 answer adds: today's practice step for the weakness it
    names, and what coach memory keeps (scope point 4, no new store):
    `responded` on that topic (history only), and `practice_assigned` when a
    day card row was offered. With no weakness named, when he asked what to
    work on or the coach does not know yet: starter_step. Returns the step,
    or None. Never raises."""
    topic = answer.get("topic")
    if not topic:
        if not asks_for_a_step(question, answer.get("text") or ""):
            return None
        status = None
        try:
            status = await diagnostic_status() if diagnostic_status else None
        except Exception as exc:                               # noqa: BLE001
            logger.warning("coach chat: diagnostic status unread (%s)", type(exc).__name__)
        return starter_step(status)
    try:
        from services import coaching_relationship as cr
        from services import daily_plan as dp

        day = dp.local_day(datetime.now(timezone.utc), dp.zone(tz_name)).isoformat()
        doc = await db[dp.COLLECTION].find_one({"user_id": user_id, "day": day}, {"_id": 0, "tasks": 1}) or {}
        from services import player_coach_file as pcf

        step = practice_step(doc.get("tasks") or [], topic, day_card=pcf.is_enabled_for(user_id))
        key = cr.counted_topic(topic)
        if cr.valid_topic(key):
            chat_id = f"{HOME_SURFACE}:{user_id}:{int(time.time() * 1000)}"
            await cr.record(db, user_id, key, "responded", HOME_SURFACE,
                            ref={"kind": "reflection", "id": chat_id})
            if step and step["kind"] == "row":
                await cr.record_once(db, user_id, key, "practice_assigned", HOME_SURFACE,
                                     ref={"kind": "daily_task", "id": str(step["id"])})
        return step
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coach chat: home answer not kept (%s)", type(exc).__name__)
        return None
