"""The end of a game on the second page is said at once; the work comes after."""

import asyncio
import threading
from types import SimpleNamespace

import routes.coach_play as play
from services import analysis_completion_evidence as evidence


def _ended(**extra):
    return {"session_id": "s1", "user_id": "u", "pwc2": True, "status": "completed",
            "experience_version": "unified_v1", "game_mode": "coach", "result": "win",
            "user_color": "white", "move_history": [{"move": "e4"}] * 6, **extra}


def _db(doc, games):
    async def session(*_a, **_k):
        return doc

    async def game(*_a, **_k):
        return games.pop(0) if games else None
    return SimpleNamespace(coach_sessions=SimpleNamespace(find_one=session),
                           games=SimpleNamespace(find_one=game))


def _last_words(monkeypatch, doc, games):
    async def never(**_kwargs):
        raise AssertionError("the student was made to wait for the whole game to be read")
    monkeypatch.setattr("services.postgame_analysis.analyze_postgame", never)
    monkeypatch.setattr(play, "db", _db(doc, games))
    return asyncio.run(play.get_postgame_reflection("s1", SimpleNamespace(user_id="u")))


def test_the_last_words_do_not_wait_for_the_analysis(monkeypatch):
    said = _last_words(monkeypatch, _ended(), [{"game_id": "coach_s1"}])
    assert said["unified_summary"]["story"] and said["result"] == "win"
    assert "coach_s1" in str(said["unified_summary"])


def test_the_review_link_waits_a_moment_for_the_game_to_be_kept(monkeypatch):
    said = _last_words(monkeypatch, _ended(), [None, None, {"game_id": "coach_s1"}])
    assert "coach_s1" in str(said["unified_summary"])


def test_a_game_too_short_to_keep_is_not_waited_for(monkeypatch):
    asked = [{"game_id": "coach_s1"}]
    said = _last_words(monkeypatch, _ended(move_history=[{"move": "e4"}]), asked)
    assert "coach_s1" not in str(said["unified_summary"]) and len(asked) == 1


def test_reading_the_game_does_not_stop_the_server(monkeypatch):
    """It froze every student for as long as one finished game took to read."""
    read_on = []

    class Enough(Exception):
        pass

    def slow(**_kwargs):
        read_on.append(threading.current_thread())
        raise Enough

    monkeypatch.setattr(evidence, "_prepare", slow)

    async def run():
        try:
            await evidence.complete_analyzed_game_evidence(
                None, user_id="u", game={}, analysis={}, context=None)
        except Enough:
            return threading.current_thread()
    assert read_on == [] and asyncio.run(run()) is not read_on[0]
