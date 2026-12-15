"""One fail-closed decision boundary for the unified Play with Coach flow.

Before a move: the guardian, and only the guardian, may stop the student. It
says what is in danger, proves it on the board, and never names a better move.
After a move: teaching prose from ``caption_pipeline``, shown without blocking.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from functools import lru_cache
from typing import Any, Dict, Mapping, Optional, Sequence

import chess

from services.focus_bridge import student_view_of_context

logger = logging.getLogger(__name__)

UNIFIED_DECISION_SOURCE = "pwc_unified_v1"
MAX_CRITICAL_PER_SESSION = 3
NONCRITICAL_WINDOW = 6
MAX_NONCRITICAL_PER_WINDOW = 2
UNIFIED_HELP_ACTIONS = frozenset({"explain_last_move", "focus_check"})


# The board-state sentences: "Their rooks can see each other; yours cannot yet",
# "Your rook on f8 has very little room", "6 of your pieces are still on your
# side". Each is true of the position and almost never the reason this move was
# wrong, so none of them is said here. They also repeat: the pipeline avoids
# that by remembering earlier moves, and a live move starts with no memory.
@lru_cache(maxsize=1)
def _board_state_sentences() -> re.Pattern:
    from services.caption_templates import CAPTIONS_DIR

    with open(os.path.join(CAPTIONS_DIR, "R12_blunder.json"),
              encoding="utf-8") as handle:
        variants = json.load(handle)["variants"]
    sentences = [
        re.sub(r"\\\{\w+\\\}", r"\\S+", re.escape(text))
        for key, text in variants.items() if key.startswith("bs_")
    ]
    return re.compile(r"(?:\s*[\u2014\u2013-])?\s*(?:" + "|".join(sentences) + ")")


def _without_board_state(caption: str, played_san: str) -> str:
    """The caption minus those sentences; empty when only the move is left."""
    text = _board_state_sentences().sub("", caption).strip()
    if text != caption.strip() and text and text[-1] not in ".!?":
        text += "."
    return "" if text.rstrip(".") == played_san else text


# Rules that describe a move rather than say what was wrong with it.
_DESCRIBES_THE_MOVE = ("r_fallback", "r15_", "r16_", "r03_")
_CRITICISES_THE_MOVE = ("r12_", "r_tier3")


def _worth_saying(caption: Mapping[str, Any], quality: str) -> bool:
    """Whether this tells the student anything they did not just do themselves.

    "Bg4. Moves the bishop to g4 and attacks the knight on e2" is true, and it
    is the student's own move read back to them. On a small slip only a sentence
    that says what was wrong is worth their attention; "g3 was better" is not a
    reason to stop a game.
    """
    rule = str(caption.get("rule_name") or "").lower()
    if quality == "inaccuracy":
        text = str(caption.get("caption") or "").strip()
        return (rule.startswith(_CRITICISES_THE_MOVE)
                and " was better" not in text
                and not text.endswith(" mistake."))
    return not rule.startswith(_DESCRIBES_THE_MOVE)


_SAN = r"(?:[KQRBN][a-h]?[1-8]?x?|[a-h]x)?[a-h][1-8](?:=[QRBN])?[+#]?"


def _in_my_words(text: str) -> str:
    """The review's sentence as the coach at the board says it. It is written
    before I reply, and I may not make the capture it names: "exf5 takes your
    pawn" is wrong on a board where my knight took it."""
    text = re.sub(rf"^(?:It lets {_SAN} take|{_SAN} takes) your", "That lets me take your", text)
    text = re.sub(rf"\b(Now |so ){_SAN} takes it", r"\1I can take it", text)
    text = re.sub(rf"(: ){_SAN} takes it", r"\1I can take it", text)
    text = re.sub(rf"^{_SAN} makes your king move, so you can't castle any more",
                  "Now I can make your king move, and then you can't castle", text)
    text = re.sub(rf"^Then {_SAN} attacks", "Now I can attack", text)
    return re.sub(r"^It blocks\b", "That blocks", text)


def _as_said_at_the_board(
    caption: Mapping[str, Any], *, fen_before: str, uci: str, eval_result: Mapping[str, Any],
) -> Dict[str, Any]:
    """The review's caption made fit to say in a game: its weak reasons put
    right by the review's own filter, and the opponent called "I". A sentence
    still written for somebody else goes, down to the bare better move."""
    from services.card_reason import reword

    text = str(caption.get("caption") or "")
    rule = str(caption.get("rule_name") or "").lower()
    if not text:
        return dict(caption)
    # Small lessons written ahead for the review, about "Black" and "White".
    # One opens with "Good move", and the student has just made a mistake.
    if rule.startswith("distilled"):
        return {**caption, "verified": False, "caption": ""}
    board = chess.Board(fen_before)
    try:
        again = reword(
            text, fen_before=fen_before, played_san=board.san(chess.Move.from_uci(uci)),
            best_san=eval_result.get("best_move") or "",
            pv_after_played=eval_result.get("line_played") or [],
            pv_after_best=eval_result.get("line_best") or [],
        )
        if again:
            # New words bring their own arrows.
            text = again.get("caption") or text
            caption = {**caption, "arrows": again.get("arrows") or caption.get("arrows")}
    except Exception as error:
        logger.warning("[unified] caption not checked again: %s", str(error)[:160])
    text = re.sub(rf"(?<=\. ){_SAN} takes your", "That lets me take your", text)
    text = re.sub(rf"(?<=\. )It lets {_SAN} take your", "That lets me take your", text)
    text = re.sub(r"\btheir\b", "my", re.sub(r"\bthey have\b", "I have", text))
    someone = r"\b(?:they|them|opponent|enemy|Black|White)\b"
    if re.search(someone, text):
        text = re.sub(r"( was better) — .*", r"\1.", text)
    if re.search(someone, text) or _NO_REASON.match(text):
        # plain_words may have more to say than which move was better.
        return {**caption, "verified": False, "caption": ""}
    return {**caption, "caption": text}


def real_reason_words(
    fen_before: str, uci: str, eval_result: Mapping[str, Any],
) -> Optional[Dict[str, Any]]:
    """What went wrong with a move just played, proved on the board, or None.

    The reasons are the game review's (services/card_reason.py). It may say
    which move was better; in a live game that stays unsaid, so the reasons
    that only make sense with the better move in them are left out.
    """
    from services.card_reason import real_reason

    board = chess.Board(fen_before)
    played_san = board.san(chess.Move.from_uci(uci))
    best_san = eval_result.get("best_move") or ""
    reason = real_reason(
        fen_before, played_san, best_san,
        eval_result.get("line_played") or [], eval_result.get("line_best") or [],
    )
    kind = (reason or {}).get("kind")
    if kind in {"reply_wins", "left_hanging", "trapped", "loses_castling"}:
        words = _in_my_words(reason["played"])
    elif kind == "better_takes":
        # They took it themselves, with the wrong piece: "you could take my
        # pawn" is no news.
        if played_san and chess.Move.from_uci(uci).to_square == board.parse_san(best_san).to_square:
            return None
        prize = re.search(r"the \w+ on [a-h][1-8]", reason["better"])
        if not prize:
            return None
        free = "for free" if "can't take back" in reason["better"] else "and come out ahead"
        words = f"Look back one move: you could take my {prize.group(0)[len('the '):]} {free}."
    elif kind == "keeps_pin":
        pin = re.search(r"keeps (their .+?) pinned to the (\w+)", reason["better"])
        if not pin:
            return None
        words = f"My {pin.group(1)[len('their '):]} was pinned to the {pin.group(2)}. Now it is free again."
    else:
        return None
    if best_san and best_san.rstrip("+#") in words:
        return None
    return {"kind": kind, "words": words}


# What the better move does, where the review's words hold up on their own.
_BETTER_DOES = {
    "better_attacks", "takes_attacker", "saves_by_trade", "reply_stopped",
    "threatens_mate", "guards", "saves", "dodges", "takes_it_first", "castles_next",
    "trades_first", "centre_pawn", "brings_out", "doubles_pawns",
}


def _queen_out_too_soon(
    board: chess.Board, move: chess.Move, best_san: str,
) -> bool:
    """The queen leaves home for nothing while most of the pieces that should
    come first are still at home, and bringing one of them out was better."""
    me = board.turn
    rank = 0 if me == chess.WHITE else 7
    home = {chess.square(file, rank): kind for file, kind in (
        (1, chess.KNIGHT), (2, chess.BISHOP), (5, chess.BISHOP), (6, chess.KNIGHT))}
    waiting = [s for s, kind in home.items() if board.piece_at(s) == chess.Piece(kind, me)]
    try:
        best = board.parse_san(best_san)
    except ValueError:
        return False
    return bool(
        board.fullmove_number <= 8
        and move.from_square == chess.square(3, rank)
        and board.piece_type_at(move.from_square) == chess.QUEEN
        and not board.is_capture(move) and not board.gives_check(move)
        and not board.is_check()
        and len(waiting) >= 3 and best.from_square in waiting
    )


def better_move_words(
    fen_before: str, uci: str, eval_result: Mapping[str, Any],
) -> str:
    """"e5 was better here. It attacks my knight on f6." The second sentence
    only when the game review proves one (services/card_reason.py): it calls
    the opponent "they", and in this game that is the coach."""
    from services.card_reason import real_reason

    board = chess.Board(fen_before)
    best_san = str(eval_result.get("best_move") or "")
    bare = f"{best_san} was better here."
    if _queen_out_too_soon(board, chess.Move.from_uci(uci), best_san):
        return f"{bare} Bring out your knights and bishops before your queen."
    line_best = eval_result.get("line_best") or []
    reason = real_reason(
        fen_before, board.san(chess.Move.from_uci(uci)), best_san,
        eval_result.get("line_played") or [], line_best,
    ) or {}
    if reason.get("kind") not in _BETTER_DOES or not reason.get("better"):
        return bare
    if reason["kind"] == "better_attacks" and len(line_best) > 1:
        after, best = board.copy(stack=False), board.parse_san(best_san)
        after.push(best)
        try:
            if after.parse_san(line_best[1]).to_square == best.to_square:
                return bare  # the attacker is simply taken
        except ValueError:
            return bare

    def whose(match: "re.Match[str]") -> str:
        owner = board.color_at(chess.parse_square(match.group(2)))
        return f"{'your' if owner == board.turn else 'my'} {match.group(1)} on {match.group(2)}"

    words = re.sub(r"\bthe (pawn|knight|bishop|rook|queen|king) on ([a-h][1-8])", whose, reason["better"])
    words = re.sub(r"\bthe (\w+) that was about\b", r"my \1, which was about", words)
    words = re.sub(r"\btakes the (pawn|knight|bishop|rook|queen)\b", r"takes my \1", words)
    words = re.sub(r"\btheir\b", "my", re.sub(r"\bthey have\b", "I have", words))
    if re.search(r"\b(?:they|them|opponent)\b", words):
        return bare
    return f"{bare} {words[0].upper()}{words[1:]}."


def better_move_question(
    fen_before: str, best_san: str, line_best: Sequence[str],
) -> Optional[str]:
    """One thing to see about a better move nobody can give a reason for.

    The board shows the move (_better_move_squares) and the student is asked
    what it does. Only a check, or an attack I would have had to answer, has
    an answer they can see; a move that does neither is not mentioned.
    """
    from services.coach_move_answer import _as_if_to_move, _attacked, material_lost_on

    board = chess.Board(fen_before)
    try:
        best = board.parse_san(best_san)
        after = board.copy(stack=False)
        after.push(best)
        reply = after.parse_san(line_best[1]) if len(line_best) > 1 else None
    except ValueError:
        return None
    if after.is_game_over():
        return None
    # A piece I could simply take has not done anything yet.
    if material_lost_on(after, best.to_square) or (
        reply is not None and reply.to_square == best.to_square
    ):
        return None
    if after.is_check():
        king = after.king(after.turn)
        if all(answer.from_square == king for answer in after.legal_moves):
            return f"You could have played {best_san}. What would my king have to do?"
        return f"You could have played {best_san}. How would I get out of check?"

    def could_take(position: chess.Board) -> set:
        mine = _as_if_to_move(position, board.turn)
        if mine is None:
            return set()
        return {square for square in _attacked(position, best.to_square)
                if position.piece_type_at(square) != chess.KING
                and material_lost_on(mine, square)}

    attacked = could_take(after) - _attacked(board, best.from_square)
    if not attacked or reply is None:
        return None
    # An attack I would have left alone is not why the move is better.
    answered = after.copy(stack=False)
    answered.push(reply)
    takes = None
    if len(line_best) > 2:
        try:
            takes = answered.parse_san(line_best[2]).to_square
        except ValueError:
            pass
    if attacked & could_take(answered) and takes not in attacked:
        return None
    return f"You could have played {best_san}. What would it attack?"


# fast_eval writes a forced mate as this many pawns.
_MATE = 90.0


def plain_words(
    fen_before: str, uci: str, eval_result: Mapping[str, Any],
) -> Optional[Dict[str, Any]]:
    """The simplest true thing about a real mistake that nothing else explains.

    The coach is the opponent here, so what the student allowed is something
    the coach can now do. Only when the board shows nothing of the kind does
    it turn to the better move, and then the board points at it: said with its
    reason, or else asked about. A move with neither is left unsaid (ad, 10 Dec).
    """
    from services.caption_facts import PIECE_VALUE_CP
    from services.coach_move_answer import coach_threat

    board = chess.Board(fen_before)
    move = chess.Move.from_uci(uci)
    best_san = str(eval_result.get("best_move") or "")
    if best_san == board.san(move):
        return None
    me = board.turn
    side = 1 if me == chess.WHITE else -1
    before = side * float(eval_result.get("eval_before") or 0)
    after_score = side * float(eval_result.get("eval_after") or 0)
    if after_score <= -_MATE < before:
        return {"kind": "lets_mate", "words": "Now I can force checkmate."}
    if before >= _MATE > after_score and best_san:
        if best_san.endswith("#"):
            return {"kind": "missed_mate", "words": f"You had checkmate here: {best_san}."}
        return {"kind": "missed_mate", "words": f"You could force checkmate here, starting with {best_san}."}

    after = board.copy(stack=False)
    after.push(move)
    lost = [s for s in chess.SquareSet(after.occupied_co[me])
            if after.piece_type_at(s) != chess.KING and _in_danger(board, move, after, s)]
    if lost:
        square = max(lost, key=lambda s: PIECE_VALUE_CP.get(after.piece_type_at(s), 0))
        piece = chess.piece_name(after.piece_type_at(square))
        return {"kind": "can_take", "words": f"Now I can take your {piece} on {chess.square_name(square)}."}  # allow-noncentral-caption: board fact

    reply = (eval_result.get("line_played") or [None])[0]
    try:
        threat = coach_threat(after, after.parse_san(reply)) if reply else None
    except ValueError:
        threat = None
    if threat and "still" not in threat:
        words = threat.replace("Careful: I'm threatening", "Now I can threaten")
        words = words.replace("I'm attacking", "Now I can attack").replace(" now.", ".")
        return {"kind": "can_attack", "words": words}
    if best_san:
        words = better_move_words(fen_before, uci, eval_result)
        if not _NO_REASON.match(words):
            return {"kind": "better_move", "words": words}
        words = better_move_question(fen_before, best_san, eval_result.get("line_best") or [])
        if words:
            return {"kind": "better_move_question", "words": words}
    return None


def _better_move_squares(fen_before: str, best_san: Any, text: Any) -> Optional[Dict[str, str]]:
    """Where to point when the words name the better move."""
    named = re.escape(str(best_san or "").rstrip("+#"))
    if not named or not re.search(
        rf"(?:^|\s){named}[+#]? was better|(?:starting with|checkmate here:) {named}(?!\w)"
        rf"|^You could have played {named}[+#]?\. (?:What|How) would ", str(text or "")
    ):
        return None
    try:
        move = chess.Board(fen_before).parse_san(str(best_san))
    except ValueError:
        return None
    return {"from": chess.square_name(move.from_square), "to": chess.square_name(move.to_square)}


def _history_san(move_history: Sequence[Mapping[str, Any]]) -> list[str]:
    return [
        str(item.get("move") or "").strip()
        for item in move_history
        if str(item.get("move") or "").strip()
    ]


# Says which move was better, and nothing about why.
_NO_REASON = re.compile(
    r"^(?:\S+ was (?:a (?:\w+ )?mistake|an inaccuracy)\. )?"
    r"(?:\S+ was better(?: here)?\.|You played \S+; \S+ was stronger\.)$"
    # A question for the board in front of them, which is gone when the game is.
    r"|^You could have played \S+\. (?:What|How) would ")


def build_verified_caption(
    *,
    fen_before: str,
    uci: str,
    eval_result: Mapping[str, Any],
    user_color: str,
    user_rating: int,
    move_history: Sequence[Mapping[str, Any]],
    mover_is_user: bool = True,
) -> Dict[str, Any]:
    """Adapt fast-eval evidence to the canonical caption pipeline.

    Fresh engine verification is disabled here: a live intervention must be
    supported by the evidence already obtained for this exact pending move.
    If the shared verifier cannot prove the resulting sentence, it returns an
    empty caption and the coach remains silent.
    """
    from services.caption_pipeline import (
        CrossMoveState,
        MoveInputs,
        build_move_teaching_decision,
    )

    board = chess.Board(fen_before)
    move = chess.Move.from_uci(uci)
    if move not in board.legal_moves:
        return {"verified": False, "caption": ""}

    played_san = board.san(move)
    mover_is_white = board.turn == chess.WHITE
    history_san = _history_san(move_history)
    decision = build_move_teaching_decision(
        MoveInputs(
            fen_before=fen_before,
            played_san=played_san,
            mover_is_user=mover_is_user,
            mover_is_white=mover_is_white,
            user_color=user_color,
            full_move_number=board.fullmove_number,
            move_history_san=history_san,
            prev_move_san=history_san[-1] if history_san else None,
            best_move_san=eval_result.get("best_move") or None,
            eval_before_cp=round(float(eval_result.get("eval_before", 0)) * 100),
            eval_after_cp=round(float(eval_result.get("eval_after", 0)) * 100),
            cp_loss=abs(int(eval_result.get("cp_loss") or 0)),
            user_rating=int(user_rating or 1200),
            allow_fresh_engine_verification=False,
        ),
        CrossMoveState(),
    )
    text = _without_board_state(decision.text.caption, played_san)
    verified = bool(
        not decision.should_skip
        and decision.explanation.final_verified
        and text
    )
    primary_reason = decision.debug_facts.get("primary_reason") or {}
    return {
        "verified": verified,
        "caption": text if verified else "",
        "instruction": (
            decision.explanation.transferable_instruction.strip()
            if verified else ""
        ),
        "category": primary_reason.get("category"),
        "concept_key": (
            decision.teaching_meta.shape_pattern_id
            or decision.teaching_meta.principle_id_used
            or decision.text.rule_name
        ),
        "caption_tier": decision.teaching_meta.caption_tier,
        "has_teaching_content": bool(decision.teaching_meta.has_teaching_content),
        "rule_name": decision.text.rule_name,
        "arrows": decision.visual.arrows,
        "highlight_squares": decision.visual.highlight_squares,
    }


def _visible_unified(decision: Mapping[str, Any]) -> bool:
    return (
        decision.get("source") == UNIFIED_DECISION_SOURCE
        and decision.get("layer") in {"advisory", "critical_interrupt"}
    )


def _unified_history(
    decisions: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    return [
        decision
        for decision in decisions
        if decision.get("source") == UNIFIED_DECISION_SOURCE
    ]


# How bad the move was, in the three words the client styles a moment by.
# Both pages used to send the literal "medium" on every decision, so a 252cp
# blunder and a 60cp slip arrived wearing the same word: a constant that
# looked like data. The engine already graded the move; this is that grade.
_SEVERITY_FOR_QUALITY = {
    "blunder": "high",
    "mistake": "medium",
    "inaccuracy": "low",
}


def severity_for_quality(quality: Any) -> str:
    """The engine's grade of the move, said as a severity.

    Anything else -- "unknown" when no search finished, "good", "excellent" --
    has no grade to report, and "medium" is what the client already falls back
    to when the field is missing.
    """
    return _SEVERITY_FOR_QUALITY.get(str(quality or ""), "medium")


def select_unified_decision(
    *,
    game_mode: str,
    eval_result: Mapping[str, Any],
    eval_valid: bool,
    caption: Mapping[str, Any],
    coaching_decisions: Sequence[Mapping[str, Any]],
    user_color: str,
    user_rating: int,
    coaching_context: Mapping[str, Any] | None,
    reason: Mapping[str, Any] | None = None,
    plain: Mapping[str, Any] | None = None,
) -> Dict[str, Any]:
    """Choose at most one visible action for one pending move."""
    silent = {
        "source": UNIFIED_DECISION_SOURCE,
        "layer": "silent",
        "text": None,
        "requires_hold": False,
        "category": None,
        "concept_key": None,
        "focus_match": False,
    }
    if game_mode != "coach" or not eval_valid:
        return silent

    from services.realtime_coaching_feedback import _classify_move_quality

    quality = _classify_move_quality(
        float(eval_result.get("eval_before", 0)),
        float(eval_result.get("eval_after", 0)),
        user_color,
        int(user_rating or 1200),
    )
    unified_history = _unified_history(coaching_decisions)
    recent_noncritical = sum(
        item.get("layer") == "advisory"
        and not (quality == "mistake" and item.get("move_quality") == "inaccuracy")
        for item in unified_history[-NONCRITICAL_WINDOW:]
    )

    # A caption is written about a move already played, and most of them name
    # the better one. So it is only ever said after the move: it never stops
    # the student. Stopping them first is the guardian's job alone
    # (_guardian_stop), which says what is in danger and not what to play.
    #
    # The limit is for small talk. A coach always speaks when a piece is dropped,
    # and two small slips must not use up the words for a real mistake.
    if quality not in {"inaccuracy", "mistake", "blunder"} or (
        quality != "blunder"
        and recent_noncritical >= MAX_NONCRITICAL_PER_WINDOW
    ):
        return {**silent, "move_quality": quality}
    caption_speaks = bool(
        caption.get("verified")
        and caption.get("has_teaching_content")
        and _worth_saying(caption, quality)
    )
    if not caption_speaks and quality != "inaccuracy":
        # A real mistake is spoken about whenever the board shows anything.
        reason = reason or plain
    # A reason proved on the board comes before any caption.
    if reason:
        return {
            **silent,
            "layer": "advisory",
            "text": reason["words"],
            "category": caption.get("category"),
            "move_quality": quality,
            "proof": {"caption_verified": True, "board_verified": True,
                      "rule_name": f"reason_{reason['kind']}"},
        }
    if not caption_speaks:
        return {**silent, "move_quality": quality}
    layer = "advisory"

    primary = (coaching_context or {}).get("primary_focus") or {}
    category = caption.get("category")
    return {
        "source": UNIFIED_DECISION_SOURCE,
        "layer": layer,
        "text": caption.get("caption"),
        "instruction": caption.get("instruction") or None,
        "requires_hold": False,
        "category": category,
        "concept_key": caption.get("concept_key"),
        "focus_match": bool(category and category == primary.get("topic_key")),
        "move_quality": quality,
        "arrows": caption.get("arrows") or [],
        "highlight_squares": caption.get("highlight_squares") or [],
        "proof": {
            "caption_verified": True,
            "rule_name": caption.get("rule_name"),
        },
    }


def _silent_response(move_quality: str = "good") -> Dict[str, Any]:
    return {
        "shouldAutoCommit": True,
        "coachingDecision": {
            "source": UNIFIED_DECISION_SOURCE,
            "layer": "silent",
            "gamePhase": None,
            "requiresHold": False,
        },
        "coachingMoment": None,
        "moveEvaluation": {
            "moveQuality": move_quality,
            "cpLoss": 0,
            "bestMove": None,
        },
        "checklist": {},
        "weaknesses": [],
        "playerProfile": None,
        "rootProblem": None,
        "commentary": None,
        "openingGuidance": None,
        "trapWarning": None,
    }


def _engine_evidence(
    eval_result: Mapping[str, Any],
    *,
    eval_valid: bool,
    move_quality: str,
) -> Dict[str, Any]:
    """Private persistence payload consumed and removed by the route.

    The background opponent turn needs the exact live evaluation for the
    session record and postgame analysis.  Keeping it beside the decision
    prevents a second Stockfish pass without asking the browser to echo
    trusted engine data back to us.
    """
    return {
        "eval_valid": bool(eval_valid),
        "move_quality": move_quality,
        "cp_loss": int(eval_result.get("cp_loss") or 0),
        "best_move": eval_result.get("best_move") or None,
        "eval_before": (
            float(eval_result.get("eval_before", 0)) if eval_valid else None
        ),
        "eval_after": (
            float(eval_result.get("eval_after", 0)) if eval_valid else None
        ),
    }


def engine_evidence_for_player(
    evidence: Mapping[str, Any], user_color: str
) -> Dict[str, Any]:
    """Convert Stockfish's White-view score into the player's perspective."""
    result = dict(evidence)
    if str(user_color).lower() != "black":
        return result
    for field in ("eval_before", "eval_after"):
        value = result.get(field)
        if value is not None:
            result[field] = -float(value)
    return result


def _in_danger(
    board: chess.Board, move: chess.Move, board_after: chess.Board,
    square: chess.Square,
) -> bool:
    """Whether the opponent, to move, really wins something on this square.

    A student told that a protected piece "can be taken", or one whose attacker
    is pinned, will stop listening. So this counts everything that can be taken
    back, and what this very move has already won.
    """
    from services.caption_facts import (
        _captured_value_for_legal_move,
        _promotion_gain_for_move,
    )
    from services.coach_move_answer import material_lost_on

    # A new queen that is taken costs the pawn it was.
    won = _captured_value_for_legal_move(board, move) + _promotion_gain_for_move(move)
    return material_lost_on(board_after, square, won) > 0


def _piece_in_danger(
    board: chess.Board, move: chess.Move, board_after: chess.Board,
) -> Optional[chess.Square]:
    """The most valuable piece this move leaves to be taken, if there is one."""
    order = (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT)
    for piece_type in order:
        for square in board_after.pieces(piece_type, board.turn):
            if _in_danger(board, move, board_after, square):
                return square
    return None


def _allows_checkmate(board_after: chess.Board) -> bool:
    for reply in list(board_after.legal_moves):
        board_after.push(reply)
        mate = board_after.is_checkmate()
        board_after.pop()
        if mate:
            return True
    return False


def _guardian_stop(
    board: chess.Board,
    move: chess.Move,
    session_doc: Mapping[str, Any],
    eval_result: Mapping[str, Any],
    *,
    eval_valid: bool,
    quality: str,
) -> Optional[Dict[str, Any]]:
    """The pre-move guardian, running inside the unified experience.

    Home promises every student "I will stop you before the mistakes". This is
    the only thing in the unified experience that stops a move, and it does so
    only for a danger it can prove on the board. In order:

    1. The move lets the opponent checkmate at once (engine agrees: blunder).
    2. The legacy PreMoveGuardian, with its own budget and bar.
    3. A piece left where taking it wins something (engine agrees: blunder).

    Anything else a student gets wrong is talked about after the move.

    It reuses the evaluation this move already paid for, and every sentence is
    checked against the legal moves. It deliberately never names the better
    move: this is a question about a move the student has not played yet.
    """
    try:
        from coach_play.pre_move_guardian import PIECE_NAMES, PreMoveGuardian

        remaining = session_doc.get("remaining_interventions")
        remaining = 3 if remaining is None else int(remaining)
        if remaining <= 0:
            return None

        san = board.san(move)
        user_color = str(session_doc.get("user_color") or "white")
        board_after = board.copy(stack=False)
        board_after.push(move)
        blunder = eval_valid and quality == "blunder"

        if blunder and _allows_checkmate(board_after):
            return {
                "text": (
                    f"Are you sure? After {san}, I can checkmate "
                    "you on the next move. Look for it before you play."
                ),
                "category": "king_safety",
                "concept_key": "allows_checkmate",
                "catastrophe": True,
            }

        side = 1 if board.turn == chess.WHITE else -1
        lets_mate = blunder and (
            side * float(eval_result.get("eval_after") or 0) <= -_MATE
            < side * float(eval_result.get("eval_before") or 0))

        def taken(square: chess.Square, category: str, catastrophe: bool):
            if not _in_danger(board, move, board_after, square):
                return None
            if lets_mate:
                # Naming the piece would send the student to save the wrong
                # thing.
                return {
                    "text": (
                        f"Are you sure? After {san}, I can force "
                        "checkmate. Look again before you play it."
                    ),
                    "category": "king_safety",
                    "concept_key": "allows_checkmate",
                    "catastrophe": True,
                }
            name = PIECE_NAMES[board_after.piece_at(square).piece_type]
            return {
                "text": (
                    f"Are you sure? After {san}, your {name} on "
                    f"{chess.square_name(square)} can be taken. "
                    "Look again before you play it."
                ),
                "category": category,
                "concept_key": "hung_pieces",
                "catastrophe": catastrophe,
            }

        verdict = PreMoveGuardian(remaining).evaluate_move(
            fen=board.fen(),
            move_san=san,
            user_color=user_color,
            stockfish_eval_before=(
                float(eval_result.get("eval_before", 0)) if eval_valid else None
            ),
            stockfish_eval_after=(
                float(eval_result.get("eval_after", 0)) if eval_valid else None
            ),
        )
        if verdict.should_intervene:
            square_name = verdict.details.get("hanging_square")
            stop = taken(
                chess.parse_square(square_name) if square_name
                else move.to_square,
                verdict.risk_type.value if verdict.risk_type else "piece_safety",
                True,
            )
            if stop:
                return stop

        square = _piece_in_danger(board, move, board_after)
        if square is not None:
            queen = board_after.piece_type_at(square) == chess.QUEEN
            # Far behind, giving up the queen is only "a mistake" by the
            # numbers. To the student it is still the queen.
            if blunder or (queen and eval_valid and quality == "mistake"):
                return taken(square, "piece_safety", queen)
        return None
    except Exception as exc:
        logger.warning("[unified] pre-move guardian failed: %s", exc)
        return None


def _guardian_response(
    stop: Mapping[str, Any],
    *,
    eval_result: Mapping[str, Any],
    eval_valid: bool,
    move_quality: str,
    coaching_context: Mapping[str, Any] | None,
) -> Dict[str, Any]:
    """The guardian's hold, in the shape the unified pause card already renders."""
    response = _silent_response(move_quality)
    public_decision = {
        "source": UNIFIED_DECISION_SOURCE,
        "layer": "critical_interrupt",
        "category": stop.get("category"),
        "severity": "high",
        "text": stop.get("text"),
        "instruction": None,
        "question": None,
        "conceptKey": stop.get("concept_key"),
        "focusMatch": False,
        "requiresHold": True,
        "minHoldMs": 0,
        "showInTimeline": True,
        "showInActiveStrip": False,
        "guardian": True,
        "proof": {"caption_verified": False, "board_verified": True},
    }
    if not eval_valid:
        public_decision["degradedEval"] = True
    response["shouldAutoCommit"] = False
    response["coachingDecision"] = public_decision
    response["coachingMoment"] = public_decision
    response["moveEvaluation"] = {
        "moveQuality": move_quality,
        "cpLoss": int(eval_result.get("cp_loss") or 0) if eval_valid else 0,
        # The student has not moved yet, so the better move stays here.
        "bestMove": None,
    }
    response["coachingContext"] = student_view_of_context(coaching_context)
    response["_engineEvidence"] = _engine_evidence(
        eval_result, eval_valid=eval_valid, move_quality=move_quality,
    )
    return response


def _degraded_advisory(
    board: chess.Board,
    move: chess.Move,
    session_doc: Mapping[str, Any],
    eval_result: Mapping[str, Any],
) -> Optional[Dict[str, Any]]:
    """Speak from the board when the engine could not speak from search: the
    most valuable piece this move leaves where I can win it. Anything less
    certain stays quiet, because the point is to stop losing the unmissable
    ones, not to guess.
    """
    board_after = board.copy(stack=False)
    board_after.push(move)
    square = _piece_in_danger(board, move, board_after)
    if square is None:
        return None
    piece = chess.piece_name(board_after.piece_type_at(square))
    # The page puts this in the past once I have replied.
    text = f"Now I can take your {piece} on {chess.square_name(square)}."  # allow-noncentral-caption: board fact
    concept = "hung_pieces"

    logger.info("[unified] engine unavailable; speaking from board heuristics: %s",
                concept)
    response = _silent_response("unknown")
    response["coachingDecision"] = {
        "source": UNIFIED_DECISION_SOURCE,
        # advisory, not critical: the client renders advisory on the
        # auto-commit path, and we are reasoning from geometry rather than a
        # completed search, so it should not carry the heaviest weight.
        "layer": "advisory",
        "category": "critical_tactic",
        "severity": "medium",
        "text": text,
        "conceptKey": concept,
        "gamePhase": None,
        "requiresHold": False,
        "showInTimeline": True,
        "showInActiveStrip": True,
        "degradedEval": True,
    }
    response["moveEvaluation"] = {
        "moveQuality": "unknown",
        "cpLoss": 0,
        "bestMove": None,
    }
    response["_engineEvidence"] = _engine_evidence(
        eval_result, eval_valid=False, move_quality="unknown",
    )
    return response


async def evaluate_unified_pending(
    *,
    session_doc: Mapping[str, Any],
    fen_before: str,
    uci: str,
    user_rating: int,
) -> Dict[str, Any]:
    """Evaluate one unified pending move through one chess/prose pipeline."""
    if session_doc.get("game_mode") != "coach":
        return _silent_response()
    if fen_before != session_doc.get("current_fen"):
        return _silent_response()

    try:
        board = chess.Board(fen_before)
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            return _silent_response()
    except (ValueError, chess.InvalidMoveError):
        return _silent_response()

    from services.fast_eval_lines import fast_eval
    from services.realtime_coaching_feedback import _classify_move_quality

    # The position is searched fresh; the stored score is never reused. It is
    # wrong twice over as "the evaluation before this move": it is saved in the
    # PLAYER's frame (engine_evidence_for_player) while fast_eval reads White's,
    # which for a student with Black turned every move of a lost game into a
    # "blunder" and hid every real one of a won game; and it was measured
    # before the coach replied, so a coach's mistake made the student's missed
    # chance invisible. fast_eval gets this search's best move from the same
    # analysis, so it is not an extra one.
    loop = asyncio.get_running_loop()
    _rating = int(user_rating or session_doc.get("user_rating") or 1200)
    eval_result = await loop.run_in_executor(
        None, fast_eval, fen_before, uci, None, _rating
    )
    eval_valid = bool(eval_result.get("depth", 0) > 0)

    # depth 0 means fast_eval ran out of its own 800ms budget before it
    # searched anything -- not that the position is quiet. It is a transient:
    # three consecutive calls on one position have returned depth [0, 10, 10].
    # On a contended box the engine takes 900-1400ms, so this fires often, and
    # every time it did the whole move went silent.
    #
    # One retry, because the failure is a race rather than a property of the
    # position. The engine is a warm singleton, so the retry is another search,
    # not another process.
    if not eval_valid:
        logger.info(
            "[unified] eval came back at depth 0; retrying once before "
            "deciding this move is not worth a word"
        )
        eval_result = await loop.run_in_executor(
            None, fast_eval, fen_before, uci, None, _rating
        )
        eval_valid = bool(eval_result.get("depth", 0) > 0)
    quality = _classify_move_quality(
        float(eval_result.get("eval_before", 0)),
        float(eval_result.get("eval_after", 0)),
        str(session_doc.get("user_color") or "white"),
        int(user_rating or session_doc.get("user_rating") or 1200),
    ) if eval_valid else "unknown"
    from services.shared_coaching_v5 import book_grade, book_rule_applies

    if eval_valid and book_rule_applies(session_doc):
        # A known opening move is "good" everywhere: this grade is the one
        # the end screen repeats and the board badge reads (card_grade_row),
        # so the book rule is applied here, once, with the same function the
        # badge uses. Not in a game started from a position out of the
        # student's own games (book_rule_applies).
        quality = book_grade(board, move, eval_result.get("cp_loss"), quality)

    # Two different things used to share this exit. Keeping a clean move quiet
    # is deliberate -- it is quieter and it keeps the live path inside its
    # response budget. Going quiet because the ENGINE failed is not: it turns
    # "we could not look" into "there was nothing to see".
    #
    # The legacy path never did that. When its eval is invalid it falls back to
    # board heuristics (coach_play.py, the `not eval_is_valid and
    # fast_signals.get("hung_piece")` branch) and still speaks. Unified had no
    # such floor, which is why one real 27-move game produced 14 silent
    # decisions and zero messages while the same player's legacy games produce
    # 22 to 38.
    if not eval_valid:
        stop = _guardian_stop(
            board, move, session_doc, eval_result,
            eval_valid=False, quality="unknown",
        )
        if stop is not None:
            return _guardian_response(
                stop, eval_result=eval_result, eval_valid=False,
                move_quality="unknown",
                coaching_context=session_doc.get("coaching_context"),
            )
        degraded = _degraded_advisory(board, move, session_doc, eval_result)
        if degraded is not None:
            return degraded

    stop = (
        _guardian_stop(
            board, move, session_doc, eval_result,
            eval_valid=True, quality=quality,
        )
        if eval_valid else None
    )
    if stop is None and (quality in {"excellent", "good"} or not eval_valid):
        response = _silent_response(quality)
        response["moveEvaluation"] = {
            "moveQuality": quality,
            "cpLoss": int(eval_result.get("cp_loss") or 0),
            "bestMove": eval_result.get("best_move") or None,
        }
        response["_engineEvidence"] = _engine_evidence(
            eval_result,
            eval_valid=eval_valid,
            move_quality=quality,
        )
        return response

    caption = await loop.run_in_executor(
        None,
        lambda: build_verified_caption(
            fen_before=fen_before,
            uci=uci,
            eval_result=eval_result,
            user_color=str(session_doc.get("user_color") or "white"),
            user_rating=int(user_rating or session_doc.get("user_rating") or 1200),
            move_history=session_doc.get("move_history") or [],
        ),
    )
    caption = _as_said_at_the_board(
        caption, fen_before=fen_before, uci=uci, eval_result=eval_result)
    reason = plain = None
    try:
        reason = real_reason_words(fen_before, uci, eval_result)
        plain = plain_words(fen_before, uci, eval_result)
    except Exception as error:
        logger.warning("[unified] no reason for this move: %s", str(error)[:160])
    decision = select_unified_decision(
        reason=reason,
        plain=plain,
        game_mode=str(session_doc.get("game_mode") or "coach"),
        eval_result=eval_result,
        eval_valid=eval_valid,
        caption=caption,
        coaching_decisions=session_doc.get("coaching_decisions") or [],
        user_color=str(session_doc.get("user_color") or "white"),
        user_rating=int(user_rating or session_doc.get("user_rating") or 1200),
        coaching_context=session_doc.get("coaching_context"),
    )
    # The cap limits how often the coach talks over a game. It never switches
    # off the two stops a student cannot play on from: mate, and a lost queen
    # or rook.
    critical_count = sum(
        _visible_unified(item) and item.get("layer") == "critical_interrupt"
        for item in (session_doc.get("coaching_decisions") or [])
    )
    if stop is not None and (
        stop["catastrophe"] or critical_count < MAX_CRITICAL_PER_SESSION
    ):
        # Leads over the caption, which is written for a move already played
        # ("Qxe6+ was a mistake, Qxf3 was better") and waits until it is.
        return _guardian_response(
            stop, eval_result=eval_result, eval_valid=True,
            move_quality=decision.get("move_quality") or quality,
            coaching_context=session_doc.get("coaching_context"),
        )
    layer = decision.get("layer") or "silent"
    public_decision = {
        "source": UNIFIED_DECISION_SOURCE,
        "layer": layer,
        "category": decision.get("category"),
        "severity": severity_for_quality(decision.get("move_quality") or quality),
        "text": decision.get("text"),
        "instruction": decision.get("instruction"),
        "question": None,
        "conceptKey": decision.get("concept_key"),
        "focusMatch": bool(decision.get("focus_match")),
        "requiresHold": False,
        "minHoldMs": 0,
        "showInTimeline": layer != "silent",
        "showInActiveStrip": layer == "advisory",
        "proof": decision.get("proof"),
    }
    response = {
        "shouldAutoCommit": True,
        "coachingDecision": public_decision,
        "coachingMoment": None,
        "moveEvaluation": {
            "moveQuality": decision.get("move_quality") or quality,
            "cpLoss": int(eval_result.get("cp_loss") or 0),
            "bestMove": eval_result.get("best_move") or None,
        },
        "checklist": {},
        "weaknesses": [],
        "playerProfile": None,
        "rootProblem": None,
        "commentary": None,
        "openingGuidance": None,
        "trapWarning": None,
        "coachingContext": student_view_of_context(
            session_doc.get("coaching_context")
        ),
        "visual": {
            "arrows": decision.get("arrows") or [],
            "highlightSquares": decision.get("highlight_squares") or [],
            "betterMove": _better_move_squares(
                fen_before, eval_result.get("best_move"), decision.get("text")),
        },
    }
    response["_engineEvidence"] = _engine_evidence(
        eval_result,
        eval_valid=eval_valid,
        move_quality=decision.get("move_quality") or quality,
    )
    return response


def coach_threat_for_player(
    session_doc: Mapping[str, Any],
) -> Optional[Dict[str, str]]:
    """What the coach's move on the board now threatens, if it threatens anything.

    It carries the position it is about, so the page never shows it over a
    later one. Silent in a game played without help.
    """
    if (
        session_doc.get("experience_version") != "unified_v1"
        or session_doc.get("game_mode") != "coach"
        or session_doc.get("status") == "completed"
        or session_doc.get("evidence_mode") == "checkpoint_unassisted"
    ):
        return None
    try:
        from services.coach_move_answer import coach_threat, student_chance

        last = (session_doc.get("move_history") or [])[-1]
        if last.get("by") != "coach":
            return None
        board = chess.Board(str(last.get("fen_before") or ""))
        move = chess.Move.from_uci(str(last.get("uci") or ""))
        if move not in board.legal_moves:
            return None
        text = coach_threat(board, move)
        board.push(move)
        fen = str(session_doc.get("current_fen") or "")
        if not text or fen.split()[:2] != board.fen().split()[:2]:
            return None
        if student_chance(board):
            text += " But look for your own chance first."
        return {"fen": fen, "text": text}
    except (IndexError, ValueError):
        return None


def _no_coach_move_yet() -> Dict[str, Any]:
    return {
        "action": "explain_last_move",
        "answer": "I haven’t made a move yet. Ask me again after I do.",
        "instruction": None,
        "source": UNIFIED_DECISION_SOURCE,
        "proof": {"caption_verified": False, "abstained": True},
        "visual": {"arrows": [], "highlightSquares": []},
    }


async def answer_unified_help(
    *,
    session_doc: Mapping[str, Any],
    action: str,
) -> Dict[str, Any]:
    """Answer one low-typing help action through verified existing sources."""
    if action not in UNIFIED_HELP_ACTIONS:
        raise ValueError("unknown coach help action")

    coaching_context = session_doc.get("coaching_context") or {}
    if action == "focus_check":
        view = student_view_of_context(coaching_context) or {}
        primary = view.get("primary_focus") or {}
        instruction = str(primary.get("instruction_text") or "").strip()
        if instruction:
            answer = instruction
            source = "canonical_focus"
        else:
            # Only a student with no focus has a message of his own here.
            own_words = (
                (view.get("evidence") or {}).get("message")
                if view.get("state") == "no_focus" else None
            )
            answer = str(
                own_words
                or "I haven’t picked one thing for you yet. Tell me what "
                   "you’re looking at and we’ll work it out."
            ).strip()
            source = "canonical_focus_evidence"
        return {
            "action": action,
            "answer": answer,
            "instruction": None,
            "source": source,
            "proof": {"caption_verified": False, "context_verified": True},
            "visual": {"arrows": [], "highlightSquares": []},
        }

    move_history = session_doc.get("move_history") or []
    indexed_last = next(
        (
            (index, item)
            for index, item in reversed(list(enumerate(move_history)))
            if item.get("by") == "coach"
            and item.get("fen_before")
            and (item.get("uci") or item.get("move"))
        ),
        None,
    )
    if not indexed_last:
        return _no_coach_move_yet()

    index, last_move = indexed_last
    fen_before = str(last_move.get("fen_before") or "")
    try:
        board = chess.Board(fen_before)
        raw_move = str(last_move.get("uci") or last_move.get("move") or "")
        try:
            move = chess.Move.from_uci(raw_move)
            if move not in board.legal_moves:
                raise ValueError
        except ValueError:
            move = board.parse_san(raw_move)
        from services.coach_move_answer import coach_move_answer

        answer = coach_move_answer(board, move, _square_of_last_reply(
            move_history[:index]))
    except (ValueError, chess.InvalidMoveError, chess.IllegalMoveError):
        return _no_coach_move_yet()

    return {
        "action": action,
        "answer": answer,
        "instruction": None,
        "source": UNIFIED_DECISION_SOURCE,
        "proof": {"caption_verified": False, "board_verified": True},
        "visual": {"arrows": [], "highlightSquares": []},
    }


def _square_of_last_reply(
    move_history: Sequence[Mapping[str, Any]],
) -> Optional[chess.Square]:
    """Where the student's last CAPTURE landed, so a recapture can say so."""
    last = move_history[-1] if move_history else {}
    try:
        if last.get("by") == "coach" or "x" not in str(last.get("move") or ""):
            return None
        square = str(last.get("uci") or "")[2:4]
        return chess.parse_square(square)
    except ValueError:
        return None


_A_REAL_MISTAKE = {"mistake", "blunder"}
# Behind by this much, the game was already gone.
_STILL_A_GAME = -4.0


def _given_up(item: Mapping[str, Any], user_color: str) -> float:
    """How much of the game this move gave away, 0 to 1. The stored scores are
    White's view. A lost game cannot be lost again, and missing a mate in a
    won game costs little."""
    from services.severity import win_prob_from_cp

    side = -1 if str(user_color).lower() == "black" else 1
    before = side * float(item.get("eval_before") or 0)
    after = (side * float(item["eval_after"]) if item.get("eval_after") is not None
             else before - int(item.get("cp_loss") or 0) / 100)
    return win_prob_from_cp(round(before * 100)) - win_prob_from_cp(round(after * 100))


def _moments_worth_a_look(session_doc: Mapping[str, Any]) -> list[Dict[str, Any]]:
    """The moves the student played that are worth another look, the one that
    cost most first. A stop they listened to is not one of them, and neither is
    a move they took back."""
    moves = session_doc.get("move_history") or []
    found = []
    for item in session_doc.get("coaching_decisions") or []:
        text = str(item.get("text") or "").strip()
        stopped = item.get("layer") == "critical_interrupt"
        spoken = bool(text) and (
            item.get("outcome") == "overridden" if stopped
            else item.get("layer") == "advisory" and item.get("caption_verified"))
        # A mistake I had said enough to leave alone still counts.
        unsaid = (not text and item.get("best_move")
                  and item.get("move_quality") in _A_REAL_MISTAKE)
        if item.get("source") != UNIFIED_DECISION_SOURCE or not (spoken or unsaid):
            continue
        index, _, uci = str(item.get("move_key") or "").partition(":")
        move = moves[int(index)] if index.isdigit() and int(index) < len(moves) else {}
        if move.get("uci") != uci:
            continue
        if unsaid:
            text = f"{item['best_move']} was better here."  # allow-noncentral-caption: engine move
        found.append({
            **item, "text": text, "stopped": stopped and spoken, "spoken": bool(spoken),
            "san": move.get("move"),
            "given_up": _given_up(item, session_doc.get("user_color") or "white"),
        })
    found.sort(
        key=lambda item: (
            item.get("move_quality") in _A_REAL_MISTAKE,
            item["given_up"],
            int(item.get("move_index") or 0),
        ),
        reverse=True,
    )
    return found


def _the_one_to_talk_about(found: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The move that cost most, or one that cost nearly as much and that the
    coach can say why about: a better move with no reason teaches little."""
    if not found:
        return None
    first = found[0]
    if _NO_REASON.match(first["text"]):
        for item in found[1:]:
            if (item.get("move_quality") in _A_REAL_MISTAKE
                    and item["given_up"] >= first["given_up"] / 2
                    and not _NO_REASON.match(item["text"])):
                return {**item, "cost_most": False}
    return {**first, "cost_most": True}


def _looking_back(text: str) -> str:
    """The coach's words about a move, once the game is over."""
    text = re.sub(r"^That lets me take", "It let me take", text)
    text = re.sub(r"^That blocks\b", "It blocked", text)
    text = re.sub(r"^Now I can make your king move, and then you can't", "It let me make your king move, so you couldn't", text)
    text = re.sub(r"^Now I can", "It let me", text)
    text = re.sub(r"^You could force checkmate here", "You could have forced checkmate here", text)
    text = re.sub(r"^After the trades on ([a-h][1-8]) you are", r"After the trades on \1 you were", text)
    text = re.sub(r"^(Your \w+ on [a-h][1-8]) is pinned", r"\1 was pinned", text)
    text = re.sub(r"\bNow it is free again\b", "Then it was free again", text)
    text = re.sub(r"\bmisses a forced win\b", "missed a forced win", text)
    text = re.sub(r"\band it has nowhere\b", "and it had nowhere", text)
    text = re.sub(r"\bit still is: I can\b", "it still was: I could", text)
    text = re.sub(r"\bso I can take it\b", "so I could take it", text)
    text = re.sub(r"\bNow I can take it\b", "Then I could take it", text)
    back = re.match(r"^Look back one move: you could take (.+)$", text)
    if back:
        return "You could have taken " + back.group(1).replace("and you come out", "and come out")
    return text


def _move_number(session_doc: Mapping[str, Any], index: int) -> int:
    fen = (session_doc.get("move_history") or [])[index].get("fen_before")
    return chess.Board(fen).fullmove_number if fen else index // 2 + 1


# The coach's own words on the Play screen.  # allow-noncentral-caption
def _closing_words(
    session_doc: Mapping[str, Any], turning: Mapping[str, Any] | None,
) -> tuple[str, Optional[str]]:
    result = session_doc.get("result")
    won = result == "win"
    big = [
        item for item in session_doc.get("coaching_decisions") or []
        if item.get("move_quality") in _A_REAL_MISTAKE
        and item.get("outcome") in {"continued", "overridden"}
    ]
    if not any(item.get("move_quality") for item in
               session_doc.get("coaching_decisions") or []):
        return ("Well played. You won this one." if won
                else "Good game. Let's look back at it together."), None
    if turning is None:
        if won:
            return "Well played. You won this one.", None
        return ("Good game. I didn't see one big mistake from you." if not big
                else "Good game. Let's look back at it together."), None

    san = turning["san"]
    # "hxg5 was a mistake." is about to be said.
    text = re.sub(rf"(?:^|(?<=\. )){re.escape(san)} was an? (?:\w+ )?mistake\.\s*", "", str(turning["text"]))
    moves = session_doc.get("move_history") or []
    if sum(m.get("by") == "player" and m.get("move") == san for m in moves) > 1:
        # The same move twice in one game: say which one.
        index = int(str(turning["move_key"]).partition(":")[0])
        san = f"{san} on move {_move_number(session_doc, index)}"
    # Which move was better, without why, is for the game's own review to show.
    if _NO_REASON.match(text):
        text = ""
    if turning.get("move_quality") not in _A_REAL_MISTAKE:
        opening = "Well played." if won else "Good game."
        return (f"{opening} One small thing to look at again is {san}.",
                _looking_back(text) or None)
    if won:
        story = f"Well played. The move to look at again is {san}."
    elif result == "loss" and turning["cost_most"]:
        story = f"The move that cost you most was {san}."
    else:
        story = f"The move to look at again is {san}."
    if turning["stopped"]:
        danger = re.search(r"your (\w+ on [a-h][1-8]) can be taken", str(turning["text"]))
        return story, (
            f"I asked you to look again there, because I could take your {danger.group(1)}."
            if danger else
            "I asked you to look again there, because I could checkmate you."
        )
    return story, _looking_back(text) or None


def build_unified_postgame_summary(
    *,
    session_doc: Mapping[str, Any],
    review_href: Optional[str] = None,
    idea: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Project one honest postgame story from stored canonical evidence.

    `review_href` is this game's own review, and only the caller can know it:
    the row is written when the game is finished, so the page offers the link
    when it is really there and says nothing when it is not (ad, 10 Dec).
    """
    def offer(step_href: Optional[str]) -> Optional[Dict[str, Any]]:
        """The game itself, under the button -- unless the button already
        opens it. Two ways onto one page is one of them too many (ad, 10 Dec).
        """
        if not review_href or review_href == step_href:
            return None
        return {"label": "Look at this game", "href": review_href}

    coaching_context = student_view_of_context(
        session_doc.get("coaching_context")
    ) or {}
    next_action = coaching_context.get("next_action") or {}
    if session_doc.get("game_mode") == "play":
        return {
            "focus_label": None,
            "story": "The game is complete. Your review is ready.",
            "detail": (
                "I stayed out of the game. Now we can look at the moments "
                "that mattered."
            ),
            "turning_point": None,
            "idea": dict(idea) if idea else None,
            "next_action": (
                {"label": idea["action"]["label"], "href": idea["action"]["href"]}
                if idea and idea.get("action") else
                {"label": "Review the game", "href": review_href or "/lab"}
            ),
            "review": offer(
                idea["action"]["href"] if idea and idea.get("action") else review_href or "/lab"),
            "evidence": {
                "verified_moments": 0,
                "focus_moments": 0,
                "warnings_overridden": 0,
            },
        }

    primary = coaching_context.get("primary_focus") or {}
    focus_label = str(primary.get("label") or "").strip() or None
    focus_topic = str(primary.get("topic_key") or "").strip() or None
    decisions = _moments_worth_a_look(session_doc)
    turning = _the_one_to_talk_about(decisions)
    focus_moments = sum(
        bool(focus_topic and item["spoken"] and item.get("category") == focus_topic)
        for item in decisions
    )
    story, detail = _closing_words(session_doc, turning)
    instruction = str(primary.get("instruction_text") or "").strip()
    detail = detail or instruction or None
    step = str(next_action.get("href") or review_href or "/lab")
    if idea and idea.get("action"):
        # The game's one idea (services/coach_game_idea.py) is what to do
        # next; the plan's step is on Home.
        step = str(idea["action"]["href"])
        next_action = {"label": idea["action"]["label"], "href": step}
    return {
        "idea": dict(idea) if idea else None,
        "focus_label": focus_label,
        "story": story,
        "detail": detail,
        "turning_point": (
            {
                "move_index": turning.get("move_index"),
                "text": turning.get("text"),
                "category": turning.get("category"),
                "cp_loss": turning.get("cp_loss"),
            }
            if turning else None
        ),
        "next_action": {
            "label": str(next_action.get("label") or "Review the game"),
            "href": step,
        },
        # Beside whatever the plan says to do next, the game he has just
        # played. Absent when it has not been written yet, and absent when
        # the button above is already that same review.
        "review": offer(step),
        "evidence": {
            "verified_moments": sum(item["spoken"] for item in decisions),
            "focus_moments": focus_moments,
            "warnings_overridden": len(session_doc.get("guardian_overrides") or []),
        },
    }


def attach_unified_postgame_to_end_result(
    *,
    result: Dict[str, Any],
    session_doc: Mapping[str, Any],
    review_href: Optional[str] = None,
    idea: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Attach the unified summary to the legacy-compatible end response.

    The resign endpoint returns its postgame payload under ``summary`` while
    the dedicated postgame endpoint returns it at the top level. Keep that
    established API shape, but make both paths use the same deterministic
    summary builder so the player's focus survives every way a game can end.
    """
    if session_doc.get("experience_version") != "unified_v1":
        return result

    summary = result.get("summary")
    if not isinstance(summary, dict):
        summary = {}
        result["summary"] = summary
    summary["unified_summary"] = build_unified_postgame_summary(
        session_doc=session_doc,
        review_href=review_href,
        idea=idea,
    )
    return result


__all__ = [
    "MAX_CRITICAL_PER_SESSION",
    "MAX_NONCRITICAL_PER_WINDOW",
    "NONCRITICAL_WINDOW",
    "UNIFIED_DECISION_SOURCE",
    "UNIFIED_HELP_ACTIONS",
    "answer_unified_help",
    "attach_unified_postgame_to_end_result",
    "coach_threat_for_player",
    "build_unified_postgame_summary",
    "engine_evidence_for_player",
    "build_verified_caption",
    "evaluate_unified_pending",
    "select_unified_decision",
]
