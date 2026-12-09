"""A detector nomination is not yet a lesson: the engine has to endorse it.

Reviewer, 2026-12-09. Removing the false sentence "the move I can prove wins
material here is Nxe4" took away an incorrect CLAIM and left an incorrect
TEACHING TARGET in place. In

    r1bqkb1r/pppp1ppp/2n5/4p1N1/2B1n3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5

the student played Nxf7 and the opportunity detector nominated Nxe4. Measured
in the prod container on 2026-12-09 (nice 19, multipv 8, the analysis binary),
mover-relative centipawns:

    depth   best            played Nxf7     nominated Nxe4
      12    Bxf7+  +131       -13             -114   (245 below best)
      14    Bxf7+  +183       -20             -119   (302 below best)
      16    Bxf7+  +217         0             -140   (357 below best)
      18    Bxf7+  +233         0             -121   (354 below best)

The ordering is the same at every depth: the nominated move is far worse than
both the best move and the move the student actually played. Teaching a
student to go and find it would be teaching them to play worse.

Neither board prover rejects it. `forced_material_gain` on that position, run
locally the same day, scores Nxe4 +300 -- and scores the student's blunder
Nxf7 highest of all at +600. A board prover counts material to its horizon;
it does not know what the position is worth. That is what the engine is for.

The engine here is a fake, and deliberately: these tests pin the DECISION RULE
(what gets endorsed, what gets refused, what happens when nothing answers),
and a rule has to be testable without a 0.8s subprocess search per case. The
numbers the fake returns are the measured ones above. The live verification
runs separately, in the container, against the real binary.
"""
import chess
import chess.engine
import pytest

from services.objective_practice import (
    COMPARATIVE_CP_FLOOR,
    attempt_record,
    endorse_target,
    grade_attempt,
    select_practice_situation,
)

FEN = "r1bqkb1r/pppp1ppp/2n5/4p1N1/2B1n3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5"
BEST = "c4f7"        # Bxf7+, +233 at depth 18
PLAYED = "g5f7"      # Nxf7, what the student played, 0
NOMINATED = "g5e4"   # Nxe4, what the detector nominated, -121

# The measured depth-18 ranking, best first. Nf3 and Nh3 are the g5 knight
# coming back (there is no knight on g1 in this position).
MEASURED = [(BEST, 233), (PLAYED, 0), (NOMINATED, -121), ("g5f3", -243),
            ("d2d4", -305), ("h2h4", -312), ("g5h3", -352), ("f2f4", -355)]


class _FakeEngine:
    """Answers `analyse` from a fixed ranking, like python-chess would."""

    def __init__(self, ranking, fen=FEN):
        self.ranking = ranking
        self.board = chess.Board(fen)
        self.calls = 0

    def analyse(self, board, limit, multipv=1):
        self.calls += 1
        infos = []
        for uci, value in self.ranking[:multipv]:
            move = chess.Move.from_uci(uci)
            assert move in board.legal_moves, f"{uci} is not legal in the test position"
            if isinstance(value, str):           # "#1" means mate in one
                score = chess.engine.Mate(int(value[1:]))
            else:
                score = chess.engine.Cp(int(value))
            infos.append({"pv": [move],
                          "score": chess.engine.PovScore(score, board.turn),
                          "depth": 18})
        return infos

    def quit(self):
        pass


class _NoEngine:
    def analyse(self, *a, **k):
        raise RuntimeError("engine not started")

    def quit(self):
        pass


# ---------------------------------------------------------------------------
# the rule
# ---------------------------------------------------------------------------
def test_the_nominated_move_from_the_known_position_is_refused():
    """The defect itself. Nxe4 is 354cp below the best move, so it is not asked for."""
    out = endorse_target(FEN, [NOMINATED], PLAYED, engine=_FakeEngine(MEASURED))
    assert out["status"] == "rejected", out
    assert out["endorsed"] == []
    assert out["best"] == {"uci": BEST, "san": "Bxf7+"}
    assert "Nxe4 is 354cp below Bxf7+" in out["detail"]


def test_the_engines_own_best_move_is_endorsed():
    out = endorse_target(FEN, [BEST], PLAYED, engine=_FakeEngine(MEASURED))
    assert out["status"] == "endorsed", out
    assert [e["san"] for e in out["endorsed"]] == ["Bxf7+"]


def test_the_move_the_student_played_is_not_an_accepted_answer():
    """
    Nxf7 is second in the ranking and still 233cp behind. A position is
    practised because that move cost something; accepting it back would
    grade the mistake as the answer.
    """
    out = endorse_target(FEN, [BEST], PLAYED, engine=_FakeEngine(MEASURED))
    assert [m["uci"] for m in out["accepted"]] == [BEST]
    assert PLAYED not in [m["uci"] for m in out["accepted"]]


def test_another_move_the_engine_rates_alongside_its_best_is_accepted():
    """Reviewer: "Accept other sound solutions where appropriate.""" ""
    ranking = [(BEST, 233), ("g5f3", 190), (PLAYED, 0), (NOMINATED, -121)]
    out = endorse_target(FEN, [BEST], PLAYED, engine=_FakeEngine(ranking))
    assert out["status"] == "endorsed"
    assert [m["uci"] for m in out["accepted"]] == [BEST, "g5f3"]


def test_the_margin_is_the_error_label_this_codebase_already_uses():
    """Not a new threshold: a move the engine would mark as a mistake is not asked for."""
    assert COMPARATIVE_CP_FLOOR == 100
    inside = [(BEST, 233), ("g5f3", 233 - COMPARATIVE_CP_FLOOR)]
    outside = [(BEST, 233), ("g5f3", 233 - COMPARATIVE_CP_FLOOR - 1)]
    assert endorse_target(FEN, ["g5f3"], PLAYED,
                          engine=_FakeEngine(inside))["status"] == "endorsed"
    assert endorse_target(FEN, ["g5f3"], PLAYED,
                          engine=_FakeEngine(outside))["status"] == "rejected"


def test_mate_is_compared_with_mate_and_not_with_centipawns():
    """
    The mate_in_one branch has to keep working, and a quiet move must not be
    endorsed when mate is on the board. `loss_of()` returns None the moment
    either side is a mate, which would read as "cannot tell"; the ranking
    answers it, so the comparison runs on the ranking.
    """
    mates = [(BEST, "#1"), ("g5f3", "#3")]
    out = endorse_target(FEN, ["g5f3"], PLAYED, engine=_FakeEngine(mates))
    assert out["status"] == "endorsed", out

    quiet = [(BEST, "#1"), ("g5f3", 400)]
    out = endorse_target(FEN, ["g5f3"], PLAYED, engine=_FakeEngine(quiet))
    assert out["status"] == "rejected", out


def test_an_engine_that_cannot_answer_is_not_a_pass():
    out = endorse_target(FEN, [NOMINATED], PLAYED, engine=_NoEngine())
    assert out["status"] == "unavailable"
    assert out["endorsed"] == []
    assert out["detail"]


def test_nothing_to_check_is_not_a_pass_either():
    assert endorse_target(FEN, [], PLAYED,
                          engine=_FakeEngine(MEASURED))["status"] != "endorsed"
    assert endorse_target(None, [NOMINATED], PLAYED,
                          engine=_FakeEngine(MEASURED))["status"] != "endorsed"


# ---------------------------------------------------------------------------
# selection: the rule reaching the student, or refusing to
# ---------------------------------------------------------------------------
def _row(chances, game_id="g1", move_number=5, played=PLAYED,
         played_san="Nxf7"):
    """One qualifying observation on the known position.

    `played` defaults to the move the student really made, Nxf7. Note that the
    engine's best move, Bxf7+, goes to the SAME square -- so a row where Nxf7
    was played is refused earlier, by `student_went_for_the_same_target`, and
    never reaches the engine. Tests that need the endorsement path to run with
    Bxf7+ as the target therefore give the student a different move. That is a
    fixture detail, not a claim about the real game.
    """
    return {
        "fen_before": FEN,
        "move_san": played_san,
        "move_uci": played,
        "game_id": game_id,
        "move_number": move_number,
        "color": "white",
        "phase": "opening",
        "cp_loss": 233,
        "eval_after": 0,
        "tactic_opportunity": {"free_material": {"fires": True,
                                                 "coachable": True,
                                                 "chances": list(chances)}},
    }


def _endorsable_row(game_id="g1", move_number=5):
    """A row whose target is Bxf7+ and whose played move went somewhere else."""
    return _row([BEST], game_id=game_id, move_number=move_number,
                played="h2h4", played_san="h4")


class _Cursor:
    def __init__(self, rows):
        self._rows = rows

    def sort(self, *_a, **_k):
        return self

    async def to_list(self, length=None):
        return self._rows[:length] if length else self._rows

    def __aiter__(self):
        async def gen():
            for row in self._rows:
                yield row
        return gen()


class _Collection:
    def __init__(self, rows):
        self._rows = list(rows)

    def find(self, *_a, **_k):
        return _Cursor(self._rows)


class _Db:
    def __init__(self, rows, attempts=()):
        self.move_observations = _Collection(rows)
        self.training_solve_attempts = _Collection(attempts)


@pytest.fixture
def fake_engine(monkeypatch):
    """Hand `_endorse_shortlist` a fake instead of a subprocess."""
    made = []

    def opener():
        engine = _FakeEngine(MEASURED)
        made.append(engine)
        return engine

    import services.candidate_quality as cq
    monkeypatch.setattr(cq, "open_analysis_engine", opener)
    return made


@pytest.mark.asyncio
async def test_the_known_position_is_not_served_to_the_student(fake_engine):
    """
    End to end, through the real selection path: the row qualifies on the
    detector, survives the board prover (which scores Nxe4 +300) and the
    stored comparative check, and is still refused because the engine would
    not ask for that move.
    """
    out = await select_practice_situation(_Db([_row([NOMINATED])]), "user_x",
                                         focus={"topic_key": "missed_tactic"})
    assert out["has_practice"] is False, out
    assert out["reason"] == "no_endorsed_target", out
    assert fake_engine, "the engine was never consulted"


@pytest.mark.asyncio
async def test_an_endorsed_nomination_is_served_with_its_evidence(fake_engine):
    out = await select_practice_situation(_Db([_endorsable_row()]), "user_x",
                                         focus={"topic_key": "missed_tactic"})
    assert out["has_practice"] is True, out
    assert out["target_moves"] == [BEST]
    assert out["engine_check"]["status"] == "endorsed"
    assert out["engine_check"]["best"]["san"] == "Bxf7+"
    assert out["accepted_moves"] == [{"uci": BEST, "san": "Bxf7+"}]


@pytest.mark.asyncio
async def test_a_good_row_is_still_found_when_an_earlier_one_is_refused(fake_engine):
    """Reviewer: "choose another position or abstain." This is choosing another."""
    db = _Db([_row([NOMINATED], game_id="g1"), _endorsable_row(game_id="g2")])
    out = await select_practice_situation(db, "user_x",
                                         focus={"topic_key": "missed_tactic"})
    assert out["has_practice"] is True, out
    assert out["position_id"] == "game_g2_m5"
    assert out["target_moves"] == [BEST]


@pytest.mark.asyncio
async def test_no_engine_means_no_position_rather_than_an_unchecked_one(monkeypatch):
    import services.candidate_quality as cq

    def refuse():
        raise RuntimeError("no analysis engine could be opened; tried: nothing")

    monkeypatch.setattr(cq, "open_analysis_engine", refuse)
    out = await select_practice_situation(_Db([_endorsable_row()]), "user_x",
                                         focus={"topic_key": "missed_tactic"})
    assert out["has_practice"] is False, out
    assert out["reason"] == "engine_unavailable", out


@pytest.mark.asyncio
async def test_the_engine_is_asked_at_most_the_budget_of_positions(fake_engine):
    """A slow box must not turn one sidebar read into an unbounded search."""
    from services.objective_practice import ENGINE_CHECK_BUDGET

    rows = [_row([NOMINATED], game_id=f"g{i}") for i in range(10)]
    out = await select_practice_situation(_Db(rows), "user_x",
                                         focus={"topic_key": "missed_tactic"})
    assert out["has_practice"] is False
    assert len(fake_engine) == 1, "the engine should be opened once per request"
    assert fake_engine[0].calls == ENGINE_CHECK_BUDGET


@pytest.mark.asyncio
async def test_piece_safety_still_needs_no_engine(monkeypatch):
    """
    piece_safety nominates no move -- it is graded by running the prover on
    whatever the student plays -- so there is nothing to put to the engine and
    an engine-less box must still serve it.
    """
    import services.candidate_quality as cq

    def refuse():
        raise AssertionError("piece_safety must not open an engine")

    monkeypatch.setattr(cq, "open_analysis_engine", refuse)
    ds_fen = "5rk1/1ppq2p1/3Rp2p/p3p3/P3Pn2/N1P2N1P/1PQ2BP1/6K1 w - - 0 23"
    row = {
        "fen_before": ds_fen, "move_san": "Rxd7", "move_uci": "d6d7",
        "game_id": "g7", "move_number": 23, "color": "white",
        "destination_safety_exact": {
            "fires": True, "destination": "d7", "opponent_reply_san": "Qxd7",
            "moved_piece": "rook", "net_material_loss_cp": 400,
        },
    }
    out = await select_practice_situation(_Db([row]), "user_x",
                                         focus={"topic_key": "piece_safety"})
    assert out["has_practice"] is True, out
    assert out["engine_check"] is None


# ---------------------------------------------------------------------------
# grading
# ---------------------------------------------------------------------------
def _graded_situation():
    """A served position, as the selection or the route would build it."""
    return {
        "topic_key": "missed_tactic", "fen": FEN,
        "target_moves": [BEST],
        "accepted_moves": [{"uci": BEST, "san": "Bxf7+"},
                           {"uci": "g5f3", "san": "Nf3"}],
        # measured-worse and never-scored have to be tellable apart, so the
        # ranking travels with the situation. `order` is the engine's own
        # comparable score; Nf3 here is inside the margin, Nxe4 is not.
        "ranking": [{"uci": BEST, "san": "Bxf7+", "cp": 233, "mate_in": None,
                     "rank": 1, "order": 233},
                    {"uci": "g5f3", "san": "Nf3", "cp": 190, "mate_in": None,
                     "rank": 2, "order": 190},
                    {"uci": PLAYED, "san": "Nxf7", "cp": 0, "mate_in": None,
                     "rank": 3, "order": 0},
                    {"uci": NOMINATED, "san": "Nxe4", "cp": -121,
                     "mate_in": None, "rank": 4, "order": -121}],
    }


def test_a_sound_alternative_is_appreciated_without_claiming_the_objective():
    """
    Reviewer: "Appreciate good chess without automatically claiming that the
    student has learned the targeted concept."
    """
    graded = grade_attempt(_graded_situation(), "Nf3")
    assert graded["verdict"] == "sound_alternative", graded
    assert graded["verdict"] != "met"
    assert graded["evidence"]["objective_demonstrated"] is False
    assert "Good move" in graded["coaching"]
    assert "Bxf7+" in graded["coaching"]


def test_a_sound_alternative_is_not_recorded_as_solved():
    """`solved` is what the rest of the product counts as "they can do this"."""
    situation = _graded_situation()
    graded = grade_attempt(situation, "Nf3")
    record = attempt_record("user_x", situation, "Nf3", graded)
    assert record["solved"] is False, record
    assert record["verdict"] == "sound_alternative"


def test_a_sound_alternative_brings_the_position_back_like_a_miss():
    """
    Resting it for a month on the strength of a move that answered a
    different question would quietly drop the objective.
    """
    from datetime import datetime, timedelta, timezone
    from services.objective_practice import (
        REST_AFTER_MET_DAYS, REST_AFTER_MISSED_DAYS, position_is_resting,
    )
    assert REST_AFTER_MISSED_DAYS < REST_AFTER_MET_DAYS
    just_after = (datetime.now(timezone.utc)
                  - timedelta(days=REST_AFTER_MISSED_DAYS + 1))
    entry = {"at": just_after, "verdict": "sound_alternative"}
    assert position_is_resting(entry) is False
    assert position_is_resting({"at": just_after, "verdict": "met"}) is True


def test_nothing_claims_two_moves_are_equally_good():
    """
    Reviewer: "Do not say that two moves are equally good merely because both
    fall within the existing acceptance margin." Nf3 is 43cp behind the target
    here and inside the margin; that makes it good, not equal.
    """
    text = grade_attempt(_graded_situation(), "Nf3")["coaching"].lower()
    for banned in ("as much as", "as good as", "just as good", "equally",
                   "the same as"):
        assert banned not in text, text


def test_a_move_the_engine_measured_behind_the_target_is_said_plainly():
    """Reviewer: "Correct the misleading feedback when the student's move is
    known to be inferior." Nxe4 is 354cp behind the target and measured."""
    graded = grade_attempt(_graded_situation(), "Nxe4")
    assert graded["verdict"] == "not_met"
    assert graded["evidence"]["measured"] is True
    assert graded["evidence"]["cp_behind_target"] == 354
    assert "puts yours behind it" in graded["coaching"]
    assert "may well be playable" not in graded["coaching"]


def test_a_move_the_engine_never_scored_is_not_called_a_mistake():
    """
    Reviewer: "Ensure that a move outside the returned candidate list is not
    automatically treated as a bad move without supporting evaluation." h4 is
    not in the ranking, so there is no evidence about it either way.
    """
    graded = grade_attempt(_graded_situation(), "h4")
    assert graded["verdict"] == "not_met"
    assert graded["evidence"]["measured"] is False
    assert "not measured your move" in graded["coaching"]
    assert "not scoring it either way" in graded["coaching"]


def test_with_no_ranking_at_all_no_claim_is_made_about_the_students_move():
    """The route falls back to this when the engine cannot be reached."""
    situation = {"topic_key": "missed_tactic", "fen": FEN,
                 "target_moves": [BEST], "accepted_moves": [], "ranking": []}
    graded = grade_attempt(situation, "Nxe4")
    assert graded["verdict"] == "not_met"
    assert graded["evidence"]["measured"] is False
    assert "not scoring it either way" in graded["coaching"]


def test_the_nominated_move_is_still_the_one_the_coach_names():
    for move in ("Nxe4", "h4", "Nf3"):
        graded = grade_attempt(_graded_situation(), move)
        assert "Bxf7+" in graded["coaching"], (move, graded)


def test_the_coach_carries_a_sound_alternative_into_the_next_session():
    """Praise alone would imply the concept landed; "it caught you" is false."""
    from services.objective_practice import coaching_carry
    carry = coaching_carry({"attempts": 1, "last_verdict": "sound_alternative",
                            "consecutive_missed": 0, "met": 0,
                            "met_unaided": 0, "missed": 0})
    assert carry["reason"] == "last_was_a_sound_alternative"
    assert "good move" in carry["opening_line"]
    assert "not the one" in carry["opening_line"]
    assert carry["offer_hint"] is False


@pytest.mark.asyncio
async def test_a_sound_alternative_counts_as_neither_met_nor_missed():
    """
    Adding it to `met` would claim the concept landed; adding it to `missed`
    would call a good move a failure. It is counted on its own.
    """
    from services.objective_practice import practice_history

    db = _Db([], attempts=[{"verdict": "sound_alternative",
                            "attempted_at": "2026-12-09T00:00:00+00:00",
                            "position_id": "game_g1_m5"}])
    out = await practice_history(db, "user_x", "missed_tactic")
    assert out["met"] == 0, out
    assert out["missed"] == 0, out
    assert out["sound_alternatives"] == 1, out


def test_no_wording_anywhere_claims_the_target_wins_material():
    """The sentence that shipped on 2026-12-09 must not come back."""
    for move in ("Nxe4", "Bxf7+", "Nf3", "h4"):
        text = grade_attempt(_graded_situation(), move)["coaching"].lower()
        for banned in ("wins material", "win material", "prove wins",
                       "winning material"):
            assert banned not in text, (move, text)
