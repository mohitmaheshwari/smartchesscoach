"""'When it would not work' on the study page (services/teaching_games.find_contrast).

The line is the Fried Liver (data/traps.json): 5...Nxd5 allows 6.Nxf7; after
the sound 5...Na5, 6.Nxf7 Kxf7 just loses the knight. Checked with Stockfish
17 at depth 14 on 14 Dec 2026; the stand-in engine below replays that verdict
so the rules are tested without a binary.
"""
import asyncio
import os

import chess
import chess.engine
import pytest

from services import teaching_games as tg

PGN = "1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 4. Ng5 d5 5. exd5 Nxd5 6. Nxf7 Kxf7 *"


def _puzzle():
    b = chess.Board()
    for san in "e4 e5 Nf3 Nc6 Bc4 Nf6 Ng5 d5 exd5".split():
        b.push_san(san)
    return {"puzzle_id": "fl1", "fen": b.fen(), "moves": "f6d5 g5f7", "pgn": PGN}


def _score(cp_white):
    return chess.engine.PovScore(chess.engine.Cp(cp_white), chess.WHITE)


class StandIn:
    """Scores from White's side, keyed by position. `before` lists the
    defender's candidates best first, as the engine's multipv would."""

    def __init__(self, before_lines, after_defence_best, after_idea, reply):
        self.before_lines, self.best, self.after_idea, self.reply = before_lines, after_defence_best, after_idea, reply

    def analyse(self, board, limit, multipv=None):
        if multipv:
            return [{"pv": [board.parse_san(san)], "score": _score(cp)} for san, cp in self.before_lines]
        if board.turn == chess.WHITE:          # after the defence, White to move
            return {"score": _score(self.best), "pv": []}
        pv, b = [], board.copy()
        for san in self.reply:
            mv = b.parse_san(san)
            pv.append(mv)
            b.push(mv)
        return {"score": _score(self.after_idea), "pv": pv}


def _find(engine):
    return tg.find_contrast(engine, *tg.contrast_inputs(PGN, _puzzle()))


def test_inputs_are_the_position_before_the_mistake_the_mistake_and_the_idea():
    before, mistake, idea = tg.contrast_inputs(PGN, _puzzle())
    assert before.turn == chess.BLACK and before.san(mistake) == "Nxd5"
    b = before.copy()
    b.push(mistake)
    assert b.san(idea) == "Nxf7"


def test_a_sound_defence_that_makes_the_idea_fail_is_the_contrast():
    c = _find(StandIn([("Na5", -20), ("Nxd5", 150)], after_defence_best=-20, after_idea=-250,
                      reply=["Kxf7", "Be2", "Qxd5"]))
    assert (c["defence"], c["mistake"], c["idea"], c["reply"][0]) == ("Na5", "Nxd5", "Nxf7", "Kxf7")
    assert c["material"] == "loses"
    words = tg.contrast_words(c, "white")
    assert words["question"] == "Suppose Black had played Na5 instead of Nxd5. Would Nxf7 still work?"
    assert words["answer"].startswith("No. After Na5, Nxf7 runs into Kxf7.")
    assert not any(ch.isdigit() for ch in words["answer"].replace("Nxf7", "").replace("Kxf7", "")
                   .replace("Na5", "").replace("Nxd5", ""))


def test_no_contrast_when_the_idea_still_works_after_the_defence():
    assert _find(StandIn([("Na5", -20)], after_defence_best=200, after_idea=180, reply=["Kxf7"])) is None


def test_no_contrast_from_a_bad_defence():
    # The only alternative to the mistake is itself much worse for Black.
    assert _find(StandIn([("Nxd5", 150), ("Na5", 400)], after_defence_best=-20, after_idea=-250,
                         reply=["Kxf7"])) is None


def test_contrast_is_computed_once_and_kept_on_the_game():
    calls = []

    class Coll:
        async def update_one(self, q, u):
            calls.append(u["$set"]["contrast"])

    class DB:
        def __getitem__(self, name):
            return Coll()

    doc = {**_puzzle(), "contrast": {"version": tg.CONTRAST_VERSION, "none": True}}
    assert asyncio.run(tg.contrast_for(DB(), doc)) is None and calls == []      # kept "none": no engine
    kept = {"version": tg.CONTRAST_VERSION, "defence": "Na5"}
    assert asyncio.run(tg.contrast_for(DB(), {**_puzzle(), "contrast": kept}))["defence"] == "Na5"


_SF = os.environ.get("CURRICULUM_TEST_STOCKFISH")


@pytest.mark.skipif(not _SF, reason="set CURRICULUM_TEST_STOCKFISH to a Stockfish binary")
def test_real_engine_finds_the_fried_liver_contrast():
    with chess.engine.SimpleEngine.popen_uci(_SF) as engine:
        c = _find(engine)
    assert c and c["defence"] == "Na5" and c["reply"][0] == "Kxf7"


def test_the_study_request_never_searches_it_queues_and_skips(monkeypatch):
    """No engine on a web request: the first open skips the step and the
    search runs in the background; the stored result shows next time."""
    stored = []

    class Coll:
        async def update_one(self, q, u):
            stored.append(u["$set"]["contrast"])

    class DB:
        def __getitem__(self, name):
            return Coll()

    monkeypatch.setattr(tg, "compute_contrast", lambda pgn, doc: {"version": tg.CONTRAST_VERSION, "defence": "Na5"})

    async def go():
        first = await tg.contrast_for(DB(), _puzzle(), compute=False)
        assert first is None and "fl1" in tg._CONTRAST_JOBS
        await tg._CONTRAST_JOBS["fl1"]
        return first

    assert asyncio.run(go()) is None
    assert stored == [{"version": tg.CONTRAST_VERSION, "defence": "Na5"}]
    assert "fl1" not in tg._CONTRAST_JOBS
