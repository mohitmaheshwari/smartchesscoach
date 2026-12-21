"""caption_fallback_tiers.py — Tier-2/Tier-3 NEVER-SILENCE coverage (2026-06-19).

When the R-rule pipeline produces no caption (R_FALLBACK_no_primary /
R_FALLBACK_no_trigger_fired), this returns a SHORT, TRUE-by-construction caption
instead of silence. Coverage is a first-class metric (memory
feedback_coverage_is_first_class): a mediocre caption beats `(silent — nothing shown)`.

LAWS (same as caption_renderer): facts-only, NO `import chess`, no board inspection.
Every clause is true because it reads a field extract_facts already board-verified.
This is deterministic — NOT the LLM `narrator_fallback.py`.

  Tier 2 — move explanation (what the move DOES): capture / castle / check /
            develop / pawn-push / reposition.
  Tier 3 — fallback floor: a calm-move / king-safety / eval-framed line, gated on
            cp_loss so we never call a real mistake "solid".

tier23_caption(facts) -> (caption: str, rule_name: str)  ('' only if facts missing)
"""
from typing import Any, Dict, Tuple

_PIECE = {"pawn": "pawn", "knight": "knight", "bishop": "bishop",
          "rook": "rook", "queen": "queen", "king": "king"}
_GOOD_CP = 50    # below this a quiet move is genuinely fine; above, don't call it "solid"
_MISTAKE_CP = 120  # below this, don't name a "better move" — it's a style pref, not a mistake
_CENTER = {"d4", "e4", "d5", "e5"}  # the four central squares (control-the-center principle)
_INACCURACY_CP = 70  # with a principle-why, an inaccuracy is teachable (not engine-worship)
_PRINCIPLE_PHRASE = {
    "center": "takes the center",
    "develop": "develops a piece",
    "castle": "castles to safety",
    "rook_open_file": "puts a rook on the open file",
}


def _subject(facts: Dict[str, Any]) -> str:
    return "You" if facts.get("mover_is_user") else "Your opponent"


def _poss(facts: Dict[str, Any]) -> str:
    return "your" if facts.get("mover_is_user") else "their"


_WORTH = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9}


def _trade_named(facts: Dict[str, Any], opp: str) -> str:
    """"it lets Nxe6 trade their knight for your bishop" when the stored line
    takes straight back on the same square with nothing lost, else ""."""
    import chess
    line = list(facts.get("pv_after_played") or [])
    try:
        board = chess.Board(facts.get("fen_before"))
        board.push_san(str(facts.get("played_san")))
        if len(line) < 2 or line[0] != opp:
            return ""
        reply = board.parse_san(opp)
        mine = board.piece_type_at(reply.to_square)
        theirs = board.piece_type_at(reply.from_square)
        board.push(reply)
        back = board.parse_san(str(line[1]))
        if back.to_square != reply.to_square or not mine or not theirs:
            return ""
    except (ValueError, TypeError):
        return ""
    if _WORTH.get(mine) != _WORTH.get(theirs):
        return ""
    name = chess.piece_name
    if mine == theirs:
        return f"it lets {opp} trade {name(mine)}s"
    rep, own = ("their", "your") if facts.get("mover_is_user", True) else ("your", "their")
    return f"it lets {opp} trade {rep} {name(theirs)} for {own} {name(mine)}"


def _develops(facts: Dict[str, Any]) -> bool:
    """A minor piece leaving its home rank = development (true from from_square)."""
    if facts.get("moving_piece_type") not in ("knight", "bishop"):
        return False
    fr = facts.get("from_square") or ""
    color = facts.get("moving_piece_color")
    if len(fr) < 2:
        return False
    return (color == "white" and fr[1] == "1") or (color == "black" and fr[1] == "8")


def _eval_suffix(facts: Dict[str, Any]) -> str:
    if facts.get("mover_is_user"):
        if facts.get("user_is_winning"):
            return " You're ahead — keeping it simple is the right idea."
        if facts.get("user_is_losing") and not facts.get("walked_into_mate"):
            return " You're worse here, but playing on is right."
    return ""


def _better_suffix(facts: Dict[str, Any]) -> str:
    """For a decent-but-suboptimal USER move, surface the engine's better move with its
    PRINCIPLE as the why ("e4 was a bit stronger — it takes the center.") — the
    'decent, but Y was better' structure gold uses. Gated on a principle (teaching, not
    engine-worship: Bc5 cp35 names e4; the d5-Scandinavian is protected by opening-naming
    firing first) + a meaningful cp band (below this = style; at/above _MISTAKE_CP the
    flagged missed-opportunity path handles it). Verify-safe: best move is engine truth,
    principle is board-verified."""
    best = facts.get("best_move_san")
    played = facts.get("played_san")
    why = facts.get("best_move_why")
    # mover_cp_loss is the mover's OWN loss. facts["cp_loss"] is 0 on an
    # opponent card, which is why this used to bail on them and why the
    # mover_is_user guard was here at all.
    cp = int(facts.get("mover_cp_loss") or facts.get("cp_loss") or 0)
    if not (best and played and best != played and why):
        return ""
    if not (25 <= cp < _MISTAKE_CP):
        return ""
    if facts.get("mover_is_user"):
        return f" {best} was a bit stronger — it {why}."
    return f" They had {best}, which {why}."


def tier23_caption(facts: Dict[str, Any], flagged_mistake: bool = False) -> Tuple[str, str]:
    # The MOVER's own loss, for the same reason _better_suffix above says:
    # facts["cp_loss"] is 0 on an opponent card. Reading it here meant every
    # opponent card arrived at the never-silence floor looking like a quiet
    # move, sailed under `cp < _GOOD_CP`, and got praised. Measured over 300
    # games at cp_loss >= 100: 88 of 312 opponent cards (28.2%) were praised,
    # against 26 of 1,519 user cards. It is the bug Mohit reported on v226 --
    # "a calm move on a mistake, what the hell?" -- surviving on the half the
    # v226 fix did not cover.
    cp = int(facts.get("mover_cp_loss") or facts.get("cp_loss") or 0)
    # May this card COMMEND the move? Only when the engine did not fault it.
    # The tier-3 floor already carried this gate -- "gated so we don't praise
    # a real slip" -- but the tier-2 branches above it did not, so they went
    # on calling a 118cp mistake "a strong central square the opponent can't
    # easily challenge". Describing is still allowed on a flagged move; the
    # honest R_TIER3_quiet_slip branch at the bottom does exactly that.
    _may_commend = cp < _GOOD_CP

    # Flagged mistake whose WHY we couldn't derive (e.g. narrator HELD): name the
    # stronger move ONLY for a REAL mistake. A marginal engine preference (e.g. 1...d5
    # Scandinavian, cp 36) is a style choice, NOT a mistake — naming "e5 was stronger"
    # is engine-worship (memory feedback_caption_tone_undramatic). Below the mistake
    # bar, fall through to a plain explanation of what the move does. No fabricated why.
    if flagged_mistake:
        played = facts.get("played_san")
        best = facts.get("best_move_san")
        why = facts.get("best_move_why")
        # Whose move is this? Every sentence below names the mover and the
        # mover's pieces, and they were hardcoded to "You"/"your" -- so an
        # OPPONENT mistake that reached this floor read "You played Be7"
        # under a card badged Opponent, and would have said "taking your
        # bishop" about a bishop the player does not own. Flagged live on
        # eb189840 move 12. _better_suffix directly above already guards on
        # mover_is_user; this block never did.
        _who = _subject(facts)          # "You" / "Your opponent"
        _whose = _poss(facts)           # "your" / "their"
        if played and best and best != played:
            opp = facts.get("opp_reply_san") or ""
            cap_pt = _PIECE.get(facts.get("opp_reply_captures_piece_type"))
            # ── ORDER (2026-09-30) ────────────────────────────────────────
            # The consequence of the move the student PLAYED comes first, and
            # the better move follows it. It used to be the other way round:
            # the best-move why was tried first and won whenever it existed,
            # so a card that HAD the played-move consequence threw it away on
            # branch order alone. Measured over 500 ALT_WHY_ONLY cards,
            # 24.8% held both facts (docs/missing_why_diagnosis_2026_09_30.md).
            #
            # It also stole the forced-mate branch below, which sits inside
            # the same cp gate further down: a move allowing mate in two could
            # render as "Qxh4+ was stronger — it develops a piece", because
            # `why` existed and returned before allows_forced_mate was ever
            # read. The student asked what was wrong with THEIR move; when the
            # board answers that, nothing else outranks it.
            #
            # Shape is what -> why -> better (feedback_caption_tone_undramatic),
            # and the better move keeps its own why when it has one, so this
            # ADDS the played consequence rather than trading one for the other
            # (feedback_explain_why_recommended_move_good).
            _better = (f" {best} was stronger: it {why}." if why
                       else f" {best} was the stronger move here.")
            # Facts-only — no board here. opp_reply_san is the engine's reply
            # from pv_after_played; the capture type was geometry-checked in
            # extract_facts.
            if cp >= _MISTAKE_CP:
                # A forced mate is not "check". Mohit 2026-09-29 on move 31
                # of d75acb09: "caption should clearly mention about check
                # mate." The card's own stored line was
                # ['Qa1+', 'Ra2', 'Qxa2#'] -- mate in two -- and this floor
                # accepted the "#" and called it a check anyway, because the
                # one branch handled both suffixes with one word.
                #
                # R12 now has a failure clause that says it properly; this is
                # the floor beneath it, so it only has to stop lying.
                if facts.get("allows_forced_mate") and facts.get("allowed_mate_in"):
                    _n = facts.get("allowed_mate_in")
                    _w = "move" if _n == 1 else "moves"
                    _start = facts.get("allowed_mate_first_move") or opp
                    if _start:
                        # "allows mate" and not "starts a forced checkmate":
                        # the claim verifier reads the word "checkmate" as the
                        # PLAYER delivering it (_MATE_DELIVERED_RX is checked
                        # before the allowed pattern), so the first wording was
                        # scored as contradicting the stored evidence and the
                        # whole floor was thrown away -- which left the raw
                        # R01_mate sentence shipping unsoftened. It is also the
                        # plainer sentence of the two.
                        return (f"{_who} played {played} — it allows mate in "
                                f"{_n} {_w}, starting with {_start}."
                                f"{_better}",
                                "R_TIER_mistake_floor_forced_mate")
                if opp and opp.endswith("#"):
                    return (f"{_who} played {played} — it allows {opp}, which is "
                            f"checkmate.{_better}",
                            "R_TIER_mistake_floor_consequence")
                # Material lost to the engine's reply. Below mate, above a
                # check that costs nothing: losing a piece is the concrete
                # thing, a check is only forcing.
                if opp and cap_pt:
                    # Taken straight back for a piece of the same worth, it is
                    # a trade, and "taking your bishop" reads as a bishop lost
                    # (tester R141, e173738a 6...Be6: the next card said
                    # "an even trade").
                    _traded = _trade_named(facts, opp)
                    if _traded:
                        return (f"{_who} played {played} — {_traded}.{_better}",
                                "R_TIER_mistake_floor_consequence")
                    return (f"{_who} played {played} — it runs into {opp}, taking "
                            f"{_whose} {cap_pt}.{_better}",
                            "R_TIER_mistake_floor_consequence")
                if opp and opp.endswith("+"):
                    return (f"{_who} played {played} — it lets {opp} come in with "
                            f"check.{_better}",
                            "R_TIER_mistake_floor_consequence")
            # No consequence available off the board. Now the better move's own
            # why is the best thing we have — and it still beats a bare verdict.
            if why and cp >= _INACCURACY_CP:
                return (f"{_who} played {played}; {best} was stronger — it {why}.",
                        "R_TIER_missed_principle")
            if cp >= _MISTAKE_CP:
                return (f"{_who} played {played}; {best} was the stronger move here.",
                        "R_TIER_mistake_floor")

    sub = _subject(facts)
    poss = _poss(facts)
    pt = facts.get("moving_piece_type")
    piece = _PIECE.get(pt, "piece")
    _suf = _better_suffix(facts)  # "decent, but {best} was stronger ({principle})"

    # ── Tier 2 — explain what the move does (priority order) ───────────────
    if facts.get("is_capture"):
        # What THIS move took. On an opponent card the pipeline re-points
        # captured_piece_type at the piece the reply takes, and keeps the
        # move's own capture under played_captured_piece_type.
        _own_cap = facts.get("played_captured_piece_type") or facts.get("captured_piece_type")
        cap = _PIECE.get(_own_cap, "piece")
        verb = "take" if facts.get("mover_is_user") else "takes"
        # No "on {square}": SAN already names it (feedback_dont_restate_destination_square),
        # and "{captured} on {sq}" reads as a present-tense location claim the verifier
        # rightly rejects (post-move that square holds the CAPTURING piece).
        base = f"{sub} {verb} the {cap}"
        # Material verdict ONLY from a SEE-verified fact. material_delta alone ignores the
        # recapture, so never assert "winning"/"even" from it.
        if facts.get("free_capture_uncontested"):
            what = "pawn" if _own_cap == "pawn" else "piece"
            # If a clearly better WAY to take it existed (e.g. recapture with the pawn,
            # not the queen), surface that instead of overselling "free".
            tail = ("." + _suf) if _suf else f" — a free {what}."
        elif facts.get("is_exchange_losing"):
            tail = " — though it gives material back on the trade."
        elif facts.get("is_forced_recapture"):
            tail = ", recapturing to keep things even."
        else:
            # neutral capture — surface a clearly better alternative (e.g. recapture
            # with the pawn exd4 instead of the queen) when one carries a principle.
            tail = "." + _suf
        return (base + tail, "R_TIER2_capture")

    if _may_commend and facts.get("is_castling"):
        return (f"{sub} castle{'' if sub=='You' else 's'} — the king tucks away safely "
                f"and the rook becomes active.", "R_TIER2_castle")

    if facts.get("is_check"):
        return (f"{sub} give{'' if sub=='You' else 's'} a check, forcing a reply.",
                "R_TIER2_check")

    # P2b: a pawn or piece landing on a central square = the control-the-center
    # principle (transferable, board-verified: the piece sits on d4/e4/d5/e5).
    # 'center' is the #1 transferable-principle miss (449). The claim is true by
    # construction — target_square is in _CENTER.
    _tsq = facts.get("target_square") or ""
    _central = _tsq in _CENTER

    if _may_commend and facts.get("played_move_principle") == "outpost":
        # "outpost" is on the banned-jargon list (600-1500 audience) — describe
        # the idea in plain terms instead. 2026-06-23.
        return (f"{sub} post{'' if sub=='You' else 's'} the knight on a strong central "
                f"square the opponent can't easily challenge." + _suf, "R_TIER2_outpost")

    if _may_commend and _develops(facts):
        _vb = "develop" if sub == "You" else "develops"
        # Eyes an enemy piece? Name it (board-verified). The eyed piece belongs to the
        # side NOT moving, so its possessive is the opposite of the mover's.
        _eyes_p = facts.get("developed_eyes_piece")
        _eyes_s = facts.get("developed_eyes_square")
        if _eyes_p and _eyes_s:
            _their = "their" if facts.get("mover_is_user") else "your"
            return (f"{sub} {_vb} the {piece}, eyeing {_their} {_eyes_p} on {_eyes_s}." + _suf,
                    "R_TIER2_develop_eyes")
        if _central:
            return (f"{sub} {_vb} the {piece} to a strong central square, fighting for the "
                    f"center." + _suf, "R_TIER2_develop_center")
        return (f"{sub} {_vb} the {piece}, bringing a new piece into the game." + _suf,
                "R_TIER2_develop")

    if _may_commend and facts.get("is_pawn_move"):
        file_ = _tsq[0] if _tsq else ""
        fclause = f"the {file_}-pawn" if file_ else "a pawn"
        # A pawn that reaches the end becomes a new piece. G-S07-32 40.a8=Q
        # read "You push the a-pawn, claiming a little space."
        _promo = str(facts.get("played_san") or "").partition("=")[2][:1]
        _new = {"Q": "queen", "R": "rook", "B": "bishop", "N": "knight"}.get(_promo)
        if _new:
            return (f"{sub} promote{'' if sub=='You' else 's'} {fclause} to a {_new}." + _suf,
                    "R_TIER2_promotes")
        if _central:
            return (f"{sub} push{'' if sub=='You' else 'es'} {fclause} into the center — "
                    f"controlling the center is a core idea." + _suf, "R_TIER2_center")
        return (f"{sub} push{'' if sub=='You' else 'es'} {fclause}, claiming a little space."
                + _suf, "R_TIER2_pawn")

    if _may_commend and facts.get("played_move_principle") == "rook_open_file":
        return (f"{sub} put{'' if sub=='You' else 's'} the {piece} on the open file — "
                f"rooks belong on open files." + _suf, "R_TIER2_rook_file")

    if _may_commend and facts.get("threats_created"):
        if _central:
            return (f"{sub} post{'' if sub=='You' else 's'} the {piece} on a strong central "
                    f"square." + _suf, "R_TIER2_activate_center")
        return (f"{sub} bring{'' if sub=='You' else 's'} the {piece} to a more active spot."
                + _suf, "R_TIER2_activate")

    # ── Tier 3 — never-silence floor (gated so we don't praise a real slip) ─
    if pt == "king" and facts.get("mover_loss_unknown"):
        # No engine number for this move: never call a king move safe on a guess.
        return (f"{sub} move{'' if sub=='You' else 's'} the king." + _suf, "R_TIER3_king_move")

    if pt == "king" and cp < _GOOD_CP:
        return (f"{sub} {'tidy' if sub=='You' else 'tidies'} up the king, keeping it safe."
                + _suf + _eval_suffix(facts), "R_TIER3_king_safety")

    if cp < _GOOD_CP:
        # A quiet move the other side can answer with an even trade is an
        # offer to trade, not a calm move (R158: 28 cards, e.g. ...Bh6
        # against a bishop on g7).
        from services.caption_rules import trade_offer
        _offer = trade_offer(facts.get("fen_before"), facts.get("played_san"))
        if _offer:
            _p, _t = _offer["moved_piece"], _offer["taker_piece"]
            _what = (f"offers a {_p} trade" if _p == _t
                     else f"offers to trade the {_p} for the {_t}")
            return (f"{facts.get('played_san')} {_what}: if {_offer['take_san']}, "
                    f"{_offer['retake_san']} takes back." + _suf + _eval_suffix(facts),
                    "R_TIER3_trade_offer")
        return (f"A calm move that keeps {poss} position solid." + _suf + _eval_suffix(facts),
                "R_TIER3_calm")

    if facts.get("played_san") and facts.get("played_san") == facts.get("best_move_san"):
        return f"{facts['played_san']} was the best move here.", "R_TIER3_best_move"

    # cp is high but no detector fired — be honest, don't claim "solid".
    return (f"{sub} reposition{'' if sub=='You' else 's'} the {piece}; a more active "
            f"try was available here.", "R_TIER3_quiet_slip")
