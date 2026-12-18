"""One deterministic coaching voice for every verified puzzle attempt.

The renderer consumes only the frozen board, accepted move and the two proof
fact sets stored at admission time.  It never calls an engine, model or network
service, and names an exact fact only when its Caption surface is authorized.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

import chess

from services.detector_quality import QualitySurface, is_authorized


def _first_fact(admission: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    facts = admission.get(key) or ()
    return facts[0] if facts and isinstance(facts[0], Mapping) else {}


def _legal_move(board: chess.Board, raw: Any) -> Optional[chess.Move]:
    try:
        move = chess.Move.from_uci(str(raw or "").lower())
        return move if move in board.legal_moves else None
    except ValueError:
        return None


def _san(board: chess.Board, raw: Any) -> str:
    move = _legal_move(board, raw)
    return board.san(move) if move else str(raw or "the move")


def _move_effect(board: chess.Board, raw: Any) -> str:
    move = _legal_move(board, raw)
    if move is None:
        return "It is the move this position asks you to calculate."
    san = board.san(move)
    moving = board.piece_at(move.from_square)
    captured_square = move.to_square
    if board.is_en_passant(move):
        captured_square += -8 if board.turn == chess.WHITE else 8
    captured = board.piece_at(captured_square) if board.is_capture(move) else None
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        king_square = after.king(after.turn)
        king_text = chess.square_name(king_square) if king_square is not None else "its square"
        return f"{san} gives checkmate: the king on {king_text} has no legal reply."
    if captured is not None:
        return (
            f"{san} takes the {chess.piece_name(captured.piece_type)} "
            f"on {chess.square_name(captured_square)}."
        )
    if move.promotion:
        return f"{san} promotes the pawn on {chess.square_name(move.to_square)}."
    if board.is_castling(move):
        return f"{san} moves the king to safety and brings a rook into play."
    if after.is_check():
        king_square = after.king(after.turn)
        king_text = chess.square_name(king_square) if king_square is not None else "its square"
        return f"{san} checks the king on {king_text}, so the opponent must answer."
    piece_name = chess.piece_name(moving.piece_type) if moving else "piece"
    return (
        f"{san} moves the {piece_name} from {chess.square_name(move.from_square)} "
        f"to {chess.square_name(move.to_square)}."
    )


def _reply_san(board: chess.Board, source_raw: Any, reply_raw: Any) -> str:
    """Render a reply only after replaying the move that makes it legal."""
    source = _legal_move(board, source_raw)
    if source is None:
        return str(reply_raw or "the reply")
    after = board.copy(stack=False)
    after.push(source)
    return _san(after, reply_raw)


def _non_answer_hint(board: chess.Board, primary_uci: str) -> str:
    """Point to board geometry without spelling out the stored answer."""
    move = _legal_move(board, primary_uci)
    if move is None:
        return "Check every legal capture, check and direct threat before trying again."
    moving = board.piece_at(move.from_square)
    piece_name = chess.piece_name(moving.piece_type) if moving else "piece"
    origin = chess.square_name(move.from_square)
    destination = chess.square_name(move.to_square)
    if board.is_capture(move):
        captured_square = move.to_square
        if board.is_en_passant(move):
            captured_square += -8 if board.turn == chess.WHITE else 8
        captured = board.piece_at(captured_square)
        captured_name = chess.piece_name(captured.piece_type) if captured else "piece"
        return (
            f"Look again at your {piece_name} on {origin} and the "
            f"{captured_name} on {destination}."
        )
    probe = board.copy(stack=False)
    probe.push(move)
    if probe.is_check():
        return "Look again at every legal check, then test the square where the piece lands."
    return f"Look again at what moving the {piece_name} on {origin} changes."


def _opening_context(
    admission: Mapping[str, Any], best_san: str
) -> tuple[str, str]:
    fact = _first_fact(admission, "detector_facts")
    opening_key = str(fact.get("source_ref") or admission.get("concept_id") or "")
    opening_key = opening_key.removeprefix("opening:")
    try:
        from services.opening_theory_json_service import (
            get_lesson_move_steps,
            get_opening_theory,
        )

        opening = get_opening_theory(opening_key) or {}
        name = str(opening.get("name") or opening_key.replace("_", " ").title())
        index = fact.get("decision_ply")
        steps = get_lesson_move_steps(opening_key)
        step = steps[int(index)] if index is not None and int(index) < len(steps) else {}
        reason = str(fact.get("explanation") or step.get("explanation") or "").strip()
        if not reason:
            reason = f"{best_san} follows the exact {name} position you studied."
        rule_pool = opening.get("golden_rules") or opening.get("common_learnings") or ()
        rule = str(fact.get("lesson_rule") or (rule_pool[0] if rule_pool else "")).strip() or (
            "In the opening, know what your move prepares; do not memorize it without the reason."
        )
        return f"In this {name} position, {reason}", rule
    except (ImportError, TypeError, ValueError, IndexError):
        return (
            f"{best_san} matches the exact opening position you studied.",
            "In the opening, know what your move prepares; do not memorize it without the reason.",
        )


def _trap_context(admission: Mapping[str, Any], best_san: str) -> tuple[str, str]:
    fact = _first_fact(admission, "detector_facts")
    trap_key = str(fact.get("source_ref") or "")
    mode = str(fact.get("mode") or "")
    try:
        from trick_library_service import get_trap_by_key

        trap = get_trap_by_key(trap_key) or {}
        name = str(trap.get("name") or trap_key.replace("_", " ").title())
        reason = str(
            trap.get("how_to_avoid") if mode == "avoidance" else
            trap.get("danger") or trap.get("description") or ""
        ).strip()
        if not reason:
            reason = f"{best_san} is the exact move that makes this line work."
        rule = (
            "Before developing, name the opponent's immediate threat and answer it first."
            if mode == "avoidance"
            else "Before following a trap, check that the opponent has actually made the move that allows it."
        )
        return (f"This is the {name}: {reason}", rule)
    except (ImportError, TypeError):
        rule = (
            "Before developing, name the opponent's immediate threat and answer it first."
            if mode == "avoidance"
            else "Before following a trap, check that the opponent has actually made the move that allows it."
        )
        return (f"{best_san} is the exact move required in this trap position.", rule)


def _endgame_context(
    admission: Mapping[str, Any], best_san: str, correct: bool, alternative: bool
) -> tuple[str, str]:
    fact = _first_fact(admission, "verifier_facts")
    content_id = str(fact.get("content_id") or "")
    try:
        category_key, lesson_key = content_id.split("/", 1)
        from services.endgame_theory_service import get_verified_lesson_data

        lesson = get_verified_lesson_data(category_key, lesson_key) or {}
        name = str(lesson.get("name") or lesson_key.replace("_", " ").title())
        index = int(fact.get("position_index"))
        position = (lesson.get("positions") or ())[index]
        rule = str(position.get("rule_reminder") or lesson.get("rule") or "").strip()
        idea = str(position.get("idea") or "").strip()
        reason = idea or f"{best_san} is the exact move for this {name} position."
        return reason, rule or "In an endgame, calculate the full king route or pawn race before pushing."
    except (ImportError, TypeError, ValueError, KeyError, IndexError):
        return (
            f"{best_san} is the exact move for this endgame position.",
            "In an endgame, calculate the full king route or pawn race before pushing.",
        )


def _discovery_on_this_move(
    board: chess.Board, focus_uci: str, fact: Mapping[str, Any]
) -> Optional[str]:
    """The discovered-attack sentence, said only when the board shows it.

    The proof stores the discovery where it happens in the line. When that is
    a later move, its slider, vacated square and target describe a later
    board, and a discovered check keeps the king's square as `checked_square`,
    not `target_square`. R148 gate run 2 put both on the first move: "Rxf6
    clears h7, uncovering the rook on h1 against the king on None" -- Rxf6
    left h6, and the pawn still on h7 blocked the rook. So the sentence is
    rebuilt from the board after the move, or not said.
    """
    move = _legal_move(board, focus_uci)
    if move is None or fact.get("discovery_is_immediate") is False:
        return None
    try:
        vacated = chess.parse_square(str(fact.get("vacated_square")))
        slider_square = chess.parse_square(str(fact.get("slider_square")))
        target_square = chess.parse_square(
            str(fact.get("target_square") or fact.get("checked_square")))
    except ValueError:
        return None
    if vacated != move.from_square or slider_square == move.from_square:
        return None
    us = board.turn
    slider = board.piece_at(slider_square)
    if (
        slider is None
        or slider.color != us
        or slider.piece_type not in (chess.BISHOP, chess.ROOK, chess.QUEEN)
        or chess.piece_name(slider.piece_type) != fact.get("slider_piece")
    ):
        return None
    after = board.copy(stack=False)
    after.push(move)
    target = after.piece_at(target_square)
    if (
        target is None
        or target.color == us
        or chess.piece_name(target.piece_type) != fact.get("target_piece")
        or move.from_square not in chess.SquareSet(
            chess.between(slider_square, target_square))
        or slider_square in board.attackers(us, target_square)
        or slider_square not in after.attackers(us, target_square)
    ):
        return None
    return (
        f"{board.san(move)} clears {chess.square_name(vacated)}, uncovering "
        f"the {chess.piece_name(slider.piece_type)} on "
        f"{chess.square_name(slider_square)} against the "
        f"{chess.piece_name(target.piece_type)} on "
        f"{chess.square_name(target_square)}."
    )


def _specific_context(
    board: chess.Board,
    admission: Mapping[str, Any],
    focus_uci: str,
    *,
    correct: bool,
    alternative: bool,
) -> tuple[str, str]:
    concept = str(admission.get("concept_id") or "")
    fact = _first_fact(admission, "verifier_facts")
    best_san = _san(board, focus_uci)

    if concept.startswith("opening:"):
        return _opening_context(admission, best_san)
    if concept.startswith("trap:"):
        return _trap_context(admission, best_san)
    if concept.startswith("endgame:"):
        return _endgame_context(admission, best_san, correct, alternative)
    if concept == "piece_safety.simple_hang":
        piece, square = fact.get("piece"), fact.get("square")
        return (
            f"The original move left the {piece} on {square} available to be taken; {best_san} avoids that loss.",
            "After choosing a move, scan every piece you own and ask what the opponent can capture.",
        )
    if concept == "piece_safety.destination_safety_exact":
        detector_fact = _first_fact(admission, "detector_facts")
        original_uci = str(admission.get("played_move_uci") or "")
        original_san = _san(board, original_uci)
        piece = detector_fact.get("piece") or "piece"
        square = detector_fact.get("square") or "its destination"
        reply_san = _reply_san(
            board,
            original_uci,
            detector_fact.get("winning_reply_uci"),
        )
        best_effect = _move_effect(board, focus_uci)
        original = _legal_move(board, original_uci)
        # "Even when a move gives check" was said after ...Qe5, which gives
        # none (report_2026-12-14, item 7). Only a checking move earns it.
        gave_check = original is not None and board.gives_check(original)
        return (
            f"The original move {original_san} put the {piece} on {square}, "
            f"where {reply_san} could take it. {best_effect} It avoids "
            f"putting the {piece} on that unsafe square.",
            ("Even when a move gives check, look" if gave_check else "Before you move, look")
            + " at the square where your piece lands and calculate every way "
            "the opponent can capture it.",
        )
    if concept == "piece_safety.trapped_piece":
        piece, square = fact.get("piece"), fact.get("square")
        return (
            f"After the original move, every immediate move by the {piece} on {square} still loses material in the capture sequence we can see. {best_san} avoids that problem.",
            "Before placing a piece near the edge, count its safe escape squares after the opponent replies.",
        )
    if concept.startswith("tactic.") and "fork" in concept:
        piece = fact.get("forking_piece") or "piece"
        square = fact.get("fork_square") or "its square"
        targets = ", ".join(str(item) for item in (fact.get("targets") or ()))
        return (
            f"{best_san} puts your {piece} on {square}, attacking the pieces "
            f"on {targets} at the same time.",
            "Before choosing a move, scan every legal check and capture for one "
            "move that attacks more than one piece.",
        )
    if concept in {"tactic.pin", "tactic.skewer"}:
        kind = str(fact.get("kind") or concept.rsplit(".", 1)[-1])
        attacker = fact.get("attacker_piece") or "piece"
        attacker_square = fact.get("attacker_square") or "its square"
        front_piece = fact.get("front_piece") or "piece"
        rear_piece = fact.get("rear_piece") or "piece"
        front, rear = fact.get("front_square"), fact.get("rear_square")
        pre_existing = fact.get("creation_mode") == "existing"
        if fact.get("creation_mode") == "discovered":
            lead = (
                f"{best_san} clears a line for your {attacker} on "
                f"{attacker_square}, lining it up with"
            )
        else:
            # A direct alignment moves the attacker itself, so SAN already
            # names both the piece and the square it landed on. Repeating
            # them ("Bb5 puts your bishop on b5") adds nothing; lead with
            # what the move DID instead.
            lead = f"{best_san} lines your {attacker} up with"
        if pre_existing:
            # The alignment was already on the board, so neither lead above
            # is true -- the move did not create or uncover anything. Saying
            # it did is why pre-existing alignments were refused by the proof
            # until 2026-09-22: 344 of 1000 Lichess pin puzzles, the largest
            # block of missing recall, held back by a caption rather than by
            # the chess. What is true is that the move USES a line that is
            # already there, and that is the better lesson anyway -- a 1200
            # does not need to be told a line was created, they need to
            # notice the one already in front of them.
            if kind == "pin" and str(rear_piece).lower() == "king":
                # Absolute pin only. The front piece is pinned to the KING, so
                # moving it is illegal -- "cannot move" is literally true.
                why = (
                    f"Your {attacker} on {attacker_square} is already holding "
                    f"the {front_piece} on {front} in place, because the "
                    f"king on {rear} is behind it. {best_san} works "
                    f"because that {front_piece} is not allowed to move."
                )
                remember = (
                    "Before you calculate, look for an enemy piece stuck in "
                    "front of its own king. It is not allowed to move, so it "
                    "cannot defend and it cannot take back."
                )
            elif kind == "pin":
                # RELATIVE pin: the rear piece is not the king, so the front
                # piece may legally move -- it just costs its owner the piece
                # behind it. Saying "cannot move" here is simply false, and
                # 1 in 8 of the pre-existing fires are this shape.
                why = (
                    f"Your {attacker} on {attacker_square} already aims at "
                    f"the {front_piece} on {front}, with the {rear_piece} on "
                    f"{rear} behind it. {best_san} works because moving that "
                    f"{front_piece} would give up the {rear_piece}."
                )
                remember = (
                    "When an enemy piece stands in front of something more "
                    "valuable, it can still move -- but it will not want to. "
                    "Treat it as a defender that cannot afford to leave."
                )
            else:
                why = (
                    f"Your {attacker} on {attacker_square} is already aimed "
                    f"at the {front_piece} on {front}, with the {rear_piece} "
                    f"on {rear} behind it on the same line. {best_san} works "
                    f"because once the {front_piece} moves, the {rear_piece} "
                    f"is left there for you."
                )
                remember = (
                    "Look for lines you already control where two enemy "
                    "pieces stand one behind the other. You do not need to "
                    "build the line, only to make the front piece move."
                )
        elif kind == "pin":
            why = (
                f"{lead} the {front_piece} on {front} and the {rear_piece} "
                f"on {rear}. If the {front_piece} moves, the {rear_piece} "
                f"on {rear} is exposed behind it."
            )
            remember = (
                "When one piece shields something more valuable, check every "
                "rook, bishop and queen line through both pieces."
            )
        else:
            why = (
                f"{lead} the {front_piece} on {front} and the {rear_piece} "
                f"on {rear}. When the {front_piece} moves off that line, the "
                f"{rear_piece} on {rear} is left available to your {attacker}."
            )
            remember = (
                "When a valuable piece stands in front of another piece, look "
                "along that line for what becomes available after the front "
                "piece moves."
            )
        return why, remember
    if concept == "tactic.discovered_attack":
        sentence = _discovery_on_this_move(board, focus_uci, fact)
        return (
            sentence or _move_effect(board, focus_uci),
            "Whenever one of your pieces moves, re-scan the rook, bishop and queen lines it opens.",
        )
    if concept == "tactic.removal_of_defender":
        defender, defender_square = fact.get("defender_piece"), fact.get("defender_square")
        target, target_square = fact.get("target_piece"), fact.get("target_square")
        return (
            f"{best_san} removes the {defender} on {defender_square}, the only guard of the {target} on {target_square}.",
            "Before attacking a piece, identify its last defender; removing that guard may make the target fall.",
        )
    if concept == "tactic.free_piece":
        piece, square = fact.get("captured_piece"), fact.get("captured_square")
        return (
            f"{best_san} takes the {piece} on {square}, and the opponent has no legal recapture.",
            "Before choosing a plan, scan every legal capture and count the recaptures.",
        )
    if concept == "tactic.back_rank_mate":
        piece, square, king = fact.get("mating_piece"), fact.get("mating_square"), fact.get("king_square")
        return (
            f"{best_san} puts the {piece} on {square} with mate; the king on {king} has no legal escape.",
            "Before any quiet move, examine every legal check and count the king's escape squares.",
        )
    if concept in {"tactic.forced_mate", "tactic.missed_mate", "tactic.mate_in_one"}:
        mating_piece = fact.get("mating_piece")
        mating_square = fact.get("mating_square")
        mating_san = fact.get("mating_move_san")
        king_square = fact.get("king_square")
        if (
            fact.get("claim_strength") == "mate_in_one"
            and mating_piece
            and mating_square
            and king_square
            and fact.get("terminal_legal_replies") == 0
        ):
            # For mate in one the displayed move IS the mating move, so its
            # SAN already carries the piece, the destination square and the
            # "#" marker. Restating them is the shape this file forbids ~70
            # lines above, and it reads worse than the generic _move_effect
            # sentence it would replace. Say what the move DOES; the
            # authorized facts still gate whether this branch is reached.
            return (
                f"{best_san} gives checkmate: the king on {king_square} "
                "has no legal reply.",
                "Before choosing a move, examine every legal check and count "
                "the king's escape squares.",
            )
        # Longer lines: the proof establishes that ONE stored line replays
        # legally to mate. It never enumerates the opponent's alternatives,
        # so the caption must not read as "this mate is forced" -- on real
        # stored rows the opponent has a choice about half the time. Show
        # the moves, and say plainly that other defences exist.
        replayed_san = fact.get("replayed_san")
        line = (
            " ".join(str(token) for token in replayed_san)
            if isinstance(replayed_san, (list, tuple)) and replayed_san
            else ""
        )
        if (
            line
            and mating_piece
            and mating_square
            and king_square
            and fact.get("terminal_legal_replies") == 0
        ):
            # The stored line already opens with best_san, so naming it
            # again ahead of the line would just repeat it.
            return (
                f"One line: {line}. At the end the king on "
                f"{king_square} has no legal reply. The opponent can "
                "defend differently, so check their other tries too.",
                "Before choosing a move, examine every legal check, capture "
                "and direct threat.",
            )
        return (
            f"{best_san} starts a line that ends in checkmate. The opponent "
            "can defend differently, so check their other tries too.",
            "Before choosing a move, examine every legal check, capture and "
            "direct threat.",
        )
    return (
        _move_effect(board, focus_uci),
        "Before you commit, calculate the opponent's strongest legal reply.",
    )


def build_verified_puzzle_feedback(
    puzzle: Mapping[str, Any],
    played_uci: str,
    *,
    correct: bool,
    primary_uci: Optional[str] = None,
    revealed: bool = False,
) -> Dict[str, str]:
    """Return a concrete WHY plus a reusable habit from frozen evidence."""
    admission = puzzle.get("verified_admission") or {}
    board = chess.Board(str(puzzle.get("fen")))
    primary = str(primary_uci or puzzle.get("best_move_uci") or "")
    focus = played_uci if correct else primary
    alternative = bool(correct and primary and played_uci != primary)
    played_san = _san(board, played_uci)
    focus_san = _san(board, focus)
    status = str(admission.get("status") or "generic")

    if status == "specific":
        why, remember = _specific_context(
            board, admission, focus, correct=correct, alternative=alternative
        )
    elif (
        status == "broad"
        and admission.get("caption_concept_id")
        and admission.get("quality_id")
        and is_authorized(
            str(admission["quality_id"]), QualitySurface.CAPTION
        )
    ):
        caption_admission = dict(admission)
        caption_admission["concept_id"] = admission["caption_concept_id"]
        why, remember = _specific_context(
            board,
            caption_admission,
            focus,
            correct=correct,
            alternative=alternative,
        )
    else:
        why = _move_effect(board, focus)
        remember = "Before you commit, calculate the opponent's strongest legal reply."

    if revealed:
        lead = f"Here is the idea: {focus_san}."
        behavior = "Replay the position once without the arrow and name the opponent's strongest reply before moving."
    elif correct:
        lead = f"Yes — {played_san}."
        behavior = "Name the board clue you used, then look for the same clue in your next game."
    else:
        lead = f"Not this time. The move to compare with yours is {focus_san}."
        behavior = "Try the position again and say the opponent's strongest reply before moving."
    if puzzle.get("source") == "your_game":
        lead = f"This came from your own game. {lead}"
    return {
        "feedback": f"{lead} {why} {remember}".strip(),
        "why": why,
        "remember": remember,
        "behavior": behavior,
        "source": "verified_deterministic",
    }


_LEFT_CHECK_ORDER = (chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT)


def piece_left_to_be_won(board: chess.Board, move: chess.Move) -> Optional[tuple]:
    """After `move`, the most valuable piece of the mover's that the opponent
    can win, as (piece name, square name), or None when none can be.

    Every piece left on the board, not only the one moved: after ...a6 the
    queen on d6 was still attacked by Nb5, and the drill said a6 left nothing
    to be won (tester, 14 Dec). Same exact-exchange count and floor as the
    destination detector, so the two never disagree about one square."""
    from services.destination_safety_detector import SEE_FLOOR_CP, _exact_exchange_gain

    mover = board.turn
    after = board.copy(stack=False)
    after.push(move)
    for piece_type in _LEFT_CHECK_ORDER:
        for square in sorted(after.pieces(piece_type, mover)):
            if _exact_exchange_gain(after, square) >= SEE_FLOOR_CP:
                return chess.piece_name(piece_type), chess.square_name(square)
    return None


def build_verified_puzzle_retry_feedback(
    puzzle: Mapping[str, Any],
    played_uci: str,
    *,
    primary_uci: Optional[str] = None,
    answer_is_better: bool = True,
) -> Dict[str, str]:
    """Coach one unsuccessful try without leaking the frozen answer.

    `answer_is_better` is False when no engine measured the two moves: then
    nothing here may say a stronger move exists.

    A concept drill has two independent truths: whether the learner found the
    stored continuation, and whether their move repeated the named mistake.
    This function reports the latter and gives a board clue for another try.
    """
    admission = puzzle.get("verified_admission") or {}
    board = chess.Board(str(puzzle.get("fen")))
    primary = str(primary_uci or puzzle.get("best_move_uci") or "")
    move = _legal_move(board, played_uci)
    played_san = board.san(move) if move else str(played_uci or "That move")
    concept = str(admission.get("concept_id") or "")
    concept_result = "unmeasured"

    if concept == "piece_safety.destination_safety_exact" and move is not None:
        from services.destination_safety_detector import (
            grade_destination_safety_candidate,
        )

        concept_grade = grade_destination_safety_candidate(board.fen(), move.uci())
        concept_result = str(concept_grade.get("status") or "unmeasured")
        piece = str(concept_grade.get("moved_piece") or "piece")
        destination = str(concept_grade.get("destination") or "its destination")
        left = piece_left_to_be_won(board, move) if concept_result != "fail" else None
        if left:
            # A piece left behind can be won: never call the move safe.
            why = (
                f"After {played_san}, your {left[0]} on {left[1]} can still be won. "
                "Look at every piece the opponent attacks, not only the one you move."
            )
        elif concept_result == "pass":
            why = (
                f"{played_san} keeps your {piece} safe on {destination}, so your "
                "piece-safety check was sound. "
                + ("There is still a stronger move in this position."
                   if answer_is_better else
                   "This position is built around a different move.")
            )
        elif concept_result == "fail":
            why = (
                f"After {played_san}, your {piece} on {destination} can be won. "
                "That repeats the exact mistake this drill is helping you stop."
            )
        else:
            # Said only after piece_left_to_be_won found nothing.
            why = (
                f"{played_san} does not leave a piece on a square where it "
                "can be won, but it is not the continuation this position is "
                "built to teach."
            )
        remember = (
            f"{_non_answer_hint(board, primary)} Then check whether the piece "
            "you move can be taken on its new square."
        )
    else:
        why = f"{played_san} is not the verified continuation for this position."
        remember = _non_answer_hint(board, primary)

    return {
        "feedback": f"{why} {remember}".strip(),
        "why": why,
        "remember": remember,
        "behavior": "Try the position again before asking to see the answer.",
        "concept_result": concept_result,
        "source": "verified_deterministic_retry",
    }
