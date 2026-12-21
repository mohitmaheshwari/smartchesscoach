"""Distilled caption service (2026-06-16) — the production renderer for the validated
distilled-template system. Pure + deterministic: classify a move -> fill the distilled
template from engine facts -> verify every claim on the board -> return caption or None.
NO DB, NO LLM at runtime. Loaded by build_move_teaching_decision behind the
DISTILLED_CAPTIONS_ENABLED flag (default OFF).

Validated (backend/scripts/validate_everymove.py): 91% coverage / 99% truth on real games.
Templates: backend/data/distilled_templates.json (mistake + good_move templates).
"""
import os
import json
import chess
from typing import Optional, Tuple

P = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}
VAL = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 300, chess.ROOK: 500, chess.QUEEN: 900}
CENTRAL = {chess.C4, chess.D4, chess.E4, chess.C5, chess.D5, chess.E5, chess.D3, chess.E3, chess.D6, chess.E6}

_TPL_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "distilled_templates.json")
try:
    _DATA = json.load(open(_TPL_PATH))
except Exception:
    _DATA = {}
MISTAKE_T = _DATA.get("templates", {})
GOOD_T = _DATA.get("good_move_templates", {})
OPP_T = _DATA.get("opp_move_templates", {})  # opponent-voice good-move templates


def _upov(x, uc):
    return None if x is None else (x if uc == "white" else -x)


def _push_any(b, mv):
    for fn in (b.parse_san, lambda x: chess.Move.from_uci(x)):
        try:
            b.push(fn(mv)); return True
        except Exception:
            pass
    return False


def _pv_material(fb, played, pvp):
    if not fb or not pvp:
        return None
    try:
        b = chess.Board(fb); uc = b.turn; b.push(chess.Move.from_uci(b.parse_san(played).uci()))
    except Exception:
        return None
    um = lambda bb: sum(VAL[pt] * len(bb.pieces(pt, uc)) for pt in VAL)
    start = um(b); mats = []
    for mv in pvp[:6]:
        if not _push_any(b, mv):
            break
        mats.append(um(b))
    if not mats or mats[-1] >= start - 100:
        return None
    depth = next((i for i, v in enumerate(mats, 1) if v <= start - 200), None) or next((i for i, v in enumerate(mats, 1) if v <= start - 100), 99)
    return "one_move_blunder" if depth <= 2 else "walked_into_tactic"


def _missed_free(fb, played, best):
    if not best or "x" not in best:
        return False
    try:
        b = chess.Board(fb); bm = b.parse_san(best); cap = b.piece_at(bm.to_square)
        if not cap or played == best:
            return False
        return len(b.attackers(cap.color, bm.to_square)) == 0
    except Exception:
        return False


def _missed_sacrifice(fb, played, best):
    """The better move GIVES material and is still best. What does it buy?

    Mohit's card, 2026-10-22: 25.Qxg8 offers the queen for a rook, and the
    whole point is that 25...Qxg8?? is 26.Bd6#. The shipped caption said "it
    sacrifices your queen to open up a strong attack" -- true, and teaching
    nothing -- because `best_move_is_sacrifice` was the only fact available
    and no situation here covered sacrifices at all. 9,111 cards in the
    corpus (5.05%) have a sacrifice as the better move and none of them had
    a template.

    `_missed_free` is the mirror of this and must not catch it: that one
    requires the square be UNDEFENDED. A sacrifice is defined the way the
    repo already defines it in R12's `best_move_is_sacrifice` -- the attacker
    is worth more than the target AND the square is defended after the
    capture, so the attacker is lost to recapture.

    Returns the facts the template needs, including the refutation, or None.
    """
    if not best or "x" not in best or played == best:
        return None
    try:
        b = chess.Board(fb)
        mv = b.parse_san(best)
    except Exception:
        return None
    target = b.piece_at(mv.to_square)
    attacker = b.piece_at(mv.from_square)
    if not target or not attacker:
        return None
    if VAL.get(attacker.piece_type, 0) <= VAL.get(target.piece_type, 0):
        return None
    after = b.copy()
    after.push(mv)
    if not after.attackers(after.turn, mv.to_square):
        return None                      # undefended: that is _missed_free
    facts = {
        "sac_piece": chess.piece_name(attacker.piece_type),
        "sac_square": chess.square_name(mv.to_square),
        "sac_takes": chess.piece_name(target.piece_type),
        "sac_san": best,
    }
    # What happens if they ACCEPT? This is the fact nobody computed, and on
    # Mohit's card it is the entire lesson. Measured over the corpus: 171 of
    # the 9,111 end in mate when accepted -- a small slice, and the sharpest
    # sentence available anywhere in the set, so it is worth saying exactly.
    for take in [m for m in after.legal_moves if m.to_square == mv.to_square]:
        probe = after.copy()
        take_san = after.san(take)
        probe.push(take)
        for ours in probe.legal_moves:
            end = probe.copy()
            end.push(ours)
            if end.is_checkmate():
                facts["accept_san"] = take_san
                facts["mate_san"] = probe.san(ours)
                return facts
    return facts


def _classify_mistake(inp):
    uc = inp.user_color
    ueb = _upov(inp.eval_before_cp, uc); uea = _upov(inp.eval_after_cp, uc)
    if uea is not None and uea <= -9000:
        return "allowed_mate"
    if ueb is not None and ueb >= 9000 and (uea is None or uea < 9000):
        return "missed_mate"
    pm = _pv_material(inp.fen_before, inp.played_san, inp.pv_after_played or [])
    if pm:
        return pm
    if _missed_free(inp.fen_before, inp.played_san, inp.best_move_san):
        return "missed_free_material"
    if _missed_sacrifice(inp.fen_before, inp.played_san, inp.best_move_san):
        return "missed_sacrifice"
    san = inp.played_san or ""
    if san.startswith("Q") and (inp.full_move_number or 99) <= 6 and "x" not in san:
        return "opening_knowledge"
    return None


def _line_won(board, pv, mover):
    b = board.copy(); net = 0; won = None; bv = 0
    for san in pv[:6]:
        try:
            mv = b.parse_san(san)
        except Exception:
            break
        cap = b.piece_at(mv.to_square)
        if cap:
            v = VAL[cap.piece_type]
            if b.turn == mover and cap.color != mover:
                net += v
                if v > bv:
                    bv = v; won = (cap.piece_type, mv.to_square)
            elif cap.color == mover:
                net -= v
        b.push(mv)
    return net, won


def _best_purpose(fb, best, mover, hung_sq):
    try:
        bb = chess.Board(fb); bmv = bb.parse_san(best); bp = bb.piece_at(bmv.from_square)
        after = chess.Board(fb); after.push(bmv)
        develops = bp and bp.piece_type in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(bmv.from_square) in (0, 7)
        sdef = hung_sq is not None and (hung_sq in after.attacks(bmv.to_square))
        weak = chess.F7 if mover == chess.WHITE else chess.F2
        if bb.is_capture(bmv):
            t = bb.piece_at(bmv.to_square)
            if t:
                return f"it captures the {P[t.piece_type]} on {chess.square_name(bmv.to_square)}", ("cap", t.piece_type, bmv.to_square)
        if develops and sdef:
            return f"it develops your {P[bp.piece_type]} and defends {chess.square_name(hung_sq)}", ("def", bmv.to_square, hung_sq, True)
        if sdef:
            return f"it defends {chess.square_name(hung_sq)}", ("def", bmv.to_square, hung_sq, False)
        if develops and weak in after.attacks(bmv.to_square):
            return f"it develops your {P[bp.piece_type]}, eyeing {chess.square_name(weak)}", ("eye", bmv.to_square, weak)
        if develops:
            return f"it develops your {P[bp.piece_type]} toward the center", ("dev", bmv.from_square)
    except Exception:
        pass
    return "", None


# Matches REVIEW_LEGAL_LOSS_FLOOR_CP in caption_pipeline: a claim that you
# "lost" a piece has to be worth at least this much after the exchange plays
# out. Imported by value rather than by name to avoid a circular import.
_LOSS_FLOOR_CP = 150


def _capture_really_wins_the_piece(board_before, capture_move, mover) -> bool:
    """Is the opponent's capture actually a win of material, or just a trade?

    This module had its own VAL table and decided "was the piece really lost?"
    from cp_loss -- an eval proxy for a board question. cp_loss measures the
    whole move, so a move that loses 200cp by MISSING something elsewhere reads
    as proof that an unrelated piece was captured.

    Flagged live 2026-09-09 on move 7 of 46edaf7e ("h4 runs into Nxb3, losing
    your bishop on b3"): b3 was defended twice, by a2 and c2. The stored line
    was ["d6", "Bg5", "Nxb3", "axb3"] -- the recapture is in the very PV this
    function walks -- pv_after_best contained the same Nxb3 axb3 trade, and the
    200cp came from missing Nxe5, a free pawn. Three stored facts falsified the
    claim; the code consulted none of them.

    legally_hanging_pieces is the established exchange-truth authority (v137
    made it board-mutating, v144 required the capture to be good for the
    taker). Ask it instead of guessing.
    """
    return _capture_material_gain_cp(board_before, capture_move, mover) > 0


def _capture_material_gain_cp(board_before, capture_move, mover) -> int:
    """How much material the opponent actually nets by capturing on that square.

    0 when the exchange does not win anything worth claiming. Callers use the
    size to tell an outright loss from a trade: winning a rook and giving back
    a bishop nets ~170cp, which is real but is NOT "losing your rook", and
    saying so about a piece defended three times is how a caption loses the
    player's trust.
    """
    try:
        from services.caption_facts import legally_hanging_pieces

        square = chess.square_name(capture_move.to_square)
        for item in legally_hanging_pieces(board_before, mover, _LOSS_FLOOR_CP):
            if str(item.get("square") or "") == square:
                return int(item.get("material_loss_cp") or 0)
        return 0
    except Exception:
        # Never assert a loss we could not verify.
        return 0


def _line_costs_material(board_after_played, pv, mover) -> bool:
    """Did the mover actually end up down material in the stored line?

    The walked_into_tactic template ends with "whereas {played_san} hands
    material away", so every use of it asserts a material loss. Neither branch
    checked that. The generic branch in particular said "{played_san} runs into
    {pv[0]}, and the line costs you material" where pv[0] is simply the
    opponent's next move -- on the flagged game that rendered "h4 runs into d6",
    naming a quiet pawn push as the refutation of a move that lost nothing.
    """
    try:
        board = board_after_played.copy(stack=False)
        net = 0
        for san in pv[:8]:
            move = board.parse_san(san)
            victim = board.piece_at(move.to_square)
            if board.is_en_passant(move):
                victim_value = VAL[chess.PAWN]
            elif victim is not None:
                victim_value = VAL.get(victim.piece_type, 0)
            else:
                victim_value = 0
            if victim_value:
                net += -victim_value if victim.color == mover else victim_value
            board.push(move)
        return net <= -_LOSS_FLOOR_CP
    except Exception:
        # Never assert a loss we could not verify.
        return False


def _mistake_caption(inp, lab):
    """Build + verify a mistake caption. Returns caption or None (abstain on verify-fail)."""
    fb = inp.fen_before; best = inp.best_move_san; mover = chess.WHITE if inp.mover_is_white else chess.BLACK
    pvp = inp.pv_after_played or []; pvb = inp.pv_after_best or []
    slots = {"played_san": inp.played_san, "best_san": best, "hung_piece": "", "hung_square": "", "opp_reply_san": "", "front": "", "best_purpose": "", "win": ""}
    try:
        if lab in ("one_move_blunder",):
            b2 = chess.Board(fb); b2.push_san(inp.played_san)
            if not pvp:
                return None
            mv = b2.parse_san(pvp[0]); cap = b2.piece_at(mv.to_square)
            if not (cap and cap.color == mover):
                return None
            # This template says the piece is left "undefended" and is lost
            # "for nothing". It only ever checked that the opponent's first PV
            # move captures something of ours, so a defended piece in an even
            # trade could be announced as a free loss. Its wording is fixed, so
            # it cannot describe a trade honestly -- require the piece to be
            # lost outright and abstain otherwise.
            gain = _capture_material_gain_cp(b2, mv, mover)
            if gain < VAL.get(cap.piece_type, 0) * 0.8:
                return None
            slots["hung_piece"] = P[cap.piece_type]; slots["hung_square"] = chess.square_name(mv.to_square); slots["opp_reply_san"] = pvp[0]
            bp, _ = _best_purpose(fb, best, mover, mv.to_square); slots["best_purpose"] = bp
        elif lab == "walked_into_tactic":
            b2 = chess.Board(fb); b2.push_san(inp.played_san); lost = None
            cpl = inp.cp_loss or 0
            # Every rendering of this template ends "whereas {played_san} hands
            # material away", so the label itself is a material-loss claim. If
            # the stored line does not actually cost material, this is the
            # wrong template for the move -- abstain rather than invent a
            # refutation. (The flagged move was a MISSED win, not a tactic
            # walked into: its own cognitive_gap said "missed_tactic".)
            if not _line_costs_material(b2, pvp, mover):
                return None
            for san in pvp[:6]:
                try:
                    mv = b2.parse_san(san)
                except Exception:
                    break
                c = b2.piece_at(mv.to_square)
                # only a CLEAN loss: opp captures our >=minor piece AND the
                # exchange on that square actually wins it. The cp_loss test
                # this replaced could not tell "the bishop was captured and
                # kept" from "the move lost 200cp for an unrelated reason and
                # the bishop was traded off" -- see
                # _capture_really_wins_the_piece.
                gain = (
                    _capture_material_gain_cp(b2, mv, mover)
                    if (c and c.color == mover and b2.turn != mover
                        and VAL.get(c.piece_type, 0) >= 300)
                    else 0
                )
                if gain > 0 and (not lost or VAL[c.piece_type] > VAL[lost[1]]):
                    attacker = b2.piece_at(mv.from_square)
                    lost = (san, c.piece_type, mv.to_square,
                            attacker.piece_type if attacker else None, gain)
                b2.push(mv)
            if lost:
                san_l, ptype, tsq, atk_type, gain = lost
                square_l = chess.square_name(tsq)
                # An outright loss and a trade are different claims. Only say
                # "losing your rook" when the rook is not paid for; when
                # material comes back, name the trade instead. Flagged live:
                # "O-O-O runs into Bxd1, losing your rook on d1" -- d1 was
                # defended three times and the line was Bxd1 Nxd1, i.e. rook
                # for bishop.
                clean_loss = gain >= VAL.get(ptype, 0) * 0.8
                if clean_loss or atk_type is None:
                    slots["front"] = (
                        f"{inp.played_san} runs into {san_l}, "
                        f"losing your {P[ptype]} on {square_l}"
                    )
                else:
                    slots["front"] = (
                        f"{inp.played_san} runs into {san_l}, trading your "
                        f"{P[ptype]} on {square_l} for a {P[atk_type]}"
                    )
                bp, _ = _best_purpose(fb, best, mover, tsq); slots["best_purpose"] = bp
            elif pvp:
                # net material is lost (classify confirmed) but no single clean piece-drop -> generic, true
                slots["front"] = f"{inp.played_san} runs into {pvp[0]}, and the line costs you material"
                bp, _ = _best_purpose(fb, best, mover, None); slots["best_purpose"] = bp
            else:
                return None
        elif lab == "missed_free_material":
            b = chess.Board(fb); bm = b.parse_san(best); cap = b.piece_at(bm.to_square)
            if not (cap and cap.color != mover and len(b.attackers(cap.color, bm.to_square)) == 0):
                return None
            slots["win"] = f"wins the {P[cap.piece_type]} on {chess.square_name(bm.to_square)} for nothing — it is undefended"
        elif lab == "missed_mate":
            ueb = _upov(inp.eval_before_cp, inp.user_color)
            if not (ueb is not None and ueb >= 9000):
                return None
            # The move that STARTS the mating line is the best move. pvb is
            # pv_after_best, which begins AFTER that move, so pvb[0] is the
            # opponent's reply -- the same off-by-one the verifier documents
            # for pv_after_played. The card named the wrong side's move:
            # "fxg3 missed a checkmate. Qf7 starts a line that forces mate.
            # Qxf6+ was better" -- Qf7 is the reply to Qxf6+, so the caption
            # credited the mate to a move the student never gets to play, and
            # then recommended a different one in the same breath. Invisible
            # until v214 stopped softening these cards away.
            mv0 = best
            # Say the word. Mohit 2026-10-05, on a card where Rc8# was mate in
            # one: "It is missed mate not missed skewer... this is a proper
            # mating pattern". The card named Rc8# and called it "far
            # stronger", which is true of a free pawn too. 4,444 of 4,904
            # cards where the player had a forced mate never said "mate".
            #
            # Board-verified, so the stronger sentence only goes out when the
            # move really ends the game on the spot.
            _ends_it = False
            try:
                _probe = chess.Board(fb)
                _probe.push(_probe.parse_san(best))
                _ends_it = _probe.is_checkmate()
            except (ValueError, AssertionError):
                _ends_it = False
            if _ends_it:
                slots["win"] = f"{best} ends it on the spot"
            else:
                slots["win"] = f"{mv0} starts a line that forces mate"
        elif lab == "allowed_mate":
            uea = _upov(inp.eval_after_cp, inp.user_color)
            if not (uea is not None and uea <= -9000):
                return None
            # 2026-07-14: on mate-score rows the stored best_move sometimes
            # EQUALS the played move ("play Bxe4 instead" after they played
            # Bxe4 — nonsense advice). No real alternative -> abstain and let
            # the narrator/floor handle it.
            if not best or best == inp.played_san:
                return None
        elif lab == "opening_knowledge":
            pass
        else:
            return None
    except Exception:
        return None
    is_user = bool(getattr(inp, "mover_is_user", True))
    if not is_user:
        # Opponent's error = a gift to the user. Only one_move_blunder reframes
        # cleanly (its slots carry no player-voice); abstain on the rest so we
        # never narrate the opponent's mistake in the player's voice.
        if lab != "one_move_blunder":
            return None
        tmpl = _OPP_MISTAKE["one_move_blunder"]
    else:
        tmpl = MISTAKE_T.get(lab) or _SEED_MISTAKE.get(lab)
    if not tmpl:
        return None
    try:
        cap = tmpl.format(**{k: (v if v else "") for k, v in slots.items()})
    except Exception:
        return None
    import re
    # Drop a dangling connector when its clause (best_purpose) came out empty.
    # Removing the connector alone left the punctuation stranded, which shipped
    # to players as "better was Qg6,." and "instead Kg1 was stronger whereas
    # Ke1 hands material away" (no comma, no reason). Keep the separator the
    # sentence still needs, then clear the orphans.
    cap = re.sub(r"\s*\b(?:because|since)\s*,?\s*(?=whereas\b)", ", ", cap, flags=re.I)
    cap = re.sub(r",?\s*\b(?:since|because|which)\s*(?=[.;])", "", cap, flags=re.I)
    cap = re.sub(r",?\s*(?:since|because|which)\s*\.", ".", cap)
    cap = re.sub(r"\s*,\s*(?=[.;])", "", cap)          # orphaned comma before a stop
    cap = re.sub(r"\s*,\s*,+", ",", cap)                # doubled commas
    cap = re.sub(r"\s{2,}", " ", cap).replace(" .", ".").replace(" ,", ",").strip()
    return cap or None


_OPP_MISTAKE = {
    "one_move_blunder": "{played_san} leaves the {hung_piece} on {hung_square} hanging — you can win it with {opp_reply_san}. When your opponent leaves a piece undefended, take it.",
}

_SEED_MISTAKE = {
    "one_move_blunder": "{played_san} leaves your {hung_piece} on {hung_square} undefended to {opp_reply_san}; instead play {best_san} — {best_purpose}. Before any capture or move, check what can recapture and count the material first.",
    "walked_into_tactic": "{front}; {best_san} was stronger. Before a quiet move, check that none of your pieces can be won by a tactic.",  # allow-noncentral-caption
    "missed_free_material": "{played_san} missed {best_san} — it {win}. When an enemy piece sits undefended, take the material first.",
    "missed_mate": "{played_san} missed a forced mate — {win}. Always scan for forcing checks first; a mate ends the game.",
    "allowed_mate": "{played_san} allows a forced mate; {best_san} was needed. Check your king's safety before every move.",
    "opening_knowledge": "{played_san} brings the queen out too early — develop a knight or bishop like {best_san} first, before the queen can be chased.",
}


def _material(board, color):
    """Total material (pawns..queen; king excluded) for one side, in centipawns."""
    return sum(VAL[pt] * len(board.pieces(pt, color)) for pt in VAL)


def _subtype(board, mv):
    pc = board.piece_at(mv.from_square)
    if not pc:
        return None
    pt = pc.piece_type; mover = board.turn
    if pt == chess.QUEEN:
        tr = chess.square_rank(mv.to_square)
        if (tr <= 1 if mover == chess.WHITE else tr >= 6):
            return "queen_safety"
        if mv.to_square in CENTRAL:
            return "centralize"
    elif pt == chess.ROOK:
        f = chess.square_file(mv.to_square)
        # "open file" requires NO pawns of EITHER colour on the file. A file with an
        # enemy pawn is HALF-open, not open -> use activity framing, never "no pawns".
        any_pawn = any((p := board.piece_at(chess.square(f, r))) and p.piece_type == chess.PAWN for r in range(8))
        return "rook_activity" if any_pawn else "rook_open_file"
    elif pt in (chess.KNIGHT, chess.BISHOP) and mv.to_square in CENTRAL:
        return "centralize"
    elif pt == chess.PAWN:
        ff = chess.square_file(mv.from_square); tf = chess.square_file(mv.to_square)
        adv = abs(chess.square_rank(mv.to_square) - chess.square_rank(mv.from_square))
        # luft = a shelter pawn one step ahead of the king -> only if the king is on
        # that side. An a/h-pawn push far from the king is just space, not king safety.
        ksq = board.king(mover)
        near_king = ksq is not None and abs(chess.square_file(ksq) - tf) <= 1
        if ff == tf and ff in (0, 7) and adv == 1 and near_king:
            return "luft"
        if ff == tf and ff in (0, 1, 6, 7) and adv >= 1:
            return "space"
    return None


def _minor_homes(board):
    """Squares where the side to move still has a knight or bishop at home."""
    rank = 0 if board.turn == chess.WHITE else 7
    return [sq for file, kind in ((1, chess.KNIGHT), (2, chess.BISHOP),
                                  (5, chess.BISHOP), (6, chess.KNIGHT))
            for sq in (chess.square(file, rank),)
            if board.piece_at(sq) == chess.Piece(kind, board.turn)]


def _late_lesson(gt, board, move, san, piece, is_user, *, opening, sees):
    """What stays true of the move once "bring your pieces out first" is not,
    or None while it still is."""
    whose, mover = ("Your", "You") if is_user else ("Their", "Your opponent")
    if gt in ("space", "pawn") and not opening:
        if chess.square_rank(move.to_square) in (1, 6):
            if (chess.square_rank(move.to_square) == 6) == (board.turn == chess.WHITE):
                return (f"{san} — {whose.lower()} pawn is one step from becoming a queen."
                        + ("" if is_user else " Look for a way to stop it."))
        after = board.copy(stack=False)
        after.push(move)
        after.turn = board.turn          # what the pawn could take from here
        hits = [after.piece_type_at(m.to_square) for m in after.legal_moves
                if m.from_square == move.to_square and after.is_capture(m)
                and after.piece_type_at(m.to_square) not in (None, chess.PAWN, chess.KING)]
        if hits:
            name = P[max(hits, key=VAL.get)]
            if is_user:
                return (f"{san} attacks their {name} with a pawn. A pawn is worth less than a "
                        f"{name}, so they have to answer it.")
            return (f"{san} attacks your {name} with a pawn. Do not let a pawn take your "
                    f"{name}: move it, or take the pawn if that is safe.")
        return (f"{mover} pushed a pawn with {san}. A pawn can never go back, so look at "
                "the squares it no longer guards.")
    if gt == "centralize" and is_user and not opening:
        return (f"{san} puts your {piece} in the middle of the board, where it can reach "
                "more squares. Before you go there, check that nothing can chase it away.")
    if gt == "rook_activity" and not sees:
        return (f"{mover} moved a rook with {san}. A rook does most on a line with no pawns "
                "in its way.")
    return None


def _their_check(board, san):
    """The check they just gave, and what the student can really do about it."""
    replies = list(board.legal_moves)
    if len(replies) == 1:
        return f"{san} is check. You have only one legal move: {board.san(replies[0])}."
    checkers = board.checkers()
    king_to, block, take, taken = [], [], [], ""
    for reply in replies:
        kind = board.piece_type_at(reply.from_square)
        if reply.to_square in checkers or board.is_en_passant(reply):
            taken = taken or P[board.piece_type_at(next(iter(checkers)))]
            take.append(kind)
        elif kind == chess.KING:
            king_to.append(chess.square_name(reply.to_square))
        else:
            block.append(kind)

    if not block and not take:
        where = f" to {' or '.join(king_to)}" if len(king_to) < 3 else ""
        return f"{san} is check. You have to move your king{where}."

    def by(kinds):
        return f" with your {P[kinds[0]]}" if len(set(kinds)) == 1 else ""
    ways = (["move your king"] * bool(king_to) + [f"block{by(block)}"] * bool(block)
            + [f"take the {taken}{by(take)}"] * bool(take))
    if len(ways) == 1:
        return f"{san} is check. You have to {ways[0]}."
    return (f"{san} is check. You can {', '.join(ways[:-1])} or {ways[-1]}. "
            "Look at each one before you pick.")


def _good_caption(inp):
    """Good-move (cp<100) teaching caption + verify. Returns caption or None."""
    fb = inp.fen_before; san = inp.played_san
    try:
        b = chess.Board(fb); mv = b.parse_san(san)
    except Exception:
        return None, None
    # ── Checkmate ends the move; these templates assume it does not. ──
    #
    # fb_6fc0dcba448f (Mohit, 2026-10-19, "this is a mate, what's showing here
    # is wrong"). On 8/6p1/8/3R4/P2Pn2p/6kP/4r1P1/2B3K1 b, Re1# delivered mate
    # and the card read:
    #
    #   "Your opponent has checked your king with Re1#. You have to answer it
    #    right now - move the king, block the line, or take the piece that is
    #    checking. Nothing else is allowed. Look at all three before you pick."
    #
    # The position has ZERO legal moves. The card asked a mated player to pick
    # between three options that do not exist.
    #
    # The check branch below tests `b.gives_check(mv)`, which is also true of
    # mate, and the capture branches above it never test for check at all — so
    # a mating capture would have said "take back to keep the material even".
    # The guard therefore sits here, before any branch, rather than inside one.
    #
    # Abstaining is the whole fix: this layer SWAPS caption text over whatever
    # the pipeline produced, and the pipeline already had the right words —
    # R01_mate, "Re1#. Checkmate. When the king is exposed, calculate every
    # check to the end." Returning None restores it. No new template is needed
    # and none should be written, or there would be two mate sentences to keep
    # true. See memory/project_distilled_layer_overwrites_rules.
    _after = b.copy(stack=False)
    _after.push(mv)
    if _after.is_checkmate() or _after.is_stalemate():
        return None, None

    is_user = bool(getattr(inp, "mover_is_user", True))
    # The previous card told them to play this move. A generic lesson that
    # then hedges ("that can be okay, but first ...") contradicts our own
    # advice one move earlier, so confirm the move instead.
    # Do not hedge about a move the player had no choice about, or that was the
    # best move on the board. fb_fbdee5ee58be: Qd1 was played IN CHECK with only
    # three legal moves and was the engine's own choice, and the caption answered
    # "that keeps it safe, but it does not do much". Mohit: "wrong fact, it is
    # doing a very big job". All three signals are read off the board or the
    # stored best move -- nothing is inferred.
    if is_user:
        _was_best = bool(
            inp.best_move_san
            and str(inp.best_move_san).replace("+", "").replace("#", "")
            == str(san).replace("+", "").replace("#", "")
        )
        _in_check = b.is_check()
        pc_type = b.piece_type_at(mv.from_square)
        _legal = b.legal_moves.count()
        if _in_check or _was_best or _legal <= 3:
            if _legal <= 3:
                few = {2: "two", 3: "three"}.get(_legal)
                if few is None:
                    said = (f"You were in check, and {san} was your only legal move."
                            if _in_check else f"{san} was your only legal move.")
                else:
                    said = (f"You were in check, with only {few} legal moves."
                            if _in_check else f"You had only {few} legal moves.")
                    said += (f" {san} was the best of them." if _was_best
                             else f" You chose {san}.")
                return ("good_forced_reply", said)
            if _in_check:
                how = ("moves your king out of check" if pc_type == chess.KING
                       else "takes the piece that gave check" if mv.to_square in b.checkers()
                       or b.is_en_passant(mv) else "blocks the check")
                return ("good_answers_check", f"{san} {how}."
                        + (" It was the best move." if _was_best else ""))
            return ("good_was_best",
                    f"{san} is the best move in this position.")

    if is_user and getattr(inp, "move_was_our_recommendation", False):
        return ("good_followed_coach",
                f"Good — {san} is exactly the move to play here.")
    TSET = GOOD_T if is_user else OPP_T
    prefix = "good_" if is_user else "opp_"
    pc = b.piece_at(mv.from_square)
    piece = P.get(pc.piece_type, "piece") if pc else "piece"
    to_sq = chess.square_name(mv.to_square)
    if mv.promotion and not b.is_capture(mv):
        new = P.get(mv.promotion, "piece")
        taken_by = next((P.get(_after.piece_at(m.from_square).piece_type, "piece")
                         for m in _after.legal_moves if m.to_square == mv.to_square), None)
        whose, other = ("your", "Their") if is_user else ("their", "Your")
        return (prefix + "promotes", f"{san} — {whose} pawn reached the end of the board and became a {new}"
                + (", with check." if _after.is_check() else ".")
                + (f" {other} {taken_by} can take it." if taken_by else ""))
    if san in ("O-O", "O-O-O"):
        gt = "castle"
    elif b.is_capture(mv):
        after = b.copy(); after.push(mv); target = b.piece_at(mv.to_square)
        recapturable = bool(target and len(after.attackers(not b.turn, mv.to_square)) > 0)
        # mover already behind => this capture is restoring lost material (a trade/
        # recapture), NOT winning free material.
        mover_behind = (_material(b, b.turn) - _material(b, not b.turn)) <= -100
        free = bool(target) and not recapturable and not mover_behind
        tgt = P.get(target.piece_type, "piece") if target else "piece"
        if is_user:
            if free:
                return ("good_capture_free", f"{san} wins the free {tgt} — when an enemy piece sits undefended and it is safe to take, take it.")
            return ("good_trade", f"{san} takes the {tgt}. A trade is fine when it keeps your material even — just count what comes off each side.")
        # opponent capturing the student's piece
        if free:
            return ("opp_capture_free", f"{san} takes your undefended {tgt} — before each move, check which of your pieces are unguarded so you don't lose material.")
        return ("opp_trade", f"{san} takes your {tgt}. If you can, take back to keep the material even.")
    else:
        # don't PRAISE a sub-par move (31-99cp inaccuracy) as "active" / "a safer
        # square" — stay silent rather than reward a move that lost ground.
        if abs(getattr(inp, "cp_loss", 0) or 0) > 30:
            return None, None
        st = _subtype(b, mv)
        # A check is not "other". Measured 2026-09-20: with no check branch,
        # every opponent check fell through to the catch-all, which says the
        # move "does not really hit anything of yours, so do not worry" -- on a
        # move that attacks the king. Two of those shipped in a single game
        # (Qf8+, Qf4+). A check is the one opponent move a beginner MUST read,
        # so it is tested before every other category.
        if b.gives_check(mv) and not is_user:
            return ("opp_check", _their_check(_after, san))
        elif st and TSET.get(st):
            gt = st
        elif pc and pc.piece_type == chess.PAWN:
            gt = "pawn"
        elif mv.from_square in _minor_homes(b):
            gt = "develop"
        else:
            gt = "other"
        # "Bring your other pieces out first" needs one of the student's still at home.
        opening = bool(_minor_homes(b if is_user else _after))
        # "Eyes a target" needs a target the rook can see.
        sees = _after.attacks(mv.to_square) & _after.occupied_co[_after.turn] & ~_after.kings
        late = _late_lesson(gt, b, mv, san, piece, is_user, opening=opening, sees=bool(sees))
        if is_user and b.gives_check(mv) and (late or gt in ("other", "queen_safety")):
            return None, None            # a check is not a calm move: it has words of its own
        if late:
            return (prefix + gt + "_late", late)
    tmpl = TSET.get(gt) or TSET.get("other")
    if not tmpl:
        return None, None
    # "a calm, safe spot", "a good, safe spot", "back to a safe spot": said of
    # the square the piece now stands on, so only when nothing can take it
    # there without losing by it. G-S10-28 7.Bh6 offers the bishop for
    # Bxh6 Qxh6 and would have read "a calm, safe spot".
    if is_user and gt in ("other", "centralize", "queen_safety") and not b.is_capture(mv):
        from services.caption_rules import swap_for_taker
        if any(swap_for_taker(_after, m) >= 0
               for m in _after.legal_moves if m.to_square == mv.to_square):
            return None, None
    try:
        cap = tmpl.format(move=san, piece=piece, to_square=to_sq)
    except Exception:
        return None, None
    import re
    return (prefix + gt, re.sub(r"\s{2,}", " ", cap).strip())


def _opening_caption(inp):
    """Name the opening (highest teaching value in the opening phase) using the
    deterministic opening_book recognizer. Fires only when the just-played move
    COMPLETES a recognized named line — returns its curated teaching caption."""
    # only in the opening phase — else a recurring SAN (e.g. ...c5 on move 56) gets
    # wrongly named as the opening.
    if int(getattr(inp, "full_move_number", 0) or 0) > 12:
        return None
    try:
        from services.decryption_voice.opening_book import recognize_opening_from_history
        hist = list(getattr(inp, "move_history_san", []) or []) + [inp.played_san]
        ob = recognize_opening_from_history(hist)
        if ob and ob.get("caption"):
            return (ob["caption"], "distilled:opening:" + (ob.get("name") or "book"))
    except Exception:
        pass
    return None


def _passes_verify(inp, cap):
    """Self-verify the caption's claims on the board (free piece / recapture / piece
    on square / mate). Returns False if any claim is board-false -> caller abstains.
    This is the safety net: never ship a board-false claim, even if a template slips."""
    try:
        b = chess.Board(inp.fen_before); b.push_san(inp.played_san); fen_after = b.fen()
    except Exception:
        fen_after = None
    facts = {"move_san": inp.played_san, "fen_before": inp.fen_before, "fen_after": fen_after,
             "is_user_move": bool(getattr(inp, "mover_is_user", True)), "cp_loss": abs(inp.cp_loss or 0),
             "best_move_san": inp.best_move_san, "pv_after_best": inp.pv_after_best or [],
             "pv_after_played": inp.pv_after_played or []}
    try:
        from services.narrator_claim_verifier import verify_caption
        return not verify_caption(cap, facts)
    except Exception:
        return True  # verifier unavailable -> don't block


def _trap_caption(inp):
    """A move that traps an enemy piece, said in one short sentence.

    2026-09-16. The card for such a move used to read "b4 is the best move in
    this position" — true, and worth nothing to a 600. It now names what the
    move DOES. The caption stays deliberately short because the board is
    carrying the picture: caption_arrows draws one arrow from each of our
    pieces to each square the trapped piece can still reach (see
    caption_pipeline, "Trap visualisation on OUR move"). Words should only
    carry what the arrows cannot.

    Right-or-silent: the detector plays out every escape square and SEE-scores
    it, so "every square it can reach is covered" is only ever asserted when
    that is true of this position. Returns None otherwise.
    """
    try:
        import chess
        from services.caption_facts import _recommended_move_traps_piece
        board = chess.Board(inp.fen_before)
        move = board.parse_san(inp.played_san)
    except Exception:
        return None
    trap = None
    try:
        trap = _recommended_move_traps_piece(board, move)
    except Exception:
        return None
    if not trap:
        return None
    piece = trap.get("piece") or "piece"
    square = trap.get("square") or ""
    if not square:
        return None

    # Don't say it twice. b4 traps the knight on a5; Black takes with Bxb4 and
    # cxb4 re-establishes exactly the same cage, so both cards rendered the
    # identical sentence back to back. A coach says it once. If our PREVIOUS
    # move already trapped this same piece on this same square, stay silent
    # and let the earlier card own the lesson.
    history = list(getattr(inp, "move_history_san", []) or [])
    if len(history) >= 2:
        try:
            prev_board = chess.Board()
            for san in history[:-2]:
                prev_board.push_san(san)
            prev_move = prev_board.parse_san(history[-2])
            prev_trap = _recommended_move_traps_piece(prev_board, prev_move)
            if (prev_trap
                    and prev_trap.get("square") == square
                    and prev_trap.get("piece") == piece):
                return None
        except Exception:
            # Unreplayable history: fail open and show the caption rather than
            # silently dropping a real lesson.
            pass
    blocked = trap.get("blocked_by_own") or []
    san = inp.played_san
    if blocked:
        # Naming the self-block is the part a beginner misses: the piece has
        # fewer squares than it looks because its OWN side is in the way.
        caption = (
            f"{san} traps the {piece} on {square}. Every square it can reach "
            f"is covered, and its own side blocks {blocked[0]}."
        )
    else:
        caption = (
            f"{san} traps the {piece} on {square}. Every square it can reach "
            f"is covered."
        )
    return (caption, "facts:traps_piece")


# One pawn up on one square is often won back on another, so no claim is made.
A_PIECE_AHEAD = 150


def _they_get_it_back(inp, after) -> str:
    """Why the piece the student just took is not free, or "" when it is."""
    from services.caption_facts import legal_exchange_gain
    from services.line_balance import CANNOT_TELL, LOST, lost_or_not, taken_for_nothing
    verdict, _ = lost_or_not(inp.fen_before, [inp.played_san, *(inp.pv_after_played or [])], 0)
    if verdict == LOST or (verdict == CANNOT_TELL
                           and taken_for_nothing(inp.fen_before, [inp.played_san])):
        return ""
    squares = {m.to_square for m in after.legal_moves if after.is_capture(m)}
    gain, square = max(((legal_exchange_gain(after, sq, after.turn), sq) for sq in squares),
                       default=(0, None))
    if gain >= 200 and after.piece_at(square):
        return (f"But they can take your {P[after.piece_type_at(square)]} on "
                f"{chess.square_name(square)} next.")
    return "But they win something back for it." if verdict != CANNOT_TELL else ""


def _we_get_it_back(inp) -> str:
    """Why the piece just taken from the student is not simply lost, or ""."""
    from services.line_balance import NOT_LOST, lost_or_not
    fen, line = getattr(inp, "prev_user_line", None) or (None, [])
    history = list(getattr(inp, "move_history_san", []) or [])
    if not fen or not line:
        return ""
    before = chess.Board(fen)
    ours = before.parse_san(line[0])
    took = before.piece_type_at(ours.to_square)
    # A piece the student was only taking back was paid for already.
    earlier = history[-2] if len(history) > 1 else ""
    if "x" in earlier and earlier.rstrip("+#").endswith(chess.square_name(ours.to_square)):
        took = None
    if took and took != chess.PAWN:
        mine = chess.Board(inp.fen_before)
        lost = mine.piece_type_at(mine.parse_san(inp.played_san).to_square)
        theirs = P[took]
        if abs(VAL[took] - VAL[lost]) <= 50:
            return f"You took their {theirs} first, so it is an even trade."
        return f"You took their {theirs} first, so it is your {P[lost]} for their {theirs}."
    if len(line) > 1 and line[1] == inp.played_san and lost_or_not(fen, line, 1)[0] == NOT_LOST:
        return "But you can win a piece in return. Look for it."
    return ""


def _facts_caption(inp):
    """Why-Now Coach Layer (proof slice): consume the CANONICAL verified facts from
    caption_facts (single-source — do NOT recompute) to produce a POSITION-SPECIFIC
    capture/material caption that names the real defender(s), instead of a generic
    move-type template. Returns (caption, rule) or None to fall through."""
    try:
        from services.caption_facts import extract_facts
        f = extract_facts(
            fen_before=inp.fen_before, played_san=inp.played_san, best_move_san=inp.best_move_san,
            eval_before_cp=inp.eval_before_cp, eval_after_cp=inp.eval_after_cp, cp_loss=abs(inp.cp_loss or 0),
            pv_after_played=inp.pv_after_played or [], pv_after_best=inp.pv_after_best or [],
            move_history_san=list(getattr(inp, "move_history_san", []) or []),
            full_move_number=int(getattr(inp, "full_move_number", 0) or 0),
            mover_is_user=bool(getattr(inp, "mover_is_user", True)))
    except Exception:
        return None
    is_user = bool(getattr(inp, "mover_is_user", True))
    cap = f.get("captured_piece_type")
    if not cap:
        return None
    # WHO CAN TAKE BACK is read from the legal moves on the board AFTER the
    # capture. Not from the pieces that look at the square: a king cannot take
    # a guarded queen, and a pinned piece cannot take at all. (Before that it
    # was our own defenders by mistake, and called 198 of 414 guarded pieces
    # free: fb_6a7c9f8823ac.)
    try:
        board = chess.Board(inp.fen_before)
        move = board.parse_san(inp.played_san)
    except Exception:
        return None
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate() or after.is_stalemate():
        return None                      # the pipeline says that, and better
    from services.caption_facts import legal_exchange_gain
    kinds = {after.piece_type_at(reply.from_square) for reply in after.legal_moves
             if reply.to_square == move.to_square}
    takers = [P[kind] for kind in sorted(kinds)]     # the cheapest first
    guarded = bool(after.attackers(after.turn, move.to_square))
    worth = VAL.get(board.piece_type_at(move.to_square), VAL[chess.PAWN])
    san = inp.played_san
    gain = legal_exchange_gain(board, move.to_square, board.turn, first_move=move)
    ours = P.get(board.piece_type_at(move.from_square), "piece")
    # A piece taken back was lost a move earlier: neither "free" nor "even".
    history = list(getattr(inp, "move_history_san", []) or [])
    last = str(history[-1] if history else getattr(inp, "prev_move_san", None) or "")
    back = "x" in last and last.rstrip("+#").split("=")[0].endswith(chess.square_name(move.to_square))
    level = _material(after, True) == _material(after, False)
    if is_user:
        dn = " and ".join(f"their {p}" for p in takers[:2])
        if back:
            rest = (f" T{dn[1:]} can take again, so count both sides before you swap." if takers
                    else (" Now both sides have the same amount left." if level
                          else " Nothing of theirs can take again.")
                    + " When they take, always look for a way to take back.")
            return (f"{san} takes back. Their {cap} comes off the board.{rest}", "facts:recapture")
        if not takers:
            free = "can take back" if guarded else "guards it"
            but = _they_get_it_back(inp, after) if cap != "pawn" else ""
            if but:
                return (f"{san} takes the {cap}, and it cannot be taken back. {but}", "facts:capture_free")
            return (f"{san} wins the {cap} for nothing — nothing of theirs {free}. When an enemy piece sits with no defender, take it.", "facts:capture_free")
        if gain >= A_PIECE_AHEAD:
            return (f"{san} takes the {cap}. T{dn[1:]} can take back, but you still come out ahead.", "facts:capture_ahead")
        if gain < -50:
            return (f"{san} gives up your {ours} for the {cap}, because {dn} can take back. Before you give up more than you take, look further ahead.", "facts:sacrifice")
        if gain > 50:
            return (f"{san} takes the {cap}, and {dn} can take back. Count attackers and defenders before you swap.", "facts:trade_pawn")
        return (f"{san} takes the {cap}, but {dn} can take back — so it is an even trade. Count attackers and defenders before you swap.", "facts:trade")
    # opponent captured the student's piece
    dn = " and ".join(f"your {p}" for p in takers[:2])
    if back:
        rest = (f" Y{dn[1:]} can take again, so count both sides first." if takers
                else (" Now both sides have the same amount left." if level
                      else " Nothing of yours can take again.")
                + " Before you take, look at what can take back.")
        return (f"{san} takes back. Your {cap} comes off the board.{rest}", "facts:opp_recapture")
    if not takers:
        but = _we_get_it_back(inp) if cap != "pawn" else ""
        if but:
            return (f"{san} takes your {cap}. {but}", "facts:opp_capture_free")
        return (f"{san} takes your {cap} and nothing takes back. Before each move, check that your pieces are guarded.", "facts:opp_capture_free")
    if gain >= A_PIECE_AHEAD:
        return (f"{san} takes your {cap}. Y{dn[1:]} can take back, but they still come out ahead.", "facts:opp_capture_ahead")
    if gain < -50:
        return (f"{san} takes your {cap}, but {dn} can take back, and their {ours} is worth more. Look for a trick before you take it.", "facts:opp_sacrifice")
    if gain > 50:
        if gain >= worth:
            return (f"{san} takes your {cap}. Y{dn[1:]} can take back, but that does not help. Count both sides first.", "facts:opp_trade_pawn")
        return (f"{san} takes your {cap}, but {dn} can take back. Take back, so you do not stay a {cap} behind.", "facts:opp_trade_pawn")
    return (f"{san} takes your {cap}, but {dn} can take back — an even trade. Recapture to keep material level.", "facts:opp_trade")


def try_distilled_caption(inp) -> Optional[Tuple[str, str]]:
    """Entry point. Returns (caption, rule_name) or None (abstain). NO LLM, NO DB."""
    if not GOOD_T and not MISTAKE_T:
        return None
    try:
        cp = inp.cp_loss or 0
        result = None
        # Nothing here is worth saying over "Checkmate."
        if str(inp.played_san or "").endswith("#"):
            return None
        # Opening identity first: a book move that completes a named opening is
        # taught by NAME (Sicilian/Italian/...) — more valuable than a generic
        # move-type caption. Only for non-mistakes; a blunder's coaching wins.
        if cp < 100:
            result = _opening_caption(inp)
        # Why-Now proof slice: prefer position-specific facts (names the real
        # defender) over a generic capture template, for non-mistake captures.
        # A move that cages an enemy piece is the most teachable thing on the
        # card — more so than "best move in this position" — and the board is
        # already drawing the cage, so say it plainly and briefly.
        if result is None and cp < 100:
            result = _trap_caption(inp)
        if result is None and cp < 100:
            result = _facts_caption(inp)
        if result is None:
            if cp >= 100:
                lab = _classify_mistake(inp)
                cap = _mistake_caption(inp, lab) if lab else None
                result = (cap, "distilled:" + lab) if cap else None
            else:
                rn, cap = _good_caption(inp)
                result = (cap, "distilled:" + rn) if cap else None
        if not result or not result[0]:
            return None
        # Safety net: abstain if the finished caption makes any board-false claim.
        if not _passes_verify(inp, result[0]):
            return None
        return result
    except Exception:
        return None
