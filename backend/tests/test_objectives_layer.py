"""Step 9C phase 1a: up to five objectives above the picker, with no visible change.

Scope: chessguru_tasks/FOUNDATION/m9/9C_scope.md (phase 1 signed by Mohit 17 Dec;
split into 1a / 1b by the coordinator the same day). What these tests hold:
  - the lead every page shows is exactly what it was (active_objective);
  - an objective is written only through write_objective, which refuses an
    AI reading that claims "seen", a "seen" with no game move, a failed chess
    claim, a piece move no claim plays, and a score in the words;
  - answers move only a `does_not_know` objective, only when answered alone,
    only on the objective's own decide rule, and a retry is not a new vote;
  - games (the watchlist's own verdicts) move only noticing / applying ones;
  - Retain can reopen a focus marked completed when games came after it.
"""
from datetime import timedelta

import pytest

from services import answer_memory as am
from services import coaching_objective as co
from services import coaching_relationship as cr
from tests.test_coaching_relationship_read import T0, UID, _DB

FEN = "4k3/8/8/8/8/2N5/8/4K3 w - - 0 1"                 # Nd5 is legal; Nd6 is not
LEARN = "lesson:theme:fork"
NOTICE = "need:looks_at_checks_first"


async def _write(db, topic=LEARN, **kw):
    args = dict(strand="learn", status="suspected", kind="does_not_know",
                words={"title": "Spotting a fork", "what_to_do": "Look for one piece that hits two."},
                proposed_by="coach_pass",
                investigate=[{"ref": {"kind": "puzzle", "id": "p1"}, "if_right": "drop", "if_wrong": "confirm"},
                             {"ref": {"kind": "puzzle", "id": "p2"}, "if_right": "drop", "if_wrong": "confirm"}],
                decide={"confirm_at": 2, "drop_at": 2}, now=T0)
    args.update(kw)
    return await co.write_objective(db, UID, topic, **args)


# ---------------------------------------------------------------------------
# The event vocabulary
# ---------------------------------------------------------------------------
def test_an_event_with_a_ref_is_still_written():
    """make_event's ref block once shadowed the new `kind` code: every event
    with a ref then failed as a bad objective kind."""
    ev = cr.make_event("seen", T0, "home", ref={"kind": "game_move", "id": "g1:12"})
    assert ev["ref"] == {"kind": "game_move", "id": "g1:12"} and "kind" not in ev
    ev = cr.make_event("objective_seen", T0, "objectives", strand="learn", kind="does_not_know",
                       ref={"kind": "puzzle", "id": "p1"})
    assert (ev["strand"], ev["kind"], ev["ref"]["kind"]) == ("learn", "does_not_know", "puzzle")


def test_codes_outside_the_vocabulary_are_refused():
    with pytest.raises(ValueError):
        cr.make_event("objective_seen", T0, "objectives", strand="study")
    with pytest.raises(ValueError):
        cr.make_event("objective_seen", T0, "objectives", kind="lazy")
    assert cr.valid_topic("need:looks_at_checks_first") and not cr.valid_topic("need:Free text!")


def test_objective_events_change_no_topic_state():
    assert not ({"objective_suspected", "objective_seen", "objective_dropped", "objective_lead"}
                & set(cr.STATE_EVENTS))


# ---------------------------------------------------------------------------
# The lead is unchanged
# ---------------------------------------------------------------------------
FOCI = [
    None,
    {"topic_key": "piece_safety", "started_at": T0},
    {"topic_key": "time_management", "started_at": T0},
    {"topic_key": "missed_tactic", "instruction_text": "Check every capture first.", "started_at": T0},
]
FILES = [None, {"habit": {}}, {"habit": {"rule": "Before you move, look at what his last move attacks.",
                                         "practice_key": "piece_safety"}}]


@pytest.mark.asyncio
@pytest.mark.parametrize("focus", FOCI)
@pytest.mark.parametrize("game_read", FILES)
async def test_active_objective_is_exactly_the_old_answer(monkeypatch, focus, game_read):
    async def bundle(db, user_id):
        return focus

    async def student(db, user_id):
        return game_read

    monkeypatch.setattr("services.focus_bridge.get_active_focus_bundle", bundle)
    monkeypatch.setattr("services.player_coach_file.read_student", student)
    db = _DB()
    old = None if focus is None and game_read is None else co.resolve_objective(focus, game_read)
    assert await co.active_objective(db, UID) == old
    both = await co.objectives(db, UID)
    assert both["lead"] == old
    # With nothing written, only Repair holds anything, and it is the lead.
    rest = {s: o for s, o in both["strands"].items() if s != "repair"}
    assert rest == {s: None for s in rest}
    assert (both["strands"]["repair"] or {}).get("topic_key") == (old or {}).get("topic_key")


# ---------------------------------------------------------------------------
# The one writer refuses
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("kw, why", [
    ({"proposed_by": "ai_reading", "status": "seen",
      "evidence": [{"kind": "game_move", "id": "g1:12"}]}, "AI reading"),
    ({"status": "seen", "evidence": [{"kind": "puzzle", "id": "p9"}]}, "game move"),
    ({"kind": None}, "kind"),
    ({"strand": "study"}, "strand"),
    ({"words": {"title": "Spotting a fork", "why": "You lost about 300 cp there."}}, "score"),
    ({"words": {"title": "Spotting a fork", "why": "You were -2.5 after that."}}, "score"),
    ({"words": {"title": "Spotting a fork", "what_to_do": "Play Nd5+ next time."}}, "no checked claim"),
    ({"words": {"title": "Spotting a fork", "what_to_do": "Play Nd5+ next time."},
      "claims": [{"type": "legal", "fen": FEN, "move": "Nd6"}]}, "claim failed"),
    ({"claims": [{"type": "engine_best", "fen": FEN, "move": "Nd5"}]}, "claim failed"),
    ({"investigate": [{"ref": {"kind": "puzzle", "id": "p1"}, "if_right": "maybe"}]}, "confirm, drop"),
    ({"decide": {"confirm_at": 0, "drop_at": 2}}, "whole number"),
])
async def test_the_writer_refuses_and_writes_nothing(kw, why):
    db = _DB()
    with pytest.raises(co.ObjectiveRefused, match=why):
        await _write(db, **kw)
    assert db.coaching_topics.docs == []


@pytest.mark.asyncio
async def test_a_piece_move_a_claim_plays_is_written():
    db = _DB()
    obj = await _write(db, words={"title": "Spotting a fork", "what_to_do": "Play Nd5 next time."},
                       claims=[{"type": "legal", "fen": FEN, "move": "Nd5"}])
    assert obj["what_to_do"] == "Play Nd5 next time." and obj["status"] == "suspected"
    doc = db.coaching_topics.docs[0]
    assert doc["objective_plan"]["claims_checked"] == 1
    assert doc["objective_plan"]["investigate_ids"] == ["p1", "p2"]


@pytest.mark.asyncio
async def test_writing_the_same_status_again_adds_no_event():
    db = _DB()
    await _write(db)
    await _write(db, words={"title": "Spotting a fork", "why": "Twice this month."})
    doc = db.coaching_topics.docs[0]
    assert [e["type"] for e in doc["events"]] == ["objective_suspected"]
    assert doc["objective_words"]["why"] == "Twice this month."


# ---------------------------------------------------------------------------
# Reading the strands
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_strand_holds_seen_before_suspected_and_never_dropped():
    db = _DB()
    await _write(db, "lesson:theme:fork")
    await _write(db, "lesson:theme:pin", status="seen", words={"title": "Pins"},
                 evidence=[{"kind": "game_move", "id": "g1:12"}], now=T0 - timedelta(days=3))
    await _write(db, "lesson:theme:skewer", words={"title": "Skewers"}, now=T0 + timedelta(days=1))
    await cr.record(db, UID, "lesson:theme:skewer", "objective_dropped", "objectives",
                    now=T0 + timedelta(days=2), strand="learn", kind="does_not_know")
    strands = co.objectives_from(None, db.coaching_topics.docs)["strands"]
    assert strands["learn"]["topic_key"] == "lesson:theme:pin"
    assert strands["repair"] is None


def test_a_completed_focus_with_games_after_it_is_retain():
    done = {"topic_key": "time_management", "closed_at": "2026-10-01T00:00:00"}
    lead = {"topic_key": "piece_safety", "title": "Keeping pieces safe", "chosen_from": "focus_topic"}
    got = co.objectives_from(lead, [], [(done, 40)])["strands"]
    assert got["retain"]["topic_key"] == "time_management"
    assert (got["retain"]["status"], got["retain"]["kind"]) == ("suspected", "does_not_apply")
    assert got["repair"]["topic_key"] == "piece_safety"
    assert co.objectives_from(lead, [], [(done, 0)])["strands"]["retain"] is None


@pytest.mark.asyncio
async def test_retain_counts_only_games_played_after_the_focus_closed(monkeypatch):
    async def nothing(db, user_id):
        return None
    monkeypatch.setattr("services.focus_bridge.get_active_focus_bundle", nothing)
    monkeypatch.setattr("services.player_coach_file.read_student", nothing)
    db = _DB()
    db.user_active_focus.docs.append({"user_id": UID, "status": "completed", "topic_key": "king_safety",
                                      "closed_at": "2026-11-01T00:00:00"})
    db.games.docs.extend({"user_id": UID, "played_at_utc": T0 - timedelta(days=d)} for d in (1, 2, 60))
    retain = (await co.objectives(db, UID))["strands"]["retain"]
    assert retain["topic_key"] == "king_safety" and retain["completed_focus"]["games_after"] == 2


# ---------------------------------------------------------------------------
# Answers move "does not know" only, alone only, on the objective's own rule
# ---------------------------------------------------------------------------
async def _answer(db, item, correct, help_state="none", topic=LEARN, hours=1):
    await am.record_answer(db, UID, topic, item_id=item, correct=correct, help_state=help_state,
                           surface=am.FIND_SURFACE, ref_kind="solve_attempt",
                           now=T0 + timedelta(hours=hours))


def _status(db, topic=LEARN):
    doc = next(d for d in db.coaching_topics.docs if d["topic_key"] == topic)
    return co.objective_status(doc["events"])


@pytest.mark.asyncio
async def test_two_alone_misses_make_it_seen():
    db = _DB()
    await _write(db)
    await _answer(db, "p1", False)
    assert _status(db) == "suspected"
    await _answer(db, "p2", False, hours=2)
    assert _status(db) == "seen"


@pytest.mark.asyncio
async def test_two_alone_solves_drop_it_and_it_leaves_the_strand():
    db = _DB()
    await _write(db)
    await _answer(db, "p1", True)
    await _answer(db, "p2", True, hours=2)
    assert _status(db) == "dropped"
    assert co.objectives_from(None, db.coaching_topics.docs)["strands"]["learn"] is None


@pytest.mark.asyncio
async def test_helped_answers_and_retries_move_nothing():
    db = _DB()
    await _write(db)
    await _answer(db, "p1", False, help_state="hint")
    await _answer(db, "p2", False, help_state="coach_game", hours=2)
    await _answer(db, "p1", False, hours=3)
    await _answer(db, "p1", False, hours=4)          # the same item again: not a fresh vote
    assert _status(db) == "suspected"
    votes = db.coaching_topics.docs[0]["objective_plan"]["votes"]
    assert [v["item"] for v in votes] == ["p1"]


@pytest.mark.asyncio
async def test_with_no_decide_rule_answers_never_move_it():
    db = _DB()
    await _write(db, decide=None)
    for i, item in enumerate(("p1", "p2")):
        await _answer(db, item, False, hours=i + 1)
    assert _status(db) == "suspected"


@pytest.mark.asyncio
async def test_a_puzzle_never_moves_a_noticing_objective():
    """S01 (m1/profiles/S01.md:21): finds forks 6 of 7 when asked, misses 7 in
    games. Being able to solve it when told says nothing about noticing it."""
    db = _DB()
    await _write(db, NOTICE, strand="apply", kind="does_not_notice", words={"title": "Looking at checks"})
    for i in range(7):
        await _answer(db, "p1" if i == 0 else "p2", True, topic=NOTICE, hours=i + 1)
    assert _status(db, NOTICE) == "suspected"


@pytest.mark.asyncio
async def test_a_failed_vote_never_loses_the_answer(monkeypatch):
    async def broken(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(co, "answer_voted", broken)
    db = _DB()
    written = await am.record_answer(db, UID, LEARN, item_id="p1", correct=True, help_state="none",
                                     surface=am.FIND_SURFACE, ref_kind="solve_attempt", now=T0)
    assert written


# ---------------------------------------------------------------------------
# Games move noticing / applying, on the watchlist's own verdicts
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("verdict, after", [("repeated", "seen"), ("resolved", "dropped"),
                                            ("mixed", "suspected"), ("no_chance", "suspected")])
async def test_watch_verdicts_move_a_noticing_objective(verdict, after):
    db = _DB()
    await _write(db, "piece_safety", strand="repair", kind="does_not_notice", words={"title": "Safe pieces"})
    await co.games_voted(db, UID, "piece_safety", {"verdict": verdict}, T0 + timedelta(days=1))
    assert _status(db, "piece_safety") == after


@pytest.mark.asyncio
async def test_watch_verdicts_never_move_a_knowing_objective():
    db = _DB()
    await _write(db, "missed_tactic", strand="repair", words={"title": "Tactics"})
    assert await co.games_voted(db, UID, "missed_tactic", {"verdict": "repeated"}, T0) is None
    assert _status(db, "missed_tactic") == "suspected"


# ---------------------------------------------------------------------------
# Words that claim chess need a board claim; verdicts are refused
# ---------------------------------------------------------------------------
TAKE_FEN = "4k3/8/8/3q4/8/2N5/8/4K3 w - - 0 1"         # Nxd5 takes the queen


@pytest.mark.parametrize("why, claims, ok", [
    ("Nxd5 wins the queen.", [{"type": "captures", "fen": TAKE_FEN, "move": "Nxd5", "piece": "queen"}], True),
    ("That knight move wins the queen.", [], False),
    ("Then it is mate.", [], False),
    ("White is clearly winning here.", [], False),
    ("You won this game on time.", [], True),           # a result, not a judgement of a position
])
def test_chess_words_need_a_claim(why, claims, ok):
    kw = dict(strand="learn", status="suspected", kind="does_not_know", proposed_by="coach_pass",
              words={"title": "Spotting a fork", "why": why}, claims=claims)
    if ok:
        co.check_objective(LEARN, **kw)
    else:
        with pytest.raises(co.ObjectiveRefused):
            co.check_objective(LEARN, **kw)


@pytest.mark.asyncio
async def test_an_objective_with_no_checking_items_says_not_built():
    db = _DB()
    obj = await _write(db, NOTICE, strand="learn", kind="other", investigate=(), decide=None,
                       words={"title": "Reading the clock", "what_to_do": "A one-screen clock drill would teach it."})
    assert obj["taught_by"] == "not_built"
    assert (await _write(db))["taught_by"] == "checking_items"


# ---------------------------------------------------------------------------
# The loader
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("url", ["mongodb://203.0.113.5:27017", "mongodb://127.0.0.1:27018",
                                 "mongodb://127.0.0.1:27027", "mongodb://u:p@127.0.0.1:27031",
                                 "mongodb+srv://cluster.example"])
def test_the_loader_writes_only_to_a_local_throwaway(url):
    from scripts import load_coach_pass_objectives as loader
    with pytest.raises(SystemExit):
        loader.safe_target(url)
    loader.safe_target("mongodb://127.0.0.1:27031")


@pytest.mark.asyncio
async def test_the_loader_dry_run_refuses_what_the_writer_refuses(tmp_path, capsys):
    import json
    from scripts import load_coach_pass_objectives as loader
    bad = {"topic_key": LEARN, "strand": "learn", "status": "seen", "kind": "does_not_know",
           "words": {"title": "Forks"}, "evidence": [{"kind": "puzzle", "id": "p1"}]}
    good = {"topic_key": "lesson:theme:pin", "strand": "learn", "status": "suspected",
            "kind": "does_not_know", "words": {"title": "Pins"}}
    f = tmp_path / "objectives.json"
    f.write_text(json.dumps({"students": {"S01": [bad, good]}}), encoding="utf-8")
    assert await loader.main([str(f)]) == 1
    out = capsys.readouterr().out
    assert "REFUSED S01 lesson:theme:fork" in out and "checked 1, refused 1" in out
    assert await loader.main([str(f), "--write"]) == 1          # refused items block any write


@pytest.mark.asyncio
async def test_the_seen_lead_holds_repair_over_a_suspected_objective():
    db = _DB()
    lead = {"topic_key": "piece_safety", "title": "Keeping pieces safe", "chosen_from": "focus_topic"}
    await _write(db, "need:clock_two_thirds", strand="repair", kind="does_not_apply",
                 words={"title": "Keeping time for the end"})
    assert co.objectives_from(lead, db.coaching_topics.docs)["strands"]["repair"]["topic_key"] == "piece_safety"
    await _write(db, "need:clock_two_thirds", strand="repair", status="seen", kind="does_not_apply",
                 words={"title": "Keeping time for the end"}, evidence=[{"kind": "game_move", "id": "g6:68"}])
    got = co.objectives_from(lead, db.coaching_topics.docs)["strands"]["repair"]
    assert (got["topic_key"], got["status"]) == ("need:clock_two_thirds", "seen")
