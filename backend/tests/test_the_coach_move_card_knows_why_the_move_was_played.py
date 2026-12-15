"""The coach's own move must carry its reason to the card, and only its own.

Play with Coach 2 does not go through ``_process_move_and_respond_inner`` --
that function returns at its ``unified_v1`` branch and hands the turn to
``_unified_coach_turn``. Only the legacy function read
``opponent.get_teaching_context()``, so every unified coach move reached the
caption layer with no intent at all, even though the engine search for the
student's best reply had already run inside ``get_move`` and been thrown away
one function later.

What the student saw (report_2026-12-14, logged in r100_log.txt):

  * R99,  after the coach's Bd7:  "Bd7 attacks your queen on c6, and it has no
    defender."  True, but the weaker of two true sentences: Qxa8+ wins a rook
    (engine, 1M nodes multipv: Qxa8+ +1239 vs Qb7 +863 vs Qa6 +854).
  * R100, after the coach's Nd8:  "Nd8 -- improving the piece's position."
    Nd8 was one of THREE legal moves; the coach was in check.

Two separate defects, so two separate guards here:

1. The reason must reach the writer -- but ONLY for the move it describes.
   ``last_teaching_context`` keeps whatever the previous call left in it, so a
   scripted opening reply or a finishing move must carry nothing rather than
   a stale claim about an earlier move.
2. A forced reply to check must never be praised as improving a piece. That
   has to hold even when no context arrives, or the false praise comes
   straight back the next time a path forgets to pass one.
"""
import asyncio
import sys
from pathlib import Path

import chess
import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import routes.coach_play as cp  # noqa: E402


# ───────────────────────── the two reported positions ─────────────────────────
# Built by playing the moves, not pasted: a hand-typed FEN put the wrong side
# to move once already and the narration silently returned None.

def _r99_fen_before() -> str:
    """Black (the coach) to move, in check, about to play Bd7."""
    board = chess.Board(
        "r1b1kb1r/p4ppp/2q1n3/4P3/8/2P1BQ1P/PP3PP1/R3K2R w - - 0 19")
    board.push(board.parse_san("Qxc6+"))
    return board.fen()


def _r100_fen_before() -> str:
    """Black (the coach) to move, in check, about to play Nd8."""
    board = chess.Board(
        "r3kb1r/p2b1ppp/2Q1n3/4P3/8/2P1B2P/PP3PP1/R3K2R w - - 0 20")
    board.push(board.parse_san("Qxa8+"))
    return board.fen()


def test_both_reported_positions_were_forced_replies_to_check():
    """Counted with python-chess, never by eye."""
    for fen, played in ((_r99_fen_before(), "Bd7"), (_r100_fen_before(), "Nd8")):
        board = chess.Board(fen)
        assert board.is_check()
        replies = [board.san(m) for m in board.legal_moves]
        assert len(replies) == 3, replies
        assert played in replies


def test_the_logged_position_is_the_one_the_coach_moved_from():
    """Bd7 from R99's board must land on the FEN the next log line recorded."""
    board = chess.Board(_r99_fen_before())
    board.push(board.parse_san("Bd7"))
    assert board.board_fen() == chess.Board(
        "r3kb1r/p2b1ppp/2Q1n3/4P3/8/2P1B2P/PP3PP1/R3K2R w - - 0 20").board_fen()


# ─────────────────── 1. the reason reaches the writer, and only its own ───────

class _Sessions:
    def __init__(self, doc):
        self.doc = doc

    async def find_one(self, flt, projection=None):
        return dict(self.doc)

    async def update_one(self, flt, update):
        return None


class _Db:
    def __init__(self, doc):
        self.coach_sessions = _Sessions(doc)


class _Opponent:
    """Stands in for PedagogicalOpponent.

    ``last_teaching_context`` is sticky in the real class -- it is only
    replaced when the selector runs -- so this stub hands back a context
    whether or not ``get_move`` was called. That is exactly the trap: a caller
    that asks for it after a scripted move gets the PREVIOUS move's reasons.
    """

    human_user_id = None
    opening_practice = None

    def __init__(self, *_args, **_kwargs):
        self.get_move_calls = 0

    async def get_move(self, _fen):
        self.get_move_calls += 1
        return "Nf6"

    def get_teaching_context(self):
        return {
            "v2": True,
            "teaching_goal": "hanging_piece_punishment",
            "intent_reason": "takes the loose piece",
            "why_instructive": "the coach punishes a loose piece",
            "student_best_reply": "Qxa8+",
            "student_best_reply_uci": "c6a8",
        }


def _run_unified_turn(monkeypatch, *, teaching_moves=None, pwc2=False,
                      finisher=None):
    """Drive one unified coach turn and report what reached the writer."""
    seen = {}

    async def _recording_apply(db, session_id, fen, coach_move_san,
                               move_history, teaching_context=None):
        seen["move"] = coach_move_san
        seen["context"] = teaching_context
        return False  # stop before the post-write bookkeeping

    opponent = _Opponent()
    monkeypatch.setattr(cp, "_apply_coach_move", _recording_apply)
    monkeypatch.setattr(cp, "db", _Db({
        "session_id": "s1",
        "experience_version": "unified_v1",
        "action_revision": 0,
        "move_history": [{"by": "player", "move": "e4", "uci": "e2e4"}],
        "user_color": "white",
        "coaching_decisions": [],
        "opening_teaching_moves": teaching_moves or [],
        "pwc2": pwc2,
    }))
    import coach_play.coach_opponent as co
    monkeypatch.setattr(co, "PedagogicalOpponent", lambda *a, **k: opponent)
    if finisher is not None:
        import services.finish_the_game as ftg
        monkeypatch.setattr(ftg, "finishing_move", lambda _fen: finisher)

    asyncio.run(cp._unified_coach_turn(
        session_id="s1",
        user_move="e4",
        fen_after_user=(
            "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"),
        user_rating=1200,
        move_number=1,
        game_over=False,
        expected_action_revision=0,
    ))
    seen["get_move_calls"] = opponent.get_move_calls
    return seen


def test_a_selector_move_carries_its_reason(monkeypatch):
    seen = _run_unified_turn(monkeypatch)
    assert seen["move"] == "Nf6"
    assert seen["get_move_calls"] == 1
    assert seen["context"]["student_best_reply_uci"] == "c6a8"
    assert seen["context"]["v2"] is True


def test_a_scripted_opening_reply_carries_no_reason(monkeypatch):
    """The opening line is read off a list; the selector never ran.

    ``opening_teaching_moves`` is the whole line, both sides, and the branch
    only fires while the game has followed it: index 0 is the student's own
    1.e4, so the coach's scripted reply is index 1.
    """
    seen = _run_unified_turn(monkeypatch, teaching_moves=["e4", "e5"])
    assert seen["move"] == "e5"
    assert seen["get_move_calls"] == 0
    assert seen["context"] is None


def test_a_finishing_move_carries_no_reason(monkeypatch):
    """finish_the_game picks the move; the selector never ran."""
    seen = _run_unified_turn(monkeypatch, pwc2=True, finisher="c5")
    assert seen["move"] == "c5"
    assert seen["get_move_calls"] == 0
    assert seen["context"] is None


# ─────────────── 2. the writer puts the reason where the card reads it ────────

class _AppendRecorder:
    def __init__(self):
        self.entry = None

    async def __call__(self, db, session_id, *, entry, fen_before, fen_after,
                       expected_history_length, extra_set):
        self.entry = entry
        return False  # stop before the post-write bookkeeping


def _apply(monkeypatch, teaching_context):
    recorder = _AppendRecorder()
    monkeypatch.setattr(cp, "_append_move_atomically", recorder)
    monkeypatch.setattr(cp, "db", _Db({
        "game_mode": "coach",
        "experience_version": "unified_v1",
        "user_id": "u1",
    }))
    asyncio.run(cp._apply_coach_move(
        cp.db, "s1",
        "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
        "Nf6", [], teaching_context=teaching_context,
    ))
    return recorder.entry


# get_interactive_coaching reads the move_history ENTRY, not the
# last_coach_move summary field, so these keys have to land on the entry.
_READ_BY_THE_CARD = (
    "v2", "teaching_goal", "teaching_intent", "intent_reason",
    "why_instructive", "student_best_reply", "student_best_reply_uci",
)


def test_the_entry_carries_every_key_the_card_reads(monkeypatch):
    entry = _apply(monkeypatch, {
        "v2": True,
        "teaching_goal": "hanging_piece_punishment",
        "intent_reason": "takes the loose piece",
        "why_instructive": "the coach punishes a loose piece",
        "student_best_reply": "Qxa8+",
        "student_best_reply_uci": "c6a8",
    })
    for key in _READ_BY_THE_CARD:
        assert key in entry, key
    assert entry["student_best_reply_uci"] == "c6a8"
    assert entry["teaching_intent"] == "hanging_piece_punishment"


def test_without_a_reason_the_entry_invents_none(monkeypatch):
    """Absent must stay absent. A default would be a claim nobody searched."""
    entry = _apply(monkeypatch, None)
    for key in _READ_BY_THE_CARD:
        assert key not in entry, key
    assert entry["move"] == "Nf6"
    assert entry["fen_before"].startswith("rnbqkbnr/pppppppp/8/8/4P3")


def test_an_empty_reason_is_treated_as_no_reason(monkeypatch):
    """get_teaching_context() returns {} before the selector has ever run."""
    assert all(k not in _apply(monkeypatch, {}) for k in _READ_BY_THE_CARD)


# ───────────────────────── 3. what the student reads ─────────────────────────

def _narrate(fen_before, played_san, user_color, v2_context):
    from services.live_v5_teaching import coach_move_narration_for_live_move
    return coach_move_narration_for_live_move(
        fen_before=fen_before,
        played_san=played_san,
        user_color=user_color,
        move_history_san=[],
        full_move_number=chess.Board(fen_before).fullmove_number,
        v2_context=v2_context,
        better_reply=False,
        user_doc=None,
        session_doc={},
    ) or {}


_R99_CONTEXT = {
    "v2": True,
    "teaching_goal": "hanging_piece_punishment",
    "student_best_reply_uci": "c6a8",
}


def test_r99_with_its_reason_points_at_the_capture():
    out = _narrate(_r99_fen_before(), "Bd7", "white", _R99_CONTEXT)
    said = f"{out.get('explanation', '')} {out.get('hint_for_user', '')}".lower()
    assert "loose" in said
    assert "capture" in said
    # The weaker true sentence the tester actually saw must be gone.
    assert "attacks your queen" not in said


def test_r100_is_never_praised_as_improving_a_piece():
    """Forced out of check, with a reason and without one."""
    for context in (None, _R99_CONTEXT):
        out = _narrate(_r100_fen_before(), "Nd8", "white", context)
        said = (out.get("explanation") or "").lower()
        assert said, "the narration must not go silent"
        assert "improving the piece's position" not in said
        assert "developing" not in said


def test_a_forced_reply_to_check_says_so_when_nothing_else_is_known():
    out = _narrate(_r100_fen_before(), "Nd8", "white", None)
    assert "had to answer the check" in (out.get("explanation") or "").lower()


def test_the_forced_variant_sits_below_the_threat_variants():
    """A forced escape that still creates a threat must name the threat."""
    import json
    order = json.load(open(
        BACKEND / "data" / "captions" / "R17_coach_move.json",
        encoding="utf-8"))["select_variant"]
    names = [s.get("variant") for s in order]
    forced = names.index("coach_forced_out_of_check")
    assert forced > names.index("coach_threat_undefended")
    assert forced > names.index("coach_retreat")
    assert forced < names.index("coach_quiet_repositioning")


def test_the_forced_fact_is_proved_from_the_board_for_both_sides():
    """No engine, no context field -- the board alone says it was forced."""
    from services.caption_pipeline import inject_coach_move_facts

    cases = (
        (_r100_fen_before(), "Nd8", "white", True, 3),
        # The same coach, not in check, with a free choice.
        ("r1b1kb1r/p4ppp/2q1n3/4P3/8/2P1BQ1P/PP3PP1/R3K2R b - - 0 19",
         "Qxc3+", "white", False, None),
    )
    for fen, san, user_color, expect_check, expect_count in cases:
        board = chess.Board(fen)
        facts = {}
        inject_coach_move_facts(
            facts,
            board_before=board,
            move=board.parse_san(san),
            user_color=user_color,
            coach_move_context={},
        )
        assert facts["coach_was_in_check"] is expect_check, san
        assert facts["coach_reply_count"] == board.legal_moves.count()
        if expect_count is not None:
            assert facts["coach_reply_count"] == expect_count
