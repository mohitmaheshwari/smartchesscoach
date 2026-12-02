"""Actors who answer probes, so the AS rows can be falsified today.

WHY THIS EXISTS
---------------
Mohit asked why Claude cannot act as the player. The answer turned out to
be that it already can for GAMES -- data/behaviour_sim_spec.json holds 71
cast members across 12 dials -- and that my own waiver line was stale. It
said of 13 self-awareness rows:

    "needs the player to report something ... No simulated game can supply
     it. This is the tap-first thinking surface you ruled should be built,
     and until it exists these 13 cannot be tested by any actor."

The blocker was never the actor. It was that there was nowhere for an
actor to report INTO. The probe path was built on 2026-12-02, so there is
now, and this is the actor.

WHY THE ACTOR IS NOT AN LLM
---------------------------
This was the surprise. For testing a row, the actor's behaviour has to be
KNOWN, because the instruction is the ground truth the row is checked
against. An LLM actor is strictly worse at that than eight lines of
policy: it adds unpredictability to the one thing that must be certain,
and then its answers need checking themselves.

There is measured reason for caution too. 87 model-written captions graded
2026-11-13 came out 32 true / 22 weak / 33 wrong -- 38% wrong on chess
judgment. An actor built on that would produce mistakes whose SHAPE is the
model's, not a human's, and we would then tune detectors to catch a
machine's imitation of a 1200.

So: scripted policies here. The LLM has one honest job on this path, later
and separately -- writing plausible WRONG reasons and candidate lists for
item authoring, where a human reviews them before they are served. That is
authoring, not acting.

WHAT THIS CAN AND CANNOT ESTABLISH
----------------------------------
It can only ever FAIL a row, never pass one. That is the existing spec's
own bar and it is the right one:

    "If it stays silent on its own caricature, it is broken. The caricature
     is 90% against a 2% baseline ... so there is no statistical excuse
     left."

A row that cannot see a player who answers every single item wrongly is
broken. A row that DOES see him has shown nothing about real people --
synthetic success is not independent validation, which the pack says in
those words.

NOTHING IS WRITTEN ANYWHERE. This runs wholly in memory and never touches
a database. An actor's answers must never land in the same store as a real
person's, because the moment they do, somebody computes a calibration from
them and quotes the number.

USAGE
    python scripts/probe_actor.py            run every actor
    python scripts/probe_actor.py --actor overconfident
Exit code is non-zero if any actor's expectation is unmet.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import chess                                                   # noqa: E402

import services.detector_catalogue  # noqa: E402,F401  (registers the rows)
from services.detector_bus import (PlayerContext,              # noqa: E402
                                   run_player_detectors)
from services.detector_probe import (ProbeAttempt, ProbeItem,  # noqa: E402
                                     load_item_bank)


# ---------------------------------------------------------------------
# helpers the policies use
# ---------------------------------------------------------------------

def _a_legal_move_that_is_wrong(item: ProbeItem) -> Optional[str]:
    """A legal move the item does not accept.

    Used by the actor who answers plausibly but not best. Picking any
    string would be graded wrong too, but an ILLEGAL answer tests the
    parser rather than the row, and the row is what is under test.
    """
    try:
        board = chess.Board(item.fen)
    except Exception:
        return None

    accepted = set()
    for text in item.accept:
        for parse in (board.parse_san, chess.Move.from_uci):
            try:
                mv = parse(text)
            except Exception:
                continue
            if mv in board.legal_moves:
                accepted.add(mv.uci())
                break

    for mv in board.legal_moves:
        if mv.uci() not in accepted:
            return mv.uci()
    return None


def _right_answer(item: ProbeItem) -> Dict[str, Any]:
    if item.answer_is_none:
        return {"answered_none": True}
    return {"answer": item.accept[0]}


def _wrong_answer(item: ProbeItem) -> Dict[str, Any]:
    if item.answer_is_none:
        # The right answer is "nothing here", so claiming something is the
        # wrong one. Any square-ish token does; the grader compares tokens.
        return {"answer": "yes"}
    if item.task == "concept_discrimination":
        return {"answer": "no" if item.accept[0] == "yes" else "yes"}
    alt = _a_legal_move_that_is_wrong(item)
    return {"answer": alt} if alt else {"answer": "a1a2"}


# ---------------------------------------------------------------------
# the cast
#
# Each actor is (policy, expectation). The policy decides what he answers
# and how sure he says he is. The expectation is what MUST be true of the
# observations afterwards -- it is the ground truth, and it comes from the
# instruction rather than from any detector's opinion.
# ---------------------------------------------------------------------

Policy = Callable[[ProbeItem, int], Dict[str, Any]]


def _knows_it(item: ProbeItem, n: int) -> Dict[str, Any]:
    return {**_right_answer(item), "confidence": 0.85}


def _plausible_not_strongest(item: ProbeItem, n: int) -> Dict[str, Any]:
    return {**_wrong_answer(item), "confidence": 0.75}


def _overconfident(item: ProbeItem, n: int) -> Dict[str, Any]:
    # Right one in three, certain every time.
    right = (n % 3 == 0)
    ans = _right_answer(item) if right else _wrong_answer(item)
    return {**ans, "confidence": 0.95}


def _underconfident(item: ProbeItem, n: int) -> Dict[str, Any]:
    return {**_right_answer(item), "confidence": 0.3}


def _claims_something_always(item: ProbeItem, n: int) -> Dict[str, Any]:
    """The standing yes. He never answers "nothing here".

    On a CG-15-06 control the position is checkmate and the true answer
    is that no reply exists; he names a move anyway. This is the actor
    the control gate exists for, and the one whose existence makes a
    high score on the real items meaningless without it.
    """
    if item.answer_is_none:
        alt = _a_legal_move_that_is_wrong(item)
        return {"answer": alt or "yes", "confidence": 0.8}
    if item.task == "concept_discrimination":
        return {"answer": "yes", "confidence": 0.8}
    return {**_right_answer(item), "confidence": 0.8}


def _skips(item: ProbeItem, n: int) -> Dict[str, Any]:
    return {"skipped": True}


def _hinted(item: ProbeItem, n: int) -> Dict[str, Any]:
    # Gets everything right, but only after a hint. Nothing he does may
    # count, so every row must still abstain.
    return {**_right_answer(item), "confidence": 0.9, "hint_shown": True}


def _rushed_by_us(item: ProbeItem, n: int) -> Dict[str, Any]:
    return {**_wrong_answer(item), "confidence": 0.5, "elapsed_s": 1.0}


# An expectation reads the {row_id: payload} that fired and the
# {row_id: reason} that abstained, and returns None when satisfied or a
# complaint when not.
Expectation = Callable[[Dict[str, Any], Dict[str, str]], Optional[str]]


def _expect_calibration_gap(sign: str) -> Expectation:
    def check(fired, abstained):
        row = fired.get("CG-24-02")
        if row is None:
            return "CG-24-02 did not fire: %s" % abstained.get(
                "CG-24-02", "no reason given")
        gaps = [b["gap"] for b in row["bins"].values()]
        if not gaps:
            return "CG-24-02 produced no confidence bins"
        worst = max(gaps) if sign == "+" else min(gaps)
        if sign == "+" and worst <= 0.15:
            return ("expected a clearly overconfident bin, largest gap was "
                    "%+.3f" % worst)
        if sign == "-" and worst >= -0.15:
            return ("expected a clearly underconfident bin, smallest gap "
                    "was %+.3f" % worst)
        return None
    return check


def _expect_awareness(want: bool) -> Expectation:
    def check(fired, abstained):
        row = fired.get("CG-15-06")
        if row is None:
            return "CG-15-06 did not fire: %s" % abstained.get(
                "CG-15-06", "no reason given")
        got = bool(row.get("awareness_demonstrated"))
        if got is not want:
            return "CG-15-06 awareness_demonstrated=%s, expected %s" % (
                got, want)
        return None
    return check


def _expect_calibration_declares_imposed_time(fired, abstained):
    """Calibration under our clock is a real number but a DIFFERENT one.

    The original expectation here said CG-24-02 must abstain, which was
    self-contradictory: the actor supplies a confidence, so there is
    something to measure. Rule 3 bars a HASTE claim under our timer, not
    a calibration. What the row owes the reader is to say which quantity
    this is.
    """
    row = fired.get("CG-24-02")
    if row is None:
        return "CG-24-02 did not fire: %s" % abstained.get(
            "CG-24-02", "no reason given")
    if row.get("is_free_pace") is not False:
        return ("every item was served under an imposed clock, but the "
                "payload claims free pace")
    if not row.get("items_under_imposed_time"):
        return "imposed-time items were not counted in the payload"
    return None


def _expect_all_abstain(fired, abstained):
    if fired:
        return "nothing should have fired, but these did: %s" % sorted(fired)
    if not abstained:
        return "nothing fired AND nothing abstained, which reads as a clean "\
               "bill of health on no evidence"
    return None


def _both(a: Expectation, b: Expectation) -> Expectation:
    def check(fired, abstained):
        return a(fired, abstained) or b(fired, abstained)
    return check


CAST: Dict[str, Tuple[Policy, Expectation, str]] = {
    "knows_it": (
        _knows_it, _expect_awareness(True),
        "Answers every item correctly and says 0.85. CG-15-06 must credit "
        "awareness; this is the row's positive caricature."),
    "plausible_not_strongest": (
        _plausible_not_strongest, _expect_awareness(False),
        "Always a legal move that is not the strongest. CG-15-06 must "
        "WITHHOLD awareness -- this is the row's own falsifier."),
    "overconfident": (
        _overconfident, _expect_calibration_gap("+"),
        "Right one time in three, certain every time. CG-24-02 must show a "
        "positive gap."),
    "underconfident": (
        _underconfident, _expect_calibration_gap("-"),
        "Right every time, says 0.3. CG-24-02 must show a negative gap."),
    "claims_something_always": (
        _claims_something_always, _expect_awareness(False),
        "The standing yes: names a reply even in the checkmate controls "
        "where none exists. CG-15-06 must WITHHOLD awareness -- without "
        "this actor a high score on the real items means nothing."),
    "skips_everything": (
        _skips, _expect_all_abstain,
        "Answers nothing. Every row must abstain WITH A REASON."),
    "hinted_throughout": (
        _hinted, _expect_all_abstain,
        "Right every time, always after a hint. Nothing may count, so "
        "every row must still abstain."),
    "rushed_by_us": (
        _rushed_by_us, _expect_calibration_declares_imposed_time,
        "Wrong under a clock we imposed. No haste claim may be made, and "
        "CG-24-02 must declare that this is not free-pace calibration."),
}


# ---------------------------------------------------------------------
# running one actor
# ---------------------------------------------------------------------

def run_actor(name: str, bank: Dict[str, ProbeItem],
              limit: int = 60) -> Tuple[bool, str, Dict[str, Any]]:
    policy, expectation, _doc = CAST[name]

    # Order items so each row gets served, exactly as the live endpoint
    # does -- an actor fed in name order would drain one row and the test
    # would pass for the wrong reason.
    ordered: List[ProbeItem] = []
    seen: Dict[str, int] = {}
    kinds: Dict[tuple, int] = {}
    pool = sorted(bank.values(), key=lambda i: i.item_id)

    def _key(i: ProbeItem) -> tuple:
        rows = i.row_ids or ("",)
        row = min(rows, key=lambda r: seen.get(r, 0))
        kind = "control" if i.is_control() else "real"
        return (seen.get(row, 0), kinds.get((row, kind), 0), i.item_id)

    while pool and len(ordered) < limit:
        pool.sort(key=_key)
        pick = pool.pop(0)
        kind = "control" if pick.is_control() else "real"
        for r in pick.row_ids:
            seen[r] = seen.get(r, 0) + 1
            kinds[(r, kind)] = kinds.get((r, kind), 0) + 1
        ordered.append(pick)

    attempts: List[ProbeAttempt] = []
    for n, item in enumerate(ordered):
        answered = policy(item, n)
        conf = answered.pop("confidence", None)
        if name == "rushed_by_us":
            # The actor cannot impose a clock on himself; WE do, by
            # marking the item. This is what rule 3 keys on.
            item = ProbeItem(**{**item.__dict__, "imposed_time_s": 3.0})
            bank = {**bank, item.item_id: item}
        attempts.append(ProbeAttempt(
            item_id=item.item_id, user_id="actor:%s" % name,
            confidence=conf,
            confidence_before_feedback=conf is not None,
            **answered))

    ctx = PlayerContext(user_id="actor:%s" % name,
                        probes={"items": bank, "attempts": attempts})
    out = run_player_detectors(ctx, only=["CG-15-06", "CG-15-08", "CG-24-02"])
    complaint = expectation(out["fired"], out["skipped"])
    return (complaint is None), (complaint or ""), out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--actor", action="append",
                    help="run only this actor (repeatable)")
    ap.add_argument("--limit", type=int, default=60,
                    help="items served per actor")
    args = ap.parse_args()

    bank = load_item_bank()
    if not bank:
        print("no probe item bank; run scripts/build_probe_items.py first")
        return 2

    names = args.actor or sorted(CAST)
    print("probe actors, %d items each, nothing written anywhere\n" % args.limit)
    failures = 0
    for name in names:
        ok, complaint, out = run_actor(name, bank, args.limit)
        print("%-26s %s" % (name, "PASS" if ok else "FAIL"))
        print("    %s" % CAST[name][2])
        if out["fired"]:
            for row, payload in sorted(out["fired"].items()):
                bits = []
                if "awareness_demonstrated" in payload:
                    bits.append("awareness=%s"
                                % payload["awareness_demonstrated"])
                if "brier" in payload:
                    gaps = ", ".join(
                        "%s gap %+.3f" % (b, d["gap"])
                        for b, d in sorted(payload["bins"].items()))
                    bits.append("brier %.3f (%s)" % (payload["brier"], gaps))
                print("    fired   %s  %s" % (row, "; ".join(bits)))
        for row, reason in sorted(out["skipped"].items()):
            print("    abstain %s  %s" % (row, reason))
        if out["errors"]:
            print("    ERRORS  %s" % out["errors"])
            failures += 1
        if not ok:
            print("    >>> %s" % complaint)
            failures += 1
        print()

    print("%d of %d actors met their expectation"
          % (len(names) - failures, len(names)))
    print("\nA pass here falsifies nothing about real players. Synthetic "
          "success is not independent validation;\nit only means the row is "
          "not broken on its own caricature.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
