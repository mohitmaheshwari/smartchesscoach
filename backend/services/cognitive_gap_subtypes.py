"""
Cognitive-gap subtype classifiers — board-verified for all 8 remaining
cognitive_gap tags (piece_safety lives in move_observation_deriver.py
for historical reasons; may consolidate later).

Every classifier:
  - Takes the same signature: (mv, opponent_previous, opp_next, board_context)
  - Returns (subtype_str, severity_str) or (None, None) if the event
    doesn't cleanly match any subtype (falls back to a generic label)
  - Uses python-chess to VERIFY, not upstream analyzer flags
  - Never trusts cct_is_capture / cct_forcing (SAN 'x' / '+' / '#' instead)

See docs/all_cognitive_gap_subtypes_scope.md for taxonomy + severity rules.
"""
from typing import Any, Dict, Optional, Tuple

import chess

# Safe at module scope: allowed_mate_detector imports only chess and typing,
# so there is no cycle back into services.
from services.allowed_mate_detector import detect_allowed_mate


_PIECE_VALUES = {"p": 100, "n": 300, "b": 300, "r": 500, "q": 900, "k": 0}
_SEVERITY_LEVELS = ["minor", "moderate", "critical"]


def _san_forcing(san: str) -> bool:
    """SAN indicates the move is forcing (capture, check, mate)."""
    if not isinstance(san, str):
        return False
    return "x" in san or san.endswith("+") or san.endswith("#")


def mover_cp(mv: Dict[str, Any], cp: Any) -> Optional[int]:
    """A stored eval from the point of view of the side that made this move.

    move_evaluations store eval_before / eval_after from WHITE's side
    (stockfish_service flips only for cp_loss), so every "already hopeless"
    or "it got worse" test must flip for Black. Before 2026-11-10 three tests
    here compared the raw value: for Black they skipped the positions Black
    was winning and kept the ones Black had already lost.
    """
    if cp is None:
        return None
    try:
        value = int(cp)
    except (TypeError, ValueError):
        return None
    parts = str(mv.get("fen_before") or "").split(" ")
    return -value if len(parts) > 1 and parts[1] == "b" else value


def _promote_severity(base: str, mv: Dict[str, Any]) -> str:
    """Same promotion rules as piece_safety: blunder | material-loss | high-cp-not-hopeless."""
    idx = _SEVERITY_LEVELS.index(base) if base in _SEVERITY_LEVELS else 0
    cp = mv.get("cp_loss") or 0
    eb = mover_cp(mv, mv.get("eval_before")) or 0
    promote = False
    if mv.get("evaluation") == "blunder":
        promote = True
    elif cp >= 400 and eb >= -300:
        promote = True
    if promote:
        idx = min(idx + 1, len(_SEVERITY_LEVELS) - 1)
    return _SEVERITY_LEVELS[idx]


def _piece_moved(fen: str, uci: str) -> Optional[chess.Piece]:
    if not fen or not uci or len(uci) < 4:
        return None
    try:
        return chess.Board(fen).piece_at(chess.Move.from_uci(uci).from_square)
    except Exception:
        return None


def _board_after(fen: str, uci: str) -> Optional[chess.Board]:
    if not fen or not uci or len(uci) < 4:
        return None
    try:
        b = chess.Board(fen)
        b.push(chess.Move.from_uci(uci))
        return b
    except Exception:
        return None


# ─── KING_SAFETY ──────────────────────────────────────────────────────
# 2026-07-02 v2: tightened after Mohit found the classifier over-fires on
# already-lost positions and endgame king walks. Now:
#   - Skip events where eval_before < -300 (already hopeless — noise, not signal)
#   - Endgame king moves are NOT king_safety events (see should_reroute_king_safety_to_endgame)


def _is_endgame_board(board: chess.Board) -> bool:
    """Heuristic: no queens on board AND ≤4 non-king/pawn pieces per side."""
    piece_map = board.piece_map()
    if any(p.piece_type == chess.QUEEN for p in piece_map.values()):
        return False
    n_w = sum(1 for p in piece_map.values() if p.color == chess.WHITE and p.piece_type not in (chess.PAWN, chess.KING))
    n_b = sum(1 for p in piece_map.values() if p.color == chess.BLACK and p.piece_type not in (chess.PAWN, chess.KING))
    return n_w <= 3 and n_b <= 3


def should_reroute_king_safety_to_endgame(mv) -> bool:
    """Return True if this event was tagged king_safety but is actually an
    endgame king move (should be classified under endgame_technique instead).

    Called by the deriver before classify_king_safety(), to reclassify
    the missed_pattern itself."""
    fen = mv.get("fen_before")
    uci = mv.get("move_uci")
    if not fen or not uci:
        return False
    try:
        board = chess.Board(fen)
        move = chess.Move.from_uci(uci)
        piece_moved = board.piece_at(move.from_square)
        if piece_moved is None or piece_moved.piece_type != chess.KING:
            return False
        return _is_endgame_board(board)
    except Exception:
        return False


#: How close to the king a capture has to land to count as aimed at the king.
#: Tighter than the distance-2 ring the pressure count uses: that ring measures
#: whether pressure EXISTS, this measures whether the threat is at the king.
KING_ZONE = 1


def threatens_the_king(after_move, defender_colour) -> bool:
    """With the defender's move played, can the opponent now go at his KING?

    A check (mate in one is a check too), or a capture landing inside the
    king's own ring. Winning a loose piece on the other wing is a threat, but
    it is not an attack on the king, and a moment filed under king_safety has
    to be able to show the king in it.
    """
    king = after_move.king(defender_colour)
    if king is None:
        return False
    for reply in after_move.legal_moves:
        if after_move.gives_check(reply):
            return True
        if (after_move.is_capture(reply)
                and chess.square_distance(reply.to_square, king) <= KING_ZONE):
            return True
    return False


#: Project this on any move_observations read whose rows may be turned into
#: words, so `king_label_is_backed` can tell an old king label from a new one.
KING_LABEL_IDENTITY_FIELD = "deriver_identity.dependencies.cognitive_gap_subtypes"


def king_label_is_backed(row: Any) -> bool:
    """May a STORED ignored_king_attack be said to a student?

    The label is checked against the engine's reply only since 131699d70
    (king_threat_is_real). Rows derived before that carry the old label, which
    passed on any 3 attacked squares near the king: G-S11-32 m25/m27, G-S11-25
    m29 and G-S11-09 m18 all fail the new rule, and still led S11's week step
    "Not answering an attack on the king" on every day of the R148 gate.

    A row's deriver identity names the modules that made it. Rows made before
    this module was in that list (move_observation_deriver.py:132) are not
    trusted for this label: it fails closed until the row is re-derived
    (backfill_move_observations.py --rewrite-stale-identity). A row whose
    identity was not read at all is not trusted either, so a reader must
    project KING_LABEL_IDENTITY_FIELD. Every other label passes untouched.
    """
    if not isinstance(row, dict) or row.get("subtype") != "ignored_king_attack":
        return True
    if row.get(KING_LABEL_RECHECKED) is True:
        return True
    deps = (row.get("deriver_identity") or {}).get("dependencies") or {}
    return isinstance(deps, dict) and "cognitive_gap_subtypes" in deps


#: Set on an old row by `recheck_unbacked_king_rows` when the current rule,
#: run on the row's own stored engine line, still finds the king attacked.
KING_LABEL_RECHECKED = "_king_label_rechecked"


def recheck_unbacked_king_rows(rows: Any, lines: Any) -> int:
    """Run today's rule on old king rows, from their stored engine lines.

    `lines` maps (game_id, move_number, move_uci) to that move's stored
    `pv_after_played`. A row whose line shows the engine going at the king
    (king_threat_is_real) is marked backed; every other old king row stays
    unbacked, so it is dropped as before. Only the step the R148 fix added is
    re-run: the older gates were already passed when the row was labelled.
    Returns how many were kept. Mutates the rows; never raises."""
    kept = 0
    for row in rows or ():
        if king_label_is_backed(row):
            continue
        line = (lines or {}).get((row.get("game_id"), row.get("move_number"), row.get("move_uci")))
        try:
            board = chess.Board(row["fen_before"])
            mover = board.turn
            board.push(chess.Move.from_uci(row["move_uci"]))
            if king_threat_is_real(board, mover, line):
                row[KING_LABEL_RECHECKED] = True
                kept += 1
        except Exception:  # noqa: BLE001 - a row that does not replay stays dropped
            continue
    return kept


def without_unbacked_king_labels(rows: Any) -> list:
    """The rows, with an unbacked stored king label emptied (subtype None),
    so nothing downstream can name it. That is exactly what re-deriving the
    row gives (the king_safety category stays; only the subtype goes), so a
    reader sees the same thing before and after the backfill. A copy."""
    out = []
    for row in rows or ():
        out.append(row if king_label_is_backed(row) else {**row, "subtype": None})
    return out


def backed_king_label_query(query: Dict[str, Any]) -> Dict[str, Any]:
    """The same count query, counting a stored king label only when it is
    backed (see king_label_is_backed). Other queries come back unchanged."""
    if query.get("subtype") != "ignored_king_attack":
        return query
    return {**query, KING_LABEL_IDENTITY_FIELD: {"$exists": True}}


def king_threat_is_real(after_move, defender_colour, line) -> bool:
    """Did the ENGINE's answer to the defender's move go at his king?

    `threatens_the_king` asks whether ANY legal reply is a check or a capture
    next to the king. In a middlegame there nearly always is one, good or bad,
    so it passed on all three cohort moves where nothing was aimed at the king
    (17 Dec): G-S04-01 23.Qh6 on Qxc2+ / Bxb2+, G-S06-09 26...Bb7 on Rxg7+ /
    Rh3+, G-S07-14 18.Nh4 on Qxf2+ / Nxh2. A check the opponent should not
    play is not an attack on the king.

    So read the stored engine line after the played move (`pv_after_played`,
    which starts with the opponent's best reply): the king was under attack
    only if that first reply is a check or a capture in the king's own ring, or
    if the line ends in mate against him. No line, or a line that does not
    replay, means no king attack -- it fails closed like the pin and skewer
    gates, and the move gets no king label.
    """
    king = after_move.king(defender_colour)
    if king is None or not isinstance(line, list) or not line:
        return False
    b = after_move.copy()
    for i, token in enumerate(line):
        try:
            step = b.parse_san(str(token))
        except ValueError:
            try:
                step = chess.Move.from_uci(str(token))
            except ValueError:
                return False
            if step not in b.legal_moves:
                return False
        if i == 0:
            if b.turn == defender_colour:
                return False  # the line does not start with the opponent's reply
            if b.gives_check(step):
                return True
            if b.is_capture(step) and chess.square_distance(step.to_square, king) <= KING_ZONE:
                return True
        b.push(step)
        if b.is_checkmate():
            return b.turn == defender_colour
    return forced_king_attack(after_move, defender_colour, line)


#: A king attack that lands later counts only this close to the move, in plies.
FORCED_HIT_PLIES = 6
#: ...and only if the line then wins at least this much (or mates).
FORCED_WIN_PAWNS = 3
_KING_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def forced_king_attack(after_move, defender_colour, line) -> bool:
    """The engine's line goes at the king a little later, and the defender cannot dodge it.

    131699d70 counted only an attack on the very first reply, and so lost 16 of the cohort's
    king attacks that arrive a few moves later -- G-S09-04 Nc7 (f3 gxf3 Qxf2+ ... Nxf3+) among
    them. Coordinator's rule, 18 Dec: allow one only when the way to it is forced and it pays.
      - the check or king-ring capture comes within FORCED_HIT_PLIES;
      - before it the attacker makes at most ONE quiet move; every other move is a check or
        a capture;
      - every defender reply before it is forced: it answers a check, takes the piece that
        just moved, or is the only legal move;
      - the line then ends in mate against him, or the attacker is FORCED_WIN_PAWNS ahead.
    Measured on the 63 labels 131699d70 removed: 2 of the 16 late attacks come back, 0 of
    the 47 that never reach the king. Pawn storms that need a search of the defender's
    choices stay out (a new detector, deferred)."""
    king = after_move.king(defender_colour)
    if king is None or not isinstance(line, list) or not line:
        return False
    b = after_move.copy()
    hit, quiet, balance, prev = False, 0, 0, None
    for i, token in enumerate(line):
        try:
            step = b.parse_san(str(token))
        except ValueError:
            return False
        attacker = b.turn != defender_colour
        taken = b.piece_type_at(step.to_square) if b.is_capture(step) else None
        if not hit:
            if attacker:
                ring = taken is not None and chess.square_distance(step.to_square, b.king(defender_colour)) <= KING_ZONE
                if b.gives_check(step) or ring:
                    if i > FORCED_HIT_PLIES:
                        return False
                    hit = True
                elif taken is None:
                    quiet += 1
                    if quiet > 1:
                        return False
            else:
                forced = (b.is_check() or b.legal_moves.count() == 1
                          or (taken is not None and prev is not None and step.to_square == prev.to_square))
                if not forced:
                    return False
        if taken is not None:
            balance += _KING_VALUE[taken] if attacker else -_KING_VALUE[taken]
        b.push(step)
        prev = step
        if b.is_checkmate():
            return hit and b.turn == defender_colour
    return hit and balance >= FORCED_WIN_PAWNS


def classify_king_safety(mv, opponent_previous, opp_next) -> Tuple[Optional[str], Optional[str]]:
    fen = mv.get("fen_before")
    uci = mv.get("move_uci")
    san = mv.get("move") or ""
    if not fen or not uci:
        return (None, None)
    try:
        board = chess.Board(fen)
    except Exception:
        return (None, None)

    # ── allowed_mate_exact — the move walked into a mate PROVED by replaying
    # the stored continuation to a real board.is_checkmate().
    #
    # Wired 2026-12-04. Until then `services/allowed_mate_detector.py` had
    # exactly one caller in the product -- the admin review queue -- so it was
    # judged 55 times by a human, promoted to CAPTION grade on that evidence,
    # and never said a word to a player. A graded detector no surface calls is
    # not shipped, and the grade hides that rather than showing it.
    #
    # FIRST in this function, and above the already-hopeless gate below, for
    # two separate reasons.
    #
    # Precedence: every other subtype here is a PROXY for danger -- squares
    # attacked near the king, a flank pawn moved, a king still at home -- and
    # this one is the danger itself, already arrived. Telling a player they
    # "moved a pawn near their king" about the move that allowed mate in two
    # is true and useless.
    #
    # Above the gate: that gate drops anything at -300 or worse because a
    # king-safety PROXY means nothing when you are already losing. A proved
    # forced mate is not a proxy, and it is worth saying at -500. The
    # already-lost case the gate protects against is covered better by the
    # detector's own refusal, which is stricter about what it proves: it
    # abstains when the position was ALREADY mate-scored before the move
    # (66.5% of candidates), and that is the claim's real precondition.
    try:
        _mate = detect_allowed_mate(mv, "white" if board.turn == chess.WHITE
                                    else "black")
    except Exception:  # noqa: BLE001
        _mate = None
    if _mate:
        # Severity is not promoted from a base: being mated is terminal, so it
        # is critical by definition rather than by cp_loss -- which saturates
        # in these positions and is often absent entirely (25 of 25 sampled
        # allowed_mate fires stored cp_loss as None).
        return ("allowed_mate_exact", "critical")

    # ── Gate: skip already-hopeless positions (eval_before < -300).
    # A "king safety mistake" when you were already down a queen is not
    # a coaching moment. This is noise, not signal.
    eval_before = mover_cp(mv, mv.get("eval_before"))
    if eval_before is not None and eval_before < -300:
        return (None, None)

    move = chess.Move.from_uci(uci)
    piece_moved = board.piece_at(move.from_square)
    move_number = mv.get("move_number") or 0
    is_white = board.turn == chess.WHITE
    in_endgame = _is_endgame_board(board)


    # ── king_walked_into_attack — user king moved to a square with attackers > defenders.
    # ONLY in middlegame — in endgame this is endgame technique (should have been
    # rerouted before this call, but belt-and-suspenders here).
    if piece_moved and piece_moved.piece_type == chess.KING and not in_endgame:
        board.push(move)
        opp_col = board.turn
        n_att = len(list(board.attackers(opp_col, move.to_square)))
        n_def = len(list(board.attackers(not opp_col, move.to_square)))
        if n_att > n_def:
            return ("king_walked_into_attack", _promote_severity("critical", mv))
        # Reset board for further classifiers below
        board.pop()

    # ── ignored_king_attack — opp has SIGNIFICANT presence near user king
    # (3+ squares in the king ring are attacked by opp), user didn't
    # defend, and it's the middlegame. Middlegames naturally have some
    # opp pieces attacking near-king squares — requiring 3+ concentration
    # of attackers distinguishes REAL king-safety pressure from ambient
    # middlegame activity.
    king_sq = board.king(board.turn)
    if not in_endgame and king_sq is not None:
        opp_col = not board.turn
        n_attacked_squares_near_king = 0
        for sq in chess.SQUARES:
            if chess.square_distance(sq, king_sq) <= 2:
                if board.attackers(opp_col, sq):
                    n_attacked_squares_near_king += 1
        if (n_attacked_squares_near_king >= 3
                and not _san_forcing(san)
                and (mv.get("cp_loss") or 0) >= 150):
            # The label says the player IGNORED the attack, and the user-facing
            # wording is "your opponent had pieces near your king and you
            # didn't defend". Everything above tests the first half only: that
            # pressure exists, that the move was quiet, that it lost material.
            # None of it asks whether the move actually addressed the king.
            #
            # Measured over 900 games, change in attacked squares around the
            # king after the played move:
            #   -8..-1  18.3%   |   0  71.6%   |   +1 or more  10.1%
            #
            # So on 172 of 940 fires the player REDUCED the pressure on their
            # own king -- one of them by eight squares -- and was told they
            # ignored it. Same shape as the DEF_WALK_KING bug: the premise is
            # tested and the accusation is not.
            after_move = board.copy()
            try:
                after_move.push(move)
            except Exception:  # noqa: BLE001
                after_move = None
            if after_move is not None:
                # Measure around where the king ACTUALLY IS afterwards. Walking
                # the king off a pressured square is one of the commonest ways
                # to answer an attack, and scoring it against the square it
                # just left counts the escape as an ignored threat.
                king_sq_after = after_move.king(board.turn)
                attacked_after = 0
                if king_sq_after is not None:
                    for sq in chess.SQUARES:
                        if (chess.square_distance(sq, king_sq_after) <= 2
                                and after_move.attackers(opp_col, sq)):
                            attacked_after += 1
                if attacked_after < n_attacked_squares_near_king:
                    return (None, None)  # they did defend; say something else
                # And the threat has to be AT THE KING. Everything above counts
                # squares in the king's neighbourhood that the opponent happens
                # to attack, which in a middlegame is nearly always 3 or more --
                # a knight on f3 alone covers several. It never asks what the
                # opponent is actually threatening. So the label went on
                # G-S11-25 m29, where the threat was Qxa3 winning a loose
                # bishop, and on G-S11-09 m18, which was the student's OWN
                # missed mate. A moment filed under king_safety must be able to
                # show the king in it.
                #
                # "Some legal reply checks" was not enough either: a bad check
                # is always there. The engine's own reply has to go at the king
                # (king_threat_is_real, 17 Dec).
                if not king_threat_is_real(after_move, board.turn, mv.get("pv_after_played")):
                    return (None, None)
            return ("ignored_king_attack", _promote_severity("critical", mv))

    # ── king_in_center — king still on starting square past move 12
    if move_number > 12 and king_sq is not None and not in_endgame:
        home_king = chess.E1 if is_white else chess.E8
        if king_sq == home_king:
            central_pieces = sum(1 for sq in [chess.D4, chess.E4, chess.D5, chess.E5]
                                 if board.piece_at(sq))
            if central_pieces >= 2:
                return ("king_in_center", _promote_severity("moderate", mv))

    # ── weakened_shelter — flank pawn moved near king, and opp has
    # attackers close to the king (not just anywhere on the flank).
    # 2026-07-04: tightened to require attackers WITHIN 2 squares of king
    # (was "anywhere on the flank") — matches ignored_king_attack rule.
    if piece_moved and piece_moved.piece_type == chess.PAWN and king_sq is not None and not in_endgame:
        from_file = chess.square_file(move.from_square)
        king_file = chess.square_file(king_sq)
        if abs(from_file - king_file) <= 2 and from_file in (5, 6, 7, 0, 1, 2):
            opp_col = not board.turn
            n_attacked_near_king = 0
            for sq in chess.SQUARES:
                if chess.square_distance(sq, king_sq) <= 2:
                    if board.attackers(opp_col, sq):
                        n_attacked_near_king += 1
            if n_attacked_near_king >= 2 and (mv.get("cp_loss") or 0) >= 100:
                return ("weakened_shelter", _promote_severity("moderate", mv))

    return (None, None)


# ─── MISSED_TACTIC ────────────────────────────────────────────────────

def _best_move_uci(mv: Dict[str, Any]) -> Optional[str]:
    """Try to find the engine's best move UCI from various stored fields."""
    for key in ("best_move_uci", "best_move", "pv_best_uci"):
        v = mv.get(key)
        if isinstance(v, str) and len(v) >= 4 and v[0].isalpha() and v[1].isdigit():
            return v
    pv = mv.get("pv") or mv.get("best_line") or []
    if isinstance(pv, list) and pv:
        first = pv[0]
        if isinstance(first, str) and len(first) >= 4:
            return first
    return None


def _detect_tactic_on_move(board: chess.Board, move_uci: str) -> Optional[str]:
    """After this move is played on `board`, what tactic (if any) does it create?
    Returns 'fork', 'pin', 'skewer', 'discovered_attack', or None."""
    try:
        board = board.copy()
        move = chess.Move.from_uci(move_uci)
        piece = board.piece_at(move.from_square)
        board.push(move)
        if piece is None:
            return None

        opp_col = not (not board.turn)  # piece's color = mover's original turn
        # After push, board.turn = opponent. The moved piece belongs to (not board.turn).
        moved_color = not board.turn

        # ── FORK — moved piece attacks ≥2 opp pieces of value ≥300
        attacked_valuable = []
        for sq in board.attacks(move.to_square):
            p = board.piece_at(sq)
            if p and p.color != moved_color and _PIECE_VALUES.get(p.symbol().lower(), 0) >= 300:
                attacked_valuable.append(sq)
        if len(attacked_valuable) >= 2:
            return "fork"

        # ── PIN — moved piece pins an opp piece to a more valuable one behind it
        # Check ray attacks from moved piece
        piece_type = piece.piece_type
        if piece_type in (chess.BISHOP, chess.ROOK, chess.QUEEN):
            # For each opp piece attacked, check if there's a more valuable piece behind
            for direction in _sliding_directions(piece_type):
                pin_result = _check_line_pin_or_skewer(
                    board, move.to_square, direction, moved_color
                )
                if pin_result == "pin":
                    return "pin"
                if pin_result == "skewer":
                    return "skewer"

        # ── DISCOVERED_ATTACK — a piece other than the one that moved now attacks
        # a valuable opp piece. Check: any friendly slider whose line to opp piece
        # was previously blocked by the moved piece.
        for from_sq in [s for s in chess.SQUARES if board.piece_at(s) and
                        board.piece_at(s).color == moved_color and s != move.to_square]:
            attacker = board.piece_at(from_sq)
            if attacker.piece_type in (chess.BISHOP, chess.ROOK, chess.QUEEN):
                for tgt in board.attacks(from_sq):
                    tgt_p = board.piece_at(tgt)
                    if (tgt_p and tgt_p.color != moved_color
                        and _PIECE_VALUES.get(tgt_p.symbol().lower(), 0) >= 300):
                        # Was this line previously blocked by the moved piece?
                        if _squares_between_contains(from_sq, tgt, move.from_square):
                            return "discovered_attack"
        return None
    except Exception:
        return None


def _sliding_directions(piece_type):
    if piece_type == chess.BISHOP:
        return [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    if piece_type == chess.ROOK:
        return [(1, 0), (-1, 0), (0, 1), (0, -1)]
    if piece_type == chess.QUEEN:
        return [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
    return []


# For ALIGNMENT, the king is the most valuable thing on the board: a piece
# standing in front of it is pinned, and the king standing in front of
# anything is a skewer. _PIECE_VALUES scores the king 0, which is right for
# material and inverts both motifs here -- a knight pinned to its king scored
# 300 in front and 0 behind, so it came back "skewer", and a king in front of
# a rook came back "pin". Every king pin and king skewer was labelled as the
# other one. detector_quality's shape:skewer entry claims this ordering was
# corrected; that correction landed in chess_brain/detector_registry.py and
# never reached this helper. Found 2026-09-20 building the pin/skewer puzzles,
# by running a position where the pin was proven (the knight had zero legal
# moves) and getting nothing back.
_ALIGNMENT_VALUES = dict(_PIECE_VALUES, k=10000)


def _check_line_pin_or_skewer(board, from_sq, direction, mover_color):
    """Along `direction` from `from_sq`, find first opp piece; if a MORE valuable
    opp piece is next in line → pin. If LESS valuable → skewer."""
    df, dr = direction
    f = chess.square_file(from_sq) + df
    r = chess.square_rank(from_sq) + dr
    first_piece = None
    first_val = 0
    while 0 <= f < 8 and 0 <= r < 8:
        sq = chess.square(f, r)
        p = board.piece_at(sq)
        if p:
            v = _ALIGNMENT_VALUES.get(p.symbol().lower(), 0)
            if p.color == mover_color:
                return None  # blocked
            if first_piece is None:
                first_piece = p
                first_val = v
            else:
                # Second opp piece found
                second_val = v
                if second_val > first_val:
                    return "pin"
                if second_val < first_val:
                    return "skewer"
                return None
        f += df
        r += dr
    return None


def _squares_between_contains(a, b, c):
    """Is square c on the line between a and b (exclusive)?"""
    try:
        between = list(chess.SquareSet(chess.between(a, b)))
        return c in between
    except Exception:
        return False


def _pin_is_provable(board, best) -> bool:
    """Does the independent prover back a pin created BY the moved piece?

    Imported lazily and failing closed: this runs inside the analysis worker
    over hundreds of thousands of moves, and a detector that cannot prove its
    claim must stay quiet rather than guess.
    """
    try:
        from services.aligned_tactic_puzzle_proof import verify_created_alignment
        return verify_created_alignment(board, best, "pin") is not None
    except Exception:
        return False


# How many of the skewering piece's own moves the engine line may take to
# collect the piece behind. Two, because the engine often checks again before
# taking: Rc8+ Kd6 Rc6+ Ke5 Rxc4 is the skewer on the c-file, paid one move late.
SKEWER_PAYOFF_MOVES = 2


def _skewer_targets(board: chess.Board, square: int, mover_color: bool):
    """Back squares of every skewer the piece on `square` makes, as the same
    walk as _check_line_pin_or_skewer reads them (first enemy piece worth more
    than the one behind it)."""
    piece = board.piece_at(square)
    backs = set()
    if piece is None:
        return backs
    for df, dr in _sliding_directions(piece.piece_type):
        f, r = chess.square_file(square) + df, chess.square_rank(square) + dr
        first_val = None
        while 0 <= f < 8 and 0 <= r < 8:
            sq = chess.square(f, r)
            p = board.piece_at(sq)
            if p:
                if p.color == mover_color:
                    break
                v = _ALIGNMENT_VALUES.get(p.symbol().lower(), 0)
                if first_val is None:
                    first_val = v
                else:
                    if v < first_val:
                        backs.add(sq)
                    break
            f += df
            r += dr
    return backs


def _skewer_is_provable(board: chess.Board, best: str, mv: Dict[str, Any]) -> bool:
    """Does the engine's own line win the piece behind the skewer?

    The geometry alone said "skewer" for R2xe3 in front of a queen with a pawn
    behind it, and White simply played fxe3. Measured on the 33 skewer labels
    in the 12-student cohort (SF 17.1 d20, 17 Dec): 7 were backed by the
    engine, 26 were not -- perpetual checks, mates by other means, and
    captures-with-check that are just taken back.

    So, from the stored line after the best move (`pv_after_best`, which starts
    with the opponent's reply): the reply must not capture the skewering piece,
    and that same piece must take the back piece within its next
    SKEWER_PAYOFF_MOVES moves. No stored line, no skewer -- it fails closed
    like the pin gate, and the move falls through to the generic label.
    """
    try:
        b = board.copy()
        move = chess.Move.from_uci(str(best))
        mover = b.turn
        b.push(move)
        backs = _skewer_targets(b, move.to_square, mover)
        line = mv.get("pv_after_best") or []
        if not backs or not isinstance(line, list) or not line:
            return False
        at = move.to_square
        own_moves = 0
        for i, token in enumerate(line):
            if i >= 2 * SKEWER_PAYOFF_MOVES:
                return False
            try:
                step = b.parse_san(str(token))
            except ValueError:
                step = chess.Move.from_uci(str(token))
                if step not in b.legal_moves:
                    return False
            if b.turn != mover:
                if i == 0 and step.to_square == at:
                    return False          # the skewering piece is just taken back
            elif step.from_square == at:
                own_moves += 1
                target = b.piece_at(step.to_square)
                if step.to_square in backs and target is not None and target.color != mover:
                    return True
                at = step.to_square
                if own_moves >= SKEWER_PAYOFF_MOVES:
                    return False
            b.push(step)
            if b.piece_at(at) is None or b.piece_at(at).color != mover:
                return False              # the skewering piece is gone
        return False
    except Exception:
        return False


# Above this, a named motif is the better lesson -- see the precedence note in
# classify_missed_tactic.
SHORT_MATE_PLIES = 2


def _lost_forced_mate_plies(mv, mover_is_white: bool) -> Optional[int]:
    """Distance of a forced mate the mover HAD and the played move gave up.

    `mate_info` is `{"before": n, "after": n}` on the move's own row, signed
    and white-relative: positive means White mates, negative Black, zero means
    the mate was delivered. Returns None unless the mate belonged to the mover
    before the move and no longer does after it -- so a player who was being
    mated, or who kept the mate, is not reported as having missed one.
    """
    info = mv.get("mate_info")
    if not isinstance(info, dict):
        return None

    def mates_for_mover(value) -> bool:
        return (
            isinstance(value, int)
            and value != 0
            and (value > 0) == bool(mover_is_white)
        )

    before = info.get("before")
    if not mates_for_mover(before) or mates_for_mover(info.get("after")):
        return None
    return abs(int(before))


def classify_missed_tactic(mv, opponent_previous, opp_next) -> Tuple[Optional[str], Optional[str]]:
    fen = mv.get("fen_before")
    best = _best_move_uci(mv)
    if not fen or not best:
        return (None, None)
    try:
        board = chess.Board(fen)
        tactic = _detect_tactic_on_move(board, best)
    except Exception:
        return (None, None)

    # Mate outranks every other name, and it is the only one checked on the
    # board rather than inferred.
    #
    # Mohit 2026-10-05, on a card badged "Tactical - missed skewer" where the
    # engine's move was Rc8#: "It is missed mate not missed skewer". The
    # classifier asked which GEOMETRY the best move creates and never asked
    # whether it simply ends the game. A mate that also happens to line two
    # pieces up was being filed as the lesser pattern.
    #
    # This is not a probabilistic detector. `is_checkmate()` after pushing the
    # engine's own move is a fact, so precision is 100% by construction -- no
    # prover, no sampling, nothing to drift. That is why it sits in front of
    # the geometry checks rather than beside them.
    try:
        _probe = chess.Board(fen)
        _probe.push(chess.Move.from_uci(str(best)))
        if _probe.is_checkmate():
            return ("missed_mate", _promote_severity("critical", mv))
    except (ValueError, AssertionError, TypeError):
        pass

    # The check above only catches mate in ONE, because it asks whether the
    # engine's own move ends the game. A forced mate in two or more was
    # therefore filed as "generic tactic" -- measured over 2,000 of those
    # observations, 41.5% had a forced mate for the mover that the played move
    # threw away, which scales to roughly 2,990 of the 7,195 in that bucket and
    # is about seven times the whole current missed_mate population.
    #
    # Mohit's instruction when a mate was filed as a skewer was that mate
    # outranks every other name. A mate in three is no less a mate for taking
    # an extra move to land.
    #
    # `mate_info` is the engine's own mate score, stored per move and
    # white-relative and signed, so this reads it rather than replaying a
    # principal variation: mate at the end of a PV is one line and does not by
    # itself establish that the mate was forced.
    # Severity is deliberately the same as mate in one, not scaled by depth.
    # I built a depth split first -- critical within four, moderate beyond --
    # and then measured it: all 831 lost mates in the sample are already
    # promoted by `_promote_severity`, because a lost mate always carries a
    # cp_loss at or above 400. The split would have changed the outcome on
    # 0.0% of them, so it was a knob that implied depth mattered while doing
    # nothing. Depth framing belongs to the caption layer, where it can
    # actually act: "there was a forced mate here" is honest about a mate in
    # nine without demanding a 600-1500 player find it.
    # PRECEDENCE, and it is a coaching judgement rather than a fact.
    #
    # A SHORT mate outranks a named motif, which is Mohit's instruction: his
    # case was Rc8#, a mate in one filed as a skewer. A DEEP mate does not.
    # Measured over 596 relabels this would produce, 134 overwrite a
    # prover-gated motif and 60% of those are mate in five or more -- so
    # without this rule a player loses "you missed a fork", which is concrete
    # and findable, in favour of "you missed a mate in nine", which for a
    # 600-1500 player is neither. Both labels are true; this picks the one
    # worth remembering.
    #
    # The two is open to review. The distribution is flat, so it comes from
    # what is reasonable to ask of a player rather than from a break in the
    # data: a mate in one or two is unmissable once pointed out, from three on
    # a motif is the more transferable lesson.
    _mate_plies = _lost_forced_mate_plies(mv, board.turn)
    if _mate_plies is not None and _mate_plies <= SHORT_MATE_PLIES:
        return ("missed_mate", _promote_severity("critical", mv))

    if tactic == "fork":
        return ("missed_fork", _promote_severity("critical", mv))
    if tactic == "pin":
        # GATED ON THE INDEPENDENT PROVER, so the label is true by construction.
        #
        # The caption names the pinning piece. `_detect_tactic_on_move` is happy
        # with any pin that appears after the move, including one revealed by
        # the moved piece stepping aside -- and then the caption names a piece
        # that did nothing. `verify_created_alignment` additionally requires the
        # pinning piece to BE the piece that moved, which is what the sentence
        # actually claims.
        #
        # Measured over all 1,471 stored fires: 93.0% are backed by the prover,
        # 7.0% are real pins created by some other piece, 0% are not pins at
        # all. The registry recorded 81.1% on 2026-09-26 and that number could
        # not be reproduced -- which is precisely why this gates rather than
        # argues. After the gate the claim holds whichever measurement was right.
        #
        # The 7% do not vanish: with no specific label they fall through to
        # missed_generic_tactic below, so coverage is unchanged and only the
        # specificity of the name is given up.
        if _pin_is_provable(board, best):
            return ("missed_pin", _promote_severity("moderate", mv))
        tactic = None
    if tactic == "skewer":
        # GATED ON THE ENGINE'S OWN LINE, the way the pin is gated on its
        # prover: a skewer is named only when the stored best line wins the
        # piece behind (see _skewer_is_provable). A skewer the line does not
        # back falls through to missed_generic_tactic below, as a pin does.
        if _skewer_is_provable(board, best, mv):
            return ("missed_skewer", _promote_severity("critical", mv))
        tactic = None
    if tactic == "discovered_attack":
        return ("missed_discovered_attack", _promote_severity("critical", mv))
    # A deep mate still beats "generic tactic" -- it is specific, true, and
    # strictly more use than a label that names nothing. It only yields to a
    # motif, never to the generic bucket.
    if _mate_plies is not None:
        return ("missed_mate", _promote_severity("critical", mv))

    # Generic tactic — engine best gives ≥200cp advantage but doesn't fit
    if (mv.get("cp_loss") or 0) >= 200:
        return ("missed_generic_tactic", _promote_severity("moderate", mv))
    return (None, None)


# ─── TACTICAL_OVERSIGHT ───────────────────────────────────────────────

def classify_tactical_oversight(mv, opponent_previous, opp_next) -> Tuple[Optional[str], Optional[str]]:
    san = mv.get("move") or ""
    cp = mv.get("cp_loss") or 0

    # ── ignored_forcing_threat — opp's previous was a capture or check, user didn't address
    if opponent_previous:
        prev_san = opponent_previous.get("move_san") or ""
        if _san_forcing(prev_san) and cp >= 150 and not _san_forcing(san):
            return ("ignored_forcing_threat", _promote_severity("critical", mv))

    # ── overlooked_immediate_reply — opp's next move captures/checks for cp gain
    if opp_next:
        next_san = opp_next.get("move") or ""
        if _san_forcing(next_san):
            # Opp's cp_loss for their move being NEGATIVE means they gained material
            opp_cp_loss = opp_next.get("cp_loss") or 0
            # Both evals from the user's side: the drop is "it got worse for
            # the user", which for Black is the white-relative value RISING.
            eval_after_user = mover_cp(mv, mv.get("eval_after"))
            eval_after_opp = mover_cp(mv, opp_next.get("eval_after"))
            if (eval_after_user is not None and eval_after_opp is not None
                and (eval_after_user - eval_after_opp) >= 300):
                return ("overlooked_immediate_reply", _promote_severity("critical", mv))
            if cp >= 200 and "x" in next_san:
                return ("overlooked_immediate_reply", _promote_severity("moderate", mv))

    if cp >= 200:
        return ("generic_oversight", _promote_severity("moderate", mv))
    return (None, None)


# ─── CALCULATION_DEPTH ────────────────────────────────────────────────

def classify_calculation_depth(mv, opponent_previous, opp_next) -> Tuple[Optional[str], Optional[str]]:
    cp = mv.get("cp_loss") or 0
    san = mv.get("move") or ""

    # ── 2ply_forcing_win — opp's next move is forcing AND wins material
    if opp_next:
        next_san = opp_next.get("move") or ""
        if _san_forcing(next_san) and cp >= 300:
            return ("shallow_horizon_2ply", _promote_severity("critical", mv))

    # ── broken_forcing_sequence — user's move was in a forcing sequence they started
    if _san_forcing(san) and cp >= 200:
        # And the previous move by user (their previous forcing move) started a sequence
        # Simplified: if this user move IS forcing and cp_loss high, they broke it
        return ("broken_forcing_sequence", _promote_severity("moderate", mv))

    if cp >= 150:
        return ("generic_calc_gap", _promote_severity("moderate", mv))
    return (None, None)


# ─── PIECE_ACTIVITY ───────────────────────────────────────────────────

def classify_piece_activity(mv, opponent_previous, opp_next) -> Tuple[Optional[str], Optional[str]]:
    fen = mv.get("fen_before")
    uci = mv.get("move_uci")
    move_number = mv.get("move_number") or 0

    if not fen or not uci:
        return (None, None)
    try:
        board = chess.Board(fen)
    except Exception:
        return (None, None)
    move = chess.Move.from_uci(uci)
    piece = board.piece_at(move.from_square)
    if piece is None:
        return (None, None)
    is_white = piece.color == chess.WHITE

    # ── queen_out_early — queen moved before move 8 while other pieces are home
    if piece.piece_type == chess.QUEEN and move_number <= 8:
        home_rank = 0 if is_white else 7
        starting_pieces_home = 0
        for f in [1, 2, 5, 6]:  # b, c, f, g (knights + bishops home squares)
            sq = chess.square(f, home_rank)
            p = board.piece_at(sq)
            if p and p.color == piece.color and p.piece_type in (chess.KNIGHT, chess.BISHOP):
                starting_pieces_home += 1
        if starting_pieces_home >= 3 and (mv.get("cp_loss") or 0) >= 100:
            return ("queen_out_early", _promote_severity("moderate", mv))

    # ── piece_parked_on_start — a knight/bishop/rook has been on its starting square
    # for ≥move 12, and user didn't develop it now (moved something else)
    if move_number >= 12 and piece.piece_type not in (chess.KNIGHT, chess.BISHOP):
        home_rank = 0 if is_white else 7
        parked = []
        for f in [1, 6]:  # knight starting files
            sq = chess.square(f, home_rank)
            p = board.piece_at(sq)
            if p and p.color == piece.color and p.piece_type == chess.KNIGHT:
                parked.append(("knight", sq))
        for f in [2, 5]:  # bishop starting files
            sq = chess.square(f, home_rank)
            p = board.piece_at(sq)
            if p and p.color == piece.color and p.piece_type == chess.BISHOP:
                parked.append(("bishop", sq))
        if parked and (mv.get("cp_loss") or 0) >= 100:
            return ("piece_parked_on_start", _promote_severity("moderate", mv))

    # Ship as unverified_hint for the residue
    if (mv.get("cp_loss") or 0) >= 150:
        return ("unverified_hint", _promote_severity("minor", mv))
    return (None, None)


# ─── OPENING_KNOWLEDGE ────────────────────────────────────────────────

def _has_legal_capture_of(board: chess.Board, square: int,
                          by_colour: chess.Color) -> bool:
    """Whether `by_colour` has a LEGAL capture of this square.

    `board.attackers()` is PSEUDO-legal: it counts a pinned attacker that
    cannot actually take. Using it here would report a safe piece as chased
    and so excuse a retreat that was never forced.
    """
    probe = board.copy(stack=False)
    probe.turn = by_colour
    try:
        return any(m.to_square == square for m in probe.legal_moves
                   if probe.is_capture(m))
    except Exception:
        return False


def _retreat_was_avoidable(board: chess.Board, move: chess.Move,
                           mv: Dict[str, Any]) -> bool:
    """The two gates that make "you gave back a tempo" a true accusation.

    1. The engine wants a DIFFERENT piece. If its best move moves this same
       piece, the player was right to move it and only wrong about where.
    2. Nothing was legally attacking the piece. A chased piece must move.

    With no engine best move stored there is no gate 1, so this returns False:
    no engine truth, no accusation.
    """
    best_uci = _best_move_uci(mv)
    if not best_uci:
        return False
    try:
        best = chess.Move.from_uci(best_uci)
    except Exception:
        return False
    if best.from_square == move.from_square:
        return False
    return not _has_legal_capture_of(board, move.from_square, not board.turn)


def classify_opening_knowledge(mv, opponent_previous, opp_next) -> Tuple[Optional[str], Optional[str]]:
    fen = mv.get("fen_before")
    uci = mv.get("move_uci")
    move_number = mv.get("move_number") or 0
    san = mv.get("move") or ""

    if move_number > 12:
        return (None, None)  # not really opening any more
    if not fen or not uci:
        return (None, None)
    try:
        board = chess.Board(fen)
    except Exception:
        return (None, None)
    move = chess.Move.from_uci(uci)
    piece = board.piece_at(move.from_square)
    if piece is None:
        return (None, None)

    from_file = chess.square_file(move.from_square)
    to_file = chess.square_file(move.to_square)
    from_rank = chess.square_rank(move.from_square)
    to_rank = chess.square_rank(move.to_square)

    # ── early_flank_pawn_move — moving f/g/h/a/b/c pawn 2 squares in first 8 moves
    if (piece.piece_type == chess.PAWN and move_number <= 8
        and from_file in (0, 1, 2, 5, 6, 7)
        and abs(from_rank - to_rank) == 2
        and (mv.get("cp_loss") or 0) >= 100):
        return ("early_flank_pawn_move", _promote_severity("moderate", mv))

    # ── retreated_a_developed_piece — a knight or bishop sent back toward home
    # although nothing was attacking it, and the engine wanted a different
    # piece entirely.
    #
    # This branch was called `tempo_wasted_by_repeat` and told the player he
    # had lost a tempo "by moving the same piece twice". Measured over all 557
    # fires on 2026-09-26, both halves of that were wrong:
    #
    #   The claim was VACUOUS. A knight or bishop standing off its home square
    #   has already moved, so "you moved it twice" was true of 557 of 557
    #   fires and carried no information. The code never tested it -- the
    #   comment here admitted it could not -- and what it actually detected
    #   was a RETREAT. The name is now the thing detected.
    #
    #   The accusation was FALSE 43.1% of the time. In 240 of 557 fires the
    #   engine's own best move moves THAT SAME PIECE, so moving it again is
    #   not the error; where it went is. A negative control over 4,000
    #   opening mistakes puts "engine moves the same piece" at 13.9%, so this
    #   is a property of retreats specifically, not of opening mistakes in
    #   general, and it cannot be waved away as background noise.
    #
    # A further 163 fires (29.3%) are dropped because the piece was under
    # attack. A chased piece has to move, and the teachable error belongs to
    # the move that walked it into the chase, not to this one.
    #
    # 154 of 557 survive both gates. Do not widen them without re-running the
    # measurement in docs/opening_knowledge_promotion_finding_2026_09_26.md.
    if (piece.piece_type in (chess.KNIGHT, chess.BISHOP) and move_number <= 10
            and "x" not in san and (mv.get("cp_loss") or 0) >= 100):
        retreating = (to_rank < from_rank if piece.color == chess.WHITE
                      else to_rank > from_rank)
        if retreating and _retreat_was_avoidable(board, move, mv):
            return ("retreated_a_developed_piece",
                    _promote_severity("moderate", mv))

    # ── theory_deviation_early — punt, would need opening_book service
    # For v1 ship as unverified_hint
    if (mv.get("cp_loss") or 0) >= 150 and move_number <= 10:
        return ("unverified_hint", _promote_severity("minor", mv))
    return (None, None)


# ─── ENDGAME_TECHNIQUE ────────────────────────────────────────────────

def _is_endgame(board: chess.Board) -> bool:
    """Heuristic: no queens, ≤6 pieces per side (incl. king)."""
    piece_map = board.piece_map()
    has_queen = any(p.piece_type == chess.QUEEN for p in piece_map.values())
    n_white = sum(1 for p in piece_map.values() if p.color == chess.WHITE and p.piece_type != chess.PAWN)
    n_black = sum(1 for p in piece_map.values() if p.color == chess.BLACK and p.piece_type != chess.PAWN)
    return (not has_queen) and n_white <= 4 and n_black <= 4


def _distance_to_center(square: int) -> int:
    """King distance to nearest central square (d4/e4/d5/e5)."""
    return min(chess.square_distance(square, c) for c in [chess.D4, chess.E4, chess.D5, chess.E5])


def _pawn_promotion_path(board: chess.Board, pawn_sq: int) -> set:
    """The squares an enemy pawn must cross to promote."""
    owner = not board.turn
    f, r = chess.square_file(pawn_sq), chess.square_rank(pawn_sq)
    ranks = range(r + 1, 8) if owner == chess.WHITE else range(r - 1, -1, -1)
    return {chess.square(f, rr) for rr in ranks}


def _move_addresses_pawn(board: chess.Board, move: chess.Move,
                         pawn_sq: int) -> bool:
    """Whether this move does anything about that passed pawn.

    Capturing it, blocking its path, attacking it, or walking the king toward
    it all count. A move that does one of these and still loses material has
    not IGNORED the pawn, whatever else went wrong.
    """
    if move.to_square == pawn_sq:
        return True
    if move.to_square in _pawn_promotion_path(board, pawn_sq):
        return True
    after = board.copy(stack=False)
    try:
        after.push(move)
    except Exception:
        return False
    if after.attackers(board.turn, pawn_sq) and not board.attackers(board.turn, pawn_sq):
        return True
    king = board.king(board.turn)
    if king is not None and move.from_square == king:
        if chess.square_distance(move.to_square, pawn_sq) < chess.square_distance(
                king, pawn_sq):
            return True
    return False


def classify_endgame_technique(mv, opponent_previous, opp_next) -> Tuple[Optional[str], Optional[str]]:
    fen = mv.get("fen_before")
    if not fen:
        return (None, None)
    try:
        board = chess.Board(fen)
    except Exception:
        return (None, None)
    if not _is_endgame(board):
        return (None, None)

    user_king = board.king(board.turn)
    opp_king = board.king(not board.turn)
    if user_king is None or opp_king is None:
        return (None, None)

    # ── passive_king_in_endgame — user king further from center by ≥3 vs opp king
    u_dist = _distance_to_center(user_king)
    o_dist = _distance_to_center(opp_king)
    if u_dist - o_dist >= 3 and (mv.get("cp_loss") or 0) >= 100:
        return ("passive_king_in_endgame", _promote_severity("moderate", mv))

    # ── passed_pawn_ignored — opp has a passed pawn advancing and user's move didn't address
    opp_col = not board.turn
    for sq, p in board.piece_map().items():
        if p.color != opp_col or p.piece_type != chess.PAWN:
            continue
        f = chess.square_file(sq)
        r = chess.square_rank(sq)
        # Advanced past its 4th rank
        advanced = (r >= 4) if opp_col == chess.WHITE else (r <= 3)
        if not advanced:
            continue
        # Check if it's passed (no user pawns blocking)
        is_passed = True
        for check_f in (f - 1, f, f + 1):
            if check_f < 0 or check_f > 7:
                continue
            for check_r in range(8):
                cp2 = board.piece_at(chess.square(check_f, check_r))
                if cp2 and cp2.color == board.turn and cp2.piece_type == chess.PAWN:
                    if (opp_col == chess.WHITE and check_r > r) or \
                       (opp_col == chess.BLACK and check_r < r):
                        is_passed = False
                        break
        if is_passed and (mv.get("cp_loss") or 0) >= 150:
            # THE ACCUSATION, not just the premise.
            #
            # The label says the player IGNORED the pawn. Until 2026-09-29 the
            # code tested only that a passed pawn existed and the move lost
            # 150cp -- it never looked at what the move did. Measured over all
            # 677 fires: 30.7% of them DID address the pawn. They walked the
            # king toward it (97), stepped into its path (62), attacked it (33)
            # or captured it (16), and were told they ignored it.
            #
            # The negative control shows this is the accusation and not the
            # premise: among endgame mistakes the detector did NOT fire on that
            # still had a passed pawn, 25.6% addressed it -- almost the same
            # rate. So without this gate the subtype means little more than
            # "a passed pawn was on the board and you lost material".
            #
            # 469 of 677 survive.
            if not _move_addresses_pawn(board, move, sq):
                return ("passed_pawn_ignored", _promote_severity("critical", mv))

    if (mv.get("cp_loss") or 0) >= 100:
        return ("generic_endgame_slip", _promote_severity("moderate", mv))
    return (None, None)


# ─── PAWN_STRUCTURE ───────────────────────────────────────────────────

def _pawn_files_by_color(board: chess.Board, color: chess.Color) -> Dict[int, int]:
    """Return {file: count} of user pawns per file."""
    out = {}
    for sq, p in board.piece_map().items():
        if p.color == color and p.piece_type == chess.PAWN:
            f = chess.square_file(sq)
            out[f] = out.get(f, 0) + 1
    return out


def _find_backward_pawns(board: chess.Board, color) -> set:
    """Set of squares carrying a backward pawn for `color` on this board.

    Definition (strict, per 2026-07-03 tightening):
      A pawn is backward iff ALL of:
        1. No friendly pawn on adjacent files at any rank ahead of it.
        2. The square directly in front of it is controlled by an enemy pawn
           on an adjacent file (i.e., its advance is punished).

    This excludes newly-pushed pawns that just happen to lead on their file.
    """
    backward = set()
    ahead_dir = 1 if color == chess.WHITE else -1
    for sq, p in board.piece_map().items():
        if p.color != color or p.piece_type != chess.PAWN:
            continue
        f = chess.square_file(sq)
        r = chess.square_rank(sq)
        # (1) no friendly pawn on adjacent files ahead
        friend_ahead = False
        for adj_f in (f - 1, f + 1):
            if 0 <= adj_f <= 7:
                for check_r in range(8):
                    if (check_r - r) * ahead_dir > 0:
                        cp = board.piece_at(chess.square(adj_f, check_r))
                        if cp and cp.color == color and cp.piece_type == chess.PAWN:
                            friend_ahead = True
                            break
                if friend_ahead:
                    break
        if friend_ahead:
            continue
        # (2) advance square is controlled by enemy pawn on an adjacent file
        block_r = r + ahead_dir
        if not (0 <= block_r <= 7):
            continue
        controlled = False
        for adj_f in (f - 1, f + 1):
            if 0 <= adj_f <= 7:
                controller = board.piece_at(chess.square(adj_f, block_r))
                if (controller and controller.color != color
                        and controller.piece_type == chess.PAWN):
                    controlled = True
                    break
        if controlled:
            backward.add(sq)
    return backward


def classify_pawn_structure(mv, opponent_previous, opp_next) -> Tuple[Optional[str], Optional[str]]:
    fen = mv.get("fen_before")
    uci = mv.get("move_uci")
    if not fen or not uci:
        return (None, None)
    try:
        board_before = chess.Board(fen)
    except Exception:
        return (None, None)
    move = chess.Move.from_uci(uci)
    piece = board_before.piece_at(move.from_square)
    # Only relevant on pawn moves OR captures (which change structure)
    is_pawn_move = piece is not None and piece.piece_type == chess.PAWN
    is_capture = "x" in (mv.get("move") or "")
    if not (is_pawn_move or is_capture):
        return (None, None)

    board_after = board_before.copy()
    board_after.push(move)
    user_color = piece.color if piece else board_before.turn
    from_file = chess.square_file(move.from_square)
    to_file = chess.square_file(move.to_square)

    files_before = _pawn_files_by_color(board_before, user_color)
    files_after = _pawn_files_by_color(board_after, user_color)

    # ── isolated_pawn_created — after move, some user pawn has no friendly pawn on adjacent files
    for sq, p in board_after.piece_map().items():
        if p.color != user_color or p.piece_type != chess.PAWN:
            continue
        f = chess.square_file(sq)
        left = files_after.get(f - 1, 0) if f > 0 else 0
        right = files_after.get(f + 1, 0) if f < 7 else 0
        if left == 0 and right == 0:
            # Check if this pawn was previously not-isolated (structure change)
            was_left = files_before.get(f - 1, 0) if f > 0 else 0
            was_right = files_before.get(f + 1, 0) if f < 7 else 0
            was_isolated = (was_left == 0 and was_right == 0)
            if not was_isolated and (mv.get("cp_loss") or 0) >= 80:
                return ("isolated_pawn_created", _promote_severity("moderate", mv))

    # ── doubled_pawn_created — a file that was singly-populated becomes doubled after move
    for f in range(8):
        if files_after.get(f, 0) >= 2 and files_before.get(f, 0) < 2:
            if (mv.get("cp_loss") or 0) >= 60:
                return ("doubled_pawn_created", _promote_severity("moderate", mv))

    # ── backward_pawn_created — a NEW backward pawn appears that wasn't
    # backward before this move. Structural degradation of *other* pawns.
    #
    # Excludes the pushed-pawn itself: pushing a pawn INTO a backward
    # position is a strategic choice (space gain vs advance-controlled
    # cost), not a "you accidentally created a backward pawn" moment.
    before_bp = _find_backward_pawns(board_before, user_color)
    after_bp = _find_backward_pawns(board_after, user_color)
    new_bp = after_bp - before_bp
    # Exclude the just-moved pawn's destination from "new"
    if piece and piece.piece_type == chess.PAWN:
        new_bp.discard(move.to_square)
    if new_bp and (mv.get("cp_loss") or 0) >= 60:
        return ("backward_pawn_created", _promote_severity("moderate", mv))

    if (mv.get("cp_loss") or 0) >= 100:
        return ("generic_structure_slip", _promote_severity("minor", mv))
    return (None, None)


# ─── Registry / dispatcher ────────────────────────────────────────────

CLASSIFIER_REGISTRY = {
    "king_safety":        classify_king_safety,
    "missed_tactic":      classify_missed_tactic,
    "tactical_oversight": classify_tactical_oversight,
    "calculation_depth":  classify_calculation_depth,
    "piece_activity":     classify_piece_activity,
    "opening_knowledge":  classify_opening_knowledge,
    "endgame_technique":  classify_endgame_technique,
    "pawn_structure":     classify_pawn_structure,
}


LEFT_BOOK_SUBTYPE = "left_book_for_a_worse_move"

# Leaving book is not a mistake. Measured across 2,500 stored deviations on
# 2026-09-18: the median one costs 15cp and 62.6% cost under 30cp. Mohit's own
# d3 Italian leaves theory, recurs 41 times and is perfectly sound. A detector
# that fired on "you left book" would be scolding people for good moves nearly
# nine times in ten.
LEFT_BOOK_MIN_CP_LOSS = 100
# A move that drops this much material is a blunder, not a book question.
# A minor piece is 300; 200 is the floor for "you lost a real piece here".
LEFT_BOOK_HANGS_MATERIAL_CP = 200


def _classify_left_book(mv, context) -> Tuple[Optional[str], Optional[str]]:
    """The one opening claim we can stand behind completely.

    `services/opening_deviation.py` has recorded, on 98.9% of analyses since
    May, exactly where a player left theory and what the book plays instead.
    Nothing in the coaching path ever read it -- `classify_opening_knowledge`
    works from board geometry alone, which is why 81% of opening_knowledge
    observations are the `unverified_hint` shrug.

    Three conditions, and all three are needed:

    1. this move is the stored deviation,
    2. it cost at least LEFT_BOOK_MIN_CP_LOSS -- see above,
    3. the book move is ALSO the engine's best move here.

    Condition 3 is the one that hurts. Of the 494 deviations costing >=100cp,
    the book move was the engine's top choice in only 181 (36.6%). In the rest,
    "you should have played the book move" points at a move that is not even
    the best available -- one real case castled in the Italian for -567cp where
    the book says c3 and the engine says Bxf7. Naming the book move there would
    be confident and wrong, which is exactly how king_safety ended up in
    shadow at 75.4% precision.

    So this fires ~181 times across the whole corpus. That is small, and it is
    the number of opening claims that are true.
    """
    deviation = (context or {}).get("opening_deviation") or {}
    detail = deviation.get("deviation") or {}
    if not detail:
        return (None, None)

    move_number = mv.get("move_number")
    if move_number is None or move_number != detail.get("user_move_number"):
        return (None, None)

    cp_loss = mv.get("cp_loss")
    if not isinstance(cp_loss, (int, float)) or abs(cp_loss) < LEFT_BOOK_MIN_CP_LOSS:
        return (None, None)

    def _bare(san) -> str:
        return str(san or "").replace("+", "").replace("#", "").strip()

    book = _bare(detail.get("expected_san"))
    if not book or book != _bare(mv.get("best_move")):
        return (None, None)

    # If the move simply hangs material, that is the lesson -- not theory.
    #
    # Mohit, on a card: "I feel like this is more of a blunder, hanging piece
    # or something, not left your book." The move was Nxe5 in the Italian: it
    # takes a pawn, Nxe5 takes the knight back, net -200. Telling a player who
    # just dropped a knight on move 4 that they should study c3 is the right
    # sentence about the wrong thing.
    #
    # `played_hangs_detector` already fires on exactly these and says "it
    # leaves your knight on e5 hanging -- no defender after the move", which
    # is what the player needs. So this one stands down and lets that speak,
    # the same way the hang detector stands down for the mate path.
    #
    # Measured on 18 live left_book claims: 2 (11%) are this shape, and
    # simple_hang fires on both. The other 16 are genuine book deviations.
    try:
        import chess

        from services.legal_exchange_verifier import (
            captured_value_cp,
            independent_exchange_gain,
        )

        board = chess.Board(str(mv.get("fen_before") or ""))
        played = chess.Move.from_uci(str(mv.get("move_uci") or ""))
        if played in board.legal_moves:
            after = board.copy(stack=False)
            after.push(played)
            net = (captured_value_cp(board, played)
                   - independent_exchange_gain(after, played.to_square))
            if net <= -LEFT_BOOK_HANGS_MATERIAL_CP:
                return (None, None)
    except Exception:  # noqa: BLE001
        # A board we cannot read is not a reason to suppress a real claim.
        pass

    severity = "critical" if abs(cp_loss) >= 300 else "moderate"
    return (LEFT_BOOK_SUBTYPE, severity)


def classify(
    missed_pattern: str,
    mv,
    opponent_previous,
    opp_next,
    context=None,
) -> Tuple[Optional[str], Optional[str]]:
    """Main entry point — dispatches to the right classifier.

    `context` carries game-level facts the per-move classifiers cannot see.
    Handled here rather than threaded through all nine classifier signatures,
    since only the opening claim needs it.
    """
    if missed_pattern == "opening_knowledge":
        subtype, severity = _classify_left_book(mv, context)
        if subtype:
            return (subtype, severity)

    fn = CLASSIFIER_REGISTRY.get(missed_pattern)
    if fn is None:
        return (None, None)
    return fn(mv, opponent_previous, opp_next)
