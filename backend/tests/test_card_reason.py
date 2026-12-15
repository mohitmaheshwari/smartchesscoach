"""One reason per review card (services/card_reason.py).

23.Qc3 of 93caa134: the tag blamed the king, the caption a kicked bishop, the
question the king again, the Why an unguarded rook. Stockfish: a5 is best and
...Rf8 is the reply; after a5 the same ...Rf8 simply loses the bishop on b6.
"""
import asyncio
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

    def _ask(self, monkeypatch, card, live):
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

        noted = self.noted = []

        class _Db:
            def __getattr__(self, name):
                async def find_one(*a, **k):
                    return docs.get(name)

                async def update_one(*a, **k):
                    noted.append((name, a[1]))
                return SimpleNamespace(find_one=find_one, update_one=update_one)

            __getitem__ = __getattr__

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
        (name, change), = self.noted
        assert name == "why_queue"
        assert change["$setOnInsert"]["status"] == "differs_from_card"
        assert not {"live_reason", "stored_best"} & set(change["$set"])
        assert change["$set"]["differs"]["why"] == "After Rxf5, you lose a rook."

    @pytest.mark.parametrize("pv", [["a5", "a6"], ["a6"], ["a6", "Qh8"]])
    def test_the_line_starts_with_the_better_move(self, pv):
        assert cr.better_line(PIRC, "a5", pv) == ["a5", "a6"]

    def test_the_same_reason_is_shown(self, monkeypatch):
        out, _ = self._ask(monkeypatch, {
            "caption": "a5 was better — it attacks the bishop on b6."},
            "The bishop on b6 has to move.")
        assert out["text"] == "The bishop on b6 has to move."


class TestTheRealReason:
    """"It also hits X" gives way to the reason that holds up."""

    FILLER = (" The same piece on a square that attacks more things is the better move.")

    @pytest.mark.parametrize("fen,played,best,hits,pv_played,pv_best,said", [
        # the knight wins a pawn; that it also looks at c6 is by the way
        ("r1bqkbnr/pppp1ppp/2n5/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq - 0 4", "Ng5", "Nxd4",
         "knight on c6", ["Be7"], ["Nf6", "Nxc6"], "it wins the pawn on d4."),
        # the knight hits the queen and a rook, not just a pawn
        ("r1bq1r2/ppp1n1bk/3p2pp/5p2/2BpPN2/3P1N2/PPP2PPP/R2Q1RK1 w - - 0 13", "Nh3", "Ne6",
         "pawn on c7", ["fxe4"], ["Bxe6", "Bxe6"],
         "it attacks the queen on d8 and the rook on f8 at once."),
        # the bishop was pinning the knight to the queen
        ("r2qr1k1/5ppp/2pb1n2/ppn5/6b1/1PN2N1P/PB1P1PP1/RB1Q1RK1 b - - 2 16", "Be6", "Bh5",
         "knight on f3", ["d4"], ["Bf5"], "it keeps their knight on f3 pinned to the queen."),
    ])
    def test_the_better_move(self, fen, played, best, hits, pv_played, pv_best, said):
        was = f"{played} was a mistake. {best} was better — it also hits the {hits}." + self.FILLER
        now = cr.reword(was, fen_before=fen, played_san=played, best_san=best,
                        pv_after_played=pv_played, pv_after_best=pv_best)
        assert now["caption"] == f"{played} was a mistake. {best} was better — {said}"

    def test_what_the_move_lost(self):
        now = cr.reword(
            "Be3 was a mistake. Bb2 was better — it also hits the pawn on g7." + self.FILLER,
            fen_before="4n3/6pk/4n2p/2p5/1pP1P3/1P4Q1/7P/2Bq1BK1 w - - 2 39",
            played_san="Be3", best_san="Bb2", pv_after_played=["Qxb3"], pv_after_best=[])
        assert now["caption"] == (
            "Be3 was a mistake. It blocks your queen from guarding the pawn on b3, "
            "so Qxb3 takes it. Bb2 was better.")

    def test_a_knight_with_nowhere_to_go(self):
        fen = "r2r2k1/2p1bp2/p1n2p1p/1p1Pp3/4N3/1B1R4/PP3PPP/3R2K1 b - - 0 21"
        r = cr.real_reason(fen, "Nb4", "Nd4", ["Rg3+", "Kf8", "a3"], [])
        assert r["kind"] == "trapped"
        assert r["played"] == "Then a3 attacks your knight on b4, and it has nowhere safe to go."

    def test_without_a_reason_the_better_move_stays_and_the_filler_goes(self):
        now = cr.reword(
            "Qe5 loses to Nh6+. Qe6 was better — it also hits the pawn on c4." + self.FILLER,
            fen_before="2r1r1k1/3n1p1p/pp1q2p1/2p2NQ1/2Pp4/3P1R1P/PP4P1/R5K1 b - - 3 25",
            played_san="Qe5", best_san="Qe6", pv_after_played=["Nh6+"], pv_after_best=["Nh6+"])
        assert (now["kind"], now["caption"]) == (None, "Qe5 loses to Nh6+. Qe6 was better.")

    def test_the_attack_that_matters_is_the_one_named(self):
        was = ("Rxe6 loses to Nf3+. Re4 was better — it attacks the pawn on e6 that nothing is "
               "guarding, and your rook can take it next move. Late in the game, go looking for "
               "pawns nobody guards.")
        now = cr.reword(was, fen_before="5r1k/1p2N2p/p3p1p1/4R3/3q3n/6R1/PP3P2/4Q1K1 w - - 0 34",
                        played_san="Rxe6", best_san="Re4", pv_after_played=["Nf3+"],
                        pv_after_best=["Qf6", "Rxe6"])
        assert now["caption"].startswith(
            "Rxe6 loses to Nf3+. Re4 was better — it attacks the queen on d4.")

    def test_a_true_attack_is_left_alone(self):
        assert cr.reword("c6 was a mistake. h6 was better — it attacks the knight on g5.",
                         fen_before="r4rk1/1ppb1p1p/p2ppnp1/4n1N1/4P3/1BNP4/PPP2PPP/3R1RK1 b - - 7 15",
                         played_san="c6", best_san="h6", pv_after_played=["d4"],
                         pv_after_best=["Nh3"]) is None

    def test_move_seventeen_is_not_late_in_the_game(self):
        late = " Late in the game, go looking for pawns nobody guards."
        said = "c3 was a mistake. Nf6 was better — it attacks the pawn on e4."
        kw = dict(played_san="c3", best_san="Nf6", pv_after_played=["Bxc3"], pv_after_best=["Bc3"])
        now = cr.reword(said + late,
                        fen_before="rn2k1nr/p4ppp/b1p1p3/8/P1pPP3/5N2/1pRBBPPP/3R2K1 b kq - 1 16", **kw)
        assert now["caption"] == said

    def test_a_queen_the_move_shut_in(self):
        r = cr.real_reason("r3k2r/pp2bp1p/1qn1p1p1/3p3n/3P2Q1/2PB3P/PP1N1PP1/R1B2RK1 w kq - 0 13",
                           "Nf3", "Re1", ["f5"], [])
        assert r["played"] == "Then f5 attacks your queen on g4, and it has nowhere safe to go."

    def test_the_queen_keeps_its_way_out(self):
        fen = "r3k2r/pp2bp1p/1qn1p1p1/3p3n/3P2Q1/2PB3P/PP1N1PP1/R1B2RK1 w kq - 0 13"
        r = cr.real_reason(fen, "a3", "Re1", ["f5"], [])
        assert r is None or r["kind"] != "trapped"          # nothing stands on f3: it goes back

    def test_the_move_that_leaves_the_fork(self):
        was = ("Qe7 allows Qd5 forking your rook on f3 and knight on c6. Rf4 was better — it "
               "attacks the pawn on f2 that nothing is guarding, and your rook can take it next move.")
        now = cr.reword(was, fen_before="2rq4/7k/2nb2p1/pQ2p1Pp/Pp6/1P3r1P/1BP2P2/1K1R3R b - - 1 28",
                        played_san="Qe7", best_san="Rf4", pv_after_played=["Qd5"],
                        pv_after_best=["Rd5", "Nd4", "Qb7+", "Qc7"])
        assert now["caption"].endswith("Rf4 was better — it gets your rook out of that fork.")

    def test_the_move_that_guards_what_they_take(self):
        was = ("Qd8 loses to Nxf6+. Be5 was better — it attacks the pawn on b2 that nothing is "
               "guarding, and your bishop can take it next move.")
        now = cr.reword(was, fen_before="2r2rk1/pp3p1p/1q1b1p2/3N1p2/7Q/P6P/1PP2PP1/3R1RK1 b - - 0 18",
                        played_san="Qd8", best_san="Be5", pv_after_played=["Nxf6+"],
                        pv_after_best=["Nxb6", "axb6", "c3", "Kg7"])
        assert now["caption"] == "Qd8 loses to Nxf6+. Be5 was better — it guards the pawn on f6."

    def test_taking_back_is_not_winning(self):
        fen = "r1bqkbnr/pppp1ppp/2n5/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq - 0 4"
        r = cr.real_reason(fen, "Ng5", "Nxd4", ["Be7"], [], "d4")
        assert r["better"] == "it takes the pawn back"

    def test_a_piece_left_hanging_is_seen_without_a_stored_line(self):
        fen = "r1bqkbnr/pppp1ppp/2n5/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq - 0 4"
        r = cr.real_reason(fen, "Nh4", "Nxd4", [], [], "d4")
        assert r["played"] == "Qxh4 takes your knight on h4."

    def test_another_caption_is_left_alone(self):
        assert cr.reword("Qe6 was better — it castles.", fen_before=PIRC, played_san="Qc3",
                         best_san="a5", pv_after_played=[], pv_after_best=[]) is None


class TestItTakes:
    MESS = (" After they take back, the attacker is gone AND their pawns are left in a mess.")
    FREE = (" Before every move, look for a free piece to take — being a piece up makes "
            "everything easier.")
    WORSE = " Even after they take back, the trade leaves them worse off."

    def test_two_rooks_for_a_queen_is_not_a_free_piece(self):
        now = cr.reword("Be3 was a small mistake. Qxe8 was better — it takes the rook on e8."
                        + self.FREE,
                        fen_before="4rrk1/ppp2p1p/5qp1/8/6b1/3P1N2/PPP1QPPK/R1B1R3 w - - 2 16",
                        played_san="Be3", best_san="Qxe8", pv_after_played=["Re5", "Kg3"],
                        pv_after_best=["Rxe8", "Rxe8+", "Kg7", "Re3"])
        assert now["caption"] == ("Be3 was a small mistake. Qxe8 was better — you get two rooks "
                                  "for your queen.")

    def test_a_piece_that_is_free_is_left_alone(self):
        assert cr.reword("Re1+ was a mistake. hxg6 was better — it takes the knight on g6."
                         + self.FREE,
                         fen_before="4r3/ppp4p/1b1p1QNk/8/3P4/2P5/PP4PP/6K1 b - - 0 25",
                         played_san="Re1+", best_san="hxg6", pv_after_played=["Kf2"],
                         pv_after_best=["h4"]) is None

    def test_rooks_come_off_and_no_pawn_moves(self):
        now = cr.reword("Rc1 was a bad mistake. Rxd2 was better — it takes the rook that was "
                        "attacking your pawn on d6." + self.MESS,
                        fen_before="3R4/5pkp/3P2p1/p7/P7/5P1P/r2r4/3R2K1 w - - 6 37",
                        played_san="Rc1", best_san="Rxd2", pv_after_played=["Rxa4", "d7"],
                        pv_after_best=["Rxd2", "Kf1", "Kf6", "Ra8"])
        assert now["caption"] == ("Rc1 was a bad mistake. Rxd2 was better — it trades rooks. "
                                  "Their rook was threatening checkmate.")

    def test_the_knight_that_was_about_to_take(self):
        now = cr.reword("Rb8 loses to Nxf6+. Bxd5 was better — it takes the knight that was "
                        "attacking your pawn on b4." + self.MESS,
                        fen_before="r2q1r2/4bppk/p1npbn1p/2pNp3/Pp2P3/3PBN1P/BPPQ1PP1/1K1R3R b - - 0 14",
                        played_san="Rb8", best_san="Bxd5", pv_after_played=["Nxf6+", "Bxf6"],
                        pv_after_best=["Bxd5", "Nxd5", "exd5", "Na7"])
        assert now["caption"].endswith("it takes the knight on d5 before it can play Nxf6+.")

    def test_the_attacked_bishop_is_traded_off(self):
        now = cr.reword("Ba4 lets b5 attack the bishop on a4. Bxc6+ was better — it takes the "
                        "knight that was attacking your pawn on d4." + self.MESS,
                        fen_before="r1bqkbnr/1p3ppp/p1n5/1Bpp4/3P4/5N2/PPP2PPP/RNBQK2R w KQkq - 0 7",
                        played_san="Ba4", best_san="Bxc6+", pv_after_played=["b5", "c4"],
                        pv_after_best=["bxc6", "O-O"])
        assert now["caption"].endswith(
            "your bishop was under attack, and this trades it for their knight.")

    def test_with_nothing_more_to_say_only_the_promise_goes(self):
        now = cr.reword("Nd7 was a mistake. axb5 was better — it takes the pawn on b5." + self.WORSE,
                        fen_before="r1q2rk1/1p2bppp/p3pn2/nP1p4/P2P1B2/2PB1Q1P/3N1PP1/R1R3K1 b - - 4 16",
                        played_san="Nd7", best_san="axb5", pv_after_played=["c4", "dxc4"],
                        pv_after_best=["axb5", "Qd8", "g4", "Ne8"])
        assert now["caption"] == "Nd7 was a mistake. axb5 was better — it takes the pawn on b5."

    def test_a_trade_written_the_same_for_both_sides(self):
        assert cr.better_line("3R4/5pkp/3P2p1/p7/P7/5P1P/r2r4/3R2K1 w - - 6 37", "Rxd2",
                              ["Rxd2", "Kf1", "Kf6"]) == ["Rxd2", "Rxd2", "Kf1", "Kf6"]


class TestComesStraightBack:
    LOST = "Your {} comes straight back to {}. The move loses time."

    def test_out_and_home_at_once_is_lost_time(self):
        now = cr.reword(self.LOST.format("knight", "d7"),
                        fen_before="rb3rk1/1pqn1ppp/2p1p1b1/p7/2NP4/2P1BBP1/PP2QPP1/3RR1K1 b - - 0 16",
                        played_san="Nf6", best_san="a4", pv_after_played=["Ne5", "Nd7"],
                        pv_after_best=["Qd2", "h6"])
        assert now["caption"] == self.LOST.format("knight", "d7") + " a4 was better."

    def test_a_move_that_took_a_pawn_did_not_lose_time(self):
        now = cr.reword(self.LOST.format("queen", "d7"),
                        fen_before="4r1k1/1p1q1ppp/4pn2/1P6/2RP4/2P1Q2P/r2N1PP1/2R3K1 b - - 2 25",
                        played_san="Qxb5", best_san="Nd5", pv_after_played=["Rc5", "Qd7"],
                        pv_after_best=["Qd3", "Rb2"])
        assert now["caption"] == (
            "You played Qxb5; Nd5 was stronger — it attacks the queen on e3.")

    def test_the_missed_pin_is_the_point(self):
        now = cr.reword(self.LOST.format("queen", "c7"),
                        fen_before="6k1/2Q5/6p1/3q3p/7P/3P2P1/7K/8 w - - 26 69",
                        played_san="Qc8+", best_san="Qc4",
                        pv_after_played=["Kh7", "Qc4", "Qf3", "Qc7+"],
                        pv_after_best=["Qxc4", "dxc4"])
        assert now["caption"].endswith("Qc4 was stronger — it pins the queen on d5 to their king.")

    def test_the_rest_of_the_caption_is_kept(self):
        now = cr.reword(self.LOST.format("king", "g7") + " Kg8 loses to Nh6+. Kh8 was better.",
                        fen_before="2r1r3/3n1pkp/pp4p1/2p1qNQ1/2Pp4/3P1R1P/PP4P1/R5K1 b - - 7 27",
                        played_san="Kg8", best_san="Kh8", pv_after_played=["Nh6+", "Kg7"],
                        pv_after_best=["Nh6", "Re7"])
        assert now["caption"] == "Kg8 loses to Nh6+. Kh8 was better."

    def test_a_mistake_with_no_caption_still_names_the_better_move(self):
        now = cr.reword("", fen_before="4r1k1/1p1q1ppp/4pn2/1P6/2RP4/2P1Q2P/r2N1PP1/2R3K1 b - - 2 25",
                        played_san="Qxb5", best_san="Nd5", pv_after_played=["Rc5", "Qd7"],
                        pv_after_best=["Qd3", "Rb2"])
        assert now["caption"] == (
            "You played Qxb5; Nd5 was stronger — it attacks the queen on e3.")

    def test_a_capture_is_never_called_undone(self):
        from services.caption_pipeline import move_is_undone
        assert move_is_undone("r6r/pk5p/2pq1p2/3pbQ2/1Np5/2P5/PP3PPP/R3R1K1 b - - 6 22",
                              "Bxh2+", ["Kh1", "Be5"]) is None


class TestTheBetterMoveIsNamed:
    FEN = "4r1k1/1p1q1ppp/4pn2/1P6/2RP4/2P1Q2P/r2N1PP1/2R3K1 b - - 2 25"
    LINES = dict(pv_after_played=["Rc5", "Qd7"], pv_after_best=["Qd3", "Rb2"])

    @pytest.mark.parametrize("empty", [
        "You reposition the queen; a more active try was available here.",
        "You take the pawn.",
        "You finally play Qxb5 — the plan you had been missing. Good."])
    def test_a_caption_that_says_nothing_is_replaced(self, empty):
        now = cr.reword(empty, fen_before=self.FEN, played_san="Qxb5", best_san="Nd5", **self.LINES)
        assert now["caption"] == "You played Qxb5; Nd5 was stronger — it attacks the queen on e3."

    def test_a_caption_that_forgot_it_gets_it(self):
        now = cr.reword("Qxb5 was a small mistake.", fen_before=self.FEN, played_san="Qxb5",
                        best_san="Nd5", **self.LINES)
        assert now["caption"] == ("Qxb5 was a small mistake. Nd5 was better — it attacks the "
                                  "queen on e3.")

    def test_a_caption_that_names_it_is_left_alone(self):
        assert cr.reword("Qxb5 was a small mistake and it costs a pawn. Nd5 was better.",
                         fen_before=self.FEN,
                         played_san="Qxb5", best_san="Nd5", **self.LINES) is None


class TestWhatTheirReplyDoes:
    def say(self, caption, fen, played, best, after_played, after_best):
        now = cr.reword(caption, fen_before=fen, played_san=played, best_san=best,
                        pv_after_played=after_played, pv_after_best=after_best)
        return now["caption"] if now else caption

    def test_a_check_that_wins_something_says_what(self):
        assert self.say(
            "Kd3 loses to Rd4+. Kc5 was better.", "8/1kpR4/p2P4/3Pp3/1PK1r3/8/8/8 w - - 1 46",
            "Kd3", "Kc5", ["Rd4+", "Ke3", "Rxd5", "Rxc7+"], ["Kc8", "Rxc7+"]
        ) == "Kd3 loses to Rd4+. After Ke3, Rxd5 takes your pawn on d5. Kc5 was better."

    def test_a_check_that_wins_nothing_is_only_a_check(self):
        assert self.say(
            "Ba6 loses to Bg5+. Ne6 was better.",
            "r1bk1r2/p2p3p/1p1p2p1/3Np3/3n4/3P4/PP5P/R1BK2R1 b - - 0 20",
            "Ba6", "Ne6", ["Bg5+", "Kc8", "Rc1+", "Nc6"], ["Bh6", "Rf5"]
        ) == ("Ba6 lets Bg5+ come in with check, and you can't take it. Ne6 was better \u2014 then "
              "your knight can take their bishop if it checks on g5.")

    def test_a_queen_taken_with_check_is_said_so(self):
        assert self.say(
            "Bxh6 loses to Rxe1+. h3 was better.",
            "4rrk1/p1p2pp1/1p5p/8/8/4Bq2/P1P2P1P/3RQ1K1 w - - 0 21",
            "Bxh6", "h3", ["Rxe1+", "Rxe1", "gxh6", "h3"], ["Re6", "Kh2"]
        ) == "Bxh6 lets Rxe1+ take your queen on e1 with check. h3 was better."

    def test_a_check_that_comes_either_way_is_not_the_reason(self):
        assert self.say(
            "c5 loses to Qf4+. cxb5 was better.",
            "5rk1/3b1p1p/p4qp1/1p2p3/PPPpP1P1/3P3P/6BK/R2Q4 w - - 0 23",
            "c5", "cxb5", ["Qf4+", "Kg1", "Qe3+", "Kh2"], ["axb5", "a5", "Qf4+", "Kh1"]
        ).startswith("c5 was not the best move. cxb5 was better")

    def test_taking_a_queen_is_not_a_skewer(self):
        said = self.say(
            "Qe4 allows Qxe4+, skewering your pawn on b7 — when it moves, your rook on a8 goes "
            "too. Kh8 covers e4. When two of your pieces share a line, ask what happens if the "
            "front one must move.",
            "r7/1pBP1p1k/pb2r3/1P6/3p4/5q1p/P4P1K/1Q4R1 b - - 8 36",
            "Qe4", "Kh8", ["Qxe4+", "Rxe4", "Bxb6", "Re2"], ["Bg3", "Rg8"])
        assert said == ("Qe4 loses to Qxe4+. After Rxe4, Bxb6 takes your bishop on b6. "
                        "Kh8 was better.")

    def test_a_fork_you_can_take_is_only_a_trade(self):
        assert self.say(
            "Bxc5 allows Nxe4 forking your bishop on c5 and knight on f6. Nxc5 was better.",
            "1q3rk1/p3bppp/Bp2pn2/2Pp4/4n1b1/1QP1PN2/PP1N1PPP/R3K2R b KQ - 0 14",
            "Bxc5", "Nxc5", ["Nxe4", "Nxe4", "Bd3", "f5"], ["Qb5", "e5"]
        ) == ("Bxc5 lets them trade knights. Nxc5 was better — take with your knight, "
              "not your bishop.")

    def test_a_real_fork_is_left_alone(self):
        caption = "Kc7 allows Nf7 forking your queen on d6 and rook on h8. Be8 was better."
        assert self.say(caption, "2rk1b1r/pp1b2pp/3qp3/3pN2Q/8/8/PB3PPP/3R1RK1 b - - 6 18",
                        "Kc7", "Be8", ["Nf7", "Qe7", "Rc1+", "Kb6"], ["Qg5+", "Qe7"]) == caption


class TestAnOpenLine:
    LINE = " — it puts your rook on a line where none of your own pawns are in the way."

    def test_a_mate_threat_is_the_point(self):
        now = cr.reword("You played Re1+. Re2 was stronger" + self.LINE.replace(" —", ":"),
                        fen_before="1k2r3/pp3p1p/2p3p1/8/3P2Q1/2q2P2/P5PP/1K5R b - - 1 24",
                        played_san="Re1+", best_san="Re2", pv_after_played=["Rxe1", "Qxe1+"],
                        pv_after_best=["Qf4+", "Kc8"])
        assert now["caption"].endswith("Re2 was stronger: it threatens checkmate with Qb2.")

    def test_an_open_file_is_named(self):
        now = cr.reword("Nf3 was a small mistake. Rfe1 was better" + self.LINE,
                        fen_before="r1b2r1k/pp3pp1/3q4/3p4/5n2/3B4/PPQN1PPP/R4RK1 w - - 2 22",
                        played_san="Nf3", best_san="Rfe1", pv_after_played=["Bg4", "Ne1"],
                        pv_after_best=["Qf6", "Bf1"])
        assert now["caption"].endswith("Rfe1 was better — it puts your rook on the open e-file.")

    def test_two_rooks_on_one_file(self):
        now = cr.reword("Rb8 was a big mistake. Rdh8 was better" + self.LINE,
                        fen_before="3r4/8/pN1p2k1/4p1p1/2P1P1Pr/3P2K1/5P2/5R2 b - - 9 44",
                        played_san="Rb8", best_san="Rdh8", pv_after_played=["c5", "dxc5"],
                        pv_after_best=["d4", "Rh2"])
        assert now["caption"].endswith("it puts both your rooks on the h-file.")

    def test_a_rook_already_on_the_line_did_not_take_it(self):
        now = cr.reword("Kf7 was a small mistake. Rh5 was better" + self.LINE,
                        fen_before="6k1/8/p7/2p1r3/P1R5/5K1P/6P1/8 b - - 1 43",
                        played_san="Kf7", best_san="Rh5", pv_after_played=["g4", "Kf6"],
                        pv_after_best=["Kg4", "Re5"])
        assert now["caption"] == "Kf7 was a small mistake. Rh5 was better."


# ── the real game loop ──────────────────────────────────────────────────

class _NoRows:
    """A database with nothing in it."""

    def __getattr__(self, _name):
        return _NoRows()

    def __getitem__(self, _name):
        return _NoRows()

    def __call__(self, *_a, **_k):
        return _NoRows()

    def __await__(self):
        async def none():
            return None
        return none().__await__()

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration

    async def to_list(self, *_a, **_k):
        return []

    async def find_one(self, *_a, **_k):
        return None


SCOTCH = "r1bqkbnr/pppp1ppp/2n5/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq - 0 4"


def _scotch_card(monkeypatch, played, pv, pgn):
    """The card for the student's fourth move, and the square reword was handed."""
    from services.game_decryption_v5_service import generate_game_decryption_v5
    handed = []
    real = cr.reword

    def spy(caption, **kw):
        handed.append(kw["last_capture"])
        return real(caption, **kw)
    monkeypatch.setattr(cr, "reword", spy)
    evaluation = dict(move_number=4 if "4." in pgn else 1, move=played, fen_before=SCOTCH,
                      best_move="Nxd4", best_move_uci="f3d4", cp_loss=192, eval_before=17,
                      eval_after=-175, pv_after_best=["Nf6", "Nxc6", "bxc6", "Bd3"],
                      pv_after_played=pv, phase="opening", is_critical=True,
                      critical_reason="tactical_error", cognitive_gap="missed_tactic",
                      is_opponent_move=False, evaluation="mistake")
    cards = asyncio.run(generate_game_decryption_v5(
        pgn, "white", [evaluation], "u1", _NoRows(), game_id="g1",
        opponent_move_evaluations=[], persist_learning_side_effects=False,
        allow_llm_polish=False))
    return next(c for c in cards if c["move_san"] == played), handed[-1]


class TestInTheGameLoop:
    def test_their_capture_is_the_one_handed_over(self, monkeypatch):
        card, handed = _scotch_card(monkeypatch, "Ng5", ["Be7", "Nf3", "Nf6", "Nbd2"],
                                    "1. e4 e5 2. Nf3 Nc6 3. d4 exd4 4. Ng5 *")
        assert handed == "d4"
        assert card["caption"] == "Ng5 was a mistake. Nxd4 was better — it takes the pawn back."

    def test_the_students_own_capture_is_not_theirs(self, monkeypatch):
        # Nothing was taken before; the student's own move takes on d4.
        _card, handed = _scotch_card(
            monkeypatch, "Qxd4", ["Nxd4", "Nxd4"],
            f'[SetUp "1"]\n[FEN "{SCOTCH.replace(" 0 4", " 0 1")}"]\n\n1. Qxd4 *')
        assert handed is None


class TestACardThatOnlyNamesTheBetterMove:
    """"g4 was a mistake. g3 was better." teaches nothing; the board often can."""

    @staticmethod
    def say(text, fen, played, best, after_played, after_best):
        out = cr.reword(text, fen_before=fen, played_san=played, best_san=best,
                        pv_after_played=after_played, pv_after_best=after_best)
        return out and out["caption"]

    def test_it_says_what_the_better_move_does(self):
        assert self.say(
            "g4 was a mistake. g3 was better.",
            "4r1k1/1p2r2p/p3pqp1/3pRn2/3P4/2N5/PP3PPP/3QR1K1 w - - 8 23", "g4", "g3",
            ["Nh4", "f4", "Qxf4", "Rf1"], ["Nd6", "R1e3", "Nc4", "Rf3"],
        ) == ("g4 was a mistake. g3 was better — it stops Nh4, because your pawn would "
              "take it.")

    def test_it_says_what_the_move_played_loses(self):
        assert self.say(
            "Be3 was a mistake. Ne2 was better.",
            "rn1qkbnr/pp4pp/2p5/3pPb2/4p3/1B6/PPP2PPP/RNBQK1NR w KQkq - 2 8", "Be3", "Ne2",
            ["Nd7", "Nc3", "Nxe5", "f3"], ["Qe7", "O-O", "Nd7", "c4"],
        ) == ("Be3 was a mistake. It loses to Nd7. After Nc3, Nxe5 takes your pawn on e5. "
              "Ne2 was better.")

    def test_a_knight_trade_is_not_a_knight_lost(self):
        assert self.say(
            "Nd5 was a mistake. h4 was better.",
            "r2qr1k1/1bp1npb1/pp1p1n1p/4p1p1/4P1P1/P1NPBB1P/1PPQ1P1N/R4RK1 w - - 0 15",
            "Nd5", "h4", ["Nexd5", "exd5", "Bxd5", "Bxd5"],
            ["gxh4", "g5", "hxg5", "Bxg5"],
        ) == ("Nd5 was a mistake. After the trades on d5 you are a pawn down. h4 was better.")

    def test_a_bishop_won_straight_back_is_not_lost(self):
        said = self.say(
            "You played Bb5; a5 was the stronger move here.",
            "r1r3k1/2qb1p2/p2p1npB/4p3/2P1P2N/3P2N1/5PPP/2Q2RK1 b - - 0 25", "Bb5", "a5",
            ["Ngf5", "Nh7", "cxb5", "gxf5"], ["Ngf5", "Qd8", "Qg5", "Bxf5"])
        assert "cxb5" not in said and "takes your bishop" not in said

    def test_a_loss_the_better_move_has_too_is_not_the_reason(self):
        assert self.say(
            "Qe5 was not the best move. Qe6 was better.",
            "2r1r1k1/3n1p1p/pp1q2p1/2p2NQ1/2Pp4/3P1R1P/PP4P1/R5K1 b - - 3 25", "Qe5", "Qe6",
            ["Nh6+", "Kg7", "Rxf7+", "Kh8"], ["Nh6+", "Kg7", "Rxf7+", "Kh8"]) is None


class TestAFactBesideThePoint:
    """"Your rook on f8 has very little room" is true and is not why c4 was a mistake."""

    say = staticmethod(TestACardThatOnlyNamesTheBetterMove.say)

    def test_the_proved_reason_takes_its_place(self):
        assert self.say(
            "Qh5 was a small mistake. Qh3 was better. Your queen on h5 is out alone — your "
            "other pieces haven't joined the fight.",
            "5rk1/5pp1/1q6/8/6QR/8/r4PPP/5RK1 w - - 2 32", "Qh5", "Qh3", [], [],
        ) == ("Qh5 was a small mistake. Qh3 was better — it threatens checkmate with Rh8.")

    def test_it_goes_when_another_reason_is_there(self):
        assert self.say(
            "Nd5. Your rook on f1 has very little room. Qd6 was better — it attacks the queen "
            "on c7.", "r1b2rk1/ppq1npbp/4p1p1/8/2P5/2N2N2/PP2BPPP/R2Q1RK1 w - - 0 14",
            "Nd5", "Qd6", [], []) == "Qd6 was better — it attacks the queen on c7."

    def test_it_stays_when_the_move_itself_did_it(self):
        text = ("Qh5 was a small mistake. h3 was better. Your queen on h5 is out alone — "
                "your other pieces haven't joined the fight.")
        assert self.say(text, "6k1/5pp1/7p/8/8/8/3Q1PPP/6K1 w - - 0 1", "Qa5", "h3", [], []
                        ) != text
        text = text.replace("h5", "a5")
        assert self.say(text, "6k1/5pp1/7p/8/8/8/3Q1PPP/6K1 w - - 0 1", "Qa5", "h3", [], []
                        ) is None


class TestAnOpponentsKingMove:
    FACTS = dict(moving_piece_type="king", played_san="Kd6", mover_is_user=False, cp_loss=0)

    def test_an_unmeasured_king_move_is_not_called_safe(self):
        from services.caption_fallback_tiers import tier23_caption
        assert "safe" not in tier23_caption({**self.FACTS, "mover_loss_unknown": True})[0]

    def test_a_losing_king_move_is_not_called_safe(self):
        from services.caption_fallback_tiers import tier23_caption
        assert "safe" not in tier23_caption({**self.FACTS, "mover_cp_loss": 318})[0]

    def test_a_quiet_king_move_still_is(self):
        from services.caption_fallback_tiers import tier23_caption
        assert "safe" in tier23_caption(self.FACTS)[0]


class TestVaguePraise:
    """A square described is not a reason; what the move does from there is."""

    say = staticmethod(TestACardThatOnlyNamesTheBetterMove.say)

    def test_the_knight_guards_the_pawn_they_would_win(self):
        assert self.say(
            "Ng5 lets h6 attack the knight on g5. Nc3 was better — it puts your knight on a "
            "square where your pawn on b2 defends it and no enemy pawn attacks it.",
            "rnbqkbnr/pp2pppp/2p5/3p4/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 3", "Ng5", "Nc3",
            ["h6", "Nf3", "dxe4", "Ne5"], ["dxe4", "Nxe4", "Nf6", "Qe2"],
        ) == ("Ng5 lets h6 attack the knight on g5. Nc3 was better — it guards the pawn on "
              "e4.")

    def test_the_knight_gets_away(self):
        assert self.say(
            "Bc4 lets hxg5 win your knight on g5. Nf3 was better — it puts your knight on a "
            "square where your queen on d1 defends it and no enemy pawn attacks it.",
            "rnbqkb1r/ppp2pp1/3p1n1p/4p1N1/4P3/8/PPPP1P1P/RNBQKBR1 w Qkq - 0 7", "Bc4", "Nf3",
            ["hxg5", "d3", "Be7", "Nc3", "O-O", "h3", "c6"], ["c5", "Bc4", "Bg4", "Nc3"],
        ) == ("Bc4 lets hxg5 win your knight on g5. Nf3 was better — it moves your knight to "
              "safety.")

    def test_a_line_that_stops_before_the_knight_is_settled_gives_no_reason(self):
        """The same card with a line that ends on d5, where White threatens to
        win the knight back: line_balance cannot tell, so no reason is put
        after the better move (services/piece_claims.py)."""
        said = self.say(
            "Bc4 lets hxg5 win your knight on g5. Nf3 was better — it puts your knight on a "
            "square where your queen on d1 defends it and no enemy pawn attacks it.",
            "rnbqkb1r/ppp2pp1/3p1n1p/4p1N1/4P3/8/PPPP1P1P/RNBQKBR1 w Qkq - 0 7", "Bc4", "Nf3",
            ["hxg5", "d4", "Nc6", "d5"], ["c5", "Bc4", "Bg4", "Nc3"])
        assert "to safety" not in said

    def test_the_bishop_steps_out_of_the_fork(self):
        assert self.say(
            "Nf6 allows Nh4 forking your queen on g6 and bishop on f5. Be4 was better — it "
            "moves into the middle, where it takes squares away from their pieces.",
            "r3r1k1/pp1n1ppp/2p3q1/3p1b2/3P4/2P2N2/P1PQBPPP/2R1R1K1 b - - 4 14", "Nf6", "Be4",
            ["Nh4", "Ne4", "Qf4", "Qd6"], ["Nh4", "Qf6", "g3", "b5"],
        ).endswith("Be4 was better — it gets your bishop out of that fork.")

    def test_a_centre_pawn_in_the_opening_keeps_its_reason(self):
        text = ("g6 was a mistake. d5 was better — it moves into the middle, where it takes "
                "squares away from their pieces.")
        assert self.say(
            text, "r1bq1rk1/p2pbppp/1pn1pn2/2p5/4P3/2PPB1NP/PP2BPP1/RN1QK2R b KQ - 1 8", "g6",
            "d5", ["d4", "d5", "e5", "Nd7"], ["O-O", "Ba6", "Qa4", "Bb7"]) is None

    def test_a_slow_pawn_move_lesson_reads_as_a_sentence(self):
        assert self.say(
            "a6 was a mistake. Nf6 was better — In the opening, a slow pawn move wastes time — "
            "bring a piece out toward the middle instead.",
            "rnbqkbnr/pppp1ppp/8/4p3/8/4P3/PPPP1PPP/RNBQKBNR b KQkq - 0 2", "a6", "Nf6", [], [],
        ) == ("a6 was a mistake. Nf6 was better. In the opening, a slow pawn move wastes time "
              "— bring a piece out toward the middle instead.")


class TestATradeNeedsAWhy:
    say = staticmethod(TestACardThatOnlyNamesTheBetterMove.say)

    def test_ahead_in_material(self):
        assert self.say(
            "Nd2 was a small mistake. Qd2 was better.",
            "rnb2rk1/pp1p1ppp/8/q1PpP3/3P4/5N2/PPQ2PPP/R3KB1R w KQ - 2 14", "Nd2", "Qd2",
            ["Nc6"], ["b6"],
        ) == ("Nd2 was a small mistake. Qd2 was better — it offers to trade queens. You are "
              "ahead, so trading helps you.")

    def test_otherwise_it_is_no_reason(self):
        assert self.say(
            "Nc4 was a mistake. Qd6 was better.",
            "r2q1rk1/ppp2ppp/8/8/2n5/8/PPP2PPP/R2Q1RK1 w - - 0 14", "h3", "Qd6",
            ["Qxd6"], ["Qxd6"]) is None


class TestBothMovesTakeTheSameMan:
    say = staticmethod(TestACardThatOnlyNamesTheBetterMove.say)

    def test_it_says_which_piece_takes(self):
        assert self.say(
            "fxe6 was a mistake. Nxe6 was better — it captures the knight that was attacking "
            "your pawn on c7. Removing the attacker beats reactively adding a defender.",
            "r2qkbnr/ppp2ppp/3pN3/4p3/2BnP3/8/PPP2PPP/RNBQK2R b KQkq - 0 6", "fxe6", "Nxe6",
            ["c3", "Nc6", "Bxe6", "Qh4"], ["Bxe6", "fxe6", "Qh5+", "g6"],
        ) == ("fxe6 was a mistake. Nxe6 was better — take with your knight, not your pawn.")

    def test_a_piece_both_moves_take_was_not_missed(self):
        assert self.say(
            "You missed a free piece: with bxc6, their knight on c6 has nothing guarding it, "
            "and your pawn takes it. Before you move, check which pieces have nothing "
            "guarding them.",
            "2kr3r/pppbqp2/2Nbp1pp/1N1p3n/P2P4/2PBP1B1/1P3PPP/R2QK2R b KQ - 0 12", "Bxc6",
            "bxc6", ["Bxd6", "cxd6", "Nxa7+", "Kc7"], ["Qb3", "cxb5", "Bxd6", "cxd6"],
        ) == "You played Bxc6; bxc6 was stronger — take with your pawn, not your bishop."

    def test_two_pawns_are_told_apart(self):
        assert "take with your f-pawn, not your d-pawn" in self.say(
            "dxe5 lets Bc4+ come in with check. fxe5 was better — it takes the knight on e5. "
            "Before every move, look for a free piece to take — being a piece up makes "
            "everything easier.",
            "2bq1rk1/1pp1n1pp/1p1p1p2/rN2N3/P3P3/8/1P1Q1PPP/R3KB1R b KQ - 0 14", "dxe5",
            "fxe5", ["Bc4+", "Kh8", "b4", "Ra8"], ["b4", "Ra8", "Rc1", "Nc6"])


def test_a_piece_won_straight_back_is_no_sacrifice():
    assert TestACardThatOnlyNamesTheBetterMove.say(
        "Qh5 was a mistake. Bxh7+ was better — it sacrifices your bishop to break open the "
        "pawn shield in front of their king. The attack that follows is worth more than the "
        "pawn you lose.",
        "r4rk1/1p1nqppp/p2p4/2pb4/8/2PBP3/PP1N1PPP/R2Q1RK1 w - - 2 15", "Qh5", "Bxh7+",
        ["f5", "Qh3", "Be6", "Qg3"], ["Kxh7", "Qh5+", "Kg8", "Qxd5"],
    ) == ("Qh5 was a mistake. Bxh7+ was better — after Kxh7, Qh5+ gives check and then Qxd5 "
          "takes the bishop on d5. You come out a pawn ahead.")


class TestALongSavedLine:
    """Live games keep a dozen moves of each line; a card reads the first four."""

    @pytest.mark.parametrize("fen,played,best,theirs,ours", [
        ("1r1q1r2/4b1pk/2n4p/p1ppp3/Pp4P1/1P1P1N1P/2P1QP2/1KBR3R b - - 1 21", "Bd6", "Qe8",
         "g5 g6 gxh6 Qf6 Ng5+ Kh8 Be3 Nd4 Bxd4 Qxg5 Bb2 Qh5",
         "Rhg1 Qf7 Rg3 Rbe8 g5 g6 gxh6 Nd4 Nxd4 exd4 Qg4 Bd6"),
        ("r1r3k1/2qb1p2/p2p1npB/4p3/2P1P2N/3P2N1/5PPP/2Q2RK1 b - - 0 25", "Bb5", "a5",
         "Ngf5 Nh7 cxb5 gxf5 Qd1 Kh8 Nxf5 Rg8 bxa6 Rxa6 Qh5 d5",
         "Ngf5 Qd8 Qg5 Bxf5 exf5 Nh7 Qg4 g5 f4 exf4 Nf3 Qf6"),
    ])
    def test_says_what_the_first_four_moves_say(self, fen, played, best, theirs, ours):
        theirs, ours = theirs.split(), ours.split()

        def said(n):
            return cr.reword(f"You played {played}; {best} was stronger.", fen_before=fen,
                             played_san=played, best_san=best,
                             pv_after_played=theirs[:n], pv_after_best=ours[:n])

        assert said(12) == said(4)
        assert (cr.real_reason(fen, played, best, theirs, ours)
                == cr.real_reason(fen, played, best, theirs[:4], ours[:4]))


class TestAlreadyWonOrLost:
    """Coordinator, 2026-12-10: say it only when it is clear both ways."""

    BARE = "Qb3 was a mistake. c5 was better."

    def test_still_winning(self):
        assert cr.already_decided(self.BARE, 700, 600) == (
            self.BARE + " You were still winning after both moves, so this changed little.")

    def test_losing(self):
        assert cr.already_decided(self.BARE, -600, -800) == (
            self.BARE + " You were losing after both moves, so this changed little.")

    @pytest.mark.parametrize("better,played", [
        (700, 300), (300, 250), (-300, -700), (1200, 500), (None, 600), (600, -600)])
    def test_not_when_it_is_not_clear(self, better, played):
        assert cr.already_decided(self.BARE, better, played) is None

    def test_a_card_with_a_reason_keeps_it(self):
        assert cr.already_decided(self.BARE[:-1] + " \u2014 it wins the queen.", 700, 600) is None

    def test_an_empty_card_names_the_better_move(self):
        assert cr.already_decided("", 700, 600, played_san="gxh4", best_san="d3") == (
            "You played gxh4; d3 was stronger. You were still winning after both moves, "
            "so this changed little.")


class TestTheGameWasAlreadyDecided:
    """Coordinator, 2026-12-10: a card that gives a reason still says so."""

    MATED = ("Kg3 allows a forced mate: their queen comes to g2 with check, and mate cannot be "
             "stopped. Ke3 was better. Look at every check first: one of them can end the game.")

    def test_already_being_mated(self):
        assert cr.it_was_already_decided(self.MATED, -9870, -9990) == self.MATED.replace(
            "Ke3 was better.",
            "Ke3 was better. You were already being mated, so this changed little.")

    def test_already_losing(self):
        assert "Ke3 was better. You were already losing here. Look" in (
            cr.it_was_already_decided(self.MATED, -900, -9990))

    def test_still_winning(self):
        assert cr.it_was_already_decided(
            "You missed a free piece: with Rxg3, your rook takes it. Before every move, look.",
            869, 722) == ("You missed a free piece: with Rxg3, your rook takes it. "
                          "You were still winning. Before every move, look.")

    @pytest.mark.parametrize("better,played", [
        (-300, -9990), (700, 200), (None, None), (9900, -900)])
    def test_not_when_it_is_not_clear(self, better, played):
        assert cr.it_was_already_decided(self.MATED, better, played) is None

    @pytest.mark.parametrize("said", [
        "You were still winning.", "You had this won.", "It doesn't change much.",
        "You were losing after both moves, so this changed little."])
    def test_once_is_enough(self, said):
        assert cr.it_was_already_decided("c5 was better. " + said, 900, 700) is None

    def test_a_sentence_about_the_better_move_stays_with_it(self):
        assert cr.it_was_already_decided("f5+ was better. It wins the queen.", 900, 700) == (
            "f5+ was better. It wins the queen. You were still winning.")

    def test_a_queen_that_cannot_be_taken_back(self):
        said, arrows = cr.a_stalemate_trap(
            fen_before="8/5r2/7k/1q4p1/6R1/8/Q4PP1/5RK1 w - - 0 41", played_san="Qxf7",
            best_san="Qe6+", pv_after_played=["Qxf1+", "Kh2"])
        assert said == ("Qxf7 lets Qxf1+ take your rook, and taking back is stalemate, so the "
                        "game would be a draw. Qe6+ was better.")
        assert [a["color"] for a in arrows] == ["red", "blue"]

    def test_a_plain_capture_is_no_stalemate_trap(self):
        assert cr.a_stalemate_trap(
            fen_before="7k/5r2/7p/1q4p1/6R1/8/Q4PP1/5RK1 w - - 0 41", played_san="Qxf7",
            best_san="Qe6", pv_after_played=["Qxf1+"]) is None


class TestAMateIsNeverABareCard:
    FEN = "6k1/pp4p1/2p5/4P3/PP2pP2/4P1Pp/3r4/2R2K2 w - - 1 38"

    def card(self, caption, better, played, **kw):
        said = cr.mate_on_the_card(caption, better, played, **{**dict(
            fen_before=self.FEN, played_san="Re1", best_san="Kg1", pv_after_played=["h2"]), **kw})
        return said and said[0]

    def test_a_mate_allowed(self):
        assert self.card("You played Re1; Kg1 was the stronger move here.", -84, -9950) == (
            "Re1 lets them force mate, and h2 starts it. Kg1 was better.")

    def test_a_mate_missed(self):
        assert self.card("Re1 was a mistake. Kg1 was better.", 9970, 600) == (
            "You missed a forced mate: Kg1 starts it. You were still winning.")

    def test_a_far_mate_in_a_won_game_is_not_a_lesson(self):
        assert self.card("Re1 was a mistake. Kg1 was better.", 9760, 808) is None

    def test_a_far_mate_that_cost_the_win(self):
        assert self.card("Re1 was a mistake. Kg1 was better.", 9900, -23) == (
            "You were winning. Kg1 starts a forced mate, and after Re1 the win is gone.")

    def test_a_card_that_says_mate_already(self):
        assert self.card("Re1 allows a forced mate.", -84, -9950) is None

    def test_mate_in_one(self):
        assert self.card("", 9990, 9880, fen_before="6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1",
                         played_san="Ra7", best_san="Ra8#") == (
            "You missed checkmate: Ra8# ends the game at once.")

    def test_a_black_move_whose_score_after_is_not_whites(self):
        """eval_after +10000 on a Black row can be Black's own mate: cp_loss 0 says so."""
        row = dict(eval_before=-9990, eval_after=10_000, cp_loss=0,
                   mate_info={"before": -1, "after": None})
        assert cr.what_each_move_leaves(row, "black") == (None, None)
        for row in (dict(row, mate_info=None), dict(row, cp_loss=40),
                    dict(row, cp_loss=40, mate_info=None),
                    dict(eval_before=-700, eval_after=10_000, cp_loss=0)):
            better, played = cr.what_each_move_leaves(row, "black")
            fen = "r2k4/8/8/8/8/8/8/3K4 b - - 0 1"
            said = cr.mate_on_the_card("You played Ra7; Ra2 was stronger.", better, played,
                                       fen_before=fen, played_san="Ra7", best_san="Ra2",
                                       pv_after_played=["Kc2"])
            assert said is None
            assert cr.already_decided("You played Ra7; Ra2 was stronger.", better, played) is None

    def test_whose_mate_comes_from_mate_info(self):
        row = dict(eval_before=140, eval_after=9990, cp_loss=9850,
                   mate_info={"before": None, "after": 1})
        assert cr.what_each_move_leaves(row, "black") == (-140, -9990)
        assert cr.what_each_move_leaves(dict(row, eval_after=-9990), "black") == (-140, -9990)

    def test_a_score_that_cp_loss_does_not_back(self):
        row = dict(eval_before=700, eval_after=600, cp_loss=400)
        assert cr.what_each_move_leaves(row, "white") == (None, None)
        assert cr.what_each_move_leaves(dict(row, cp_loss=100), "white") == (700, 600)


class TestReasonsForTheLiveCoach:
    """Positions from real coach games where the better move came with no reason."""

    def why(self, fen, played, best, line_played, line_best=()):
        said = cr.real_reason(fen, played, best, line_played, line_best)
        return said and (said.get("played") or said.get("better"))

    def test_trade_first_then_the_same_move_is_check(self):
        assert self.why("3n1rk1/6q1/pn2p3/8/2RP1P1p/b1PB4/P5QP/5RK1 w - - 2 30", "Rc7", "Qxg7+",
                        ["Qxg2+"], ["Qxg7+", "Kxg7", "Rc7+", "Rf7"]) == (
            "it trades queens first, and then Rc7+ comes with check")

    def test_the_same_trade_is_no_reason(self):
        # Both moves let the queens come off, and no check follows here.
        assert self.why("3n1rk1/6q1/pn2p3/8/2RP1P1p/b1PB4/P5QP/5RK1 w - - 2 30", "Rc7", "Qxg7+",
                        ["Qxg2+"], ["Qxg7+", "Kxg7", "Kh1"]) is None

    def test_an_attacker_they_simply_take(self):
        assert self.why("8/5p1k/p5p1/5r1p/1P5P/2p3P1/3r1PK1/5R2 w - - 0 47", "Kg1", "g4",
                        ["c2", "f4", "Rd1", "Kf2"], ["g4", "hxg4", "Kg3", "c2"]) is None

    def test_a_pinned_piece_cannot_run(self):
        assert self.why("3k4/3b4/4p1p1/p1P3p1/1P6/8/P4PPP/3R2K1 w - - 0 38", "bxa5", "c6",
                        ["Kc7", "f3", "Bc6", "Rd6"], ["c6", "g4", "cxd7", "g3"]) == (
            "it attacks the bishop on d7, which can't move because it is pinned to their king")

    def test_a_check_that_costs_castling(self):
        assert self.why("r1b1k1nr/1pp2pp1/p1n2q2/4pN1p/1b1pP3/N2P4/PPPB1PPP/RQ2KB1R w KQkq - 2 11",
                        "Be2", "Bxb4", ["Bxd2+", "Kxd2", "g6", "g4"], ["Bxb4"]) == (
            "Bxd2+ makes your king move, so you can't castle any more.")

    def test_take_it_before_it_moves(self):
        assert self.why("r1bq1rk1/p2n2pp/2p5/1pb5/5n1P/P4P2/6K1/RNBQ1B1R w - - 0 18", "Kg3", "Bxf4",
                        ["Nh5+", "Kg2", "Qc7", "Qe1"], ["Bxf4", "Rxf4", "Bd3", "Kh8"]) == (
            "it takes the knight on f4 before it can play Nh5+")

    @pytest.mark.parametrize("fen,played,best,line", [
        ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "f3", "e4", ["e5"]),
        ("rnbqkbnr/pp1p1ppp/2p5/4p3/4P3/5P2/PPPP2PP/RNBQKBNR w KQkq - 0 3", "h3", "d4", ["Bc5"])])
    def test_a_pawn_in_the_middle(self, fen, played, best, line):
        assert self.why(fen, played, best, line) == (
            "it puts a pawn in the middle and lets your bishop out")

    def test_another_middle_pawn_gets_no_such_reason(self):
        assert self.why("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "c3", "e4",
                        ["e5"]) is None

    def test_bring_a_piece_out(self):
        fen = "r1bq1rk1/p2n2pp/2p2n2/1pb5/7P/5P2/P3N1K1/RNBQ1B1R w - - 0 16"
        assert self.why(fen, "a3", "Nbc3", ["Qe8", "Nbc3", "Ne5", "Nf4"]) == (
            "it brings out your knight")
        # Their reply takes something: there is a sharper story than that.
        assert self.why(fen, "Nd4", "Nbc3", ["Bxd4"]) != "it brings out your knight"


class TestWhatACheckDoes:
    """"lets Qe6+ come in with check" was never a reason (2026-12-10)."""

    def say(self, fen, played, best, line, line_best=(), rest=None):
        text = f"{played} lets {line[0]} come in with check. {best} was better."
        said = cr.reword(text, fen_before=fen, played_san=played, best_san=best,
                         pv_after_played=line, pv_after_best=list(line_best))
        return said["caption"] if said else text

    def test_two_checks_and_the_second_wins_the_rook(self):
        assert self.say("4r3/ppp1n2p/1b1p1Q1k/8/3P3N/2P5/PP4PP/6K1 b - - 0 24", "Ng6", "Kh5",
                        ["Nf5+", "Kh5", "Ng7+", "Kh6"]).startswith(
            "Ng6 loses to Nf5+. After Kh5, Ng7 attacks your king and your rook on e8 at once.")

    def test_the_rook_for_a_knight(self):
        assert "After Rxf3, Rxf3 takes your rook on f3. That is your rook for their knight." in (
            self.say("5r1k/1p2N2p/p3p1p1/4R3/3q3n/6R1/PP3P2/4Q1K1 w - - 0 34", "Rxe6", "Re4",
                     ["Nf3+", "Rxf3", "Rxf3", "Qe5+"]))

    def test_the_check_can_be_taken_after_the_better_move(self):
        assert self.say("4rr2/ppp3pp/1bnp2k1/3Q4/3P4/2P2N2/PP4PP/5RK1 b - - 7 20", "Ne7", "a6",
                        ["Qe6+", "Rf6", "Qe4+", "Rf5"]) == (
            "Ne7 lets Qe6+ come in with check, and you can't take it. a6 was better \u2014 then "
            "Qe6+ is no good, because your rook takes it.")

    def test_a_piece_with_nowhere_to_go(self):
        assert "f4 attacks your bishop on e5, and it has nowhere safe to go." in self.say(
            "r2q3r/p1k4p/2p2p2/2NpbQ2/2p5/2P5/PP3PPP/R3R1K1 b - - 2 20", "Qd6", "Qc8",
            ["Ne6+", "Kb7", "f4", "Rae8"])

    def test_the_rooks_come_off(self):
        assert "Kd3 lets Rd1+ force a trade of rooks." in self.say(
            "8/8/6p1/5pk1/3R3p/2K5/8/5r2 w - - 0 57", "Kd3", "Rd7",
            ["Rd1+", "Ke3", "Rxd4", "Kxd4"])

    def test_it_runs_away_with_check(self):
        assert self.say("8/4N3/3p2k1/p3p1p1/2P1P1Pr/1r1P2K1/5P2/3R4 b - - 1 47", "Kf6", "Kf7",
                        ["Nd5+", "Ke6", "Ra1", "Rh7"]).startswith(
            "Kf6 attacks the knight on e7, but it gets away with check: Nd5+.")

    def test_round_in_a_circle(self):
        assert self.say("7r/p1p2k2/1p1b4/3P4/6p1/2N2p2/P1PB1P2/4R1K1 w - - 2 36", "Ne4", "Re4",
                        ["Bh2+", "Kf1", "Bf4", "Kg1", "Bh2+", "Kf1", "Bf4", "Kg1"]).startswith(
            "After Ne4, they can repeat Bh2+ and Bf4 again and again, so the game is only a draw.")

    def test_a_check_that_comes_either_way_is_dropped(self):
        assert self.say("rnbk3r/ppp2pbp/6p1/4P3/2P1P1n1/2N2N2/PP4PP/R1B1KB1R b KQ - 2 9", "Nxe5",
                        "Be6", ["Bg5+", "Ke8", "Nd5", "Nxf3+"]) == (
            "You played Nxe5; Be6 was stronger.")

    def test_both_moves_offer_the_same_trade(self):
        assert self.say("2r1kb1r/pp1bq1pp/4p3/3pQ3/8/5N2/PB3PPP/3R1RK1 b - - 2 16", "Qd6", "Qf6",
                        ["Qh5+", "Kd8", "Ng5", "Be8"], ["Qe2", "Qf5", "Rc1", "Rxc1"]) == (
            "You played Qd6; Qf6 was stronger.")

    def test_counting_the_middle_is_no_reason(self):
        said = cr.reword("Nxe5 was a mistake. Be6 was better. Opponent attacks the center 6 times; "
                         "you attack it 1 time.", pv_after_played=[], pv_after_best=[],
                         fen_before="rnbk3r/ppp2pbp/6p1/4P3/2P1P1n1/2N2N2/PP4PP/R1B1KB1R b KQ - 2 9",
                         played_san="Nxe5", best_san="Be6")
        assert "center" not in said["caption"]


class TestAWeakWhyIsSaidAgain:
    """What the better move does, when the card only had a filler for it."""

    def say(self, text, fen, played, best, line=(), line_best=()):
        said = cr.reword(text, fen_before=fen, played_san=played, best_san=best,
                         pv_after_played=list(line), pv_after_best=list(line_best))
        return said["caption"] if said else text

    CHECK = " was better \u2014 it gives check, forcing your opponent to respond."

    def test_a_check_that_takes(self):
        assert self.say("d7 was a mistake. Rxf4+" + self.CHECK,
                        "8/1p6/p2P2p1/2P2k1p/1P2Rb2/P7/6K1/7R w - - 1 37", "d7", "Rxf4+",
                        ["Bc7"], ["Ke6", "Re1+"]).endswith("it takes the bishop on f4 with check.")

    def test_a_check_and_then_a_pawn(self):
        assert self.say("Kxg8 was a mistake. Rh3+" + self.CHECK,
                        "6N1/5k2/3p4/p5p1/2P1PpPr/1r1P1K2/8/3R4 b - - 1 50", "Kxg8", "Rh3+",
                        ["e5"], ["Kg2", "Rhxd3", "Rxd3", "Rxd3"]).endswith(
            "it gives check, and then Rhxd3 wins the pawn on d3.")

    def test_a_check_that_pushes_a_passed_pawn(self):
        assert self.say("Kg6 was a mistake. d3+" + self.CHECK,
                        "8/2p2p1k/5p1p/1RPr4/3p4/8/1P2KPP1/8 b - - 1 32", "Kg6", "d3+",
                        ["Kd3"], ["Kd2", "c6"]).endswith("it pushes your passed pawn with check.")

    def test_out_of_danger_either_way_is_no_difference(self):
        assert self.say("Rh4 was a mistake. Rgg8 was better \u2014 it moves your rook out of danger.",
                        "r6k/7n/p2p1p1B/4p2N/2P1P1r1/3P3P/5PP1/5RK1 b - - 0 36", "Rh4", "Rgg8",
                        ["Bg7+"], ["Ra1"]) == "Rh4 was a mistake. Rgg8 was better."

    def test_out_of_danger_and_the_other_move_left_it_there(self):
        text = "Rg8 was a mistake. Qb4 was better \u2014 it moves your queen out of danger."
        assert self.say(text, "2r2b1r/ppkb1Npp/3qp3/3p3Q/8/8/PB3PPP/3R1RK1 b - - 8 19", "Rg8",
                        "Qb4", ["Be5"], ["Be5+"]) == text

    def test_a_line_opened_for_a_losing_check_is_no_reason(self):
        assert self.say("Bd6 was a mistake. Qc6 was better \u2014 it opens the line, and your rook "
                        "can then play Re1+ to chase the king on g1.",
                        "2r1rbk1/5p1p/pp2qnp1/2p5/2Pp1B2/3P1RNP/PP4P1/R1Q3K1 b - - 0 22", "Bd6",
                        "Qc6", ["Bxd6"], ["Qf1"]) == "Bd6 was a mistake. Qc6 was better."

    def test_a_line_opened_to_take_a_rook(self):
        assert self.say("a3 was a mistake. Ng4 was better \u2014 it opens the line, and your rook can "
                        "then play Rxe8+ to chase the king on g8.",
                        "2r1r1k1/1pq2pp1/3b1n1p/p2pNQ2/3P4/5N1P/PP2RPP1/4R1K1 w - - 2 21", "a3",
                        "Ng4", ["Bxe5"], ["Rxe2"]).endswith(
            "it opens the line, so your rook can take the rook on e8.")

    def test_once_is_enough(self):
        assert self.say("Qd5+ was a small mistake. f5+ was better \u2014 it gives check and wins the "
                        "queen on g4, because the check has to be answered first. It wins the queen.",
                        "6k1/8/8/8/8/8/8/6K1 w - - 0 1", "Qd5+", "f5+").count("wins the queen") == 1


class TestAMoveLateAndAPawnThatRuns:
    def test_the_bishop_gets_there_a_move_late(self):
        said = cr.real_reason("rnbqk2r/pp2bp2/2p2p1p/3p4/3P4/2N2N2/PPP1QPPP/2KR1B1R b kq - 1 9",
                              "Bf5", "Be6", ["Nh4", "Be6", "f4", "Qd6"], ["Nh4", "Nd7", "Qf3"])
        assert said["played"] == "After Nh4, your bishop goes to e6 anyway, so you lost a move."

    def test_the_rook_stood_in_front_of_its_own_pawn(self):
        said = cr.real_reason("6k1/5p1p/2N5/1p1p1p2/3R4/p5KP/2P2PP1/r7 b - - 0 34", "a2", "Rb1",
                              ["Nb4", "Rc1", "Kh2", "Kg7"], ["Rxd5", "a2", "Rd8+", "Kg7"])
        assert said["better"] == "it gets your rook out of the way, so your pawn on a3 can run"


class TestAwayWithCheck:
    FEN = "1r3rk1/p1pnqpp1/b1N1p2p/3pP3/2p5/1PN1P3/P1PQ1PPP/2KR3R b - - 3 16"

    def test_the_queen_leaves_with_check_and_saves_the_rook(self):
        said = cr.reword("Qg5 was a big mistake. Qa3+ was better. After Qg5, the exchange on b8 "
                         "costs you a rook for a knight. You attack a2 as often as they defend it. "
                         "One more attacker wins it.", fen_before=self.FEN, played_san="Qg5",
                         best_san="Qa3+", pv_after_played=["f4", "Qh4", "g3", "Qh5"],
                         pv_after_best=["Kb1", "Rb6", "Nd4", "c5"])
        assert said["caption"] == (
            "Qg5 was a big mistake. Qa3+ was better \u2014 it moves your queen away with check, so "
            "you have time to save the rook on b8. After Qg5, the exchange on b8 costs you a rook "
            "for a knight.")

    def test_no_second_piece_to_save(self):
        assert cr._gets_away_with_check(
            chess.Board(self.FEN.replace("1r3rk1", "5rk1")), chess.Move.from_uci("e7g5"),
            chess.Move.from_uci("e7a3"), ["Kb1", "Kh8"]) is None


class TestABlackPlayersOwnMate:
    """`eval_after` is +10000 for any delivered mate; a Black one is not a loss."""

    def build(self, pgn, **row):
        from services.game_decryption_v5_service import generate_game_decryption_v5
        row = dict(dict(is_opponent_move=False, is_critical=False, cp_loss=0,
                        pv_after_best=[], pv_after_played=[]), **row)
        kept = dict(row)
        cards = asyncio.run(generate_game_decryption_v5(
            pgn, "black", [row], "u1", _NoRows(), game_id="g1",
            opponent_move_evaluations=[], persist_learning_side_effects=False,
            allow_llm_polish=False))
        assert row == kept              # the stored record is never edited
        return next(c for c in cards if c["is_user_move"] and c["move_san"] == row["move"])

    KEEPS = '[SetUp "1"]\n[FEN "6k1/8/8/8/8/1r6/r7/6K1 b - - 0 1"]\n\n1... Rc3 2. Kf1 *'

    def test_the_engine_writes_a_delivered_mate_as_whites(self):
        from stockfish_service import _mate_cp
        assert _mate_cp(0) == 10_000

    def test_checkmate(self):
        card = self.build("1. f3 e5 2. g4 Qh4# 0-1", move_number=2, move="Qh4#",
                          fen_before="rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2",
                          best_move="Qh4#", eval_before=-9990, eval_after=10_000,
                          mate_info={"before": -1, "after": 0})
        assert (card["severity"], card["severity_practical"], card["cp_loss"]) == ("good", "good", 0)
        assert card["mover_state_after"] == "winning"

    @pytest.mark.parametrize("before,info", [
        (-9990, {"before": -1, "after": -2}), (-900, {"before": None, "after": -2}), (-900, None)])
    def test_a_mate_still_to_come(self, before, info):
        card = self.build(self.KEEPS, move_number=1, move="Rc3", best_move="Rb1#",
                          fen_before="6k1/8/8/8/8/1r6/r7/6K1 b - - 0 1",
                          eval_before=before, eval_after=9980, mate_info=info)
        assert card["severity"] == "good" and not card["is_mistake"]

    def test_a_move_that_really_walks_into_mate_is_still_a_blunder(self):
        card = self.build(self.KEEPS, move_number=1, move="Rc3", best_move="Rb1",
                          fen_before="6k1/8/8/8/8/1r6/r7/6K1 b - - 0 1",
                          eval_before=-900, eval_after=9980, mate_info={"before": None, "after": 2})
        assert card["severity"] == "blunder"

    SCHOLAR = "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"

    def test_a_white_opponents_mate_among_a_black_players_rows(self):
        """Some stored games keep the opponent's rows in move_evaluations too."""
        from services.mate_state import with_whites_eval_after
        row = dict(fen_before=self.SCHOLAR, move="Qxf7#", eval_before=9990, eval_after=10_000,
                   cp_loss=0, mate_info={"before": 1, "after": 0}, is_opponent_move=True)
        assert with_whites_eval_after(row, "black") is row
        assert with_whites_eval_after(dict(row, eval_before=-50, mate_info=None), "black")[
            "eval_after"] == 10_000

    def test_the_game_they_lost_is_not_shown_as_won(self):
        from services.game_decryption_v5_service import generate_game_decryption_v5
        mating = dict(move_number=4, fen_before=self.SCHOLAR, move="Qxf7#", best_move="Qxf7#",
                      eval_before=9990, eval_after=10_000, cp_loss=0, is_opponent_move=True,
                      mate_info={"before": 1, "after": 0}, pv_after_best=[], pv_after_played=[])
        mine = dict(move_number=3, move="Nf6", best_move="g6", cp_loss=0, is_opponent_move=False,
                    fen_before="r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 3 3",
                    eval_before=20, eval_after=9990, mate_info={"before": None, "after": 1},
                    pv_after_best=[], pv_after_played=["Qxf7#"])
        cards = asyncio.run(generate_game_decryption_v5(
            "1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# 1-0", "black", [mine, mating], "u1",
            _NoRows(), game_id="g1", opponent_move_evaluations=[],
            persist_learning_side_effects=False, allow_llm_polish=False))
        theirs = next(c for c in cards if c["move_san"] == "Qxf7#")
        assert not theirs["is_user_move"] and theirs["eval_after"] != -10_000
        assert next(c for c in cards if c["move_san"] == "Nf6")["severity"] == "blunder"

    def test_a_black_opponents_mate_among_a_white_players_rows(self):
        from services.mate_state import with_whites_eval_after
        row = dict(move="Qh4#", eval_before=-9990, eval_after=10_000, cp_loss=0,
                   mate_info={"before": -1, "after": 0},
                   fen_before="rnbqkbnr/pppp1ppp/8/4p3/6P1/5P2/PPPPP2P/RNBQKBNR b KQkq - 0 2")
        assert with_whites_eval_after(row, "white")["eval_after"] == -10_000
        assert row["eval_after"] == 10_000

    def test_a_white_player_is_left_alone(self):
        from services.mate_state import with_whites_eval_after
        row = dict(eval_before=200, eval_after=-9980, cp_loss=0, mate_info=None)
        assert with_whites_eval_after(row, "white") is row
        ordinary = dict(eval_before=200, eval_after=350, cp_loss=150)
        assert with_whites_eval_after(ordinary, "black") is ordinary


class TestFourMoreReasons:
    """Release 42's bare cards: each rule on its real card, and the same board where it is not so."""
    QUEEN = "r3r1k1/pb2npbp/3p2p1/q1pPp3/2P5/1P3NP1/P4PBP/R1BQR1K1 b - - 0 16"
    KNIGHT = "2k2r2/pp1b1Nbp/2p1pn2/3p4/3P3P/2NBP3/PPP2P2/2K4R w - - 1 19"
    BACK_RANK = "4r1k1/5ppp/q3pn2/1R2Q3/2PP4/1R3N1P/5PPK/3r4 b - - 10 33"
    GUARD = "r1r3k1/2qb1p2/p2p1npB/4p3/2P1P2N/3P2N1/5PPP/2Q2RK1 b - - 0 25"
    ROOKS = "6k1/2q2rp1/p1n1p2p/1pPpP3/3P2Pn/P3B2P/3QB3/5RK1 b - - 3 27"
    KING = "3r4/1p4kp/2p1b1p1/p1P1p3/4P1P1/P1PB3P/2K5/5R2 b - - 0 26"

    @staticmethod
    def said(caption, fen, played, best, p, b):
        out = cr.reword(caption, fen_before=fen, played_san=played, best_san=best,
                        pv_after_played=p, pv_after_best=b)
        return out["caption"] if out else caption

    def test_the_queen_they_attack_had_to_move_anyway(self):
        assert self.said("e4 was a mistake. Qd8 was better.", self.QUEEN, "e4", "Qd8",
                         ["Bd2", "Qb6"], ["Rb1", "a5"]) == (
            "e4 was a mistake. Now Bd2 attacks your queen, so you lose a move saving it. "
            "Qd8 was better — it steps away first.")

    def test_the_piece_they_attack_where_it_went(self):
        assert self.said("Ng5 was a mistake. Ne5 was better.", self.KNIGHT, "Ng5", "Ne5",
                         ["h6", "Nf3"], ["Nh5", "f4"]) == (
            "Ng5 was a mistake. h6 attacks your knight there, so you lose a move saving it. "
            "Ne5 was better.")

    def test_no_move_is_lost_when_the_better_move_loses_it_too(self):
        before = chess.Board(self.KNIGHT)
        played, best = before.parse_san("Ng5"), before.parse_san("Ne5")
        assert cr._loses_a_move(before, played, best, ["h6", "Nf3"], ["Nh5", "f4"])
        assert cr._loses_a_move(before, played, best, ["h6", "Nf3"], ["Bd6", "f4"])
        # The queen stays on the same line: Bd2 attacks it there too.
        queen = chess.Board(self.QUEEN)
        assert cr._loses_a_move(queen, queen.parse_san("e4"), queen.parse_san("Qb4"),
                                ["Bd2", "Qb6"], ["Rb1", "a5"]) is None

    def test_taking_it_is_checkmate(self):
        assert self.said("Qa1 was a mistake. h6 was better.", self.BACK_RANK, "Qa1", "h6",
                         ["Rb8", "h6"], ["c5", "Rf1"]) == (
            "Qa1 was a mistake. Now Rb8 comes in, and if you take it, Qxb8+ leads to checkmate. "
            "h6 was better.")

    def test_taking_it_is_checkmate_because_the_guard_left(self):
        assert self.said("You played Bb5; a5 was the stronger move here.", self.GUARD, "Bb5", "a5",
                         ["Ngf5", "Nh7"], ["Ngf5", "Qd8"]) == (
            "You played Bb5. Your bishop was guarding f5. Now Ngf5 comes in, and if you take it, "
            "Qg5+ leads to checkmate. a5 was better.")

    def test_a_better_move_that_is_mated_the_same_way_is_no_reason(self):
        before = chess.Board(self.BACK_RANK)
        assert cr._taking_it_is_mate(before, before.parse_san("Qa1"), before.parse_san("Qa2"),
                                     ["Rb8", "h6"]) is None

    def test_trades_and_then_checks(self):
        assert self.said("Qe7 was a bad mistake. Rxf1+ was better.", self.ROOKS, "Qe7", "Rxf1+",
                         ["Rxf7", "Qxf7"], ["Kxf1", "Qf7+"]) == (
            "Qe7 was a bad mistake. Rxf1+ was better \u2014 it trades rooks first, and after "
            "Kxf1 your queen comes to f7 with check.")
        before = chess.Board(self.ROOKS)
        best = before.parse_san("Rxf1+")
        assert cr._trades_then_checks(before, best, ["Kxf1", "Qe7"]) is None
        assert cr._trades_then_checks(before, best, ["Bxf1", "Qf7"]) is None

    def test_the_king_comes_up(self):
        assert self.said("You played a4; Kh6 was the stronger move here.", self.KING, "a4", "Kh6",
                         ["Be2", "g5"], ["Rf6", "Re8", "Rf3", "Kg5"]) == (
            "Kh6 was better — it brings your king up: from g5 it attacks the pawn on g4.")
        before = chess.Board(self.KING)
        played = before.parse_san("a4")
        assert cr._king_comes_up(before, played, before.parse_san("Kh6"),
                                 ["Rf6", "Re8", "Rf3", "Kg7"]) is None
        full = chess.Board("3qr3/1p3bkp/2p1b1p1/p1P1p3/4P1P1/P1PB3P/2K2N2/Q4R2 b - - 0 26")
        assert cr._king_comes_up(full, full.parse_san("a4"), full.parse_san("Kh6"),
                                 ["Rd1", "Re7", "Rf1", "Kg5"]) is None


class TestWhoStoppedDefending:
    """d5 was a pawn move, and the card said "you moved your queen away"."""
    GAME = "1. e4 e5 2. Nf3 c6 3. Nc3 Qa5 4. Be2 d5 5. Nxe5 d4 1-0"
    BEFORE = "rnb1kbnr/pp1p1ppp/2p5/q3p3/4P3/2N2N2/PPPPBPPP/R1BQK2R b KQkq - 4 4"

    def lead(self, fen, played, best):
        from services.caption_facts import extract_facts
        return extract_facts(
            fen_before=fen, played_san=played, best_move_san=best, eval_before_cp=0,
            eval_after_cp=150, cp_loss=150, pv_after_played=["Nxe5"], pv_after_best=[],
            move_history_san=[], full_move_number=4, mover_is_user=True,
            opp_cp_loss=0)["lost_defender_lead_clause"]

    def test_a_pawn_in_the_way_is_said_as_that(self):
        assert self.lead(self.BEFORE, "d5", "d6") == "it blocks your queen from defending e5"

    def test_the_card_it_was_seen_on(self):
        fen = "r1b1kbnr/p1pp1ppp/8/1pq1p3/1n2P3/1B1P1N2/PPP2PPP/RNBQ1RK1 b kq - 1 7"
        assert self.lead(fen, "d5", "Nc6") == "it blocks your queen from defending e5"

    def test_a_piece_that_really_left(self):
        assert self.lead(self.BEFORE, "Qb6", "d6") == (
            "you moved your queen away from defending e5")

    def test_castling_moves_the_rook_away(self):
        assert self.lead("4k3/q7/8/8/8/8/P7/R3K3 w Q - 0 1", "O-O-O", "a3") == (
            "you moved your rook away from defending a2")

    def test_the_card(self):
        from services.game_decryption_v5_service import generate_game_decryption_v5
        row = dict(move_number=4, move="d5", best_move="Bb4", cp_loss=150, is_opponent_move=False,
                   fen_before=self.BEFORE, eval_before=0, eval_after=150, mate_info=None,
                   evaluation="mistake", pv_after_best=["O-O", "Nf6"],
                   pv_after_played=["Nxe5", "d4"])
        cards = asyncio.run(generate_game_decryption_v5(
            self.GAME, "black", [row], "u1", _NoRows(), game_id="g1",
            opponent_move_evaluations=[], persist_learning_side_effects=False,
            allow_llm_polish=False))
        caption = next(c for c in cards if c["move_san"] == "d5")["caption"]
        assert caption.startswith("d5 was a mistake \u2014 it blocks your queen from defending e5.")
