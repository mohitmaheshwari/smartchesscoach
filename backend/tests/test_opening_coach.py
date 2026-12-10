"""The personal opening coach (T1): claims it must and must not make.

Each test pins one rule from the brief's section 3 or a defect measured on
real accounts on 2026-12-09.
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import opening_coach as oc  # noqa: E402


# ── a tiny in-memory stand-in for the motor collections this reads ──────────

class _Cursor:
    def __init__(self, rows):
        self.rows = list(rows)

    def sort(self, field, direction):
        def key(r):
            v = r.get(field)
            return (v is not None, v if v is not None else datetime.min.replace(tzinfo=timezone.utc))
        self.rows.sort(key=key, reverse=direction < 0)
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def to_list(self, n):
        return self.rows[:n] if n else self.rows

    def __aiter__(self):
        self._it = iter(self.rows)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration


def _match(row, query):
    for k, v in query.items():
        if isinstance(v, dict):
            if "$in" in v and row.get(k) not in v["$in"]:
                return False
            if "$ne" in v and row.get(k) == v["$ne"]:
                return False
        elif row.get(k) != v:
            return False
    return True


class _Coll:
    def __init__(self, rows=()):
        self.rows = [dict(r) for r in rows]

    def find(self, query, projection=None):
        return _Cursor(dict(r) for r in self.rows if _match(r, query))

    async def find_one(self, query, projection=None):
        for r in self.rows:
            if _match(r, query):
                return dict(r)
        return None


class _DB:
    def __init__(self, games=(), coach_files=(), mastery=()):
        self.games = _Coll(games)
        self.player_coach_files = _Coll(coach_files)
        self.user_opening_mastery = _Coll(mastery)


NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)


def _game(i, opening, colour="white", days_ago=None, platform="chess.com", pgn=None):
    return {"user_id": "u1", "game_id": f"g{i}", "opening": opening, "user_color": colour,
            "platform": platform, "pgn": pgn,
            "played_at_utc": NOW - timedelta(days=days_ago if days_ago is not None else i)}


# After 1.e4 e5 2.Nf3 Nc6 3.d4 exd4 -- white to play move 4.
SCOTCH_FEN = "r1bqkbnr/pppp1ppp/2n5/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq - 0 4"


def _habit(instances, san="Ng5", better="Bc4", fen=SCOTCH_FEN):
    return {"side": "white", "line": "e4 Nf3", "idea": "Ng5", "san": san, "fen": fen,
            "better_san": better, "game_id": instances[0]["game_id"],
            "review_url": f"/game/{instances[0]['game_id']}?move=4",
            "measured": {"games": len(instances), "positions": len({i['fen'] for i in instances}),
                         "game_ids": [i["game_id"] for i in instances], "instances": instances}}


# ── naming and grouping ─────────────────────────────────────────────────────

@pytest.mark.parametrize("name", [None, "", "Undefined", "unknown", "?", "From Position - None"])
def test_internal_labels_are_never_a_family(name):
    assert oc.is_unnamed(name)
    assert oc.family_of(name) is None


def test_variations_of_one_opening_are_one_family():
    a = oc.family_of("Philidor Defense 3.Bc4")
    b = oc.family_of("Philidor Defense")
    assert a and b and a["family_key"] == b["family_key"]


def test_a_game_counts_once_and_unnamed_games_are_counted_not_shown():
    games = [_game(1, "Scotch Game"), _game(2, "Scotch Game 3...exd4"),
             _game(2, "Scotch Game 3...exd4"),  # the same game twice
             _game(3, "Undefined")]
    grouped = oc.group_games(games)
    fams = grouped["families"]
    assert len(fams) == 1
    (fam,) = fams.values()
    assert len(fam["game_ids"]) == 2
    assert grouped["unnamed_games"] == 1


def test_familiarity_is_a_count_not_a_verdict():
    assert [oc.familiarity(n) for n in (1, 3, 4, 9, 10)] == [
        "rare", "rare", "occasional", "occasional", "regular"]


# ── objectives ──────────────────────────────────────────────────────────────

def test_one_game_is_never_an_objective():
    habit = _habit([{"game_id": "g1", "move_number": 4, "fen": SCOTCH_FEN}])
    assert oc.habit_objective(habit) is None


def test_only_the_same_position_counts_as_again():
    # Measured 2026-12-09: a habit grouped a move-5 opening position with a
    # move-9 middlegame because their better moves shared squares.
    other = "rnb1k1nr/pp2q1bp/4p1p1/3p1p2/3P1B2/2NB1N2/PPP1QPPP/R3K2R w KQkq - 2 9"
    habit = _habit([{"game_id": "g1", "move_number": 4, "fen": SCOTCH_FEN},
                    {"game_id": "g2", "move_number": 9, "fen": other}])
    assert oc.habit_objective(habit) is None
    habit = _habit([{"game_id": "g1", "move_number": 4, "fen": SCOTCH_FEN},
                    {"game_id": "g2", "move_number": 9, "fen": other},
                    {"game_id": "g3", "move_number": 4, "fen": SCOTCH_FEN}])
    obj = oc.habit_objective(habit)
    assert obj["games"] == 2 and obj["game_ids"] == ["g1", "g3"]


def test_an_illegal_move_is_never_drawn():
    habit = _habit([{"game_id": "g1", "move_number": 4, "fen": SCOTCH_FEN},
                    {"game_id": "g2", "move_number": 4, "fen": SCOTCH_FEN}], better="Qxh7")
    assert oc.habit_objective(habit) is None


def test_the_lesson_idea_must_be_for_this_position():
    # Bc4 is taught in the Italian, but from the start position it is not
    # even legal; the idea must not be borrowed.
    assert oc.authored_idea_at("italian-game", chess.STARTING_FEN, "Bc4") is None


# ── the whole read ──────────────────────────────────────────────────────────

def _student(mastery=()):
    games = [_game(i, "Scotch Game 3...exd4") for i in range(1, 7)]
    games += [_game(10, "Undefined"), _game(11, "Caro-Kann Defense", "black"),
              _game(12, "Scotch Game", platform="coach")]
    inst = [{"game_id": f"g{i}", "move_number": 4, "fen": SCOTCH_FEN} for i in (1, 2, 3)]
    return _DB(games=games, coach_files=[{"user_id": "u1", "openings": [_habit(inst)]}],
               mastery=mastery)


def test_the_page_read_is_honest_and_serialisable():
    out = asyncio.run(oc.build_opening_coach(_student(), "u1"))
    text = json.dumps(out)  # must not raise: no datetimes leak
    lower = text.lower()
    for banned in ("you know", "don't know", "don’t know", "win rate", "undefined"):
        assert banned not in lower, banned
    assert out["schema"] == oc.SCHEMA
    assert out["assessment"]["games_read"] == 8  # the coach game is excluded
    rec = out["recommendation"]
    assert rec["objective"]["kind"] == "early_decision"
    assert len(rec["evidence"]) >= oc.MIN_GAMES_FOR_AGAIN
    assert {a["kind"] for a in rec["board"]["arrows"]} <= set(oc.ARROW_KINDS)
    assert rec["status"] == "new"
    families = out["repertoire"]["white"] + out["repertoire"]["black"]
    assert sum(f["games"] for f in families) == 7  # unnamed game not in a family
    assert "assessment" in out and "uncertainty" in out["assessment"]


def test_a_chess_variant_is_never_one_of_the_students_openings():
    games = [_game(i, name) for i, name in enumerate(
        ["Racing Kings - None", "Chess960 - None", "Atomic - None", "Antichess - None"] * 2)]
    text = json.dumps(asyncio.run(oc.build_opening_coach(_DB(games=games), "u1")))
    for name in ("Racing", "960", "Atomic", "Antichess"):
        assert name not in text


def test_no_games_means_no_recommendation_and_says_so():
    out = asyncio.run(oc.build_opening_coach(_DB(), "u1"))
    assert out["recommendation"] is None
    assert out["assessment"]["games_read"] == 0
    assert out["assessment"]["uncertainty"]


def test_coach_route_is_declared_before_the_opening_key_route():
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "routes", "openings.py"), encoding="utf-8").read()
    assert src.index('"/openings/coach"') < src.index('"/openings/{opening_key}"')


def test_the_home_hook_reports_activity_without_claiming_improvement():
    mastery = [{"user_id": "u1", "opening_key": "scotch-game", "lesson_views": 1,
                "last_viewed": NOW - timedelta(hours=3),
                "white_independent_practice_completions": 1,
                # the status value opening_mastery_tracker writes
                "last_practice_evidence": {"player_color": "white", "status": "independent_practice",
                                           "recorded_at": NOW - timedelta(hours=2)}}]
    hook = asyncio.run(oc.opening_hook(_student(mastery), "u1"))
    json.dumps(hook)
    assert hook["last_activity"]["kind"] == "practised_alone"
    assert "improv" not in json.dumps(hook).lower()
    hook = asyncio.run(oc.opening_hook(_student(), "u1"))
    assert hook["candidate"]["topic_key"] == "opening:white:e4 Nf3:Ng5"
    assert hook["last_activity"] is None


SCOTCH_PGN = '[Event "x"]\n\n1. e4 e5 2. Nf3 Nc6 3. d4 exd4 4. Ng5 *\n'


def _lesson_student():
    db = _student()
    for g in db.games.rows:
        if g["game_id"] == "g1":
            g["pgn"] = SCOTCH_PGN
    return db


def test_the_lesson_opens_on_the_students_own_position():
    from services.opening_lesson_plan import build_lesson_plan
    key = "opening:white:e4 Nf3:Ng5"
    plan = asyncio.run(build_lesson_plan(_lesson_student(), "u1", "scotch-game",
                                         player_color="white", objective=key))
    first = plan["chapters"][0]
    assert first["key"] == "your_game" and first["objective_key"] == key
    board = chess.Board()
    for step in first["play"]:
        board.push_san(step["move"])  # every move legal from the start
    assert first["play"][-1]["move"] == "Bc4"
    assert first["play"][-1]["ask"]
    assert plan["personalised"] is True


def test_a_forged_or_mismatched_objective_never_reaches_the_board():
    from services.opening_lesson_plan import build_lesson_plan
    for key, colour in (("opening:white:e4 Nf3:Qh5", "white"),
                        ("opening:white:e4 Nf3:Ng5", "black")):
        plan = asyncio.run(build_lesson_plan(_lesson_student(), "u1", "scotch-game",
                                             player_color=colour, objective=key))
        assert all(c.get("objective_key") is None for c in plan["chapters"])


def test_the_recommendation_links_the_lesson_to_the_objective():
    out = asyncio.run(oc.build_opening_coach(_lesson_student(), "u1"))
    href = out["recommendation"]["cta"]["href"]
    assert href.startswith("/openings/") and "objective=opening%3Awhite%3Ae4%20Nf3%3ANg5" in href
    assert out["recommendation"]["board"]["line_san"] == ["e4", "e5", "Nf3", "Nc6", "d4", "exd4"]


# ── where the game leaves the lesson ────────────────────────────────────────

def test_leave_point_names_who_left_the_lesson_and_where():
    index = oc.lesson_index("scotch_game")
    if not index:
        pytest.skip("scotch lesson not publishable in this checkout")
    lp = oc.leave_point(SCOTCH_PGN, index, "white")
    assert lp and lp["by"] == "student" and lp["san"] == "Ng5"
    assert lp["line_san"] == ["e4", "e5", "Nf3", "Nc6", "d4", "exd4"]
    # The same game seen from Black: the opponent is the one who left.
    lp = oc.leave_point(SCOTCH_PGN, index, "black")
    assert lp["by"] == "opponent" and lp["san"] == "Ng5"


def _walk_db(cp):
    games = [_game(i, "Scotch Game", pgn=SCOTCH_PGN) for i in (1, 2, 3)]
    rows = [{"game_id": f"g{i}", "stockfish_analysis": {"move_evaluations": [
        {"fen_before": SCOTCH_FEN, "move": "Ng5", "best_move": "Bc4", "cp_loss": cp,
         "is_opponent_move": False}]}} for i in (1, 2, 3)]
    db = _DB(games=games)
    db.game_analyses = _Coll(rows)
    return db


def test_leaving_the_lesson_is_an_objective_only_when_it_costs():
    grouped = oc.group_games(_walk_db(0).games.rows)
    if not oc.lesson_index("scotch_game"):
        pytest.skip("scotch lesson not publishable in this checkout")
    dates = {f"g{i}": NOW for i in (1, 2, 3)}
    costly = asyncio.run(oc.walked_objectives(_walk_db(300), "u1", grouped["families"], dates, 1200))
    assert len(costly) == 1 and costly[0]["kind"] == "after_book"
    assert costly[0]["played_san"] == "Ng5" and costly[0]["better_san"] == "Bc4"
    assert costly[0]["games"] == 3
    cheap = asyncio.run(oc.walked_objectives(_walk_db(10), "u1", grouped["families"], dates, 1200))
    assert cheap == []


def _surprise_walk(answers):
    """Black meets 5.Ng5 in three games; (answer, what it cost) for each."""
    games = [_game(i, "Scotch Game", "black", pgn=SCOTCH_PGN) for i in (1, 2, 3)]
    board = chess.Board(SCOTCH_FEN)
    board.push_san("Ng5")
    rows = [{"game_id": f"g{i}", "stockfish_analysis": {"move_evaluations": [
        {"fen_before": board.fen(), "move": mv, "best_move": "d5", "cp_loss": cp,
         "is_opponent_move": False}]}} for i, (mv, cp) in enumerate(answers, 1)]
    db = _DB(games=games)
    db.game_analyses = _Coll(rows)
    grouped = oc.group_games(games)
    return asyncio.run(oc.walked_objectives(
        db, "u1", grouped["families"], {f"g{i}": NOW for i in (1, 2, 3)}, 1200))


def test_a_good_answer_is_not_blamed_for_a_bad_one_in_the_same_spot():
    if not oc.lesson_index("scotch_game"):
        pytest.skip("scotch lesson not publishable in this checkout")
    # Answered well twice and badly once: nothing to teach about the good move.
    assert _surprise_walk([("Be7", 5), ("Be7", 5), ("h6", 600)]) == []
    # No usual answer: the one that cost is taught, from the game it was in.
    found = _surprise_walk([("Be7", 5), ("Qe7", 10), ("h6", 600)])
    assert [o["played_san"] for o in found] == ["h6"]
    assert found[0]["example_game_id"] == "g3" and found[0]["review_url"].startswith("/game/g3")
    assert found[0]["played_games"] == 1 and found[0]["avg_cost"] == 600


# ── what the player reads: plain English, no numbers (Mohit, 2026-09-25) ────

import re  # noqa: E402

JARGON = ("material", "initiative", "prophylaxis", "tempo", "zwischenzug",
          "fianchetto", "outpost", "counterplay", "compensation", "theory")


def _player_strings(out):
    a = out["assessment"]
    yield from [a["headline"], *(a["body"] or [])]
    if a.get("uncertainty"):
        yield a["uncertainty"]
    rec = out.get("recommendation")
    if rec:
        yield rec["objective"]["title"]
        yield rec["objective"]["why"]
        yield rec["cta"]["label"]
    for d in out["recent_developments"]:
        yield d["text"]
    yield from out["unsupported"]


def _assert_plain(text, names=()):
    for n in names:
        text = text.replace(n, "Name")
    # The name of a square is the one thing with a digit in it the coach may
    # say, so a student's move can be named ("your bishop on f5", 2026-12-09).
    text = re.sub(r"\bon [a-h][1-8]\b", "there", text)
    assert not re.search(r"\d", text), text
    assert "%" not in text, text
    for term in JARGON:
        assert term not in text.lower(), (term, text)
    for sentence in [x for x in re.split(r"[.?!:]", text) if x.strip()]:
        assert len(sentence.split()) <= 12, ("sentence too long", sentence)
    for word in re.sub(r"[^\w' -]", " ", text).split():
        assert len(word) <= 10, ("word too long", word, text)


def _names(out):
    return [f["name"] for f in out["repertoire"]["white"] + out["repertoire"]["black"]]


@pytest.mark.parametrize("make", [
    lambda: _student(),
    lambda: _lesson_student(),
    lambda: _walk_db(300),
    lambda: _DB(),
    lambda: _DB(games=[_game(i, "Italian Game") for i in range(1, 8)]),
])
def test_no_number_or_hard_word_reaches_the_player(make):
    db = make()
    if not hasattr(db, "game_analyses"):
        db.game_analyses = _Coll()
    out = asyncio.run(oc.build_opening_coach(db, "u1"))
    for text in _player_strings(out):
        _assert_plain(text, _names(out))


def test_the_lesson_chapter_from_your_games_is_plain():
    from services.opening_lesson_plan import build_lesson_plan
    db = _lesson_student()
    db.game_analyses = _Coll()
    plan = asyncio.run(build_lesson_plan(db, "u1", "scotch-game", player_color="white",
                                         objective="opening:white:e4 Nf3:Ng5"))
    chapter = plan["chapters"][0]
    _assert_plain(chapter["coach_intro"])
    for step in chapter["play"]:
        for field in ("say", "ask", "if_wrong"):
            if step.get(field):
                _assert_plain(step[field])


def test_the_watch_link_is_offered_for_the_teaching_position():
    from urllib.parse import parse_qs, urlparse
    out = asyncio.run(oc.build_opening_coach(_lesson_student(), "u1"))
    w = out["recommendation"]["practice"]["watch_with_coach"]
    assert w["available"] is None  # checked by the page, never guessed
    q = parse_qs(urlparse(w["availability_url"]).query)
    assert q["fen"] == [SCOTCH_FEN] and q["move"] == ["Bc4"] and q["color"] == ["white"]
    assert parse_qs(urlparse(w["href"]).query)["back"][0].startswith("/openings/scotch-game")


# ── the words name the move, what it allows and what the better one is for ──

BISHOP_FEN = "rnbqkbnr/ppp1pppp/3p4/8/3P4/2N5/PPP1PPPP/R1BQKBNR b KQkq - 0 2"


def test_the_student_is_told_what_their_move_allows():
    why = oc._objective_text({"fen": BISHOP_FEN, "played_san": "Bf5", "better_san": "Nf6",
                              "reply_san": "e4", "games": 3}, "X", None)["why"]
    assert why == ("You put your bishop on f5 here, more than once. "
                   "Then the pawn on e4 hits your bishop. "
                   "The better move brings out your knight.")
    _assert_plain(why)


@pytest.mark.parametrize("reply", [None, "a3", "Qh9", "Nf3"])
def test_a_reason_that_cannot_be_proved_is_not_given(reply):
    why = oc._objective_text({"fen": BISHOP_FEN, "played_san": "Bf5", "better_san": "Nf6",
                              "reply_san": reply, "games": 3}, "X", None)["why"]
    assert "Then" not in why and "It cost you." in why


def test_a_threat_that_can_simply_be_taken_is_not_a_threat():
    # The same pawn push, but Black's pawn on d5 can take it.
    fen = BISHOP_FEN.replace("ppp1pppp/3p4/8", "ppp1pppp/8/3p4")
    assert oc.what_it_allows(fen, "Bf5", "Nf6", "e4") is None


def test_a_threat_the_better_move_allows_too_is_not_blamed_on_the_move():
    # Bd3 hits nothing new; e5 forks d6 and f6 whichever quiet move is played.
    fen = "rnbqkb1r/pppppppp/5n2/8/3PP3/8/PPP2PPP/RNBQKBNR b KQkq - 0 2"
    assert oc.what_it_allows(fen, "a6", "Nc6", "e5") is None   # hits the knight either way
    assert "pawn on e5 hits your knight" in oc.what_it_allows(fen, "a6", "Nd5", "e5")


@pytest.mark.parametrize("fen,played,reply,says", [
    ("rnb1kbnr/pppp1ppp/8/4p2q/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 0 3", "Qxf3", "Qxf3", None),  # took first
    ("rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2", "a6", "a3", None),
    ("rnbqkbnr/pppp1ppp/8/4p3/8/5P2/PPPPP1PP/RNBQKBNR w KQkq - 0 2", "g4", "Qh4#",
     "Then your opponent has checkmate."),
    ("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2", "Bb5", "c6",
     "Then the pawn on c6 hits your bishop."),
    ("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2", "Ba6", "bxa6",
     "Then your opponent takes your bishop for free."),
])
def test_each_thing_a_reply_can_do(fen, played, reply, says):
    fact = oc._reply_fact(fen, played, reply)
    assert (fact[1] if fact else None) == says
    if says:
        _assert_plain(says)


@pytest.mark.parametrize("fen,better,says", [
    ("r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4", "O-O",
     "The better move is to castle. Your king gets safe."),
    ("rnbqkbnr/ppp2ppp/8/3pp3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 3", "Nxe5",
     "The better move takes a pawn."),
    ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "e4",
     "The better move puts a pawn in the centre."),
    ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "h3",
     "The better move puts your pawn on h3."),
])
def test_what_the_better_move_is_for(fen, better, says):
    assert oc.what_better_does(fen, "a3", better) == says
    _assert_plain(says)


# ── the top of the page: today's session, and why that one ──────────────────

def test_the_engine_line_of_the_students_own_game_reaches_the_words():
    db = _walk_db(300)
    for doc in db.game_analyses.rows:
        for row in doc["stockfish_analysis"]["move_evaluations"]:
            if row.get("move") == "Ng5":
                row["pv_after_played"] = ["h6", "Nf3"]
    why = asyncio.run(oc.build_opening_coach(db, "u1"))["recommendation"]["objective"]["why"]
    assert "You put your knight on g5" in why and "on h6 hits your knight" in why


def test_the_page_says_what_today_is_for_and_why_not_the_one_they_play_more():
    db = _walk_db(300)
    db.games.rows += [_game(i, "Ponziani Opening") for i in range(50, 60)]
    for g in db.games.rows:
        g["is_analyzed"] = True
    out = asyncio.run(oc.build_opening_coach(db, "u1"))
    a = out["assessment"]
    assert a["body"][0] == "Today we work on the Scotch Game as White."
    assert a["body"][1].startswith("You play the ")
    assert "mostly" not in json.dumps(a) and "left out" not in json.dumps(a)
    assert a["state"] == "ready"


def test_games_not_yet_analysed_are_not_called_clean():
    games = [_game(i, "Ponziani Opening") for i in range(1, 8)]
    db = _DB(games=games)
    db.game_analyses = _Coll()
    out = asyncio.run(oc.build_opening_coach(db, "u1"))
    assert out["assessment"]["headline"] == "I have not been through your moves yet."
    assert "No early move" not in json.dumps(out)
    assert {f["early_decisions"] for f in out["repertoire"]["white"]} == {"too_few_games"}


@pytest.mark.parametrize("platforms,user,state,says", [
    ([], {}, "no_games", "Connect your games"),
    (["coach"], {}, "coach_games_only", "our games together"),
    ([], {"chess_com_username": "x"}, "linked_no_games", "no games are here yet"),
    (["coach", "lichess"], {}, "ready", None),
])
def test_a_student_with_no_games_here_is_told_the_real_reason(platforms, user, state, says):
    db = _DB(games=[_game(i, "Italian Game", platform=p) for i, p in enumerate(platforms, 1)])
    db.game_analyses = _Coll()
    db.users = _Coll([{"user_id": "u1", **user}])
    a = asyncio.run(oc.build_opening_coach(db, "u1"))["assessment"]
    assert a["state"] == state
    assert (says in a["headline"]) if says else ("Connect" not in a["headline"])
    for text in (a["headline"], *a["body"]):
        _assert_plain(text)


# ── whose choice an opening is ──────────────────────────────────────────────

@pytest.mark.parametrize("name,colour,whose", [
    ("Scandinavian Defense", "white", "opponent"), ("Scandinavian Defense", "black", "you"),
    ("Italian Game", "white", "you"), ("Italian Game", "black", "opponent"),
    ("Philidor Defense", "white", "opponent"), ("Sicilian Najdorf", "black", "you"),
    ("Four Knights Game", "white", None), ("Nonsense", "white", None),
])
def test_an_opening_is_played_or_faced(name, colour, whose):
    assert oc.chosen_by({"name": name, "player_color": colour}) == whose


def test_the_opponents_choice_is_never_called_the_students():
    db = _DB(games=[_game(i, "Scandinavian Defense") for i in range(1, 8)])
    db.game_analyses = _Coll()
    out = asyncio.run(oc.build_opening_coach(db, "u1"))
    (fam,) = out["repertoire"]["white"]
    assert fam["chosen_by"] == "opponent"
    if out["recommendation"]:
        assert "You play the Scandinavian" not in out["recommendation"]["objective"]["why"]
