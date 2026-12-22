"""One true thing about HOW a student plays, said from their own games.

Board task K16. Scope: docs/player_trait_cards_scope.md (Mohit signed off
22 Dec 2026, and set the bar himself the same day).

This reads `behavioural_stats`, which measures or returns None. It does NOT
read the 56 behaviour detectors (K05: none of them is graded and several run
backwards on real players), and it does not read or fix
`behavioral_coaching_layer`'s IMPATIENT gates, which diagnose 53 of 57
eligible players as nothing at all because every gate they open still holds
its dataclass default.

DESIGN NOTES, because each number below was measured before it was written.
Measured 22 Dec on the foundation cohort (local, anonymised): 11 students,
each over their last 10 games. S08 is excluded from every figure here -- 24 of
its 24 games are S01's games move for move.

1. NO NUMBERS, EVER, in anything the student reads. Mohit's standing
   instruction. A percentage turns coaching into a report card and the
   audience is 600-1500. The rate chooses the sentence; it never enters it.

2. THE BAR IS TWO NUMBERS, NOT ONE. Mohit's call, 22 Dec. Measured share of
   moves played in under two seconds, over the last 10 games:

       3.2  5.0  19.2  19.3  21.9  24.0  26.0  39.1  39.2  39.2  58.4

   The habit itself holds still -- two separate ten-game windows per student
   agree at correlation 0.94, and the average student moves 4.3 points between
   them. But that wobble is larger than the gap between neighbours in the list
   above, so ANY single line has somebody sitting on it, and they would gain
   and lose the card week after week. Tested across 5 cut points x 11 students:
   a single line at 33% moved 2 students' card state, at 25% moved 1. Two lines
   moved none. So the card appears at SHOW_AT and does not leave until the
   student drops below KEEP_UNTIL. Losing it means really changing.

3. ONLY ONE TRAIT SHIPS. The other two the stats measure are too bunched to
   draw a line in: mistakes when winning runs 11.6 to 35.6 and mistake after a
   mistake runs 15.8 to 44.2, both smooth, with no break anywhere. A line
   through those is a coin flip, so they stay measured and silent. Speed
   spreads 18-fold and breaks cleanly.

4. "MOST OF YOUR MISTAKES CAME FROM THOSE" IS USUALLY FALSE. The first draft
   of the scope put that line on the card unconditionally. Measured share of
   each student's mistakes that were played fast:

       0% 0% 5% 10% 10% 11% 12% 17% 22% 29% 51%

   Ten of eleven are nowhere near "most", and one student who clears the speed
   bar sits at 10%. So that sentence is gated on its own measurement and is
   simply left out when the games do not carry it.

5. NOT A FAILURE SCOREBOARD. No tallies. The student is never called a name:
   "you move fast", never "you are impatient" (Mohit, 15 Dec -- the coach may
   name behaviour only when the games prove it, and only as something they did,
   never as something they are).

Pure functions take everything they need; the async ones at the bottom read
and write. The only store touched is `coaching_topics`, through
`coaching_relationship.record`, under this trait's own topic key and with
event types that store already knows -- no new collection, and no change to
the shared coach-memory vocabulary.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

# Imported, never redefined: the second a copy of these numbers lives here,
# the card and the measurement can disagree.
from services.behavioural_stats import IMPULSE_SECONDS, MISTAKE_CP

#: The trait key, and the topic key it is remembered under in
#: `coaching_topics`. Already matches that store's topic pattern, so the
#: shared coach-memory vocabulary needs no change for this.
TRAIT = "moves_fast"
TOPIC_KEY = "trait_moves_fast"

# Mohit's bar, 22 Dec 2026. Two lines on purpose -- see design note 2.
SHOW_AT = 0.30
KEEP_UNTIL = 0.20

# A window shorter than this is not the student's habit yet.
MIN_GAMES = 10
# ...and neither is a window with too few timed moves in it. The thinnest real
# 10-game window in the cohort held 241 timed moves, so this floor never
# blocks a genuine student; it exists to reject a part-loaded window.
MIN_TIMED_MOVES = 150

# Above this the student is not merely fast, they are the fastest kind of
# player in the cohort. The measured gap: the top student sits at 58.4% and
# the next at 39.2%, so the edge falls in open space, not through a cluster.
VERY_FAST = 0.45

# Only then does the card mention mistakes at all -- design note 4.
FAST_MISTAKE_SHARE = 0.40
# ...and only when there were enough mistakes for the share to mean anything.
MIN_MISTAKES = 15

# Plain words only. Short sentences, one idea each, no digit and no percent.
# test_no_digit_ever_reaches_the_student keeps it that way for whoever writes
# the next line.
_OPENERS = {
    "fast": "You move fast. In your games you often play before you have looked.",
    "very_fast": "You move very fast. In most games you play before you have looked.",
}
# The same closing line whatever the band, like the punish-rate line: the
# habit is the message, the band only warms the opening.
_HABIT = "Before you move, stop once and ask what just changed."
# Said only when the games carry it.
_MISTAKES = "Many of your mistakes come from those quick moves."


def band_for(rate: float) -> str:
    """Which kind of fast this is."""
    return "very_fast" if rate > VERY_FAST else "fast"


def shows_card(rate: Optional[float], *, showing: bool) -> bool:
    """Mohit's two-line bar.

    `showing` is whether the student currently has the card. A student who
    does not have it needs to be above SHOW_AT to get it; a student who has it
    keeps it until they fall below KEEP_UNTIL.
    """
    if rate is None:
        return False
    return rate >= KEEP_UNTIL if showing else rate >= SHOW_AT


def trait_counts(observations: Iterable[Mapping[str, Any]]) -> Dict[str, int]:
    """The extras the card needs that `behavioural_stats` does not return.

    The rate itself comes from `behavioural_stats`; this only counts how many
    of the student's mistakes were played fast, so the card can decide whether
    it has earned the right to mention mistakes.
    """
    timed = mistakes = fast_mistakes = 0
    games = set()
    for obs in observations or []:
        secs = obs.get("time_spent_seconds")
        if not (isinstance(secs, (int, float)) and secs > 0):
            continue
        timed += 1
        if obs.get("game_id"):
            games.add(obs["game_id"])
        cp = obs.get("cp_loss")
        if isinstance(cp, (int, float)) and cp >= MISTAKE_CP:
            mistakes += 1
            if secs <= IMPULSE_SECONDS:
                fast_mistakes += 1
    return {
        "timed_moves": timed,
        "mistakes": mistakes,
        "fast_mistakes": fast_mistakes,
        "games": len(games),
    }


def fast_moves(observations: Iterable[Mapping[str, Any]], limit: int = 12
               ) -> List[Dict[str, Any]]:
    """The moves behind the claim, so "Show me the moves" can prove it.

    Mistakes first -- those are the ones worth looking at -- then the rest,
    so the student always sees the strongest evidence for the claim.
    """
    fast = []
    for obs in observations or []:
        secs = obs.get("time_spent_seconds")
        if not (isinstance(secs, (int, float)) and 0 < secs <= IMPULSE_SECONDS):
            continue
        cp = obs.get("cp_loss")
        fast.append({
            "game_id": obs.get("game_id"),
            "ply": obs.get("ply"),
            "move_number": obs.get("move_number"),
            "move_san": obs.get("move_san"),
            "fen_before": obs.get("fen_before"),
            "seconds": round(float(secs), 1),
            "was_mistake": bool(isinstance(cp, (int, float)) and cp >= MISTAKE_CP),
        })
    fast.sort(key=lambda m: (not m["was_mistake"], m["seconds"]))
    return fast[:limit]


def trait_card(rate: Optional[float], counts: Mapping[str, Any], *,
               showing: bool = False) -> Optional[Dict[str, Any]]:
    """The card, or None when the games do not prove it.

    None is a supported answer and the common one. Nothing here pads: a
    student whose games say nothing gets no card, not a softer card.

    `rate` is `behavioural_stats(...)["impulse_rate"]`; `counts` is
    `trait_counts(...)` over the same observations.
    """
    if int(counts.get("games") or 0) < MIN_GAMES:
        return None
    if int(counts.get("timed_moves") or 0) < MIN_TIMED_MOVES:
        return None
    if not shows_card(rate, showing=showing):
        return None

    band = band_for(float(rate))
    lines = [_OPENERS[band]]

    mistakes = int(counts.get("mistakes") or 0)
    fast_mistakes = int(counts.get("fast_mistakes") or 0)
    share = (fast_mistakes / float(mistakes)) if mistakes else None
    if mistakes >= MIN_MISTAKES and share is not None and share >= FAST_MISTAKE_SHARE:
        lines.append(_MISTAKES)
    lines.append(_HABIT)

    return {
        "trait": TRAIT,
        "topic_key": TOPIC_KEY,
        "band": band,
        "headline": "What I noticed",
        "lines": lines,
        "text": " ".join(lines),
        # Internal only. Never rendered -- design note 1.
        "rate": float(rate),
        "timed_moves": int(counts.get("timed_moves") or 0),
        "mistake_share": share,
    }


# --------------------------------------------------------------------------
# Reading and writing
# --------------------------------------------------------------------------
#: Games the card is measured over. Mohit's window, and the one the stability
#: check in the scope doc was run on.
CARD_GAMES = 10
#: Enough of the student's newest games to still have CARD_GAMES after the
#: variant and duplicate filters take their share.
_FETCH_GAMES = CARD_GAMES + 8

_GAME_FIELDS = {"_id": 0, "game_id": 1, "played_at_utc": 1, "played_at": 1,
                "analyzed_at": 1, "variant": 1, "platform": 1}
_MOVE_FIELDS = {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1,
                "move_san": 1, "fen_before": 1, "phase": 1,
                "time_spent_seconds": 1, "cp_loss": 1, "eval_before": 1}

#: Why the card is not on screen. `dismissed` is the student's own "That's not
#: me" and outranks the games.
DISMISSED = "dismissed"


def state_of_topic(doc: Optional[Mapping[str, Any]]) -> Dict[str, bool]:
    """Whether the card is currently shown, and whether it was waved away.

    Read from the events the topic already stores, so there is no second
    record of the same thing to fall out of step.
    """
    showing = dismissed = False
    for ev in (doc or {}).get("events") or []:
        kind = ev.get("type")
        if kind == "presented":
            showing = True
        elif kind == DISMISSED:
            dismissed = True
            showing = False
    return {"showing": showing, "dismissed": dismissed}


async def _recent_rows(db, user_id: str) -> List[Dict[str, Any]]:
    """The student's newest analysed standard games, as move observations.

    games -> move_observations by game id. Never `game_analyses`: those
    documents run to hundreds of kilobytes and must not be scanned on a
    request.
    """
    from services.player_coach_file import dedupe_games
    from services.standard_chess import without_variants

    found = await db.games.find({"user_id": user_id, "is_analyzed": True},
                                _GAME_FIELDS) \
        .sort("analyzed_at", -1).limit(_FETCH_GAMES).to_list(None)
    games = list(dedupe_games(without_variants(found)))[:CARD_GAMES]
    ids = [g["game_id"] for g in games if g.get("game_id")]
    if not ids:
        return []
    return await db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": ids}}, _MOVE_FIELDS).to_list(None)


async def card_for(db, user_id: str, *, surface: str = "my_coach",
                   store: bool = True) -> Optional[Dict[str, Any]]:
    """The card for this student right now, or None.

    `store=False` for a view-as read, so looking at a student's page does not
    write "the coach said this to them".
    """
    from services import coaching_relationship as rel
    from services.behavioural_stats import behavioural_stats

    if db is None:
        return None

    doc = await db[rel.COLLECTION].find_one(
        {"user_id": user_id, "topic_key": TOPIC_KEY},
        {"_id": 0, "events": {"$slice": -50}})
    state = state_of_topic(doc)
    if state["dismissed"]:
        return None

    rows = await _recent_rows(db, user_id)
    if not rows:
        return None
    card = trait_card(behavioural_stats(rows)["impulse_rate"],
                      trait_counts(rows), showing=state["showing"])
    if card is None:
        return None

    card["moves"] = fast_moves(rows)
    if not card["moves"]:
        # The claim has to be checkable. Without the moves behind it, it is
        # not a card, whatever the rate says.
        return None
    if store and not state["showing"]:
        await rel.record(db, user_id, TOPIC_KEY, "presented", surface)
    return card


async def not_me(db, user_id: str, *, surface: str = "my_coach") -> None:
    """The student says it is not them. The card goes, and the disagreement
    is kept -- the scope counts these, because too many means the bar is in
    the wrong place."""
    from services import coaching_relationship as rel

    await rel.record(db, user_id, TOPIC_KEY, DISMISSED, surface)
