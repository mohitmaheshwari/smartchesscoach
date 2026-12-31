"""The coach's reading: the model answers, and the code checks its facts.

No real model and no live data. The AI here is a fake that returns whatever a
test hands it, which is the only way to test the thing that matters: what
happens when the coach writes something that is not in the games.
"""
import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import coach_game_pack as gp  # noqa: E402
from services import coach_reading as cr  # noqa: E402

PGN = (
    '[Event "Test"]\n[Result "0-1"]\n[TimeControl "300"]\n\n'
    '1. e4 {[%clk 0:04:58]} e5 {[%clk 0:04:57]} '
    '2. Nf3 {[%clk 0:04:50]} Nc6 {[%clk 0:04:40]} '
    '3. Bb5 {[%clk 0:04:44]} Nf6 {[%clk 0:04:30]} '
    '4. Ng5 {[%clk 0:04:12]} Nxe4 {[%clk 0:04:25]} 0-1\n'
)


def pack_games():
    """The pack's own `games`, built the way gather_for_reading builds it."""
    game = {"game_id": "g1", "pgn": PGN, "user_color": "white",
            "result": "0-1", "white_rating": 1200, "black_rating": 1200,
            "time_control": "300", "played_at_utc": "2026-12-01T10:00:00Z"}
    moves = gp._clock_pairs(PGN, 0)
    return [{"game_id": "g1", "why": "the student lost",
             # Mirrors gather_for_reading's own `games` entry exactly: if the
             # pack stops carrying a field the reader needs, this must break.
             "moves": [{"move_number": m["move_number"], "white": m["white"],
                        "san": m["san"], "uci": m["uci"],
                        "fen_before": m["fen_before"],
                        "ply": m["ply"], "fen_after": m["fen_after"],
                        "before_seconds": m["before_seconds"],
                        "spent_seconds": m["spent_seconds"],
                        "line": [], "better": None, "verdict": None,
                        "noted": None} for m in moves],
             "student_is_white": True,
             "student_rating": 1704, "opponent_rating": 1690}]


def answer(**over):
    out = {
        "talk": {"say": ["Look at this knight."], "note": "n", "question": "q",
                 "if_good": "g", "if_not": "b", "takeaway": "t"},
        "notes": {"games": ["one line"], "white_and_black": "x",
                  "good_and_bad": "y", "game_to_game": "z",
                  "opinions": [{"opinion": "o", "fits": "f", "does_not_fit": "d"}]},
        "letter": "You play for the attack, and I like that.",
        "connection": "They attack early, and that is also why they lose pieces.",
        "teach_first": {"idea": "look at what the knight was doing",
                        "game": 1, "move": 4, "side": "white"},
        "would_change_my_mind": "if they showed me a quiet game",
        # SCOPE_1_4_2: a fact cites the ids the pack printed. Ng5 is ply 7.
        "facts": [{"claim": "They played Ng5 with the knight", "game": 1, "move": 4,
                   "evidence": ["G1:P7"]}],
    }
    out.update(over)
    return json.dumps(out)


def fake_ai(*answers):
    """An AI that gives these answers in order. Records what it was asked."""
    said = list(answers)
    calls = []

    async def ask(system, prompt, model=None, max_tokens=None):
        calls.append({"system": system, "prompt": prompt, "model": model})
        return said.pop(0) if said else said_last
    said_last = answers[-1] if answers else "{}"
    ask.calls = calls
    return ask


# --- reading a move out of a claim ------------------------------------------

def test_a_move_in_notation_is_recognised():
    assert cr.san_in("They played Ng5 too early") == ["Ng5"]
    assert cr.san_in("after exd5 and O-O") == ["exd5", "O-O"]
    # Recognised whole, and kept without its check mark: "Qxh7+" and "Qxh7"
    # are one move to the checker (22 Dec, first real run).
    assert cr.san_in("Qxh7+ ends it") == ["Qxh7"]


def test_a_square_where_a_piece_stands_is_not_a_pawn_move():
    """22 Dec, first real run: true facts were refused because "on f3" and
    "on h4" read as the pawn moves f3 and h4."""
    assert cr.san_in("Bxf3+ captured White's knight on f3") == ["Bxf3"]
    assert cr.san_in("Black's queen was on h4 and the knight went to g5") == []
    # A pawn move said as a move is still read, and still checked.
    assert cr.san_in("then e4 opened the centre") == ["e4"]


def test_a_square_after_a_capture_verb_is_not_a_pawn_move():
    """Trial 5: "Black's queen took h3 with check" was refused as the pawn
    move h3, though ...Qxh3+ was played."""
    assert cr.san_in("Black's queen took h3 with check") == []
    assert cr.san_in("the knight captured e4") == []
    # A pawn capture in notation is still read and checked.
    assert cr.san_in("then gxh3 opened the king") == ["gxh3"]


def test_a_move_after_after_may_be_one_move_back():
    """Trial 5: "After ...Bxf3+, Black had almost no clock left" was cited at
    the move after Bxf3+, where the clock ran low, and refused."""
    games = pack_games()
    # Bb5 was move 3; the fact is cited at move 4.
    assert cr.check_fact({"claim": "After Bb5, they had little time left", "game": 1,
                          "move": 4}, games)["verdict"] == "right"
    assert cr.check_fact({"claim": "After 3.Bb5, they had little time left", "game": 1,
                          "move": 4}, games)["verdict"] == "right"


def test_after_does_not_reach_two_moves_back_or_excuse_a_wrong_move():
    games = pack_games()
    # Nf3 was move 2: two back is still wrong.
    assert cr.check_fact({"claim": "After Nf3, they had little time", "game": 1,
                          "move": 4}, games)["verdict"] == "wrong"
    # Without "after", one back is still wrong.
    assert cr.check_fact({"claim": "They played Bb5 here", "game": 1,
                          "move": 4}, games)["verdict"] == "wrong"
    # A move never played is wrong whatever word comes before it.
    assert cr.check_fact({"claim": "After Bc4, they had little time", "game": 1,
                          "move": 4}, games)["verdict"] == "wrong"


def test_prose_with_no_move_in_it_names_nothing():
    assert cr.san_in("They attack early and lose material") == []
    assert cr.san_in("") == []


# --- checking one fact -------------------------------------------------------

def test_a_fact_that_matches_the_game_is_right():
    out = cr.check_fact(
        {"claim": "They played Ng5", "game": 1, "move": 4}, pack_games())
    assert out["verdict"] == "right"


def test_a_move_that_was_never_played_there_is_wrong():
    out = cr.check_fact(
        {"claim": "They played Qh5 here", "game": 1, "move": 4}, pack_games())
    assert out["verdict"] == "wrong"
    assert "was Ng5 and Nxe4, not Qh5" in out["why"]


def test_a_game_that_does_not_exist_is_wrong():
    out = cr.check_fact(
        {"claim": "They played Ng5", "game": 7, "move": 4}, pack_games())
    assert out["verdict"] == "wrong"
    assert "no game 7" in out["why"]


def test_a_move_number_past_the_end_of_the_game_is_wrong():
    out = cr.check_fact(
        {"claim": "They played Ng5", "game": 1, "move": 30}, pack_games())
    assert out["verdict"] == "wrong"
    assert "no move 30" in out["why"]


def test_a_fact_with_no_game_or_move_is_wrong():
    out = cr.check_fact({"claim": "They played Ng5"}, pack_games())
    assert out["verdict"] == "wrong"


def test_the_students_own_move_called_the_opponents_is_wrong():
    # The failure mode this check exists for: a letter that tells a student
    # their opponent did something the student did themself.
    out = cr.check_fact(
        {"claim": "Their opponent played Ng5", "game": 1, "move": 4},
        pack_games())
    assert out["verdict"] == "wrong"
    assert "the student's own move" in out["why"]


def test_the_opponents_move_called_the_opponents_is_right():
    out = cr.check_fact(
        {"claim": "Their opponent answered Nxe4", "game": 1, "move": 4},
        pack_games())
    assert out["verdict"] == "right"


def test_an_opinion_with_no_move_in_it_is_unverified_not_wrong():
    # A program cannot check "they like attacking". Reported, never blocking:
    # a checker that rejected what it cannot verify would reject the coaching.
    out = cr.check_fact(
        {"claim": "They go for the attack early", "game": 1, "move": 4},
        pack_games())
    assert out["verdict"] == "unverified"


def test_the_whole_list_blocks_only_on_a_wrong_one():
    games = pack_games()
    ok = cr.check_facts([
        {"claim": "They played Ng5", "game": 1, "move": 4},
        {"claim": "They like attacking", "game": 1, "move": 4},
    ], games)
    assert ok["ok"] and ok["right"] == 1 and ok["unverified"] == 1
    bad = cr.check_facts([
        {"claim": "They played Ng5", "game": 1, "move": 4},
        {"claim": "They played Qh5", "game": 1, "move": 4},
    ], games)
    assert not bad["ok"] and len(bad["wrong"]) == 1


def test_no_facts_at_all_does_not_block():
    assert cr.check_facts([], pack_games())["ok"]


# --- reading the model's answer ---------------------------------------------

def test_json_in_a_code_fence_is_still_read():
    out = cr._parse("```json\n" + answer() + "\n```")
    assert out and out["letter"].startswith("You play")


def test_an_answer_that_is_not_json_is_not_half_used():
    assert cr._parse("I think this student is impatient.") is None
    assert cr._parse("") is None
    assert cr._parse("[1, 2]") is None


def test_an_answer_missing_the_letter_is_refused():
    out = json.dumps({"notes": {}, "connection": "x", "facts": [],
                      "teach_first": {}})
    assert cr._parse(out) is None


# --- the whole reading ------------------------------------------------------

class FakeCursor:
    def __init__(self, rows): self._rows = rows
    def sort(self, *a, **k): return self
    def limit(self, *a, **k): return self
    async def to_list(self, length=None): return list(self._rows)


class FakeAggregate:
    def __init__(self, rows): self._rows = rows
    async def to_list(self, length=None): return list(self._rows)


class FakeCollection:
    def __init__(self, rows, aggregate_rows=None, doc=None):
        self._rows, self._aggregate, self._doc = rows, aggregate_rows or [], doc
        self.updates = []

    def find(self, query, projection=None): return FakeCursor(self._rows)
    def aggregate(self, pipeline): return FakeAggregate(self._aggregate)

    async def find_one(self, query, projection=None): return self._doc

    async def update_one(self, query, update, upsert=False):
        self.updates.append((query, update, upsert))


class FakeDB:
    def __init__(self, games=None, coach_file=None):
        self.games = FakeCollection(games if games is not None else [GAME])
        self.move_observations = FakeCollection([], [])
        self.game_analyses = FakeCollection([])
        self._file = FakeCollection([], doc=coach_file)

    def __getitem__(self, name):
        if name == cr.COACH_FILE:
            return self._file
        return getattr(self, name)


GAME = {"game_id": "g1", "pgn": PGN, "user_color": "white", "result": "0-1",
        "white_rating": 1200, "black_rating": 1200, "time_control": "300",
        "played_at_utc": "2026-12-01T10:00:00Z"}


def test_a_good_reading_is_written_and_stored_on_the_coach_file():
    db = FakeDB()
    ai = fake_ai(answer())
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert out["ok"] and out["attempts"] == 1
    reading = out["reading"]
    assert reading["letter"].startswith("You play")
    assert reading["facts_right"] == 1
    assert reading["game_ids"] == ["g1"]
    # Stored as ONE FIELD on the file the coach pages already read, never as a
    # ninth store. A $set on one field also leaves the builder's keys alone.
    query, update, upsert = db._file.updates[0]
    assert query == {"user_id": "u1"}
    assert set(update.keys()) == {"$set"}
    assert set(update["$set"].keys()) == {cr.FIELD, "user_id"}
    assert upsert is True


def test_the_instructions_and_the_games_both_reach_the_model():
    db = FakeDB()
    ai = fake_ai(answer())
    asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    system, prompt = ai.calls[0]["system"], ai.calls[0]["prompt"]
    assert "experienced chess coach" in system
    assert "JSON only" in system
    assert "GAME 1" in prompt and "1. e4" in prompt


def test_the_model_used_is_the_one_the_product_already_uses():
    db = FakeDB()
    ai = fake_ai(answer())
    asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    assert ai.calls[0]["model"] == cr.DEFAULT_MODEL


def test_a_wrong_fact_buys_one_more_try_and_the_second_one_can_pass():
    db = FakeDB()
    wrong = answer(facts=[{"claim": "They played Qh5", "game": 1, "move": 4}])
    ai = fake_ai(wrong, answer())
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert out["ok"] and out["attempts"] == 2
    assert len(db._file.updates) == 1          # only the good one was stored


def test_the_second_try_is_told_exactly_which_facts_were_wrong():
    db = FakeDB()
    wrong = answer(facts=[{"claim": "They played Qh5", "game": 1, "move": 4}])
    ai = fake_ai(wrong, answer())
    asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    second = ai.calls[1]["prompt"]
    assert "did not check out" in second
    assert '"They played Qh5"' in second
    assert "was Ng5 and Nxe4, not Qh5" in second


def test_wrong_twice_drops_the_failed_claim_and_keeps_the_rest():
    # SCOPE_1_4_2, signed 30 Dec: "A failed claim is dropped and logged. The
    # rest is kept." (Until 31 Dec one wrong fact sank the whole reading.)
    db = FakeDB(coach_file={cr.FIELD: {"letter": "the old letter",
                                       "version": cr.READING_VERSION}})
    wrong = answer(facts=[{"claim": "They played Qh5", "game": 1, "move": 4,
                           "evidence": ["G1:P7"]},
                          {"claim": "They played Ng5 with the knight", "game": 1,
                           "move": 4, "evidence": ["G1:P7"]}])
    ai = fake_ai(wrong, wrong)
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert out["ok"] and out["attempts"] == 2
    reading = out["reading"]
    assert [d["claim"] for d in reading["dropped"]] == ["They played Qh5"]
    assert [f["claim"] for f in reading["facts"]] == ["They played Ng5 with the knight"]
    assert reading["letter"] == "You play for the attack, and I like that."
    assert len(db._file.updates) == 1


def test_a_letter_with_nothing_true_left_keeps_the_old_letter():
    # A stale reading beats an empty one. Nothing is deleted either.
    db = FakeDB(coach_file={cr.FIELD: {"letter": "the old letter",
                                       "version": cr.READING_VERSION}})
    wrong = answer(letter="Qh5 was your best idea.")
    ai = fake_ai(wrong, wrong)
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert not out["ok"]
    assert out["reason"] == "nothing of the letter checked out"
    assert out["dropped"][0]["where"] == "letter"
    assert db._file.updates == []
    kept = asyncio.run(cr.read_reading(db, "u1"))
    assert kept["letter"] == "the old letter"


def test_a_sentence_repeating_a_dropped_fact_goes_with_it():
    # The letter cites no ids, so a false fact can sit in it on true tokens.
    games = pack_games()
    out = json.loads(answer(
        letter="You play for the attack. Your Nxe4 took the pawn on e4 for free.",
        facts=[{"claim": "Black played Nxe4 and then Qh5", "game": 1, "move": 4}]))
    kept, dropped, refused = cr.keep_what_checks(out, games)
    assert refused == "" and kept["letter"] == "You play for the attack."
    assert [d["where"] for d in dropped] == ["facts", "letter"]


def test_a_model_that_will_not_answer_is_not_a_crash():
    db = FakeDB()

    async def refuses(*a, **k):
        raise RuntimeError("upstream timed out")

    out = asyncio.run(cr.write_reading(db, "u1", llm=refuses, store=True))
    assert not out["ok"] and out["reason"] == "the model did not answer"
    assert db._file.updates == []


def test_an_unreadable_answer_twice_stores_nothing():
    db = FakeDB()
    ai = fake_ai("not json", "still not json")
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert not out["ok"]
    assert out["reason"] == "the model's answer could not be read"
    assert db._file.updates == []


def test_a_student_with_no_analysed_games_is_never_sent_to_the_model():
    db = FakeDB(games=[])
    ai = fake_ai(answer())
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert not out["ok"] and out["reason"] == "no analysed games to read"
    assert ai.calls == []


# --- paying once ------------------------------------------------------------

def test_a_student_with_no_reading_needs_one():
    assert asyncio.run(cr.needs_reading(FakeDB(coach_file=None), "u1")) is True


def test_a_student_who_has_not_played_since_keeps_the_one_they_have():
    # The whole point: a page opening must never pay for a model call.
    db = FakeDB(coach_file={cr.FIELD: {"game_ids": ["g1"],
                                       "version": cr.READING_VERSION}})
    assert asyncio.run(cr.needs_reading(db, "u1")) is False


def test_a_new_analysed_game_earns_a_new_reading():
    db = FakeDB(games=[{"game_id": "g_new"}],
                coach_file={cr.FIELD: {"game_ids": ["g1"],
                                       "version": cr.READING_VERSION}})
    assert asyncio.run(cr.needs_reading(db, "u1")) is True


def test_a_reading_from_an_older_version_is_redone():
    db = FakeDB(coach_file={cr.FIELD: {"game_ids": ["g1"], "version": 0}})
    assert asyncio.run(cr.needs_reading(db, "u1")) is True


def test_the_instructions_are_read_from_the_one_file():
    # 93 is revising them today, so nothing holds a copy of the words: the
    # file is the prompt, and a commit that changes it changes the reading.
    # Pinned on what the CODE depends on, not on prose 93 is still revising:
    # a draft that drops one of these silently changes what we store or what
    # the checker is given. Draft 3's wording was pinned here and draft 4
    # rewrote it the same afternoon, which is the lesson.
    told = cr.instructions()
    for line in ("JSON only", "facts", "argues_against",
                 "would_change_my_mind", "120 to 180 words",
                 "Opinions are yours"):
        assert line in told, line
    for key in cr.REQUIRED + cr.EXPECTED:
        assert key in told, key


def test_the_file_is_read_again_each_time_not_cached():
    # A cached prompt means a revision takes effect at the next restart, and
    # nobody notices for a day.
    import tempfile, os
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False,
                                     encoding="utf-8") as handle:
        handle.write("first")
        path = handle.name
    old = cr.INSTRUCTIONS_FILE
    try:
        cr.INSTRUCTIONS_FILE = Path(path)
        assert cr.instructions() == "first"
        Path(path).write_text("second", encoding="utf-8")
        assert cr.instructions() == "second"
    finally:
        cr.INSTRUCTIONS_FILE = old
        os.unlink(path)


def test_nothing_the_model_is_told_calls_the_student_he():
    words = {"he", "him", "his", "she", "her", "hers"}
    for told in (cr.instructions(), cr.CRITIC):
        found = words & {w.strip('.,;:"\'()[]').lower() for w in told.split()}
        assert not found, found


# --- the letter is checked too ----------------------------------------------

def test_a_move_in_the_letter_that_was_never_played_is_caught():
    # ad, 2026-12-10: the fact list is the model's own homework. The letter is
    # the only part the student reads.
    bad = cr.check_letter("I liked Qh5 there.", pack_games(), [])
    assert len(bad) == 1 and bad[0]["verdict"] == "wrong"
    assert "not a move played in any of these games" in bad[0]["why"]


def test_a_move_in_the_letter_that_was_played_is_fine():
    assert cr.check_letter("Ng5 was the moment.", pack_games(), []) == []


def test_the_engines_own_better_move_may_be_named_in_the_letter():
    # It was never played, but we gave it to the coach as the better move.
    # Checking only PLAYED moves would throw away a true letter.
    games = pack_games()
    games[0]["engine_moves"] = ["Nxe5"]
    assert cr.check_letter("Nxe5 would have won the pawn back.", games, []) == []


def test_a_move_in_neither_the_game_nor_the_engines_lines_is_still_caught():
    games = pack_games()
    games[0]["engine_moves"] = ["Nxe5"]
    bad = cr.check_letter("I liked Qh5 there.", games, [])
    assert len(bad) == 1


def test_a_letter_with_no_notation_in_it_is_fine():
    assert cr.check_letter("You play for the attack.", pack_games(), []) == []


def test_a_letter_move_already_on_the_fact_list_is_not_checked_twice():
    out = cr.check_letter("I liked Qh5 there.", pack_games(),
                          [{"claim": "They played Qh5", "game": 1, "move": 4}])
    assert out == []


def test_an_invented_move_in_the_letter_blocks_the_whole_reading():
    db = FakeDB()
    bad = answer(letter="You should have tried Qh5 there.")
    ai = fake_ai(bad, bad)
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert not out["ok"]
    assert db._file.updates == []


# --- the critic -------------------------------------------------------------

def critic_says(*games):
    return json.dumps({
        "against": [{"game": g, "what": "they missed a free rook here"}
                    for g in games],
        "verdict": "contradicted" if games else "fits"})


def test_the_critic_is_asked_with_the_games_and_the_letter():
    db = FakeDB()
    ai = fake_ai(answer(), critic_says())
    asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    assert len(ai.calls) == 2
    second = ai.calls[1]
    assert "only job is to find the games that ARGUE AGAINST" in second["system"]
    # Games first, so the long part is the same text the writer was sent.
    assert second["prompt"].startswith(ai.calls[0]["prompt"][:200])
    assert "THE LETTER A COLLEAGUE WROTE" in second["prompt"]


def test_one_game_against_is_not_enough_to_rewrite():
    db = FakeDB()
    ai = fake_ai(answer(), critic_says(1))
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    assert out["ok"] and not out["reading"]["rewritten_after_critic"]


def test_two_games_against_buys_one_rewrite():
    db = FakeDB()
    better = answer(letter="A second look: you do see these, when you stop.")
    ai = fake_ai(answer(), critic_says(1, 2), better)
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    assert out["ok"]
    assert out["reading"]["rewritten_after_critic"]
    assert out["reading"]["letter"].startswith("A second look")
    assert len(out["reading"]["critic"]["against"]) == 2


def test_a_rewrite_that_does_not_check_out_keeps_the_letter_that_did():
    db = FakeDB()
    worse = answer(letter="You should have tried Qh5.",
                   facts=[{"claim": "They played Qh5", "game": 1, "move": 4}])
    ai = fake_ai(answer(), critic_says(1, 2), worse)
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    assert out["ok"]
    assert out["reading"]["letter"].startswith("You play")


def test_a_critic_that_will_not_answer_does_not_lose_the_letter():
    db = FakeDB()
    ai = fake_ai(answer(), "not json at all")
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    assert out["ok"] and out["reading"]["critic"]["asked"] is False


# --- an answer that ran out of room -----------------------------------------

def test_an_answer_cut_off_mid_json_is_reported_as_cut_off():
    # ad, 2026-12-10: a cut-off reply and a refusal both fail to parse, but
    # one means "give it more room" and the other means the model would not
    # do it. Reporting the first as the second hides a budget set too low.
    db = FakeDB()
    cut = '{"letter": "You play for the attack, and I like'
    ai = fake_ai(cut, cut)
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert not out["ok"]
    assert out["reason"] == "the answer was cut off before it finished"
    assert db._file.updates == []


def test_a_cut_off_answer_is_told_to_be_shorter_not_told_it_was_invalid():
    db = FakeDB()
    ai = fake_ai('{"letter": "You play for the att', answer())
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    assert out["ok"]
    assert "stopped in the middle" in ai.calls[1]["prompt"]


def test_a_refusal_is_not_called_a_cut_off():
    assert cr.looks_cut_off("I would rather not judge this player.") is False


def test_there_is_room_for_the_whole_answer():
    # 2,000 was too small for notes on ten games, three opinions, the letter
    # and the fact list together (ad, 2026-12-10).
    assert cr.MAX_TOKENS >= 8000


# --- what the pages are given -----------------------------------------------

TALK = {"say": ["Look at this knight."], "note": "n", "question": "q",
        "if_good": "g", "if_not": "b", "takeaway": "t"}


def test_the_moment_is_resolved_to_a_real_position_at_save_time():
    # Stored as a game id and a FEN, never as "game 3, move 14": those numbers
    # index the pack that was read, and the next reading is a different ten
    # games, so a page holding numbers would point at the wrong game.
    moment = cr.the_moment({"game": 1, "move": 4, "side": "white",
                            "idea": "what the knight was doing"}, pack_games())
    assert moment["game_id"] == "g1"
    assert moment["played_san"] == "Ng5"
    assert moment["played_uci"] == "f3g5"
    assert moment["side"] == "white"
    assert moment["fen_before"].startswith("r1bqkb1r")


def test_a_moment_pointing_nowhere_resolves_to_nothing():
    assert cr.the_moment({"game": 9, "move": 4, "side": "white"}, pack_games()) is None
    assert cr.the_moment({"game": 1, "move": 80, "side": "white"}, pack_games()) is None
    assert cr.the_moment(None, pack_games()) is None


def test_the_other_sides_move_is_resolved_when_the_talk_is_about_it():
    moment = cr.the_moment({"game": 1, "move": 4, "side": "black"}, pack_games())
    assert moment["played_san"] == "Nxe4" and moment["side"] == "black"


def test_an_invented_move_in_the_talk_blocks_the_reading():
    # 93: talk is spoken to the student move by move, so an invented move
    # there is worse than one in the letter, not better.
    bad = cr.check_talk({"say": ["Try Qh5 here."], "question": "q"},
                        pack_games(), [])
    assert len(bad) == 1 and "the talk says" in bad[0]["claim"]


def test_talk_that_only_names_real_moves_is_fine():
    assert cr.check_talk(TALK, pack_games(), []) == []
    assert cr.check_talk({"say": ["Ng5 was the moment."]}, pack_games(), []) == []


def test_a_bad_talk_line_is_dropped_and_never_stored():
    db = FakeDB()
    bad = answer(talk={"say": ["Play Qh5.", "Look at this knight."]})
    ai = fake_ai(bad, bad)
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert out["ok"]
    assert out["reading"]["talk"]["say"] == ["Look at this knight."]
    stored = db._file.updates[0][1]["$set"][cr.FIELD]
    assert "Qh5" not in json.dumps([stored["letter"], stored["talk"]])
    assert stored["dropped"][0]["claim"] == "Play Qh5."      # logged, not shown


# --- a time is never a number (coordinator, 22 Dec, from run 4) --------------

RUN4_LETTER = ("You have a real feel for building an attack: in the long game as White, "
               "you kept asking the king questions and finished with mate, even after "
               "spending four and a half minutes on one rook move. As Black in another "
               "game, you spent 114 seconds on ...Bxf3+; your clock was down to eleven "
               "seconds on your next move, and you eventually lost on time.")


def test_run_4s_three_times_are_all_refused():
    said = [item["claim"] for item in cr.times_said(RUN4_LETTER)]
    assert said == ['the letter says "four and a half minutes"',
                    'the letter says "114 seconds"',
                    'the letter says "eleven seconds"']


@pytest.mark.parametrize("text", [
    "You had 11s left.", "Your clock showed 1:54.", "You spent two minutes on it.",
    "You took twenty-five seconds.", "Half a minute went on one move.", "It took 3 mins."])
def test_a_time_in_figures_or_words_is_refused(text):
    assert cr.times_said(text) != []


@pytest.mark.parametrize("text", [
    "You had a very long think on Bxf3+, and almost nothing left on your clock.",
    "You spent most of your time on one move.",
    "Two pieces were hanging, and a minute later you had none left.",
    "In the last minute you played Qh5.",
    "Nf3 was the second move."])
def test_time_in_words_and_moves_are_fine(text):
    assert cr.times_said(text) == []


def test_a_time_in_the_talk_or_the_lesson_is_refused_too():
    out = cr.times_said("", {"say": ["You used 114 seconds here."], "if_not": "Ten seconds."},
                        {"idea": "Spend no more than two minutes."})
    assert [o["claim"].split(" says")[0] for o in out] == [
        "the talk say", "the talk if_not", "teach_first idea"]


def test_a_reading_that_numbers_a_time_twice_is_not_stored():
    db = FakeDB()
    bad = answer(letter="You spent 114 seconds on one move.")
    ai = fake_ai(bad, bad)
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert not out["ok"] and db._file.updates == []


def test_the_retry_is_told_to_say_the_time_in_words():
    db = FakeDB()
    bad = answer(letter="You spent 114 seconds on one move.")
    ai = fake_ai(bad, answer(), critic_says())
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert out["ok"]
    retry = ai.calls[1]["prompt"]
    assert "a very long think" in retry and "114 seconds" in retry


def test_the_pages_get_the_pieces_they_asked_for():
    db = FakeDB()
    ai = fake_ai(answer(talk=TALK), critic_says())
    asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    stored = db._file.updates[0][1]["$set"][cr.FIELD]
    db2 = FakeDB(coach_file={cr.FIELD: stored})
    out = asyncio.run(cr.coach_reading_for(db2, "u1"))
    assert out["talk"] == TALK
    assert out["connection"].startswith("They attack early")
    assert out["game_id"] == "g1"
    assert out["played_san"] == "Ng5" and out["played_uci"] == "f3g5"
    assert out["side"] == "white"
    assert out["fen_before"]


def test_no_reading_means_nothing_at_all_not_an_empty_shape():
    # A page given a half-filled shape renders a placeholder, and a
    # placeholder in the coach's voice is worse than silence.
    assert asyncio.run(cr.coach_reading_for(FakeDB(coach_file=None), "u1")) is None


def test_a_reading_whose_moment_did_not_resolve_gives_nothing():
    db = FakeDB(coach_file={cr.FIELD: {"letter": "x", "talk": TALK,
                                       "moment": None}})
    assert asyncio.run(cr.coach_reading_for(db, "u1")) is None


def test_a_reading_with_no_talk_gives_nothing():
    db = FakeDB(coach_file={cr.FIELD: {"letter": "x", "talk": {},
                                       "moment": {"fen_before": "x"}}})
    assert asyncio.run(cr.coach_reading_for(db, "u1")) is None


def test_the_pack_really_carries_what_the_reader_needs():
    # pack_games() above is a hand-built copy of the pack's own `games`
    # entry, and a copy drifts: it was missing `uci` and `fen_before` the
    # moment the pack gained them, and every moment test passed anyway by
    # resolving to None. This asserts against the real builder.
    db = FakeDB()
    out = asyncio.run(gp.gather_for_reading(db, "u1", limit=1))
    real = (out["games"] or [{}])[0]
    mine = pack_games()[0]
    assert set(mine) <= set(real), set(mine) - set(real)
    assert set(mine["moves"][0]) == set((real.get("moves") or [{}])[0]), (
        "the reader's test fixture no longer matches the pack")


def test_an_empty_answer_is_called_what_it_probably_is():
    # gpt-6-luna is a reasoning model and bills its thinking as output. An
    # empty answer means the budget went on thinking, and calling that
    # "could not be read" sent somebody hunting a JSON bug once already.
    db = FakeDB()
    ai = fake_ai("", "")
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert not out["ok"]
    assert "whole budget went on thinking" in out["reason"]
    assert db._file.updates == []


def test_an_empty_first_answer_still_gets_a_second_try():
    db = FakeDB()
    ai = fake_ai("", answer(), critic_says())
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    assert out["ok"] and out["attempts"] == 2
    assert "Your last answer was empty" in ai.calls[1]["prompt"]


# --- draft 6: the rating, and the two lines written before the student moves --

def test_a_rating_wrong_by_more_than_rounding_is_caught():
    # The game is 1704 against 1690. A model that quotes a rating from
    # somewhere else, or invents a band, is caught.
    games = pack_games()
    out = cr.check_fact({"claim": "They were rated 1450 at the time",
                         "game": 1, "move": 4}, games)
    assert out["verdict"] == "wrong"
    assert "1704" in out["why"] and "1450" in out["why"]


def test_a_rounded_rating_is_allowed_through():
    # 93's call: "about 1700" is how a coach talks, and a rounded number must
    # not bin a reading.
    games = pack_games()
    out = cr.check_fact({"claim": "They were rated about 1700",
                         "game": 1, "move": 4}, games)
    assert out["verdict"] == "right"


def test_the_case_that_prompted_this_check_now_passes():
    # Named honestly rather than quietly dropped. 93's Sonnet run said "1693
    # or lower" in a 1704 game -- 11 out, inside the 25 they asked for, so the
    # check that exists because of it does NOT catch it. What this check
    # catches is a rating wrong by more than rounding. 93 accepted the trade
    # on the grounds that the letter should not print ratings at all; if that
    # becomes an instruction, this is a backstop and not the guard.
    games = pack_games()
    out = cr.check_fact({"claim": "They were rated 1693 or lower here",
                         "game": 1, "move": 4}, games)
    assert out["verdict"] != "wrong"
    assert cr._RATING_SLACK == 25, (
        "if the slack changes, this test's whole point changes with it")


def test_the_rating_we_do_hold_passes_and_counts_as_checked():
    games = pack_games()
    for value in (1704, 1690):            # the student's, and the opponent's
        out = cr.check_fact({"claim": f"Both were rated about {value}",
                             "game": 1, "move": 4}, games)
        assert out["verdict"] == "right", (value, out)


def test_a_number_that_is_not_a_rating_is_left_alone():
    # The prose is full of numbers. Treating one of them as a rating would
    # reject a true fact, which is worse than leaving it unchecked.
    games = pack_games()
    for claim in ("They had 1200 seconds left",          # no rating word
                  "Their rating gap was 200 points",     # below the range
                  "They were rated higher than me"):     # no number
        out = cr.check_fact({"claim": claim, "game": 1, "move": 4}, games)
        assert out["verdict"] != "wrong", claim


def test_a_rating_claim_is_not_blocked_when_we_hold_no_rating():
    # Plenty of imported games carry no rating at all. Silence is not a
    # contradiction, and binning a reading over what we never stored would be
    # our failure dressed up as the model's.
    games = pack_games()
    games[0]["student_rating"] = None
    games[0]["opponent_rating"] = None
    out = cr.check_fact({"claim": "They were rated 1693 here",
                         "game": 1, "move": 4}, games)
    assert out["verdict"] != "wrong"


def test_if_good_may_not_name_a_move_the_student_did_not_play():
    # Both of 93's draft-6 runs praised one particular move in `if_good`.
    # The student may find a different good one, and then the coach is
    # congratulating them on a move they never made.
    #
    # Bb5 on purpose, not an invented move: Bb5 IS played in this game, so
    # the older letter check lets it through and only this rule can catch it.
    # An invented move would have made the test pass either way.
    games = pack_games()
    teach = {"game": 1, "move": 4, "side": "white"}
    wrong = cr.check_the_answer_lines(
        {"if_good": "Bb5 keeps the knight defended."}, games, teach)
    assert len(wrong) == 1
    assert "Bb5" in wrong[0]["claim"] and "Ng5" in wrong[0]["why"]


def test_if_good_may_still_say_what_they_played_in_the_game():
    # 93's own correction: do not refuse every move here, because `if_good`
    # is meant to say what they played and what it led to. Ng5 is the move at
    # the teaching position; Nxe4 is what followed it.
    games = pack_games()
    teach = {"game": 1, "move": 4, "side": "white"}
    assert cr.check_the_answer_lines(
        {"if_good": "In the game they played Ng5 and Nxe4 answered it."},
        games, teach) == []


def test_if_not_is_held_to_the_same_rule():
    games = pack_games()
    teach = {"game": 1, "move": 4, "side": "white"}
    wrong = cr.check_the_answer_lines({"if_not": "Try Bb5 instead."},
                                      games, teach)
    assert len(wrong) == 1 and "if_not" in wrong[0]["claim"]


def test_a_good_move_named_in_the_talk_bins_the_whole_reading():
    # End to end, because a check nothing calls is not a check.
    db = FakeDB()
    talk = {"say": ["Look at this knight."], "note": "n", "question": "q",
            "if_good": "Bb5 was the move here.", "if_not": "b",
            "takeaway": "t"}
    ai = fake_ai(answer(talk=talk), answer(talk=talk))
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert out["ok"] and out["reading"]["talk"]["if_good"] is None
    stored = db._file.updates[0][1]["$set"][cr.FIELD]
    assert "Bb5" not in json.dumps([stored["letter"], stored["talk"]]), \
        "a line that fails the check never reaches what the student reads"


def test_the_rewrite_is_held_to_the_same_gate_as_the_first_letter():
    # The rewrite path checked the letter and not `talk`, so the one route
    # that can reach a student could carry an unchecked talk. A hole around
    # the check is worse than no check, because the tests all pass.
    db = FakeDB()
    bad = {"say": ["s"], "note": "n", "question": "q",
           "if_good": "Bb5 was the move.", "if_not": "b", "takeaway": "t"}
    first = answer()
    ai = fake_ai(first, critic_says("g1", "g1"), answer(talk=bad), critic_says())
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    assert out["ok"], out["reason"]
    assert out["reading"]["talk"]["if_good"] == "g", (
        "the rewrite's unchecked talk reached the student")


def test_the_model_is_never_told_which_draft_it_is_reading():
    # The file in backend/data is the body only: 93's drafting header names
    # drafts, dates and sessions, and none of that is the coach's business.
    told = cr.instructions()
    for word in ("Draft 6", "smartchesscoach", "COACH_KNOWS_THE_PERSON"):
        assert word not in told, word


def test_a_rating_in_the_letter_is_reported_but_never_blocks():
    # Draft 6 says leave ratings out of what the student reads. This is mine
    # and deliberately toothless: a number too many is not a false claim, and
    # binning the reading over it would show the student nothing instead.
    db = FakeDB()
    # The number is taken from the real pack, not written in by hand: the
    # fixture's ratings and this db's are not the same, and a hardcoded one
    # would quietly stop testing anything the day either moved.
    real = asyncio.run(gp.gather_for_reading(FakeDB(), "u1", limit=1))
    rating = real["games"][0]["student_rating"]
    letter = f"You play for the attack. At {rating} that already works."
    ai = fake_ai(answer(letter=letter), critic_says())
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=False))
    assert out["ok"], out["reason"]
    assert out["reading"]["ratings_printed"] == [rating]


def test_the_talk_is_read_for_ratings_too():
    talk = {"say": ["You were at 1704 then."], "note": "n", "question": "q",
            "if_good": "g", "if_not": "b", "takeaway": "t"}
    assert cr.ratings_printed("", talk, pack_games()) == [1704]


def test_a_letter_with_no_rating_reports_nothing():
    # A positive control: without one, this check would look like it worked
    # while finding ratings in every letter, or in none.
    assert cr.ratings_printed("You play for the attack and I like it.",
                              {"say": ["Look at the knight."]},
                              pack_games()) == []


def test_a_number_that_is_not_one_of_their_ratings_is_left_quiet():
    # A letter saying "in 2026" or "1500 moves" must not be reported as a
    # rating. The report is only worth reading if it is quiet when it should
    # be: the number has to be one we hold for these games, or be called a
    # rating in words.
    games = pack_games()                       # 1704 and 1690
    assert cr.ratings_printed("You have played this way since 2026.",
                              None, games) == []
    assert cr.ratings_printed("They were rated 1200 somewhere else.",
                              None, games) == [1200]


def test_the_model_is_told_to_leave_ratings_out():
    # The one word 93 added to draft 6. If the instruction goes, the report
    # above is measuring nothing.
    assert "ratings" in cr.instructions()


def test_the_instructions_number_games_from_one_like_the_pack():
    """22 Dec, first real run: the template showed "game": 0, the model
    numbered every fact from 0, and the checker (which counts from 1, as the
    GAME headings do) refused true facts twice. All seven claims checked out
    when read one game later."""
    import re

    for told in (cr.instructions(), cr.CRITIC):
        assert not re.search(r'"game":\s*0\b', told)
        assert "never game 0" in told


def test_a_mate_said_without_its_mark_is_the_move_played():
    """22 Dec, first real run: "White mated with Qg4" was refused because the
    row says Qg4#. The move named must still be the move played there."""
    games = [{"game_id": "g1", "student_is_white": True, "moves": [
        {"move_number": 42, "white": True, "san": "Qg4#", "uci": "d1g4", "fen_before": "x"}]}]
    assert cr.check_fact({"claim": "White mated with Qg4", "game": 1, "move": 42}, games)["verdict"] == "right"
    assert cr.check_fact({"claim": "White mated with Qh4", "game": 1, "move": 42}, games)["verdict"] == "wrong"


# --- 31 Dec: what the letter and talk name must stand on a kept fact -----------

def test_a_letter_sentence_naming_a_move_no_kept_fact_names_is_dropped():
    # Even when nothing failed: the letter cites no ids, so it must stand on
    # the facts that did check out (coordinator, 31 Dec).
    db = FakeDB()
    good = answer(letter="You play for the attack. Your Nxe4 was a brave capture. "
                         "Your Ng5 came too early.")
    ai = fake_ai(good, critic_says())
    out = asyncio.run(cr.write_reading(db, "u1", llm=ai, store=True))
    assert out["ok"]
    assert out["reading"]["letter"] == "You play for the attack. Your Ng5 came too early."
    assert out["reading"]["dropped"][0]["why"] == "it names Nxe4, which no kept fact names"


def test_a_square_inside_a_kept_move_counts():
    tokens = cr._fact_tokens([{"claim": "They played Ng5 with the knight"}])
    assert cr.unmatched("The knight landed on g5.", tokens) == []
    assert cr.unmatched("The knight landed on f7.", tokens) == ["f7"]
    assert cr.unmatched("Keep your style.", tokens) == []
