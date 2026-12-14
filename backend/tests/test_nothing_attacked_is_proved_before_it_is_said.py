"""The coach may say "Nothing of yours is attacked" only after checking.

Play with Coach said "No threats on the board." to the tester on
2026-12-14; that line was removed. The same claim in another R17 variant
survived, word for word -- "Nothing of yours is attacked." -- because the
test that banned the first one looked for "nothing is attacked" and this
one says "nothing OF YOURS is attacked". So the hole in the test is
tested here too.

The claim is not removed now: it is proved. services/quiet_board_proof.py
proves it from the board, and only the variants gated on
`student_nothing_is_attacked` are allowed to make it.
"""
import io
import json
import re
import sys
import time
from pathlib import Path

import chess

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from services.quiet_board_proof import (  # noqa: E402
    BUDGET_MS,
    nothing_of_the_students_is_attacked as nothing_attacked,
)

R17 = HERE / "data" / "captions" / "R17_coach_move.json"

# Same sentences as test_no_caption_claims_a_quiet_board, with the gap
# that let this one through closed: anything may sit between "nothing"
# and "attacked".
QUIET_CLAIMS = re.compile(
    r"\bno (immediate )?(threats?|danger|tactics?)\b"
    r"|\bnothing\b[^.?!]{0,24}\b(attacked|hanging|loose|going on)\b"
    r"|\byou(?:'| a)?re safe\b"
    r"|\bnothing to worry\b",
    re.I,
)

# The fact that has to gate a variant before it may claim a quiet board.
PROVED = "student_nothing_is_attacked"


def _r17():
    return json.load(io.open(R17, encoding="utf-8"))


def _claiming_variants(cfg):
    out = []
    for name, body in (cfg.get("variants") or {}).items():
        for field, text in (body or {}).items():
            if isinstance(text, str) and QUIET_CLAIMS.search(text):
                out.append((name, field, text))
    return out


def test_the_old_regex_missed_this_sentence():
    """Why the claim survived the first fix. Keeps the lesson in the suite."""
    old = re.compile(r"\bnothing (is )?(attacked|hanging|loose|going on)\b", re.I)
    said = "Nothing of yours is attacked. So which of your pieces is doing the least right now?"
    assert not old.search(said), "if this starts matching, the hole is gone"
    assert QUIET_CLAIMS.search(said), "the widened rule must catch it"


def test_every_quiet_claim_sits_in_a_variant_gated_on_the_proof():
    cfg = _r17()
    claiming = {name for name, _, _ in _claiming_variants(cfg)}
    gated = {
        rule.get("variant")
        for rule in (cfg.get("select_variant") or [])
        if (rule.get("when") or {}).get(PROVED) is True
    }
    ungated = sorted(claiming - gated)
    assert not ungated, f"these variants claim a quiet board unproved: {ungated}"


def test_a_gated_variant_is_only_reachable_after_the_ungated_one_is_passed():
    """The gated rule must come FIRST, or it can never be selected."""
    cfg = _r17()
    order = [r.get("variant") for r in (cfg.get("select_variant") or [])]
    for rule in cfg.get("select_variant") or []:
        if (rule.get("when") or {}).get(PROVED) is not True:
            continue
        gated = rule.get("variant")
        plain = gated[: -len("_quiet")] if gated.endswith("_quiet") else None
        if plain and plain in order:
            assert order.index(gated) < order.index(plain), (
                f"{gated} is listed after {plain}, so it never fires"
            )


def test_the_fact_is_in_the_glossary_with_what_proves_it():
    glossary = _r17().get("fact_glossary") or {}
    assert PROVED in glossary
    assert "quiet_board_proof" in glossary[PROVED]


# ── the proof itself ────────────────────────────────────────────────

def test_the_opening_position_is_quiet_for_both_players():
    board = chess.Board()
    assert nothing_attacked(board, chess.WHITE)
    assert nothing_attacked(board, chess.BLACK)


def test_an_attacked_piece_is_not_a_quiet_board():
    # 1.e4 e5 2.Nf3 — the knight attacks the e5 pawn.
    board = chess.Board()
    for san in ("e4", "e5", "Nf3"):
        board.push_san(san)
    assert not nothing_attacked(board, chess.BLACK)


def test_the_position_from_the_tester_s_report_is_not_quiet():
    """3rk1nr/... — Black threatened Nf3+ winning the queen."""
    board = chess.Board("3rk1nr/p4p2/5q2/4p2p/3nP1p1/N1P5/PP3PPP/R1BQ1RK1 w - - 0 1")
    assert not nothing_attacked(board, chess.WHITE)


def test_a_piece_the_coach_can_take_is_always_caught_by_the_first_step():
    """Why the capture step rarely does any work, and must stay anyway.

    A capture needs its target attacked, so the cheap first step catches
    every ordinary capture before the dearer exchange count is reached.
    What it does not catch is en passant, where the pawn taken is not on
    the square the capture lands on — that is the capture step's job.
    """
    board = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/8/5N2/PPPPPPPP/RNBQKB1R b KQkq - 1 2")
    white = board.copy(stack=False)
    white.turn = chess.WHITE
    assert white.is_legal(white.parse_san("Nxe5")), "the capture is really there"
    assert not nothing_attacked(board, chess.BLACK), "and e5 reads as attacked"


def test_a_check_in_hand_is_not_a_quiet_board():
    """Nothing of Black's is attacked, but Qxf7 is mate, let alone a check."""
    board = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/5PQ1/8/PPPPP1PP/RNB1KBNR b KQkq - 1 3")
    assert not nothing_attacked(board, chess.BLACK)


def test_a_knight_fork_landing_next_move_is_not_a_quiet_board():
    """Nothing is attacked yet; Nc7+ forks the king and the rook."""
    board = chess.Board("r3k3/8/8/3N4/8/8/8/4K3 b - - 0 1")
    assert not nothing_attacked(board, chess.BLACK)


def test_the_claim_is_refused_when_the_student_is_in_check():
    board = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")
    assert not nothing_attacked(board, chess.WHITE)


def test_it_stays_inside_its_time_budget_on_a_real_middlegame_sample():
    """The budget is the point: an unprovable board must cost nothing much."""
    sample = json.load(io.open(HERE / "data" / "lichess" / "lichess_opening_tactics.json",
                               encoding="utf-8"))
    fens = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "fen" and isinstance(value, str):
                    fens.append(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(sample)
    fens = fens[:400]
    assert len(fens) > 100, "sample went missing"
    # Warm the lazily-imported modules: the live backend already holds them,
    # so their one-off import is not a per-move cost.
    nothing_attacked(chess.Board(), chess.WHITE)
    worst = 0.0
    for fen in fens:
        try:
            board = chess.Board(fen)
        except ValueError:
            continue
        for student in (chess.WHITE, chess.BLACK):
            started = time.perf_counter()
            nothing_attacked(board, student)
            worst = max(worst, (time.perf_counter() - started) * 1000)
    assert worst < 50.0, f"slowest position took {worst:.1f} ms"
    assert BUDGET_MS <= 50.0
