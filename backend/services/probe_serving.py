"""Which probe question comes next, and how many a student still has.

One place for both: /probe/next serves from here, and the day card asks here
before it offers "What will they play?", so a row can never promise a visit
the page cannot give (20 Dec: the row asked for five answers while a 600 had
two positions left).
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

from services.detector_probe import ProbeItem
from services.probe_judgement import findable

# In reach: at least one player in four at his level finds a right reply. A
# STARTING PICK, not a measured number (coordinator, 20 Dec).
#
# Not the rating: it rates the puzzle whose answer is the STUDENT's move,
# which is already played for him, so it says nothing about how hard the
# reply is to see. Rank correlation with Maia's share of right replies: 0.12.
MIN_FINDABLE = 0.25


def enough_checkmates(attempts: Sequence[Mapping[str, Any]], bank: Mapping[str, ProbeItem]) -> bool:
    """True when two of his last four "What will they play?" questions were
    checkmates, so the next must not be: any five in a row hold at most two.

    Taking turns alone did not keep that. It balances the whole history, so
    three real ones in the first lesson were paid back as MMM, and from 27
    real against 20 checkmates "it's checkmate" would become a good guess
    (coordinator, 20 Dec). Better nothing left to ask than mates only.
    """
    replies = [bank[a["item_id"]] for a in sorted(attempts, key=lambda a: str(a.get("created_at") or ""))
               if a.get("item_id") in bank and bank[a["item_id"]].task == "opponent_reply"]
    return sum(i.answer_is_none for i in replies[-4:]) >= 2


def share(item: ProbeItem, level: int) -> Optional[float]:
    """Players at his level who find a right reply, 0-1. None when it was not
    measured: another kind of question, or a checkmate, where the only thing
    to see is that the game is over. Those are in reach at every level."""
    if item.task != "opponent_reply" or item.answer_is_none:
        return None
    return findable(item.item_id, item.fen, level)


def servable(bank: Mapping[str, ProbeItem], attempts: Sequence[Mapping[str, Any]],
             row_id: Optional[str] = None, level: Optional[int] = None) -> List[ProbeItem]:
    """What he may still be asked, the next one first. `level` with a row only."""
    done = {a.get("item_id") for a in attempts}
    # Never serve a second item built from a position he has already
    # been shown. Measured on the bank on 2026-12-02: all 40 real
    # opponent_reply items come from the same 40 Lichess puzzles as the
    # 40 board_move items, and all 40 of those prompts state the
    # board_move item's answer in SAN ("You played Rgxf4..."). Serving
    # both measures the second one against someone who has been told,
    # and the arrow added the same day would have drawn it on the board.
    # 100 of the bank's 140 positions are used by one item only, so the
    # exclusion costs a one-answer session nothing.
    seen_positions = {bank[k].position_key() for k in done if k in bank}
    no_mate = enough_checkmates(attempts, bank)
    left = [i for k, i in sorted(bank.items()) if k not in done
            and not i.retired
            and i.position_key() not in seen_positions
            and (row_id is None or row_id in i.row_ids)
            and not (no_mate and i.task == "opponent_reply" and i.answer_is_none)]
    shares: Dict[str, Optional[float]] = {}
    if level is not None:
        shares = {i.item_id: share(i, level) for i in left}
        left = [i for i in left if shares[i.item_id] is None or shares[i.item_id] >= MIN_FINDABLE]

    # Serve the item belonging to the row we know LEAST about.
    #
    # Plain sorted order put every CG-08-01 control first, so a session
    # that gets one answer -- the measured median on this product -- only
    # ever probed one row, and the other rows stayed at zero forever
    # while the bank looked full. Ordering by evidence held makes the
    # first three taps of a session land on three different rows, which
    # is the only way a one-answer session is worth anything.
    counts: Dict[str, int] = row_counts(attempts)
    kind_counts: Dict[tuple, int] = {}
    for doc in attempts:
        item = bank.get(doc.get("item_id"))
        kind = "control" if (item is not None and item.is_control()) else "real"
        for r in (doc.get("row_ids") or []):
            kind_counts[(r, kind)] = kind_counts.get((r, kind), 0) + 1

    def _priority(item: ProbeItem) -> tuple:
        row = serving_row(item, counts)
        kind = "control" if item.is_control() else "real"
        # ...and then the KIND of item that row has least of.
        #
        # Without this second term the item_id tiebreak served every real
        # item before any control -- "p1506-" sorts before "p1506c-" --
        # so a session shorter than the whole bank never answered a
        # control, and a row whose observation REQUIRES one abstained
        # forever while looking well supplied. Found by
        # scripts/probe_actor.py on 2026-12-02: the actor who answered
        # all 60 items correctly still got no CG-15-06 verdict.
        #
        # Then, with a level, the reply most players there find comes first.
        return (counts.get(row, 0), kind_counts.get((row, kind), 0),
                -(shares.get(item.item_id) or 0.0), item.item_id)

    return sorted(left, key=_priority)


def row_counts(attempts: Sequence[Mapping[str, Any]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for doc in attempts:
        for r in (doc.get("row_ids") or []):
            counts[r] = counts.get(r, 0) + 1
    return counts


def serving_row(item: ProbeItem, counts: Mapping[str, int]) -> str:
    """The row this item would most help."""
    return min(item.row_ids or ("",), key=lambda r: counts.get(r, 0))


def can_serve(bank: Mapping[str, ProbeItem], attempts: Sequence[Mapping[str, Any]],
              row_id: str, level: int, want: int) -> bool:
    """Can a whole visit of `want` questions still be served? Played through
    in the real order, because the two-checkmates rule can end it early."""
    told = list(attempts)
    for n in range(want):
        nxt = servable(bank, told, row_id, level)
        if not nxt:
            return False
        told.append({"item_id": nxt[0].item_id, "row_ids": list(nxt[0].row_ids),
                     "created_at": "9999-%04d" % n})       # after every real one
    return True
