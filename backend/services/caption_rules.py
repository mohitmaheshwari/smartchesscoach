"""Caption rule registry — pure dispatch, no user-facing strings.

The architecture laws (R1-R5) and authoring guide live in
`backend/data/captions/README.md` alongside the content they govern.
Read that first if you're new to this module.

This module:
  - defines the Rule dataclass + CaptionOutput
  - holds the trigger functions (deciding IF a rule fires)
  - holds the render functions (deciding WHICH JSON variant to use
    and calling `caption_templates.render_template`)
  - exposes the priority-sorted `RULES` list consumed by
    `caption_renderer.render_caption`

No prose, no f-strings, no severity words live here — those are in
`backend/data/captions/*.json`. See [[README.md]] for the schema and
how to author new content.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Tuple

from services.caption_config import (
    MAX_CAPTION_WORDS,
    MIN_ALIGNED_REAR_VALUE_CP,
    MIN_MATERIAL_CAPTION_GAIN_CP,
    MIN_THREAT_SEE_CP,
)
from services.caption_templates import render_template, render_rule, should_fire


# ────────────────────────────────────────────────────────────────────
# Rule + CaptionOutput types
# ────────────────────────────────────────────────────────────────────

# Type for arrows: (from_square, to_square, color)
Arrow = Tuple[str, str, str]


@dataclass
class CaptionOutput:
    """What every rule's render function returns. Renderer aggregates."""
    caption: str
    highlight_squares: List[str] = field(default_factory=list)
    arrows: List[Arrow] = field(default_factory=list)
    rule_name: str = ""


@dataclass
class Rule:
    """One rule. Pure data — trigger and render are pure functions of
    the facts dict. No external state, no chess library imports."""
    name: str                                  # unique stable identifier
    category: str                              # matches primary_reason.category
    priority: int                              # lower fires first within category
    trigger: Callable[[Dict[str, Any]], bool]  # facts → should this rule fire?
    render: Callable[[Dict[str, Any]], CaptionOutput]


# ────────────────────────────────────────────────────────────────────
# Small helpers (NO chess logic, only fact-dict reads)
# ────────────────────────────────────────────────────────────────────

def _played(f: Dict[str, Any]) -> str:
    return f.get("played_san", "")


def _best(f: Dict[str, Any]) -> str:
    return f.get("best_move_san", "") or ""


def _empty_caption(rule_name: str) -> CaptionOutput:
    """Used by R-FALLBACK: returns silence."""
    return CaptionOutput(caption="", rule_name=rule_name)


# ────────────────────────────────────────────────────────────────────
# Rules — flat list, priority-sorted by category
# ────────────────────────────────────────────────────────────────────

# R01 — Mate. Highest priority. Two sub-templates: delivered vs allowed.
def _r01_trigger(f):
    return bool(f.get("mate_threat_evidence"))


def _allows_mate_phrase(ply):
    """How to tell a player a mate is coming, counted when we know the count.

    The nine `mate_lesson` variants in R01_mate.json are good lessons that
    contained no facts at all, and they are selected AHEAD of the variants
    that say "allows mate next move". So a player who hung mate in one read
    "Those pieces did not arrive by accident" and was never told. Measured
    over 400 games: 41 of 56 such cards (73.2%) never said the word.

    No ply is a reason to be vaguer, never a reason to be silent.
    """
    try:
        n = int(ply)
    except (TypeError, ValueError):
        return "allows a forced mate"
    if n == 1:
        return "allows mate next move"
    if n > 1:
        return f"allows mate in {n}"
    return "allows a forced mate"


def _r01_render(f):
    # Extract chess facts. Variant selection logic lives in R01_mate.json
    # under `select_variant` — Python doesn't decide which branch fires.
    ev = f["mate_threat_evidence"]
    side_delivering = ev.get("side_delivering_mate")
    moving_color = f.get("moving_piece_color")
    cpl = f.get("cp_loss") or 0
    facts = {
        "played_san": _played(f),
        "best_move_san": _best(f),
        "ply": ev.get("ply_to_mate"),
        "mate_transition": ev.get("transition"),
        "delivered_on_this_move": ev.get("delivered_on_this_move", False),
        "mover_delivers": bool(side_delivering and side_delivering == moving_color),
        "mover_is_user": f.get("mover_is_user"),
        "mate_already_on_board": ev.get("transition") == "already_lost",
        "pawn_swing": max(1, min(9, round(cpl / 100))) if cpl > 0 else 0,
        # So the lesson variants can lead with the fact instead of replacing
        # it. See _allows_mate_phrase.
        "allows_mate_phrase": _allows_mate_phrase(ev.get("ply_to_mate")),
    }
    # Punishment move for the lost-position "allows" variant: the opponent's
    # refuting reply (pv_after_played[0]). Lets the floor NAME the threat
    # ("Qd2 lets Qxf2+ in") instead of the generic "position turns against
    # you". Verified by narrator_claim_verifier._check_allows. 2026-06-25.
    # Which lesson this mate should teach. Decided by services/mate_lesson,
    # the same module /admin/detector-review asks, so a position cannot be
    # explained one way to a reviewer and another way to the player. The
    # wording lives in R01_mate.json; selection lives in its select_variant.
    if ev.get("transition") == "allowed" and f.get("mover_is_user"):
        try:
            from services.mate_lesson import lesson_from_caption_facts
            _lesson = lesson_from_caption_facts({
                "fen_before": f.get("fen_before"),
                "played_san": facts["played_san"],
                "pv_after_played": f.get("pv_after_played"),
                "mate_info": f.get("mate_info"),
            })
            if _lesson:
                facts["mate_lesson"] = _lesson
        except Exception:  # noqa: BLE001
            pass

    _pvp = f.get("pv_after_played") or []
    if (
        ev.get("transition") == "allowed"
        and f.get("mover_is_user")
        and _pvp
        and isinstance(_pvp[0], str)
        and _pvp[0]
    ):
        facts["threat_move"] = _pvp[0]
    cap = render_rule("R01_mate", facts) or ""
    return CaptionOutput(
        caption=cap,
        highlight_squares=[f.get("target_square", "")] if f.get("target_square") else [],
        arrows=[],
        rule_name="R01_mate",
    )


# R02 — Multi-target attack (rendered as "fork" or "double attack")
#
# Reads named_fork_evidence, NOT the raw geometry. The raw list deliberately
# includes shapes we decline to call a fork -- e.g. a queen that checks the king
# while attacking a pawn. Rendering the raw list would caption that as a fork
# while extract_primary_reason routes it to check_extra, so the same move would
# be described two different ways depending on which surface asked.
def _named_forks(f):
    """The promoted shapes. Falls back to filtering raw evidence for callers
    holding a facts dict built before the view existed."""
    shapes = f.get("named_fork_evidence")
    if shapes is None:
        from services.caption_facts import named_fork_shapes
        shapes = named_fork_shapes(f.get("multi_target_attack_evidence"))
    return shapes or []


def _r02_trigger(f):
    return bool(_named_forks(f))


def _r02_render(f):
    shape = _named_forks(f)[0]
    targets = shape["attacked_targets"]
    t0 = targets[0]
    t1 = targets[1] if len(targets) > 1 else None
    facts = {
        "played_san": _played(f),
        "t0_piece_type": t0["piece_type"],
        "t0_square": t0["square"],
        "t1_piece_type": t1["piece_type"] if t1 else None,
        "t1_square": t1["square"] if t1 else None,
        "both_pawns": bool(t1 and t0["piece_type"] == "pawn" and t1["piece_type"] == "pawn"),
    }
    if t1:
        highlights = [shape["attacker_square"], t0["square"], t1["square"]]
        arrows = [
            (shape["attacker_square"], t0["square"], "red"),
            (shape["attacker_square"], t1["square"], "red"),
        ]
    else:
        highlights = [shape["attacker_square"], t0["square"]]
        arrows = [(shape["attacker_square"], t0["square"], "red")]
    cap = render_rule("R02_multi_target_attack", facts) or ""
    return CaptionOutput(cap, highlights, arrows, "R02_multi_target_attack")


# R03 — Aligned pieces (rendered as pin / skewer / x-ray based on data)
def _r03_shape_is_worth_captioning(s):
    """Pawn-front shapes are trivial unless rear is king — pin the pawn
    on d2 against the queen on d1 isn't actionable for a 1200 (R03 was
    firing 23k times in corpus audit, ~30%+ of which were these). Pawn
    pinned against king IS absolute and stays in.

    2026-05-17: rear-is-king exemption added to the value-floor check
    too. PIECE_VALUE_CP[KING]=0 (SEE-capped), so rear-is-king shapes
    fail `rear_value < MIN_ALIGNED_REAR_VALUE_CP` unconditionally. The
    "Pins X to the king" branch in _r03_render was unreachable —
    surfaced during Fix #1 (king-front skewer) verification when a
    Ruy Lopez Bb5 regression test produced R11_development instead
    of the expected pin caption.
    """
    if not s.get("rear_is_king", False):
        if s.get("rear_piece_value_cp", 0) < MIN_ALIGNED_REAR_VALUE_CP:
            return False
    if s.get("front_piece_type") == "pawn" and not s.get("rear_is_king", False):
        return False
    return True


_SWAP_VALUE = {"pawn": 1, "knight": 3, "bishop": 3, "rook": 5, "queen": 9, "king": 100}
_PLURAL = {"pawn": "pawns", "knight": "knights", "bishop": "bishops", "rook": "rooks", "queen": "queens"}


def _gain(board, move) -> int:
    """What `move` takes, plus what a pawn becomes when it reaches the end."""
    import chess as _chess
    got = board.piece_at(move.to_square)
    v = _SWAP_VALUE[_chess.piece_name(got.piece_type)] if got else 0
    if move.promotion:
        v += _SWAP_VALUE[_chess.piece_name(move.promotion)] - _SWAP_VALUE["pawn"]
    return v


def _take_while_it_pays(board, sq, plies) -> int:
    """The side to move takes back on `sq` with its cheapest piece (a pawn
    that reaches the end becomes a queen), or stops when that loses."""
    import chess as _chess
    takes = [m for m in board.legal_moves if m.to_square == sq]
    if not takes or plies > 32:
        return 0
    m = min(takes, key=lambda m: (_SWAP_VALUE[_chess.piece_name(board.piece_at(m.from_square).piece_type)],
                                  -(m.promotion or 0), m.uci()))
    v = _gain(board, m)
    board.push(m)
    try:
        return max(0, v - _take_while_it_pays(board, sq, plies + 1))
    finally:
        board.pop()


def swap_for_taker(board, move) -> int:
    """What `move`, a capture, nets its side once both sides have taken
    back on that square for as long as it suits them.

    Played with real legal moves, so a piece that is pinned may take only
    along its pin and the king may take only where nothing guards. The two
    swap counts already in the code (caption_facts.static_exchange_eval,
    pattern_confidence.see) leave the king out and do not ask whether a
    capture is legal, and both of those decide this rule: the pinned piece
    taking its pinner is the whole question, and often the king is the
    piece that takes. A pawn that takes back on the last rank counts as the
    queen it becomes (G-S07-23 26.Rd8: ...Qxd8 cxd8=Q Rxd8 loses Black
    material).
    """
    b = board.copy(stack=False)
    v = _gain(b, move)
    b.push(move)
    return v - _take_while_it_pays(b, move.to_square, 1)


def trade_offer(fen_before, played_san):
    """The even trade a quiet move offers: the other side can take the moved
    piece with a piece worth the same, the mover takes back, and nobody wins
    anything. As {moved_piece, taker_piece, take_san, retake_san}, or None
    for a capture, a king or pawn move, a board that cannot be read, a piece
    that can be taken for a gain, or no even take.

    The 28 cards that read "A calm move that keeps your position solid."
    once their pin line was dropped (R158, e.g. G-S10-28 7...Bh6) were all
    this: Bh6 hitting a bishop is an offer to trade, not calm.
    """
    import chess as _chess
    try:
        b = _chess.Board(fen_before)
        m = b.parse_san(str(played_san))
    except (ValueError, TypeError, AttributeError):
        return None
    mover = b.piece_at(m.from_square)
    if (not mover or mover.piece_type in (_chess.KING, _chess.PAWN)
            or b.is_capture(m) or m.promotion):
        return None
    worth = lambda pt: _SWAP_VALUE[_chess.piece_name(pt)]
    b.push(m)
    sq = m.to_square
    swaps = [(swap_for_taker(b, t), t) for t in b.legal_moves if t.to_square == sq]
    if not swaps or any(s > 0 for s, _ in swaps):
        return None
    even = [t for s, t in swaps
            if s == 0 and worth(b.piece_at(t.from_square).piece_type) == worth(mover.piece_type)]
    if not even:
        return None
    take = min(even, key=lambda t: t.uci())
    taker = b.piece_at(take.from_square).piece_type
    take_san = b.san(take)
    b.push(take)
    backs = [x for x in b.legal_moves if x.to_square == sq]
    if not backs:
        return None
    back = min(backs, key=lambda x: (worth(b.piece_at(x.from_square).piece_type), x.uci()))
    return {"moved_piece": _chess.piece_name(mover.piece_type),
            "taker_piece": _chess.piece_name(taker),
            "take_san": take_san, "retake_san": b.san(back)}


def _r03_take_back(f, shape):
    """The capture of the pinning piece that does best for the side that
    takes, as (move, swap). None when nothing can take it, or when the
    board cannot be read (then the line is judged as it always was).

    G-S01-26 move 10: Qxd8 "pins the rook on e8 to the king", but that
    rook takes the queen and nothing takes back -- a queen trade told as
    a pin. A pin, skewer or line-up means something only while taking the
    piece that makes it costs the taker material.
    """
    import chess as _chess
    try:
        board = _chess.Board(f["fen_after"])
        sq = _chess.parse_square(shape["attacker_square"])
    except Exception:
        return None
    pinner = board.piece_at(sq)
    if pinner is None or pinner.color == board.turn:
        return None
    best = None
    for m in board.legal_moves:
        if m.to_square != sq:
            continue
        v = swap_for_taker(board, m)
        if best is None or v > best[1]:
            best = (m, v)
    return best


def _r03_holds(f, shape) -> bool:
    took = _r03_take_back(f, shape)
    return took is None or took[1] < 0


def _r03_trade(f, shapes):
    """When the move that made the line was itself a capture by the piece
    that now makes it, and that piece is taken back evenly or better, the
    move is a trade: the facts for saying so, else None."""
    import chess as _chess
    try:
        before = _chess.Board(f["fen_before"])
        move = before.parse_san(_played(f))
    except Exception:
        return None
    taken = before.piece_at(move.to_square)
    if taken is None or before.is_en_passant(move):
        return None
    mover = before.piece_at(move.from_square)
    for shape in shapes:
        if shape.get("attacker_square") != _chess.square_name(move.to_square):
            continue
        took = _r03_take_back(f, shape)
        if took is None or took[1] < 0:
            continue
        after = _chess.Board(f["fen_after"])
        moved_name = _chess.piece_name(after.piece_at(move.to_square).piece_type)
        taken_name = _chess.piece_name(taken.piece_type)
        net = _SWAP_VALUE[taken_name] - took[1]
        # Does the mover take back again? Only then is the line longer than
        # one capture each, and "trades" or "wins X for Y" would misread it:
        # Bxd6 Bxd6 Qxd6 wins a pawn, it does not give a bishop for one.
        retake = None
        if took[1] < _gain(after, took[0]):
            b2 = after.copy(stack=False)
            b2.push(took[0])
            takes = [m for m in b2.legal_moves if m.to_square == move.to_square]
            m2 = min(takes, key=lambda m: (_SWAP_VALUE[_chess.piece_name(b2.piece_at(m.from_square).piece_type)],
                                           -(m.promotion or 0), m.uci()))
            retake = b2.san(m2)
        if net < 0:
            kind = "down"
        elif retake is None:
            kind = ("same" if net == 0 and moved_name == taken_name and mover.piece_type == taken.piece_type
                    else "even" if net == 0 else "up")
        elif net > 0:
            # "wins a rook" only when the swaps after it are even. Qxa1 Rxa1
            # Bxa1 gives the queen for two rooks: it takes a rook, no more.
            kind = "up_again" if net == _SWAP_VALUE[taken_name] else "takes_again"
        else:
            return None
        return shape, {
            "trade": kind,
            "moved_piece": moved_name,
            "taken_piece": taken_name,
            "moved_plural": _PLURAL.get(moved_name, moved_name),
            "take_back_san": after.san(took[0]),
            "retake_san": retake or "",
        }
    return None


def _r03_shapes(f):
    return [s for s in (f.get("aligned_pieces_evidence") or []) if _r03_shape_is_worth_captioning(s)]


def _r03_trigger(f):
    shapes = _r03_shapes(f)
    if not shapes:
        return False
    if not f.get("fen_after"):
        return True
    return any(_r03_holds(f, s) for s in shapes) or _r03_trade(f, shapes) is not None


def _r03_render(f):
    shapes = _r03_shapes(f)
    trade = None
    if f.get("fen_after"):
        held = [s for s in shapes if _r03_holds(f, s)]
        if not held:
            trade = _r03_trade(f, shapes)
            if trade is None:
                return _empty_caption("R03_aligned_pieces")
            held = [trade[0]]
        shapes = held
    shape = max(shapes, key=lambda s: s["rear_piece_value_cp"])
    facts = {
        "played_san": _played(f),
        "front_piece_type": shape["front_piece_type"],
        "rear_piece_type": shape["rear_piece_type"],
        "front_square": shape["front_piece_square"],
        "rear_square": shape["rear_piece_square"],
        "rear_is_king": shape.get("rear_is_king", False),
        "front_is_king": shape.get("front_is_king", False),
        "front_lower": shape["front_value_vs_rear"] == "lower",
        # Mohit 2026-05-28 (game 2d7ade57 m13 Bg4): skewer between two
        # non-king pieces (Bg4 attacking white Qf3 with white Rd1 behind
        # on the same diagonal). Queen MUST move (more valuable than the
        # attacking bishop), and once it does, Bxd1 wins the rook. Before
        # this fact, the renderer fell through to xray_default ("lines up
        # the queen in front of the rook") which understates the threat.
        "front_higher": shape["front_value_vs_rear"] == "higher",
        # Mohit 2026-05-28 (game 65650b2b m21 Rb8): a rook pinning a bishop
        # against a rook along rank 8 is geometrically a "pin" but
        # pedagogically useless — bishops don't move on ranks, so the
        # bishop loses zero mobility from this pin. When the front piece
        # can't move along the pin axis AND the rear isn't the king, fall
        # through to the milder xray_default phrasing instead of claiming
        # a meaningful pin.
        "front_can_move_along_line": bool(shape.get("front_can_move_along_line", False)),
        "trade": "",
    }
    if trade is not None:
        facts.update(trade[1])
        cap = render_rule("R03_aligned_pieces", facts) or ""
        return CaptionOutput(
            cap,
            highlight_squares=[shape["attacker_square"]],
            arrows=[],
            rule_name="R03_aligned_pieces",
        )
    cap = render_rule("R03_aligned_pieces", facts) or ""
    return CaptionOutput(
        cap,
        highlight_squares=[shape["attacker_square"], shape["front_piece_square"], shape["rear_piece_square"]],
        arrows=[(shape["attacker_square"], shape["rear_piece_square"], "red")],
        rule_name="R03_aligned_pieces",
    )


# R04 — Discovered attack
def _r04_trigger(f):
    return bool(f.get("discovered_attack_evidence"))


def _r04_render(f):
    ev = f["discovered_attack_evidence"][0]
    attacker_sq = ev["discovered_attacker_square"]
    target_sq = ev["target_square"]
    cap = render_rule("R04_discovered_attack", {
        "played_san": _played(f),
        "discovered_attacker_piece_type": ev["discovered_attacker_piece_type"],
        "target_piece_type": ev["target_piece_type"],
        "target_square": target_sq,
    }) or ""
    return CaptionOutput(
        cap,
        highlight_squares=[attacker_sq, target_sq],
        arrows=[(attacker_sq, target_sq, "red")],
        rule_name="R04_discovered_attack",
    )


# R05 — Check + extra threat. Trigger thresholds (cp_loss < 30) are
# authored in backend/data/captions/R05_check_extra.json → trigger.when.
def _r05_trigger(f):
    return should_fire("R05_check_extra", {
        "is_check": bool(f.get("is_check")),
        "threats_created_present": bool(f.get("threats_created")),
        "cp_loss": f.get("cp_loss") or 0,
        "mover_cp_loss": (f.get("mover_cp_loss")
                          if f.get("mover_cp_loss") is not None
                          else (f.get("cp_loss") or 0)),
    })


def _r05_render(f):
    threat = max(f["threats_created"], key=lambda t: t.get("target_value_cp", 0))
    cap = render_rule("R05_check_extra", {
        "played_san": _played(f),
        "target_piece_type": threat["target_piece_type"],
        "target_square": threat["target_square"],
    }) or ""
    return CaptionOutput(
        cap,
        highlight_squares=[threat["target_square"], threat["attacker_square"]],
        arrows=[(threat["attacker_square"], threat["target_square"], "red")],
        rule_name="R05_check_extra",
    )


# R06 — Plain check. Trigger thresholds in R06_check_plain.json.
def _r06_trigger(f):
    return should_fire("R06_check_plain", {
        "is_check": bool(f.get("is_check")),
        "cp_loss": f.get("cp_loss") or 0,
        "mover_cp_loss": (f.get("mover_cp_loss")
                          if f.get("mover_cp_loss") is not None
                          else (f.get("cp_loss") or 0)),
    })


def _r06_render(f):
    cap = render_rule("R06_check_plain", {"played_san": _played(f)}) or ""
    try:
        import chess as _chess
        from services.caption_facts import ways_out_of_check
        ways = ways_out_of_check(_chess.Board(f["fen_after"]))
    except (ImportError, KeyError, TypeError, ValueError):
        ways = []
    if ways:
        # Only what is there: a check from next to the king cannot be blocked.
        yours = f.get("mover_is_user") is False
        who = "You" if yours else "They"
        ways = [w.replace("the king", "your king" if yours else "their king") for w in ways]
        said = ", ".join(ways[:-1]) + " or " + ways[-1] if ways[1:] else ways[0]
        cap = f"{cap} {who} have to {said}."
    return CaptionOutput(
        cap,
        highlight_squares=[f.get("target_square", "")] if f.get("target_square") else [],
        arrows=[],
        rule_name="R06_check_plain",
    )


# R07 — Forced recapture
def _r07_trigger(f):
    return bool(f.get("is_forced_recapture"))


def _r07_render(f):
    cap = render_rule("R07_forced_recapture", {
        "played_san": _played(f),
        "captured_piece_type": f.get("captured_piece_type", "piece"),
        "mover_is_user": f.get("mover_is_user"),
    }) or ""
    return CaptionOutput(
        cap,
        highlight_squares=[f.get("target_square", "")] if f.get("target_square") else [],
        arrows=[],
        rule_name="R07_forced_recapture",
    )


# R08 — Material. Trigger thresholds (cp_loss < 80, material_delta >= 100)
# in R08_material.json. Python pre-computes the boolean for the JSON.
def _r08_trigger(f):
    delta = f.get("material_delta_played_cp") or 0
    return should_fire("R08_material", {
        "material_gain_meets_threshold": delta >= MIN_MATERIAL_CAPTION_GAIN_CP,
        "cp_loss": f.get("cp_loss") or 0,
        "mover_cp_loss": (f.get("mover_cp_loss")
                          if f.get("mover_cp_loss") is not None
                          else (f.get("cp_loss") or 0)),
    })


def _r08_render(f):
    cap = render_rule("R08_material", {
        "played_san": _played(f),
        "captured_piece_type": f.get("captured_piece_type", "piece"),
        "mover_is_user": f.get("mover_is_user"),
        "uncontested": bool(f.get("free_capture_uncontested")),
        "is_capture": bool(f.get("is_capture")),
    }) or ""
    return CaptionOutput(
        cap,
        highlight_squares=[f.get("target_square", "")] if f.get("target_square") else [],
        arrows=[],
        rule_name="R08_material",
    )


# R09 — King safety (castling)
def _r09_trigger(f):
    # Severity gate (2026-06-11, gold-vs-pipeline loop): "King is safe; rook
    # joins the game" is a POSITIVE line. On an engine-flagged castle
    # (cp_loss >= 30) it praises a mistake/blunder (judge: 5/5 such fires were
    # MISS vs gold). Probe: 24 GOOD / 5 BAD; gating to cp_loss < 30 keeps the
    # 24 correct fires and drops the 5 wrong ones.
    return bool(f.get("is_castling")) and (f.get("cp_loss") or 0) < 30


def _r09_render(f):
    cap = render_rule("R09_king_safety", {
        "played_san": _played(f),
        "mover_is_user": f.get("mover_is_user"),
    }) or ""
    return CaptionOutput(
        cap,
        highlight_squares=[f.get("target_square", "")] if f.get("target_square") else [],
        arrows=[],
        rule_name="R09_king_safety",
    )


# R10 — Threat creation. Threshold (max_threat_see_cp >= 200) authored
# in R10_threat.json. Python computes the max from the threats list.
def _r10_trigger(f):
    threats = f.get("threats_created") or []
    max_see = max((t.get("see_cp", 0) for t in threats), default=0)
    # Severity gate (2026-06-11, gold-vs-pipeline loop): R10 emits a POSITIVE
    # "{move} threatens {piece}" line. On engine-flagged moves (cp_loss >= 30)
    # that threat is usually empty/refuted/loses-tempo, so the positive framing
    # is wrong (judge: 22/22 such fires were MISS vs gold). Fire-rate probe:
    # R10 fires 71 GOOD / 29 BAD; gating to cp_loss < 30 keeps the 71 correct
    # good-move fires and drops the 29 wrong ones. cp_loss<30 = codebase's
    # established near-best/"good move" boundary (yellow-bucket).
    return should_fire("R10_threat", {
        "max_threat_see_cp": max_see,
        "cp_loss": f.get("cp_loss") or 0,
        "mover_cp_loss": (f.get("mover_cp_loss")
                          if f.get("mover_cp_loss") is not None
                          else (f.get("cp_loss") or 0)),
    })


def _r10_render(f):
    threat = max(f["threats_created"], key=lambda t: t.get("see_cp", 0))
    cap = render_rule("R10_threat", {
        "played_san": _played(f),
        "target_piece_type": threat.get("target_piece_type"),
        "target_square": threat.get("target_square"),
    }) or ""
    return CaptionOutput(
        cap,
        highlight_squares=[threat["target_square"], threat["attacker_square"]],
        arrows=[(threat["attacker_square"], threat["target_square"], "red")],
        rule_name="R10_threat",
    )


# R11 — Development. Trigger in R11_development.json (renders silence).
def _r11_trigger(f):
    return should_fire("R11_development", {
        "phase": f.get("phase"),
        "moving_piece_type": f.get("moving_piece_type"),
        "cp_loss": f.get("cp_loss") or 0,
        "mover_cp_loss": (f.get("mover_cp_loss")
                          if f.get("mover_cp_loss") is not None
                          else (f.get("cp_loss") or 0)),
    })


def _r11_render(f):
    """SILENT (Mohit 2026-05-20).

    R11 historically emitted 'Develops the X to Y' / 'Opponent develops
    the X to Y' on every routine minor-piece move in the opening. Mohit
    flagged this as vapid coaching — the user already SEES the move on
    the board; restating it teaches nothing. Per [[no-hollow-coverage]]:
    honest silence > narration of the obvious.

    R11's trigger gates already exclude tactical content (cp_loss < 30,
    no captures, no checks, no threats — those fire higher-priority
    rules first). So when R11 would have fired, there is by definition
    NOTHING new to teach. Return empty caption; the renderer falls
    through to no_trigger_fired and the promotion ladder
    (game_decryption_v5_service.py) can still surface opening / trap /
    principle / shape teaching when those detectors hit.
    """
    sq = f.get("target_square", "")
    return CaptionOutput(
        "",
        highlight_squares=[sq] if sq else [],
        arrows=[],
        rule_name="R11_development_silent",
    )


# R12 — Blunder fallback. cp_loss threshold (>= 100) in R12_blunder.json.
def _r12_trigger(f):
    return should_fire(
        "R12_blunder",
        # The trigger asks how bad THIS move was, so it reads the
        # mover's own loss. cp_loss is the USER's and is 0 on
        # every opponent card -- which is why R12, 83.7% of user
        # captions, had never written one.
        {"mover_cp_loss": (f.get("mover_cp_loss")
                          if f.get("mover_cp_loss") is not None
                          else (f.get("cp_loss") or 0))})


def _r12_pick_hanging(undef_list):
    """Pick the highest-value hanging piece from a list of undefended
    pieces. Returns {piece_type, square} or None. Chess data extraction
    only — no prose."""
    hanging = [p for p in (undef_list or []) if p.get("now_attacked") and p.get("is_now_hanging")]
    if not hanging:
        return None
    worst = max(hanging, key=lambda p: p.get("piece_value_cp", 0) or 0)
    sq = worst.get("square") or ""
    if not sq:
        return None
    return {"piece_type": worst.get("piece_type", "piece"), "square": sq}


def _r12_render(f):
    """All R12 logic — severity tier, why-clause priority, suppression,
    variant selection — lives in R12_blunder.json. Python only extracts
    chess data + computes booleans for the JSON predicates."""
    played = _played(f)
    best = _best(f)
    opp_reply = f.get("opp_reply_san")
    user_best_reply = f.get("user_best_reply_san") or f.get("best_move_after_opp_blunder_san")

    # Chess data extraction for the why-clauses. Pick the worst hanging
    # piece on each side (data extraction, no prose).
    user_hanging = _r12_pick_hanging(f.get("pieces_now_undefended"))
    opp_hanging = _r12_pick_hanging(
        f.get("opp_pieces_now_undefended") or f.get("pieces_now_undefended_by_opp")
    )

    # Missed-tactic detection — walk pv_after_best with python-chess
    # to identify the tactical climax (mate / piece win / material).
    # Highest-priority why-clause when present. Detector module lives
    # in services/best_move_tactic_detector.py.
    missed_tactic_kind = None
    missed_tactic_target_piece = None
    missed_tactic_target_square = None
    missed_tactic_target_square_immediate = False
    missed_tactic_ply = None
    if best and best != played and f.get("mover_is_user") is not False:
        try:
            from services.best_move_tactic_detector import detect_missed_tactic
            # mover_is_user is True for R12 user blunders, so the player
            # who just moved is the user — moving_piece_color is the
            # user's color.
            user_color_inferred = "white" if f.get("moving_piece_color") == "white" else "black"
            tactic = detect_missed_tactic(
                fen_before=f.get("fen_before"),
                best_move_san=best,
                pv_after_best=f.get("pv_after_best") or [],
                user_color=user_color_inferred,
                eval_before_cp=f.get("eval_before_cp"),
            )
            if tactic:
                missed_tactic_kind = tactic.get("kind")
                missed_tactic_target_piece = tactic.get("piece_type")
                missed_tactic_target_square = tactic.get("square")
                # Mohit 2026-05-28: only render "wins the X on {square}"
                # when the captured piece was ALREADY sitting on that
                # square at fen_before. Otherwise the PV chased the
                # piece there and the square misleads the reader.
                # Game 65650b2b m23: queen on e2, caption said "e5".
                missed_tactic_target_square_immediate = bool(
                    tactic.get("square_immediate", False)
                )
                missed_tactic_ply = tactic.get("ply")
        except Exception:  # pragma: no cover — defensive
            pass

    # Mohit 2026-05-30 (Parth fb_b318a8af5519): smaller-win detection.
    # Played AND best are both real captures of pieces ≥ knight, AND
    # opp_reply recaptures on the played-move's destination, AND the
    # best move's captured piece has NO defender — i.e. the played move
    # still wins a piece but trades a pawn back, while the best move
    # would have won the same value cleanly. Current caption renders
    # "Black wins your pawn" which sounds like net loss; the truth is
    # "you took the smaller win." This detector stamps the facts a new
    # R12 variant uses to explain that comparison clearly.
    played_smaller_win = False
    played_smaller_win_captured_piece = None
    smaller_win_best_target_piece = None
    smaller_win_best_target_square = None
    try:
        if (
            played
            and best
            and best != played
            and f.get("opp_reply_san")
            and f.get("fen_before")
        ):
            import chess as _chess
            _PIECE_NAME = {
                _chess.KNIGHT: "knight", _chess.BISHOP: "bishop",
                _chess.ROOK: "rook", _chess.QUEEN: "queen",
            }
            _board = _chess.Board(f["fen_before"])
            _played_mv = _board.parse_san(played)
            _best_mv = _board.parse_san(best)
            # Both must be captures of >= knight value.
            if (
                _board.is_capture(_played_mv)
                and _board.is_capture(_best_mv)
            ):
                _p_captured = _board.piece_at(_played_mv.to_square)
                _b_captured = _board.piece_at(_best_mv.to_square)
                if (
                    _p_captured is not None and _p_captured.piece_type in _PIECE_NAME
                    and _b_captured is not None and _b_captured.piece_type in _PIECE_NAME
                ):
                    # Best move's captured piece must be UNDEFENDED so
                    # the best line really is "free." If defenders
                    # exist, gxh3 wouldn't be a "free win" and the
                    # smaller_win framing doesn't hold.
                    _opp_color = _b_captured.color
                    _best_target_defenders = _board.attackers(_opp_color, _best_mv.to_square)
                    if len(_best_target_defenders) == 0:
                        # Apply played; check opp reply lands on the same square.
                        _board2 = _board.copy()
                        _board2.push(_played_mv)
                        try:
                            _opp_mv = _board2.parse_san(f["opp_reply_san"])
                            if _opp_mv.to_square == _played_mv.to_square:
                                played_smaller_win = True
                                played_smaller_win_captured_piece = _PIECE_NAME[_p_captured.piece_type]
                                smaller_win_best_target_piece = _PIECE_NAME[_b_captured.piece_type]
                                smaller_win_best_target_square = _chess.square_name(_best_mv.to_square)
                        except Exception:
                            pass
    except Exception:
        pass

    # v68 (2026-05-22): start from the full caption_facts dict and
    # add R12-computed extras on top. Previously this was an EXPLICIT
    # subset which made every new detector require a parallel edit
    # here to pass facts through to R12_blunder.json. The detector
    # work from v56-v66 (clearance_then_check, queen_fork,
    # attack_with_tempo, endgame_loose_pawn, un_developing,
    # defensive_pawn, knight_outpost, stop_opp_pawn, active_defense,
    # same_piece_better_square, discovered_vacating_check,
    # knight_on_rim, pawn_kicks_piece, why_clause_em_dash) ALL fired
    # but their facts were being dropped at R12 render time. Caught
    # by Mohit 2026-05-22 on game fc97ee1d m7 Bb5 — clearance_then_check
    # detector fired with follow_up_san=Qh5+ but the R12 caption fell
    # through to engine-speak why_user_missed_material because the
    # facts dict R12 built did not include the new keys.
    facts = dict(f)
    facts.update({
        "played_san": played,
        "best_move_san": best,
        "cp_loss": f.get("cp_loss") or 0,
        "mover_cp_loss": (f.get("mover_cp_loss")
                          if f.get("mover_cp_loss") is not None
                          else (f.get("cp_loss") or 0)),
        "mover_is_user": f.get("mover_is_user"),
        "best_move_san_differs": bool(best and best != played),

        # Missed-tactic from pv_after_best (highest priority why-clause)
        "missed_tactic_kind": missed_tactic_kind,
        "missed_tactic_target_piece": missed_tactic_target_piece,
        "missed_tactic_target_square": missed_tactic_target_square,
        "missed_tactic_target_square_immediate": missed_tactic_target_square_immediate,
        "missed_tactic_ply": missed_tactic_ply,
        # Smaller-win facts (Parth fb_b318a8af5519).
        "played_smaller_win": played_smaller_win,
        "played_smaller_win_captured_piece": played_smaller_win_captured_piece,
        "smaller_win_best_target_piece": smaller_win_best_target_piece,
        "smaller_win_best_target_square": smaller_win_best_target_square,
        # v71 (2026-05-23): Mohit caught that the old template
        # "mate in {missed_tactic_ply} moves." rendered "mate in 3
        # moves" when chess natural-language said mate-in-2 (3 plies =
        # white1 + black1 + white2#). Plus grammar: "mate in 1 moves".
        # Compute moves_to_mate = ceil(ply / 2), pluralize separately.
        "missed_tactic_moves_to_mate": (
            (missed_tactic_ply + 1) // 2
            if isinstance(missed_tactic_ply, int) and missed_tactic_ply > 0
            else None
        ),
        "missed_tactic_mate_word": (
            "move"
            if isinstance(missed_tactic_ply, int) and ((missed_tactic_ply + 1) // 2) == 1
            else "moves"
        ),

        # Shape-pattern from pre-move board (e.g. king_pawn_lifted on f7)
        "shape_pattern_id": f.get("shape_pattern_id"),
        "shape_pattern_target_square": f.get("shape_pattern_target_square"),

        # Clearance-for-attack from hypothetical best_move (Légal /
        # Fried Liver family — set when best_move would have opened
        # a line for the queen/rook/bishop to attack king zone).
        "missed_clearance_attack_square": f.get("missed_clearance_attack_square"),
        "missed_clearance_attacker_piece": f.get("missed_clearance_attacker_piece"),

        # Eval-trajectory facts (Mohit 2026-05-21) — engine-derived
        # leverage. When the eval has been losing for 3+ user moves
        # before this one, frame the move as damage control, not the
        # source of the loss.
        "position_was_already_losing": f.get("position_was_already_losing"),
        "losing_since_move": f.get("losing_since_move"),

        # Board-state clause (Mohit 2026-05-21) — universal
        # coach-voice fallback. Pre-rendered string composed by
        # board_state_describer.py + V5 service from up to 3
        # bs_* template renderings. Fires as why-clause when
        # nothing more specific did.
        "board_state_clause": f.get("board_state_clause"),

        # Blocked-own-pawn principle (Mohit 2026-05-21) — named
        # opening teaching for moves where user played a non-pawn
        # piece to a square the engine's best (a pawn) wanted to
        # occupy. Common in d4+e5 structures where Nc3 blocks the
        # c-pawn's central support.
        "blocked_pawn_file": f.get("blocked_pawn_file"),
        "blocked_pawn_square": f.get("blocked_pawn_square"),
        "blocked_pawn_would_support": f.get("blocked_pawn_would_support"),
        # Parth fb_6e38c6a6f53e: the d4-break-prep case (user pawn one
        # push away from the supported central square).
        "blocked_pawn_would_prepare": f.get("blocked_pawn_would_prepare"),

        # Curriculum deviation (Mohit 2026-05-21) — user deviated
        # from a curated opening tree's expected move. The clause
        # is the tree node's hand-authored wrong_feedback.
        "curriculum_deviation_clause": f.get("curriculum_deviation_clause"),
        "curriculum_expected_move": f.get("curriculum_expected_move"),
        "curriculum_opening_name": f.get("curriculum_opening_name"),

        # Position-eval flags (Mohit 2026-05-21) — reframe low-cp_loss
        # "is a mistake" captions into encouragement (winning) or
        # context (losing). When user is decisively winning or losing,
        # framing a 30-150cp positional preference as "a mistake" is
        # bad coaching. Already computed by caption_facts; just
        # propagated here so R12 / basic_mistake variants can pick.
        "user_is_winning": f.get("user_is_winning"),
        "user_is_losing": f.get("user_is_losing"),
        # The move let in a forced mate: never "doesn't change much here".
        "walked_into_mate": f.get("walked_into_mate"),

        # User-side why-clause inputs
        "opp_reply_san": opp_reply,
        "opp_reply_attacks_played_piece": bool(f.get("opp_reply_attacks_played_piece")),
        "is_exchange_losing": bool(f.get("is_exchange_losing")),
        "target_square": f.get("target_square"),
        "moving_piece_type": f.get("moving_piece_type") or "piece",
        "captured_piece_type": f.get("opp_reply_captures_piece_type"),
        # Recapture collision (Mohit 2026-06-06, fb_22528b6266b1)
        "opp_reply_recaptures_on_played_square": bool(f.get("opp_reply_recaptures_on_played_square")),
        "played_to_square": f.get("played_to_square"),
        "opp_reply_san_is_check": bool(opp_reply and (opp_reply.endswith("+") or opp_reply.endswith("#"))),
        "pieces_now_undefended_present": user_hanging is not None,
        "piece_type": (user_hanging or {}).get("piece_type") if f.get("mover_is_user") is not False else (opp_hanging or {}).get("piece_type"),
        "square": (user_hanging or {}).get("square") if f.get("mover_is_user") is not False else (opp_hanging or {}).get("square"),

        # Opp-side why-clause inputs
        "user_best_reply_san": user_best_reply,
        "user_best_reply_san_is_forcing": bool(
            user_best_reply and (user_best_reply.endswith("+") or user_best_reply.endswith("#"))
        ),
        "opp_pieces_now_undefended_present": opp_hanging is not None,
        "opp_played_landed_unsafe": bool(f.get("opp_played_landed_unsafe")),
        # Opp failure-mode inputs (2026-06-06) — opp had a better move and
        # didn't play it. Drives failure_mode_clauses_opp in R12_blunder.json.
        "opp_failure_missed_capture": bool(f.get("opp_failure_missed_capture")),
        "opp_missed_capture_san": f.get("opp_missed_capture_san"),
        "opp_missed_capture_piece": f.get("opp_missed_capture_piece"),
        "opp_missed_capture_square": f.get("opp_missed_capture_square"),
        "opp_failure_missed_mate": bool(f.get("opp_failure_missed_mate")),
        "opp_missed_mate_san": f.get("opp_missed_mate_san"),
    })
    # For opp-side why_clauses, captured_piece_type comes from a different
    # source (the user's best reply, not opp's reply). Override when opp side.
    if f.get("mover_is_user") is False:
        facts["captured_piece_type"] = f.get("user_best_reply_captures_piece_type")

    # R12 renders most mistake cards, so if any rule has to report what it
    # explained, it is this one. `render_rule` copies its facts on purpose, so
    # the answer comes back through `out` rather than by mutation.
    _prov: Dict[str, Any] = {}
    cap = render_rule("R12_blunder", facts, out=_prov)
    if _prov.get("explains_played_clause"):
        f["explains_played_clause"] = _prov["explains_played_clause"]
    if cap is None:
        return None
    return CaptionOutput(
        caption=cap,
        highlight_squares=[f.get("target_square", "")] if f.get("target_square") else [],
        arrows=[],
        rule_name="R12_blunder",
    )


# R13 — Opening central pawn. All conditions (phase, move number,
# target square set) authored in R13_opening_central_pawn.json.
def _r13_trigger(f):
    return should_fire("R13_opening_central_pawn", {
        "phase": f.get("phase"),
        "is_pawn_move": bool(f.get("is_pawn_move")),
        "full_move_number": f.get("full_move_number") or 0,
        "target_square": f.get("target_square"),
    })


def _r13_render(f):
    sq = f.get("target_square", "")
    cap = render_rule("R13_opening_central_pawn", {
        "played_san": _played(f),
        "mover_is_user": f.get("mover_is_user"),
    }) or ""
    return CaptionOutput(
        cap,
        highlight_squares=[sq] if sq else [],
        arrows=[],
        rule_name="R13_opening_central_pawn",
    )


# R14 — Forced best in losing position. Thresholds in R14_forced_best.json.
def _r14_trigger(f):
    return should_fire("R14_forced_best", {
        "played_is_best": bool(f.get("played_is_best")),
        "cp_loss": f.get("cp_loss") or 0,
        "mover_cp_loss": (f.get("mover_cp_loss")
                          if f.get("mover_cp_loss") is not None
                          else (f.get("cp_loss") or 0)),
    })


def _r14_render(f):
    cap = render_rule("R14_forced_best", {
        "played_san": _played(f),
        "mover_is_user": f.get("mover_is_user"),
    }) or ""
    return CaptionOutput(
        caption=cap,
        highlight_squares=[f.get("target_square", "")] if f.get("target_square") else [],
        arrows=[],
        rule_name="R14_forced_best",
    )


# R15 — Good move acknowledgment. Conditions in R15_good_move.json.
def _r15_trigger(f):
    return should_fire("R15_good_move", {
        "played_is_best": bool(f.get("played_is_best")),
        "cp_loss": f.get("cp_loss") or 0,
        "mover_cp_loss": (f.get("mover_cp_loss")
                          if f.get("mover_cp_loss") is not None
                          else (f.get("cp_loss") or 0)),
        "mover_is_user": f.get("mover_is_user") is True,
    })


def _r15_render(f):
    cap = render_rule("R15_good_move", {
        "played_san": _played(f),
        "phase": f.get("phase") or "middlegame",
        # Safe deterministic "why" (fb_ba9db31ae393) — stamped by
        # inject_good_move_reason_facts; drives R15 select_variant.
        "good_move_reason": f.get("good_move_reason"),
        "good_move_captured_piece": f.get("good_move_captured_piece"),
        "good_move_captured_square": f.get("good_move_captured_square"),
        # pawn_break category — square of the enemy pawn the break strikes.
        # Missing here caused "R15_good_move/pawn_break render failed:
        # 'good_move_break_square'" (2026-06-23). Pass it through.
        "good_move_break_square": f.get("good_move_break_square"),
        # develop_eyes category — the enemy piece + square the developed minor aims at.
        "good_move_eyes_piece": f.get("good_move_eyes_piece"),
        "good_move_eyes_square": f.get("good_move_eyes_square"),
        # attacks category (VERIFIED_CAPTIONS) — quiet near-best move that
        # makes a new threat on an enemy piece (e.g. a4 hitting a bishop on b5).
        "good_move_attacks_piece": f.get("good_move_attacks_piece"),
        "good_move_attacks_square": f.get("good_move_attacks_square"),
        # fb_bdff53b7e4d9 — bishop-pair-trade-offer category.
        "good_move_trade_target_color": f.get("good_move_trade_target_color"),
        # fb_b250249f7724 / fb_fa464cae3b84 — controls-key-squares category.
        "good_move_controlled_squares": f.get("good_move_controlled_squares"),
        # supports_central_pawn category (newly-defended central pawn).
        "good_move_supported_pawn_square": f.get("good_move_supported_pawn_square"),
    }) or ""
    return CaptionOutput(
        caption=cap,
        highlight_squares=[f.get("target_square", "")] if f.get("target_square") else [],
        arrows=[],
        rule_name="R15_good_move",
    )


# R_FALLBACK — no rule matched. Silence.
def _r_fallback_trigger(f):
    return True  # always fires last


def _r_fallback_render(f):
    return _empty_caption("R_FALLBACK")


# ────────────────────────────────────────────────────────────────────
# RULES — flat list. Order = priority. The renderer picks the FIRST
# match whose category lines up with primary_reason.category AND
# whose trigger returns True.
# ────────────────────────────────────────────────────────────────────

RULES: List[Rule] = [
    Rule("R01_mate",                "mate",             1, _r01_trigger, _r01_render),
    Rule("R02_multi_target_attack", "tactic_played",    2, _r02_trigger, _r02_render),
    Rule("R03_aligned_pieces",      "tactic_played",    3, _r03_trigger, _r03_render),
    Rule("R04_discovered_attack",   "tactic_played",    4, _r04_trigger, _r04_render),
    Rule("R05_check_extra",         "check_extra",      5, _r05_trigger, _r05_render),
    Rule("R06_check_plain",         "check_plain",      6, _r06_trigger, _r06_render),
    Rule("R07_forced_recapture",    "forced_recapture", 7, _r07_trigger, _r07_render),
    Rule("R08_material",            "material",         8, _r08_trigger, _r08_render),
    Rule("R09_king_safety",         "king_safety",      9, _r09_trigger, _r09_render),
    Rule("R10_threat",              "threat",          10, _r10_trigger, _r10_render),
    Rule("R13_opening_central_pawn","opening_central_pawn", 9, _r13_trigger, _r13_render),
    Rule("R11_development",         "development",     11, _r11_trigger, _r11_render),
    Rule("R14_forced_best",         "forced_best",     11, _r14_trigger, _r14_render),
    Rule("R12_blunder",             "blunder",         12, _r12_trigger, _r12_render),
    Rule("R15_good_move",           "good_move",       12, _r15_trigger, _r15_render),
]
