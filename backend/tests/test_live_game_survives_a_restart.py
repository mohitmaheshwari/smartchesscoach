"""A live Lichess game is still playable after the backend restarts.

The guard row is durable; `_GAMES` and the stream that feeds it are not. So a
deploy in the middle of somebody's game used to leave them in the worst of
both worlds: still locked out of the whole site by the row, and with no game
to play, because /move, /resign, /abort and /draw all read `_GAMES` first and
answer "There is no game in progress.", and /state answers `playing: false`,
so the board and the Resign button were not even on the screen.

Mohit's own account, 21 Dec. These are the tests for picking the game back up.
"""
import asyncio

import pytest

from services import lichess_board_play as play


PLAYER = "u_live"
GAME_ID = "DgxkOvcS"


class _Cursor:
    def __init__(self, rows):
        self._rows = list(rows)

    def __aiter__(self):
        async def go():
            for row in self._rows:
                yield row
        return go()


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def find(self, *_a, **_k):
        return _Cursor(self._rows)


class _Users:
    def __init__(self, doc):
        self._doc = doc

    async def find_one(self, *_a, **_k):
        return self._doc


class _Db:
    def __init__(self, rows, user_doc):
        self._rows = _Rows(rows)
        self.users = _Users(user_doc)

    def __getitem__(self, name):
        assert name == "lichess_live_play"
        return self._rows


# The autouse fixture below stubs the stream for every test. One test needs
# the real one, so it is kept here, at import, before any patching.
REAL_STREAM = play._run_game_stream


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    play._GAMES.clear()
    play._TASKS.clear()
    started = []

    async def never_streams(db, user_id, token, game_id):
        started.append((user_id, token, game_id))

    monkeypatch.setattr(play, "_run_game_stream", never_streams)
    yield started
    play._GAMES.clear()
    play._TASKS.clear()


def row(user_id=PLAYER, game_id=GAME_ID):
    return {"user_id": user_id, "lichess_game_id": game_id}


def user(token="tok_abc", username="MohitPlays"):
    doc = {}
    if token:
        doc["lichess_token"] = token
    if username:
        doc["lichess_username"] = username
    return doc


def tell_us_our_colour(user_id=PLAYER, ours="black", moves="e2e4 e7e5"):
    """What the re-opened stream sends first: gameFull, naming both players.

    Until this arrives the game is not playable, on purpose, so a test that
    wants to move or resign has to go through it -- the real sequence.
    """
    play._apply_game_event(user_id, {
        "type": "gameFull",
        "white": {"id": "someone_else" if ours == "black" else "mohitplays"},
        "black": {"id": "mohitplays" if ours == "black" else "someone_else"},
        "state": {"moves": moves, "status": "started"},
    })


async def _settle():
    # resume_live_games starts the stream as a task.
    for _ in range(4):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_a_playing_row_is_picked_back_up(clean):
    count = await play.resume_live_games(_Db([row()], user()))
    await _settle()

    assert count == 1
    # Read through _GAMES, not current_game: until Lichess says which end of
    # the board we have, current_game hides it on purpose.
    game = play._GAMES.get(PLAYER)
    assert game is not None, "the game must be back, or there is nothing to resign"
    assert game.game_id == GAME_ID
    assert clean == [(PLAYER, "tok_abc", GAME_ID)], "the stream must be re-opened"


@pytest.mark.asyncio
async def test_resign_works_again_after_the_restart(monkeypatch, clean):
    """The point of the whole thing."""
    posted = []

    async def fake_post(token, path):
        posted.append(path)
        return {"ok": True}

    monkeypatch.setattr(play, "_board_post", fake_post)

    with pytest.raises(play.LichessPlayError):
        await play.resign(PLAYER, "tok_abc")  # before: nothing to resign

    await play.resume_live_games(_Db([row()], user()))
    await _settle()
    tell_us_our_colour()
    await play.resign(PLAYER, "tok_abc")
    assert posted == [f"{GAME_ID}/resign"]


@pytest.mark.asyncio
async def test_moves_work_again_after_the_restart(monkeypatch, clean):
    posted = []

    async def fake_post(token, path):
        posted.append(path)
        return {"ok": True}

    monkeypatch.setattr(play, "_board_post", fake_post)
    await play.resume_live_games(_Db([row()], user()))
    await _settle()
    tell_us_our_colour()
    await play.play_move(PLAYER, "tok_abc", "e2e4")
    assert posted == [f"{GAME_ID}/move/e2e4"]


@pytest.mark.asyncio
async def test_the_side_of_the_board_is_not_guessed(clean):
    """Nobody has told us which end we have yet, so nothing claims to know."""
    await play.resume_live_games(_Db([row()], user()))
    await _settle()
    assert play._GAMES[PLAYER].color_known is False


@pytest.mark.asyncio
async def test_lichess_tells_us_which_side_we_are(clean):
    await play.resume_live_games(_Db([row()], user(username="MohitPlays")))
    await _settle()
    play._apply_game_event(PLAYER, {
        "type": "gameFull",
        "white": {"id": "someone_else"},
        "black": {"id": "mohitplays"},
        "state": {"moves": "e2e4 e7e5", "status": "started"},
    })
    game = play.current_game(PLAYER)
    assert (game.color, game.color_known) == ("black", True)
    assert game.moves == "e2e4 e7e5"


@pytest.mark.asyncio
async def test_a_game_naming_neither_side_as_us_is_dropped(clean):
    """Better no game than a board the wrong way round."""
    await play.resume_live_games(_Db([row()], user(username="MohitPlays")))
    await _settle()
    play._apply_game_event(PLAYER, {
        "type": "gameFull",
        "white": {"id": "stranger_one"},
        "black": {"id": "stranger_two"},
        "state": {"moves": "", "status": "started"},
    })
    assert play.current_game(PLAYER) is None


@pytest.mark.asyncio
async def test_a_colour_we_were_told_is_never_overwritten(clean):
    """A game this process started itself knows its side from gameStart."""
    play._GAMES[PLAYER] = play.LiveGame(
        user_id=PLAYER, game_id=GAME_ID, color="white", initial_fen="startpos",
    )
    play._apply_game_event(PLAYER, {
        "type": "gameFull",
        "white": {"id": "stranger_one"},
        "black": {"id": "stranger_two"},
        "state": {"moves": "", "status": "started"},
    })
    assert play.current_game(PLAYER).color == "white"


@pytest.mark.asyncio
async def test_an_account_with_no_token_is_left_alone(clean):
    count = await play.resume_live_games(_Db([row()], user(token="")))
    await _settle()
    assert count == 0
    assert play.current_game(PLAYER) is None
    assert clean == []


@pytest.mark.asyncio
async def test_an_account_with_no_lichess_username_is_left_alone(clean):
    """Without our own id, gameFull cannot tell us our side. Do not guess."""
    count = await play.resume_live_games(_Db([row()], user(username="")))
    await _settle()
    assert count == 0
    assert play.current_game(PLAYER) is None


@pytest.mark.asyncio
async def test_a_game_this_process_already_follows_is_not_resumed_twice(clean):
    play._GAMES[PLAYER] = play.LiveGame(
        user_id=PLAYER, game_id=GAME_ID, color="white", initial_fen="startpos",
    )
    count = await play.resume_live_games(_Db([row()], user()))
    await _settle()
    assert count == 0
    assert clean == [], "a second stream on one game would double every event"


@pytest.mark.asyncio
async def test_a_refused_stream_leaves_no_game_behind(monkeypatch):
    """A dead token, or a game Lichess will not serve.

    Leaving the half-built entry would be worse than the fault the resume
    fixes: /state would answer `playing: true` with a placeholder colour, and
    the student could not look for another opponent until the next restart.
    """
    play._GAMES.clear()
    play._TASKS.clear()
    import httpx

    class _Refused:
        status_code = 403

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

    class _Client:
        def __init__(self, *_a, **_k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        def stream(self, *_a, **_k):
            return _Refused()

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    monkeypatch.setattr(play, "_run_game_stream", REAL_STREAM)
    await play.resume_live_games(_Db([row()], user()))
    for _ in range(8):
        await asyncio.sleep(0)

    assert play._GAMES.get(PLAYER) is None, "the entry must not be left behind"
    assert play.current_game(PLAYER) is None
    play._GAMES.clear()
    play._TASKS.clear()


@pytest.mark.asyncio
async def test_a_drop_before_the_colour_arrives_leaves_no_game(monkeypatch, clean):
    """The stream opened and then died with nothing useful said."""
    await play.resume_live_games(_Db([row()], user()))
    await _settle()
    assert play._GAMES.get(PLAYER) is not None

    # What the stream's own `finally` does when it ends without a colour.
    game = play._GAMES[PLAYER]
    assert game.color_known is False
    play._GAMES.pop(PLAYER, None)
    assert play.current_game(PLAYER) is None


@pytest.mark.asyncio
async def test_an_unresolved_game_is_not_served_or_played(monkeypatch, clean):
    """Between the resume and gameFull nobody may see or move in this game."""
    await play.resume_live_games(_Db([row()], user()))
    await _settle()

    assert play._GAMES.get(PLAYER) is not None, "the stream still needs its entry"
    assert play.current_game(PLAYER) is None, (
        "a placeholder colour must never reach the board")

    # Nothing below may touch the network. The release run caught this very
    # test passing locally for the wrong reason: the move went THROUGH to
    # Lichess and failed there, which looked like a refusal. In the sealed
    # run it raised httpx.ConnectError and the test failed, correctly.
    async def must_not_be_called(_token, path):
        raise AssertionError(f"an unresolved game must not reach Lichess: {path}")

    monkeypatch.setattr(play, "_board_post", must_not_be_called)
    for call in (
        play.play_move(PLAYER, "tok_abc", "e2e4"),
        play.resign(PLAYER, "tok_abc"),
        play.abort(PLAYER, "tok_abc"),
        play.handle_draw(PLAYER, "tok_abc", True),
    ):
        with pytest.raises(play.LichessPlayError, match="picking your game back up"):
            await call


@pytest.mark.asyncio
async def test_a_second_game_cannot_start_under_an_unresolved_one(clean):
    await play.resume_live_games(_Db([row()], user()))
    await _settle()
    with pytest.raises(play.LichessPlayError, match="already have a game"):
        await play.start_seek(None, PLAYER, "tok_abc", "10+0")


@pytest.mark.asyncio
async def test_no_database_is_not_an_error(clean):
    assert await play.resume_live_games(None) == 0
