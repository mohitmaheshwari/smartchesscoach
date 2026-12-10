"""Your Chess Journey: the coach's letter, and everything it may rest on.

The two failures this page must not have: a letter that strings detector
sentences together or says what the notes do not, and a board example that is
wrong. Both are guarded here, with a student who has plenty to show, one with
almost nothing, and one whose newest game is still being read.
"""
import asyncio
import copy
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import chess
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from journey_student import student  # noqa: E402
from services import journey as j  # noqa: E402
from services import journey_evidence as je  # noqa: E402
from services import journey_note as jn  # noqa: E402

SAFETY = {"topic_key": "piece_safety", "what_to_do": "Before you let go of a piece, look at what could take it.",
          "since": datetime(2026, 11, 20, tzinfo=timezone.utc)}
TACTICS = {**SAFETY, "topic_key": "missed_tactic", "what_to_do": "Look at every check and every capture first."}
PRACTICE = {"studied": 1, "tried": 9, "found_with_help": 2, "found_alone": 6}


def thought(n=30, objective=SAFETY, practice=PRACTICE, noticed=None, development=None, **more):
    games, rows = student(n)
    got = j.gather_facts(games, rows, games, objective=objective, practice=practice)
    plan = j.arrange(got, objective=objective)
    brief = j.make_brief(plan, got, objective=objective, development=development, noticed=noticed, games_read=n, **more)
    better = {(r["game_id"], r["move_number"]): r["best_san"] for v in rows.values() for r in v}
    return games, got, j.draw(plan, games, better), brief


def insights(page):
    return [i for d in (page["player"] or {}).get("dimensions") or [] for i in d["insights"]]


# --------------------------------------------------------------------------
# a student with plenty to show
# --------------------------------------------------------------------------
def test_the_habit_he_was_given_is_found():
    _, _, page, _ = thought()
    quick = next(i for i in insights(page) if i["id"] == "thinking.quick")
    assert quick["what_i_see"].startswith("In your last 29 games you made 40 big mistakes, and 15 of them")
    assert quick["examples"] and quick["ask"]


def test_only_dimensions_with_something_in_them_are_shown():
    _, _, page, _ = thought()
    assert all(d["insights"] for d in page["player"]["dimensions"])
    assert {d["key"] for d in page["player"]["dimensions"]} < {k for k, _ in je.DIMENSIONS}


def test_nothing_is_said_twice_on_one_page():
    _, _, page, _ = thought()
    said = ([i["what_i_see"] for i in insights(page)] + [s["what_i_see"] for s in page["situations"]]
            + [s["text"] for s in page["strengths"]])
    assert len(said) == len(set(said))


def test_the_cards_talk_like_a_coach():
    _, _, page, _ = thought()
    for i in insights(page):
        for text in (i["headline"], i["what_i_see"], i["what_it_may_mean"], i["other_reading"]):
            assert not (text and jn._BANNED_RX.search(text)), text
            assert not (text and jn._LABEL_RX.search(text)), text


def test_every_difficulty_is_a_guess_that_can_be_answered_or_doubted():
    _, got, _, _ = thought()
    for f in got["facts"]:
        if f["kind"] == "difficulty":
            assert f["other"] and f["ask"], f["id"]
            assert jn._GUESS_RX.search(f["may_mean"] or "may"), f["id"]


def test_working_on_piece_safety_is_not_also_praised_as_a_habit():
    _, _, page, _ = thought()
    assert [s["id"] for s in page["strengths"] if s["kind"] == "recurring"
            and s["id"] in ("strength.left", "strength.saved")] == []
    _, _, page, _ = thought(objective=TACTICS)
    assert any(s["id"] == "strength.saved" and s["kind"] == "recurring" for s in page["strengths"])


# --------------------------------------------------------------------------
# what the old "How you play" card said
# --------------------------------------------------------------------------
LINES = [{"trait": "trade_seeking", "sentence": "When you can swap pieces, you usually do."},
         {"trait": "thinks_long", "sentence": "You take long thinks. When a position gets hard, you stop and work."},
         {"trait": "moves_fast", "sentence": "A lot of your moves go in quickly, without a pause."}]


def test_how_he_plays_still_reaches_him():
    games, rows = student()
    got = j.gather_facts(games, rows, games, objective=SAFETY, style=LINES)
    page = j.draw(j.arrange(got, objective=SAFETY), games, {})
    likes = next(d for d in page["player"]["dimensions"] if d["key"] == "preferences")
    style = next(i for i in likes["insights"] if i["id"] == "preferences.style")
    # His quick moves have a card of their own, with the games to show for it.
    assert style["what_i_see"] == ("When you can swap pieces, you usually do. You take long thinks. When a position gets "
                                   "hard, you stop and work.")
    assert style["sure_text"]
    for i in insights(page):                    # nothing to look at, so no "Let's look together"
        assert not i["ask"] or bool(i["examples"]) == any(a["key"] == "unsure" for a in i["ask"]["answers"])


@pytest.mark.parametrize("trait", ["trade_seeking", "thinks_long", "moves_fast", "clock_front_loaded",
                                   "plays_on_when_lost", "knowledge_breadth", "throws_away_won_games"])
def test_every_line_the_card_could_say_has_somewhere_to_go(trait):
    from services.behaviour_profile import SENTENCES

    for sentence in SENTENCES[trait].values():
        assert je.style([{"trait": trait, "sentence": sentence}], [])[0]["text"] == sentence


# --------------------------------------------------------------------------
# every board is right
# --------------------------------------------------------------------------
def examples(page):
    return ([e for i in insights(page) for e in i["examples"]] + [e for s in page["strengths"] for e in s["examples"]]
            + [s["example"] for s in page["situations"] if s["example"]])


def test_every_board_shown_is_the_game_and_legal():
    _, _, page, _ = thought()
    shown = examples(page)
    assert len(shown) >= 5
    for e in shown:
        board = chess.Board(e["fen"])
        assert e["orientation"] == ("white" if board.turn else "black")
        assert e["better"] is None or chess.Move.from_uci(e["better"]["uci"]) in board.legal_moves
        move = chess.Move.from_uci(e["played"]["uci"])
        assert board.san(move) == e["played"]["san"]
        board.push(move)
        assert e["reply"] is None or chess.Move.from_uci(e["reply"]["uci"]) in board.legal_moves
        assert e["replay"][-1]["key"] and e["replay"][-1]["fen"] == board.fen()
        for a, b in zip(e["replay"], e["replay"][1:]):
            step = chess.Board(a["fen"])
            step.push_uci(b["uci"])
            assert step.fen() == b["fen"]


def test_every_loose_piece_in_thirty_games_really_loses_material():
    """Independent of the code: after the capture and the best recapture on that square he is down."""
    _, rows = student()
    claims = 0
    for r in (r for v in rows.values() for r in v):
        loose = je.loose_piece(r)
        if not loose:
            continue
        claims += 1
        board = chess.Board(r["fen_before"])
        mine = board.turn
        had = je._men(board, mine) - je._men(board, not mine)
        board.push_uci(r["move_uci"])
        board.push(loose[0])
        for m in list(board.legal_moves):
            after = board.copy()
            after.push(m)
            assert not after.is_checkmate()
        assert _settles(board, loose[0].to_square, mine) < had, (r["fen_before"], r["move_san"])
    assert claims >= 8


def _settles(board, square, mine):
    """His material once the captures on that square are over, each side free to stop."""
    best = je._men(board, mine) - je._men(board, not mine)
    pick = max if board.turn == mine else min
    for m in list(board.legal_moves):
        if m.to_square == square and board.is_capture(m):
            after = board.copy()
            after.push(m)
            best = pick(best, _settles(after, square, mine))
    return best


def row(fen, san, *, reply=None, loss=300, before=0):
    board = chess.Board(fen)
    move = board.parse_san(san)
    return {"game_id": "g", "move_number": board.fullmove_number, "fen_before": fen, "move_san": san,
            "move_uci": move.uci(), "cp_loss": loss, "eval_before": before, "color": "white" if board.turn else "black",
            "destination_safety_exact": {"eligible": True, "fires": True, "opponent_reply_uci": reply}}


def test_a_loose_piece_is_named():
    assert je.loose_piece(row("4k3/8/2p5/8/8/4N3/8/4K3 w - - 0 1", "Nd5", reply="c6d5"))[1] == (
        "After Nd5, your knight on d5 could be taken by the pawn.")


def test_taking_it_allows_mate_so_it_is_not_loose():
    back_rank = row("3r2k1/5ppp/8/8/8/8/3Q1PPP/4R1K1 w - - 0 1", "Qd5", reply="d8d5")
    assert je.loose_piece(back_rank) is None


def test_a_guarded_piece_is_not_loose_whatever_the_row_says():
    assert je.loose_piece(row("4k3/8/8/8/8/2n1NP2/8/4K3 w - - 0 1", "Ng4")) is None
    rook_for_knight = row("3rk3/8/8/8/8/4N3/4P3/3RK3 w - - 0 1", "Nd5", reply="d8d5")
    assert je.loose_piece(rook_for_knight) is None


def test_a_sacrifice_that_works_is_not_a_loose_piece():
    """Legal's mate: 5.Nxe5 leaves the queen to the bishop, and Bxd1 is mated."""
    from services.destination_safety_detector import derive_destination_safety_exact

    board = chess.Board()
    for san in "e4 e5 Nf3 d6 Bc4 Bg4 Nc3 h6".split():
        board.push_san(san)
    fact = derive_destination_safety_exact({"fen_before": board.fen(), "move_uci": "f3e5", "cp_loss": 0,
                                            "pv_after_played": ["Bxd1", "Bxf7+", "Ke7", "Nd5#"]})
    r = {**row(board.fen(), "Nxe5", loss=0, before=80), "destination_safety_exact": fact}
    assert je.loose_piece(r) is None
    # ... and a stored mark that said otherwise is not believed while he stands better.
    r["destination_safety_exact"] = {"eligible": True, "fires": True, "opponent_reply_uci": "d6e5"}
    assert je.loose_piece({**r, "eval_before": 200}) is None


def test_a_trade_is_never_called_a_piece_left_on_purpose():
    # Knight takes knight, pawn takes back: nobody left anything on purpose.
    swap = row("rnbqk2r/ppp3pp/8/3p4/4n3/2N5/PPP2PPP/R1BQK2R w KQkq - 0 8", "Nxe4", loss=0, before=250)
    assert je.left_on_purpose(swap) is None


def test_a_position_the_game_never_reached_has_no_replay():
    games, rows = student()
    r = dict(next(r for r in rows["g0"] if r["move_number"] == 10))
    assert je.replay_to(games[0]["pgn"], r)
    assert je.replay_to(games[2]["pgn"], r) == []
    assert je.example({**r, "move_uci": "a1h8"}, games[0]) is None


# --------------------------------------------------------------------------
# almost nothing to show
# --------------------------------------------------------------------------
def test_two_games_make_no_claims_about_him():
    _, got, page, brief = thought(2, objective=None, practice=None)
    assert page["player"] is None and page["situations"] == []
    assert [f["kind"] for f in got["facts"] if f["kind"] == "difficulty"] == []
    letter = jn.plain(brief)
    assert letter["paragraphs"][0].startswith("I've read 2 of your games so far, so I'm only just getting to know you.")
    assert len(letter["paragraphs"]) == 1          # the page itself says nothing is chosen yet


def test_the_plain_letter_is_a_letter_and_passes_the_same_checks():
    _, _, _, brief = thought()
    letter = jn.plain(brief)
    assert jn.numbers(" ".join(letter["paragraphs"])) == {30}
    for p in letter["paragraphs"]:
        for s in jn.sentences(p):
            assert jn._said_wrong(s, jn.known(brief) + " 30", may_change=False, has_told=False) is None, s


# --------------------------------------------------------------------------
# what we are working on is only ever the objective
# --------------------------------------------------------------------------
HABIT = {"habit": {"label": "Your king comes under attack and you play on somewhere else", "kind": "king_attack",
                   "quality_id": "gap:king_safety:king_attack", "practice_key": "king_safety",
                   "measured": {"games": 9, "window_games": 20}}}

GOOD = {"title": "You see what they get wrong", "paragraphs": [
    {"text": "What strikes me about you is how quickly you pounce when the other side slips. You look at their move, not "
             "only at your own plan. Plenty of players take years to get there, so hold on to it.",
     "from": ["thinking.punishes"]},
    {"text": "The puzzle for me is your own fast moves. A good many of your big mistakes come on those, and I wonder if "
             "the move simply feels obvious. Maybe the eye you turn on their moves goes to sleep for yours.",
     "from": ["thinking.quick"]},
    {"text": "So here is what we are working on: keeping your pieces safe. In your next game I'd love to see you give "
             "each piece the same look before you let it go.", "from": []}],
    "cards": {"thinking.quick": {"may_mean": "Maybe you trust your first idea because it is so often right.",
                                 "other": "It might be that those games were fast for both of you."}}}


def test_where_the_habit_and_the_objective_differ_only_the_objective_is_worked_on():
    """Mohit's own account, 10 Dec: the coach file says king safety, the objective is missed tactics."""
    noticed = j.noticed_habit(HABIT, TACTICS)
    assert noticed.startswith("Something else you have noticed, and are NOT working on now: Your king comes under")
    _, _, _, brief = thought(objective=TACTICS, noticed=noticed)
    told = jn.told(brief)
    work = told.split("WORKING ON: ")[1]
    assert "king" not in work.lower() and brief["working_on"]["topic"] == "missed_tactic"
    assert "(NOTICED) Something else you have noticed" in told

    letter = copy.deepcopy(GOOD)
    letter["paragraphs"][2]["text"] = ("We are working on finding tactics. Next time, look at every check and every "
                                       "capture before you choose.")
    assert jn.violations(letter, brief) == []
    # Said as something noticed: fine. Said as a second thing to work on: sent back.
    noticing = copy.deepcopy(letter)
    noticing["paragraphs"][1] = {"text": "I have also noticed that your king sometimes comes under attack while you are "
                                         "busy on the other side of the board.", "from": ["noticed.habit"]}
    assert jn.violations(noticing, brief) == []
    for second in ("We are working on your king's safety too.", "We'll also practise looking after your king.",
                   "Our focus is the attack on your king."):
        bad = copy.deepcopy(letter)
        bad["paragraphs"][1] = {"text": letter["paragraphs"][1]["text"] + " " + second, "from": ["thinking.quick"]}
        assert any("second thing" in v for v in jn.violations(bad, brief)), second
    # And the letter with no model names the objective alone.
    plain = " ".join(jn.plain(brief)["paragraphs"])
    assert "working on one thing" in plain and "your king" not in plain


def test_a_habit_that_is_the_objective_is_not_called_something_else():
    assert j.noticed_habit(HABIT, {"topic_key": "king_safety"}) is None
    assert j.noticed_habit(HABIT, None) is None
    assert j.noticed_habit(None, TACTICS) is None


def test_with_nothing_settled_the_letter_names_nothing():
    _, _, _, brief = thought(objective=None)
    assert any("nothing is settled" in v for v in jn.violations(GOOD, brief))


# --------------------------------------------------------------------------
# reading the letter before it is sent
# --------------------------------------------------------------------------
def test_a_good_letter_is_sent():
    _, _, _, brief = thought()
    assert jn.violations(GOOD, brief) == []
    assert jn.good_cards(GOOD, brief)["thinking.quick"].keys() == {"may_mean", "other"}


@pytest.mark.parametrize("sentence, complaint", [
    ("You did it in 22 of your games.", "22"),
    ("In one game you played Qh7 and it was lovely.", "Qh7"),
    ("Your Sicilian is in good shape.", "Sicilian"),
    ("You never look at their threats.", "always or never"),
    ("You are careless when you are ahead.", "label"),
    ("You are improving every week.", "changed"),
    ("You miss things because you rush.", "as if it were known"),
    ("That habit cost you several games.", "lost them games"),
    ("Your data shows something else.", "data"),
    ("I'm not calling it yet.", "calling it yet"),
    ("You told me you like attacking.", "told you"),
    ("I'll remind you next week.", ""),
    ("He plays well when he is calm.", "instead of to them"),
])
def test_what_the_letter_may_not_say(sentence, complaint):
    _, _, _, brief = thought()
    bad = copy.deepcopy(GOOD)
    bad["paragraphs"][1]["text"] += " " + sentence
    wrong = jn.violations(bad, brief)
    assert wrong and any(complaint in v for v in wrong), wrong


def test_a_true_number_in_the_wrong_place_is_caught():
    _, _, _, brief = thought()
    ok, bad = copy.deepcopy(GOOD), copy.deepcopy(GOOD)
    ok["paragraphs"][1]["text"] += " It was 15 of 40."
    bad["paragraphs"][0]["text"] += " It was 15 of 40."          # the note it names says nothing like that
    assert jn.violations(ok, brief) == []
    assert any("15" in v for v in jn.violations(bad, brief))


def test_reading_the_notes_out_is_sent_back():
    _, _, _, brief = thought()
    read_out = {"title": "Where you are", "paragraphs": [
        {"text": n["text"], "from": [n["id"]]} for n in brief["notes"][:3]]}
    assert any("word for word" in v for v in jn.violations(read_out, brief))


def fake(*replies):
    asked = []

    async def llm(system, user, *, model, max_tokens):
        asked.append((system, user))
        reply = replies[min(len(asked), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply)

    llm.asked = asked
    return llm


def test_a_letter_is_written_and_then_judged():
    _, _, _, brief = thought()
    llm = fake(GOOD, {"wrong": []})
    out = asyncio.run(jn.write(brief, llm=llm))
    assert out["title"] == GOOD["title"] and len(out["paragraphs"]) == 3
    assert [s for s, _ in llm.asked] == [jn.SYSTEM, jn.JUDGE]


def test_what_the_judge_finds_is_put_right():
    _, _, _, brief = thought()
    first = GOOD["paragraphs"][0]["text"].split(". ")[1]
    llm = fake(GOOD, {"wrong": [{"sentence": first, "why": "no note says so"}]}, GOOD, {"wrong": []})
    assert asyncio.run(jn.write(brief, llm=llm))
    assert "no note says so" in llm.asked[2][1]


def test_a_judge_who_paraphrases_is_still_heard():
    _, _, _, brief = thought()
    complaint = {"wrong": [{"sentence": "the bit about taking years", "why": "invented"}]}
    assert asyncio.run(jn.write(brief, llm=fake(GOOD, complaint, GOOD, complaint))) is None


@pytest.mark.parametrize("replies", [(RuntimeError("down"),), ({"title": "x"},), (GOOD, RuntimeError("down")),
                                     (GOOD, {"nonsense": 1})])
def test_a_letter_that_cannot_be_checked_is_not_sent(replies):
    _, _, _, brief = thought()
    assert asyncio.run(jn.write(brief, llm=fake(*replies))) is None


# --------------------------------------------------------------------------
# a small database
# --------------------------------------------------------------------------
def _get(doc, path):
    for part in path.split("."):
        doc = doc.get(part) if isinstance(doc, dict) else None
    return doc


def _fits(doc, query):
    for key, want in query.items():
        if key == "$or":
            if not any(_fits(doc, q) for q in want):
                return False
            continue
        have = _get(doc, key)
        if not isinstance(want, dict):
            if have != want:
                return False
            continue
        for op, value in want.items():
            ok = {"$ne": lambda: have != value, "$in": lambda: have in value,
                  "$lt": lambda: have is not None and have < value,
                  "$exists": lambda: (have is not None) == value}[op]()
            if not ok:
                return False
    return True


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *_):
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def __aiter__(self):
        for row in copy.deepcopy(self.rows):
            yield row

    async def to_list(self, n):
        return copy.deepcopy(self.rows[:n] if n else self.rows)


class Coll:
    def __init__(self, rows=()):
        self.rows = [copy.deepcopy(dict(r)) for r in rows]

    def find(self, query, _fields=None):
        return Cursor([r for r in self.rows if _fits(r, query)])

    async def find_one(self, query, _fields=None, sort=None):
        return copy.deepcopy(next((r for r in self.rows if _fits(r, query)), None))

    async def count_documents(self, query):
        return sum(_fits(r, query) for r in self.rows)

    def aggregate(self, _):
        return Cursor([])

    async def update_one(self, query, change, upsert=False):
        doc = next((r for r in self.rows if _fits(r, query)), None)
        made = type("R", (), {"modified_count": int(doc is not None)})
        if doc is None:
            if not upsert:
                return made
            doc = {}
            self.rows.append(doc)
            doc.update(change.get("$setOnInsert") or {})
        doc.update(copy.deepcopy(change.get("$set") or {}))
        for key in change.get("$unset") or {}:
            doc.pop(key, None)
        return made


class DB:
    def __init__(self, n=30, queue=()):
        from services import player_coach_file as pcf

        games, rows = student(n)
        self.games = Coll(games)
        self.move_observations = Coll({"user_id": "u1", **r} for v in rows.values() for r in v)
        self.reflection_sessions, self.analysis_queue, self.game_analyses = Coll(), Coll(queue), Coll()
        self.users = Coll([{"user_id": "u1"}])
        self.player_coach_files = Coll([{"user_id": "u1", "schema_version": pcf.SCHEMA_VERSION, **HABIT}])

    def __getitem__(self, name):
        return getattr(self, name)

    @property
    def kept(self):
        return self.player_coach_files.rows[0].get("journey")


def base(read=30, being_read=0, objective=SAFETY, development=None):
    return {"games": {"imported": read + being_read, "read": read, "being_read": being_read}, "objective": objective,
            "practice": PRACTICE if objective else None, "change": None, "strengths": [], "development": development}


@pytest.fixture(autouse=True)
def _fresh():
    j._running.clear()
    j._tried.clear()


# --------------------------------------------------------------------------
# keeping the letter, and knowing when to write another
# --------------------------------------------------------------------------
def test_the_letter_is_written_once_and_a_visit_reads_it():
    async def go():
        db, llm = DB(), fake(GOOD, {"wrong": []})
        await j.refresh(db, "u1", base(), llm=llm)
        first = await j.for_page(db, "u1", base())
        again = await j.for_page(db, "u1", base())
        return db, llm, first, again

    db, llm, first, again = asyncio.run(go())
    assert first["note"]["status"] == "coach" and first["note"]["updating"] is False
    assert first["note"]["id"] == again["note"]["id"] and len(llm.asked) == 2
    assert first["note"]["links"][0]["href"].startswith("/game/")
    assert "brief" not in db.kept and "journey_claim" not in db.player_coach_files.rows[0]
    shown = next(i for i in insights(first) if i["id"] == "thinking.quick")
    assert shown["what_it_may_mean"] == GOOD["cards"]["thinking.quick"]["may_mean"]


def test_a_game_still_being_read_keeps_the_letter():
    async def go():
        db = DB()
        await j.refresh(db, "u1", base(), llm=fake(GOOD, {"wrong": []}))
        return await j.for_page(db, "u1", base(being_read=1))

    out = asyncio.run(go())
    assert out["note"]["status"] == "coach" and out["player"] and out["note"]["updating"] is False


def test_when_the_games_cannot_be_read_the_last_letter_still_shows():
    async def go():
        db = DB()
        await j.refresh(db, "u1", base(), llm=fake(GOOD, {"wrong": []}))
        return await j.for_page(db, "u1", {**base(), "games": None})

    assert asyncio.run(go())["note"]["status"] == "coach"


def test_a_first_visit_shows_a_plain_letter_and_the_cards(monkeypatch):
    monkeypatch.setattr(j, "_start", lambda *a: True)
    out = asyncio.run(j.for_page(DB(), "u1", base()))
    assert out["note"]["status"] == "plain" and out["note"]["updating"] is True and out["player"] and out["charts"]


def test_two_games_never_cost_an_ai_call():
    async def go():
        db, llm = DB(2), fake(RuntimeError("should not be called"))
        await j.refresh(db, "u1", base(2, objective=None), llm=llm)
        return db.kept, llm.asked

    kept, asked = asyncio.run(go())
    assert asked == [] and kept["note"]["status"] == "plain" and kept["player"] is None


def test_no_games_is_an_empty_page():
    assert asyncio.run(j.for_page(DB(0), "u1", base(0))) == j.EMPTY


def test_the_ai_failing_leaves_the_last_good_letter_and_tries_again_later():
    async def go():
        db = DB()
        await j.refresh(db, "u1", base(), llm=fake(GOOD, {"wrong": []}))
        was = db.kept["note"]["id"]
        await j.refresh(db, "u1", base(objective=TACTICS), llm=fake(RuntimeError("down")))
        return was, db.kept

    was, kept = asyncio.run(go())
    assert kept["note"]["id"] == was and kept["retry_note_after"]


def test_the_same_evidence_does_not_cost_another_letter():
    async def go():
        db, llm = DB(), fake(GOOD, {"wrong": []})
        await j.refresh(db, "u1", base(), llm=llm)
        await j.refresh(db, "u1", base(31), llm=llm)         # one more game, and nothing new to say
        return llm.asked

    assert len(asyncio.run(go())) == 2


def test_something_new_to_say_does():
    _, _, _, brief = thought()
    saved = {"note": {"status": "coach", "paragraphs": ["Fine."]}, "words_key": j.words_key(brief), "letter_games": 30}
    assert not j.needs_a_letter(saved, brief, 30) and not j.needs_a_letter(saved, brief, 34)
    assert j.needs_a_letter(saved, brief, 35)
    _, _, _, other = thought(objective=TACTICS)
    assert j.needs_a_letter(saved, other, 30)
    stale = {**saved, "note": {"status": "coach", "paragraphs": ["It was 15 of 41."]}}
    assert j.needs_a_letter(stale, brief, 30)


def test_a_count_moving_by_one_is_nothing_new():
    _, _, _, brief = thought()
    moved = copy.deepcopy(brief)
    moved["notes"][0]["text"] = moved["notes"][0]["text"].replace("40", "41")
    assert j.words_key(brief) == j.words_key(moved)


# --------------------------------------------------------------------------
# a game has been read (Game Review calls this)
# --------------------------------------------------------------------------
def test_fifteen_games_at_once_cost_one_letter(monkeypatch):
    llm = fake(GOOD, {"wrong": []})
    real = j.refresh

    async def refresh(db, user_id):
        return await real(db, user_id, base(), llm=llm)

    async def go():
        db = DB(queue=[{"user_id": "u1", "status": "processing"}])
        db.player_coach_files.rows[0]["journey"] = {"version": j.VERSION}
        for _ in range(15):
            await j.mark_due(db, "u1")
        later = datetime.now(timezone.utc) + timedelta(minutes=3)
        soon = await j.refresh_due(db)                        # too soon
        busy = await j.refresh_due(db, later)                 # games still waiting
        db.analysis_queue.rows.clear()
        done = await j.refresh_due(db, later)
        again = await j.refresh_due(db, later)
        return soon, busy, done, again

    monkeypatch.setattr(j, "refresh", refresh)
    assert asyncio.run(go()) == (0, 0, 1, 0)
    assert len(llm.asked) == 2                               # one letter: written, then judged


def test_marking_never_raises_and_asks_nothing_of_a_student_who_never_came():
    class Broken:
        def __getitem__(self, _):
            raise RuntimeError("down")

    j.mark_due_sync(Broken(), "u1")
    asyncio.run(j.mark_due(Broken(), "u1"))
    db = DB()
    asyncio.run(j.mark_due(db, "u1"))
    assert "journey_due" not in db.player_coach_files.rows[0]


def test_two_processes_do_not_both_write():
    async def go():
        db, llm = DB(), fake(GOOD, {"wrong": []})
        db.player_coach_files.rows[0]["journey_claim"] = datetime.now(timezone.utc)
        await j.refresh(db, "u1", base(), llm=llm)
        return llm.asked

    assert asyncio.run(go()) == []


# --------------------------------------------------------------------------
# he answers
# --------------------------------------------------------------------------
def test_an_answer_is_kept_where_every_coach_looks_and_comes_back():
    async def go():
        db = DB()
        await j.refresh(db, "u1", base(), llm=fake(GOOD, {"wrong": []}))
        kept = await j.answer(db, "u1", "thinking.quick", "yes")
        again = await j.answer(db, "u1", "thinking.quick", "yes")
        wrong = await j.answer(db, "u1", "thinking.quick", "maybe"), await j.answer(db, "u1", "nothing", "yes")
        return db, kept, again, wrong, await j._answers(db, "u1")

    from services.coaching_conversation_runtime import REFLECTION_KIND

    db, kept, again, wrong, answers = asyncio.run(go())
    assert kept["saved"] and again["saved"] and wrong == (None, None)
    assert len(db.reflection_sessions.rows) == 1
    stored = db.reflection_sessions.rows[0]
    assert stored["reflection_kind"] == REFLECTION_KIND and stored["coaching"]["student_option"] == "I was rushing"
    _, _, _, brief = thought(answers=answers)
    assert "They said: \"I was rushing\"" in jn.told(brief)


def test_asking_to_look_together_opens_the_game():
    async def go():
        db = DB()
        await j.refresh(db, "u1", base(), llm=fake(GOOD, {"wrong": []}))
        return await j.answer(db, "u1", "thinking.quick", "unsure")

    out = asyncio.run(go())
    assert out["href"].startswith("/game/") and out["thanks"] == "Let's look at one together."


# --------------------------------------------------------------------------
# charts
# --------------------------------------------------------------------------
def test_the_two_bars_never_share_a_game():
    games, got, _, _ = thought()
    assert got["charts"]
    for chart in got["charts"]:
        assert sum(b["games"] for b in chart["bars"]) == len(games)
        assert all(0 <= b["part"] <= b["whole"] for b in chart["bars"])


# --------------------------------------------------------------------------
# following what he is learning (journey_development), and one name per objective
# --------------------------------------------------------------------------
def learning(**kind):
    return {"objectives": [{"state": "earlier"}, {"state": "current", "evidence": [
        {"key": "with_help", "state": "shown", "text": "With a hand from me, you got there twice.", **kind},
        {"key": "alone", "state": "nothing_yet", "text": "We have not set you one of these on your own yet."}]}]}


def test_what_he_has_learned_reaches_the_letter_and_what_he_has_not_does_not():
    _, _, _, brief = thought(development=learning())
    assert [n["text"] for n in brief["notes"] if n["id"].startswith("work.")] == [
        "With a hand from me, you got there twice."]


def test_a_new_kind_of_evidence_is_worth_a_letter_and_one_more_of_the_same_is_not():
    _, _, _, none = thought()
    _, _, _, twice = thought(development=learning())
    _, _, _, thrice = thought(development=learning(text="With a hand from me, you got there 3 times."))
    assert j.words_key(none) != j.words_key(twice) == j.words_key(thrice)


def test_an_objective_has_one_name_on_every_page():
    from services import progress_student as ps
    from services.coaching_objective import OBJECTIVE_TITLES

    for topic, title in OBJECTIVE_TITLES.items():
        assert ps.title_for({"topic_key": topic}) == title
    assert not set(ps._OTHER_TITLES) & set(OBJECTIVE_TITLES)


def test_a_lesson_he_never_saw_is_not_one_he_opened():
    from services import progress_student as ps

    class Db:
        training_solve_attempts, plan_activity = Coll(), Coll()
        learning_sessions = Coll([
            {"user_id": "u1", "skill_id": "piece_safety", "status": "shadow", "rollout_mode": "shadow",
             "events": [{"attempt": {"correct": True}}]},
            {"user_id": "u1", "skill_id": "piece_safety", "status": "completed", "rollout_mode": "visible"}])

    out = asyncio.run(ps._practice(Db(), "u1", "piece_safety"))
    assert out == {"studied": 1, "tried": 0, "found_with_help": 0, "found_alone": 0}
