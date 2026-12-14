"""Progress 2: the coach's story of one student (services/progress_two.py).

Guards the four ways this page could lie: showing a board we cannot stand
behind, saying something no reader proved, drawing an empty story, and letting
an example read as the student's own games.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes.page_two import PAGE_TWO_SURFACES  # noqa: E402
from services import progress_two as p2  # noqa: E402

DAY = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)
GAME = {"game_id": "g1", "user_color": "white", "played_at_utc": DAY, "platform": "lichess"}
# After 1.e4 e5, White to play.
FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
ROW = {"game_id": "g1", "ply": 3, "move_number": 2, "color": "white", "fen_before": FEN,
       "move_uci": "g1f3", "missed_pattern": "piece_safety", "subtype": "simple_hang",
       "severity": "critical", "cp_loss": 300}
WORKING = {"status": "ready", "title": "Keeping your pieces safe",
           "what_to_do": "ask whether they can take it",
           "why": "In your last 20 games, you put a piece where it could be taken 9 times."}
CAUSE = {"losses": {"window": 40, "lost": 18,
                    "cause": {"topic": "piece_safety", "in_games": 11,
                              "what": "he left a piece where it could be taken.",
                              "detail": "In one of his games, his rook on g8 could be taken."}}}


# -- a board we can stand behind, or none ----------------------------------
def test_the_move_is_named_off_the_board_not_from_the_row():
    """`move_san` is in the row, and is not used: the SAN is read off the
    position, so a wrong one stored in 2026 cannot reach a student."""
    one = p2.moment({**ROW, "move_san": "Qh5??"}, None, GAME, "m1")
    assert one["played"]["san"] == "Nf3"
    assert one["fen"] == FEN


def test_a_move_the_board_refuses_is_not_shown():
    assert p2.moment({**ROW, "move_uci": "g1g8"}, None, GAME, "m1") is None
    assert p2.moment({**ROW, "move_uci": "zzzz"}, None, GAME, "m1") is None
    assert p2.moment({**ROW, "fen_before": "not a fen"}, None, GAME, "m1") is None
    assert p2.moment({**ROW, "fen_before": None}, None, GAME, "m1") is None


def test_the_board_is_turned_the_way_the_student_saw_it():
    assert p2.moment(ROW, None, GAME, "m1")["orientation"] == "white"
    black = p2.moment({**ROW, "color": "black"}, None, {**GAME, "user_color": "black"}, "m1")
    assert black["orientation"] == "black"


def test_the_moment_links_to_that_game_at_that_move():
    assert p2.moment(ROW, None, GAME, "m1")["href"] == "/game/g1?move=2"
    assert p2.moment(ROW, None, GAME, "m1")["words"] == "your game on 3 December"


# After 1.e4 e5 2.Nf3 Nc6, White to play. 3.Nxe5 leaves the knight there for
# nothing; 3.Bc4 leaves it safe.
OPEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


def test_the_loose_piece_is_named_only_when_the_board_shows_it_loose():
    """A stored piece_safety label says a piece was loose somewhere. Which
    piece is read off the position after the move, not guessed from the row."""
    row = {**ROW, "fen_before": OPEN, "move_uci": "f3e5"}
    assert p2.moment(row, None, GAME, "m1")["note"] == "Your knight on e5 could be taken here."


def test_a_safe_move_is_never_called_loose_even_on_a_piece_safety_row():
    row = {**ROW, "fen_before": OPEN, "move_uci": "f1c4"}
    note = p2.moment(row, None, GAME, "m1")["note"]
    assert "could be taken" not in note
    assert note == "This is a move I would like you to look at again."


def test_a_note_may_quote_a_stored_fact_by_name():
    """The only two fields a note quotes are the ones progress_student counts
    for this page's numbers, and each says what it says and nothing more."""
    free = {**ROW, "fen_before": OPEN, "move_uci": "f1c4", "missed_free_piece": True}
    assert p2.moment(free, None, GAME, "m1")["note"] == (
        "There was a piece here you could have taken for nothing.")
    # The flag alone names nothing (section 24): with no threat on the board
    # the note is the general line, never "they had just threatened something".
    threat = {**ROW, "fen_before": OPEN, "move_uci": "f1c4", "ignored_opponent_threat": True}
    assert p2.moment(threat, None, GAME, "m1")["note"] == p2.GENERAL


def test_an_ignored_threat_is_named_from_the_board():
    # 19.Nd6 left the pawn on g2 to the knight on h4 (local made-up game).
    row = {**ROW, "fen_before": "k2r3r/p4ppp/8/1N1p1b2/1Q1P3n/4B3/PPP2PPP/2KR3R w - - 3 19",
           "move_uci": "b5d6", "ignored_opponent_threat": True}
    assert p2.moment(row, None, GAME, "m1")["note"] == (
        "Their knight on h4 was attacking your pawn on g2, and Nd6 left it there.")


def test_a_piece_is_only_said_to_be_taken_when_the_board_shows_it():
    """`taken_piece` needs the next position to prove it. Without one the note
    never claims the piece was taken."""
    assert "and it was" not in p2.moment(ROW, None, GAME, "m1")["note"]


# -- one moment per game, worst first --------------------------------------
def test_one_moment_per_game_newest_game_first():
    games = [GAME, {**GAME, "game_id": "g0", "played_at_utc": datetime(2026, 12, 1, tzinfo=timezone.utc)}]
    rows = [ROW, {**ROW, "ply": 5, "move_number": 3},
            {**ROW, "game_id": "g0", "ply": 7, "move_number": 4}]
    out = p2.moments_from(games, rows)
    assert [m["id"] for m in out] == ["m1", "m2"]
    assert [m["href"] for m in out] == ["/game/g1?move=2", "/game/g0?move=4"]


def test_the_worst_move_of_a_game_is_the_one_shown():
    rows = [{**ROW, "ply": 3, "move_number": 2, "severity": "minor", "cp_loss": 60},
            {**ROW, "ply": 5, "move_number": 3, "severity": "critical", "cp_loss": 400}]
    assert p2.moments_from([GAME], rows)[0]["href"] == "/game/g1?move=3"


def test_a_move_that_went_right_is_not_a_moment():
    assert p2.moments_from([GAME], [{**ROW, "missed_pattern": None}]) == []


# -- the story -------------------------------------------------------------
def test_no_moment_means_no_story():
    assert p2.compose({"working_on": WORKING}, CAUSE, []) is None


def test_nothing_proved_means_no_story_however_many_boards():
    assert p2.compose({}, {}, p2.moments_from([GAME], [ROW])) is None


def test_the_story_says_why_he_loses_and_what_we_are_working_on():
    story = p2.compose({"working_on": WORKING, "games": {"read": 40},
                        "strengths": [{"text": "You punish a loose piece when you see one."}]},
                       CAUSE, p2.moments_from([GAME], [ROW]))
    whole = json.dumps(story)
    assert "a piece was sitting where it could be taken" in whole
    assert "That was 11 of 18" in whole
    assert "keeping your pieces safe" in whole           # the objective, in a sentence
    assert "9 times" in whole                            # a plain count is allowed
    assert story["sample"] is False


def test_the_story_asks_about_the_move_it_showed_and_stops_there():
    story = p2.compose({"working_on": WORKING}, CAUSE, p2.moments_from([GAME], [ROW]))
    assert "Nf3" in story["ask"]["question"]
    assert story["ask"]["question"].count("?") == 1       # one question, not three
    assert story["next"]["href"] == "/play-with-coach-2"
    assert "ask whether they can take it" in story["next"]["text"]
    assert "practise that" in story["next"]["text"]
    # The game is still one tap away, on the board itself.
    assert story["moments"][story["show"]]["href"] == "/game/g1?move=2" 


# -- what the coach says back ----------------------------------------------
# Home 2's moment, in the same student's newest game. Nxe5 after 1.e4 e5
# 2.Nf3 Nc6 3.Bc4 Bc5 -- a piece_safety moment, the same habit as ROW's.
NEWER = {"game_id": "g9", "user_color": "white", "platform": "lichess",
         "played_at_utc": datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)}
NEWER_ROW = {"game_id": "g9", "ply": 7, "move_number": 4, "color": "white",
             "fen_before": "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4",
             "move_uci": "f3e5", "missed_pattern": "piece_safety",
             "subtype": "simple_hang", "severity": "critical", "cp_loss": 300}


def _home_two_moment(pattern="piece_safety"):
    return p2.moments_from([NEWER], [dict(NEWER_ROW, missed_pattern=pattern)],
                           most=1, order="age")


def test_the_answer_is_met_with_the_coachs_own_words_not_a_receipt():
    from services import home_two_student as h2

    story = p2.compose({"working_on": WORKING}, CAUSE, p2.moments_from([GAME], [ROW]))
    reply = story["ask"]["reply"]
    assert reply[0] == h2.HEARD_TYPED
    # The habit is Home 2's, word for word, not a second copy of it.
    assert reply[-1] == h2.TEACH["piece_safety"]
    assert "I have that now" not in " ".join(reply)


def test_a_habit_home_two_is_teaching_tonight_is_not_taught_twice():
    from services import home_two_student as h2

    here = p2.moments_from([GAME], [ROW])
    same = _home_two_moment("piece_safety")
    other = _home_two_moment("king_safety")
    assert h2.turns_for(same[0]), "Home 2 must really have a talk to say it in"

    assert p2.says_back(here[0], same) == [h2.HEARD_TYPED]
    assert p2.says_back(here[0], other) == [h2.HEARD_TYPED, h2.TEACH["piece_safety"]]
    assert p2.says_back(here[0], []) == [h2.HEARD_TYPED, h2.TEACH["piece_safety"]]
    # And the step under it is still the game, which is where he goes instead.
    story = p2.compose({"working_on": WORKING}, CAUSE, here, same)
    assert story["ask"]["reply"] == [h2.HEARD_TYPED]
    assert story["next"]["href"] == "/play-with-coach-2"


def test_a_home_two_moment_with_no_talk_does_not_silence_this_page():
    from services import home_two_student as h2

    # Same habit, but the move is not one the board can play, so Home 2 falls
    # back to a written talk and never says it.
    broken = [dict(_home_two_moment()[0], played={"uci": "a1a8", "san": "Ra8"})]
    assert h2.turns_for(broken[0]) is None
    assert p2.says_back(p2.moments_from([GAME], [ROW])[0], broken) == [
        h2.HEARD_TYPED, h2.TEACH["piece_safety"]]


def test_nothing_points_at_a_that_there_is_no_word_for():
    """With no "Next time, ..." the old line said "practise that" with
    nothing for "that" to mean (ad, 10 Dec)."""
    nothing = {"working_on": {"status": "ready", "title": "Keeping your pieces safe"}}
    story = p2.compose(nothing, CAUSE, p2.moments_from([GAME], [ROW]))
    assert story["next"]["text"] == "Shall we play a game?"
    assert story["next"]["href"] == "/play-with-coach-2"


def test_the_shown_moment_is_pointed_at_from_the_words():
    story = p2.compose({"working_on": WORKING}, CAUSE, p2.moments_from([GAME], [ROW]))
    taps = [piece for para in story["said"] for piece in para if isinstance(piece, dict)]
    assert [t["moment"] for t in taps] == [story["show"]]
    assert story["show"] in story["moments"]


def test_the_coach_never_says_counted_or_measured():
    """The brief's words: no "counted", "measured", "sample" or centipawns in
    the coach's voice."""
    story = p2.compose({"working_on": WORKING, "games": {"read": 40},
                        "strengths": [{"text": "You punish a loose piece."}]},
                       CAUSE, p2.moments_from([GAME], [ROW]))
    spoken = " ".join(
        [piece for para in story["said"] for piece in para if isinstance(piece, str)]
        + [piece["words"] for para in story["said"] for piece in para if isinstance(piece, dict)]
        + [story["ask"]["question"], story["ask"]["placeholder"], story["next"]["text"]]
    ).lower()
    for word in ("counted", "measured", "opportunity rate", "centipawn", "sample", "cp loss"):
        assert word not in spoken


# -- what the words may claim ----------------------------------------------
def test_mostly_is_only_said_when_it_is_more_than_half_of_the_losses():
    """student_evidence.losses fires at one lost game in five, so "mostly"
    would be false far more often than it is true."""
    few = {"losses": {"lost": 20, "cause": {**CAUSE["losses"]["cause"], "in_games": 4}}}
    story = p2.compose({"working_on": WORKING}, few, p2.moments_from([GAME], [ROW]))
    first = story["said"][0][0]
    assert "mostly" not in first
    assert "In 4 of your last 20 losses" in first
    assert "a piece was sitting where it could be taken" in first


def test_mostly_survives_when_it_really_is_most_of_them():
    many = {"losses": {"lost": 18, "cause": {**CAUSE["losses"]["cause"], "in_games": 11}}}
    first = p2.compose({"working_on": WORKING}, many,
                       p2.moments_from([GAME], [ROW]))["said"][0][0]
    assert "mostly go the same way" in first and "11 of 18" in first


def test_again_is_only_said_of_a_moment_about_the_same_thing():
    """The second board is a different kind of mistake. Saying "it happened
    again" over it would be untrue of the student."""
    other = {**GAME, "game_id": "g0", "played_at_utc": datetime(2026, 12, 1, tzinfo=timezone.utc)}
    rows = [ROW, {**ROW, "game_id": "g0", "ply": 7, "move_number": 4,
                  "missed_pattern": "endgame_technique", "subtype": None}]
    story = p2.compose({"working_on": WORKING}, CAUSE,
                       p2.moments_from([GAME, other], rows, topic="piece_safety"))
    words = " ".join(x for para in story["said"] for x in para if isinstance(x, str))
    assert "happened again" not in words
    assert "another position I would like to look at with you" in words


def test_again_is_said_when_it_really_is_the_same_thing():
    other = {**GAME, "game_id": "g0", "played_at_utc": datetime(2026, 12, 1, tzinfo=timezone.utc)}
    rows = [ROW, {**ROW, "game_id": "g0", "ply": 7, "move_number": 4}]
    story = p2.compose({"working_on": WORKING}, CAUSE,
                       p2.moments_from([GAME, other], rows, topic="piece_safety"))
    words = " ".join(x for para in story["said"] for x in para if isinstance(x, str))
    assert "It happened again in " in words
    assert "Tap it and I will show you the position." in words   # one, not "either one"


def test_the_moment_about_the_named_thing_is_the_one_on_the_board():
    """A newer game with a different kind of mistake does not take the board
    away from the thing the coach has just named."""
    newer = {**GAME, "game_id": "g9", "played_at_utc": datetime(2026, 12, 9, tzinfo=timezone.utc)}
    rows = [{**ROW, "game_id": "g9", "missed_pattern": "endgame_technique", "subtype": None},
            {**ROW, "fen_before": OPEN, "move_uci": "f3e5"}]
    out = p2.moments_from([newer, GAME], rows, topic="piece_safety")
    assert out[0]["pattern"] == "piece_safety"
    assert out[0]["id"] == "m1"


def test_a_trade_is_not_a_loose_piece():
    """Qxd5 exd5 is an exchange of queens. The queen stands where it can be
    taken, so `is_hanging` alone would call it loose, and the coach would be
    telling the student off for a trade (ad, 10 Dec)."""
    swap = "rnb1kbnr/ppp2ppp/4p3/3q4/3Q4/8/PPP2PPP/RNB1KBNR w KQkq - 0 5"
    row = {**ROW, "fen_before": swap, "move_uci": "d4d5"}
    import chess as _c
    assert _c.Board(swap).san(_c.Move.from_uci("d4d5")) == "Qxd5"
    assert "could be taken" not in p2.moment(row, None, GAME, "m1")["note"]
    # The same board, a piece given for a pawn: that is loose, and is said.
    cheap = {**ROW, "fen_before": OPEN, "move_uci": "f3e5"}      # Nxe5, a pawn for a knight
    assert p2.moment(cheap, None, GAME, "m1")["note"] == (
        "Your knight on e5 could be taken here.")


# -- "could be taken" means a legal capture that wins it; mate comes first ---
# Mohit, 13 Dec: after 21.Rxf7 (rook from e7) the note said "Your rook on f7
# could be taken here." Nothing can take it: the king is the only attacker and
# Ng5 guards f7. The real point is that Rxf7 opened the e-file: ...Re1 is mate.
RXF7_BEFORE = "r3r1k1/1p2Rpbp/p1q2np1/3p2N1/P5b1/2P5/1PQ2PPP/RNB3K1 w - - 0 1"
RXF7_AFTER = "r3r1k1/1p3Rbp/p1q2np1/3p2N1/P5b1/2P5/1PQ2PPP/RNB3K1 b - - 0 1"
RXF7 = {**ROW, "fen_before": RXF7_BEFORE, "move_uci": "e7f7", "move_number": 21, "ply": 41}


def test_the_reported_board_is_what_the_screenshot_showed():
    board = chess.Board(RXF7_BEFORE)
    board.push_uci("e7f7")
    assert board.fen() == RXF7_AFTER
    assert not [m for m in board.legal_moves if m.to_square == chess.F7]
    assert board.san(chess.Move.from_uci("e8e1")) == "Re1#"


def test_rxf7_says_back_rank_mate_and_never_that_the_rook_could_be_taken():
    one = p2.moment(RXF7, None, GAME, "m1")
    assert one["played"]["san"] == "Rxf7"
    assert one["note"] == ("Here they can mate you on your back rank with Re1: "
                           "your own pawns box your king in.")
    assert "could be taken" not in one["note"]
    assert one["mate"]["in_one"] and one["mate"]["back_rank"]
    assert one["mate"]["line"] == "the e-file" and one["mate"]["by"] == "Black"


def test_a_piece_only_a_guarded_square_king_attacks_is_not_takeable():
    after = chess.Board(RXF7_AFTER)
    assert after.is_attacked_by(chess.BLACK, chess.F7)     # the old count saw this
    assert not p2.can_be_won(after, chess.F7)
    # No mate on these two boards, so only the capture question is asked.
    guarded = {**ROW, "fen_before": "6k1/8/8/6N1/8/8/8/5RK1 w - - 0 1", "move_uci": "f1f7"}
    loose = {**ROW, "fen_before": "6k1/8/8/8/8/8/8/5RK1 w - - 0 1", "move_uci": "f1f7"}
    assert "could be taken" not in p2.moment(guarded, None, GAME, "m1")["note"]
    # Nothing guards it here, and the king really does take it.
    assert p2.moment(loose, None, GAME, "m1")["note"] == "Your rook on f7 could be taken here."


def test_a_pinned_piece_cannot_take():
    """Ne6: only the bishop on d7 reaches e6, and Ba4 pins it to the king."""
    pinned = "4k3/3b4/8/6N1/B7/8/8/4K3 w - - 0 1"
    row = {**ROW, "fen_before": pinned, "move_uci": "g5e6"}
    assert "could be taken" not in p2.moment(row, None, GAME, "m1")["note"]
    # Without the pin, the same knight is loose and is said to be.
    free = {**ROW, "fen_before": "4k3/3b4/8/6N1/8/8/8/4K3 w - - 0 1", "move_uci": "g5e6"}
    assert p2.moment(free, None, GAME, "m1")["note"] == "Your knight on e6 could be taken here."


def test_a_longer_mate_is_said_only_from_the_stored_board_proved_tag():
    """Plumbing only: the tag here is made up, the move in it is legal."""
    tag = {"kind": "allowed", "motif": "forced_mate", "move": "Nxe5", "at_ply": 1}
    row = {**ROW, "fen_before": OPEN, "move_uci": "f3e5", "tactic_tags": [tag]}
    assert p2.moment(row, None, GAME, "m1")["note"] == (
        "From here they can force checkmate, starting with Nxe5.")
    # A tag that is not a mate, not ALLOWED, or not legal here says nothing.
    for bad in ({**tag, "motif": "fork"}, {**tag, "kind": "missed"}, {**tag, "move": "Qxh7"}):
        note = p2.moment({**row, "tactic_tags": [bad]}, None, GAME, "m1")["note"]
        assert note == "Your knight on e5 could be taken here.", bad


def test_a_mate_is_not_introduced_as_one_more_loose_piece():
    """RXF7 carries a piece_safety label. Under "a piece was sitting where it
    could be taken", it must not be called "one of them"."""
    story = p2.compose({"working_on": WORKING}, CAUSE, [p2.moment(RXF7, None, GAME, "m1")])
    line = next(l for l in story["said"] if any(isinstance(p, dict) for p in l))
    first_board_line = "".join(p if isinstance(p, str) else p["words"] for p in line)
    assert not first_board_line.startswith("Here is one of them")
    assert "mate you on your back rank" in first_board_line
    assert p2.is_about(p2.moment(RXF7, None, GAME, "m1"), "king_safety")


def test_the_moments_read_carries_the_stored_tactic_tags():
    assert p2._MOVE.get("tactic_tags") == 1


# -- the example -----------------------------------------------------------
def test_the_example_says_whose_games_it_is():
    story = p2.sample_story()
    assert story["sample"] is True
    assert "stranger" in story["label"]


def test_every_board_in_the_example_is_a_real_position():
    for one in p2.sample_story()["moments"].values():
        board = chess.Board(one["fen"])                  # raises if it is not legal
        assert board.is_valid()
        assert one["note"]


def test_the_example_is_not_asked_about_the_student_s_own_game():
    story = p2.sample_story()
    assert all(one["href"] is None for one in story["moments"].values())


# -- the gate --------------------------------------------------------------
def test_the_page_is_behind_the_one_gate():
    assert "progress_2" in PAGE_TWO_SURFACES


# -- games on the same day are told apart (tester, 14 Dec, #18) --------------
def test_games_on_the_same_day_say_which_game():
    games = [{"game_id": "a", "result": "1-0", "user_color": "white"},
             {"game_id": "b", "result": "1-0", "user_color": "black"},
             {"game_id": "c", "result": "0-1", "user_color": "white"}]
    moments = [{"game_id": "a", "when": "12 November", "words": "your game on 12 November"},
               {"game_id": "a", "when": "12 November", "words": "your game on 12 November"},
               {"game_id": "b", "when": "12 November", "words": "your game on 12 November"},
               {"game_id": "c", "when": "9 November", "words": "your game on 9 November"}]
    p2.tell_apart(moments, games)
    assert [m["words"] for m in moments] == [
        "your win as White on 12 November",
        "your win as White on 12 November",      # same game, same words
        "your loss as Black on 12 November",
        "your game on 9 November",               # alone on its day: unchanged
    ]


def test_same_result_and_colour_add_the_opening():
    games = [{"game_id": "a", "result": "1-0", "user_color": "white",
              "opening": "Italian Game: Two Knights"},
             {"game_id": "b", "result": "1-0", "user_color": "white",
              "opening": {"name": "Scotch Game"}}]
    moments = [{"game_id": "a", "when": "12 November", "words": ""},
               {"game_id": "b", "when": "12 November", "words": ""}]
    p2.tell_apart(moments, games)
    assert [m["words"] for m in moments] == [
        "your win as White in the Italian Game on 12 November",
        "your win as White in the Scotch Game on 12 November",
    ]
