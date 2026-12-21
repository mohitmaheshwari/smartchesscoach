"""Watch phase 2, step 3: "another game with this idea" at a stop
(docs/watch_explore_and_other_games_scope.md, part B; coordinator decision (a), 2026-12-22).

V1 offers only a missed mate in one, from the prover's move_observations rows, and only when
the stop is the student's own missed mate in one. Every row is checked again on the board.
Positions here are hand-built; no student game is used."""
import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException

from routes import coach_watch as r
from tests.test_watch_games import _stop, _view, _writing  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]

# White to move: Ra8 mates on the back rank. h3 was played.
STOP_FEN = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
# Another game: Rd8 mates; the student played h3.
ROW_FEN = "6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1"


def _line(label, san, happened=False):
    return {"label": label, "san": san, "line_san": [san], "happened": happened, "trade_done": True}


def _mate_stop(**kw):
    stop = {"ply": 40, "status": "passed", "fen": STOP_FEN, "is_user": True, "kinds": ["played_vs_stronger"],
            "ideas": ["mate_in_one"], "branches": [_line("played", "h3", True), _line("best", "Ra8#")]}
    stop.update(kw)
    return stop


def _row(game_id="g2", move_number=25, **kw):
    row = {"user_id": "u", "game_id": game_id, "move_number": move_number, "color": "white",
           "fen_before": ROW_FEN, "move_uci": "h2h3", "derived_at": "2026-12-01",
           "tactic_opportunity": {"mate_in_one": {"fires": True, "chances": ["d1d8"]}}}
    row.update(kw)
    return row


class _Cursor:
    def __init__(self, rows, calls):
        self.rows, self.calls = rows, calls

    def sort(self, key, direction):
        self.calls.append(("sort", key, direction))
        return self

    def limit(self, n):
        self.calls.append(("limit", n))
        self.rows = self.rows[:n]
        return self

    async def to_list(self, n):
        return list(self.rows)


class _Rows:
    def __init__(self, rows):
        self.rows, self.calls = rows, []

    def find(self, flt, proj):
        self.calls.append(("find", flt))
        # The fake honours the two filter keys the route sends.
        rows = [x for x in self.rows if x["user_id"] == flt["user_id"]
                and x["tactic_opportunity"]["mate_in_one"]["fires"] is flt["tactic_opportunity.mate_in_one.fires"]]
        return _Cursor(rows, self.calls)


class _One:
    def __init__(self, docs, key="game_id"):
        self.docs, self.key = docs, key

    async def find_one(self, flt, proj=None):
        for d in self.docs:
            if all(d.get(k) == v for k, v in flt.items()):
                return dict(d)
        return None


class _DB:
    def __init__(self, stop, rows, games=None):
        self.games = _One(games if games is not None else [
            {"game_id": "g1", "user_id": "u", "pgn": "1. e4 e5"},
            {"game_id": "g2", "user_id": "u", "pgn": "1. d4 d5"},
            {"game_id": "g3", "user_id": "u", "pgn": "1. c4 c5"},
            {"game_id": "theirs", "user_id": "someone", "pgn": "1. e4 c5"},
        ])
        self.watch_queue = _One([])
        self.watch_sessions = _One([{"game_id": "g1", "stops": [stop]},
                                    {"game_id": "theirs", "stops": [stop]}])
        self.move_observations = _Rows(rows)


class _Student:
    user_id = "u"


class _Reviewer:
    user_id = "rev"
    is_reviewer = True


def _ask(monkeypatch, stop=None, rows=None, games=None, user=_Student(), game_id="g1", exclude=None, on=True):
    db = _DB(stop or _mate_stop(), [_row()] if rows is None else rows, games)
    monkeypatch.setattr(r, "db", db)
    if on:
        monkeypatch.setenv(r.WATCH_SAME_IDEA_ENV, "1")
    else:
        monkeypatch.delenv(r.WATCH_SAME_IDEA_ENV, raising=False)
    return asyncio.run(r.same_idea(game_id, 40, exclude=exclude, user=user)), db


def test_the_switch_is_off_unless_it_is_1(monkeypatch):
    monkeypatch.delenv(r.WATCH_SAME_IDEA_ENV, raising=False)
    assert r.watch_same_idea_on() is False
    monkeypatch.setenv(r.WATCH_SAME_IDEA_ENV, "true")
    assert r.watch_same_idea_on() is False
    monkeypatch.setenv(r.WATCH_SAME_IDEA_ENV, "1")
    assert r.watch_same_idea_on() is True


def test_nothing_is_offered_while_the_switch_is_off(monkeypatch):
    out, db = _ask(monkeypatch, on=False)
    assert out == {"offer": None}
    assert db.move_observations.calls == []           # not even read


def test_a_missed_mate_stop_offers_another_game_with_a_missed_mate(monkeypatch):
    out, _ = _ask(monkeypatch)
    assert out == {"offer": {"game_id": "g2", "move": 25, "text": r.SAME_IDEA_TEXT}}


def test_the_card_text_has_no_numbers_dates_names_or_links():
    assert not any(ch.isdigit() for ch in r.SAME_IDEA_TEXT)
    assert "http" not in r.SAME_IDEA_TEXT and "/" not in r.SAME_IDEA_TEXT


def test_the_read_is_this_students_newest_rows_and_is_capped(monkeypatch):
    _, db = _ask(monkeypatch)
    calls = db.move_observations.calls
    assert calls[0] == ("find", {"user_id": "u", "tactic_opportunity.mate_in_one.fires": True})
    assert ("sort", "derived_at", -1) in calls
    assert ("limit", r.SAME_IDEA_ROWS) in calls


@pytest.mark.parametrize("stop", [
    _mate_stop(branches=[_line("played", "h3", True), _line("best", "Rb1")]),   # the better move does not mate
    _mate_stop(is_user=False),                                    # the opponent's move
    _mate_stop(kinds=["good_find"]),                              # a good move the student found
    _mate_stop(kinds=["looks_free"]),
    _mate_stop(ideas=["fork"]),                                   # the picker did not call it mate
    _mate_stop(branches=[_line("played", "h3", True)]),                          # no better line
    _mate_stop(branches=[_line("played", "h3", True), _line("best", "Ra9")]),    # not a move at all
    _mate_stop(branches=[_line("played", "Ra8#", True), _line("best", "h3")]),   # only the game's move mates
])
def test_only_the_students_own_missed_mate_in_one_gets_an_offer(monkeypatch, stop):
    out, db = _ask(monkeypatch, stop=stop)
    assert out == {"offer": None}
    assert db.move_observations.calls == []


def test_the_better_line_is_found_by_its_label_not_its_place(monkeypatch):
    stop = _mate_stop(branches=[_line("played", "h3", True), _line("your_level", "Rb1"), _line("stronger", "Ra8#")])
    out, _ = _ask(monkeypatch, stop=stop)
    assert out["offer"]["game_id"] == "g2"


def test_a_their_gift_stop_with_a_mate_in_one_counts(monkeypatch):
    out, _ = _ask(monkeypatch, stop=_mate_stop(kinds=["their_gift"]))
    assert out["offer"]["game_id"] == "g2"


@pytest.mark.parametrize("bad", [
    {"tactic_opportunity": {"mate_in_one": {"fires": True, "chances": ["d1d7"]}}},   # legal, not mate
    {"tactic_opportunity": {"mate_in_one": {"fires": True, "chances": ["a1a8"]}}},   # not legal here
    {"tactic_opportunity": {"mate_in_one": {"fires": True, "chances": []}}},         # no chance kept
    {"color": "black"},                                                              # not the side to move
    {"move_uci": "d1d8"},                                                            # the mate was played
    {"fen_before": "6k1/5ppp/8/8/8/8/5PPP/R2R2K1 w - - 0 1",                         # another mate was played
     "move_uci": "a1a8", "tactic_opportunity": {"mate_in_one": {"fires": True, "chances": ["d1d8"]}}},
    {"fen_before": "not a fen"},
    {"move_number": None},
])
def test_a_row_that_fails_the_board_check_is_never_offered(monkeypatch, bad):
    out, _ = _ask(monkeypatch, rows=[_row(game_id="g2", **bad), _row(game_id="g3", move_number=31)])
    assert out["offer"] == {"game_id": "g3", "move": 31, "text": r.SAME_IDEA_TEXT}


def test_the_game_being_watched_and_excluded_games_are_skipped(monkeypatch):
    rows = [_row(game_id="g1"), _row(game_id="g2"), _row(game_id="g3", move_number=31)]
    out, _ = _ask(monkeypatch, rows=rows)
    assert out["offer"]["game_id"] == "g2"
    out, _ = _ask(monkeypatch, rows=rows, exclude="g2")
    assert out["offer"]["game_id"] == "g3"
    out, _ = _ask(monkeypatch, rows=rows, exclude="g2,g3")
    assert out == {"offer": None}


def test_a_variant_game_or_a_missing_game_is_skipped(monkeypatch):
    games = [{"game_id": "g1", "user_id": "u", "pgn": "1. e4 e5"},
             {"game_id": "g2", "user_id": "u", "pgn": '[Variant "Crazyhouse"]\n\n1. e4 e5'}]
    rows = [_row(game_id="g2"), _row(game_id="gone"), _row(game_id="g3")]
    out, _ = _ask(monkeypatch, rows=rows, games=games)
    assert out == {"offer": None}


def test_a_reviewer_watching_someone_elses_game_gets_no_offer(monkeypatch):
    out, db = _ask(monkeypatch, user=_Reviewer(), game_id="theirs",
                   rows=[_row(user_id="someone")])
    assert out == {"offer": None}
    assert db.move_observations.calls == []


def test_a_game_that_is_not_yours_is_not_found(monkeypatch):
    with pytest.raises(HTTPException) as e:
        _ask(monkeypatch, game_id="theirs")
    assert e.value.status_code == 404


def test_a_model_game_gets_no_offer(monkeypatch):
    out, _ = _ask(monkeypatch, game_id="model:abc")
    assert out == {"offer": None}


def test_both_compose_files_pass_the_switch_off_by_default():
    for name in ("docker-compose.yml", "docker-compose.prod.yml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "- WATCH_SAME_IDEA=${WATCH_SAME_IDEA:-0}" in text, name


def test_ready_and_partial_sessions_carry_the_switch(monkeypatch):
    from tests.test_watch_games import _db
    monkeypatch.setattr(r, "db", _db())
    monkeypatch.setattr(r, "public_session", _view)
    r._speed_cache.update(at=0.0, speed=None)
    monkeypatch.delenv(r.WATCH_SAME_IDEA_ENV, raising=False)
    assert asyncio.run(r._state("ready"))["session"]["same_idea"] is False
    monkeypatch.setenv(r.WATCH_SAME_IDEA_ENV, "1")
    assert asyncio.run(r._state("ready"))["session"]["same_idea"] is True
    _writing(monkeypatch, [_stop(14)], 30)
    monkeypatch.setenv(r.WATCH_SAME_IDEA_ENV, "1")
    assert asyncio.run(r._state("new"))["session"]["same_idea"] is True
