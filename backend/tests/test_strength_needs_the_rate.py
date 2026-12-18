"""'You're good at X' needs his rate to back it; one good move is praise for that move (18 Dec).

The R148 gate (FOUNDATION/m9/9G_R148/claims_check_game_review.md): S11 was told "you're
good at answering your opponent's threats" from ONE verified instance
(objective_practice.recent_strengths). His rate backs it (16 wrong in 103, against
32.1% at his level), but every student in the cohort had such an instance, and for S04
(49% against 39%) the same sentence would be false.
"""
from services.coach_chat import voice_violations
from services.coaching_conversation_runtime import StudentContext
from services.objective_practice import strength_is_a_habit


def _axes(wrong, chances, band="advanced", peer=0.321):
    return {"axis:threat_answered": {"title": "Answering their threats", "wrong": wrong, "chances": chances,
                                     "rate": round(wrong / chances, 4), "peer_rate": peer, "band": band}}


def test_a_rate_well_under_his_band_makes_it_a_habit():
    h = strength_is_a_habit("responded_to_threat", _axes(16, 103))
    assert h and h["chances"] == 103


def test_a_rate_worse_than_his_band_is_not_a_habit():
    assert strength_is_a_habit("responded_to_threat", _axes(38, 78, band="beginner_low", peer=0.392)) is None


def test_a_rate_only_a_little_better_is_not_a_habit():
    assert strength_is_a_habit("responded_to_threat", _axes(16, 67)) is None      # 24% vs 32%: could be luck


def test_a_kind_with_no_calibrated_axis_is_never_a_habit():
    assert strength_is_a_habit("found_best_in_critical", _axes(1, 200)) is None


def _student(backed):
    read = {"better_than_peers": [{"title": "Answering their threats"}]} if backed else {}
    return StudentContext(rating=1800, game_read=read)


def test_the_chat_may_not_call_him_good_at_it_without_the_rate():
    text = "I do know you're good at answering your opponent's threats."
    assert "trait_not_backed" in {v["check"] for v in voice_violations(text, student=_student(False))}
    text2 = "I do know you answer your opponent's threats well."
    assert "trait_not_backed" in {v["check"] for v in voice_violations(text2, student=_student(False))}


def test_the_chat_may_say_it_when_the_rate_backs_it():
    text = "I do know you're good at answering your opponent's threats."
    assert "trait_not_backed" not in {v["check"] for v in voice_violations(text, student=_student(True))}


def test_praising_one_move_is_always_allowed():
    text = "In one of your games you answered their threat with Nf3, and that was right."
    assert "trait_not_backed" not in {v["check"] for v in voice_violations(text, student=_student(False))}
