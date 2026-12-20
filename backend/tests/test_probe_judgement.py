"""ChessGuru: "What will they play?" judges the move he really played.

Mohit, 20 Dec: "it should also see if the move i played on the board are better
moves ... if it's positive anyways or clear cut blunder and why??" Until then one
stored Lichess reply was right and every other legal move was wrong.

Everything here is read back off the board with python-chess, not trusted from
the builder that wrote the table.
"""
from __future__ import annotations

import os
import re
import sys

import chess
import pytest

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from routes import diagnostic as routes                                     # noqa: E402
from services.detector_probe import load_item_bank, public_item             # noqa: E402
from services.line_board import board_balance                               # noqa: E402
from services.probe_judgement import RIGHT, TIERS, findable, judge_reply, load_table  # noqa: E402
from services.probe_serving import MIN_FINDABLE                             # noqa: E402
from tests.test_probe_routes import _DB, _run, _user                        # noqa: E402

BANK = load_item_bank()
TABLE = load_table()
REAL = [i for i in BANK.values() if i.task == "opponent_reply" and not i.answer_is_none]
MATES = [i for i in BANK.values() if i.task == "opponent_reply" and i.answer_is_none]
EVERY = [(i, u, m) for i in REAL for u, m in TABLE[i.item_id]["moves"].items()]


@pytest.fixture()
def db():
    d = _DB()
    routes.set_db(d)
    yield d
    routes.set_db(None)


def _level(db, uid, rating):
    """What student_level reads: the coach file's rating."""
    from services import player_coach_file as pcf
    db[pcf.COLLECTION].rows.append({"user_id": uid, "rating": rating})


def _serve_all(uid):
    """Every item the day card's link serves him, in order."""
    got = []
    while True:
        out = _run(routes.next_probe_item(row_id="CG-15-06", user=_user(uid)))
        if out["item"] is None:
            return got
        got.append(BANK[out["item"]["item_id"]])
        _run(routes.answer_probe_item(routes.ProbeAnswerRequest(item_id=got[-1].item_id, unsure=True),
                                      user=_user(uid)))


def _answer(item_id, **kw):
    return _run(routes.answer_probe_item(routes.ProbeAnswerRequest(item_id=item_id, **kw), user=_user()))


def test_every_legal_move_in_every_item_has_a_result():
    assert len(REAL) == 80
    for i in REAL:
        row = TABLE[i.item_id]
        assert row["fen"] == i.fen
        assert set(row["moves"]) == {m.uci() for m in chess.Board(i.fen).legal_moves}, i.item_id
        assert all(m["judgement"] in TIERS for m in row["moves"].values())
        assert row["moves"][row["best"]]["judgement"] == "best"


def test_every_line_is_legal_and_starts_with_its_own_move():
    for i, uci, m in EVERY:
        b = chess.Board(i.fen)
        assert b.san(chess.Move.from_uci(uci)) == m["san"]
        line = m["pv"].split()
        assert line[0] == uci and 1 <= m["show"] <= len(line)
        for u in line:
            b.push_uci(u)              # raises on an illegal move


def test_the_text_has_no_numbers_no_computer_notation_and_no_verdict_on_the_whole_game():
    """The side answering is losing in all 40, so "that loses" says nothing."""
    for i, uci, m in EVERY:
        words = re.sub(r"\b(?:[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?|O-O(?:-O)?)[+#]?", "", m["why"])
        assert not re.search(r"\b(?:two|three|four|five|more than one)\b", words), (i.item_id, m["why"])
        assert not re.search(r"\d|%|centipawn|\bloses\b|\blosing\b", words), (i.item_id, m["why"])
        assert not re.search(r"\b[a-h][1-8][a-h][1-8]\b", m["why"]), (i.item_id, m["why"])


def test_a_named_capture_is_the_piece_on_that_square():
    names = {v: k for k, v in enumerate(chess.PIECE_NAMES) if v}
    n = 0
    for i, uci, m in EVERY:
        b = chess.Board(i.fen)
        student = not b.turn
        for piece, sq in re.findall(r"your (\w+) on ([a-h][1-8])", m["why"]):
            if piece not in names:
                continue
            n += 1
            at = b.piece_at(chess.parse_square(sq))
            assert at == chess.Piece(names[piece], student), (i.item_id, m["why"])
    assert n > 20


def test_a_checkmate_we_name_is_checkmate_on_the_board():
    n = 0
    for i, uci, m in EVERY:
        hit = re.search(r"lets you play (\S+), checkmate\.", m["why"])
        if not hit:
            continue
        n += 1
        b = chess.Board(i.fen)
        b.push_uci(uci)
        b.push_san(hit.group(1))
        assert b.is_checkmate(), (i.item_id, m["why"])
    assert n > 20


def test_a_mate_we_say_is_stopped_is_stopped():
    """"It stops Qxf7, which would be checkmate": it mates if they pass, and
    not after their move, whatever the student answers when it is a check."""
    def can_mate(b):
        return any(b.san(x).endswith("#") for x in b.legal_moves)
    n = 0
    for i, uci, m in EVERY:
        hit = re.search(r"stops (\S+), which would be checkmate", m["why"])
        if not hit:
            continue
        n += 1
        b = chess.Board(i.fen)
        b.push(chess.Move.null())
        b.push_san(hit.group(1))
        assert b.is_checkmate()
        b = chess.Board(i.fen)
        b.push_uci(uci)
        for reply in (list(b.legal_moves) if b.is_check() else [None]):
            c = b.copy()
            if reply:
                c.push(reply)
                if c.is_check():
                    continue
                c.push(chess.Move.null())
            assert not can_mate(c), (i.item_id, m["why"])
    assert n > 5


def test_the_reply_we_name_is_played_in_the_line_we_show():
    for i, uci, m in EVERY:
        hit = re.search(r"(?:lets you play|starting with|best answer is) ([^\s,]+?)[.,]", m["why"])
        if not hit:
            continue
        b, sans = chess.Board(i.fen), []
        for u in m["pv"].split()[:m["show"]]:
            mv = chess.Move.from_uci(u)
            sans.append(b.san(mv))
            b.push(mv)
        assert hit.group(1) in sans, (i.item_id, m["why"], sans)


def _balance_when_quiet(fen, pv, first=6, last=12):
    """(plies, balance), counted here from scratch: the first point from
    `first` plies on with no check and no capture or promotion in the next four."""
    b = chess.Board(fen)
    side, moves = b.turn, [chess.Move.from_uci(u) for u in pv.split()]
    for n, mv in enumerate(moves[:last], 1):
        b.push(mv)
        if (n < first and n < len(moves)) or b.is_check():
            continue
        look, loud = b.copy(), False
        for nxt in moves[n:n + 4]:
            loud |= look.is_capture(nxt) or nxt.promotion is not None
            look.push(nxt)
        if not loud:
            return n, board_balance(b, side)
    return None


def _pieces_worse(item, move):
    """How much more `move` gives up than the best reply, equally far on."""
    row = TABLE[item.item_id]
    mine = _balance_when_quiet(item.fen, move["pv"])
    best = mine and _balance_when_quiet(item.fen, row["moves"][row["best"]]["pv"], first=mine[0], last=99)
    return best[1] - mine[1] if best else None


def test_worse_off_by_is_the_size_the_boards_show():
    sizes = {"a pawn": {1}, "some pawns": {2}, "a piece": {3, 4}, "a rook": {5, 6, 7, 8}}
    n = 0
    for i, uci, m in EVERY:
        hit = re.search(r"They end up (.+) worse off than after", m["why"], re.I)
        if not hit:
            continue
        n += 1
        diff = _pieces_worse(i, m)
        assert diff in sizes.get(hit.group(1), range(9, 60)), (i.item_id, m["why"], diff)
    assert n > 20


def test_best_and_also_good_never_give_up_more_pieces_than_the_best_reply():
    """In a lost position the winning-chance scale is squashed, so the board
    is asked too."""
    for i, uci, m in EVERY:
        if m["judgement"] in RIGHT:
            assert (_pieces_worse(i, m) or 0) < 3, (i.item_id, m["san"])


def test_a_new_queen_is_made_and_stays():
    """00Cqg: exf8=R+ Rxf8 was once told as a new queen."""
    n = 0
    for i, uci, m in EVERY:
        if "make a new queen" not in m["why"]:
            continue
        n += 1
        b, moves = chess.Board(i.fen), [chess.Move.from_uci(u) for u in m["pv"].split()]
        student, stays = not b.turn, False
        for k, mv in enumerate(moves[:m["show"]]):
            stays |= (b.turn == student and mv.promotion == chess.QUEEN
                      and (k + 1 == len(moves) or moves[k + 1].to_square != mv.to_square))
            b.push(mv)
        assert stays, (i.item_id, m["why"])
    assert n > 5


def test_a_piece_they_lose_at_once_is_not_called_a_fork_or_a_trade_a_gain():
    worth = {"pawn": 1, "knight": 3, "bishop": 3, "rook": 5, "queen": 9, "king": 0}
    for i, uci, m in EVERY:
        line = [chess.Move.from_uci(u) for u in m["pv"].split()]
        b = chess.Board(i.fen)
        b.push(line[0])
        hit = re.search(r"lets you take their (\w+) on ([a-h][1-8])", m["why"])
        if hit:
            assert line[1].to_square == chess.parse_square(hit.group(2))
            assert chess.piece_name(b.piece_type_at(line[1].to_square)) == hit.group(1)
            if len(line) > 2 and line[2].to_square == line[1].to_square:
                assert worth[hit.group(1)] > worth[chess.piece_name(b.piece_type_at(line[1].from_square))]
    assert "a fork" not in TABLE["p1506-08uvO"]["moves"]["d1d3"]["why"]
    assert "a fork" not in TABLE["p1506-07JLL"]["moves"]["d3c4"]["why"]


def test_the_move_he_hit_has_a_fair_neighbour_now(db):
    """p1506-01Btz: Bb5+ is the best reply, and Kb1 sits close behind it."""
    best = _answer("p1506-01Btz", answer="Bb5+")
    assert (best["verdict"], best["judgement"], best["best_san"]) == ("correct", "best", "Bb5+")
    close = _answer("p1506-01Btz", answer="Kb1")
    assert close["judgement"] in ("also_good", "playable")
    assert (close["played_san"], close["played_uci"]) == ("Kb1", "c1b1")
    assert close["why_best"] and close["line_uci"][0] == "c1b1"


def test_a_fair_move_is_right_and_never_a_miss_in_the_coach_memory(db):
    item = next(i for i in REAL if not i.retired and len(i.accept) > 1)
    out = _answer(item.item_id, answer=item.accept[1])
    assert out["verdict"] == "correct" and out["judgement"] in RIGHT
    stored = db[routes.PROBE_ATTEMPTS].rows[-1]
    assert stored["verdict"] == "correct" and stored["judgement"] == out["judgement"]


def test_verdict_and_judgement_never_disagree():
    from services.detector_probe import ProbeAttempt, grade_attempt
    for i, uci, m in EVERY:
        for said in (uci, m["san"]):
            v = grade_attempt(i, ProbeAttempt(item_id=i.item_id, user_id="u", answer=said)).verdict
            assert (v == "correct") == (m["judgement"] in RIGHT), (i.item_id, said)
            assert judge_reply(i.item_id, i.fen, said)["judgement"] == m["judgement"]


def test_not_sure_still_gets_the_best_move_and_why(db):
    out = _answer("p1506-01Btz", unsure=True)
    assert out["verdict"] == "skipped" and out["judgement"] is None
    assert out["best_san"] == "Bb5+" and out["why_best"] and out["line_uci"][0] == out["best_uci"]


def test_saying_checkmate_when_it_is_not(db):
    out = _answer("p1506-01Btz", answered_none=True)
    assert out["verdict"] == "incorrect" and out["judgement"] is None
    assert out["why_played"] == "It is not checkmate. They still have a move."
    assert out["best_san"] == "Bb5+"


def test_a_real_checkmate_says_so(db):
    assert len(MATES) == 40
    for i in MATES:
        assert chess.Board(i.fen).is_checkmate()
    out = _answer(MATES[0].item_id, answered_none=True)
    assert out["verdict"] == "correct" and out["why_best"].startswith("It is checkmate.")


def test_retired_items_are_never_served_and_still_resolve(db):
    gone = {i.item_id for i in REAL if i.retired}
    assert gone == {"p1506-08mKy", "p1506-077DX", "p1506-07ZAn", "p1506-0039T", "p1506-06BMo", "p1506-02DwR",
                    "p1506-06lS0", "p1506-03TpT", "p1506-00IF1", "p1506-06dhQ",
                    "p1506-01ew5", "p1506-00G81", "p1506-03KJd"}
    served = set()
    while True:
        out = _run(routes.next_probe_item(row_id="CG-15-06", user=_user("all")))
        if out["item"] is None:
            break
        served.add(out["item"]["item_id"])
        _run(routes.answer_probe_item(
            routes.ProbeAnswerRequest(item_id=out["item"]["item_id"], skipped=True), user=_user("all")))
    assert served and not served & gone
    for iid in gone:                   # an old right answer stays right
        assert _answer(iid, answer=TABLE[iid]["stored"])["verdict"] == "correct", iid


def test_the_piece_named_is_no_bigger_than_what_they_end_up_short_of():
    """03Lsq ...g5: "lets you take their queen on h5. They end up a pawn worse
    off" read as a contradiction: most of the queen comes back."""
    worth = {"pawn": 1, "knight": 3, "bishop": 3, "rook": 5, "queen": 9}
    n = 0
    for i, uci, m in EVERY:
        hit = re.search(r"(?:take their|leaves your|traps their) (\w+)\b.*They end up", m["why"])
        if hit:
            n += 1
            assert _pieces_worse(i, m) >= worth[hit.group(1)], (i.item_id, m["why"])
    assert n > 20
    assert "queen" not in TABLE["p1506-03Lsq"]["moves"]["g6g5"]["why"]


def test_every_item_we_serve_explains_its_best_move():
    for i in REAL:
        if not i.retired:
            assert judge_reply(i.item_id, i.fen, None)["why_best"], i.item_id


@pytest.mark.parametrize("lesson", [[], ["p1506-01pet", "p1506-052ra", "p1506-08tsJ"]])
def test_any_five_in_a_row_hold_at_most_two_checkmates(db, lesson):
    """With the first lesson's real ones already answered it served MMM first."""
    u, got = _user("order"), []
    _level(db, "order", 1200)
    for iid in lesson:
        _run(routes.answer_probe_item(routes.ProbeAnswerRequest(
            item_id=iid, answer=BANK[iid].accept[0], context="first_lesson"), user=u))
    while True:
        out = _run(routes.next_probe_item(row_id="CG-15-06", user=u))
        if out["item"] is None:
            break
        got.append(BANK[out["item"]["item_id"]].answer_is_none)
        _run(routes.answer_probe_item(
            routes.ProbeAnswerRequest(item_id=out["item"]["item_id"], unsure=True), user=u))
    reach = {i.item_id for i in REAL if not i.retired and findable(i.item_id, i.fen, 1200) >= MIN_FINDABLE}
    assert got.count(False) == len(reach - set(lesson))      # every real one in reach is reached
    assert any(got[:5])                              # and a visit still has a checkmate in it
    assert max(sum(got[k:k + 5]) for k in range(len(got))) <= 2


@pytest.mark.parametrize("level", [600, 800, 1000, 1200, 1400, 1600, 2000])
def test_the_day_card_serves_what_players_at_his_level_can_find(db, level):
    """Served by item id, a 700 could be given anything (found 20 Dec)."""
    _level(db, "lv", level)
    got = _serve_all("lv")
    real = [i for i in got if not i.answer_is_none]
    shares = [findable(i.item_id, i.fen, level) for i in real]
    # Every one in his reach is served, the one most players find first.
    assert shares == sorted(shares, reverse=True) and shares[-1] >= MIN_FINDABLE
    assert len(real) == sum(1 for i in REAL if not i.retired and findable(i.item_id, i.fen, level) >= MIN_FINDABLE)
    assert len(got) >= 100                           # twenty visits of five, at every level
    mates = [i.answer_is_none for i in got]
    assert max(sum(mates[k:k + 5]) for k in range(len(mates))) <= 2


def test_under_900_everyone_gets_the_same_share():
    """Maia has one answer there; the table must not pretend otherwise."""
    for i in REAL:
        assert set(TABLE[i.item_id]["findable"]) == {"900", "1100", "1300", "1500"}
        assert findable(i.item_id, i.fen, 600) == findable(i.item_id, i.fen, 900)
        assert findable(i.item_id, i.fen, 2000) == findable(i.item_id, i.fen, 1500)
        assert 0 <= findable(i.item_id, i.fen, 900) <= 1


def test_a_bare_probe_is_not_held_to_his_level(db):
    """No row: his level must change nothing."""
    def first(uid):
        return _run(routes.next_probe_item(user=_user(uid)))
    _level(db, "low", 600)
    _level(db, "high", 2100)
    low, high = first("low"), first("high")
    assert low["item"]["item_id"] == high["item"]["item_id"] and low["remaining"] == high["remaining"]


def test_the_question_leaks_none_of_it():
    for i in REAL:
        sent = public_item(i)
        assert not {"judgement", "best_san", "best_uci", "why_best", "why_played", "line_uci",
                    "played_san", "played_uci", "retired", "accept", "findable"} & set(sent)


# --- the sixty positions for students below 900 (release 150) ---------------------------------

def _new():
    from scripts.build_probe_items import REPLY_IDS, REPLY_MATE_IDS
    return [BANK["p1506-" + i] for i in REPLY_IDS], [BANK["p1506c-" + i] for i in REPLY_MATE_IDS]


def test_the_new_positions_are_forty_and_twenty_and_have_one_right_reply():
    real, mates = _new()
    assert (len(real), len(mates)) == (40, 20)
    assert not {i.position_key() for i in real + mates} & {i.position_key() for i in REAL + MATES if i not in real + mates}
    for i in real:
        row = TABLE[i.item_id]
        assert [u for u, m in row["moves"].items() if m["judgement"] in RIGHT] == [row["best"]], i.item_id
        assert row["stored"] == row["best"], i.item_id
        assert findable(i.item_id, i.fen, 600) >= MIN_FINDABLE
        assert not i.retired


def test_what_a_winning_reply_takes_is_taken_in_the_line_we_show():
    """"Rxd8 trades rooks. After Rxd8, Bxe4 takes your bishop." """
    n = 0
    for i in _new()[0]:
        row = TABLE[i.item_id]
        m = row["moves"][row["best"]]
        hit = re.search(r"(?:After (\S+), |Later )(\S+) takes your (\w+)\.", m["why"])
        b, sans = chess.Board(i.fen), []
        for u in m["pv"].split()[:m["show"]]:
            mv = chess.Move.from_uci(u)
            san, at = b.san(mv), b.piece_type_at(mv.to_square)
            if hit and san == hit.group(2) and at and chess.piece_name(at) == hit.group(3) and b.turn == chess.Board(i.fen).turn:
                n += 1
                assert not hit.group(1) or sans[-1] == hit.group(1), (i.item_id, m["why"])
                break
            sans.append(san)
            b.push(mv)
        else:
            assert not hit, (i.item_id, m["why"])
    assert n > 15


def test_a_wrong_reply_that_misses_mate_says_the_mate():
    n = 0
    for i in _new()[0]:
        row = TABLE[i.item_id]
        for uci, m in row["moves"].items():
            hit = re.search(r"misses (\S+), which is checkmate\.", m["why"])
            if hit:
                n += 1
                b = chess.Board(i.fen)
                b.push_san(hit.group(1))
                assert b.is_checkmate() and uci != row["best"]
    assert n > 100


def test_a_trade_names_the_piece_won_and_not_the_one_taken_last():
    """Rxe8 Rxe8 Qxe8 Qxe8 Rxe8: the queens come off level, a rook is won."""
    from scripts.build_probe_judgements import won_piece
    b = chess.Board(BANK["p1506-0yrTP"].fen)
    line = [chess.Move.from_uci(u) for u in TABLE["p1506-0yrTP"]["moves"][TABLE["p1506-0yrTP"]["best"]]["pv"].split()]
    assert won_piece(b, line)[1:] == ("Qxe8", "rook")
