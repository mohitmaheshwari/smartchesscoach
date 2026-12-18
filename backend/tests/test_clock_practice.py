"""Clock practice (FOUNDATION/m9/9H_teach_the_clock_scope.md): positions from
his own games where the opponent had twice his time, graded safe and fast."""
import os
import re
import sys

import chess
import chess.engine

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import clock_practice as cp


def _pgn(moves, clocks, **headers):
    """A PGN with a [%clk] after every move."""
    head = "".join(f'[{k} "{v}"]\n' for k, v in headers.items())
    board, body = chess.Board(), []
    for i, (san, clk) in enumerate(zip(moves, clocks)):
        if board.turn == chess.WHITE:
            body.append(f"{board.fullmove_number}.")
        body.append(f"{san} {{[%clk {clk}]}}")
        board.push_san(san)
    return head + "\n" + " ".join(body) + " *\n"


# Rook endings reached fast: Black (the student) on far less time than White.
MOVES = ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Bxc6", "dxc6", "O-O", "f6"]
CLOCKS_SHORT = ["0:05:00", "0:01:00"] * 5      # White 5 min, Black 1 min


def test_moments_need_his_turn_the_move_and_twice_the_time():
    pgn = _pgn(MOVES, CLOCKS_SHORT)
    # from move 1, no ending filter: every Black turn after both clocks exist
    found = cp.clock_moments(pgn, chess.BLACK, from_move=1, max_pieces=32)
    assert found, "Black on a fifth of White's time is a clock moment"
    assert all(chess.Board(m["fen"]).turn == chess.BLACK for m in found)
    # White, the side with more time, never has one
    assert cp.clock_moments(pgn, chess.WHITE, from_move=1, max_pieces=32) == []
    # An opening is not an ending
    assert cp.clock_moments(pgn, chess.BLACK, from_move=1) == []
    # Even clocks give nothing
    even = _pgn(MOVES, ["0:03:00"] * 10)
    assert cp.clock_moments(even, chess.BLACK, from_move=1, max_pieces=32) == []
    # No clocks, no moments
    assert cp.clock_moments("1. e4 e5 2. Nf3 Nc6 *", chess.BLACK, from_move=1, max_pieces=32) == []


def test_the_end_line_follows_how_many_were_safe_and_fast():
    assert cp.end_key(["safe_fast", "safe_fast", "safe_slow"]) == "most"
    assert cp.end_key(["safe_fast", "safe_slow", "fast_unsafe", "safe_slow"]) == "some"
    assert cp.end_key(["safe_slow", "fast_unsafe"]) == "none" and cp.end_key([]) == "none"


def test_bands_and_verdicts():
    assert cp.band(250) == 1 and cp.band(-250) == -1 and cp.band(40) == 0
    assert cp.verdict(True, 5) == "safe_fast"
    assert cp.verdict(True, cp.MOVE_SECONDS + 1) == "safe_slow"
    assert cp.verdict(False, 3) == "fast_unsafe"
    assert cp.verdict(False, None) == "slow_unsafe"


NUMBER_WORDS = re.compile(
    r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twice|thrice|half|third|quarter|dozen)\b", re.I)


def test_the_four_lines_say_no_number():
    for line in list(cp.LINES.values()) + list(cp.END_LINES.values()) + [cp.QUESTION] + list(cp.REVIEW_LINES.values()):
        assert not NUMBER_WORDS.search(line), line


def test_a_served_position_asks_in_todays_words_not_its_stored_ones():
    # Kept before the rewording: the stored question still said "twice".
    old = {"position_id": "game_G1_m30", "game_id": "G1", "fen": KQK,
           "question": "They have twice your time. Find a safe move, fast."}
    served = cp.to_serve({"clock_positions": [old], "clock_tried": []})
    assert served[0]["question"] == cp.QUESTION
    assert not NUMBER_WORDS.search(served[0]["question"])


class FakeEngine:
    """Scores by move: the search from the start position lists `scores`; a
    search after a move returns `after` (from the side that moved)."""

    def __init__(self, scores, after=None):
        self.scores, self.after = scores, after or {}

    def analyse(self, board, limit, multipv=None):
        if multipv:
            return [{"pv": [chess.Move.from_uci(u)],
                     "score": chess.engine.PovScore(chess.engine.Cp(cp_), board.turn)}
                    for u, cp_ in self.scores]
        last = board.peek().uci()
        return {"score": chess.engine.PovScore(chess.engine.Cp(self.after.get(last, 0)), not board.turn)}


KQK = "4k3/8/8/8/8/8/8/4K2Q w - - 0 40"   # White winning


def test_a_move_keeps_the_result_when_it_stays_in_the_best_band():
    eng = FakeEngine([("h1h8", 900), ("h1h5", 880), ("e1d2", 870)], after={"h1h2": -100})
    assert cp.keeps_result(KQK, "h1h5", eng) is True          # in the top list, same band
    assert cp.keeps_result(KQK, "h1h2", eng) is False         # outside it, and drops to holding
    assert cp.keeps_result(KQK, "a1a2", eng) is None          # not a legal move


def test_only_a_result_worth_keeping_with_a_real_choice_is_drilled():
    only = FakeEngine([("h1h8", 900), ("h1h5", 50), ("e1d2", -50)])
    assert not cp.worth_drilling(cp.holding_moves(KQK, only))          # an only move
    several = FakeEngine([("h1h8", 900), ("h1h5", 880), ("e1d2", 870), ("e1e2", 100)])
    assert cp.worth_drilling(cp.holding_moves(KQK, several))
    no_wrong = FakeEngine([("h1h8", 900), ("h1h5", 880), ("e1d2", 870)])
    assert not cp.worth_drilling(cp.holding_moves(KQK, no_wrong))      # nothing throws it away
    lost = FakeEngine([("h1h8", -900), ("h1h5", -880), ("e1d2", -870), ("e1e2", -2000)])
    assert not cp.worth_drilling(cp.holding_moves(KQK, lost))          # already lost


def test_a_drill_position_carries_a_short_clock_and_the_question():
    game = {"game_id": "G1"}
    p = cp.drill_position("u", game, {"fen": KQK, "move_number": 40}, {})
    assert p["position_id"] == "game_G1_m40" and p["to_move"] == "white"
    assert p["time_control"] == f"{cp.MOVE_SECONDS / 60:g}+0" and p["topic_key"] == "time_management"
    assert p["question"] == cp.QUESTION


def test_the_opponents_drill_clock_keeps_his_games_gap():
    game = {"game_id": "G1"}
    # They had five times his time: on the drill board, five times the clock.
    p = cp.drill_position("u", game, {"fen": KQK, "move_number": 40, "ratio": 5.0}, {})
    assert p["their_seconds"] == 5 * cp.MOVE_SECONDS
    # No gap stored (kept before it was): the smallest gap a kept one has.
    old = cp.drill_position("u", game, {"fen": KQK, "move_number": 40}, {})
    assert old["their_seconds"] == int(cp.TIME_RATIO * cp.MOVE_SECONDS)
    served = cp.to_serve({"clock_positions": [{"position_id": "x", "game_id": "G1", "fen": KQK}]})
    assert served[0]["their_seconds"] == int(cp.TIME_RATIO * cp.MOVE_SECONDS)
    # The moment carries the gap it was found with.
    found = cp.clock_moments(_pgn(MOVES, CLOCKS_SHORT), chess.BLACK, from_move=1, max_pieces=32)
    assert all(m["ratio"] >= cp.TIME_RATIO for m in found)


# ---------------------------------------------------------------- kept positions
import asyncio


class _Topics:
    def __init__(self):
        self.docs = []

    def _match(self, q):
        return next((d for d in self.docs if all(d.get(k) == v for k, v in q.items())), None)

    async def find_one(self, q, proj=None):
        d = self._match(q)
        return None if d is None else {k: v for k, v in d.items() if not proj or proj.get(k)}

    async def update_one(self, q, upd, upsert=False):
        d = self._match(q)
        if d is None:
            if not upsert:
                return
            d = dict(q)
            d.update(upd.get("$setOnInsert", {}))
            self.docs.append(d)
        d.update(upd.get("$set", {}))
        for k, v in upd.get("$addToSet", {}).items():
            d.setdefault(k, [])
            if v not in d[k]:
                d[k].append(v)


class _Db:
    def __init__(self):
        self.coaching_topics = _Topics()


def _pos(gid):
    return {"position_id": f"game_{gid}_m30", "game_id": gid, "fen": KQK}


def test_kept_positions_follow_his_games_and_untried_come_first():
    db = _Db()
    asyncio.run(cp.keep(db, "u", [_pos("G2"), _pos("G1")], ["G1", "G2", "G3"], ["G1", "G2", "G3"]))
    doc = db.coaching_topics.docs[0]
    assert doc["topic_key"] == "time_management" and doc["events"] == []   # no event invented
    assert [p["game_id"] for p in doc["clock_positions"]] == ["G1", "G2"]  # newest game first
    assert doc["clock_games_read"] == ["G1", "G2", "G3"]
    asyncio.run(cp.mark_tried(db, "u", "game_G1_m30"))
    served = cp.to_serve(asyncio.run(cp.kept(db, "u")))
    assert [p["game_id"] for p in served] == ["G2", "G1"]                  # tried one last
    # A later game adds to the front; a game read twice is kept once
    asyncio.run(cp.keep(db, "u", [_pos("G0")], ["G0"], ["G0", "G1", "G2", "G3"]))
    doc = db.coaching_topics.docs[0]
    assert [p["game_id"] for p in doc["clock_positions"]] == ["G0", "G1", "G2"]
    assert doc["clock_games_read"] == ["G1", "G2", "G3", "G0"]


def test_an_existing_topic_keeps_its_events():
    db = _Db()
    db.coaching_topics.docs.append({"user_id": "u", "topic_key": "time_management",
                                    "events": [{"type": "advice_given"}]})
    asyncio.run(cp.keep(db, "u", [_pos("G1")], ["G1"], ["G1"]))
    assert db.coaching_topics.docs[0]["events"] == [{"type": "advice_given"}]


def test_every_game_is_read_once_until_the_budget_runs_out():
    games = [{"game_id": f"G{i}", "pgn": "", "user_color": "white"} for i in range(4)]
    found, read = cp.read_games_sync("u", games, FakeEngine([]))
    assert found == [] and read == ["G0", "G1", "G2", "G3"]               # no clocks: read, nothing kept


def test_the_worker_runs_the_clock_step_last_and_skips_the_first_game_job():
    """Mohit's worry is the first words' wait: the clock step is engine work,
    so nothing a student waits for may queue behind it."""
    src = open(os.path.join(os.path.dirname(__file__), "..", "analysis_worker.py"), encoding="utf-8").read()
    clock = src.index("keep_game as _clock_keep_game")
    for earlier in ('"is_analyzed": True,', "PHASE 3.3a: DERIVE MOVE OBSERVATIONS", "GAME STORY (2026-10-21)",
                    "The home card's both-sides review", "PHASE 9: GAME DECRYPTION"):
        assert src.index(earlier) < clock, earlier
    assert clock < src.index('logger.info(f"[SUCCESS] Analyzed game')
    assert "_CLOCK_SKIP_AT" in src[src.index("Clock practice (9H)"):clock]
    assert src.count("services.clock_practice import") == 1     # one call site in the worker


class _Games:
    def __init__(self, games):
        self.games, self.found = games, []

    async def find_one(self, q, proj=None):
        self.found.append(q.get("game_id"))
        return next((g for g in self.games if g["game_id"] == q.get("game_id")), None)

    def find(self, q, proj=None):
        games = self.games

        class _Cur:
            def sort(self, *a, **k):
                return self

            def limit(self, n):
                return self

            async def to_list(self, n):
                return [{"game_id": g["game_id"]} for g in games]
        return _Cur()


def test_keep_game_reads_only_that_game_and_only_once():
    db = _Db()
    db.games = _Games([{"game_id": "G1", "pgn": "1. e4 e5 *", "user_color": "white"},
                       {"game_id": "G2", "pgn": "1. d4 d5 *", "user_color": "white"}])
    asyncio.run(cp.keep_game(db, "u", "G2", lambda: _Quit()))
    assert db.games.found == ["G2"]
    assert db.coaching_topics.docs[0]["clock_games_read"] == ["G2"]
    asyncio.run(cp.keep_game(db, "u", "G2", lambda: _Quit()))
    assert db.games.found == ["G2"]                                  # read once


class _Quit(FakeEngine):
    def __init__(self):
        super().__init__([])

    def quit(self):
        pass


def test_ready_means_at_least_one_kept_position():
    db = _Db()
    assert asyncio.run(cp.ready(db, "u")) is False
    asyncio.run(cp.keep(db, "u", [], ["G1"], ["G1"]))
    assert asyncio.run(cp.ready(db, "u")) is False          # games read, none good
    asyncio.run(cp.keep(db, "u", [_pos("G2")], ["G2"], ["G2", "G1"]))
    assert asyncio.run(cp.ready(db, "u")) is True
    assert cp.ENTRY_URL == "/play-with-coach?mode=practice&clock=1"


def test_gave_it_away_needs_a_real_loss_not_just_crossing_the_edge():
    # best +180 is winning (edge 150); a move to +120 crosses into "holding"
    # but loses only 60 cp: still safe. A move to +40 loses 140: gave it away.
    eng = FakeEngine([("h1h8", 180), ("h1h5", 175), ("e1d2", 170)], after={"h1h2": 120, "h1h1": 0})
    assert cp.keeps_result(KQK, "h1h2", eng) is True
    eng.after = {"h1h2": 40}
    assert cp.keeps_result(KQK, "h1h2", eng) is False
    assert cp.band(cp.HOLD_MARGIN_CP) == 1 and cp.band(cp.HOLD_MARGIN_CP - 1) == 0
