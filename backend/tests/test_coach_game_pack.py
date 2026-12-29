"""The pack handed to the coach's AI: ten whole games, as text.

No live data and no network. The games here are made up, with one real PGN
carrying real `[%clk]` comments so the clock arithmetic is exercised on the
shape prod actually stores (294 of 300 sampled prod PGNs carry them).
"""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import coach_game_pack as pack  # noqa: E402

# A short game with clocks on every move. 300+0, so no increment.
PGN_WITH_CLOCKS = (
    '[Event "Test"]\n[Result "0-1"]\n[TimeControl "300"]\n\n'
    '1. e4 {[%clk 0:04:58]} e5 {[%clk 0:04:57]} '
    '2. Nf3 {[%clk 0:04:50]} Nc6 {[%clk 0:04:40]} '
    '3. Bb5 {[%clk 0:04:44]} Nf6 {[%clk 0:04:30]} '
    '4. Ng5 {[%clk 0:04:12]} Nxe4 {[%clk 0:04:25]} 0-1\n'
)

PGN_NO_CLOCKS = '[Event "Test"]\n[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 1-0\n'


def game(gid="g1", colour="white", result="0-1", pgn=PGN_WITH_CLOCKS, **extra):
    base = {
        "game_id": gid, "pgn": pgn, "user_color": colour, "result": result,
        "white_rating": 1200, "black_rating": 1200, "time_control": "300",
        "played_at_utc": "2026-12-01T10:00:00Z",
    }
    base.update(extra)
    return base


# --- the clocks --------------------------------------------------------------

def test_the_clock_reported_is_the_one_before_the_move():
    # The whole reason 93 asked for this. Every clock we store is the one
    # AFTER the move; a decision is taken with the one before it. White's
    # third move is made with 4:50 on the clock and takes 6 seconds.
    rows = pack._clock_pairs(PGN_WITH_CLOCKS, 0)
    third_white = [r for r in rows if r["white"] and r["move_number"] == 3][0]
    assert third_white["san"] == "Bb5"
    assert third_white["before_seconds"] == 290     # 4:50, the clock he had
    assert third_white["left_seconds"] == 284       # 4:44, what the PGN stores
    assert third_white["spent_seconds"] == 6


def test_the_first_move_of_each_side_has_no_clock_before_it():
    # Nothing is stored before the game's first move, so no think is invented.
    rows = pack._clock_pairs(PGN_WITH_CLOCKS, 0)
    assert rows[0]["before_seconds"] is None
    assert rows[0]["spent_seconds"] is None
    assert rows[1]["before_seconds"] is None


def test_the_increment_is_added_to_the_think_not_to_the_clock():
    # 3+2: the clock a side starts with is its previous value; the two
    # seconds it was given land in the time the move took.
    rows = pack._clock_pairs(PGN_WITH_CLOCKS, 2)
    third_white = [r for r in rows if r["white"] and r["move_number"] == 3][0]
    assert third_white["before_seconds"] == 290
    assert third_white["spent_seconds"] == 8


def test_each_side_is_timed_on_its_own_clock():
    rows = pack._clock_pairs(PGN_WITH_CLOCKS, 0)
    black_third = [r for r in rows if not r["white"] and r["move_number"] == 3][0]
    assert black_third["san"] == "Nf6"
    assert black_third["before_seconds"] == 280     # 4:40, black's own
    assert black_third["spent_seconds"] == 10


def test_a_game_without_clocks_says_nothing_about_time():
    rows = pack._clock_pairs(PGN_NO_CLOCKS, 0)
    assert rows and all(r["before_seconds"] is None for r in rows)
    assert all(r["spent_seconds"] is None for r in rows)


def test_a_pgn_that_cannot_be_read_is_not_an_exception():
    assert pack._clock_pairs("not a game at all", 0) == []
    assert pack._clock_pairs("", 0) == []


def test_increment_is_read_from_the_time_control():
    assert pack.increment_seconds("600+5") == 5
    assert pack.increment_seconds("300") == 0
    assert pack.increment_seconds(None) == 0


# --- the score ---------------------------------------------------------------

AFTER = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq -"
LATER = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq -"


def test_the_score_is_shown_from_the_students_side():
    # eval_before is white-relative on every row. A black player reading it
    # unchanged sees every sign backwards -- a real bug in an earlier
    # selector, which fired on every black player it touched.
    engine = {AFTER: {"eval_before": 150}}
    move = {"fen_after": AFTER + " 0 1"}
    assert pack.score_text(engine, move, True) == "  [+1.5]"
    assert pack.score_text(engine, move, False) == "  [-1.5]"


def test_the_engine_row_is_found_by_position_not_by_its_place_in_the_array():
    # move_evaluations has two shapes in prod: with the opponent's rows and
    # without. Position-keyed, both give the same answer; indexed by order,
    # a user-only game puts every verdict on the wrong move.
    engine = pack._evaluations({"stockfish_analysis": {"move_evaluations": [
        {"fen_before": LATER + " 0 2", "cp_loss": 300, "best_move": "Nf3"},
        {"fen_before": AFTER + " 0 1", "cp_loss": 0},
    ]}})
    assert engine[pack._position(LATER)]["cp_loss"] == 300
    assert engine[pack._position(AFTER)]["cp_loss"] == 0


def test_a_fen_matches_whatever_its_move_clocks_say():
    assert pack._position(AFTER + " 0 1") == pack._position(AFTER + " 3 17")


def test_without_a_colour_no_score_is_printed_rather_than_a_guess():
    assert pack.score_text({AFTER: {"eval_before": 150}},
                           {"fen_after": AFTER + " 0 1"}, None) == ""


def test_a_game_with_no_opponent_rows_says_the_score_is_after_their_reply():
    # 93, 2026-12-10: the next score we have is after the opponent moved, so
    # unlabelled it invites the coach to blame the student for it.
    engine = {pack._position(LATER): {"eval_before": -75}}
    move = {"fen_after": AFTER + " 0 1"}
    out = pack.score_text(engine, move, True, {"fen_before": LATER + " 0 2"})
    assert out == "  [-0.8 after their reply]"


def test_a_move_with_no_score_anywhere_prints_nothing():
    assert pack.score_text({}, {"fen_after": AFTER}, True) == ""


# --- the engine's note -------------------------------------------------------

def test_a_move_the_engine_agreed_with_carries_no_note():
    assert pack._engine_note({"cp_loss": 5, "best_move": "Nf3"}) == ""


def test_a_mistake_names_the_better_move_and_the_line_that_punishes_it():
    row = {
        "cp_loss": 320, "best_move": "Nxe5", "evaluation": "blunder",
        "fen_before": "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 5 4",
        "move": "Nf6",
        "pv_after_played": ["Nxe5", "Nxe5", "d4"],
    }
    note = pack._engine_note(row)
    assert "Nxe5 was better" in note
    assert "blunder" in note
    # No centipawn number: the per-move scores already show the damage, and a
    # number here can leak into a letter written for a twelve-year-old.
    assert "320" not in note and "cp" not in note
    # The half that says WHY it was bad.
    assert "the engine then plays Nxe5 Nxe5 d4" in note


def test_the_punishment_line_is_written_as_notation_even_when_stored_as_uci():
    # The shipped reader tries SAN then UCI, so the stored format is not
    # guaranteed. Either way the coach must read notation.
    row = {
        "fen_before": "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 5 4",
        "move": "Nf6",
        "pv_after_played": ["f3e5", "c6e5", "d2d4"],
    }
    assert pack.punishment_line(row) == "Nxe5 Nxe5 d4"


def test_a_line_that_does_not_fit_the_board_stops_rather_than_inventing():
    row = {
        "fen_before": "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b KQkq - 5 4",
        "move": "Nf6",
        "pv_after_played": ["Nxe5", "Qh8", "d4"],
    }
    assert pack.punishment_line(row) == "Nxe5"


def test_no_line_and_no_position_is_not_an_exception():
    assert pack.punishment_line({}) == ""
    assert pack.punishment_line({"pv_after_played": ["e4"]}) == ""


# --- whose game it was -------------------------------------------------------

def test_the_outcome_is_read_from_the_students_side():
    assert pack.outcome(game(colour="white", result="0-1")) == "lost"
    assert pack.outcome(game(colour="black", result="0-1")) == "won"
    assert pack.outcome(game(result="1/2-1/2")) == "drew"


def test_the_stored_outcome_is_preferred_when_it_is_there():
    assert pack.outcome(game(result="0-1", game_outcome="won")) == "won"


def test_without_a_colour_the_outcome_is_unknown_not_a_guess():
    assert pack.outcome(game(colour="", result="1-0")) == "unknown"


def test_the_ratings_are_his_then_the_opponents():
    assert pack.ratings(game(colour="black", white_rating=1500,
                             black_rating=1100)) == (1100, 1500)


# --- choosing for variety ----------------------------------------------------

def test_a_game_he_was_winning_and_lost_is_recognised():
    signal = {"best_eval": 400, "worst_eval": -50, "moves": 40, "errors": 2}
    assert "threw_away_a_win" in pack.buckets_for(
        game(colour="white", result="0-1"), signal)


def test_a_game_he_was_losing_and_did_not_lose_is_recognised():
    signal = {"best_eval": 10, "worst_eval": -500, "moves": 40, "errors": 2}
    assert "saved_it" in pack.buckets_for(
        game(colour="white", result="1-0"), signal)


def test_a_win_he_was_never_behind_in_is_not_called_saved():
    signal = {"best_eval": 300, "worst_eval": -20, "moves": 40, "errors": 1}
    assert "saved_it" not in pack.buckets_for(
        game(colour="white", result="1-0"), signal)


def test_short_of_time_comes_from_the_clock_or_the_flag():
    assert "short_of_time" in pack.buckets_for(
        game(), {"moves": 30, "pressed": 3, "errors": 1})
    assert "short_of_time" in pack.buckets_for(
        game(), {"moves": 30, "rushed": 2, "errors": 1})


def test_the_clock_a_bucket_counts_is_the_one_before_the_move():
    # A `$min` over time_left_seconds would call a two-minute think that ends
    # on 8 seconds a rush. The rule lives in move_clock, and this pins that
    # the pipeline asks it rather than keeping its own copy.
    from services import move_clock as mc
    pipeline = pack._signal_pipeline("u1", ["g1"])
    group = next(stage["$group"] for stage in pipeline if "$group" in stage)
    assert group["rushed"]["$sum"]["$cond"][0] == mc.low_clock_expression(
        pack.PRESSED_SECONDS)
    # And no stage reads the after-clock directly for a time judgement.
    assert "lowest_clock" not in group


def test_a_calm_game_is_in_whether_or_not_it_went_wrong():
    # 93, 2026-12-10: a clean calm game shows the player at their best and is
    # what breaks a wrong first impression. Keeping only calm games WITH
    # errors quietly made the pack a catalogue of mistakes.
    assert "plenty_of_time" in pack.buckets_for(
        game(), {"moves": 40, "pressed": 0, "rushed": 0, "errors": 3})
    assert "plenty_of_time" in pack.buckets_for(
        game(), {"moves": 40, "pressed": 0, "rushed": 0, "errors": 0})


def test_the_opponent_is_called_stronger_only_on_a_real_gap():
    assert "stronger_opponent" in pack.buckets_for(
        game(colour="white", white_rating=1100, black_rating=1400), {"moves": 30})
    assert "weaker_opponent" in pack.buckets_for(
        game(colour="white", white_rating=1400, black_rating=1100), {"moves": 30})
    assert not [b for b in pack.buckets_for(
        game(colour="white", white_rating=1200, black_rating=1210), {"moves": 30})
        if "opponent" in b]


def test_the_selection_covers_different_shapes_and_never_repeats_a_game():
    games = [
        game("won_big", colour="white", result="1-0"),
        game("threw", colour="white", result="0-1"),
        game("saved", colour="white", result="1-0"),
        game("rushed", colour="white", result="0-1"),
        game("outmatched", colour="white", result="0-1",
             white_rating=1100, black_rating=1400),
    ]
    signals = {
        "won_big": {"moves": 40, "best_eval": 300, "worst_eval": 0, "errors": 1, "rushed": 0},
        "threw": {"moves": 40, "best_eval": 400, "worst_eval": -600, "errors": 4, "rushed": 0},
        "saved": {"moves": 40, "best_eval": 50, "worst_eval": -400, "errors": 2, "rushed": 0},
        "rushed": {"moves": 40, "best_eval": 0, "worst_eval": -200, "errors": 5,
                   "pressed": 6},
        "outmatched": {"moves": 40, "best_eval": 0, "worst_eval": -300,
                       "errors": 3, "rushed": 0},
    }
    chosen = pack.choose_games(games, signals, limit=10)
    ids = [c["game"]["game_id"] for c in chosen]
    assert sorted(ids) == sorted(g["game_id"] for g in games)
    assert len(ids) == len(set(ids))
    whys = {c["game"]["game_id"]: c["why"] for c in chosen}
    # The four most recent go in as a run, so only the fifth is left to be
    # chosen for its shape here.
    assert whys["outmatched"] == "the opponent was stronger than the student"
    for gid in ("won_big", "threw", "saved", "rushed"):
        assert whys[gid] == "it is one of a run the student played in a row"


def test_the_most_recent_games_go_in_as_a_run():
    # 93: a player stalemated a won game and then underpromoted in the next
    # two. Choosing one game from here and one from there loses that thread.
    games = [game(f"g{i}") for i in range(8)]
    chosen = pack.choose_games(games, {}, limit=10)
    run = [c["game"]["game_id"] for c in chosen
           if c["why"] == "it is one of a run the student played in a row"]
    assert len(run) >= pack.CONSECUTIVE_GAMES
    # And they really are consecutive in the student's own order.
    order = {g["game_id"]: i for i, g in enumerate(games)}
    places = sorted(order[g] for g in run)
    assert places == list(range(places[0], places[0] + len(places)))


def test_the_selection_is_not_anchored_on_what_we_already_believe():
    # ad, 2026-12-10: selecting to fit the coach file hands the coach its own
    # old opinion back as evidence. No bucket reads the coach file, the habit,
    # or any store of what we think about him.
    source = Path(pack.__file__).read_text(encoding="utf-8")
    body = source.split("def buckets_for")[1].split("def choose_games")[0]
    for forbidden in ("habit", "coach_file", "player_coach", "concept",
                      "weakness", "student_read"):
        assert forbidden not in body, forbidden


def test_fewer_games_than_asked_for_is_not_padded():
    games = [game("only", colour="white", result="1-0")]
    chosen = pack.choose_games(games, {"only": {"moves": 30}}, limit=10)
    assert len(chosen) == 1


def test_the_games_are_read_oldest_first():
    # `games` arrives newest first; a coach going through recent play reads
    # forwards in time.
    games = [game("newest"), game("middle"), game("oldest")]
    chosen = pack.choose_games(games, {}, limit=10)
    assert [c["game"]["game_id"] for c in chosen] == ["oldest", "middle", "newest"]


# --- the text ----------------------------------------------------------------

def test_a_game_block_says_why_it_was_picked_and_carries_no_game_id():
    entry = {"game": game("secret_id", colour="white"), "why": "the student lost"}
    text = pack.game_text(entry, number=3)
    assert text.startswith("GAME 3 -- picked because the student lost")
    assert "secret_id" not in text
    assert "The student played white, rated 1200, against 1200" in text
    assert "1. e4" in text and "4... Nxe4" in text


def test_the_clock_in_the_text_is_the_one_he_decided_with():
    # Computing the before-clock and then printing the after-clock would undo
    # the whole point: a mutation that swapped them passed every other test.
    # White's third move is made with 4:50 and leaves 4:44 behind.
    entry = {"game": game(colour="white"), "why": "the student lost"}
    text = pack.game_text(entry, number=1)
    assert "3. Bb5 (4:50 on the clock, took 6s)" in text
    # 4:12 and 4:25 are each side's clock AFTER its last move, so neither can
    # ever be a clock someone decided with.
    assert "4:12 on the clock" not in text
    assert "4:25 on the clock" not in text


def test_nothing_the_ai_reads_calls_the_student_he():
    # ad, 2026-12-10: the AI's own text says "the student" or "they". We do
    # not know any student's pronouns, and a prompt that guesses wrong
    # misgenders a real child in the one place the coach's voice comes from.
    entry = {"game": game(colour="white"), "why": "the student lost"}
    pieces = [
        pack.HEADER.format(n=10),
        pack.game_text(entry, number=1),
        pack.student_text({"rating": 1150, "wants": "I keep losing.",
                           "past_answers": ({"said": "too fast",
                                             "about": "move 9"},),
                           "known_difficulties": ("missing a check",),
                           "game_read": {"games_read": 20, "plays": [
                               {"side": "white", "line": "e4",
                                "his_move": "Bc4", "better": "d4"}]}}),
        pack.detector_text(
            [{"game": game("g1", colour="white"), "why": "the student lost"}],
            {"g1": [{"ply": 2, "move_number": 1, "color": "white",
                     "detectors": {"fired": {"CG-01-01": {}}}}]},
            {"g1": pack._clock_pairs(PGN_WITH_CLOCKS, 0)}),
    ]
    for why in [w for _, w in pack.BUCKETS]:
        pieces.append(why)
    words = {"he", "him", "his", "she", "her", "hers"}
    for piece in pieces:
        found = words & {w.strip(".,;:\"'()[]").lower() for w in piece.split()}
        assert not found, f"{found} in: {piece[:90]}"


def test_the_opponents_moves_carry_no_engine_verdict():
    # We never analyse them, so a note on one would be invented.
    entry = {"game": game(colour="white"), "why": "the student lost"}
    analysis = {"stockfish_analysis": {"move_evaluations": [
        {"cp_loss": 0}, {"cp_loss": 400, "best_move": "Nf6",
                         "evaluation": "blunder"},
    ]}}
    text = pack.game_text(entry, analysis, number=1)
    assert "400cp" not in text


def test_the_detector_section_is_separate_and_says_it_may_be_wrong():
    entries = [{"game": game("g1", colour="white"), "why": "the student lost"}]
    moves = {"g1": pack._clock_pairs(PGN_WITH_CLOCKS, 0)}
    # A row as the deriver writes it: White's move 4 is stored as ply 8.
    observations = {"g1": [{"ply": 8, "move_number": 4, "color": "white",
                            "detectors": {"fired": {"CG-01-01": {}}}}]}
    text = pack.detector_text(entries, observations, moves)
    assert "Often wrong" in text
    assert "Game 1:" in text
    assert "4. Ng5" in text          # the move it fired on, not a ply number
    # No label. "Overconfidence" is a motive, and a model handed a motive
    # repeats it as though someone had observed it (93, 2026-12-10).
    assert "Overconfidence" not in text
    assert "CG-01-01" not in text


def _notes_for(colour, rows):
    entries = [{"game": game("g1", colour=colour), "why": "the student lost"}]
    moves = {"g1": pack._clock_pairs(PGN_WITH_CLOCKS, 0)}
    return pack.detector_text(entries, {"g1": rows}, moves)


def test_a_white_students_note_lands_on_their_own_move():
    # Rows exactly as move_observation_deriver writes them for White: move N
    # is ply 2N. Joined on ply, these landed on Black's replies (1...e5,
    # 3...Nf6), the opponent's moves. 2026-12-29.
    text = _notes_for("white", [
        {"ply": 2, "move_number": 1, "color": "white",
         "detectors": {"fired": {"CG-02-01": {}}}},
        {"ply": 6, "move_number": 3, "color": "white",
         "detectors": {"fired": {"CG-02-01": {}}}},
    ])
    assert "1. e4" in text and "3. Bb5" in text
    assert "e5" not in text and "Nf6" not in text


def test_a_black_students_note_lands_on_their_own_move():
    # For Black the deriver writes move N as ply 2N-1. Joined on ply, these
    # landed on White's move before (1. e4, 4. Ng5).
    text = _notes_for("black", [
        {"ply": 1, "move_number": 1, "color": "black",
         "detectors": {"fired": {"CG-02-01": {}}}},
        {"ply": 7, "move_number": 4, "color": "black",
         "detectors": {"fired": {"CG-02-01": {}}}},
    ])
    assert "1... e5" in text and "4... Nxe4" in text
    assert "e4:" not in text.replace("Nxe4", "") and "Ng5" not in text


def test_the_clock_on_a_note_is_the_students_own_think():
    # The real case: the opponent's long think was printed under the
    # student's notes. Black's 2...Nc6 took 17s; White's 3. Bb5 took 6s.
    text = _notes_for("black", [
        {"ply": 3, "move_number": 2, "color": "black",
         "detectors": {"fired": {"CG-02-01": {}}}},
    ])
    assert "2... Nc6" in text and "took 17s" in text
    assert "Bb5" not in text and "took 6s" not in text


def test_a_row_with_only_the_stored_ply_is_placed_by_the_derivers_formula():
    white = _notes_for("white", [{"ply": 8, "color": "white",
                                   "detectors": {"fired": {"CG-02-01": {}}}}])
    black = _notes_for("black", [{"ply": 5, "color": "black",
                                   "detectors": {"fired": {"CG-02-01": {}}}}])
    assert "4. Ng5" in white
    assert "3... Nf6" in black


def test_a_row_we_cannot_place_is_left_out_not_guessed():
    assert _notes_for("white", [{"ply": 3,
                                 "detectors": {"fired": {"CG-02-01": {}}}}]) == ""


def test_nothing_found_means_no_section_at_all():
    entries = [{"game": game("g1"), "why": "the student lost"}]
    assert pack.detector_text(entries, {"g1": []}, {"g1": []}) == ""


def test_the_move_is_pointed_at_with_what_the_board_and_clock_say():
    moves = pack._clock_pairs(PGN_WITH_CLOCKS, 0)
    fourth = [m for m in moves if m["white"] and m["move_number"] == 4][0]
    seen = pack.what_was_seen({}, fourth, {"cp_loss": 300})
    assert seen == "took 32s, the engine wanted a different move"


def test_each_detector_says_what_it_saw_with_the_behaviour_one_first():
    # ad, 2026-12-10: every detector's finding reaches the AI, as a sentence.
    said = pack.what_each_detector_saw(
        {"detectors": {"fired": {"CG-20-01": {}, "CG-02-01": {}}}})
    assert said == ["moved quickly in a position that needed a longer look",
                    "left a piece where it could be taken"]


def test_no_sentence_states_a_motive():
    # The reason the names are not used. A sentence that says WHY has decided
    # for the coach; these may only say what was seen.
    motives = ("overconfiden", "intimidat", "impulsiv", "complacen", "underestimat",
               "careless", "impatien", "respect", "lazy", "afraid", "fear",
               "panic", "arrogan", "tilt")
    for did, said in (pack.detector_sentences().get("sentences") or {}).items():
        low = said.lower()
        for word in motives:
            assert word not in low, f"{did}: {said}"


def test_the_sentences_really_loaded():
    # A positive control: without it every detector test below would pass by
    # falling back to the no-sentence path.
    sentences = pack.detector_sentences().get("sentences") or {}
    assert len(sentences) >= 40
    assert sentences["CG-01-09"].startswith("was clearly ahead")
    # 93 dropped these: they say nothing, guess a plan, or compare the
    # student with other players.
    for gone in ("CG-01-08", "CG-02-13", "CG-20-19", "CG-20-15", "CG-20-20"):
        assert gone not in sentences


def test_the_behaviour_families_come_first():
    order = pack.detector_sentences().get("_behaviour_first") or []
    assert order and order[0] == "CG-02"


def test_a_detector_with_no_sentence_yet_is_pointed_at_but_not_named():
    # A name we have not turned into an observation is the thing we are
    # avoiding, so it is left out rather than printed raw.
    said = pack.what_each_detector_saw({"detectors": {"fired": {"CG-99-99": {}}}})
    assert said == []


def test_a_flagged_move_we_know_nothing_else_about_is_still_pointed_at():
    entries = [{"game": game("g1", colour="white"), "why": "the student lost"}]
    moves = {"g1": pack._clock_pairs(PGN_WITH_CLOCKS, 0)}
    observations = {"g1": [{"ply": 2, "move_number": 1, "color": "white",
                            "detectors": {"fired": {"CG-99-99": {}}}}]}
    text = pack.detector_text(entries, observations, moves)
    assert "1. e4" in text and "CG-99-99" not in text


def test_the_student_summary_only_repeats_what_he_actually_said():
    said = pack.student_text({
        "rating": 1150,
        "wants": "I lose games I should be winning.",
        "past_answers": ({"said": "I moved too fast", "about": "move 21"},),
        "known_difficulties": ("missing a check that was available",),
        "game_read": {"games_read": 31, "plays": [
            {"side": "white", "line": "e4 Nf3", "his_move": "Bc4",
             "better": "d4"}]},
    })
    assert "Rating about 1150" in said
    assert '"I lose games I should be winning."' in said
    assert 'They said about move 21: "I moved too fast"' in said
    assert "31 analysed games" in said
    assert "As white they play e4 Nf3" in said


def test_an_empty_student_adds_no_section():
    assert pack.student_text(None) == ""
    assert pack.student_text({}) == ""


# --- the whole thing, end to end --------------------------------------------

class FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def sort(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    async def to_list(self, length=None):
        return list(self._rows)


class FakeAggregate:
    def __init__(self, rows):
        self._rows = rows

    async def to_list(self, length=None):
        return list(self._rows)


class FakeCollection:
    def __init__(self, rows, aggregate_rows=None):
        self._rows = rows
        self._aggregate = aggregate_rows or []
        self.queries = []

    def find(self, query, projection=None):
        self.queries.append((query, projection))
        return FakeCursor(self._rows)

    def aggregate(self, pipeline):
        self.pipeline = pipeline
        return FakeAggregate(self._aggregate)


class FakeDB:
    def __init__(self, games, signals, analyses, observations):
        self.games = FakeCollection(games)
        self.move_observations = FakeCollection(observations, signals)
        self.game_analyses = FakeCollection(analyses)


def test_end_to_end_gives_text_with_the_games_before_our_labels():
    games = [game("g_new", colour="white", result="0-1"),
             game("g_old", colour="black", result="0-1")]
    db = FakeDB(
        games=games,
        signals=[{"_id": "g_new", "moves": 40, "best_eval": 400,
                  "worst_eval": -300, "errors": 3, "pressed": 0, "rushed": 0}],
        analyses=[{"game_id": "g_new", "stockfish_analysis": {
            "move_evaluations": [{"eval_before": 0}, {"eval_before": 30}]}}],
        observations=[{"game_id": "g_new", "ply": 8, "move_number": 4,
                       "color": "white",
                       "detectors": {"fired": {"CG-01-01": {}}}}],
    )
    out = asyncio.run(pack.gather_for_reading(
        db, "u1", limit=10, student={"rating": 1150}))
    text = out["text"]
    assert out["chars"] == len(text)
    assert sorted(out["game_ids"]) == ["g_new", "g_old"]
    # The ids are returned for 4f to check against, and kept out of the text.
    assert "g_new" not in text and "g_old" not in text
    # Order: the games, then what we believe, then what the software guessed.
    assert text.index("GAME 1") < text.index("THE STUDENT")
    assert text.index("THE STUDENT") < text.index("Notes from our software")
    assert "picked because" in text


def test_the_heavy_analyses_are_read_only_for_the_games_chosen():
    # A game_analyses document is ~300 KB. Reading 60 to choose 10 would make
    # the pack cost 18 MB of Mongo traffic per reading.
    games = [game(f"g{i}") for i in range(30)]
    db = FakeDB(games=games, signals=[], analyses=[], observations=[])
    asyncio.run(pack.gather_for_reading(db, "u1", limit=10, student=None))
    query, projection = db.game_analyses.queries[0]
    assert len(query["game_id"]["$in"]) == 10
    # And only the moves, never the whole document.
    assert projection["stockfish_analysis.move_evaluations"] == 1


def test_a_student_with_no_games_gets_an_empty_pack_not_a_crash():
    db = FakeDB(games=[], signals=[], analyses=[], observations=[])
    out = asyncio.run(pack.gather_for_reading(db, "u1"))
    assert out == {"text": "", "games": [], "chars": 0, "game_ids": []}


def test_only_analysed_games_are_offered_to_the_coach():
    # An unanalysed game has no engine truth at all, so every score and every
    # better move in its block would be missing.
    db = FakeDB(games=[game("g1")], signals=[], analyses=[], observations=[])
    asyncio.run(pack.gather_for_reading(db, "u1", student=None))
    query, _ = db.games.queries[0]
    assert query == {"user_id": "u1", "is_analyzed": True}
