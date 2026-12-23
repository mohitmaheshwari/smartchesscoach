"""narrator_claim_verifier.py — verify a NARRATOR (LLM) caption's chess claims
against the board + stored engine line before it ships (2026-06-11).

Counterpart to caption_claim_verifier.py: that one checks the DETECTOR's
*structured* primary-reason claim; this one checks the narrator's free *text*
(the LLM can name a piece on the wrong square, say "no recapture" when there is
one, call a defended pawn "free", or claim a mate that isn't). Claude hallucinates
~10-15% even when fed engine truth — proven on this game (m14 "queen on b6 / no
recapture"; m9 v1 "knight on e6"). A narrator caption ships ONLY if it passes;
otherwise it is sent back for self-correction, and on a second failure it is HELD.

API:
    verify_caption(caption, facts) -> list[dict]   # deployed V1 behavior
    verify_caption(caption, facts, strict_v2=True) -> list[dict]
      facts needs: fen_before, played_san (=move_san), is_user_move,
                   best_move_san, pv_after_played
    Each violation: {"check": str, "detail": str}   # detail IS the board truth,
      suitable to feed straight back to the LLM as the correction.

V1 covers the deterministic, high-frequency classes we actually saw. Tactic-NAME
mislabels (e.g. "discovered attack" for a plain check) need per-tactic geometry
and are deferred (logged by the caller as residual). Adding a check = adding one
function — same growth model as caption_claim_verifier.
"""
import re
from typing import Any, Dict, List

import chess

_PIECE = {"knight": chess.KNIGHT, "bishop": chess.BISHOP, "rook": chess.ROOK,
          "queen": chess.QUEEN, "king": chess.KING, "pawn": chess.PAWN}
_PNAME = {v: k for k, v in _PIECE.items()}

_FREE_RX = re.compile(r"\b(free pawn|hanging|undefended|for free|wins? the pawn|"
                      r"win a free|free piece|grab the free)\b", re.I)
_NORECAP_RX = re.compile(r"\b(no recapture|can'?t (?:take|recapture)|"
                         r"loses? (?:the|that) pawn cleanly|without (?:a )?recapture|"
                         r"no way to recapture)\b", re.I)
_MATE_RX = re.compile(
    r"\b(checkmate|mate|mating|forced win|wins by force|winning by force)\b|#",
    re.I,
)
_MATE_DELIVERED_RX = re.compile(r"\bcheckmate\b|#", re.I)
# "lets your opponent force mate" -- the wording of the only template
# that claims mate, data/distilled_templates.json "allowed_mate". The
# list below covered "lets ... forced win" but not "... force mate", so
# every caption from that template fell past the opponent-mates branch
# into the final block, which asks "is the RECOMMENDED move mate?" --
# it never is, so the card was replaced by the generic floor. Measured
# over 150 games: 113 of 160 mate rejections blamed a move that was not
# played, e.g. "Qd2 lets your opponent force mate, so play Qxf5+
# instead" rejected as "claims checkmate but Qxf5+ is not mate".
#
# This does NOT relax the proof. The opponent-mates branch fails closed:
# the stored pv_after_played still has to reach an actual checkmate on
# the board, or the caption is rejected anyway. The fix only routes the
# claim to the check that can prove it. Requiring the opponent to be
# named keeps "lets you force mate" out of this branch.
# "allowed" too: the Watch writer tells a game already played in the past tense
# ("Nc4 allowed mate"), which fell through to _MATE_DELIVERED_RX and was held
# as "says delivered" (held-out check, 18 Dec, two true mates).
_MATE_ALLOWED_RX = re.compile(
    r"\ballow(?:s|ed)? (?:mate|a forced win)\b|"
    r"\ballow(?:s|ed)?\s+\S+#|"
    r"\blets\b.*\bforced win\b|"
    r"\b(?:allow(?:s|ed)?|lets?|gives?)\b[^.]*\b(?:opponent|them|their|they)\b[^.]*"
    r"\b(?:mate|mating)\b|"
    r"\bleaves? (?:mate|a forced win|you a forced win)\b",
    re.I,
)
# "missed a checkmate" is a MISSED claim, but this list only had
# "missed mate", so the phrase fell through to _MATE_DELIVERED_RX
# (a bare \bcheckmate\b) and 48 captions were classified as the
# mover DELIVERING mate when they say the opposite.
_MATE_MISSED_RX = re.compile(
    r"\bmiss(?:es|ed) (?:mate|a checkmate|a forced win|the finish)\b",
    re.I,
)
_MATE_ALREADY_RX = re.compile(
    r"\bcannot stop\b.*\b(?:mate|forced win)\b|"
    r"\balready forced\b|\balready on the board\b",
    re.I,
)
_MATE_PRESERVED_RX = re.compile(
    r"\bforces mate\b|\bwins by force\b|"
    r"\bopp(?:onent)? (?:threatens mate|is winning by force)\b",
    re.I,
)
_EXPLICIT_MATE_SAN_RX = re.compile(
    r"(?<!\w)(O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)#"
)

_VALUE = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 330,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 0,
}


def _capture_square(board: chess.Board, move: chess.Move) -> int:
    if board.is_en_passant(move):
        return move.to_square + (-8 if board.turn == chess.WHITE else 8)
    return move.to_square


def best_move_capture_pair(fen_before, best_move_san):
    """The (piece, square) the BETTER move itself captures, off fen_before.

    This is the proof a sentence like "exf6 was better -- it takes the
    knight on f6" depends on, and it is deliberately bound to ONE ply: the
    better move's own. _stored_capture_claims unions every capture in both
    stored lines, which is how

        "bxc6+ was better -- it takes the pawn on c6"

    got cleared. bxc6+ is en passant: it takes the pawn on c5 and only
    LANDS on c6, and ('pawn', 'c6') had reached that union from a later
    Nxc6. A claim is checked against the ply it belongs to (e0372d20), so
    en passant resolves through _capture_square to the square the captured
    pawn actually stands on.

    Returns None when there is no better move, it is not a capture, or the
    position will not parse -- never a guess.
    """
    if not fen_before or not best_move_san:
        return None
    try:
        board = chess.Board(fen_before)
        move = board.parse_san(str(best_move_san))
    except Exception:
        return None
    if not board.is_capture(move):
        return None
    square = _capture_square(board, move)
    victim = board.piece_at(square)
    if victim is None:
        return None
    return _PNAME[victim.piece_type], chess.square_name(square)


def move_bound_captures(fen_before, first_san, continuation):
    """Every capture in a stored line, proved at its OWN ply.

    Returns a set of (san, piece, square). The san is in it because the
    square alone is not the claim: Mohit's card says

        "Though Nxe4 was a bit stronger, it gives up material, and dxe4
         wins the knight on e4."

    which is true -- 4...Nxe4 5.Nxe4 d5 6.Bd3 dxe4 wins the knight back --
    but only at ply 4, where 5.Nxe4 has put a knight on e4. e4 holds a
    PAWN in fen_before, so best_move_capture_pair cannot prove it and the
    card collapsed to "Bc5. Nxe4 was better here."

    _stored_capture_claims proves the same square by forgetting which move
    the claim is about, and that is exactly how

        "bxc6+ was better -- it takes the pawn on c6"

    was cleared: bxc6+ is en passant, it takes on c5, and ('pawn','c6')
    came from a later Nxc6. Keeping the san binds piece, square AND move,
    so that claim is refused while the true "pawn on c5" wording passes.

    Fails closed: an unreplayable line returns only what was proved before
    it broke, so a claim beyond that point gets no proof.

    Known limit: the same SAN can occur at two plies -- here Black's Nxe4
    and White's recapture Nxe4 -- and both are admitted, so a caption
    saying "Nxe4 takes the knight on e4" would clear although the user's
    Nxe4 took the pawn. It needs a repeated SAN inside one line, and the
    narrower fix needs its own evidence about how often captions name a
    move that repeats.
    """
    proved = set()
    if not fen_before:
        return proved
    try:
        board = chess.Board(fen_before)
    except Exception:
        return proved
    for san in [first_san] + list(continuation or []):
        if not san:
            continue
        try:
            move = board.parse_san(str(san))
        except Exception:
            return proved
        if board.is_capture(move):
            square = _capture_square(board, move)
            victim = board.piece_at(square)
            if victim is not None:
                proved.add((str(san), _PNAME[victim.piece_type],
                            chess.square_name(square)))
        board.push(move)
    return proved


def _claim_names_a_proved_capture(caption, start, piece, square, facts):
    """Does the sentence name a move that captures this piece there?

    The move has to appear in the run-up to the claim -- "dxe4 wins the
    knight on e4" -- so a square that merely occurs somewhere in the line
    cannot clear a sentence that never names the move reaching it.
    """
    proved = move_bound_captures(
        facts.get("fen_before") or "",
        facts.get("best_move_san"),
        facts.get("pv_after_best") or [])
    proved |= move_bound_captures(
        facts.get("fen_before") or "",
        facts.get("move_san"),
        facts.get("pv_after_played") or [])
    if not proved:
        return False
    # Only the text BEFORE the claim can name the move, and only within
    # this sentence, so a move named two sentences earlier proves nothing.
    lead = caption[:start]
    cut = max(lead.rfind(". "), lead.rfind("; "))
    lead = lead[cut + 1:] if cut >= 0 else lead
    for san, pc, sq in proved:
        if (pc, sq) == (piece, square) and san in lead:
            return True
    return False


def named_capture_owner_matches(caption, start, piece, square, owner_is_user, facts) -> bool:
    """Does a move the sentence names take a piece of THAT side there?

    _claim_names_a_proved_capture proves the move, the piece and the square.
    It does not prove whose piece it was, and the same SAN can occur twice in
    a line -- Bxf5 by one side taking a knight, Bxf5 by the other taking the
    bishop that just landed -- so a sentence saying "their bishop" could be
    cleared on the strength of the other capture. This asks for a capture,
    by a move named in the sentence, of a piece of the stated type on the
    stated square that belongs to the stated side.

    `owner_is_user` is True for "your", False for "their". The user's colour
    comes from facts["user_color"]. Fails closed on anything it cannot replay.
    """
    user_color = str(facts.get("user_color") or "").lower()
    if user_color not in ("white", "black") or piece not in _PIECE:
        return False
    owner = (chess.WHITE if user_color == "white" else chess.BLACK)
    if not owner_is_user:
        owner = not owner
    lead = caption[:start]
    cut = max(lead.rfind(". "), lead.rfind("; "))
    lead = lead[cut + 1:] if cut >= 0 else lead
    for first_key, continuation_key in (("move_san", "pv_after_played"),
                                        ("best_move_san", "pv_after_best")):
        if not facts.get(first_key):
            continue
        try:
            _, entries, _complete = _replay_branch(
                facts, first_key=first_key, continuation_key=continuation_key)
        except Exception:
            continue
        for entry in entries:
            captured = entry.get("captured_piece")
            if captured is None or captured.color != owner:
                continue
            if captured.piece_type != _PIECE[piece]:
                continue
            if chess.square_name(entry["capture_square"]) != square:
                continue
            if entry["san"] in lead:
                return True
    return False


def _replay_branch(
    facts: Dict[str, Any],
    *,
    first_key: str,
    continuation_key: str,
) -> tuple[chess.Board, list[Dict[str, Any]], bool]:
    """Legally replay one stored branch and record its capture ledger."""
    board = chess.Board(facts["fen_before"])
    entries: list[Dict[str, Any]] = []
    sans = [facts.get(first_key)] + list(facts.get(continuation_key) or [])
    for san in sans:
        if not san:
            continue
        try:
            move = board.parse_san(str(san))
        except Exception:
            return board, entries, False
        moving = board.piece_at(move.from_square)
        captured = (
            board.piece_at(_capture_square(board, move))
            if board.is_capture(move)
            else None
        )
        entries.append(
            {
                "san": str(san),
                "move": move,
                "mover": board.turn,
                "moving_piece": moving,
                "captured_piece": captured,
                "capture_square": _capture_square(board, move),
            }
        )
        board.push(move)
    return board, entries, True


def _capture_totals(
    entries: list[Dict[str, Any]], mover: chess.Color
) -> tuple[int, int]:
    """Return (mover material lost, opponent material lost)."""
    mover_lost = 0
    opponent_lost = 0
    for entry in entries:
        captured = entry.get("captured_piece")
        if captured is None:
            continue
        value = _VALUE.get(captured.piece_type, 0)
        if captured.color == mover:
            mover_lost += value
        else:
            opponent_lost += value
    return mover_lost, opponent_lost


_FORCING_RX = re.compile(r"\bforcing move\b|\bchecks? and forcing", re.I)


def _check_forcing_move(caption: str, facts: Dict[str, Any]) -> List[Dict[str, str]]:
    if not _FORCING_RX.search(caption):
        return []
    try:
        board = chess.Board(facts["fen_before"])
        san = facts.get("best_move_san") or facts.get("move_san")
        move = board.parse_san(str(san))
        is_capture = board.is_capture(move)
        board.push(move)
        if not is_capture and not board.is_check():
            return [{
                "check": "forcing_move",
                "detail": f"calls {san} forcing, but it is neither a check nor a capture",
            }]
    except Exception:
        return [{"check": "forcing_move", "detail": "forcing claim could not be verified"}]
    return []


# _FORCING_RX above asks whether the move WE recommend is forcing. This asks the
# other half: whether the OPPONENT's answer to it is the only one the rules allow.
# Nothing checked that, and the gap was not hypothetical -- on 2026-12-08 I wrote
# "after Rh8+, Kxh8 is forced -- it's his only legal move" into a coaching
# question, and on r1b2rk1/ppp1n3/4p1p1/5nQR/2B1q3/2P5/PBPP1PP1/2KR4 w - - 1 17
# the king has three: Kf7, Kg7, Kxh8. A question's premise is a chess claim like
# any other, so it is verified like any other; there is no exemption for
# interrogatives. The claim is checked against every move named in the text that
# is legal in the position, so a spurious anchor ("the d4 pawn") can only let a
# claim through, never block an honest one.
_SAN_TOKEN_RX = re.compile(
    r"\b(?:O-O-O|O-O|[KQRBN][a-h1-8]?x?[a-h][1-8]|[a-h](?:x[a-h])?[1-8](?:=[QRBN])?)[+#]?"
)
_MOVE_OR_OPPONENT = (
    r"(?:O-O-O|O-O|[KQRBN][a-h1-8]?x?[a-h][1-8][+#]?|[a-h](?:x[a-h])?[1-8](?:=[QRBN])?[+#]?|"
    r"he|she|they|your opponent|the king|his king|her king|their king)"
)
_FORCED_REPLY_RX = re.compile(
    r"\bonly legal (?:move|reply|response|answer)\b|"
    r"\bno other legal (?:move|reply|response)\b|"
    r"\b(?:his|her|their) only (?:move|reply|option)\b|"
    r"\bthe only move (?:he|she|they|your opponent) (?:has|can play)\b|"
    r"\b(?:he|she|they|your opponent) (?:has|have) no (?:choice|other (?:move|option))\b|"
    r"\bforced (?:reply|response)\b|"
    # Past tense as well as present. A coach talking about a move the student
    # already played naturally writes "Kxh8 was forced", and the present-only
    # pattern let that straight through -- caught 2026-12-08 by a test that
    # expected the claim to be rejected and watched it ship instead.
    r"\b(?:is|was|were|are) forced to "
    r"(?:take|recapture|capture|move|play|answer|respond)\b|"
    r"\b(?:must|had to|has to|have to) (?:take|recapture|capture) (?:it|back|there)\b|"
    rf"\b{_MOVE_OR_OPPONENT} (?:is|was|were|are)(?: still| then| also)? forced\b",
    re.I,
)


# A conditional or a general maxim is not a claim about this position. The
# shipped override on r3k2N/p2qb1p1/1p3n1p/1P6/3B4/P1NP4/2P2P1P/R2QK3 w Qq - 1 18
# closes "If your opponent is forced to respond to your threat..." — true as
# coaching advice, and the first version of this check rejected it. The guard is
# scoped to the sentence the phrase sits in, so hit 1 of the same scan ("Black is
# forced to take with Kxe6", false on the board) is still caught.
_HYPOTHETICAL_RX = re.compile(
    r"\b(?:if|when|whenever|unless|once|suppose|sometimes|usually|in general|"
    r"any time|every time)\b", re.I,
)


def _hypothetical_at(caption: str, pos: int) -> bool:
    """Is the phrase at ``pos`` inside a conditional or general clause?"""
    start = max((caption.rfind(c, 0, pos) for c in ".!?\n"), default=-1)
    return bool(_HYPOTHETICAL_RX.search(caption[start + 1:pos]))


def _forced_reply_anchors(
    caption: str, facts: Dict[str, Any], base: chess.Board
) -> List[tuple]:
    """Moves the text could be claiming a forced answer to.

    Both the moves the text names and the moves the evidence packet names, because
    a caption that contrasts two moves ("Black is forced to take, but Bg5+ first
    ...") makes the forcedness claim about one of them and names the other. The
    claim is credited if ANY of them really has a single legal reply, and reported
    against the one with the fewest — the most charitable reading of the sentence.
    """
    anchors: List[tuple] = []
    seen: set = set()
    candidates = list(_SAN_TOKEN_RX.findall(caption))
    candidates += [str(facts[k]) for k in ("move_san", "played_san", "best_move_san")
                   if facts.get(k)]
    for token in candidates:
        try:
            move = base.parse_san(token)
        except Exception:
            continue
        if move in seen:
            continue
        seen.add(move)
        after = base.copy(stack=False)
        after.push(move)
        anchors.append((base.san(move), after))
    return anchors


def _check_forced_reply(caption: str, facts: Dict[str, Any]) -> List[Dict[str, str]]:
    claims = [m for m in _FORCED_REPLY_RX.finditer(caption)
              if not _hypothetical_at(caption, m.start())]
    if not claims:
        return []
    try:
        base = chess.Board(facts["fen_before"])
    except Exception:
        return [{"check": "forced_reply",
                 "detail": "forced-reply claim could not be verified"}]

    if base.legal_moves.count() == 1:
        return []                        # the move played was itself the only one
    anchors = _forced_reply_anchors(caption, facts, base)
    if not anchors:
        return [{"check": "forced_reply",
                 "detail": "claims a reply is forced, but no move in the text is "
                           "legal in this position, so the premise has nothing to "
                           "stand on"}]

    for _san, after in anchors:
        if after.legal_moves.count() == 1:
            return []

    san, after = min(anchors, key=lambda a: a[1].legal_moves.count())
    replies = sorted(after.san(m) for m in after.legal_moves)
    if not replies:
        ending = "checkmate" if after.is_checkmate() else "stalemate"
        return [{"check": "forced_reply",
                 "detail": f"calls the reply to {san} forced, but after {san} there "
                           f"is no legal reply at all — it is {ending}. Say that."}]
    return [{"check": "forced_reply",
             "detail": f"calls the reply to {san} forced, but after {san} there are "
                       f"{len(replies)} legal replies: {replies}. If the point is that "
                       f"one of them is the only GOOD reply, say that — not that it is "
                       f"the only move."}]


_OPENING_PRAISE_RX = re.compile(
    r"\bclassic development\b|\bprincipled move\b|\bmain[- ]line move\b|"
    r"\bgood development\b",
    re.I,
)


def _check_unsound_opening_praise(
    caption: str, facts: Dict[str, Any]
) -> List[Dict[str, str]]:
    if not _OPENING_PRAISE_RX.search(caption):
        return []
    try:
        board = chess.Board(facts["fen_before"])
        played = board.parse_san(str(facts.get("move_san") or ""))
        moved_piece = board.piece_at(played.from_square)
        moved_to = played.to_square
        board.push(played)
        reply_san = next(iter(facts.get("pv_after_played") or []), None)
        if not reply_san:
            return []
        reply = board.parse_san(str(reply_san))
        immediately_loses_moved_piece = (
            board.is_capture(reply)
            and _capture_square(board, reply) == moved_to
            and moved_piece is not None
            and moved_piece.piece_type != chess.PAWN
        )
        if (
            immediately_loses_moved_piece
            and int(facts.get("cp_loss") or 0) >= 100
            and facts.get("best_move_san") != facts.get("move_san")
        ):
            return [{
                "check": "unsound_opening_praise",
                "detail": f"praises {facts.get('move_san')} although {reply_san} immediately captures the moved piece",
            }]
    except Exception:
        return []
    return []


_SACRIFICE_RX = re.compile(
    r"\bsacrific(?:e|es|ing)\s+(?:your\s+)?(pawn|knight|bishop|rook|queen)\b",
    re.I,
)


def _check_false_sacrifice(caption: str, facts: Dict[str, Any]) -> List[Dict[str, str]]:
    match = _SACRIFICE_RX.search(caption)
    if not match:
        return []
    try:
        board = chess.Board(facts["fen_before"])
        move = board.parse_san(str(facts.get("best_move_san") or ""))
        piece = board.piece_at(move.from_square)
        if piece is None or _PNAME.get(piece.piece_type) != match.group(1).lower():
            return [{"check": "false_sacrifice", "detail": "the named sacrificed piece is not the best-move piece"}]
        tracked_square = move.to_square
        tracked_color = piece.color
        tracked_type = piece.piece_type
        board.push(move)

        # A legal immediate recapture is already sufficient, position-owned
        # proof that the moved piece is being sacrificed.  Older evidence
        # packets do not always carry ``pv_after_best``; treating an absent PV
        # as a *complete* line used to produce the opposite conclusion (that
        # the piece survived).  Only legal moves count here, so a pinned or
        # otherwise immobile attacker cannot manufacture sacrifice evidence.
        immediate_recapture = any(
            board.is_capture(reply)
            and _capture_square(board, reply) == tracked_square
            for reply in board.legal_moves
        )
        if immediate_recapture:
            return []

        continuation = list(facts.get("pv_after_best") or [])
        if not continuation:
            return [{
                "check": "false_sacrifice",
                "detail": "sacrifice claim has neither a legal immediate recapture nor a stored best line",
            }]
        alive = True
        for san in continuation:
            next_move = board.parse_san(str(san))
            capture_square = _capture_square(board, next_move)
            if board.is_capture(next_move) and capture_square == tracked_square:
                alive = False
            if next_move.from_square == tracked_square:
                moving = board.piece_at(next_move.from_square)
                if moving and moving.color == tracked_color and moving.piece_type == tracked_type:
                    tracked_square = next_move.to_square
            board.push(next_move)
        if alive and board.piece_at(tracked_square) == chess.Piece(tracked_type, tracked_color):
            return [{
                "check": "false_sacrifice",
                "detail": f"calls the {match.group(1).lower()} sacrificed, but it survives the complete stored best line",
            }]
    except Exception:
        return [{"check": "false_sacrifice", "detail": "sacrifice claim could not be verified"}]
    return []


_YOUR_PIECE_RX = re.compile(
    r"your\s+(pawn|knight|bishop|rook|queen)\s+on\s+([a-h][1-8])",
    re.I,
)
_LOSS_LANGUAGE_RX = re.compile(r"\bfor nothing\b|\blosing your\b|\bsimply lose\b", re.I)


def _check_exchange_sequence(caption: str, facts: Dict[str, Any]) -> List[Dict[str, str]]:
    named = _YOUR_PIECE_RX.search(caption)
    if not named or not _LOSS_LANGUAGE_RX.search(caption):
        return []
    try:
        start = chess.Board(facts["fen_before"])
        mover = start.turn
        _, entries, complete = _replay_branch(
            facts, first_key="move_san", continuation_key="pv_after_played"
        )
        if not complete:
            return [{"check": "exchange_sequence", "detail": "stored played line is not fully legal"}]
        mover_lost, opponent_lost = _capture_totals(entries, mover)
        named_value = _VALUE[_PIECE[named.group(1).lower()]]
        says_for_nothing = bool(re.search(r"\bfor nothing\b", caption, re.I))
        compensated_named_piece = opponent_lost >= named_value
        if (says_for_nothing and opponent_lost > 0) or compensated_named_piece:
            return [{
                "check": "exchange_sequence",
                "detail": (
                    f"caption calls the {named.group(1).lower()} a free loss, but the stored line "
                    f"also removes {opponent_lost}cp of opponent material "
                    f"(mover material removed: {mover_lost}cp)"
                ),
            }]
    except Exception:
        return [{"check": "exchange_sequence", "detail": "exchange claim could not be verified"}]
    return []


_MATERIAL_LOSS_RX = re.compile(
    r"\bcosts? you material\b|\bhands material away\b|\bloses? material\b",
    re.I,
)


def _check_unsupported_material_loss(
    caption: str, facts: Dict[str, Any]
) -> List[Dict[str, str]]:
    if not _MATERIAL_LOSS_RX.search(caption):
        return []
    try:
        start = chess.Board(facts["fen_before"])
        mover = start.turn
        _, entries, complete = _replay_branch(
            facts, first_key="move_san", continuation_key="pv_after_played"
        )
        if complete:
            mover_lost, opponent_lost = _capture_totals(entries, mover)
            if mover_lost <= opponent_lost:
                return [{
                    "check": "unsupported_material_loss",
                    "detail": (
                        "claims material loss, but the complete stored line shows "
                        f"{mover_lost}cp removed from the mover and {opponent_lost}cp from the opponent"
                    ),
                }]
    except Exception:
        return [{"check": "unsupported_material_loss", "detail": "material claim could not be verified"}]
    return []


# ---------------------------------------------------------------------------
# Whose move is it?
#
# 2026-12-09: a real reply told a student "your opponent can play Bxf3" where
# Bxf3 was the STUDENT's own move. The conversation's move whitelist passed it,
# because the name was legal in the evidence -- for the other side, one ply
# earlier. A move name is not a fact; a move by a SIDE in a POSITION is.
#
# So a sentence that gives a move to somebody is checked against what that
# somebody could play: a subject, a verb of playing, then the move. A move
# named without an owner ("Bxf3 was stronger") is not attributed, and stays
# with the whitelist.
# ---------------------------------------------------------------------------
_SIDE_SAN = (r"(?:O-O-O|O-O|[KQRBN][a-h1-8]{0,2}x?[a-h][1-8]|[a-h]x[a-h][1-8]"
             r"(?:=[QRBN])?|[a-h][1-8](?:=[QRBN])?)[+#]?")
_SIDE_SUBJECT = (r"(?P<opp>\b(?:your|the)\s+opponent(?:'s)?\b|\bopponent(?:'s)?\b|"
                 r"\bthey\b|\btheir\b|\bhe\b|\bshe\b|\bhis\b|\bher\b)|"
                 r"(?P<white>\bWhite(?:'s)?\b)|(?P<black>\bBlack(?:'s)?\b)|"
                 r"(?P<you>\byou\b(?:'(?:ve|re|d|ll))?|\byour\b(?!\s+opponent))")
_SIDE_VERB = (r"(?:play(?:s|ed|ing)?|repl(?:y|ies|ied)|respond(?:s|ed)?|"
              r"answer(?:s|ed)?|tak(?:e|es|ing)|took|recaptur(?:e|es|ed)|"
              r"captur(?:e|es|ed)|threaten(?:s|ed|ing)?|push(?:es|ed)?|"
              r"choos(?:e|es)|chose|tr(?:y|ies|ied)|find(?:s)?|found|"
              r"ha(?:s|ve|d)|get(?:s)?|miss(?:ed|es)?|consider(?:ed)?|"
              # "your opponent's strongest move was Nf6", "their best reply is
              # Nxe4" (2026-12-22: eight chat replies said a move this way and
              # were never checked).
              r"was|is)")
_SIDE_CLAIM_RX = re.compile(
    rf"(?:{_SIDE_SUBJECT})"
    # "can", "could have", "now", "is going to" ... but never another subject,
    # and never across punctuation: past that it is a different clause.
    r"(?:\s+(?!(?:you|your|they|their|opponent|opponent's|white|black|he|she|"
    r"his|her|if|so|because|when|but)\b)[A-Za-z']+){0,5}?"
    rf"\s+(?P<verb>{_SIDE_VERB})"
    r"(?:\s+(?:with|by|to|play|playing|the|move|reply|back|a|check|"
    r"simply|just|now|again))*"
    rf"\s+(?P<sans>{_SIDE_SAN}(?:\s*(?:,|or|and|,\s*or)\s+{_SIDE_SAN})*)"
    r"(?![A-Za-z0-9])", re.I)
# "your opponent's Bxf3", "your move Nxe4", "their reply Qh4"
_SIDE_POSSESSIVE_RX = re.compile(
    r"(?:(?P<opp>\b(?:your|the)\s+opponent's|\btheir|\bhis|\bher)|"
    r"(?P<white>\bWhite's)|(?P<black>\bBlack's)|"
    r"(?P<you>\byour(?!\s+opponent)))"
    r"(?:\s+(?:own|last|next|best|strong|natural|move|reply|answer|response|"
    r"idea|threat|of)){0,3}"
    rf",?\s+(?P<sans>{_SIDE_SAN})(?![A-Za-z0-9])", re.I)
_SIDE_BARE_SQUARE_RX = re.compile(r"^[a-h][1-8][+#]?$")
# With these verbs a bare "e5" is a pawn move. With "have e5" it is a square.
_SIDE_PAWN_VERB_RX = re.compile(r"^(?:play|push|repl|respond|answer)", re.I)
# With "was"/"is" a bare "c5" is a pawn move only when the subject names a move:
# "their strongest move was c5", "their best reply is e5". "Their weak point is
# f7" names a square.
_SIDE_MOVE_NOUN_RX = re.compile(
    r"\b(?:move|moves|reply|replies|answer|response|choice|continuation)\b", re.I)
_SIDE_AFTER_RX = re.compile(
    rf"\bafter\s+(?:your\s+|you\s+play(?:ed)?\s+|playing\s+|the\s+move\s+)?"
    rf"(?P<san>{_SIDE_SAN})(?![A-Za-z0-9])", re.I)
_SIDE_SAN_RX = re.compile(_SIDE_SAN)


def _parse_for_side(board: chess.Board, san: str):
    """The legal move `san` names for the side to move on `board`, or None.

    python-chess treats the "x" as decoration and accepts Bxf3 for a quiet
    Bf3. A sentence that says takes must be a capture.
    """
    try:
        move = board.parse_san(re.sub(r"[+#]+$", "", san))
    except Exception:
        return None
    if "x" in san and not board.is_capture(move):
        return None
    return move


def _boards_by_side(facts: Dict[str, Any]) -> Dict[bool, List[chess.Board]]:
    """Every position in evidence, grouped by whose turn it is in it.

    From `fen_before`: the decision itself, the position after each line's
    first move, and every later position those lines reach. Legality is read
    off the board, so nothing has to be listed to be true.
    """
    out: Dict[bool, List[chess.Board]] = {chess.WHITE: [], chess.BLACK: []}
    root = chess.Board(facts["fen_before"])
    out[root.turn].append(root)
    lines = [list(line) for line in (facts.get("evidence_lines") or []) if line]
    for first, rest in (("move_san", "pv_after_played"),
                        ("best_move_san", "pv_after_best")):
        if facts.get(first):
            lines.append([facts[first]] + list(facts.get(rest) or []))
    seen = {root.fen()}
    for line in lines:
        board = root.copy(stack=False)
        for san in line:
            try:
                board.push_san(str(san))
            except Exception:
                break
            if board.fen() not in seen:
                seen.add(board.fen())
                out[board.turn].append(board.copy(stack=False))
    return out


# What really happened in the game is a fact in the past tense only: "your
# opponent took with Bxf3" may be history while "can play Bxf3" is not.
# "you could have played Bxf3", "had you played Bxf3", "if they had taken with
# Bxf3" are in the past tense and say it did NOT happen.
_SIDE_CONDITIONAL_RX = re.compile(
    r"\b(?:could|would|should|might|may|had|if|instead|almost|nearly|never|not|"
    r"\w+n't|wish|suppose|imagine|unless)\b", re.I)
_SIDE_REALLY_PLAYED_RX = re.compile(
    r"^(?:played|replied|responded|answered|took|recaptured|captured|pushed|chose)$",
    re.I)
_SIDE_PAST_RX = re.compile(
    r"^(?:played|replied|responded|answered|took|recaptured|captured|threatened|"
    r"pushed|chose|tried|found|had|missed|considered|was)$", re.I)
# The model writes the curly apostrophe (opponent’s) by default; every pattern
# above is written with the straight one. Same length, so positions still hold.
_SIDE_QUOTES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u02bc": "'"})


def _check_move_side(caption: str, facts: Dict[str, Any]) -> List[Dict[str, str]]:
    """A move given to a player must be a move that player could make.

    `facts["moves_played"]` may carry {"white": [...], "black": [...]}: what
    was really played, which a past-tense sentence may say.

    Runs only for a caller that says what its evidence is (`evidence_lines`)
    and which side the student has (`user_color`). It fails closed on a claim
    and stays out of the way of everything else.
    """
    user = str(facts.get("user_color") or "").lower()
    if user not in ("white", "black") or "evidence_lines" not in facts:
        return []
    caption = (caption or "").translate(_SIDE_QUOTES)
    student = chess.WHITE if user == "white" else chess.BLACK
    boards = _boards_by_side(facts)
    root = chess.Board(facts["fen_before"])
    out: List[Dict[str, str]] = []
    flagged: set = set()

    played = facts.get("moves_played") or {}
    history = {
        side: {str(m).rstrip("+#") for m in (played.get(name) or [])}
        for side, name in ((chess.WHITE, "white"), (chess.BLACK, "black"))}

    def judge(side: bool, san: str, sentence: str, start: int, past: bool,
              says_it_happened: bool) -> None:
        bare = san.rstrip("+#")
        key = (side, bare)
        if key in flagged:
            return
        if past and bare in history[side]:
            return
        who = "your opponent" if side != student else "the student"
        if says_it_happened and played and not _SIDE_CONDITIONAL_RX.search(sentence[:start]):
            # The game is in evidence, so "your last move, Nc3" is settled by
            # it. That Nc3 was on an engine's line is not having played it.
            flagged.add(key)
            out.append({
                "check": "move_not_played",
                "detail": (f"says {who} played {bare}, and {who} did not. "
                           "Name only moves that were played.")})
            return
        # "After Nf3 your opponent can play Bxf3" names the position itself.
        anchor = None
        for found in _SIDE_AFTER_RX.finditer(sentence[:start]):
            anchor = found.group("san")
        if anchor:
            first = _parse_for_side(root, anchor)
            if first is not None:
                after = root.copy(stack=False)
                after.push(first)
                if after.turn == side:
                    if _parse_for_side(after, san) is None:
                        flagged.add(key)
                        out.append({
                            "check": "move_wrong_side",
                            "detail": (
                                f"says {who} can play {bare} after {anchor}, but "
                                f"on that board {bare} is not a legal move for "
                                f"{who}. Do not say it.")})
                    return
        if any(_parse_for_side(b, san) is not None for b in boards[side]):
            return
        flagged.add(key)
        other = any(_parse_for_side(b, san) is not None for b in boards[not side])
        theirs = "the student's" if side != student else "the opponent's"
        out.append({
            "check": "move_wrong_side",
            "detail": (f"gives {bare} to {who}, but {who} cannot play {bare} in "
                       f"any position you were given"
                       + (f" -- {bare} is {theirs} move" if other else "")
                       + ". Say whose move it really is, or leave it out.")})

    for sentence in re.findall(r"[^.!?;:\n]+", caption):
        for rx in (_SIDE_CLAIM_RX, _SIDE_POSSESSIVE_RX):
            pos = 0
            while True:
                m = rx.search(sentence, pos)
                if not m:
                    break
                pos = m.start() + 1
                g = m.groupdict()
                side = (chess.WHITE if g.get("white") else
                        chess.BLACK if g.get("black") else
                        (not student) if g.get("opp") else student)
                verb = g.get("verb") or ""
                for san in _SIDE_SAN_RX.findall(g["sans"]):
                    names_move = (verb.lower() in ("was", "is") and bool(
                        _SIDE_MOVE_NOUN_RX.search(
                            sentence[m.start():m.start("verb")])))
                    if _SIDE_BARE_SQUARE_RX.match(san) and (
                            not (_SIDE_PAWN_VERB_RX.match(verb) or names_move)
                            or re.search(r"\b(?:to|on)\s*$",
                                         sentence[:m.start("sans")], re.I)):
                        continue
                    judge(side, san, sentence, m.start("sans"),
                          not verb or bool(_SIDE_PAST_RX.match(verb)),
                          bool(_SIDE_REALLY_PLAYED_RX.match(verb)
                               if verb and verb.lower() != "was" else
                               re.search(r"\blast\b", m.group(0), re.I)))
    return out


def verify_position_text(caption: str, facts: Dict[str, Any]) -> List[Dict[str, str]]:
    """The checks that need a position and no played move.

    `facts["fen_before"]` is the board the student is looking at now. Used by
    Coach Chat, where he may ask before anything has been played.
    """
    if not (caption or "").strip():
        return []
    try:
        board = chess.Board(facts["fen_before"])
    except Exception as exc:
        return [{"check": "unverified_board",
                 "detail": f"the position could not be read: {type(exc).__name__}"}]
    return (_check_piece_on_square(caption, board, facts)
            + _check_move_side(caption, facts))


_ATTACK_COUNT_RX = re.compile(
    r"\b(\d+)\s+opponent pieces are aimed at your king on\s+([a-h][1-8])\b",
    re.I,
)


def _check_attack_count(caption: str, post: chess.Board) -> List[Dict[str, str]]:
    match = _ATTACK_COUNT_RX.search(caption)
    if not match:
        return []
    expected = int(match.group(1))
    square = chess.parse_square(match.group(2).lower())
    mover = not post.turn
    king_square = post.king(mover)
    actual = len(post.attackers(not mover, square))
    if king_square != square or actual != expected:
        return [{
            "check": "attack_count",
            "detail": (
                f"claims {expected} attackers on the king at {match.group(2).lower()}, "
                f"but the post-move board has {actual}"
            ),
        }]
    return []


def _board_post(facts: Dict[str, Any]) -> chess.Board:
    """Board the user is looking at: after the move that was played."""
    b = chess.Board(facts["fen_before"])
    b.push_san(facts["move_san"])
    return b


def _stored_capture_claims(
    facts: Dict[str, Any],
) -> set[tuple[str, str]]:
    """Piece/square pairs proved at the exact capture ply of a stored line."""
    claims: set[tuple[str, str]] = set()
    for first_key, continuation_key in (
        ("move_san", "pv_after_played"),
        ("best_move_san", "pv_after_best"),
    ):
        _, entries, complete = _replay_branch(
            facts,
            first_key=first_key,
            continuation_key=continuation_key,
        )
        if not complete:
            continue
        for entry in entries:
            captured = entry.get("captured_piece")
            if captured is None:
                continue
            claims.add(
                (
                    _PNAME[captured.piece_type],
                    chess.square_name(entry["capture_square"]),
                )
            )
    return claims


def _is_stored_capture_phrase(caption: str, start: int) -> bool:
    prefix = caption[max(0, start - 24):start]
    return bool(
        re.search(
            r"\b(?:takes?|captures?|wins?|won|removes?)\s+(?:the\s+)?$",
            prefix,
            re.I,
        )
    )


# A relation the better move makes, judged on the board the better move makes.
#
# Mohit 2026-11-06, Rxe7 of 3628ebef move 32: R12 wrote "Re6+ was better -- it
# also hits the knight on e7" and the verifier threw the sentence away. It
# judged "the knight on e7" on the board AFTER the played Rxe7, where the
# player's own rook stands on e7 because it has just taken that knight. The
# capture hatch above covers takes / captures / wins / removes only; this is
# the same wrong-board defect one verb family over. Measured on the stored
# cards 2026-11-06: 15,604 captions had been replaced by the bare severity
# line (5,108 user, 10,496 opponent); which share is this shape is what the
# dry-run re-render after this change reports.
#
# Narrow on purpose, like the capture hatch: the claim must follow one of the
# relation verbs below, sit in a sentence that names the better move, and the
# board after the better move must show the named piece on the square with
# the better move's piece attacking it (its own piece, for the defend verbs).
# caption_pipeline's Phase 2 still asks whether an attack claim survives the
# opponent's reply. Nothing here can clear a claim the board does not prove.
_RELATION_ATTACK_RX = re.compile(
    r"\b(?:hits?|attacks?|threatens?|targets?|eyes?|pressures?)\s+(?:the\s+)?"
    r"(?:undefended\s+|loose\s+|hanging\s+|weak\s+)?$", re.I)
_RELATION_DEFEND_RX = re.compile(
    r"\b(?:defends?|protects?|covers?|guards?|supports?)\s+(?:the\s+)?"
    r"(?:undefended\s+|loose\s+|hanging\s+|weak\s+)?$", re.I)


def _relation_kind(caption: str, start: int):
    prefix = caption[max(0, start - 28):start]
    if _RELATION_ATTACK_RX.search(prefix):
        return "attacks"
    if _RELATION_DEFEND_RX.search(prefix):
        return "defends"
    return None


def _sentence_lead(caption: str, start: int) -> str:
    """The text of the claim's own sentence before the claim."""
    lead = caption[:start]
    cut = max(lead.rfind(". "), lead.rfind("; "))
    return lead[cut + 1:] if cut >= 0 else lead


def _names_move(text: str, san) -> bool:
    """The move appears as its own token: Re6+ or Re6, never the e7 inside Rxe7."""
    core = re.sub(r"[+#!?]+$", "", str(san or ""))
    if not core:
        return False
    return re.search(r"(?<![A-Za-z0-9])" + re.escape(core) + r"[+#]?(?![A-Za-z0-9])", text) is not None


def best_move_relation_proves(caption: str, start: int, piece: str, square: str,
                              facts: Dict[str, Any]) -> bool:
    """Does the better move itself make the relation this claim states?

    True only when the claim follows a relation verb, its sentence names the
    better move, and on the board after the better move the named piece
    stands on the square and the better move's piece attacks (or, for the
    defend verbs, defends) it. Fails closed on anything it cannot replay.
    """
    kind = _relation_kind(caption, start)
    if kind is None:
        return False
    best = facts.get("best_move_san")
    fen = facts.get("fen_before")
    if not best or not fen or piece not in _PIECE:
        return False
    if not _names_move(_sentence_lead(caption, start), best):
        return False
    try:
        board = chess.Board(fen)
        move = board.parse_san(str(best))
        target_square = chess.parse_square(square)
    except Exception:
        return False
    mover = board.turn
    board.push(move)
    target = board.piece_at(target_square)
    if target is None or target.piece_type != _PIECE[piece]:
        return False
    if kind == "attacks" and target.color == mover:
        return False
    if kind == "defends" and target.color != mover:
        return False
    if target_square not in board.attacks(move.to_square):
        return False
    return _relation_survives_reply(board, move, target_square, target, kind,
                                    facts.get("pv_after_best"))


def _relation_survives_reply(board: chess.Board, move: chess.Move, target_square: int,
                             target: chess.Piece, kind: str, pv_after_best: Any) -> bool:
    """The reason must still be true after the opponent's first reply.

    Mohit 2026-10-03, on "Qb5 was better -- it wins the knight on e8": "the
    question is what is the best move for opponent after Qb5 ... as knight can
    be moved right?" A relation that is true on the board after the better
    move and gone one ply later was never the reason. Hand grade of fix 1,
    2026-11-06, 67523b9d m39: "Bxd4 was better -- it attacks the pawn on b6
    that nothing is guarding, and your bishop can take it next move", where
    the line's reply takes that bishop.

    `board` is the position after the better move. The reply is the first
    move of the stored line after it. An attack survives when the attacking
    piece, the target and the line between them are all still there. A
    defence survives when the defender is still there and either still guards
    the piece or can take back on its square. With no stored reply, or one
    that does not replay, the board alone decides, as it did before.
    """
    try:
        reply_san = str(list(pv_after_best or [])[0])
    except Exception:
        return True
    if not reply_san:
        return True
    try:
        reply = board.parse_san(reply_san)
    except Exception:
        return True
    actor_before = board.piece_at(move.to_square)
    after = board.copy()
    after.push(reply)
    actor = after.piece_at(move.to_square)
    if (actor is None or actor_before is None or actor.color != actor_before.color
            or actor.piece_type != actor_before.piece_type):
        return False                          # the piece that made the relation was taken
    still_sees = target_square in after.attacks(move.to_square)
    now = after.piece_at(target_square)
    same_piece = (now is not None and now.color == target.color
                  and now.piece_type == target.piece_type)
    if kind == "attacks":
        return same_piece and still_sees      # it moved away, was traded off, or the line closed
    if same_piece:
        return still_sees
    # The defended piece was taken on its square: the defence held if the
    # defender can take back there.
    return now is not None and now.color != target.color and still_sees


def _check_piece_on_square(
    caption: str,
    post: chess.Board,
    facts: Dict[str, Any],
    *,
    strict_v2: bool = False,
) -> List[Dict[str, str]]:
    """'<piece> on <sq>' must match the board the user sees. Current-location
    claims only — skip 'to/jumps to/plays' (those are future moves)."""
    out = []
    stored_captures = _stored_capture_claims(facts) if strict_v2 else set()
    # The better move's own capture, proved at its own ply off fen_before.
    #
    # Unlike the union above this is NOT gated on strict_v2, because the
    # player-facing caller -- game_decryption_v5_service's
    # VERIFY_SOFTENED gate -- calls verify_caption WITHOUT strict_v2, so
    # for it the hatch did not exist at all. A true sentence about the
    # recommended move died there:
    #
    #     "Qxd4 was a small mistake. exd4 was better -- it takes the
    #      knight on d4."
    #
    # exd4 does take the knight on d4. The board the caption is audited
    # against is the one AFTER the played move, and the player's own Qxd4
    # is standing on d4 by then. Measured over 60 games: 24 cards
    # collapsed to the bare severity line, 4 of them this shape, every
    # one a free-capture lesson.
    #
    # Turning this on for V1 is a correctness change, not a strictness
    # one: it can only ever clear a claim the board proves at that ply,
    # and binding it to the ply makes it safer than the strict_v2 union,
    # which is what cleared the en-passant "pawn on c6".
    best_pair = best_move_capture_pair(
        facts.get("fen_before") or "", facts.get("best_move_san"))
    for m in re.finditer(r"\b(knight|bishop|rook|queen|king|pawn)\s+on\s+([a-h][1-8])\b",
                         caption, re.I):
        pc, sq = m.group(1).lower(), m.group(2).lower()
        if _is_stored_capture_phrase(caption, m.start()) and (
            (pc, sq) == best_pair
            # ...or the sentence names a move that captures it at its own
            # ply. Mohit's fork-trick card turns on this: Nxe4 takes the
            # PAWN on e4, and the knight the caption names is the one
            # 5.Nxe4 puts there, won back by dxe4 four plies in.
            or _claim_names_a_proved_capture(caption, m.start(), pc, sq, facts)
            or (strict_v2 and (pc, sq) in stored_captures)
        ):
            continue
        # "Re6+ was better -- it also hits the knight on e7": the relation the
        # better move makes, proved on the board it makes it on.
        if best_move_relation_proves(caption, m.start(), pc, sq, facts):
            continue
        pa = post.piece_at(chess.parse_square(sq))
        if pa is None or pa.piece_type != _PIECE[pc]:
            actual = _PNAME.get(pa.piece_type, "nothing") if pa else "nothing"
            out.append({"check": "piece_on_square",
                        "detail": f"says '{pc} on {sq}' but {sq} holds {actual}"})
    return out


def _recommended_capture(facts: Dict[str, Any]):
    """The capture the caption is justifying: best move (user) or the student's
    punishing reply (opponent move). Returns (base_board, move) or (None, None)."""
    b = chess.Board(facts["fen_before"])
    try:
        if facts.get("is_user_move"):
            san = facts.get("best_move_san")
            base = b
        else:
            b.push_san(facts["move_san"])
            pv = facts.get("pv_after_played") or []
            san = pv[0] if pv else None
            base = b
        if not san:
            return (None, None)
        mv = base.parse_san(san)
        return (base, mv) if base.is_capture(mv) else (None, None)
    except Exception:
        return (None, None)


def _sentence_around(text: str, index: int) -> str:
    """The one sentence a match sits in."""
    lead = text[:index]
    start = max(lead.rfind(". "), lead.rfind("; "), lead.rfind("! "))
    start = start + 2 if start >= 0 else 0
    tail = text.find(". ", index)
    end = tail if tail >= 0 else len(text)
    return text[start:end]


def _check_free(caption: str, facts: Dict[str, Any]) -> List[Dict[str, str]]:
    if not _FREE_RX.search(caption):
        return []
    base, mv = _recommended_capture(facts)
    if mv is None:
        return []
    defs = base.attackers(not base.turn, mv.to_square)
    if not defs:
        return []
    sq = chess.square_name(mv.to_square)

    # The claim has to be ABOUT this capture. Every caption carries a
    # closing coaching principle, and those are generic imperatives:
    #
    #     "Rxf5 is a serious mistake. exf5 was better -- it takes the pawn
    #      on f5. Before every move, look for a free piece to take."
    #
    # "a free piece" there is advice for next time, not an assertion that
    # f5 is free, and f5 IS defended -- so the whole caption was thrown
    # away over a sentence that makes no claim about the position. The
    # test is not phrasing: a sentence that never names this move or this
    # square cannot be saying this capture is free.
    named = {sq}
    for key in ("best_move_san", "move_san"):
        san = facts.get(key)
        if san:
            named.add(str(san))
    for m in _FREE_RX.finditer(caption):
        sentence = _sentence_around(caption, m.start())
        if any(token in sentence for token in named):
            return [{"check": "free_when_defended",
                     "detail": f"calls it free/won but {sq} is defended by "
                               f"{[chess.square_name(s) for s in defs]} — the win is a tactic, not a free grab"}]
    return []


def _check_no_recapture(caption: str, facts: Dict[str, Any]) -> List[Dict[str, str]]:
    if not _NORECAP_RX.search(caption):
        return []
    if facts.get("is_user_move"):
        return []  # 'no recapture' framing applies to an opponent capture
    try:
        b = chess.Board(facts["fen_before"])
        mv = b.parse_san(facts["move_san"])
        if not b.is_capture(mv):
            return []
        tgt = mv.to_square
        b.push(mv)
        recaps = [m for m in b.legal_moves if m.to_square == tgt and b.is_capture(m)]
        if recaps:
            return [{"check": "no_recapture",
                     "detail": f"says 'no recapture' but you can recapture on "
                               f"{chess.square_name(tgt)} ({[b.san(m) for m in recaps]})"}]
    except Exception:
        pass
    return []


def _check_mate(
    caption: str,
    facts: Dict[str, Any],
    *,
    strict_v2: bool = False,
) -> List[Dict[str, str]]:
    if not _MATE_RX.search(caption):
        return []
    # A named trap whose own line was replayed to checkmate. The words must say
    # it is the trap's line: every sentence that talks about mate names it.
    if facts.get("trap_line_mate") and all(
            "trap" in _sentence_around(caption, m.start()).lower()
            for m in _MATE_RX.finditer(caption)):
        return []

    evidence = facts.get("mate_threat_evidence")
    transition = evidence.get("transition") if isinstance(evidence, dict) else None
    violations: List[Dict[str, str]] = []
    claimed_transition = None
    if _MATE_ALREADY_RX.search(caption):
        claimed_transition = "already_lost"
    elif _MATE_ALLOWED_RX.search(caption):
        claimed_transition = "allowed"
    elif _MATE_MISSED_RX.search(caption):
        claimed_transition = "missed"
    elif _MATE_PRESERVED_RX.search(caption):
        claimed_transition = "preserved"
    elif _MATE_DELIVERED_RX.search(caption):
        claimed_transition = "delivered"

    if strict_v2 and transition not in {
        "delivered", "preserved", "missed", "allowed", "already_lost"
    }:
        return [{
            "check": "mate_direction",
            "detail": "mate language has no branch-owned transition evidence",
        }]
    if claimed_transition and transition and claimed_transition != transition:
        violations.append({
            "check": "mate_direction",
            "detail": (
                f"caption says {claimed_transition}, but stored branch evidence "
                f"proves {transition}"
            ),
        })

    # Independently reconstruct the transition from the raw stored branches.
    # The rendered verifier does not trust the extractor's transition merely
    # because it is present in the same packet.
    if strict_v2 and transition:
        try:
            from services.stored_line_verifier import replay_stored_line

            start = chess.Board(facts["fen_before"])
            mover = start.turn
            opponent = not mover
            played = replay_stored_line(
                start,
                facts.get("move_san"),
                facts.get("pv_after_played") or (),
            )
            best = replay_stored_line(
                start,
                facts.get("best_move_san"),
                facts.get("pv_after_best") or (),
            )

            def eval_side(value: Any):
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    return None
                if abs(value) < 9000:
                    return None
                return chess.WHITE if value > 0 else chess.BLACK

            def proves(replay, value: Any, side: chess.Color) -> bool:
                exact = (
                    replay.complete
                    and replay.checkmate
                    and replay.checkmating_color == side
                )
                return bool(exact or eval_side(value) == side)

            played_mover = proves(played, facts.get("eval_after_cp"), mover)
            played_opponent = proves(
                played, facts.get("eval_after_cp"), opponent
            )
            best_mover = proves(best, facts.get("eval_before_cp"), mover)
            best_opponent = proves(best, facts.get("eval_before_cp"), opponent)

            after = start.copy(stack=False)
            move = after.parse_san(str(facts.get("move_san") or ""))
            after.push(move)
            if after.is_checkmate():
                reconstructed = "delivered"
            elif played_opponent:
                reconstructed = "already_lost" if best_opponent else "allowed"
            elif played_mover:
                reconstructed = "preserved"
            elif best_mover:
                reconstructed = "missed"
            elif best_opponent:
                reconstructed = "already_lost"
            else:
                reconstructed = None
            if reconstructed != transition:
                violations.append({
                    "check": "mate_direction",
                    "detail": (
                        f"branch evidence says {transition}, but independent "
                        f"replay reconstructs {reconstructed or 'no proven mate'}"
                    ),
                })
        except Exception as exc:
            violations.append({
                "check": "mate_direction",
                "detail": (
                    "mate branches could not be independently replayed: "
                    f"{type(exc).__name__}"
                ),
            })

    explicit_mates = {
        match.group(1)
        for match in _EXPLICIT_MATE_SAN_RX.finditer(caption)
    }
    if strict_v2 and explicit_mates:
        try:
            from services.stored_line_verifier import replay_stored_line

            start = chess.Board(facts["fen_before"])
            terminal_mates = set()
            for first_key, continuation_key in (
                ("move_san", "pv_after_played"),
                ("best_move_san", "pv_after_best"),
            ):
                first = facts.get(first_key)
                if not first:
                    continue
                replay = replay_stored_line(
                    start,
                    first,
                    facts.get(continuation_key) or (),
                )
                if (
                    replay.complete
                    and replay.checkmate
                    and replay.replayed_san
                ):
                    terminal_mates.add(
                        replay.replayed_san[-1].rstrip("+#")
                    )
            unsupported = sorted(explicit_mates - terminal_mates)
            if unsupported:
                violations.append({
                    "check": "mate",
                    "detail": (
                        "claims "
                        + ", ".join(f"{san}#" for san in unsupported)
                        + " is checkmate, but no complete stored branch ends "
                        "in that mate"
                    ),
                })
            return violations
        except Exception:
            violations.append({
                "check": "mate",
                "detail": "explicit mating line could not be verified",
            })
            return violations
    if strict_v2 and transition:
        # Direction and the supporting branch were checked above. Captions such
        # as "misses mate in 2" do not claim that the first move itself mates.
        return violations
    # When the OPPONENT is the one mating, the mating line is theirs -- it is
    # pv_after_played, not our best move. This branch used to assume any mate
    # mention on a user move meant "our best move mates", so it rejected
    # "Bxd5 allows mate in 2." with "claims checkmate but c3 is not mate" and
    # every allowed-mate caption got replaced by the safe floor. Found
    # 2026-09-20 by running a KNOWN-GOOD control caption through the verifier
    # and watching it fail. The proof requirement is unchanged: the stored
    # line still has to reach an actual checkmate on the board.
    opponent_mates = (claimed_transition in {"allowed", "already_lost"}
                      or transition in {"allowed", "already_lost"})
    if opponent_mates:
        # FAIL CLOSED. The first version of this returned "no violation" when
        # the stored line was empty or unparseable, and 6,632 captions passed
        # while their line never reached mate. A verifier that cannot prove a
        # claim must reject it, not wave it through.
        unproven = [{
            "check": "mate",
            "detail": ("claims the opponent mates, but the stored line does "
                       "not reach checkmate"),
        }]
        pv = list(facts.get("pv_after_played") or [])
        if not pv:
            return violations + unproven
        try:
            # pv_after_played begins AFTER our move, so the played move has to
            # go on the board first. Replaying it from fen_before was rejecting
            # true claims -- and only "worked" earlier because the exception
            # fell through to a pass.
            b = chess.Board(facts["fen_before"])
            played = facts.get("move_san")
            if played:
                b.push_san(str(played))
            for san in pv[:12]:
                b.push_san(str(san))
                if b.is_checkmate():
                    return violations
        except Exception:  # noqa: BLE001
            return violations + unproven
        return violations + unproven

    # A mate claim does not have to mean "this move IS mate". The template
    # that produces most of them says the move "starts a line that forces
    # mate" -- the mate lands at the END of the line. Testing only the
    # first move asked the wrong question and rejected true captions: of
    # 160 mate rejections measured over 150 games, 113 blamed a move that
    # was not played, 65 of those being "X missed a checkmate. Y starts a
    # line that forces mate."
    #
    # So walk the line the claim belongs to, exactly as the opponent-mates
    # branch above walks pv_after_played. The proof requirement is
    # unchanged and still FAILS CLOSED: the line has to reach an actual
    # checkmate delivered by the side the caption credits, or the claim is
    # rejected.
    try:
        start = chess.Board(facts["fen_before"])
        mover = start.turn
        if facts.get("is_user_move"):
            # The user's own best line: "you missed a mate here."
            first = facts.get("best_move_san") or facts.get("move_san")
            rest = list(facts.get("pv_after_best") or ())
            mating_side = mover
        else:
            # An opponent move with no allowed/already wording: the mate, if
            # any, is theirs and lives in the line after what they played.
            first = facts.get("move_san")
            rest = list(facts.get("pv_after_played") or ())
            mating_side = mover
        if not first:
            return []
        b = start.copy(stack=False)
        b.push_san(str(first))
        if b.is_checkmate() and b.turn != mating_side:
            return []
        for san in rest[:12]:
            b.push_san(str(san))
            if b.is_checkmate():
                # In a finished position the side to move is the mated one.
                if b.turn != mating_side:
                    return []
                break
        return [{"check": "mate",
                 "detail": (f"claims checkmate but the line from {first} does "
                            f"not reach a mate delivered by the mover")}]
    except Exception:
        # An unreplayable line is not proof. Returning clean here is how
        # 6,632 captions once passed with lines that never mated.
        return [{"check": "mate",
                 "detail": "mate claim could not be replayed on the board"}]


_OUTPOST_RX = re.compile(r"\boutpost\b|no pawn can chase", re.I)


_CENTRAL_OUTPOST_SQ = {chess.square(f, r) for f in range(2, 6) for r in range(2, 6)}  # c3..f6


def _move_is_outpost(board: "chess.Board", mv: "chess.Move") -> bool:
    """Independent re-derivation of the outpost claim, matching the CANONICAL definition
    (a rim knight is NOT an outpost — that was the bug): knight to a CENTRAL square
    (files c-f), DEFENDED by an own piece, and NOT currently attacked by an enemy pawn."""
    pc = board.piece_at(mv.from_square)
    if pc is None or pc.piece_type != chess.KNIGHT:
        return False
    if mv.to_square not in _CENTRAL_OUTPOST_SQ:
        return False
    us = pc.color
    them = not us
    b = board.copy()
    try:
        b.push(mv)
    except Exception:
        return False
    # must be defended by an own piece (other than the knight itself)
    if not any(d != mv.to_square for d in b.attackers(us, mv.to_square)):
        return False
    # must not be currently attacked by an enemy pawn
    kf, kr = chess.square_file(mv.to_square), chess.square_rank(mv.to_square)
    par = kr + (1 if them == chess.BLACK else -1)
    if 0 <= par <= 7:
        for df in (-1, 1):
            af = kf + df
            if 0 <= af <= 7:
                p = b.piece_at(chess.square(af, par))
                if p and p.color == them and p.piece_type == chess.PAWN:
                    return False
    return True


def _check_outpost(caption: str, facts: Dict[str, Any]) -> List[Dict[str, str]]:
    if not _OUTPOST_RX.search(caption):
        return []
    cands = []
    try:
        b = chess.Board(facts["fen_before"])
        for san in (facts.get("move_san"), facts.get("best_move_san")):
            if san:
                try:
                    cands.append((b, b.parse_san(san)))
                except Exception:
                    pass
    except Exception:
        pass
    fa = facts.get("fen_after")
    if fa and facts.get("user_best_reply_san"):
        try:
            ba = chess.Board(fa)
            cands.append((ba, ba.parse_san(facts["user_best_reply_san"])))
        except Exception:
            pass
    if cands and not any(_move_is_outpost(bd, mv) for bd, mv in cands):
        return [{"check": "outpost",
                 "detail": "claims an outpost but no candidate move posts a knight no pawn can chase"}]
    return []


_QUEEN_CHASE_RX = re.compile(r"queen gets chased|queen.*(chase|hits it and it must move)", re.I)


def _check_queen_chased(caption: str, facts: Dict[str, Any]) -> List[Dict[str, str]]:
    """Independent re-derivation: the played move is a QUEEN move, and the opponent's
    reply is a NON-capturing pawn/knight/bishop that attacks the queen's square (so it
    must move). Catches a 'queen chased' claim on a non-queen move or a non-attacking reply."""
    if not _QUEEN_CHASE_RX.search(caption):
        return []
    try:
        b = chess.Board(facts["fen_before"])
        mv = b.parse_san(facts["move_san"])
        pc = b.piece_at(mv.from_square)
        if pc is None or pc.piece_type != chess.QUEEN:
            return [{"check": "queen_chased", "detail": "says queen chased but the move isn't a queen move"}]
        pv = facts.get("pv_after_played") or []
        if not pv:
            return []  # no reply to check against → don't flag
        ba = chess.Board(facts["fen_after"])
        rmv = ba.parse_san(pv[0])
        rpc = ba.piece_at(rmv.from_square)
        is_cap = ba.is_capture(rmv)
        ba.push(rmv)
        if not (rpc and rpc.piece_type in (chess.PAWN, chess.KNIGHT, chess.BISHOP)
                and not is_cap and mv.to_square in ba.attacks(rmv.to_square)):
            return [{"check": "queen_chased",
                     "detail": "says queen chased but the reply doesn't attack the queen with a lower piece"}]
    except Exception:
        return []
    return []


# "allows/lets <SAN>" — the named opponent reply must be LEGAL on the board the
# user now faces (after the played move). Guards the lost-position-floor variant
# that names the punishment move, and any existing "lets Bxe5 win" caption.
_ALLOWS_RX = re.compile(
    r"\b(?:allows|lets)\s+"
    r"(O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?)\b"
)


def _check_allows(caption: str, post: chess.Board) -> List[Dict[str, str]]:
    out = []
    for m in _ALLOWS_RX.finditer(caption):
        san = m.group(1)
        try:
            post.parse_san(san)  # raises if illegal / ambiguous in this position
        except Exception:
            out.append({"check": "allows_illegal",
                        "detail": f"says 'allows {san}' but {san} is not a legal reply here"})
    return out


_KING_CENTER_RX = re.compile(r"king in the cent(?:er|re)", re.I)


def _check_king_center(caption: str, post: chess.Board) -> List[Dict[str, str]]:
    """'leaves your king in the center' — the MOVER's king must actually be
    central (files c-f) on its home rank in the position the user now faces."""
    if not _KING_CENTER_RX.search(caption):
        return []
    mover = not post.turn  # post is after the played move → opponent to move
    ksq = post.king(mover)
    if ksq is None:
        return []
    home_rank = 0 if mover == chess.WHITE else 7
    central = (2 <= chess.square_file(ksq) <= 5) and (chess.square_rank(ksq) == home_rank)
    if not central:
        return [{"check": "king_not_central",
                 "detail": f"says 'king in the center' but the king is on {chess.square_name(ksq)}"}]
    return []


def verify_caption(
    caption: str,
    facts: Dict[str, Any],
    *,
    strict_v2: bool = False,
) -> List[Dict[str, str]]:
    """Return board-verified violations while preserving deployed V1 by default.

    ``strict_v2`` is opt-in for Quality V2 evidence and gold construction. The
    player-facing V1 narrator calls this function without that option, so a
    default-off Quality V2 deployment remains byte-compatible.
    """
    if not caption or not (caption or "").strip():
        return []
    try:
        post = _board_post(facts)
    except Exception as exc:
        # A malformed or incomplete evidence packet is not proof. Returning clean
        # here used to let claims escape merely because the verifier could not
        # reconstruct the position.
        if strict_v2:
            return [{
                "check": "unverified_board",
                "detail": f"caption evidence could not be reconstructed: {type(exc).__name__}",
            }]
        return []
    base = (_check_piece_on_square(
                caption, post, facts, strict_v2=strict_v2
            )
            + _check_free(caption, facts)
            + _check_no_recapture(caption, facts)
            + _check_mate(caption, facts, strict_v2=strict_v2)
            + _check_outpost(caption, facts)
            + _check_queen_chased(caption, facts)
            + _check_allows(caption, post)
            + _check_king_center(caption, post))
    if not strict_v2:
        return base
    return (base
            + _check_forcing_move(caption, facts)
            + _check_forced_reply(caption, facts)
            + _check_unsound_opening_praise(caption, facts)
            + _check_false_sacrifice(caption, facts)
            + _check_exchange_sequence(caption, facts)
            + _check_unsupported_material_loss(caption, facts)
            + _check_attack_count(caption, post)
            + _check_move_side(caption, facts))
