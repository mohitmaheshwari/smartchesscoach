"""Three fixes from the S11 day 4-5 journey check (FOUNDATION/m9/9G).

1. "Last time's attack on your king" went on moves where the opponent's threat
   was not at the king at all -- G-S11-25 m29, where the threat was Qxa3
   winning a loose bishop, and G-S11-09 m18, which was the student's OWN
   missed mate. The subtype is now board-checked, at the classifier and again
   at read time on the plan step, so rows stored before v28 are covered too.
2. "Your winning position was gone" on a game whose best stored score was
   -0.02. `decisive` never meant "was winning"; `was_winning` does.
3. The trap school wrote nothing at all, so a trap already taught came back as
   if it were new. Opening and finishing a trap now reach coaching_topics.

Every position here was checked on a real board, not by eye, and every
"it must not fire" case is paired with one that still must.
"""
from datetime import datetime, timezone

import chess
import pytest

import services.cognitive_gap_subtypes as cgs
from services import coach_plan_service as cp
from services import coaching_relationship as cr
from services import daily_plan as dp
from services import game_story_plan as gsp
from services.move_observation_deriver import SCHEMA_VERSION, _deriver_identity_json

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)

# White has castled, a LOOSE bishop on a3 (0 defenders, attacked from a6 and
# d3), and four squares inside the distance-2 ring round g1 are attacked by
# Black. The real threat is Qxa3 -- Black has no check and no capture in the
# king's own ring. This is G-S11-25 m29's shape.
THREAT_ELSEWHERE = "6k1/5ppp/q7/8/8/B2r4/5PPP/4R1K1 w - - 0 29"
QUIET = "h2h3"

# The same frame with the threat where the label says it is: after Ng5 Black
# has Qh2+, Qh1+ and Qxf2+.
REAL_KING_ATTACK = "r5k1/5ppp/8/8/7q/5N2/5PP1/R4RK1 w - - 0 24"
QUIET_KING_ATTACK = "f3g5"


def _mv(fen, uci, san, *, move_number=29, cp_loss=300, line=None):
    row = {"fen_before": fen, "move": san, "move_uci": uci,
           "move_number": move_number, "eval_before": 50, "eval_after": -250,
           "cp_loss": cp_loss, "is_opponent_move": False}
    if line is not None:
        # The stored engine line after the played move. Since 17 Dec the label
        # needs its first reply to go at the king (king_threat_is_real).
        row["pv_after_played"] = line
    return row


# ----------------------------------------------------- the threat test itself

def test_it_sees_a_check():
    board = chess.Board(REAL_KING_ATTACK)
    board.push(chess.Move.from_uci(QUIET_KING_ATTACK))
    assert cgs.threatens_the_king(board, chess.WHITE)


def test_it_sees_a_capture_in_the_kings_own_ring():
    # Black rook on g2 can take the f2 pawn, one square from the king on g1,
    # and has no check: the capture alone has to be enough.
    board = chess.Board("6k1/7p/8/8/8/8/5Pr1/6K1 b - - 0 1")
    assert any(board.is_capture(m) for m in board.legal_moves)
    assert cgs.threatens_the_king(board, chess.WHITE)


def test_a_capture_far_from_the_king_is_not_an_attack_on_it():
    board = chess.Board(THREAT_ELSEWHERE)
    board.push(chess.Move.from_uci(QUIET))
    assert not cgs.threatens_the_king(board, chess.WHITE), (
        "Qxa3 wins a bishop on the other side of the board; it is not an "
        "attack on the king"
    )


def test_a_side_with_no_king_on_the_board_is_not_attacked():
    assert not cgs.threatens_the_king(chess.Board("8/8/8/8/8/8/8/6k1 w - - 0 1"),
                                      chess.WHITE)


# ------------------------------------------------- the classifier (stored tag)

def test_a_threat_that_is_not_at_the_king_is_not_filed_under_king_safety():
    assert cgs.classify_king_safety(_mv(THREAT_ELSEWHERE, QUIET, "h3"), None, None) \
        == (None, None)


def test_the_threat_test_is_the_only_thing_stopping_it(monkeypatch):
    """Proves the case above is not passing for some unrelated reason.

    With the new test defeated and nothing else changed, every older gate --
    the eval floor, the quiet-move test, cp_loss, the distance-2 count, the
    "they did defend" escape -- still passes and the label fires. So the
    position is a true pre-fix fire, and the threat test is what stops it.
    """
    monkeypatch.setattr(cgs, "king_threat_is_real", lambda *a, **k: True)
    assert cgs.classify_king_safety(_mv(THREAT_ELSEWHERE, QUIET, "h3"), None, None) \
        == ("ignored_king_attack", "critical")


def test_a_real_attack_on_the_king_still_fires():
    subtype, severity = cgs.classify_king_safety(
        _mv(REAL_KING_ATTACK, QUIET_KING_ATTACK, "Ng5", move_number=24, cp_loss=260,
            line=["Qh2+", "Kf1", "Qh1+"]),
        None, None)
    assert (subtype, severity) == ("ignored_king_attack", "critical"), (
        "tightening the label must not silence it"
    )


def test_the_deriver_identity_names_the_subtype_classifiers():
    """The v24 trap again: this module decides the subtype stored on the row,
    so a change here must move the identity or no re-derive is signalled."""
    assert "cognitive_gap_subtypes" in _deriver_identity_json()
    assert SCHEMA_VERSION >= 28


# --------------------------------------------- the plan step (read time)

class _FlatEngine:
    """Every legal move scored the same, so `grade_all_moves` returns them all
    and nothing in the moment depends on a real search."""

    def analyse(self, board, limit, multipv=1):
        return [{"pv": [m], "score": chess.engine.PovScore(chess.engine.Cp(10), chess.WHITE)}
                for m in board.legal_moves]


def _obs(fen, uci):
    return {"game_id": "g1", "ply": 57, "move_uci": uci, "fen_before": fen,
            "missed_pattern": "king_safety", "subtype": "ignored_king_attack"}


def _skip_unless_the_step_is_authorised(fen, uci):
    if cp.quality_id(_obs(fen, uci)) != "gap:king_safety:ignored_king_attack":
        pytest.skip("the king_attack step is not authorised for PLAN here")


def test_the_step_is_not_built_when_nothing_is_hitting_the_king():
    """Covers every row stored before v28, which the re-derive has not reached:
    the step asks "is anything hitting my king?" and here nothing is."""
    _skip_unless_the_step_is_authorised(THREAT_ELSEWHERE, QUIET)
    assert cp.build_moment(_obs(THREAT_ELSEWHERE, QUIET), {"pgn": ""}, _FlatEngine()) is None


def test_the_step_is_still_built_on_a_real_king_attack():
    _skip_unless_the_step_is_authorised(REAL_KING_ATTACK, QUIET_KING_ATTACK)
    m = cp.build_moment(_obs(REAL_KING_ATTACK, QUIET_KING_ATTACK), {"pgn": ""}, _FlatEngine())
    assert m is not None and m["kind"] == "king_attack"
    assert m["test"]["king"] == "g1"


# ------------------------------------------------------- the "winning" claim

def test_a_game_that_was_never_winning_is_not_told_it_lost_a_win():
    e = {"kind": "your_mistake", "san": "Kf6", "decisive": True, "was_winning": False}
    assert gsp.event_text(e, {}) == "Kf6 was a mistake."


def test_a_win_really_thrown_away_still_says_so():
    # The scores are what the rule reads now. When this test was written
    # `was_winning` alone decided it; winning-gone-truth replaced that with the
    # stored eval pair (winning before, no longer clearly better after), so a
    # row with no score no longer earns the sentence. The claim under test is
    # unchanged: a win really thrown away still says so.
    e = {"kind": "your_mistake", "san": "Kf6", "decisive": True, "was_winning": True,
         "eval_before": 420, "eval_after": -60}
    assert gsp.event_text(e, {}) == "Kf6 was a mistake, and your winning position was gone."


def test_decisive_alone_does_not_mean_he_was_winning():
    """The reason the caption was wrong: balanced -> losing sets `decisive`
    too, so a level game read as a thrown-away win."""
    from services.severity import classify_severity_practical
    r = classify_severity_practical(300, mover_is_user=True, mover_is_white=True,
                                    eval_before_cp=-2, eval_after_cp=-300)
    assert r.decisiveness_changed is True
    assert r.state_before == "balanced"


def _real_ledger(eval_before: int, eval_after: int):
    """A whole game through the real builder, with one mistake on move 4.

    Not a hand-written event: the point of the bug was that the ledger and the
    caption disagreed about what `decisive` meant, so the test has to go
    through both of them.
    """
    from services.game_ledger import build_ledger

    board = chess.Board()
    played = [("e4", 0, 20, 20), ("e5", 0, 20, 20), ("Nf3", 0, 20, 20), ("Nc6", 0, 20, 20),
              ("Bc4", 0, 30, 30), ("Nf6", 0, 30, 30),
              ("Ng5", 360, eval_before, eval_after), ("d5", 0, eval_after, eval_after)]
    moves = []
    for san, loss, before, after in played:
        moves.append({"move_number": board.fullmove_number, "move": san, "cp_loss": loss,
                      "eval_before": before, "eval_after": after,
                      "is_opponent_move": board.turn == chess.BLACK,
                      "fen_before": board.fen()})
        board.push_san(san)
    return build_ledger(move_evaluations=moves, observations=[], user_color="white",
                        outcome="loss", termination=None, opening_name=None,
                        opening_deviation=None, phase_exit_move=None)


def _story_text(ledger) -> str:
    return " ".join(line.get("text") or ""
                    for chapter in gsp.plan_story(ledger)["chapters"]
                    for line in chapter["lines"])


def test_the_whole_pipeline_keeps_quiet_about_a_win_that_never_existed():
    """G-S11-01's shape: decisive is True, the player was never winning."""
    ledger = _real_ledger(30, -400)
    mistakes = [e for e in ledger["events"] if e.get("kind") == "your_mistake"]
    assert mistakes, "the fixture must really produce a mistake event"
    assert mistakes[0]["decisive"] is True
    assert mistakes[0]["was_winning"] is False
    text = _story_text(ledger)
    assert "Ng5 was a mistake." in text
    assert "winning position was gone" not in text


def test_the_whole_pipeline_still_names_a_win_that_was_thrown_away():
    ledger = _real_ledger(500, -100)
    mistakes = [e for e in ledger["events"] if e.get("kind") == "your_mistake"]
    assert mistakes and mistakes[0]["was_winning"] is True
    assert "Ng5 was a mistake, and your winning position was gone." in _story_text(ledger)


# ------------------------------------------------------------ trap memory

class _FakeCollection:
    def __init__(self):
        self.docs = {}

    async def find_one(self, query, projection=None):
        doc = self.docs.get((query["user_id"], query["topic_key"]))
        return dict(doc) if doc else None

    async def update_one(self, query, update, upsert=False):
        key = (query["user_id"], query["topic_key"])
        doc = self.docs.get(key)
        if doc is None:
            assert upsert
            doc = dict(update.get("$setOnInsert") or {})
            self.docs[key] = doc
        for k, v in (update.get("$set") or {}).items():
            doc[k] = v
        for k, v in (update.get("$push") or {}).items():
            doc.setdefault(k, []).extend(v["$each"])
        for k, v in (update.get("$addToSet") or {}).items():
            items = v["$each"] if isinstance(v, dict) and "$each" in v else [v]
            for it in items:
                if it not in doc.setdefault(k, []):
                    doc[k].append(it)


class _FakeDB(dict):
    def __getitem__(self, name):
        return self.setdefault(name, _FakeCollection())


SLUG = "petrov-defense-1"
TOPIC = "lesson:trap:petrov-defense-1"


def test_a_trap_gets_a_topic_key_the_store_accepts():
    assert cr.trap_topic(SLUG) == TOPIC
    assert cr.valid_topic(TOPIC), "a hyphenated slug must still be a legal topic key"
    assert cr.trap_topic("") is None and cr.trap_topic(None) is None


@pytest.mark.asyncio
async def test_opening_a_trap_introduces_it_and_finishing_it_is_practice_with_help():
    db = _FakeDB()
    await cr.trap_opened(db, "u1", SLUG, now=NOW)
    await cr.trap_finished(db, "u1", SLUG, now=NOW)
    doc = db[cr.COLLECTION].docs[("u1", TOPIC)]
    assert [e["type"] for e in doc["events"]] == ["introduced", "practised_with_help"]
    assert {e["surface"] for e in doc["events"]} == {"trap_school"}


@pytest.mark.asyncio
async def test_reading_the_page_again_does_not_teach_the_trap_twice():
    db = _FakeDB()
    for _ in range(3):
        await cr.trap_opened(db, "u1", SLUG, now=NOW)
        await cr.trap_finished(db, "u1", SLUG, now=NOW)
    assert len(db[cr.COLLECTION].docs[("u1", TOPIC)]["events"]) == 2


@pytest.mark.asyncio
async def test_turning_the_pages_is_never_evidence_he_knows_it_alone():
    """The page shows every move with its explanation. If this wrote
    shown_independently, `proves_knowing` would read a page-turn as proof."""
    db = _FakeDB()
    await cr.trap_finished(db, "u1", SLUG, now=NOW)
    events = db[cr.COLLECTION].docs[("u1", TOPIC)]["events"]
    assert not any(cr.proves_knowing(e) for e in events)


@pytest.mark.asyncio
async def test_the_trap_lands_on_the_lesson_ladder_not_beside_it():
    """Linked as a lesson, so the practice game started from the trap page
    finds this same topic instead of opening a second one."""
    db = _FakeDB()
    await cr.trap_opened(db, "u1", SLUG, now=NOW)
    doc = db[cr.COLLECTION].docs[("u1", TOPIC)]
    assert {"kind": "lesson", "id": "trap:petrov-defense-1"} in doc["links"]
    assert await cr._topic_for_lesson(_LinkDB(doc), "u1", "trap:petrov-defense-1") == TOPIC


class _LinkDB(dict):
    """find_one by `links`, which the fake collection above does not index."""

    def __init__(self, doc):
        self.doc = doc

    def __getitem__(self, name):
        return self

    async def find_one(self, query, projection=None):
        want = query.get("links")
        return {"topic_key": TOPIC} if want in (self.doc.get("links") or []) else None


# ------------------------------------- the card link WELCOME left unchecked

def test_a_trap_the_student_finished_stays_off_tomorrows_card():
    """WELCOME could not confirm this. The D2/D5 repeat was the replay never
    posting a tick, so the card itself has to be shown to work."""
    traps = {"could_set": [{"key": "petrov-defense#1", "name": "Petroff trap",
                            "school_url": f"/learn/traps/{SLUG}"}]}
    assert dp.trap_candidates(traps, set()), "it is offered while it is not done"
    history = [{"tasks": [{"id": "trap:petrov-defense#1", "slot": "new",
                           "done_at": NOW}]}]
    done = dp.done_new_ids(history)
    assert "trap:petrov-defense#1" in done
    assert dp.trap_candidates(traps, done) == [], "and gone once it is"
