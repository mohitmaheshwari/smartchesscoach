"""Board Geometry lessons on the curriculum map (Mohit, 25 Dec: long diagonals,
ranks and files for everyone, in place of forks by default). One test per rule."""
from datetime import datetime, timedelta, timezone

import pytest

from services import board_geometry_service as bg
from services import curriculum_map as cm
from services import daily_plan as dp
from services.curriculum_map import IdeaStanding, StudentState, next_new

NOW = datetime(2026, 12, 26, 9, tzinfo=timezone.utc)
DIAG, RANK, FORK = "geometry:diagonal_lines", "geometry:rank_file_lines", "theme:fork"


def ago(days):
    return NOW - timedelta(days=days)


def alone(days=10):
    return IdeaStanding(state=StudentState.CAN_DO_ALONE, established_at=ago(days),
                        first_practised=ago(days + 2), last_practised=ago(days))


def session(module, *, mode="learning", status="completed", passed=True, days=2, correct=True):
    return {"module_id": module, "mode": mode, "status": status, "independent_passed": passed,
            "created_at": ago(days), "updated_at": ago(days), "completed_at": ago(days) if status == "completed" else None,
            "item_states": {"x": {"correct": correct}}}


def tactic_pick(standings, rating=1500, **kw):
    # Fork's prerequisite (free pieces) done alone long ago, as the cohort's
    # games give it: fork is ready, and not as "the next step".
    standings = {"theme:hanging_piece": alone(30), **standings}
    return next_new(cm.curriculum_map(), standings, rating, now=NOW, family_order=("tactic",), needs=frozenset(), **kw)


# --- the map -----------------------------------------------------------------
def test_map_has_both_geometry_lessons_after_how_their_pieces_move():
    m = cm.curriculum_map()
    assert m[DIAG].after == ("steps:bishop",) and m[RANK].after == ("steps:rook",)
    assert {m[DIAG].family, m[DIAG].kind, m[DIAG].lookable} == {"tactic", "geometry", False}
    assert m[DIAG].order < m[RANK].order
    assert "geometry:knight_shared_square" not in m      # only the two line lessons


# --- next_new: in fork's place -------------------------------------------------
def test_fork_from_his_games_gives_way_to_long_diagonals():
    pick = tactic_pick({}, missed=[FORK])
    assert pick["id"] == DIAG and pick["reason_code"] == "lines"
    assert pick["reason_text"] == cm.REASONS["lines"]
    assert "your games" not in pick["reason_text"]       # a claim about players, not him


def test_fork_chosen_by_his_coach_game_stays_fork():
    assert tactic_pick({}, missed=[FORK])["id"] == DIAG
    pick = tactic_pick({}, missed=[FORK], from_game=[FORK])
    assert pick["id"] == FORK and pick["reason_code"] == "this_game"


def test_ranks_and_files_after_diagonals_then_fork_comes_back():
    assert tactic_pick({DIAG: alone()}, missed=[FORK])["id"] == RANK
    assert tactic_pick({DIAG: alone(), RANK: alone()}, missed=[FORK])["id"] == FORK


def test_offered_at_every_level():
    for rating in (600, 1200, 2050):
        assert tactic_pick({}, rating=rating, missed=[FORK])["id"] == DIAG


def test_never_picked_over_another_idea_on_its_own():
    # Mate in two from his games (S03, S05, S07, S09, S10 on the cohort copy):
    # no fork pick, so no geometry lesson.
    pick = tactic_pick({}, missed=["theme:mate_in_two"])
    assert pick["id"] == "theme:mate_in_two"
    ready = {i.id for i in cm.ready_ideas(cm.curriculum_map(), {"theme:hanging_piece": alone(30)}, 1500,
                                          "tactic", needs=frozenset(), missed=["theme:mate_in_two"])}
    assert DIAG in ready                                 # ready, and still not picked


def test_started_geometry_lesson_is_continued():
    st = {DIAG: cm.standing_from_geometry([session("diagonal_lines", status="active", passed=False, days=1,
                                                   correct=False)])}
    pick = tactic_pick(st, missed=["theme:mate_in_two"])
    assert pick["id"] == DIAG and pick["reason_code"] == "continue"


def test_stalled_geometry_lesson_never_steps_back_to_a_rules_class():
    rows = [session("diagonal_lines", status="active", passed=False, days=d, correct=False) for d in (5, 4, 3)]
    pick = tactic_pick({DIAG: cm.standing_from_geometry(rows)})
    assert pick["id"] == DIAG and pick["reason_code"] == "another_way"


def test_skip_keeps_geometry_out():
    assert tactic_pick({}, missed=[FORK])["id"] == DIAG
    pick = tactic_pick({}, missed=[FORK], skip=(DIAG, RANK))
    assert pick["id"] == FORK


# --- standing: the lesson's own rule ------------------------------------------------
def test_standing_by_the_lessons_own_check():
    assert cm.standing_from_geometry([session("diagonal_lines")]).state == StudentState.CAN_DO_ALONE
    both = [session("diagonal_lines", days=3), session("diagonal_lines", mode="delayed", days=1)]
    assert cm.standing_from_geometry(both).state == StudentState.RELIABLE
    helped = cm.standing_from_geometry([session("diagonal_lines", passed=False)])
    assert helped.state == StudentState.CAN_DO_WITH_HELP and not helped.established


def test_build_standings_reads_geometry_sessions_not_memory_answers():
    topics = [{"topic_key": "lesson:" + DIAG, "events": [
        {"type": "practised", "answer": "right_alone", "surface": bg.MEMORY_SURFACE,
         "ref": {"kind": "geometry_item", "id": f"diagonal_lines:{i}"}, "at": ago(1)} for i in range(5)]}]
    out = cm.build_standings(cm.curriculum_map(), [], {}, {}, {}, (), topics, [session("rank_file_lines")])
    assert DIAG not in out                               # answers alone do not finish a lesson
    assert out[RANK].state == StudentState.CAN_DO_ALONE


# --- the day card row ------------------------------------------------------------------
def test_geometry_pick_opens_the_module_and_ticks_by_answers(monkeypatch):
    monkeypatch.setenv("BOARD_GEOMETRY_LEARNING", "true")
    task = dp.curriculum_theme_task({"id": DIAG, "reason_code": "lines", "reason_text": cm.REASONS["lines"]}, 1500)
    assert task["url"] == "/training/geometry/diagonal_lines?from=today"
    assert task["action"] == "lesson" and task["ticks"] == dp.LESSON_TICKS
    assert task["topic"] == bg.memory_topic("diagonal_lines") == "lesson:" + DIAG
    assert task["title"] == "Diagonal lines"


def test_switched_off_pages_mean_no_geometry(monkeypatch):
    monkeypatch.setenv("BOARD_GEOMETRY_LEARNING", "false")
    monkeypatch.setenv("DEV_MODE", "false")
    assert dp.curriculum_theme_task({"id": DIAG, "reason_text": "x"}, 1500) is None
    assert set(dp.geometry_off_ids(cm.curriculum_map())) == {DIAG, RANK}
    monkeypatch.setenv("BOARD_GEOMETRY_LEARNING", "true")
    assert dp.geometry_off_ids(cm.curriculum_map()) == ()


# --- answers into coach memory -----------------------------------------------------------
def test_help_state_is_none_only_on_an_unaided_stage_with_no_hint():
    assert bg.answer_help({"stage": "post_test"}, {}) == "none"
    assert bg.answer_help({"stage": "post_test"}, {"hint_level": 1}) == "hint"
    assert bg.answer_help({"stage": "attack_map"}, {}) == "idea_named"


@pytest.mark.asyncio
async def test_each_graded_answer_is_kept_under_the_lesson_topic(monkeypatch):
    from services import answer_memory as am

    kept = []

    async def fake_record(db, user_id, topic_key, **kw):
        kept.append((user_id, topic_key, kw))
        return ["introduced"]

    monkeypatch.setattr(am, "record_answer", fake_record)
    item = {"item_id": "diagonal-post", "stage": "post_test"}
    await bg.record_geometry_answer(object(), "u1", "diagonal_lines", item, True, {}, NOW)
    user, topic, kw = kept[0]
    assert (user, topic) == ("u1", "lesson:geometry:diagonal_lines")
    assert kw["item_id"] == "diagonal_lines:diagonal-post" and kw["correct"] is True
    assert kw["help_state"] == "none" and kw["surface"] == bg.MEMORY_SURFACE


@pytest.mark.asyncio
async def test_a_lesson_answer_reaches_coach_memory(monkeypatch):
    from services import answer_memory as am
    from test_board_geometry_learning import _DB

    kept = []

    async def fake_record(db, user_id, topic_key, **kw):
        kept.append((topic_key, kw["item_id"], kw["correct"], kw["help_state"]))
        return []

    monkeypatch.setattr(am, "record_answer", fake_record)
    db = _DB()
    started = await bg.start_lesson(db, "u1", "diagonal_lines", session_id="geo-1")
    await bg.process_action(db, "u1", started["session_id"], {"action": "continue"}, interaction_id="f")
    await bg.process_action(db, "u1", started["session_id"], {"squares": ["c6"]}, interaction_id="a1")
    assert kept == [("lesson:geometry:diagonal_lines", "diagonal_lines:diagonal-baseline", True, "none")]


# --- practice after a line lesson ------------------------------------------------------
import chess  # noqa: E402

# White bishop c1 can go to h6 (5 squares, diagonal); queen d1 to d7 (straight).
PRACTICE_FEN = "4k3/3p4/8/8/8/8/8/2BQK2R w K - 0 1"


def ev(fen, best_uci, best_san, played_uci, cands, move_number=10, opp=False):
    return {"fen_before": fen, "best_move_uci": best_uci, "move_uci": played_uci, "is_opponent_move": opp,
            "move_number": move_number, "candidates": [{"move_san": s, "eval_cp": c} for s, c in cands]}


def analyses(*evs, game="G1"):
    return [{"game_id": game, "stockfish_analysis": {"move_evaluations": list(evs)}}]


def test_far_line_piece_reads_the_board():
    b = chess.Board(PRACTICE_FEN)
    assert bg.far_line_piece(b, chess.Move.from_uci("c1h6"), "diagonal_lines") == chess.BISHOP
    assert bg.far_line_piece(b, chess.Move.from_uci("c1e3"), "diagonal_lines") is None       # two squares
    assert bg.far_line_piece(b, chess.Move.from_uci("d1d7"), "rank_file_lines") == chess.QUEEN
    assert bg.far_line_piece(b, chess.Move.from_uci("d1d7"), "diagonal_lines") is None       # not a diagonal
    assert bg.far_line_piece(b, chess.Move.from_uci("c1h6"), "knight_shared_square") is None


def test_own_practice_takes_his_missed_far_moves_bishop_before_queen():
    fen_q = "4k3/3p4/8/8/8/8/8/3QK3 w - - 0 1"
    rows = analyses(
        ev(fen_q, "d1d7", "Qxd7+", "e1e2", [("Qxd7+", 900), ("Ke2", 0)], move_number=12),      # queen, newer
        ev(PRACTICE_FEN, "c1h6", "Bh6", "e1f1", [("Bh6", 300), ("Kf1", 50)], move_number=8),  # bishop
        ev(PRACTICE_FEN, "c1h6", "Bh6", "c1h6", [("Bh6", 300), ("Kf1", 50)], move_number=6),  # he played it
        ev(PRACTICE_FEN.replace("w K", "w -"), "c1h6", "Bh6", "e1f1", [("Bh6", 120), ("Kf1", 60)], move_number=4),  # gap 60
    )
    items = bg.own_practice_items(rows, "diagonal_lines")
    assert [i["piece"] for i in items] == ["bishop"]          # queen move is straight, not diagonal
    assert items[0]["stage"] == "practice" and items[0]["expected"] == {"moves": ["Bh6"]}
    assert items[0]["prompt"] == bg.PRACTICE_PROMPT["own"]
    q = bg.own_practice_items(rows, "rank_file_lines")
    assert [i["piece"] for i in q] == ["queen"]


class _Puzzles:
    def __init__(self, docs):
        self.docs = docs

    def find(self, query, projection=None):
        lo, hi = query["rating"]["$gte"], query["rating"]["$lte"]
        rows = [d for d in self.docs if lo <= d["rating"] <= hi]

        class C:
            def limit(self, n):
                self.rows = rows[:n]
                return self

            def __aiter__(self):
                self.it = iter(self.rows)
                return self

            async def __anext__(self):
                try:
                    return next(self.it)
                except StopIteration:
                    raise StopAsyncIteration
        return C()


@pytest.mark.asyncio
async def test_puzzles_are_read_from_the_board_and_endorsed_before_serving(monkeypatch):
    # The read starts at a random rating inside his window; start at the bottom.
    monkeypatch.setattr("random.randint", lambda a, b: a)
    # Setup move e8f8 (black king), then the solver's first move.
    docs = [
        {"puzzle_id": "q1", "fen": "4k3/3p4/8/8/8/8/8/2BQK2R b K - 0 1", "moves": "e8f8 d1d7", "rating": 1500},
        {"puzzle_id": "b1", "fen": "4k3/3p4/8/8/8/8/8/2BQK2R b K - 0 1", "moves": "e8f8 c1h6", "rating": 1500},
        {"puzzle_id": "b2", "fen": "4k3/3p4/8/8/8/8/8/2BQK2R b K - 0 1", "moves": "e8f8 c1h6", "rating": 1500},
        {"puzzle_id": "n1", "fen": "4k3/3p4/8/8/8/8/8/2BQK2R b K - 0 1", "moves": "e8f8 c1e3", "rating": 1500},
    ]
    asked = []

    def endorse(fen, noms):
        asked.append(noms[0])
        return {"status": "rejected" if len(asked) == 1 else "endorsed", "accepted": [noms[0], "h1h8"]}

    class DB:
        lichess_puzzles = _Puzzles(docs)

    items = await bg.puzzle_practice_items(DB(), "diagonal_lines", 1500, 3, {"b2"}, endorse)
    # b2 already seen; c1e3 is too short; the queen move is not a diagonal.
    assert asked == ["c1h6"] and items == []                  # the one bishop puzzle was rejected
    asked.clear()
    items = await bg.puzzle_practice_items(DB(), "diagonal_lines", 1500, 3, set(), endorse)
    assert [i["source"]["puzzle_id"] for i in items] == ["b2"]
    assert items[0]["expected"]["moves"][0] == "Bh6+" and "Rh8+" in items[0]["expected"]["moves"]
    assert len(asked) <= __import__("services.objective_practice", fromlist=["x"]).ENGINE_CHECK_BUDGET


@pytest.mark.asyncio
async def test_line_lesson_ends_with_practice_after_the_unseen_check(monkeypatch):
    from test_board_geometry_learning import _DB

    db = _DB()
    db.game_analyses = type("GA", (), {"find": lambda self, q, p=None: __import__(
        "test_board_geometry_learning")._Cursor(analyses(
            ev(PRACTICE_FEN, "c1h6", "Bh6", "e1f1", [("Bh6", 300), ("Kf1", 50)])))})()

    async def no_puzzles(*a, **k):
        return []

    monkeypatch.setattr(bg, "puzzle_practice_items", no_puzzles)

    async def rating(*a, **k):
        return 1500

    monkeypatch.setattr("services.rating_resolver.get_coaching_rating", rating)
    started = await bg.start_lesson(db, "u1", "diagonal_lines", session_id="geo-p")
    stages = [i["stage"] for i in db.learning_sessions.docs[0]["items"]]
    assert stages[-1] == "practice" and stages.index("post_test") < stages.index("practice")
    assert started["session_id"] == "geo-p"


def test_the_same_board_later_in_a_game_is_one_practice_item():
    later = PRACTICE_FEN.replace(" 0 1", " 4 9")
    rows = analyses(ev(later, "c1h6", "Bh6", "e1f1", [("Bh6", 300), ("Kf1", 50)], move_number=9),
                    ev(PRACTICE_FEN, "c1h6", "Bh6", "e1f1", [("Bh6", 300), ("Kf1", 50)], move_number=1))
    assert len(bg.own_practice_items(rows, "diagonal_lines")) == 1
    assert bg.own_practice_items(rows, "diagonal_lines", {PRACTICE_FEN}) == []    # the personal item's board


def test_one_practice_item_per_game():
    other = "4k3/3p4/8/8/8/8/8/2B1K2R w K - 0 1"
    one_game = analyses(ev(PRACTICE_FEN, "c1h6", "Bh6", "e1f1", [("Bh6", 300), ("Kf1", 50)], move_number=9),
                        ev(other, "c1h6", "Bh6", "e1f1", [("Bh6", 300), ("Kf1", 50)], move_number=8))
    assert len(bg.own_practice_items(one_game, "diagonal_lines")) == 1
    two_games = analyses(ev(PRACTICE_FEN, "c1h6", "Bh6", "e1f1", [("Bh6", 300), ("Kf1", 50)])) + \
        analyses(ev(other, "c1h6", "Bh6", "e1f1", [("Bh6", 300), ("Kf1", 50)]), game="G2")
    assert len(bg.own_practice_items(two_games, "diagonal_lines")) == 2
