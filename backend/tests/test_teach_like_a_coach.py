"""Mohit's three rules (2026-12-10), pinned.

1. A slip is not a weakness.   2. Teach first, puzzles later.
3. Every habit points to one principle.
"""
import asyncio
import json
import sys
from pathlib import Path

import chess
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services import area_practice_links, focus_choice, focus_lesson  # noqa: E402
from services import objective_practice as op  # noqa: E402
from services import principle_library as lib  # noqa: E402

LIB = lib.library()
PRINCIPLES = {p["id"]: p for p in LIB["principles"]}
LEVELS = [row["key"] for row in LIB["levels"]]
EXAMPLES = [p for p in LIB["principles"] if p.get("example")]


def run(coro):
    return asyncio.run(coro)


# ─── the library ──────────────────────────────────────────────────────────

def test_every_id_is_used_once_and_every_row_is_complete():
    assert len(PRINCIPLES) == len(LIB["principles"])
    for row in LIB["principles"]:
        assert row["say"].strip() and row["not_when"].strip(), row["id"]
        assert row["from_level"] in LEVELS, row["id"]
        assert row["spot"] in ("yes", "off", "no"), row["id"]


def test_everything_pointed_at_exists():
    for level in LIB["levels"]:
        assert all(pid in PRINCIPLES for pid in level["teach_first"])
    for row in LIB["habits"]:
        assert set(row["guess"]) == set(LEVELS), row["detector"]
        for pid in row["teach"].values():
            assert pid is None or pid in PRINCIPLES, row["detector"]
        if not any(row["teach"].values()):
            assert row.get("why_none"), row["detector"]
    for row in LIB["review_names"]:
        assert row["principle"] is None or row["principle"] in PRINCIPLES


def test_all_36_caption_principles_are_in_it():
    from services.caption_principles import PRINCIPLES as OLD
    have = {c for p in LIB["principles"] for c in p.get("captions", [])}
    assert {p["id"] if isinstance(p, dict) else p for p in OLD} <= have


def test_a_principle_has_no_numbers_about_the_engine():
    for row in LIB["principles"]:
        text = (row["say"] + row["not_when"]).lower()
        assert not any(w in text for w in ("centipawn", "engine", "stockfish", "eval"))


def test_every_level_has_an_idea_he_can_practise():
    for level in LEVELS:
        ideas = lib.next_ideas(level)
        assert ideas, level
        assert all(op.practice_objective_for(i["practice_topic"]) for i in ideas)


def test_an_idea_already_taught_goes_last():
    first = lib.next_ideas("beginner_low")[0]["id"]
    assert lib.next_ideas("beginner_low", [first])[-1]["id"] == first


# ─── rule 3: habits point to principles ───────────────────────────────────

def test_below_1000_every_habit_starts_as_not_known():
    assert all(h["guess"]["beginner_low"] == "doesnt_know" for h in LIB["habits"])


def test_a_stronger_player_is_reminded_and_a_weaker_one_is_taught():
    fork = lib.habit("gap:missed_tactic:missed_fork")
    assert lib.tag(fork, "beginner_low")["principle_id"] == "fork"
    assert lib.tag(fork, "intermediate")["principle_id"] == "look"
    assert lib.tag(fork, "intermediate", worse_than_level=True)["principle_id"] == "fork"


def test_a_habit_with_no_good_principle_teaches_nothing():
    clock = lib.habit_for_focus("time_management", "gap:time_management:slow_paralysis")
    assert lib.tag(clock, "intermediate") is None


@pytest.mark.parametrize("store,row,topics", [
    ("player_accepted_causes", {"fundamental": "threat_awareness"}, ["king_safety"]),
    ("player_accepted_causes", {"fundamental": "piece_safety"}, ["piece_safety"]),
    ("reply_check_responses", {"derived": {"reply_names_the_capture": True}}, ["piece_safety"]),
])
def test_review_work_counts_toward_a_focus(store, row, topics):
    assert lib.review_work(store, row)["topics"] == topics


@pytest.mark.parametrize("store,row", [
    ("reply_check_responses", {"derived": {"reply_names_the_capture": False}}),
    ("reply_check_responses", {}),
    ("player_accepted_causes", {"fundamental": "something_new"}),
    ("unknown_store", {"fundamental": "piece_safety"}),
])
def test_review_work_we_cannot_place_counts_toward_nothing(store, row):
    assert lib.review_work(store, row) is None


# ─── rule 1: a slip is not a weakness ─────────────────────────────────────

def judge(topic, level, games_with_it, **kw):
    return focus_choice.judge(topic, level=level, games_seen=10,
                              games_with_it=games_with_it, **kw)["verdict"]


def test_one_or_two_bad_games_are_bad_form():
    assert judge("missed_tactic", "beginner_low", 2) == "slip"
    assert judge("missed_tactic", "beginner_low", 3) == "weakness"


def test_dropping_pieces_as_often_as_his_level_is_not_a_weakness():
    assert judge("piece_safety", "intermediate", 6, chances=200, wrong=0) == "slip"
    assert judge("piece_safety", "intermediate", 9, chances=200, wrong=120) == "weakness"


def test_a_strong_player_is_not_told_to_stop_missing_tactics():
    assert judge("missed_tactic", "advanced", 8) == "slip"
    assert judge("king_safety", "advanced", 8) == "slip"


def test_too_little_to_go_on_is_not_a_verdict():
    out = focus_choice.judge("missed_tactic", level="intermediate",
                             games_seen=2, games_with_it=2)
    assert out["verdict"] == "unknown"


# ─── the focus carries it ─────────────────────────────────────────────────

def test_a_focus_from_before_this_still_teaches_something():
    got = lib.teaching_for_focus({"topic_key": "piece_safety", "rating_used": 700})
    assert got["kind"] == "weakness"
    assert got["principle"] == PRINCIPLES["landing"]["say"]
    assert got["lesson_status"] == "new"


def test_a_reworded_sentence_reaches_a_focus_already_stored():
    focus = {"topic_key": "missed_tactic", "rating_used": 1900,
             "teaching": {"kind": "next_idea", "principle_id": "see_the_end"}}
    assert lib.teaching_for_focus(focus)["principle"] == PRINCIPLES["see_the_end"]["say"]


def test_a_principle_taken_out_of_the_library_does_not_break_a_focus():
    focus = {"topic_key": "piece_safety", "rating_used": 700,
             "teaching": {"kind": "weakness", "principle_id": "gone"}}
    assert lib.teaching_for_focus(focus)["principle_id"] == "landing"


def test_a_done_lesson_stays_done_even_with_only_the_status_stored():
    focus = {"topic_key": "piece_safety", "rating_used": 700,
             "teaching": {"lesson_status": "done"}}
    assert lib.teaching_for_focus(focus)["lesson_status"] == "done"


# ─── rule 2: teach first, puzzles later ───────────────────────────────────

def test_the_link_is_the_lesson_until_it_is_done(monkeypatch):
    async def puzzles(_db, _user, _key):
        return {"href": "/training/pattern/piece_safety", "label": "Practise this"}
    monkeypatch.setattr(area_practice_links, "practice_link", puzzles)

    def link(status):
        return run(area_practice_links.objective_practice_link(None, "u", {
            "topic_key": "piece_safety",
            "teaching": {"principle": "x", "lesson_status": status}}))["href"]

    assert link("new") == "/training/lesson"
    assert link("done") == "/training/pattern/piece_safety"
    plain = run(area_practice_links.objective_practice_link(
        None, "u", {"topic_key": "piece_safety"}))
    assert plain["href"] == "/training/pattern/piece_safety"


@pytest.mark.parametrize("row", [p for p in LIB["principles"] if p.get("position")],
                         ids=lambda p: p["id"])
def test_a_position_kind_is_one_we_can_find_or_is_only_an_example(row):
    assert row["position"] == "example" or row["position"] in focus_lesson.IDEA_POSITIONS
    if row["position"] == "example":
        assert row.get("example"), row["id"]


def test_every_idea_a_focus_can_teach_has_an_example():
    can_be_taught = {i["id"] for level in LEVELS for i in lib.next_ideas(level)}
    can_be_taught |= {pid for h in LIB["habits"] if h["where"] == "focus"
                      for pid in h["teach"].values() if pid}
    assert can_be_taught <= {p["id"] for p in EXAMPLES}


@pytest.mark.parametrize("row", EXAMPLES, ids=lambda p: p["id"])
def test_an_example_is_true_on_the_board(row):
    example = row["example"]
    board = chess.Board(example["fen"])
    assert board.is_valid()
    situation = focus_lesson.example_situation(row["id"], "king_safety")

    if example.get("answer"):
        for uci in example["answer"]:
            move = chess.Move.from_uci(uci)
            assert move in board.legal_moves
            assert op.grade_attempt(situation, uci)["verdict"] == "met"
        prove = {"fork": lambda b: {m.uci() for m in _fork(b)},
                 "line": lambda b: {m.uci() for m in _line(b)},
                 "look": lambda b: {m.uci() for m in b.legal_moves if _mates(b, m)},
                 "mate_first": lambda b: {m.uci() for m in b.legal_moves if _mates(b, m)}
                 }.get(row["id"])
        if prove:
            assert set(example["answer"]) <= prove(board)
        return

    avoid = chess.Move.from_uci(example["avoid"])
    assert avoid in board.legal_moves
    assert op.grade_attempt(situation, example["avoid"])["verdict"] == "not_met"
    verdicts = {op.grade_attempt(situation, m.uci())["verdict"] for m in board.legal_moves}
    assert "met" in verdicts, "there has to be something right to find"
    board.push(avoid)
    reply = chess.Move.from_uci(example["reply"])
    assert reply in board.legal_moves
    if "checkmate" in example["show"]:
        assert _mates(board, reply)
    else:
        assert board.is_capture(reply)


def _fork(board):
    from services.tactic_opportunity import fork_moves
    return fork_moves(board)


def _line(board):
    from services.tactic_opportunity import skewer_moves
    return skewer_moves(board)


def _mates(board, move):
    after = board.copy()
    after.push(move)
    return after.is_checkmate()


# ─── the lesson itself ────────────────────────────────────────────────────

class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *_a):
        return self

    async def to_list(self, length=None):
        return list(self.rows)

    def __aiter__(self):
        async def gen():
            for row in self.rows:
                yield row
        return gen()


class _Store:
    def __init__(self, rows=()):
        self.rows, self.written = list(rows), []

    def find(self, *_a, **_k):
        return _Rows(self.rows)

    async def find_one(self, query, *_a, **_k):
        number = query.get("move_number")
        return next((r for r in self.rows if r.get("move_number") == number), None)

    async def insert_one(self, doc):
        self.written.append(doc)


class _Db:
    def __init__(self, observations=()):
        self.move_observations = _Store(observations)
        self.training_solve_attempts = _Store()


#: White's knight walks onto g5, where the h6 pawn takes it.
OWN = {"fen_before": PRINCIPLES["landing"]["example"]["fen"], "move_san": "Ng5",
       "move_uci": "f3g5", "game_id": "g1", "move_number": 5, "color": "white",
       "phase": "opening", "destination_safety_exact": {
           "fires": True, "destination": "g5", "moved_piece": "knight",
           "opponent_reply_san": "hxg5", "net_material_loss_cp": 200}}


@pytest.fixture
def teaching(monkeypatch):
    """A piece-safety focus teaching whichever principle the test names."""
    state = {"principle_id": "landing", "topic_key": "piece_safety", "kind": "weakness"}

    async def focus(_db, _user):
        row = PRINCIPLES[state["principle_id"]]
        taught = {"kind": state["kind"], "reason": "doesnt_know",
                  "principle_id": row["id"], "principle": row["say"],
                  "not_when": row["not_when"], "lesson_status": "new"}
        return {"topic_key": state["topic_key"], "focus_id": "f1",
                "teaching": taught}, taught

    async def link(*_a):
        return {"href": "/training/pattern/piece_safety", "label": "Practise this"}

    monkeypatch.setattr(focus_lesson, "_focus", focus)
    monkeypatch.setattr(area_practice_links, "practice_link", link)
    return state


def test_the_lesson_uses_his_own_position_and_hides_the_answer(teaching):
    lesson = run(focus_lesson.build(_Db([OWN]), "u"))
    position = lesson["position"]
    assert position["from_your_game"] is True
    assert position["position_id"] == "game_g1_m5"
    assert position["reply_uci"] == "h6g5"
    assert lesson["next"]["href"] == "/training/pattern/piece_safety"
    assert "target" not in json.dumps(lesson)


def test_the_sentence_does_not_claim_the_opponent_played_it(teaching):
    """The stored reply is the engine's. He may well have got away with it."""
    line = run(focus_lesson.build(_Db([OWN]), "u"))["position"]["line"]
    assert "took" not in line
    assert line.endswith("where hxg5 takes it.")


def test_without_a_position_of_his_own_it_says_example(teaching):
    position = run(focus_lesson.build(_Db([]), "u"))["position"]
    assert position["from_your_game"] is False
    assert position["position_id"] == "example_landing"


def test_the_position_has_to_show_the_idea(teaching):
    """His knight on g5 is guarded by the bishop, so it does not teach
    'nobody is guarding it'. He gets the example instead of a wrong board."""
    teaching["principle_id"] = "loose"
    position = run(focus_lesson.build(_Db([OWN]), "u"))["position"]
    assert position["position_id"] == "example_loose"


def test_a_safe_move_is_accepted_and_kept(teaching):
    db = _Db([OWN])
    out = run(focus_lesson.attempt(db, "u", "game_g1_m5", "b1c3"))
    assert out["accepted"] is True
    assert db.training_solve_attempts.written[0]["verdict"] == "met"


def test_the_same_mistake_is_not_accepted(teaching):
    out = run(focus_lesson.attempt(_Db([OWN]), "u", "game_g1_m5", "f3g5"))
    assert out["accepted"] is False and out["coaching"]


def test_an_example_is_never_kept_as_evidence_about_him(teaching):
    db = _Db([])
    out = run(focus_lesson.attempt(db, "u", "example_landing", "b1c3"))
    assert out["accepted"] is True
    assert db.training_solve_attempts.written == []


def test_the_first_miss_gets_a_nudge_and_not_the_move(teaching):
    teaching.update(principle_id="fork", topic_key="missed_tactic")
    first = run(focus_lesson.attempt(_Db(), "u", "example_fork", "f1e2", tries=1))
    second = run(focus_lesson.attempt(_Db(), "u", "example_fork", "f1e2", tries=2))
    assert first["accepted"] is second["accepted"] is False
    assert "Nc7" not in first["coaching"]
    assert "Nc7" in second["coaching"]


@pytest.mark.parametrize("position_id", [
    "example_fork", "game_someone_else_m3", "nonsense", ""])
def test_a_position_that_is_not_his_lesson_is_refused(teaching, position_id):
    assert run(focus_lesson.attempt(_Db([OWN]), "u", position_id, "b1c3")) is None


# ─── one sentence everywhere ──────────────────────────────────────────────

def test_the_objective_says_the_principle():
    from services.coaching_objective import resolve_objective

    taught = {"kind": "weakness", "principle": "Say this."}
    got = resolve_objective({"topic_key": "piece_safety", "teaching": taught}, None)
    assert got["what_to_do"] == "Say this."
    assert got["topic_key"] == "piece_safety"


def test_the_next_idea_is_never_titled_as_a_weakness():
    from services.coaching_objective import resolve_objective

    taught = {"kind": "next_idea", "principle": "Say this.", "title": "Its own name"}
    got = resolve_objective({"topic_key": "missed_tactic", "teaching": taught},
                            {"key": "missed_tactic", "label": "Missing tactics"})
    assert got["title"] == "Its own name"
    assert got["habit_label"] is None


# ─── the one-off re-pick ──────────────────────────────────────────────────

class _Focuses:
    def __init__(self, rows):
        self.rows = rows

    def find(self, *_a):
        return _Rows([r for r in self.rows if r["status"] == "active"])

    async def update_one(self, query, change):
        for row in self.rows:
            if row["_id"] == query["_id"]:
                row.update(change.get("$set", {}))
                for key in change.get("$unset", {}):
                    row.pop(key, None)


@pytest.mark.parametrize("apply,new_focus,status", [
    (False, {"topic_key": "x"}, "active"),      # a report writes nothing
    (True, {"topic_key": "x"}, "completed"),    # re-picked
    (True, None, "active"),                     # nothing to give him: put it back
])
def test_the_repick_never_leaves_a_student_with_nothing(monkeypatch, apply, new_focus, status):
    from scripts import repick_slip_focuses as script

    slip = {"_id": 1, "user_id": "a", "topic_key": "missed_tactic", "status": "active"}
    real = {"_id": 2, "user_id": "b", "topic_key": "piece_safety", "status": "active"}

    async def check(_db, uid, _topic, _level):
        return {"verdict": "slip" if uid == "a" else "weakness", "because": "x"}

    async def pick(_db, _uid, ignore_active=False):
        return {"topic": "missed_tactic", "rating_used": 1900,
                "teaching": {"kind": "next_idea", "principle_id": "stop_it_first"}}

    async def assign(_db, uid):
        assert uid == "a", "only the slip is touched"
        return new_focus

    monkeypatch.setattr(script.focus_choice, "check", check)
    monkeypatch.setattr(script, "pick_next_focus", pick)
    monkeypatch.setattr(script, "assign_focus", assign)
    run(script.report({script.COLLECTION: _Focuses([slip, real])}, 0, "", apply))
    assert slip["status"] == status
    assert real["status"] == "active"
    assert ("resolution" in slip) == (status == "completed")


# ─── the puzzles practise the idea the lesson taught ──────────────────────
# 2026-12-10, on the test copy: the lesson taught forks and the first puzzle
# after it was a checkmate. The focus was about missed checkmates, which had
# no idea of its own, so the lesson fell back to forks.

MISSED_MATE = {"topic_key": "missed_tactic", "rating_used": 700,
               "detector_quality_id": "gap:missed_tactic:missed_mate"}


def test_a_student_who_misses_checkmates_is_taught_checkmates():
    assert lib.teaching_for_focus(MISSED_MATE)["principle_id"] == "mate_first"


def test_a_focus_already_given_the_wrong_idea_gets_the_right_one():
    got = lib.teaching_for_focus({**MISSED_MATE, "teaching": {
        "kind": "weakness", "reason": "doesnt_know", "principle_id": "fork",
        "lesson_status": "done"}})
    assert (got["principle_id"], got["lesson_status"]) == ("mate_first", "new")
    taught = lib.teaching_for_focus({**MISSED_MATE, "teaching": {
        "kind": "weakness", "reason": "doesnt_know", "principle_id": "mate_first",
        "lesson_status": "done"}})
    assert taught["lesson_status"] == "done"


def test_the_next_idea_is_not_second_guessed():
    got = lib.teaching_for_focus({**MISSED_MATE, "teaching": {
        "kind": "next_idea", "principle_id": "fork", "lesson_status": "done"}})
    assert (got["principle_id"], got["lesson_status"]) == ("fork", "done")


def test_every_habit_a_focus_can_be_picked_on_has_its_own_idea():
    from services.detector_quality import authorized_gap_subtypes
    for topic in ("piece_safety", "missed_tactic", "king_safety"):
        for subtype in authorized_gap_subtypes(topic):
            assert lib.habit("gap:%s:%s" % (topic, subtype)), (topic, subtype)


def test_every_idea_taught_on_a_tactics_focus_names_its_puzzles():
    ideas = {i["id"] for level in LEVELS for i in lib.next_ideas(level)
             if i["practice_topic"] == "missed_tactic"}
    ideas |= {h["teach"]["doesnt_know"] for h in LIB["habits"]
              if h["where"] == "focus" and h.get("topic") == "missed_tactic"}
    assert {"fork", "line", "mate_first"} <= ideas
    for idea in ideas:
        assert lib.puzzles_for(idea), idea


#: Each is (the position before their move, their move and the answer, themes).
PUZZLES = {
    "fork": ("r1b1kb1r/pp3ppp/2n1p3/1N6/8/8/PPP2PPP/R1B1KB1R b KQkq - 0 11",
             ["c8d7", "b5c7", "e8d8", "c7a8"], ["fork", "short"]),
    "mate": ("7k/5ppp/8/8/8/1B6/5PPP/3R2K1 b - - 0 29",
             ["h8g8", "d1d8"], ["mate", "mateIn1", "oneMove"]),
    # Tagged as a fork for its whole line, but the first move is not one.
    "later": ("7k/5ppp/8/8/8/1B6/5PPP/3R2K1 b - - 0 29",
              ["h8g8", "g1f1"], ["fork", "short"]),
}


class _Lichess:
    """lichess_puzzles, as far as `themes` and one query go."""

    def find(self, query, *_a):
        wanted = set(query["themes"]["$in"])
        banned = set(query["themes"].get("$nin") or ())
        self.rows = [
            {"puzzle_id": key, "fen": fen, "moves": moves, "themes": themes, "rating": 900}
            for key, (fen, moves, themes) in PUZZLES.items()
            if wanted & set(themes) and not banned & set(themes)]
        return self

    def sort(self, *_a):
        return self

    def limit(self, *_a):
        return _Rows(self.rows)


@pytest.mark.parametrize("focus, only", [
    (MISSED_MATE, "lichess_mate"),
    ({"topic_key": "missed_tactic", "rating_used": 700,
      "detector_quality_id": "gap:missed_tactic:missed_fork"}, "lichess_fork"),
])
def test_the_puzzles_are_about_the_idea_the_lesson_taught(monkeypatch, focus, only):
    from services.coaching_puzzle_service import CoachingPuzzleService

    class Db:
        lichess_puzzles = _Lichess()

    service = CoachingPuzzleService.__new__(CoachingPuzzleService)
    service.db = Db()

    async def none(*_a, **_k):
        return []

    async def solved(*_a, **_k):
        return set()
    monkeypatch.setattr(service, "get_proven_motif_community_puzzles", none, raising=False)
    monkeypatch.setattr(service, "_get_solved_ids", solved, raising=False)

    taught = lib.teaching_for_focus(focus)
    idea = lib.puzzles_for(taught["principle_id"])
    got = run(service.get_idea_training("u", "missed_tactic", idea, 5, (600, 1000)))
    assert [p["puzzle_id"] for p in got["puzzles"]] == [only]
    assert got["coaching_intro"]["what_to_look_for"] == taught["principle"]
    assert got["puzzles"][0]["question"] == idea["question"]


@pytest.mark.parametrize("puzzles", [1, 0])
def test_the_lesson_and_home_lead_to_the_same_puzzles(monkeypatch, puzzles):
    async def other(_db, _user, _key):
        return {"href": "/training/find/pin", "label": "Practise pins"}

    async def rating(*_a):
        return 700

    class Db:
        class lichess_puzzles:
            @staticmethod
            async def count_documents(*_a, **_k):
                return puzzles
    monkeypatch.setattr(area_practice_links, "practice_link", other)
    monkeypatch.setattr(area_practice_links, "_rating_of", rating)
    teaching = {"principle": "x", "principle_id": "fork", "lesson_status": "done"}
    home = run(area_practice_links.objective_practice_link(
        Db, "u", {"topic_key": "missed_tactic", "teaching": teaching}))
    lesson = run(area_practice_links.idea_practice_link(
        Db, "u", "missed_tactic", teaching))
    # With none on this idea there is no link: never other puzzles instead.
    want = {"href": "/training/pattern/missed_tactic", "label": "Practise this"}
    assert home == lesson == (want if puzzles else None)
