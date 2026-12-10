"""One reason per review card (services/card_reason.py).

23.Qc3 of 93caa134: the tag blamed the king, the caption a kicked bishop, the
question the king again, the Why an unguarded rook. Stockfish: a5 is best and
...Rf8 is the reply; after a5 the same ...Rf8 simply loses the bishop on b6.
"""
import sys
from pathlib import Path

import chess
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import card_reason as cr  # noqa: E402
from services.shape_detectors import simulate_pawn_kicks_piece  # noqa: E402

PIRC = "r5k1/ppp4p/1b2b2q/1N6/P3P3/3Q4/1P4PP/1K3R2 w - - 0 23"


class TestTheQc3Card:
    def test_caption_why_and_question_name_the_same_moves(self):
        r = cr.free_move(PIRC, "Qc3", "a5", ["Rf8", "Rd1"])
        for part in ("caption", "why", "question"):
            assert "Rf8" in r[part], part
        for part in ("caption", "why"):
            assert "a5" in r[part] and "f1" in r[part] and "bishop" in r[part]
        assert "king" not in " ".join(str(v) for v in r.values()).lower()

    def test_the_arrows_are_the_moves_in_the_words(self):
        r = cr.free_move(PIRC, "Qc3", "a5", ["Rf8"])
        assert [(a["from"], a["to"]) for a in r["arrows"]] == [
            ("a4", "a5"), ("a5", "b6"), ("a8", "f8"), ("f8", "f1")]

    def test_it_never_says_the_bishop_is_forced_or_trapped(self):
        r = cr.free_move(PIRC, "Qc3", "a5", ["Rf8"])
        assert not any(w in r["caption"] + r["why"] for w in ("forc", "trap"))

    def test_a_pawn_they_can_take_for_free_kicks_nothing(self):
        assert simulate_pawn_kicks_piece(PIRC, "a5") == []


class TestItStaysSilentWithoutProof:
    @pytest.mark.parametrize("played,best,reply", [
        ("Qc3", "a5", "Qg6"),     # the reply threatens nothing new
        ("Qc3", "h4", "Rf8"),     # the better move makes no threat
        ("Qe2", "a5", "Rf8"),     # the queen still guards f1
        ("Qc3", "a5", "Bxb5"),    # not a move
        ("a5", "a5", "Rf8"),
        ("Qc3", None, "Rf8"),
        ("Qc3", "a5", None),
    ])
    def test_silent(self, played, best, reply):
        assert cr.free_move(PIRC, played, best, [reply] if reply else []) is None

    def test_black_to_move_mirrors(self):
        r = cr.free_move(chess.Board(PIRC).mirror().fen(), "Qc6", "a4", ["Rf1"])
        assert [(a["from"], a["to"]) for a in r["arrows"]][0] == ("a5", "a4")


class TestTheOtherPartsFollow:
    BISHOP = "a5 was better — it attacks the bishop on b6."
    KING_Q = {"narrative": "Your king position got weaker.", "plan": "",
              "question": "Which squares next to your king are harder to defend now?"}

    def test_a_king_question_leaves_a_bishop_caption(self):
        # "defend" is in the question, so the king has to settle it.
        assert cr.aligned_question(self.BISHOP, self.KING_Q) is None

    def test_a_king_question_stays_on_a_king_caption(self):
        q = cr.aligned_question("Your king is stuck in the middle.", self.KING_Q)
        assert q == self.KING_Q

    def test_win_material_back_goes_when_nothing_was_lost(self):
        q = {"narrative": "Slow down here.", "plan": cr._WIN_BACK, "question": ""}
        assert cr.aligned_question("Nf3 was better.", q)["plan"] == ""

    def test_tags(self):
        assert "king_safety" not in cr.allowed_topics(self.BISHOP)
        assert "king_safety" in cr.allowed_topics("Your king is stuck in the middle.")
        assert cr.allowed_topics("Nf3 was better.") == []

    def test_why_about_other_squares_is_not_the_same_reason(self):
        kw = dict(played_san="Qc3", best_san="a5")
        assert not cr.same_reason(self.BISHOP, "Rf8 hits your rook on f1.", **kw)
        assert cr.same_reason(self.BISHOP, "The bishop on b6 is attacked.", **kw)
        assert cr.same_reason("a5 was better.", "Rf8 hits your rook on f1.", **kw)

    def test_a_fork_and_a_mate_are_not_the_same_reason(self):
        kw = dict(played_san="Qf8", best_san="Qh7")
        fork = "Qf8 allows a fork: their queen on d7 attacks your bishop on e7."
        assert not cr.same_reason(fork, "Qd7 threatens Qf5+, and mate follows.", **kw)
        assert cr.same_reason(fork, "Qd7 forks your bishop and rook.", **kw)


class TestTheWhyButton:
    """GET /coach/why: the card's own reason, or nothing."""

    @staticmethod
    def _ask(monkeypatch, card, live):
        import asyncio
        from types import SimpleNamespace

        import routes.coach as coach
        from services import rating_resolver, why_differential, why_queue

        docs = {
            "games": {"game_id": "g"},
            "game_analyses": {
                "stockfish_analysis": {"move_evaluations": [{
                    "move_number": 23, "move": "Qc3", "fen_before": PIRC,
                    "best_move": "a5", "evaluation": "mistake",
                    "pv_after_best": ["a6", "axb6", "axb5", "bxc7"]}]},
                "decryption_v5_data": [dict(card, move_number=23, move_san="Qc3",
                                            is_user_move=True)]},
        }

        class _Db:
            def __getattr__(self, name):
                async def find_one(*a, **k):
                    return docs.get(name)
                return SimpleNamespace(find_one=find_one)

        async def nothing(*a, **k):
            return None

        asked = []

        def engine(*a, **k):
            asked.append(a)
            return {"found": True}

        async def words(*a, **k):
            return None

        monkeypatch.setattr(coach, "db", _Db())
        monkeypatch.setattr(coach, "_attach_words", words)
        monkeypatch.setattr(why_queue, "known_answer", nothing)
        monkeypatch.setattr(rating_resolver, "resolve_coaching_rating", nothing)
        monkeypatch.setattr(why_differential, "WHY_DIFFERENTIAL_ENABLED", True)
        monkeypatch.setattr(why_differential, "explain", engine)
        monkeypatch.setattr(why_differential, "to_response",
                            lambda d: {"found": True, "text": live})
        user = SimpleNamespace(user_id="u", is_reviewer=False)
        out = asyncio.run(coach.get_move_why("g", 23, san="Qc3", opponent=False, user=user))
        return out, asked

    def test_a_proved_reason_answers_at_once(self, monkeypatch):
        r = cr.free_move(PIRC, "Qc3", "a5", ["Rf8"])
        out, asked = self._ask(monkeypatch, {
            "caption": r["caption"], "caption_arrows": r["arrows"],
            "card_reason": {"why": r["why"]}}, "something else")
        assert (out["text"], out["arrows"], asked) == (r["why"], r["arrows"], [])

    def test_a_different_reason_gives_the_better_move_and_is_logged(self, monkeypatch, caplog):
        out, _ = self._ask(monkeypatch, {
            "caption": "a5 was better — it attacks the bishop on b6."},
            "After Rxf5, you lose a rook.")
        assert (out["found"], out["reason"]) == (False, "differs_from_card")
        assert (out["better_move"], out["line"]) == ("a5", ["a5", "a6", "axb6", "axb5"])
        assert "text" not in out
        assert "[why_differs]" in caplog.text and "Rxf5" in caplog.text

    @pytest.mark.parametrize("pv", [["a5", "a6"], ["a6"], ["a6", "Qh8"]])
    def test_the_line_starts_with_the_better_move(self, pv):
        assert cr.better_line(PIRC, "a5", pv) == ["a5", "a6"]

    def test_the_same_reason_is_shown(self, monkeypatch):
        out, _ = self._ask(monkeypatch, {
            "caption": "a5 was better — it attacks the bishop on b6."},
            "The bishop on b6 has to move.")
        assert out["text"] == "The bishop on b6 has to move."
