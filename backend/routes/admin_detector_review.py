"""Read what a detector would actually say, and rule on it.

Every detector here lands in shadow by default — `_UNKNOWN` grades an
unregistered id SHADOW with "No reviewed promotion packet; unknown IDs fail
closed". That default is right for a live product and wrong for this one.
ChessGuru is not launched. A wrong claim costs one review cycle; silence costs
the review cycle itself, and 47 of 48 registered detectors have been mute
long enough that nobody remembers what they would say.

So this serves the claims. One at a time, rendered exactly as a player would
read them, with the position and the detector's own evidence beside them. A
verdict is true / false / unsure, and it is Mohit's, not a model's.

Two things it deliberately is NOT:

- not a promotion. Verdicts accumulate into the precision figure a promotion
  packet needs, but `detector_quality` remains the only authority on what may
  reach a player, and nothing here writes to it.
- not a sample of the detector's own choosing. Fires are drawn in corpus
  order and skipped once ruled, so the easy ones cannot float to the top.

Follows the geometry-gaps queue (`/admin/geometry-gaps/next` + POST +
`/results`) rather than inventing a fourth review shape.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import chess

from services.caption_facts import PIECE_VALUE_CP
from services.severity import MATE_SENTINEL_CP, classify_severity
from fastapi import APIRouter, Body, Depends, HTTPException, Query

from routes.admin import require_admin
from routes.auth import User

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Admin"])
db = None

VERDICTS = {"true", "false", "unsure"}
COLLECTION = "detector_claim_rulings"

# How many analyses to walk before giving up on finding an unjudged fire.
#
# This was 900 while the loop did a database round trip per analysis. With the
# game context preloaded the walk is CPU-bound, so it can cover the whole
# corpus (15,807 analyses today). 900 was why the page told Mohit "done" on
# allowed_mate and fork at 36 and 32 rulings: it had run out of the window,
# not out of claims, and the empty state could not tell him which.
SCAN_LIMIT = 20000

# A motif claim says "it wins material". That has to mean piece-scale, not a
# pawn left over after trading a bishop for a knight. Measured across the live
# claim set before choosing it -- see the note at the gate.
WINNABLE_CP = 200


def set_db(database):
    global db
    db = database


# ─── The claim producers ────────────────────────────────────────────────
#
# One per detector. Each takes a single stored move (plus the game's colour
# and the analysis, for the two detectors that need wider context) and returns
# either None or (claim_sentence, evidence_dict).
#
# They are deliberately thin adapters over the real detectors rather than
# reimplementations. A review that judged a copy of a detector would certify
# the copy, and the grade would be attached to code no player ever runs.


def _orientation_and_arrow(fen, san):
    """What the reviewer needs to SEE, worked out once, on the server.

    The card was unreadable without these: no indication of whose move it is,
    and no indication of where the move being claimed actually goes. Mohit,
    looking at the first build: "this is not very clear to understand the
    purpose of this page."

    Returns (side_to_move, [from_sq, to_sq]) with the move in UCI squares, or
    (side, None) when the move cannot be parsed in this position.
    """
    import chess

    try:
        board = chess.Board(str(fen or ""))
    except (ValueError, AssertionError):
        return ("white", None)
    side = "white" if board.turn == chess.WHITE else "black"
    if not san:
        return (side, None)
    try:
        move = board.parse_san(str(san))
    except (ValueError, chess.InvalidMoveError, chess.IllegalMoveError,
            chess.AmbiguousMoveError):
        return (side, None)
    return (side, [chess.square_name(move.from_square),
                   chess.square_name(move.to_square)])


# ─── How sure is the BOARD, on its own? ─────────────────────────────────
#
# Mohit, after ruling 91 cards: "please only show me positions which you're
# not sure about, there is no point showing me what you already know are true,
# that's not my job."
#
# He is right, and the queue was built backwards. The gates above can settle a
# claim mechanically -- is the target winnable, does the line reach mate, can
# the piece legally be taken -- and then the page spent his afternoon on the
# ones the gates were MOST certain of.
#
# So each claim carries a confidence, and the queue serves the least certain
# first. What this is NOT: auto-approval. A low-confidence claim is where his
# judgement adds something the board cannot supply; a high-confidence one is
# still only board-verified, and the threshold lock is explicit that board
# verification alone does not promote a detector. It reorders. It never rules.
#
# The lock's own sampling rule is about stopping a detector flattering itself
# by floating EASY cases to the top. This does the opposite, which can only
# lower a measured precision, never raise it.

CONFIDENCE_CERTAIN = "certain"      # the board settles it; low review value
CONFIDENCE_LIKELY = "likely"        # settled, but near a boundary
CONFIDENCE_UNCERTAIN = "uncertain"  # the board cannot answer the real question

# How many stored claims to rank over before cutting to the page size. Every
# detector's whole built set is well under this (largest is allowed_mate at
# 1,912), and these are small documents, so in practice this ranks everything.
CLAIM_POOL_CAP = 5000


BULK_BUILD_LIMIT = 200


def _live_pool_size(limit: int) -> int:
    """Collect more than we serve, so the confidence ranking has a choice.

    The live scan stops at the first `limit` fires and sorts those. On the
    /next endpoint, which asks for limit=1, that makes the sort a literal
    no-op on a one-element list -- the reviewer gets the first fire in cursor
    order, every time.

    Bulk builds (scripts/build_detector_claims.py asks for thousands) are
    left alone: they want every claim, not a ranked screenful, and widening
    their pool only makes an already-slow scan slower for no gain.
    """
    limit = int(limit)
    if limit >= BULK_BUILD_LIMIT:
        return limit
    return max(limit * 10, 60)


_CONFIDENCE_RANK = {
    CONFIDENCE_UNCERTAIN: 0,
    CONFIDENCE_LIKELY: 1,
    CONFIDENCE_CERTAIN: 2,
}


def _motif_confidence(names, probe, after, mover, best_gain):
    """Certain when the win is unambiguous; uncertain when it is a judgement.

    A target nobody defends, taken for 400cp or more, is not a question worth
    a person's time. A defended target won by 200 after a trade is exactly the
    shape Mohit kept marking unsure, and it is where the real question lives:
    is this the lesson, or just a true sentence?
    """
    import chess as _chess

    undefended = 0
    for name in names:
        try:
            sq = _chess.parse_square(str(name))
        except (ValueError, TypeError):
            continue
        if not after.attackers(not mover, sq):
            undefended += 1
    if best_gain is None:
        return CONFIDENCE_UNCERTAIN
    if undefended and best_gain >= 400:
        return CONFIDENCE_CERTAIN
    if best_gain >= 300:
        return CONFIDENCE_LIKELY
    return CONFIDENCE_UNCERTAIN


def _allowed_mate_caption(move, evidence, colour):
    """Say what the threat WAS and what would have met it, not just the finish.

    "dxc5 allows mate in one. The finish is Qxh2#." is a true sentence that
    teaches nothing -- Mohit, 2026-09-19: "how you should have saved it, or
    something better, coachable."

    The teachable fact is in the data already: on 3 of 4 sampled cards the
    mating piece was ALREADY aiming at the mating square before the move was
    played. That is not "you allowed mate", it is "the threat was standing
    there and you looked somewhere else" -- which is a habit a player can fix.

    Every clause below is checked on the board: which piece mates, from where,
    whether it was aiming there beforehand, whether the best move defends that
    square, moves the king, or blocks the line.
    """
    line = list(evidence.get("mating_line") or [])
    fen_after, fen_before = evidence.get("fen_after"), evidence.get("fen_before")
    played, best = evidence.get("played_san"), move.get("best_move")
    if not line or not fen_after or not fen_before or not played:
        return None
    # The MATING move is the last one in the line, not the first. A line like
    # "Bb7 Nxd4 Qh1#" is a mate in three, and describing Bb7 as the mate
    # reported the wrong piece on the wrong square -- caught by reading the
    # rendered cards rather than the code.
    try:
        after = chess.Board(str(fen_after))
        before = chess.Board(str(fen_before))
        board = after.copy(stack=False)
        mating = None
        for index, san in enumerate(line):
            mv = board.parse_san(str(san))
            if index == len(line) - 1 or board.gives_check(mv):
                probe = board.copy(stack=False)
                probe.push(mv)
                if probe.is_checkmate():
                    mating = mv
                    mating_board = board.copy(stack=False)
                    break
            board.push(mv)
        if mating is None:
            return None
    except Exception:  # noqa: BLE001
        return None
    piece = mating_board.piece_at(mating.from_square)
    if piece is None:
        return None
    plies = len(line)
    mate_sq = chess.square_name(mating.to_square)
    from_sq = chess.square_name(mating.from_square)
    # A pawn that mates by promoting is not a pawn on that square -- "f1=Q#
    # finishing with their pawn on f1" describes a piece that no longer exists
    # by the time it gives mate.
    piece_word = chess.piece_name(mating.promotion if mating.promotion
                                  else piece.piece_type)

    # Was the threat already standing before the move? Only meaningful for a
    # mate in one -- in a longer line the mating piece may not even be there
    # yet when the move is played.
    standing = (plies == 1
                and before.piece_at(mating.from_square) is not None
                and mating.to_square in before.attacks(mating.from_square))

    # A mate is rarely one piece. Mohit, 2026-09-19, on dxc5 / Qxh2#: "Queen
    # and knight are attacking and your king gets checkmated" -- the caption
    # named only the queen, and the knight on g4 is why Kxh2 is illegal. Name
    # everything of theirs that bears on the mating square, because the PAIR
    # is the pattern a player can learn to spot; the queen alone is not.
    mated = mating_board.copy(stack=False)
    mated.push(mating)
    supporters = []
    for sq in mated.attackers(piece.color, mating.to_square):
        if sq == mating.to_square:
            continue
        sup = mated.piece_at(sq)
        if sup is None or sup.piece_type == chess.KING:
            continue
        supporters.append((chess.piece_name(sup.piece_type), chess.square_name(sq)))
    supporters.sort()

    mate_word = "mate in one" if plies <= 1 else f"mate in {(plies + 1) // 2}"

    # "beside your king" has to be TRUE, not decorative. A back-rank mate --
    # Qc8# with the king on e8 -- is two files away, and the caption claimed
    # it was adjacent. Found by reading rendered cards, not the code.
    mated_king = mated.king(not piece.color)
    adjacent = (mated_king is not None
                and chess.square_distance(mated_king, mating.to_square) <= 1)
    beside = ", next to your king" if adjacent else ""
    named_pair = False

    # Mohit, 2026-09-19: "don't tell something the board is already showing,
    # that's the purpose of captions." The pieces, their squares and the lines
    # they point down are DRAWN (extra_arrows in _produce_allowed_mate).
    # Naming them again in words spends the reader's attention on the one
    # thing they can already see. What the board cannot show is that it is
    # mate, why the save works, and the habit -- so that is what is left.
    ring = _escape_ring(evidence)
    try:
        played_mv_obj = before.parse_san(str(played))
    except Exception:  # noqa: BLE001
        played_mv_obj = None

    # "Give your king air" is only advice for a king that has ALREADY castled.
    # On a card where the king is still on e8 with the queen and bishop hitting
    # f7, the lesson is CASTLE, and telling the player to make luft is teaching
    # them the wrong habit. Caught by reading the rendered corpus.
    home_rank = 0 if mated_king is not None and not piece.color else 7
    on_home_rank = (mated_king is not None
                    and chess.square_rank(mated_king) == home_rank)
    king_file = chess.square_file(mated_king) if mated_king is not None else 4
    castled = on_home_rank and king_file in (1, 2, 6, 7)
    uncastled_centre = on_home_rank and king_file in (3, 4)

    boxed_in = bool(ring and len(ring["own"]) >= 2 and castled)
    centre_king = bool(uncastled_centre and supporters)

    if centre_king:
        named_pair = True
        threat = (f"Your king was still in the middle when you played "
                  f"{played}, with two of their pieces already aimed at "
                  f"{mate_sq} -- {mate_word}.")
    elif boxed_in:
        # The real lesson. Two attackers converging is only mate because the
        # king had nowhere to run -- and here his OWN pieces took the exits.
        # The circles say which squares; the words say whose fault they were.
        named_pair = True
        threat = (f"Your king had nowhere to go -- your own pieces were "
                  f"sitting on {len(ring['own'])} of the squares it needed. "
                  f"That is why {played} was {mate_word}.")
    elif standing and supporters:
        named_pair = True
        threat = (f"Two of their pieces were already aimed at {mate_sq} when "
                  f"you played {played} -- {mate_word}.")
    elif standing:
        threat = (f"Their {piece_word} was already aiming at {mate_sq} when "
                  f"you played {played} -- {mate_word}.")
    elif plies == 1:
        threat = (f"{played} lets their {piece_word} reach {mate_sq}{beside} "
                  f"-- {mate_word}.")
    else:
        threat = f"{played} runs into {mate_word}, ending on {mate_sq}."

    # What the save DOES, established rather than asserted. The old version
    # said "h3 covers h2 instead" because attackers(h2) was non-empty -- but
    # that was the KING, which already covered it. h3 works by blocking the
    # file. Each branch below is a distinct, checkable mechanism, tried in the
    # order a player would think of them.
    save = ""
    if best:
        try:
            probe = before.copy(stack=False)
            best_mv = probe.parse_san(str(best))
            moved = probe.piece_at(best_mv.from_square)
            defenders_before = len(before.attackers(before.turn, mating.to_square))
            # is_castling() must be asked of the board BEFORE the push, or it
            # is always False and every castle reads as an ordinary king step.
            best_is_castle = probe.is_castling(best_mv)
            probe.push(best_mv)

            ray = set()
            if plies == 1:
                try:
                    ray = set(chess.SquareSet.between(mating.from_square,
                                                      mating.to_square))
                except Exception:  # noqa: BLE001
                    ray = set()

            if moved is not None and moved.piece_type == chess.KING:
                # NOT "off that square" -- the king is never standing on the
                # square it gets mated on. It is mated NEXT to it.
                save = (f"{best} tucks your king away from it."
                        if best_is_castle
                        else f"{best} steps your king out of it.")
            elif best_mv.to_square == mating.from_square:
                save = f"{best} takes the {piece_word} before it gets there."
            elif best_mv.to_square in ray:
                line_word = "file"
                if chess.square_file(mating.from_square) != chess.square_file(mating.to_square):
                    line_word = ("rank" if chess.square_rank(mating.from_square)
                                 == chess.square_rank(mating.to_square) else "diagonal")
                save = (f"{best} blocks the {line_word}, so the {piece_word} "
                        f"can never reach {mate_sq}.")
            elif any(best_mv.to_square == sq for _, sq in
                     [(w, chess.parse_square(q)) for w, q in supporters]):
                save = f"{best} takes the piece that was guarding {mate_sq}."
            elif len(probe.attackers(before.turn, mating.to_square)) > defenders_before:
                save = f"{best} puts another defender on {mate_sq}."
            else:
                save = f"{best} was the move."
        except Exception:  # noqa: BLE001
            save = f"{best} was the move."

    # Mohit, 2026-09-19: "caption should only and only provide teaching ...
    # principles that you don't forget." Everything positional is drawn -- the
    # attackers in yellow, the squares the king cannot use as red circles, the
    # save in green. What is left for words is the rule, plus the shortest
    # possible link saying which habit it is about.
    # The lesson AND its words both come from services/mate_lesson, which the
    # player-facing caption path reads too. This route used to decide both,
    # which is why back-rank captions Mohit had approved never showed up on a
    # game review: two caption paths describing one position.
    from services.mate_lesson import (escape_square_note, lesson_text,
                                      mate_lesson_id)

    _att = [mating.from_square] + [chess.parse_square(q) for _, q in supporters]
    lesson = mate_lesson_id(
        before,
        played_mv_obj,
        mated_board=mated,
        mating_move=mating,
        mated_king=mated_king,
        mated_king_color=(not piece.color),
        attacker_squares=_att,
        own_blocked_escapes=len((ring or {}).get("own") or []),
        king_is_castled=castled,
        king_in_centre=uncastled_centre,
        attackers_were_standing=standing,
        has_supporters=bool(supporters),
        mate_info=move.get("mate_info"),
    )
    rule = lesson_text(lesson) or ""
    # The only fact worth a word: that it is mate, and in how many. Which
    # pieces, which squares, which exits were shut -- all drawn.
    #
    # Plus the count Mohit asked for twice. The old fallback here was
    # `caption = rule`, which drops whatever was added most recently -- the
    # same trap that ate the discovered-attack principle this morning. So the
    # note sheds its habit clause before it sheds itself.
    note = escape_square_note(before)
    candidates = [f"That was {mate_word}. {rule}"]
    if note:
        candidates = [f"That was {mate_word}. {note[0]} {rule}",
                      f"That was {mate_word}. {note[1]} {rule}",
                      f"{note[1]} {rule}",
                      f"That was {mate_word}. {rule}"]
    for caption in candidates:
        if len(caption.split()) <= 60:
            return caption
    return rule


def _escape_ring(evidence):
    """Which squares the mated king could not use, and why.

    Mohit, 2026-09-19: "mate is when the king has no escape square, right?"
    The card was drawing the two attackers converging and never the thing that
    actually makes it mate -- that the king has nowhere to go. On his dxc5 /
    Qxh2# card THREE of the five squares are blocked by White's own rook and
    pawns; the queen only had to touch h2.

    Uses services.escape_squares_service, which already owns this calculation
    for the escape-squares quiz. Not reimplemented here.
    """
    try:
        from services.escape_squares_service import count_king_escape_squares
        board = chess.Board(str(evidence.get("fen_after") or ""))
        for san in list(evidence.get("mating_line") or []):
            mv = board.parse_san(str(san))
            probe = board.copy(stack=False)
            probe.push(mv)
            if probe.is_checkmate():
                loser = "white" if probe.turn == chess.WHITE else "black"
                info = count_king_escape_squares(probe.fen(), loser)
                blocked = list(info.get("blocked_squares") or [])
                return {
                    "squares": [b["square"] for b in blocked],
                    "own": [b["square"] for b in blocked
                            if b.get("reason") == "own_piece"],
                    "covered": [b["square"] for b in blocked
                                if b.get("reason") != "own_piece"],
                }
            board.push(mv)
    except Exception:  # noqa: BLE001
        return None
    return None


def _mate_arrows(evidence):
    """Draw every piece of theirs that bears on the mating square.

    This is the geometry the caption used to spend thirty words listing. The
    card drew only the move played, so the mate itself -- the thing the card
    is about -- was invisible, and the words had to carry it. Drawn, they do
    not.
    """
    arrows = []
    try:
        board = chess.Board(str(evidence.get("fen_after") or ""))
        for san in list(evidence.get("mating_line") or []):
            mv = board.parse_san(str(san))
            probe = board.copy(stack=False)
            probe.push(mv)
            if probe.is_checkmate():
                mover = board.turn
                sq = mv.to_square
                arrows.append([chess.square_name(mv.from_square),
                               chess.square_name(sq), "yellow"])
                for att in probe.attackers(mover, sq):
                    if att == sq:
                        continue
                    pc = probe.piece_at(att)
                    if pc is None or pc.piece_type == chess.KING:
                        continue
                    arrows.append([chess.square_name(att),
                                   chess.square_name(sq), "yellow"])
                break
            board.push(mv)
    except Exception:  # noqa: BLE001
        return []
    return arrows


def _produce_allowed_mate(move, colour, analysis):
    from services.allowed_mate_detector import detect_allowed_mate, render_claim

    evidence = detect_allowed_mate(move, colour)
    if not evidence:
        return None
    fen = evidence.get("fen_before")
    side, arrow = _orientation_and_arrow(fen, evidence.get("played_san"))
    evidence = dict(evidence)
    from services.allowed_mate_detector import _plies_to_mate

    # Certain when the stored line actually reaches checkmate on the board.
    # A truncated line is not evidence of safety -- it is a question.
    _proved = _plies_to_mate(str(evidence.get("fen_after") or ""),
                             list(evidence.get("mating_line") or []))
    evidence.update({
        "confidence": CONFIDENCE_CERTAIN if _proved else CONFIDENCE_UNCERTAIN,
        "review_fen": fen, "side_to_move": side, "arrow": arrow,
        "arrow_is": "the move played",
        "extra_arrows": _mate_arrows(evidence)[:4],
        "extra_arrows_is": "what is aiming at the mating square",
        "highlight": ((_escape_ring(evidence) or {}).get("squares") or [])[:8],
        "highlight_is": "every square the king cannot use",
        "line_fen": fen,
        # The mate IS the punishment line, so it steps like any other.
        "pv_after_played": list(evidence.get("mating_line") or [])[:8],
        "best_move": move.get("best_move"),
        "pv_after_best": list(move.get("pv_after_best") or [])[:8],
    })
    coachable = _allowed_mate_caption(move, evidence, colour)
    return (coachable or render_claim(evidence), evidence)


def _produce_simple_hang(move, colour, analysis):
    """`played_hangs_detector` -- 96.9% documented on 260 reviewed fires.

    The closest thing we have to a promotable detector, and the one whose
    review is most worth Mohit's time.
    """
    import chess

    from services.played_hangs_detector import clause_for, detect_played_hangs

    fen = move.get("fen_before")
    uci = move.get("move_uci")
    if not fen or not uci:
        return None
    try:
        board = chess.Board(fen)
        played = chess.Move.from_uci(uci)
        if played not in board.legal_moves:
            return None
    except (ValueError, AssertionError):
        return None
    hang = detect_played_hangs(
        board, played, move.get("cp_loss"),
        mate_in_play=bool(move.get("mate_info")))
    if not hang:
        return None
    # Position says hanging; what actually happened next is the other half.
    # They disagree on a quarter of cases, and that disagreement is the only
    # interesting question here -- everything else the board already settled.
    confidence = CONFIDENCE_CERTAIN
    try:
        from services.legal_exchange_verifier import independent_exchange_gain

        sq = chess.parse_square(str(hang.get("square")))
        after_board = chess.Board(str(move.get("fen_after") or ""))
        gain = independent_exchange_gain(after_board, sq)
        lost_next = 0
        replay = chess.Board(str(move.get("fen_after") or ""))
        for san in list(move.get("pv_after_played") or [])[:4]:
            nxt = replay.parse_san(str(san))
            cap = replay.piece_at(nxt.to_square)
            if cap is not None and cap.color == board.turn:
                lost_next += 1
            replay.push(nxt)
        # Does the opponent's OWN continuation actually take the piece?
        #
        # Mohit's d6 card: SEE on the square says +300, and the engine's
        # fourth-choice Qxd6 scores +14 against Rb1 at +112, because Qxd6 is
        # answered by Qxa1 on the far side of the board. A piece you can take
        # but should not is not hanging, and no square-level test can see the
        # refutation.
        #
        # Measured on 506 fires: the opponent takes it immediately in 74.7%,
        # never in 19.8%, later in 5.5%. "Never" is NOT proof the claim is
        # false -- they may simply have something better -- so this does not
        # suppress. It routes the claim to a person, which is what confidence
        # is for.
        takes_it = None
        try:
            probe = chess.Board(str(move.get("fen_after") or ""))
            for index, san in enumerate(list(move.get("pv_after_played") or [])[:4]):
                nxt = probe.parse_san(str(san))
                if nxt.to_square == sq and probe.is_capture(nxt):
                    takes_it = index + 1
                    break
                probe.push(nxt)
        except Exception:  # noqa: BLE001
            takes_it = None

        if takes_it == 1 and gain >= 300:
            confidence = CONFIDENCE_CERTAIN
        elif takes_it is None and move.get("pv_after_played"):
            # They had the chance and passed. Worth a human look.
            confidence = CONFIDENCE_UNCERTAIN
        elif not lost_next:
            confidence = CONFIDENCE_UNCERTAIN   # says hanging, nothing was lost
        else:
            confidence = CONFIDENCE_LIKELY
    except Exception:  # noqa: BLE001
        confidence = CONFIDENCE_UNCERTAIN

    return (
        f"After {move.get('move')}, {clause_for(hang)}.",
        {"fen_before": fen, "fen_after": move.get("fen_after"),
         # The claim is "after X your piece hangs", so show the position it
         # hangs in.
         "review_fen": move.get("fen_after") or fen,
         # Both lines, so the reviewer can step the mistake forward AND see
         # what the engine wanted -- the /admin/geometry-gaps shape.
         "line_fen": fen,
         "played_san": move.get("move"),
         "best_move": move.get("best_move"),
         "pv_after_played": list(move.get("pv_after_played") or [])[:8],
         "pv_after_best": list(move.get("pv_after_best") or [])[:8],
         "move_number": move.get("move_number"),
         "cp_loss": move.get("cp_loss"), "hung_piece": hang.get("piece"),
         "hung_square": hang.get("square"),
         "confidence": confidence,
         "side_to_move": "white" if board.turn == chess.WHITE else "black",
         "highlight": [hang.get("square")],
         "highlight_is": "the piece said to be hanging",
         "defender_moved_away": not hang.get("moved_piece")},
    )


def _discovered_attack_caption(board, best_move, facts, played=None):
    """Teach the attack, not the position, and never the defence.

    Mohit, killing my previous version outright: "it is an attack and you are
    sounding like a defence, even if my knight was not in attack, it was
    still the best move, because it gives me an opportunity to create a
    discovered attack."

    He is right and the error was causal, not verbal. I had measured that in
    47% of these positions the piece that must move was already under attack,
    and turned that into the reason -- "your move was about saving it". It is
    not the reason. The engine picks the move because it creates the attack;
    the piece being attacked is incidental, and true or not the move is best.
    Leading with it makes an attacking idea read as damage control.

    What actually makes the motif strong, in his words: the attack comes from
    a piece that did NOT move. That is also exactly why it is missed by both
    sides -- people judge a move by what the moved piece does on its new
    square, and here the value is in what it stopped blocking. One sentence
    covers the player's miss and the opponent's.

    And the second half: the piece that moves can attack something too, so
    the opponent has two attacks and one move to answer them.

    So the shapes here are attacking shapes, not diagnoses of the position:
      - the mover attacks something too   -> two attacks, they answer one
      - the mover gives check             -> the check has to come first
      - the mover attacks nothing         -> the pure discovery
      - they already opened the line      -> right idea, idle square
    """
    try:
        mv = board.parse_san(str(best_move))
    except Exception:  # noqa: BLE001
        return None
    attacker_sq = str(facts.get("discovered_attacker_square") or "")
    target_sq = str(facts.get("target_square") or "")
    if not attacker_sq or not target_sq:
        return None
    blocker = board.piece_at(mv.from_square)
    attacker = facts.get("discovered_attacker_piece_type")
    target = facts.get("target_piece_type")
    if blocker is None or not attacker or not target:
        return None

    after = board.copy(stack=False)
    after.push(mv)
    me = board.turn
    blocker_word = chess.piece_name(blocker.piece_type)
    gives_check = after.is_check()

    # The lesson, identical everywhere, because it is the same lesson: a move
    # is not only what the piece does where it lands.
    LESSON = ("Ask what a move stops blocking, not just where it lands.")

    # Does the moving piece ALSO hit something they cannot simply take back?
    # Same gate as before: distinct from the uncovered target, and either
    # undefended or worth more than the piece attacking it -- otherwise "two
    # attacks" is a threat they answer by recapturing.
    mover = after.piece_at(mv.to_square)
    struck = None
    best_value = 0
    for square in after.attacks(mv.to_square):
        occupant = after.piece_at(square)
        if occupant is None or occupant.color == me:
            continue
        if occupant.piece_type == chess.KING:
            continue
        if chess.square_name(square) == target_sq:
            continue          # one target hit twice is not two attacks
        value = PIECE_VALUE_CP.get(occupant.piece_type, 0)
        if value < PIECE_VALUE_CP[chess.KNIGHT]:
            continue
        mover_value = PIECE_VALUE_CP.get(mover.piece_type, 0) if mover else 0
        if after.attackers(not me, square) and value <= mover_value:
            continue
        if value > best_value:
            best_value = value
            struck = chess.piece_name(occupant.piece_type)

    # ---- They already opened the line, on an idle square -------------------
    # Not a miss of the motif: they found it. The error is that the piece
    # which left did nothing on the way, which is Mohit's second half.
    if played:
        try:
            played_mv = board.parse_san(str(played))
        except Exception:  # noqa: BLE001
            played_mv = None
        if played_mv is not None and played_mv.from_square == mv.from_square:
            probe = board.copy(stack=False)
            probe.push(played_mv)
            try:
                already = chess.parse_square(attacker_sq) in probe.attackers(
                    me, chess.parse_square(target_sq))
            except ValueError:
                already = False
            if already:
                if board.is_capture(mv):
                    edge = "takes material on the way"
                elif gives_check:
                    edge = "leaves with check"
                elif struck:
                    edge = f"attacks their {struck} as it goes"
                else:
                    edge = "does more on the way out"
                return (f"You did open the line -- your {attacker} hit their "
                        f"{target} either way. The {blocker_word} just left "
                        f"on a quiet square. {best_move} opens the same line "
                        f"and {edge}. When you open a line, make the "
                        "piece that leaves attack something too.")

    # ---- Two attacks from one move ----------------------------------------
    if struck:
        return (f"{best_move} attacks their {struck}, and the {attacker} "
                f"behind it now hits their {target}. Two attacks from one "
                "move, and they can only answer one. The second one comes "
                f"from a piece that never moved. {LESSON}")

    # ---- The mover checks; the check has to be dealt with first ------------
    if gives_check:
        return (f"{best_move} gives check, and the {attacker} behind it now "
                f"hits their {target}. They have to answer the check first. "
                "The threat they did not see comes from a piece that never "
                f"moved. {LESSON}")

    # ---- The pure discovery: all of the value is in the piece that stayed --
    # NOT "attacks nothing by itself". Three of these are Nxe4 and Ncxd4 --
    # captures. The mover can also be attacking a defended piece of equal
    # value, which is no threat but is certainly an attack. Asserting where
    # the threat comes FROM is true in every case and is the lesson anyway.
    mover_word = chess.piece_name(mover.piece_type) if mover else blocker_word
    return (f"The threat after {best_move} is not the {mover_word} that "
            f"moved -- it is the {attacker} behind it, now hitting their "
            f"{target}. That is what makes these hard to meet: the danger "
            "comes from the piece that stayed still, so nobody is watching "
            f"it. {LESSON}")


def _fork_caption(board, best_move, facts):
    """Same shape as the discovered-attack caption: geometry, then the scan.

    The old one -- "it wins material with a fork" -- named the motif and left
    the player to find it. Which two pieces? Why can they not both escape?
    Those are the lesson and they are both board facts.
    """
    try:
        mv = board.parse_san(str(best_move))
    except Exception:  # noqa: BLE001
        return None
    squares = [str(t) for t in (facts.get("targets") or [])]
    if len(squares) < 2:
        return None
    after = board.copy(stack=False)
    after.push(mv)

    hits = []
    for name in squares:
        try:
            sq = chess.parse_square(name)
        except (ValueError, TypeError):
            continue
        piece = after.piece_at(sq)
        if piece is None:
            continue
        hits.append((chess.piece_name(piece.piece_type), name,
                     piece.piece_type == chess.KING))
    if len(hits) < 2:
        return None

    forker = board.piece_at(mv.from_square)
    forker_word = chess.piece_name(forker.piece_type) if forker else "piece"
    king = next((h for h in hits if h[2]), None)
    other = next((h for h in hits if not h[2]), None)

    if king and other:
        # The forcing case: the king has to move, so the other one falls.
        lead = (f"{best_move} hits their king on {king[1]} and the "
                f"{other[0]} on {other[1]} at the same time.")
        middle = f"The king has to move, and then the {other[0]} drops."
        principle = (f"When a {forker_word} lands near their king, check what "
                     f"else it reaches from that square.")
    else:
        a, b_ = hits[0], hits[1]
        lead = (f"{best_move} attacks the {a[0]} on {a[1]} and the "
                f"{b_[0]} on {b_[1]} at once.")
        middle = "Only one of them can get out of the way."
        principle = ("Before you move, look for a square that touches two of "
                     "their pieces at the same time.")
    caption = f"{lead} {middle} {principle}"
    if len(caption.split()) > 60:
        caption = f"{lead} {middle}"
    return caption


def _missed_motif(builder, label):
    """Shared shape for the two motif proofs.

    Both answer the same question -- did the move the player MISSED create
    this motif -- so the claim is about the best move, not the played one.

    A note on the wording, because the caption guard is right to flag it:
    `fork_puzzle_proof` and `discovered_attack_puzzle_proof` have no claim
    renderer at all. They have never spoken, so there is no player-facing
    sentence to review against, and the threshold lock's "evidence must match
    the player-facing claim" cannot be satisfied yet by anyone.

    So a ruling here certifies the DETECTION, not the prose -- is it true that
    the best move forks? The wording review happens when these are wired into
    `build_move_teaching_decision`, which is where every player-facing caption
    belongs and where the guard will enforce it. The UI says this in as many
    words so the reviewer knows which question they are answering.
    """

    def produce(move, colour, analysis):
        import chess

        fen = move.get("fen_before")
        played, best = move.get("move"), move.get("best_move")
        if not fen or not played or not best:
            return None
        try:
            board = chess.Board(fen)
        except (ValueError, AssertionError):
            return None
        from services.legal_exchange_verifier import independent_exchange_gain

        after = board.copy(stack=False)
        after.push(board.parse_san(best))
        bundle = builder(board, played, best, move.get("pv_after_best") or [],
                         move.get("cp_loss"))
        if not bundle:
            return None
        # A bundle is returned even when the independent verifier REJECTED the
        # payoff -- `verified=False` with empty acceptable_moves. Those are
        # candidates the detector does not stand behind, and showing them as
        # claims put 83% of discovered_attack and 65% of fork rubbish into the
        # queue. Mohit caught two of them by hand before this was found.
        #
        # The canonical miss: Bf1 "discovers" the queen onto a knight on d7 --
        # true geometry, and the knight is defended by the queen on e6 so it
        # wins nothing. The stored line has the knight simply walking away.
        # The detector saw all of that and said unverified. The queue did not
        # ask.
        if not getattr(getattr(bundle, "verifier", None), "verified", False):
            return None

        # Second gate, board-only: the target has to be WINNABLE, not merely
        # attacked. The verifier above proves the ray opens and the stored line
        # pays off; it does not price the target square itself, and a defended
        # target survives that. Mohit's first two rejected cards were both this
        # shape -- a knight on d7 defended by a queen on e6, a knight on d2
        # defended by a knight on f3 -- where the "discovery" wins nothing.
        #
        # Board-verifier adjudication is what the threshold lock permits, so
        # this is allowed to filter. It only removes; it never promotes.
        facts = list(getattr(getattr(bundle, "detector", None), "facts", ()) or ())
        head = (facts[0] or {}) if facts else {}
        # Two shapes: discovered_attack names one `target_square`, fork carries
        # a list under `targets`. Reading only the first meant fork skipped
        # this gate entirely.
        names = []
        if head.get("target_square"):
            names.append(head["target_square"])
        for t in head.get("targets") or []:
            names.append(t.get("square") if isinstance(t, dict) else t)

        if names:
            probe = after.copy(stack=False)
            probe.turn = board.turn          # the side that played the motif
            best_gain = None
            for name in names:
                try:
                    sq = chess.parse_square(str(name))
                except (ValueError, TypeError):
                    continue
                gain = independent_exchange_gain(probe, sq)
                best_gain = gain if best_gain is None else max(best_gain, gain)
            # WINNABLE_CP, not "> 0". Mohit's Nxh7: the discovery hits a knight
            # on h6 defended by the g7 pawn, so Bxh6 gxh6 Qxh6 nets +100 -- a
            # bishop traded for a knight plus a pawn. True, and not what "it
            # wins material with a discovered attack" tells a player.
            #
            # Threshold from the distribution, not from taste: of 11 claims, 8
            # win the target outright, 2 win 200-299, and exactly 1 sits at
            # 100. The cut removes that one and keeps all ten.
            if best_gain is not None and best_gain < WINNABLE_CP:
                return None

            # A FORK has to be able to win either of two things. Mohit ruled
            # "unsure" on five fork cards and four were the same shape: two
            # pieces attacked, one of them defended so it was never loseable.
            # Nxe5 hitting an undefended rook on f7 and a knight on d7 guarded
            # three times over is a rook win, not a fork -- and a player told
            # "you missed a fork", shown a position where the second piece was
            # never in danger, trusts the next card less.
            #
            # The detection is NOT deleted: those moves still win material and
            # deserve a caption. It is the word "fork" that is unearned, so
            # they need a plain material-win caption instead. Until that
            # exists they stay out of a queue that is measuring the fork claim.
            #
            # Cost measured before choosing it: 51 claims -> 42 (82% kept).
            if label == "fork":
                winnable = 0
                for name in names:
                    try:
                        sq = chess.parse_square(str(name))
                    except (ValueError, TypeError):
                        continue
                    piece = after.piece_at(sq)
                    if piece is not None and piece.piece_type == chess.KING:
                        winnable += 1          # a king always has to move
                    elif independent_exchange_gain(probe, sq) > 0:
                        winnable += 1
                if winnable < 2:
                    return None
        side, arrow = _orientation_and_arrow(fen, best)
        confidence = _motif_confidence(names, probe, after, board.turn, best_gain)
        coachable = None
        if label == "discovered attack":
            coachable = _discovered_attack_caption(board.copy(), best, head,
                                                   played)
        elif label == "fork":
            coachable = _fork_caption(board.copy(), best, head)
        if coachable:
            # The caption says "the queen then looks straight at the rook on
            # a1". Until now the board drew the two MOVES and never that line,
            # so the one thing the lesson is about was invisible. Yellow is
            # the coach's-point brush per docs/coach_geometry_arrows_scope.md.
            discovered_line = None
            extra = []
            try:
                a_sq = str(head.get("discovered_attacker_square") or "")
                t_sq = str(head.get("target_square") or "")
                if a_sq and t_sq:
                    discovered_line = [a_sq, t_sq, "yellow"]
                    extra = [discovered_line]
                elif head.get("targets"):
                    # A fork: draw the landing square onto BOTH targets, which
                    # is the whole point and was previously invisible.
                    landing = chess.square_name(
                        board.parse_san(str(best)).to_square)
                    extra = [[landing, str(t), "yellow"]
                             for t in head["targets"]][:3]
            except Exception:  # noqa: BLE001
                discovered_line = None
                extra = []
            return (coachable, {
                "review_fen": fen, "line_fen": fen,
                "fen_before": fen, "fen_after": move.get("fen_after"),
                "played_san": played, "best_move": best,
                "move_number": move.get("move_number"),
                "cp_loss": move.get("cp_loss"),
                "pv_after_played": list(move.get("pv_after_played") or [])[:8],
                "pv_after_best": list(move.get("pv_after_best") or [])[:8],
                "side_to_move": side, "arrow": arrow,
                "arrow_is": f"the {label} that was available",
                "extra_arrows": extra,
                "extra_arrows_is": (
                    (f"the line it opens: your "
                     f"{head.get('discovered_attacker_piece_type')} onto the "
                     f"{head.get('target_piece_type')}")
                    if discovered_line
                    else ("what the move hits — both at once" if extra else None)
                ),
                "confidence": confidence,
                "quality_id": getattr(bundle, "quality_id", None),
                "detector_facts": [dict(f) for f in facts][:4],
            })
        return (
            # Provisional review wording only, never served to a player --
            # see the docstring above.
            f"You played {played}. {best} was there instead, and it wins "  # allow-noncentral-caption
            f"material with a {label}.",
            {"fen_before": fen, "fen_after": move.get("fen_after"),
             # The claim is about the move that was AVAILABLE, so the reviewer
             # needs the position it was available in. Showing fen_after would
             # ask them to judge a fork on a board where it no longer exists.
             "review_fen": fen,
             "line_fen": fen,
             "played_san": played, "best_move": best,
             "move_number": move.get("move_number"),
             "cp_loss": move.get("cp_loss"),
             "pv_after_played": list(move.get("pv_after_played") or [])[:8],
             "pv_after_best": list(move.get("pv_after_best") or [])[:8],
             "side_to_move": side,
             "arrow": arrow,
             "arrow_is": f"the {label} that was available",
             "confidence": confidence,
             "quality_id": getattr(bundle, "quality_id", None),
             "detector_facts": [
                 dict(f) for f in getattr(
                     getattr(bundle, "detector", None), "facts", ()) or ()][:4]},
        )

    return produce


def _produce_left_book(move, colour, analysis):
    """Needs the analysis-level opening deviation, not just the move."""
    from services.cognitive_gap_subtypes import _classify_left_book

    context = {"opening_deviation": analysis.get("opening_deviation") or {}}
    subtype, severity = _classify_left_book(move, context)
    if not subtype:
        return None
    detail = (context["opening_deviation"] or {}).get("deviation") or {}
    side, arrow = _orientation_and_arrow(
        move.get("fen_before"), detail.get("expected_san"))
    # Never "the engine". Mohit, on this exact card: "we should never talk
    # about engine, this makes coach less trustable." A coach who cites a
    # computer is quoting an authority instead of teaching, and a 900-rated
    # player cannot argue with it or learn from it. The detector's own third
    # condition IS that the book move and the best move agree -- so the claim
    # can simply be made, without naming who agrees.
    #
    # "Book" also goes: it is club jargon for a 600-1500 audience.
    return (
        # Provisional review wording only, never served to a player -- see
        # _missed_motif's docstring.
        f"{move.get('move')} steps outside what is normally played here. "  # allow-noncentral-caption
        f"{detail.get('expected_san')} is the established move in this position.",
        {"fen_before": move.get("fen_before"), "fen_after": move.get("fen_after"),
         "review_fen": move.get("fen_before"),
         "line_fen": move.get("fen_before"),
         # No board fact decides whether "you left the book" is the right
         # thing to say -- two of the first three sampled were hung knights
         # dressed as theory. This one is always a human question.
         "confidence": CONFIDENCE_UNCERTAIN,
         "played_san": move.get("move"), "book_move": detail.get("expected_san"),
         "best_move": move.get("best_move"),
         "pv_after_played": list(move.get("pv_after_played") or [])[:8],
         "pv_after_best": list(move.get("pv_after_best") or [])[:8],
         "move_number": move.get("move_number"),
         "cp_loss": move.get("cp_loss"), "severity": severity,
         "side_to_move": side, "arrow": arrow,
         "arrow_is": "the book move",
         "opening": detail.get("opening_name")},
    )


# The quality id each producer's detector is graded under. Without this the
# page cannot tell an already-promoted detector from a muted one -- and the
# first version of this queue put `simple_hang` (promoted to CAPTION on
# 2026-08-31 at 96.9% over 260 fires) and `fork` (also CAPTION) at the TOP of
# the list, which would have spent most of a review session re-proving work
# that was already done.
DETECTOR_QUALITY_IDS = {
    "simple_hang": "gap:piece_safety:simple_hang",
    "fork": "tactic:fork_with_stored_payoff",
    "discovered_attack": "tactic:discovered_attack_with_stored_payoff",
    "left_book": "gap:opening_knowledge:left_book_for_a_worse_move",
    "allowed_mate": "gap:king_safety:allowed_mate_exact",
    # The missed-concept branch, 2026-09-19. These four already had detectors
    # that could only say "applied"; they can now say "missed" and this is
    # where those claims get judged. See docs/missed_concept_scope.md.
    "missed_castling": "concept:opening_castling",
    "missed_development": "concept:coached_development",
    "missed_center": "concept:opening_center",
    "missed_king_activity": "concept:endgame_king_centralization",
    # 2026-09-20. Six shadow-grade endgame concepts plus rule_of_square,
    # which is DISABLED -- read live, so the page shows that rather than
    # silently reporting shadow through the fail-closed default.
    "missed_opposition": "concept:endgame_opposition",
    "missed_rule_of_square": "concept:endgame_rule_of_square",
    "missed_passed_pawn": "concept:endgame_create_passed_pawn",
    "missed_stop_promotion": "concept:endgame_stop_promotion",
    "missed_lucena": "concept:endgame_lucena",
    "missed_philidor": "concept:endgame_philidor",
    "missed_active_rook": "concept:endgame_active_rook",
    # Candidate only -- unregistered, so _grade_for reports shadow.
    "tempo_loss": None,
}


# A grade whose evidence we no longer trust. These stay in the queue even at
# caption grade, because the grade rests on something the lock rejects.
#
# simple_hang: its 96.9% comes from 260 events re-checked with a second SEE
# implementation. Both compute the exchange ON THE SQUARE and neither subtracts
# what the move captured, so on a recapture they agree and are both wrong --
# 21.7% of 890 production fires were trades reported as hangs. The defect is
# fixed; the EVIDENCE still measures geometry rather than the player-facing
# claim, which is the distinction the threshold lock draws.
EVIDENCE_UNDER_REVIEW = {
    "simple_hang": (
        "Graded on 260 automated SEE re-checks, which missed that a piece "
        "which just captured is trading, not hanging. Fixed 2026-09-18; "
        "needs 50 human rulings to replace that evidence."
    ),
}


def _grade_for(detector: str) -> str:
    """The grade detector_quality holds today, read live rather than copied."""
    from services.detector_quality import _AUTHORIZATIONS

    quality_id = DETECTOR_QUALITY_IDS.get(detector)
    auth = _AUTHORIZATIONS.get(quality_id) if quality_id else None
    if auth is None:
        return "shadow"   # _UNKNOWN fails closed, and so do we
    return str(getattr(auth.grade, "value", auth.grade))


# ─── does this detector actually reach a player? ───────────────────────────
#
# Added 2026-12-04, because the grade does not answer this and the page was
# letting a reviewer spend a session on a detector that could not speak.
#
# `allowed_mate` is the case that forced it: 55 claims judged by hand across
# three days in September, 52 of them true, promoted to CAPTION on that
# evidence -- and `detect_allowed_mate` had exactly ONE caller in the whole
# product, this queue. The review was real, the grade was earned, and the
# delivery was zero. Nothing on this page said so.
#
# The mechanism, measured rather than assumed: `game_story._moment_from`
# builds the quality_id as f"gap:{pattern}:{subtype}" from the OBSERVATION. So
# a graded detector reaches a player only if something writes an observation
# carrying its subtype. Grade and delivery are independent, and both are
# required.
#
# Two mechanisms were tried and rejected before this one:
#   * scanning cognitive_gap_subtypes.py for returned subtype literals -- it
#     missed destination_safety_exact, tactical_seq_loss and simple_hang,
#     which are emitted from their own detector modules. A check that cannot
#     find three cases we already know about is not a check.
#   * one indexed probe per detector -- correct, but 75 round trips, ~96ms
#     each against prod.
# So: ONE aggregation over move_observations, cached. It is a full group-by
# and takes about 11 seconds cold, which is why it is cached and why it is
# never on a player's path -- this is an admin page.
_DELIVERY_TTL_SECONDS = 600
_delivery_cache: Dict[str, Any] = {"at": None, "counts": {}}


async def _emitted_subtype_counts() -> Dict[str, int]:
    """subtype -> how many observations carry it. Cached; {} if unavailable."""
    import time

    now = time.monotonic()
    cached_at = _delivery_cache.get("at")
    if cached_at is not None and now - cached_at < _DELIVERY_TTL_SECONDS:
        return _delivery_cache["counts"]
    counts: Dict[str, int] = {}
    try:
        cursor = db.move_observations.aggregate(
            [{"$group": {"_id": "$subtype", "n": {"$sum": 1}}}])
        async for row in cursor:
            if row.get("_id"):
                counts[str(row["_id"])] = int(row.get("n") or 0)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[detector-review] delivery census failed: %s", exc)
        # Never report "does not reach a player" because a query failed. An
        # absent census is unknown, and unknown says so.
        return {}
    _delivery_cache.update({"at": now, "counts": counts})
    return counts


def _delivery_for_quality_id(
    quality_id: Optional[str], grade: str, counts: Dict[str, int],
) -> Dict[str, Any]:
    """Whether this graded claim can change what a player is told.

    `reaches_player` is deliberately three-valued. "unknown" is not a hedge:
    only the game-story path is determined here, and a `tactic:`, `concept:`
    or `curriculum:` id travels a different one. Printing "no" for those would
    be a confident wrong answer, which is the failure this whole field exists
    to correct.
    """
    if not quality_id:
        return {"reaches_player": "no", "fires": None, "quality_id": None,
                "why": "Not in the authorization table, so it fails closed "
                       "to shadow. A ruling here cannot promote anything."}
    if grade in ("shadow", "disabled"):
        return {"reaches_player": "no", "fires": counts.get(
                    quality_id.split(":")[-1]), "quality_id": quality_id,
                "why": "Grade is %s: it may be stored and counted, never "
                       "shown. Rulings here build the promotion packet."
                       % grade}
    if not quality_id.startswith("gap:"):
        return {"reaches_player": "unknown", "fires": None,
                "quality_id": quality_id,
                "why": "Graded %s, but its delivery path is not the game "
                       "story, so this page does not determine it." % grade}
    if not counts:
        return {"reaches_player": "unknown", "fires": None,
                "quality_id": quality_id,
                "why": "Graded %s; the observation census is unavailable, so "
                       "delivery is undetermined." % grade}

    subtype = quality_id.split(":")[-1]
    fires = counts.get(subtype, 0)
    if fires:
        return {"reaches_player": "yes", "fires": fires,
                "quality_id": quality_id,
                "why": "Graded %s and %d stored observations carry the "
                       "subtype, so this is on cards now." % (grade, fires)}
    return {"reaches_player": "no", "fires": 0, "quality_id": quality_id,
            "why": "GRADED %s BUT NOT WIRED: no stored observation carries "
                   "the subtype `%s`, so nothing can render it. The grade is "
                   "earned and the delivery is zero -- a classifier has to "
                   "emit it, and existing games need a re-derive." % (
                       grade, subtype)}


def _delivery_for(detector: str, counts: Dict[str, int]) -> Dict[str, Any]:
    """The same answer, addressed by this page's queue id."""
    return _delivery_for_quality_id(
        DETECTOR_QUALITY_IDS.get(detector), _grade_for(detector), counts)


def _product_delivery(counts: Dict[str, int]) -> Dict[str, Any]:
    """Delivery across the WHOLE authorization table, not just this page.

    This exists because the page's own denominator is misleading on its own.
    53 of the 62 queues here are `principle_*`, none of which has ever been
    graded, so "1 of 62 reach a player" is true of this page and says almost
    nothing about the product. The question worth answering -- how many
    detectors talk to a player at all -- has to be asked of
    `_AUTHORIZATIONS`, which is where the right to speak is held.

    Scoped to `gap:` ids on purpose: those are the ones whose delivery is
    decided by the game-story path this census can see. Everything else is
    reported as undetermined rather than guessed.
    """
    from services.detector_quality import explicit_authorizations

    auth = explicit_authorizations()
    speaking, unwired, gagged = [], [], []
    for quality_id in sorted(auth):
        if not quality_id.startswith("gap:"):
            continue
        grade = str(getattr(auth[quality_id].grade, "value",
                            auth[quality_id].grade))
        row = _delivery_for_quality_id(quality_id, grade, counts)
        entry = {"quality_id": quality_id, "grade": grade,
                 "fires": row.get("fires")}
        if row["reaches_player"] == "yes":
            speaking.append(entry)
        elif grade in ("plan", "caption"):
            unwired.append(entry)
        else:
            gagged.append(entry)
    speaking.sort(key=lambda e: -(e["fires"] or 0))
    return {
        "talking_to_players": len(speaking),
        "graded_gap_ids": len(speaking) + len(unwired) + len(gagged),
        "graded_but_unwired": len(unwired),
        "gagged_by_grade": len(gagged),
        "speaking": speaking,
        "unwired": unwired,
        "note": (
            "`talking_to_players` is the only number here that means a player "
            "is being told something: the claim is graded plan or caption AND "
            "stored observations carry its subtype. Counted over gap: ids "
            "only, because their delivery runs through the game story, which "
            "this census can see."
        ),
    }


# ─── tempo loss in the opening (CANDIDATE, docs/tempo_loss_scope.md) ────
#
# Not a registered detector. It exists in this queue only, so Mohit can rule
# on real cards before anything is built -- he asked to see the 290 rather
# than sign off on a number.
#
# The five gates are the scope's, in order. Gate 5 is the one that matters:
# tempo may only speak when nothing simpler does. Measured across 383
# engine-gated candidates: 290 residue, 85 hung pieces, 4 mates, 4 motifs.

HOME_SQUARES = {
    chess.WHITE: (chess.B1, chess.G1, chess.C1, chess.F1, chess.D1),
    chess.BLACK: (chess.B8, chess.G8, chess.C8, chess.F8, chess.D8),
}


def _piece_history(analysis, upto_uci, upto_number):
    """Squares each piece has occupied, replayed from the stored moves.

    Returns (history_by_square, opponent_developments_after) or None.
    """
    moves = (analysis.get("stockfish_analysis") or {}).get("move_evaluations") or []
    history: Dict[int, List[int]] = {}
    for m in moves:
        fen, uci = m.get("fen_before"), m.get("move_uci")
        if not fen or not uci:
            continue
        try:
            board = chess.Board(fen)
            mv = chess.Move.from_uci(uci)
            if mv not in board.legal_moves:
                continue
        except (ValueError, AssertionError):
            continue
        if uci == upto_uci and m.get("move_number") == upto_number:
            return history
        # POP the origin and ASSIGN the destination. The first version used
        # get + setdefault().extend(), which left the history behind on the
        # square a piece had left and then appended it to whatever moved
        # through next -- so a queen that went d1->f3->e4->d3 was reported as
        # "e2 -> g1 -> d1 -> f3 -> e4 -> d3", the first two hops belonging to
        # other pieces entirely. Verified against the real game before fixing.
        #
        # Assigning also discards the captured piece's history on a capture,
        # which is what should happen.
        past = history.pop(mv.from_square, [])
        history[mv.to_square] = past + [mv.from_square]
    return None


def _produce_tempo_loss(move, colour, analysis):
    if move.get("is_opponent_move"):
        return None
    number = move.get("move_number") or 0
    cp_loss = move.get("cp_loss")
    fen, uci = move.get("fen_before"), move.get("move_uci")
    # 1 + 4: opening, and the engine says it actually lost ground.
    if number > 12 or not fen or not uci:
        return None
    if not isinstance(cp_loss, (int, float)) or cp_loss < 100:
        return None
    try:
        board = chess.Board(fen)
        played = chess.Move.from_uci(uci)
        if played not in board.legal_moves:
            return None
    except (ValueError, AssertionError):
        return None
    piece = board.piece_at(played.from_square)
    # 2: a piece that has already moved this game.
    if piece is None or piece.piece_type not in (
            chess.KNIGHT, chess.BISHOP, chess.QUEEN):
        return None
    history = _piece_history(analysis, uci, number)
    if history is None:
        return None
    past = history.get(played.from_square) or []
    if not past:
        return None
    # 3: pieces still sitting at home.
    at_home = [chess.square_name(sq) for sq in HOME_SQUARES[piece.color]
               if board.piece_at(sq) and board.piece_at(sq).color == piece.color]
    if len(at_home) < 2:
        return None

    # 5: nothing simpler explains it.
    from analysis_interpreter import mate_gate_label
    from services.played_hangs_detector import detect_played_hangs

    if mate_gate_label(move.get("mate_info"), colour):
        return None
    if detect_played_hangs(board.copy(), played, cp_loss,
                           mate_in_play=bool(move.get("mate_info"))):
        return None
    best = move.get("best_move")
    if best:
        from services.discovered_attack_puzzle_proof import (
            build_discovered_attack_proof,
        )
        from services.fork_puzzle_proof import build_fork_proof

        for builder in (build_fork_proof, build_discovered_attack_proof):
            try:
                bundle = builder(board.copy(), move.get("move"), best,
                                 move.get("pv_after_best") or [], cp_loss)
            except Exception:  # noqa: BLE001
                bundle = None
            if bundle and getattr(bundle.verifier, "verified", False):
                return None

    # 6: the engine's answer has to be DEVELOPMENT. Added after looking at
    # the first eight cards, because five of them were not tempo lessons at
    # all: the engine wanted the same piece on a better square (Qf5+ -> Qh5+),
    # or the other knight (Ndxf2 -> Ngxf2), or a rook (Bf5 -> Nxh1).
    #
    # Measured over 200 candidates: 51% the engine moves a different
    # already-developed piece, 26% the SAME piece, and only 23% develops or
    # castles. Without this gate three quarters of the queue would be a
    # tempo caption on a move whose lesson is something else entirely.
    if best:
        try:
            best_mv = board.parse_san(str(best))
        except Exception:  # noqa: BLE001
            return None
        if best_mv.from_square == played.from_square:
            return None          # same piece: the lesson is the square
        develops = (best_mv.from_square in HOME_SQUARES[piece.color]
                    or board.is_castling(best_mv))
        if not develops:
            return None
    else:
        return None

    origin = chess.square_name(played.from_square)
    came_from = chess.square_name(past[-1])
    returns = played.to_square in past
    side, arrow = _orientation_and_arrow(fen, move.get("move"))
    piece_word = chess.piece_name(piece.piece_type)

    claim = (
        f"Your {piece_word} was already on {origin} (it came from {came_from}). "  # allow-noncentral-caption
        f"{move.get('move')} moves it again while {len(at_home)} of your pieces "
        f"are still on their starting squares"
        + (f", and it lands back on a square it has already left." if returns
           else ".")
        + f" {best} gets another piece into the game instead."
    )
    return (claim, {
        "review_fen": fen,
        "line_fen": fen,
        "fen_before": fen,
        "fen_after": move.get("fen_after"),
        "played_san": move.get("move"),
        "best_move": best,
        "move_number": number,
        "cp_loss": cp_loss,
        "side_to_move": side,
        "arrow": arrow,
        "arrow_is": "the move played",
        "piece_path": " -> ".join(
            chess.square_name(sq) for sq in past + [played.from_square,
                                                    played.to_square]),
        "still_at_home": ", ".join(at_home),
        "returns_to_a_left_square": returns,
        "pv_after_played": list(move.get("pv_after_played") or [])[:8],
        "pv_after_best": list(move.get("pv_after_best") or [])[:8],
        # Every one of these is a judgement call -- that is the whole point.
        "confidence": CONFIDENCE_UNCERTAIN,
    })


# The rule each missed concept teaches. Deliberately NOT a description of the
# position: the board draws the move played in red and the move wanted in
# green, so the words carry only what a picture cannot -- the habit that
# transfers to a game the player has not seen yet. Mohit, 2026-09-19:
# "captions should tell principles that you don't forget."
_MISSED_CONCEPT_RULES = {
    "opening_castling": (
        "Your king was still in the middle. Castling is what makes every "
        "other plan safe to start."),
    "coached_development": (
        "A piece was still sitting on its starting square. Get everyone out "
        "before you go hunting for a plan."),
    "opening_center": (
        "The middle was still open. A pawn there takes squares away from "
        "every piece they own."),
    "endgame_king_centralization": (
        "In an endgame your king is a fighting piece, not something to hide. "
        "Walk it towards the middle."),
    # 2026-09-20. Six more endgame concepts opened for review. All are
    # registered detectors that have never been ruled on, so nobody knows what
    # they would say. rule_of_square in particular is DISABLED for a reason
    # worth testing rather than assuming: "the production scan found only five
    # eligible positions and all five belong to one game". Serving it here is
    # how that count gets confirmed or refuted.
    "endgame_opposition": (
        "Whoever has to move first in a king standoff is the one who gives "
        "ground. Take the opposition and make them step aside."),
    "endgame_rule_of_square": (
        "You can tell at a glance whether a king catches a passed pawn: draw "
        "the square from the pawn to its promotion rank. Inside it you catch "
        "it, outside it you do not."),
    "endgame_create_passed_pawn": (
        "A pawn nobody can stop is worth more than an extra pawn nobody "
        "notices. When you have the majority, make one."),
    "endgame_stop_promotion": (
        "A pawn one square from queening decides the game on its own. Stop it "
        "before you improve anything else."),
    "endgame_lucena": (
        "With a rook and a pawn on the seventh you build a bridge: the rook "
        "shields your king so it can step out and the pawn can run."),
    "endgame_philidor": (
        "Defending a rook endgame, hold your rook on the third rank until "
        "their pawn arrives, then check from behind."),
    "endgame_active_rook": (
        "A rook sitting behind your own pawns loses endgames. An active rook "
        "is worth a pawn."),
}


# Mohit flagged the castling caption four times on 2026-09-20, and all four
# cards had said the SAME sentence: "Your king was still in the middle.
# Castling is what makes every other plan safe to start." Four different
# boards, one line -- the filler problem.
#
# His four rewrites each named the concrete danger on THAT board first:
#   Ng4  m6  "opponent can castle, so f7 doesn't work -- think about their move"
#   Ng5  m9  "after 8 moves, king is not castled is a red flag"
#   Qb6  m13 "queen is on open file, your king is uncastled, too risky"
#   d5   m6  "their queen is out, bishop is developed, castling is top priority"
#
# So: name the danger, THEN say castle. Every branch below is checked on the
# board. Written in short sentences on purpose -- Mohit 2026-09-20, "captions
# should be very very very easy english".
def _missed_castling_caption(move, colour, fen, played, best):
    try:
        before = chess.Board(str(fen))
        played_mv = before.parse_san(str(played))
    except Exception:  # noqa: BLE001
        return None
    me = before.turn
    king = before.king(me)
    if king is None:
        return None
    home = chess.E1 if me == chess.WHITE else chess.E8
    if king != home:
        return None          # already moved; this is not a castling lesson

    them = not me
    # f7 for Black, f2 for White -- the square a bishop on c4/c5 points at,
    # and the one only the king defends before castling.
    weak = chess.F2 if me == chess.WHITE else chess.F7
    attackers = [sq for sq in before.attackers(them, weak)
                 if before.piece_at(sq).piece_type != chess.PAWN]

    # Their queen off its home square, plus at least one developed minor.
    q_home = chess.D1 if them == chess.WHITE else chess.D8
    their_q = next((sq for sq in before.pieces(chess.QUEEN, them)), None)
    q_out = their_q is not None and their_q != q_home
    minor_home = ({chess.B1, chess.C1, chess.F1, chess.G1} if them == chess.WHITE
                  else {chess.B8, chess.C8, chess.F8, chess.G8})
    minors_out = sum(
        1 for pt in (chess.KNIGHT, chess.BISHOP)
        for sq in before.pieces(pt, them) if sq not in minor_home)

    moves_played = max(0, int(move.get("move_number") or 1) - 1)

    # Did the move just made walk a knight or bishop into their half to hit
    # something that is already defended? That is the "one piece cannot
    # attack alone" case, and it has to be TRUE, not assumed.
    mover_piece = before.piece_at(played_mv.from_square)
    sortie_target = None
    if mover_piece is not None and mover_piece.piece_type in (chess.KNIGHT, chess.BISHOP):
        after = before.copy(stack=False)
        after.push(played_mv)
        for sq in after.attacks(played_mv.to_square):
            victim = after.piece_at(sq)
            if victim is None or victim.color == me:
                continue
            if victim.piece_type == chess.KING:
                continue
            # defended => the raid achieves nothing
            if after.attackers(them, sq):
                sortie_target = chess.square_name(sq)
                break

    side_word = "e1" if me == chess.WHITE else "e8"

    # Mohit's note 2: "After 8 moves, king is not castled is a red flag."
    # True on 68% of these boards, but only 14.8% ever said so, because the
    # move count was the LAST fallback. It is a supporting fact, not a lead --
    # opening 68% of captions with it would just be new filler -- so it rides
    # along inside the sentence that already names the king.
    still = (f"Your king is still in the middle after {moves_played} moves."
             if moves_played >= 8 else "Your king is still in the middle.")

    # Mohit's note 3: "queen is on open file, your king is uncastled, too
    # risky". There was no branch for this at all. The king here is always on
    # e1/e8 (checked above), so the file is always the e-file: no own e-pawn
    # means it is at least half-open with the king still sitting on it.
    # Present on 40.2% of the 778 indexed boards.
    own_e = [sq for sq in before.pieces(chess.PAWN, me)
             if chess.square_file(sq) == chess.square_file(king)]
    their_e = [sq for sq in before.pieces(chess.PAWN, them)
               if chess.square_file(sq) == chess.square_file(king)]
    heavy_on_file = [sq for pt in (chess.ROOK, chess.QUEEN)
                     for sq in before.pieces(pt, them)
                     if chess.square_file(sq) == chess.square_file(king)]

    if sortie_target:
        return (f"One piece cannot attack on its own. Your {chess.piece_name(mover_piece.piece_type)} "
                f"hits {sortie_target}, but it is already guarded, so nothing comes of it. "
                f"Meanwhile {still[0].lower()}{still[1:]} "
                "Castle first, then look for attacks.")
    # Only for a KINGSIDE castle. On a card whose best move is O-O-O the king
    # walks away from f7 and no rook ever covers it, so "castle and the rook
    # guards it instead" is simply false -- caught by rendering card 6
    # (Qb6, best O-O-O) rather than by reading this code.
    kingside = best and str(best).strip() in ("O-O", "0-0")
    if attackers and kingside:
        name = chess.piece_name(before.piece_at(attackers[0]).piece_type)
        # "only the king guards it" has to be checked, not assumed.
        guards = before.attackers(me, weak)
        only_king = len(guards) == 1 and king in guards
        middle = ("Right now only your king guards that square. "
                  if only_king else "")
        return (f"Their {name} is aiming at {chess.square_name(weak)}. "
                f"{still} {middle}Castle, and the rook guards it instead.")
    if not own_e:
        if heavy_on_file:
            heavy = chess.piece_name(
                before.piece_at(heavy_on_file[0]).piece_type)
            return (f"Their {heavy} is already on the same file as your king, "
                    f"and you have no pawn left in front of it. {still} "
                    "Castle before that file does any damage.")
        shut = "open" if not their_e else "half open"
        return (f"You have no pawn in front of your king any more, so that "
                f"file is {shut} right at it. {still} Castle now, and get "
                "off the file before anything arrives on it.")
    if q_out and minors_out >= 1:
        return ("Their queen is out and their pieces are developed. "
                f"{still} That is the moment to castle. Get the king safe "
                "before you start a plan.")
    if best and "O-O-O" in str(best):
        return ("Your king is still in the middle and your rook has not moved all game. Castling "
                "long fixes both. The king goes to safety and the rook comes into the game.")
    if moves_played >= 8:
        return (f"{moves_played} moves gone and your king is still on {side_word}. That is a red "
                f"flag. Castle now. Every other plan is safer once the king is away.")
    # 71 of 778 cards fell through every branch and said nothing at all.
    # Silence is the one thing a coaching surface may not do.
    #
    # The first draft of this fallback said "nothing is attacking your king
    # yet" -- false on 7 of them, e.g. a black queen on g5 already covering
    # d2 next to the white king. So the squares around the king get checked,
    # and when one of them IS covered that is a better caption than the quiet
    # one anyway.
    zone = [sq for sq in chess.SQUARES
            if chess.square_distance(sq, king) == 1
            and before.is_attacked_by(them, sq)]
    if zone:
        hitter = next((chess.piece_name(before.piece_at(a).piece_type)
                       for sq in zone for a in before.attackers(them, sq)
                       if before.piece_at(a)
                       and before.piece_at(a).piece_type != chess.PAWN), None)
        if hitter:
            return (f"Their {hitter} already covers "
                    f"{chess.square_name(zone[0])}, right next to your king. "
                    f"{still} Castle, and move the king off the squares they "
                    "are watching.")
    return (f"Nothing is attacking your king yet, and that is exactly when "
            f"castling is cheap. {still} Play it now, before the position "
            "sharpens.")


def _missed_concept(skill_id: str):
    """Serve one concept detector's new "you missed this" claims.

    These fire 215 times in 400 games where the same detectors previously
    produced ZERO negative verdicts, so this is the first time any of them
    can be judged at all. Shadow grade; a ruling here promotes nothing.
    """
    rule = _MISSED_CONCEPT_RULES[skill_id]

    def produce(move, colour, analysis):
        if move.get("is_opponent_move"):
            return None
        fen, uci, best = (move.get("fen_before"), move.get("move_uci"),
                          move.get("best_move"))
        cp_loss = move.get("cp_loss")
        if not fen or not uci or not best:
            return None
        from services.concept_detectors.registry import get_detector

        detector = get_detector(skill_id)
        if detector is None:
            return None
        try:
            board = chess.Board(fen)
            played = chess.Move.from_uci(str(uci))
            if played not in board.legal_moves:
                return None
        except (ValueError, AssertionError):
            return None
        col = chess.WHITE if str(colour).lower().startswith("w") else chess.BLACK
        import inspect

        kwargs = {}
        params = inspect.signature(detector).parameters
        for name, value in (("move_number", move.get("move_number")),
                            ("best_move_san", str(best)),
                            ("best_move_uci", move.get("best_move_uci")),
                            ("cp_loss", cp_loss),
                            ("mate_info", move.get("mate_info"))):
            if name in params:
                kwargs[name] = value
        try:
            verdict = detector(board.copy(stack=False), played, col, **kwargs)
        except Exception:  # noqa: BLE001
            return None
        if verdict != "missed":
            return None

        side, arrow = _orientation_and_arrow(fen, move.get("move"))
        best_arrow = _orientation_and_arrow(fen, str(best))[1]
        # Least-certain first, and a marginal loss IS the uncertain case: the
        # engine preferring d4 to O-O by 107cp does not make castling a
        # mistake worth a lecture. Those cards go to the top so they are the
        # ones that get judged.
        loss = cp_loss if isinstance(cp_loss, (int, float)) else 0
        confidence = (CONFIDENCE_UNCERTAIN if loss < 150
                      else CONFIDENCE_LIKELY)
        caption = rule
        if skill_id == "opening_castling":
            caption = _missed_castling_caption(
                move, colour, fen, move.get("move"), best) or rule
        return (
            caption,
            {"fen_before": fen, "fen_after": move.get("fen_after"),
             "review_fen": fen, "line_fen": fen,
             "played_san": move.get("move"), "best_move": str(best),
             "move_number": move.get("move_number"), "cp_loss": cp_loss,
             "confidence": confidence,
             "pv_after_played": list(move.get("pv_after_played") or [])[:8],
             "pv_after_best": list(move.get("pv_after_best") or [])[:8],
             "side_to_move": side, "arrow": arrow,
             "arrow_is": "the move played",
             "extra_arrows": [[best_arrow[0], best_arrow[1], "green"]]
                             if best_arrow else [],
             "extra_arrows_is": "what the engine wanted instead"},
        )

    return produce


# Letters that are consonants but are SPOKEN with a leading vowel, so they
# take "an": an x-ray, an f-file, an h-pawn. A vowel-letter test alone gets
# these wrong, and "a x-ray attack" reads as carelessness on a page whose
# whole job is asking someone to read carefully.
_VOWEL_SOUNDING_CONSONANTS = ("x", "f", "h", "l", "m", "n", "r", "s")


def _article(word: str) -> str:
    """"a" or "an", by how the word is SAID rather than how it is spelled."""
    word = str(word or "").strip().lower()
    head = word.split()[0] if word else ""
    if not head:
        return "a"
    # Single letter, or a letter used as a prefix (x-ray, h-pawn): the letter
    # name is what gets spoken.
    if len(head) == 1 or (len(head) > 1 and head[1] == "-"):
        return "an" if head[0] in ("a", "e", "i", "o", "u") + _VOWEL_SOUNDING_CONSONANTS else "a"
    return "an" if head[0] in "aeiou" else "a"


def _new_proof(module_name: str, func_name: str, label: str, fact_gate=None):
    """Producer for the 2026-09-22 proof modules.

    These do NOT carry `target_square` or `targets` in their facts the way
    fork and discovered_attack do -- each names its own geometry
    (`vacated_square`, `sacrifice_square`, `severed_defender`, ...). Passing
    them through `_missed_motif` looked like reuse and was not: `names` came
    back empty, the winnable-target block that binds `probe` never ran, and
    the confidence call raised UnboundLocalError 455 times on attraction
    alone. Measured, not guessed -- the queue returned nothing at all.

    So this asks each proof only what every proof answers: did your
    independent verifier accept this position? The reviewer judges the
    claim; the facts are shown as-is beside it.
    """

    def produce(move, colour, analysis):
        import importlib
        import chess

        fen = move.get("fen_before")
        played, best = move.get("move"), move.get("best_move")
        if not fen or not played or not best:
            return None
        try:
            board = chess.Board(fen)
            board.parse_san(best)          # stored best_move is sometimes illegal
        except (ValueError, AssertionError, KeyError):
            return None
        try:
            mod = importlib.import_module(f"services.{module_name}")
            bundle = getattr(mod, func_name)(
                board.copy(stack=False), played, best,
                list(move.get("pv_after_best") or []), move.get("cp_loss"),
            )
        except Exception:  # noqa: BLE001 - one bad position must not empty the queue
            return None
        if not bundle:
            return None
        if not getattr(getattr(bundle, "verifier", None), "verified", False):
            # Unverified bundles are candidates the proof does not stand
            # behind. Showing them put 65% rubbish into the fork queue once.
            return None

        facts = list(getattr(getattr(bundle, "detector", None), "facts", ()) or ())
        head = (facts[0] or {}) if facts else {}
        # Some proofs find their motif anywhere in the stored line, which is
        # right for puzzle recall and wrong for a claim about the move the
        # player actually got wrong. `fact_gate` lets a queue ask for only the
        # subset that is licensed to be coached. It only removes fires.
        if fact_gate is not None and not fact_gate(head):
            return None
        side, arrow = _orientation_and_arrow(fen, best)
        return (
            f"the engine's move is {_article(label)} {label} "
            f"the player missed",
            {
                "review_fen": fen, "line_fen": fen, "fen_before": fen,
                "fen_after": move.get("fen_after"),
                "played_san": played, "best_move": best,
                "move_number": move.get("move_number"),
                "cp_loss": move.get("cp_loss"),
                "pv_after_played": list(move.get("pv_after_played") or [])[:8],
                "pv_after_best": list(move.get("pv_after_best") or [])[:8],
                "side_to_move": side, "arrow": arrow,
                "arrow_is": f"the {label} that was available",
                "extra_arrows": [], "extra_arrows_is": None,
                "confidence": "unknown",
                "quality_id": getattr(bundle, "quality_id", None),
                "detector_facts": [dict(f) for f in facts][:4],
                "motif_geometry": {k: v for k, v in head.items()
                                   if isinstance(v, (str, int, float, bool))},
            },
        )

    # The claim fingerprint hashes the producer plus the proof module it
    # runs. Without this tag it hashed a hand-maintained list of four older
    # modules, so a change to any of the 2026-09-22 proofs left every stored
    # claim looking freshly built. A staleness marker that cannot see the
    # code it is marking is worse than none.
    produce._proof_module = f"services.{module_name}"
    return produce


def _lazy(module_name: str, func_name: str):
    """Import a proof builder on first call.

    These modules are new and self-contained; importing them at module scope
    would make an unrelated failure in any one of them take down the whole
    review route.
    """
    def call(*args, **kwargs):
        import importlib
        mod = importlib.import_module(f"services.{module_name}")
        return getattr(mod, func_name)(*args, **kwargs)
    return call


def _principle_violation(principle_id: str, name: str, cue: str):
    """Serve one PRINCIPLE detector's fires so it can be judged.

    All 35 principles in services/caption_principles.py have a coded board
    predicate in caption_facts (_p_*), an engine-endorsement gate, and a
    grade of SHADOW (34) or DISABLED (1) -- so can_influence(.., CAPTION) is
    False for every one and not a single principle has ever reached a player.
    They were measured once and never promoted.

    This queue is how the evidence for promoting them gets made. A ruling
    here promotes nothing on its own; the grade in detector_quality still has
    to be changed by hand, which is the point -- Mohit enables them, not a
    model.

    Known limitation, stated rather than hidden: principles that need the
    game's move history (OP_SAME_PIECE_TWICE, OP_FINISH_DEVELOPMENT) get an
    empty history here, because the stored analysis carries only user moves
    and rebuilding both sides needs the PGN this producer does not receive.
    Those will under-fire in this queue relative to production.
    """
    def produce(move, colour, analysis):
        if move.get("is_opponent_move"):
            return None
        fen = move.get("fen_before")
        played = move.get("move")
        best = move.get("best_move")
        if not fen or not played or not best:
            return None
        from services.caption_facts import extract_facts, _principles_violated

        try:
            facts = extract_facts(
                fen_before=fen,
                played_san=str(played),
                best_move_san=str(best),
                eval_before_cp=move.get("eval_before"),
                eval_after_cp=move.get("eval_after"),
                cp_loss=abs(int(move.get("cp_loss") or 0)),
                pv_after_played=list(move.get("pv_after_played") or []),
                pv_after_best=list(move.get("pv_after_best") or []),
                move_history_san=[],
                full_move_number=int(move.get("move_number") or 0),
                mover_is_user=True,
            )
            board = chess.Board(fen)
            hits = _principles_violated(facts, board)
        except Exception:  # noqa: BLE001
            return None
        hit = None
        for item in (hits or []):
            if str(item.get("principle_id")) == principle_id:
                hit = item
                break
        if hit is None:
            return None

        side, arrow = _orientation_and_arrow(fen, str(played))
        best_arrow = _orientation_and_arrow(fen, str(best))[1]
        loss = move.get("cp_loss")
        loss = loss if isinstance(loss, (int, float)) else 0
        # A principle that the ENGINE also endorses is the strong case; one it
        # does not is the long-term claim and the one worth a human eye first.
        endorsed = str(hit.get("engine_endorsement") or "") == "best"
        confidence = CONFIDENCE_LIKELY if endorsed else CONFIDENCE_UNCERTAIN
        caption = "%s. %s" % (name, cue) if cue else name
        evidence = {
            "fen_before": fen, "fen_after": move.get("fen_after"),
            "review_fen": fen, "line_fen": fen,
            "played_san": str(played), "best_move": str(best),
            "move_number": move.get("move_number"), "cp_loss": loss,
            "confidence": confidence,
            "pv_after_played": list(move.get("pv_after_played") or [])[:8],
            "pv_after_best": list(move.get("pv_after_best") or [])[:8],
            "side_to_move": side, "arrow": arrow,
            "arrow_is": "the move played",
            "extra_arrows": [[best_arrow[0], best_arrow[1], "green"]]
                            if best_arrow else [],
            "extra_arrows_is": "what the engine wanted instead",
            "quality_id": "principle:%s" % principle_id,
            "detector_facts": [dict(hit)],
        }
        return caption, evidence

    return produce


def _principle_producers():
    """One review entry per principle in the catalog, built from the catalog.

    Generated rather than typed so a principle added to caption_principles.py
    cannot silently miss the review queue -- which is how 35 detectors came to
    exist with nobody able to look at one.
    """
    from services.caption_principles import PRINCIPLES

    out = {}
    for item in PRINCIPLES:
        pid = str(item.get("id") or "").strip()
        if not pid:
            continue
        out["principle_" + pid.lower()] = _principle_violation(
            pid,
            str(item.get("name") or pid),
            str(item.get("cue_best") or ""),
        )
    return out


# ---------------------------------------------------------------------------
# The "no why" queue.
#
# Every other queue here asks "is this claim true?". This one asks the
# opposite: these are moves Stockfish is sure are mistakes and for which the
# board yields NO derivable consequence -- neither the punishment the opponent
# collected nor the one we missed. Measured 2026-09-24 over 2,500 games /
# 24,577 mistakes: 42.6% of mistakes land here.
#
# It exists because that bucket is precisely where captions get invented. Two
# real examples from one audited game: "Before sacrificing in the endgame..."
# rendered on a move with is_sacrifice=False, and a queening promotion
# rendered as "you push the h-pawn, claiming a little space". The system had
# nothing to say and said something.
#
# So the reviewer is not asked to rule a claim true or false. They are asked
# what the student should actually learn -- and "nothing, this is noise a
# 1200 should never be shown" is a legitimate and useful answer.
_NO_WHY_MIN_CP = 100


def _no_why_class(board, played, best_mv, played_san, best_san, piece_count):
    """A first guess at the family, to be corrected by the reviewer.

    Deliberately crude and deliberately visible: it is a description of the
    MOVE (which piece, which square), not of the ERROR, which is the same
    failure this whole queue exists to fix. Two buckets ("wrong piece moved",
    "same piece, worse square") are known dumping grounds -- splitting those
    is the main thing a reviewer can give us.
    """
    p_cap = board.is_capture(played)
    b_cap = board.is_capture(best_mv)
    pt = board.piece_at(played.from_square).piece_type
    bt = board.piece_at(best_mv.from_square).piece_type
    if p_cap and b_cap and played.to_square == best_mv.to_square and pt != bt:
        return "wrong recapture"
    if played.to_square == best_mv.to_square and pt != bt:
        return "wrong piece to the square"
    if played_san in ("O-O", "O-O-O") and best_san in ("O-O", "O-O-O"):
        return "wrong side to castle"
    if p_cap and not b_cap and (best_san in ("O-O", "O-O-O")
                                or bt in (chess.KNIGHT, chess.BISHOP)):
        return "grab instead of develop/castle"
    if p_cap:
        from services.caption_facts import static_exchange_eval
        see = static_exchange_eval(board, played.to_square, board.turn)
        if see is not None and see < 0:
            return "unsound sacrifice"
    if played_san.endswith("+") and not best_san.endswith("+"):
        return "pointless check"
    if bt == chess.PAWN and chess.square_name(best_mv.to_square)[0] in "cdef"             and pt != chess.PAWN:
        return "missed pawn break"
    if pt == chess.KING and piece_count <= 16:
        return "endgame king placement"
    if pt == bt:
        return "same piece, worse square"
    return "wrong piece moved"


def _produce_no_why(move, colour, analysis):
    if move.get("is_opponent_move"):
        return None
    cp_loss = move.get("cp_loss")
    if not isinstance(cp_loss, (int, float)) or cp_loss < _NO_WHY_MIN_CP:
        return None
    fen = move.get("fen_before")
    played_san = move.get("move")
    best_san = move.get("best_move")
    pv_played = list(move.get("pv_after_played") or [])
    pv_best = list(move.get("pv_after_best") or [])
    # No stored line means we never had a chance to derive anything -- that is
    # a separate data bug (13.8% of mistakes, measured), not a silent mistake.
    if not (fen and played_san and best_san and pv_played and pv_best):
        return None

    from services.punishment_resolver import resolve_both

    try:
        if resolve_both(fen, played_san, best_san, pv_played, pv_best) is not None:
            return None          # we CAN explain this one; not for this queue
        board = chess.Board(fen)
        played = board.parse_san(str(played_san))
        best_mv = board.parse_san(str(best_san))
    except Exception:  # noqa: BLE001
        return None

    piece_count = len(board.piece_map())
    family = _no_why_class(board, played, best_mv, str(played_san),
                           str(best_san), piece_count)
    side, arrow = _orientation_and_arrow(fen, played_san)
    phase = ("opening" if piece_count >= 28 else
             "endgame" if piece_count <= 14 else "middlegame")

    claim = (
        f"{played_san} loses {int(cp_loss)}cp and {best_san} was better, but "  # allow-noncentral-caption
        f"nothing measurable happens: the opponent wins no material, forks "
        f"nothing, traps nothing and forces no piece to move. My guess at the "
        f"family is “{family}”. What should the student learn here "
        f"— and is this teachable at all?"
    )
    return (claim, {
        "review_fen": fen,
        "line_fen": fen,
        "fen_before": fen,
        "fen_after": move.get("fen_after"),
        "played_san": played_san,
        "best_move": best_san,
        "move_number": move.get("move_number") or 0,
        "cp_loss": cp_loss,
        "side_to_move": side,
        "arrow": arrow,
        "arrow_is": "the move played",
        "guessed_family": family,
        "phase": phase,
        "piece_count": piece_count,
        "eval_before": move.get("eval_before"),
        "eval_after": move.get("eval_after"),
        "pv_after_played": pv_played[:8],
        "pv_after_best": pv_best[:8],
        # The whole queue is uncertain by construction: if the board could
        # settle it, it would not be here.
        "confidence": CONFIDENCE_UNCERTAIN,
    })


def _producers():
    from services.discovered_attack_puzzle_proof import (
        build_discovered_attack_proof,
    )
    from services.fork_puzzle_proof import build_fork_proof

    registry = {
        "allowed_mate": _produce_allowed_mate,
        "no_why": _produce_no_why,
        "tempo_loss": _produce_tempo_loss,
        "simple_hang": _produce_simple_hang,
        "left_book": _produce_left_book,
        "fork": _missed_motif(build_fork_proof, "fork"),
        # 2026-09-22 — seven proofs built and measured against Lichess in one
        # night, none of which anyone could SEE. They are standalone modules
        # like fork_puzzle_proof was, so the same wrapper serves them and the
        # board, arrows and verdict flow work unchanged.
        #
        # Recall / cross-fire on mateIn2 / cross-fire on fork, all measured on
        # 1000 Lichess puzzles of the theme at rating 600-1500:
        #   deflection    91.5%  1.3%  0.7%
        #   attraction    89.6%  0.0%  0.0%
        #   advancedPawn  83.6%  0.0%  0.0%   (fires 100%, payoff proved 83.6%)
        #   defensiveMove 61.9%  0.0%  2.7%
        #   clearance     83.0%  6.3%  1.3%
        #   xRayAttack    99.0%  2.3%  0.3%
        #   interference  99.5%  3.0%  1.0%
        #
        # None is graded in _AUTHORIZATIONS, so nothing here can reach a
        # player. This queue is how the evidence for that grading gets made.
        "deflection": _new_proof("deflection_puzzle_proof", "build_deflection_proof", "deflection"),
        "attraction": _new_proof("attraction_puzzle_proof", "build_attraction_proof", "attraction"),
        "advanced_pawn": _new_proof("advanced_pawn_puzzle_proof", "build_advanced_pawn_proof", "advanced pawn"),
        "defensive_move": _new_proof("defensive_move_puzzle_proof", "build_defensive_move_proof", "defensive move"),
        "clearance_general": _new_proof("clearance_puzzle_proof", "build_clearance_proof", "clearance"),
        # clearance_general serves every fire. Measured 2026-09-25 on 400 real
        # games, 310 fires on user blunders of >=100cp:
        #
        #   clearance_ply_in_line == 0   208   67.1%   the missed move IS the
        #                                              clearance
        #   clearance_ply_in_line == 2   102   32.9%   the clearance happens
        #                                              later in a line the
        #                                              player never reached
        #
        # `_locate_clearance` walks every initiator ply deliberately -- its
        # docstring is explicit that refusing to look further loses recall no
        # threshold can buy back -- and that is right for puzzle extraction.
        # It is wrong for a caption: at ply 2 the player's mistake was the
        # FIRST move, so naming the clearance teaches a move they never had
        # the chance to play. 67.1% cannot clear the >=95% semantic precision
        # the quality lock asks of Caption grade.
        #
        # So this queue serves only the licensed subset. 208 is past the lock's
        # >=50 reviewed-fires floor, and every one is about the played move.
        # clearance_general stays: the ply-2 fires are still correct geometry
        # and still the right material for puzzle extraction.
        # Two further filters, measured on the 59 ply-0 fires 2026-09-25 by
        # reading them as chess rather than as fields:
        #
        #   44.1%  the follow-up is a quiet move achieving nothing visible
        #   10.2%  the follow-up is the KING stepping onto the vacated square
        #
        # The second is the `Rxf2 ... Kf1` shape: the rook leaves f1, the king
        # steps in, nothing got out of anything's way for any purpose, and the
        # real lesson is "take the free knight on f2".
        # `_blocked_only_by_own_piece` already refuses the king as the CLEARING
        # piece, saying in as many words that "the king stepped aside" is not
        # the lesson a 600-1500 player takes from a clearance. The identical
        # argument applies to the king stepping IN, and that case was not
        # refused.
        #
        # So the coachable subset is: the missed move IS the clearance, the
        # follow-up is not the king, and the follow-up does something a caption
        # can point at. The two fires this keeps look like Nxf3+ opening the
        # f6-a1 diagonal so Qxa1 wins a rook, and Bd7 clearing c8 so Rxa8 wins
        # a knight. Both are real lessons a 1200 never sees.
        "clearance_immediate": _new_proof(
            "clearance_puzzle_proof", "build_clearance_proof", "clearance",
            fact_gate=lambda f: (
                f.get("clearance_is_immediate") is True
                and f.get("follow_up_piece") != "king"
                and (f.get("follow_up_is_capture")
                     or f.get("follow_up_gives_check")
                     or f.get("follow_up_promotes")))),
        "xray_attack": _new_proof("xray_attack_puzzle_proof", "build_xray_attack_proof", "x-ray attack"),
        "interference": _new_proof("interference_puzzle_proof", "build_interference_proof", "interference"),
        "discovered_attack": _missed_motif(
            build_discovered_attack_proof, "discovered attack"),
        "missed_castling": _missed_concept("opening_castling"),
        "missed_development": _missed_concept("coached_development"),
        "missed_center": _missed_concept("opening_center"),
        "missed_king_activity": _missed_concept("endgame_king_centralization"),
        # Pin/skewer is deliberately NOT served here. aligned_tactic_puzzle_proof
        # is the exact pin/skewer proof and it already works -- 362 positions in
        # community_training_positions and 159 in community_puzzles carry
        # tactic:aligned_with_stored_payoff, and that id is already graded
        # CAPTION, i.e. authorised. Wiring it through _missed_motif produced 0
        # fires on a 20k-move scan, because this queue asks a different question
        # (did the move the player MISSED create the motif) from the one the
        # extraction path asks. Rather than ship a review entry that always
        # serves nothing, pin/skewer puzzles should come from those 521 already
        # proven rows -- they need no ruling at all.
        # Seven endgame concepts, so the endgame half of the diagnostic can be
        # judged at all. See _MISSED_CONCEPT_RULES for rule_of_square.
        "missed_opposition": _missed_concept("endgame_opposition"),
        "missed_rule_of_square": _missed_concept("endgame_rule_of_square"),
        "missed_passed_pawn": _missed_concept("endgame_create_passed_pawn"),
        "missed_stop_promotion": _missed_concept("endgame_stop_promotion"),
        "missed_lucena": _missed_concept("endgame_lucena"),
        "missed_philidor": _missed_concept("endgame_philidor"),
        "missed_active_rook": _missed_concept("endgame_active_rook"),
    }
    # 35 principle detectors, all SHADOW/DISABLED, none ever seen by anyone.
    registry.update(_principle_producers())
    return registry


CLAIMS_COLLECTION = "detector_claims"


async def _stored_claims(detector: str, skip_fens: set,
                         limit: int) -> List[Dict[str, Any]]:
    """Serve precomputed claims, or [] when none have been built yet.

    The page used to re-derive every claim on every load -- up to 20,000
    analyses, proof builders on every mistake move -- and for a detector
    firing on 1.8% of games that is ~1,000 games before the first screenful.
    nginx gives up at 60s: three 504s in today's log (discovered_attack twice,
    fork once), which is why the page told Mohit there was nothing left to
    review while twenty cards were waiting.

    Claims are a function of (corpus, detector), and neither moves while
    someone reads a card. Build them with scripts/build_detector_claims.py.
    """
    if db is None:
        return []
    try:
        rows = await db[CLAIMS_COLLECTION].find(
            {"detector": detector}, {"_id": 0}
        ).limit(CLAIM_POOL_CAP).to_list(CLAIM_POOL_CAP)
    except Exception:  # noqa: BLE001
        return []
    out: List[Dict[str, Any]] = []
    for row in rows:
        if row.get("claim_key") in skip_fens:
            continue
        out.append({
            "claim_key": row.get("claim_key"),
            "detector": detector,
            "game_id": row.get("game_id"),
            "claim": row.get("claim"),
            "evidence": row.get("evidence") or {},
            "game": row.get("game"),
        })
    # Rank the WHOLE unruled set, then cut. The old order was cut-then-rank:
    # it took `limit` rows in Mongo's natural order and sorted only those, so
    # the ranking never reached past the first screenful. Out of 400 stored
    # simple_hang claims a reviewer met the 20 oldest, ranked among
    # themselves -- which is why 218 rulings came back 209 true / 2 false.
    # Ranking is worthless unless it ranks the whole pool.
    out.sort(key=lambda c: _CONFIDENCE_RANK.get(
        (c.get("evidence") or {}).get("confidence"), 0))
    return out[:limit]



# ── Lichess-sourced review queues ────────────────────────────────────────
#
# Mohit, 2026-09-21: the detector-review page is where he can actually SEE a
# position, so the twenty pin/trapped cases belong here rather than in a
# separate artifact.
#
# These do not come from our games. They walk `lichess_puzzles`, whose themes
# are the closest thing we have to labelled truth, and they deliberately serve
# what the detector does NOT fire on -- the opposite of every other queue on
# this page. The question being asked is not "is this claim true" but "what IS
# the motif", because three attempts to fix each detector by tuning gates were
# measured and reverted:
#
#   pin      12.5% recall where the SAME builder scores 72.2% on skewer. It
#            requires the pinning piece to capture the pinned piece, which is
#            a skewer's story.
#   trapped  "attacked with no safe square" fires on ~75% of ALL tactical
#            puzzles, so it cannot carry the motif alone.
LICHESS_QUEUES = {
    "lichess_pin": {
        "theme": "pin",
        "serve": "declined",
        "question": (
            "Is this a PIN lesson? If it is, what makes the pin pay off "
            "here — we currently demand that the pinning piece capture the "
            "pinned piece, and that is wrong."
        ),
        "arrow_is": "the move Lichess says is the solution",
    },
    "lichess_pin_existing": {
        "theme": "pin",
        "serve": "fires_existing",
        "question": (
            "We now claim a pin that was ALREADY on the board before this "
            "move -- we did not create it, we used it. Two questions: is the "
            "sentence under the board TRUE of this position, and is "
            "\"there was already a pin here\" the lesson a 1200 should take "
            "away? Mark false if the pin is real but had nothing to do with "
            "why the move works."
        ),
        "arrow_is": "the move Lichess says is the solution",
    },
    "lichess_trapped": {
        "theme": "trappedPiece",
        "serve": "all",
        "question": (
            "What makes this a TRAPPED PIECE rather than a piece that is "
            "merely attacked? That is the ingredient our detector is missing."
        ),
        "arrow_is": "the move Lichess says is the solution",
    },
}


async def _lichess_fires(detector: str, skip_fens: set, limit: int):
    """Serve Lichess positions for a motif the detector cannot yet name."""
    import chess

    spec = LICHESS_QUEUES[detector]
    found = []
    scanned = 0
    cursor = db.lichess_puzzles.find(
        {"themes": spec["theme"], "rating": {"$gte": 600, "$lte": 1500}},
        {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1, "rating": 1,
         "themes": 1, "game_url": 1},
    ).limit(1200)

    async for puzzle in cursor:
        if len(found) >= limit:
            break
        scanned += 1
        moves = puzzle.get("moves") or []
        if len(moves) < 2 or not puzzle.get("fen"):
            continue
        # A Lichess row's `fen` is the position BEFORE the opponent's move;
        # moves[0] IS that move and moves[1] is the solution. Serving the
        # stored fen shows the wrong position with the reviewer on the wrong
        # colour, and it fails silently because that position is legal.
        try:
            board = chess.Board(puzzle["fen"])
            setup = chess.Move.from_uci(moves[0])
            if setup not in board.legal_moves:
                continue
            board.push(setup)
            solution = chess.Move.from_uci(moves[1])
            if solution not in board.legal_moves:
                continue
            best_san = board.san(solution)
        except (ValueError, AssertionError, KeyError):
            continue

        line, probe = [], board.copy(stack=False)
        for uci in moves[1:]:
            try:
                mv = chess.Move.from_uci(uci)
            except ValueError:
                break
            if mv not in probe.legal_moves:
                break
            line.append(probe.san(mv))
            probe.push(mv)

        played_san = next(
            (board.san(m) for m in board.legal_moves if m != solution), None)
        if not played_san:
            continue

        shipped_caption = None
        if spec["serve"] == "declined":
            from services.aligned_tactic_puzzle_proof import (
                build_aligned_tactic_proof,
            )
            try:
                bundle = build_aligned_tactic_proof(
                    board.copy(stack=False), played_san, best_san,
                    line[1:], 250)
                if bundle and getattr(
                        getattr(bundle, "verifier", None), "verified", False):
                    continue          # it already fires; nothing to ask
            except Exception:  # noqa: BLE001
                pass
        elif spec["serve"] == "fires_existing":
            # The reverse of "declined": serve ONLY what the proof now
            # accepts, and only the pre-existing class. This queue exists
            # because the sealed packet behind `tactic:aligned_with_stored_
            # payoff`'s CAPTION grade has a population of {direct: 374,
            # discovered: 62} -- zero pre-existing -- so the class shipped on
            # 2026-09-22 rides a grade whose evidence never contained it.
            # A caption is shown with every card: the question is not only
            # "is this a pin" but "is THIS SENTENCE true", which is what a
            # player actually meets.
            from services.aligned_tactic_puzzle_proof import (
                build_aligned_tactic_proof,
            )
            from services.verified_puzzle_feedback import _specific_context
            try:
                bundle = build_aligned_tactic_proof(
                    board.copy(stack=False), played_san, best_san,
                    line[1:], 250)
            except Exception:  # noqa: BLE001
                continue
            if not (bundle and getattr(
                    getattr(bundle, "verifier", None), "verified", False)):
                continue
            facts = list(bundle.verifier.facts) or [{}]
            if (facts[0] or {}).get("creation_mode") != "existing":
                continue
            try:
                shipped_caption, _remember = _specific_context(
                    board.copy(stack=False),
                    {"concept_id": bundle.verifier.concept_id,
                     "verifier_facts": facts,
                     "detector_facts": list(bundle.detector.facts),
                     "played_move_uci":
                         bundle.detector.counterfactual["played_move"]},
                    bundle.verifier.acceptable_moves[0],
                    correct=True, alternative=False)
            except Exception:  # noqa: BLE001
                # A card with no caption cannot answer the question this
                # queue is asking, so do not serve one.
                continue

        key = f"{detector}:{puzzle['puzzle_id']}"
        if key in skip_fens:
            continue

        fen_here = board.fen()
        side, arrow = _orientation_and_arrow(fen_here, best_san)
        found.append({
            "claim_key": key,
            "detector": detector,
            "game_id": puzzle["puzzle_id"],
            "claim": (
                shipped_caption + "  --  " + spec["question"]
                if shipped_caption else spec["question"]),
            "evidence": {
                "review_fen": fen_here, "line_fen": fen_here,
                "fen_before": fen_here,
                "played_san": None, "best_move": best_san,
                "move_number": None, "cp_loss": None,
                "pv_after_played": [],
                "pv_after_best": line[1:9],
                "side_to_move": side, "arrow": arrow,
                "arrow_is": spec["arrow_is"],
                "extra_arrows": [], "extra_arrows_is": None,
                "confidence": "unknown",
                "lichess_themes": sorted(puzzle.get("themes") or []),
                "lichess_rating": puzzle.get("rating"),
                "lichess_url": (
                    "https://lichess.org/training/" + str(puzzle["puzzle_id"])),
                "solution_line": " ".join(line[:6]),
                # The exact sentence a player would read. The question this
                # queue asks is whether THIS is true, so the card has to
                # carry it -- judging "is there a pin" is a different and
                # much easier question than the one that matters.
                "shipped_caption": shipped_caption,
            },
            "game": {
                "white": None, "black": None, "platform": "lichess",
                "result": None, "played_at": None,
                "user_color": side,
            },
        })
    return found


async def _fires_for(detector: str, skip_fens: set, limit: int) -> List[Dict[str, Any]]:
    """Walk real games and render what this detector would say."""
    if detector in LICHESS_QUEUES:
        return await _lichess_fires(detector, skip_fens, limit)

    producers = _producers()
    produce = producers.get(detector)
    if produce is None:
        raise HTTPException(
            status_code=400,
            detail=f"unknown detector: {detector}. "
                   f"known: {sorted(producers)}")

    found: List[Dict[str, Any]] = []
    producer_errors: Counter = Counter()
    scanned = 0

    # One query for every game's context instead of one per analysis. The old
    # loop did a find_one per analysis, which is what forced SCAN_LIMIT down to
    # 900 -- and 900 of 15,807 analyses is why the queue told Mohit "done" at
    # 36 of 50 rulings. ~16k small docs is a couple of MB and one round trip.
    games_by_id: Dict[str, Dict[str, Any]] = {}
    async for g in db.games.find(
        {}, {"_id": 0, "game_id": 1, "user_color": 1, "white": 1, "black": 1,
             "platform": 1, "result": 1, "played_at": 1, "date": 1},
    ):
        games_by_id[g.get("game_id")] = g

    cursor = db.game_analyses.find(
        {"stockfish_analysis.move_evaluations.0": {"$exists": True}},
        {"_id": 0, "game_id": 1, "user_id": 1, "opening_deviation": 1,
         "stockfish_analysis.move_evaluations": 1},
    )
    async for analysis in cursor:
        scanned += 1
        if scanned > SCAN_LIMIT or len(found) >= _live_pool_size(limit):
            break
        game = games_by_id.get(analysis.get("game_id"))
        colour = (game or {}).get("user_color") or "white"
        # Mohit chose full game context for the reviewing coach (2026-09-18):
        # usernames, platform and result travel with every claim. No email --
        # the coach judges the claim, and the account holder is never the
        # question being asked.
        context = {
            "white": (game or {}).get("white"),
            "black": (game or {}).get("black"),
            "platform": (game or {}).get("platform"),
            "result": (game or {}).get("result"),
            "played_at": str((game or {}).get("played_at")
                             or (game or {}).get("date") or "") or None,
            "user_color": colour,
        }
        for move in (analysis.get("stockfish_analysis") or {}).get(
                "move_evaluations") or []:
            if move.get("is_opponent_move"):
                continue
            try:
                produced = produce(move, colour, analysis)
            except Exception as exc:  # noqa: BLE001
                # One malformed stored move must not empty the whole queue --
                # but a bug in a producer must not hide behind that. A stray
                # NameError here silently returned ZERO claims for a detector
                # and read exactly like "the gate filtered everything".
                producer_errors[type(exc).__name__] += 1
                if producer_errors[type(exc).__name__] == 1:
                    logger.warning(
                        "[detector-review] %s producer raised %s: %s",
                        detector, type(exc).__name__, exc, exc_info=True)
                continue
            if not produced:
                continue
            claim, evidence = produced
            # How bad was the move? Every producer already carries cp_loss,
            # but a raw "139 cp" does not tell a reviewer whether that is a
            # slip or a disaster -- Mohit, 2026-09-20: "i don't know how bad
            # is move". Name the tier using the ONE canonical evaluator
            # (services/severity.py, thresholds Mohit-locked 2026-05-25) so
            # this page cannot drift from what captions say about the same
            # move. Deliberately not the rating-aware bands: the reviewer is
            # judging a claim, not being coached, so the scale must be
            # absolute and the same on every card.
            _cp = evidence.get("cp_loss")
            if isinstance(_cp, (int, float)) and not isinstance(_cp, bool):
                evidence["severity_tier"] = classify_severity(
                    int(_cp), mover_is_user=True).tier
            elif evidence.get("mating_line"):
                # allowed_mate stores no cp_loss -- 25 of 25 sampled fires had
                # it as None -- so the badge would be blank on the one detector
                # where "how bad is it" has the most obvious answer. The tier
                # is not inferred here: classify_severity already rules
                # walked_into_mate as blunder, and this producer's gate IS
                # "the move allows a forced mate". Whether the mate is PROVED
                # on the board is a separate axis, already carried by the
                # confidence chip.
                evidence["severity_tier"] = classify_severity(
                    0, mover_is_user=True,
                    user_post_eval_cp=-MATE_SENTINEL_CP).tier
            key = f"{detector}:{analysis.get('game_id')}:{evidence.get('move_number')}"
            if key in skip_fens:
                continue
            found.append({
                "claim_key": key,
                "detector": detector,
                "game_id": analysis.get("game_id"),
                "claim": claim,
                "evidence": evidence,
                "game": context,
            })
            if len(found) >= limit:
                break
    if producer_errors:
        logger.warning("[detector-review] %s producer errors: %s",
                       detector, dict(producer_errors))

    # Least certain first. The board already settled the confident ones, and
    # spending a reviewer on those is spending them on the answer we have.
    # This is a REORDER, not a filter: every claim still reaches the queue,
    # and a "certain" claim is still only board-verified, which the threshold
    # lock says does not promote anything by itself.
    found.sort(key=lambda c: _CONFIDENCE_RANK.get(
        (c.get("evidence") or {}).get("confidence"), 0))
    return found[:limit]


@router.get("/admin/detector-review/detectors")
async def list_review_detectors(user: User = Depends(require_admin)):
    """Every queue this route can serve, so the page cannot go stale.

    The page used to carry a hand-written list, so the 35 principle queues
    existed on the server with no way to reach them -- the same shape of
    problem as the detectors themselves: built, and invisible.
    """
    from services.caption_principles import PRINCIPLES

    names = {str(item.get("id")): str(item.get("name") or item.get("id"))
             for item in PRINCIPLES}
    # The census is cached for ten minutes; see _emitted_subtype_counts.
    counts = await _emitted_subtype_counts()
    out = []
    for key in sorted(_producers()):
        if key.startswith("principle_"):
            pid = key[len("principle_"):].upper()
            row = {"id": key, "label": names.get(pid, pid),
                   "group": "principle", "principle_id": pid}
        else:
            row = {"id": key, "label": key.replace("_", " "),
                   "group": "detector"}
        row["grade"] = _grade_for(key)
        # The field this page was missing: a grade says a detector is ALLOWED
        # to speak, never that anything asks it to.
        row["delivery"] = _delivery_for(key, counts)
        out.append(row)

    reaching = [d for d in out if d["delivery"]["reaches_player"] == "yes"]
    graded_unwired = [
        d for d in out
        if d["delivery"]["reaches_player"] == "no"
        and d["grade"] in ("plan", "caption")
    ]
    return {
        "detectors": out,
        "counts": {
            "total": len(out),
            "principles": sum(1 for d in out if d["group"] == "principle"),
            # Scoped to THIS PAGE's queues. Small on purpose and easy to
            # misread: most queues here are ungraded principles. Read
            # `product` for the number that describes the product.
            "reaching_a_player": len(reaching),
            "graded_but_unwired": len(graded_unwired),
            "census_available": bool(counts),
        },
        "counts_note": (
            "`reaching_a_player` counts queues ON THIS PAGE whose graded "
            "subtype appears on stored observations. 53 of these queues are "
            "ungraded principles, so this number understates the product -- "
            "use `product.talking_to_players` for that. "
            "`graded_but_unwired` are plan- or caption-grade detectors that "
            "have earned the right to speak and have no way to: reviewing "
            "them further changes nothing until a classifier emits the "
            "subtype."
        ),
        "product": _product_delivery(counts) if counts else None,
    }


@router.get("/admin/detector-review/next")
async def next_claim(
    detector: str = Query(default="allowed_mate"),
    user: User = Depends(require_admin),
):
    """One unjudged claim, or 404 when the queue is clear."""
    ruled = set(await db[COLLECTION].distinct(
        "claim_key", {"detector": detector}))
    # Same source and same ranking as /batch. This endpoint used to call the
    # live scan with limit=1, which broke out of the loop on the first fire
    # and then "sorted" a single-element list -- so the least-certain-first
    # ordering never applied to the one-card-at-a-time path at all.
    found = await _stored_claims(detector, ruled, 1)
    if not found:
        found = await _fires_for(detector, ruled, limit=1)
    if not found:
        raise HTTPException(
            status_code=404,
            detail="No unjudged claims found in the scan window")
    return found[0]


@router.get("/admin/detector-review/batch")
async def batch_claims(
    detector: str = Query(default="allowed_mate"),
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(require_admin),
):
    """Several at once — reading fifty claims in ten minutes is the point."""
    ruled = set(await db[COLLECTION].distinct(
        "claim_key", {"detector": detector}))
    # Precomputed first; fall back to the live scan when nothing is built yet,
    # so a detector added after the last build still works.
    claims = await _stored_claims(detector, ruled, limit)
    served_from = "index"
    if not claims:
        claims = await _fires_for(detector, ruled, limit)
        served_from = "live scan"
    buckets = Counter(
        (c.get("evidence") or {}).get("confidence") or "uncertain"
        for c in claims)
    return {
        "detector": detector,
        "claims": claims,
        "served_from": served_from,
        # So the page can say what it is asking for: the ones the board could
        # not settle, not everything it found.
        "confidence_split": dict(buckets),
        # So the page can say "searched N games" rather than implying the work
        # is over when the scan window simply ended.
        "scanned_analyses": min(SCAN_LIMIT, await db.game_analyses.count_documents(
            {"stockfish_analysis.move_evaluations.0": {"$exists": True}})),
        "already_ruled": len(ruled),
    }


@router.post("/admin/detector-review")
async def rule_claim(
    payload: Dict = Body(...),
    user: User = Depends(require_admin),
):
    """Record a verdict. It does not promote anything; see the module docstring."""
    claim_key = str(payload.get("claim_key") or "").strip()
    detector = str(payload.get("detector") or "").strip()
    verdict = str(payload.get("verdict") or "").strip().lower()
    if not claim_key or not detector:
        raise HTTPException(status_code=400, detail="claim_key and detector required")
    if verdict not in VERDICTS:
        raise HTTPException(
            status_code=400, detail=f"verdict must be one of {sorted(VERDICTS)}")

    await db[COLLECTION].update_one(
        {"claim_key": claim_key, "detector": detector},
        {"$set": {
            "verdict": verdict,
            "note": str(payload.get("note") or "")[:500],
            "claim": str(payload.get("claim") or "")[:500],
            "ruled_by": user.email,
            # The login is shared with a reviewing coach by Mohit's choice, so
            # `ruled_by` alone cannot tell two reviewers apart. This is not
            # access control -- it is so the promotion packet can say who
            # judged what, and so one reviewer's calls can be re-examined
            # without discarding the other's.
            "reviewer_name": str(payload.get("reviewer_name") or "").strip()[:80]
                             or None,
            "ruled_at": datetime.now(timezone.utc),
        }},
        upsert=True,
    )
    return {"recorded": True, "claim_key": claim_key, "verdict": verdict}


@router.get("/admin/detector-review/results")
async def review_results(user: User = Depends(require_admin)):
    """Tallies, plus every claim ruled false — those are the bug reports."""
    rows = await db[COLLECTION].find({}, {"_id": 0}).to_list(length=None)
    by_detector: Dict[str, Counter] = {}
    for row in rows:
        by_detector.setdefault(row.get("detector"), Counter())[
            row.get("verdict")] += 1

    by_reviewer: Counter = Counter()
    for row in rows:
        by_reviewer[row.get("reviewer_name") or row.get("ruled_by") or "?"] += 1

    # Every known detector gets a row, including the ones with no rulings yet.
    # Without this the page cannot show "0 of 50" for the untouched ones, and a
    # reviewer has no way to see what is left to do -- which is what made the
    # first version of this page unreadable.
    for known in _producers():
        by_detector.setdefault(known, Counter())

    summary = {}
    for detector, counts in by_detector.items():
        judged = counts["true"] + counts["false"]
        summary[detector] = {
            "true": counts["true"],
            "false": counts["false"],
            "unsure": counts["unsure"],
            # The number a promotion packet needs. Unsure is excluded from the
            # denominator on purpose: it is a reviewer abstention, not evidence
            # either way.
            "precision": round(100 * counts["true"] / judged, 1) if judged else None,
            "judged": judged,
            # docs/detector_quality_threshold_lock_2026_08_27.md
            "caption_bar": {"fires": 50, "precision": 95},
            "plan_bar": {"fires": 200, "precision": 95, "recall": 60},
            # Said plainly, so the page never has to work it out itself.
            "remaining": max(0, 50 - judged),
            "grade": _grade_for(detector),
            # Caption and plan grades already clear the bar this queue builds
            # toward, so more caption-grade rulings on them buy nothing --
            # UNLESS the evidence behind the grade is known to be unsound.
            "already_promoted": (
                _grade_for(detector) in ("caption", "plan")
                and detector not in EVIDENCE_UNDER_REVIEW
            ),
            "evidence_note": EVIDENCE_UNDER_REVIEW.get(detector),
            "on_track": (
                None if judged < 5
                else (100 * counts["true"] / judged) >= 95
            ),
        }
    return {
        "summary": summary,
        "by_reviewer": dict(by_reviewer),
        "wrong_claims": [
            {k: r.get(k) for k in ("detector", "claim", "note", "claim_key")}
            for r in rows if r.get("verdict") == "false"
        ],
        "total_ruled": len(rows),
    }
