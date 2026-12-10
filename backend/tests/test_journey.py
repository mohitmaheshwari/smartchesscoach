"""Your Chess Journey: the coach's letter, and everything it may rest on.

The two failures this page must not have: a letter that strings detector
sentences together or says what the notes do not, and a board example that is
wrong. Both are guarded here, with a student who has plenty to show, one with
almost nothing, and one whose newest game is still being read.
"""
import asyncio
import copy
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import chess
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from journey_student import student  # noqa: E402
from services import journey as j  # noqa: E402
from services import journey_evidence as je  # noqa: E402
from services import journey_note as jn  # noqa: E402

SAFETY = {"topic_key": "piece_safety", "what_to_do": "Before you let go of a piece, look at what could take it.",
          "since": datetime(2026, 11, 20, tzinfo=timezone.utc)}
TACTICS = {**SAFETY, "topic_key": "missed_tactic", "what_to_do": "Look at every check and every capture first."}
PRACTICE = {"studied": 1, "tried": 9, "found_with_help": 2, "found_alone": 6}


# services.progress_student.strengths_for: set against other players at his level.
LEVEL = [{"kind": "level", "href": None,
          "text": "When they slip, you make them pay more often than most players around your level."}]


def thought(n=60, objective=SAFETY, practice=PRACTICE, noticed=None, development=None, **more):
    games, rows = student(n)
    got = j.gather_facts(games, rows, games, objective=objective, practice=practice)
    plan = j.arrange(got, objective=objective, earlier=LEVEL if n > 2 else ())
    brief = j.make_brief(plan, got, objective=objective, development=development, noticed=noticed, games_read=n, **more)
    better = {(r["game_id"], r["move_number"]): r["best_san"] for v in rows.values() for r in v}
    return games, got, j.draw(plan, games, better), brief


def insights(page):
    return [i for d in (page["player"] or {}).get("dimensions") or [] for i in d["insights"]]


def _a_move_of(note):
    """The move and day out of a moment note, as a letter would name them."""
    san = jn._SAN_RX.search(note["text"]).group(0)
    return f"{san} on {jn._DATE_RX.search(note['text']).group(0)}"


# --------------------------------------------------------------------------
# a student with plenty to show
# --------------------------------------------------------------------------
def test_the_habit_he_was_given_is_found():
    _, _, page, _ = thought()
    quick = next(i for i in insights(page) if i["id"] == "thinking.quick")
    assert quick["what_i_see"] == ("When you play much faster than you usually do, about one move in 6 is a big mistake. "
                                   "When you take your usual time, it is about one move in 11.")
    assert quick["examples"] and quick["ask"]


def test_only_dimensions_with_something_in_them_are_shown():
    _, _, page, _ = thought()
    assert all(d["insights"] for d in page["player"]["dimensions"])
    assert {d["key"] for d in page["player"]["dimensions"]} < {k for k, _ in je.DIMENSIONS}


def test_nothing_is_said_twice_on_one_page():
    _, _, page, _ = thought()
    said = ([i["what_i_see"] for i in insights(page)] + [s["what_i_see"] for s in page["situations"]]
            + [s["text"] for s in page["strengths"]])
    assert len(said) == len(set(said))


def test_the_cards_talk_like_a_coach():
    _, _, page, _ = thought()
    for i in insights(page):
        for text in (i["headline"], i["what_i_see"], i["what_it_may_mean"], i["other_reading"]):
            assert not (text and jn._BANNED_RX.search(text)), text
            assert not (text and jn._LABEL_RX.search(text)), text


def test_every_difficulty_is_a_guess_that_can_be_answered_or_doubted():
    _, got, _, _ = thought()
    for f in got["facts"]:
        if f["kind"] == "difficulty":
            assert f["other"] and f["ask"], f["id"]
            assert jn._GUESS_RX.search(f["may_mean"] or "may"), f["id"]


def test_what_he_does_well_is_praised_with_his_own_moves():
    _, _, page, _ = thought(objective=TACTICS)
    recurring = {s["id"]: s for s in page["strengths"] if s["kind"] == "recurring"}
    assert {"strength.took", "thinking.punishes"} <= set(recurring)
    assert recurring["thinking.punishes"]["headline"] == "You notice when they slip"
    for s in recurring.values():
        assert len(s["examples"]) >= 2 and all(e["good"] for e in s["examples"]), s["id"]
    # "You keep playing when the game has gone against you" is the only fact
    # left in its dimension now that resigned/drawn-too-early are gone, so
    # `arrange` shows it there rather than in the strengths. Either way it is
    # praise, and either way it has to arrive with his own moves on a board.
    keeps = next(i for d in page["player"]["dimensions"] for i in d["insights"]
                 if i["id"] == "judgment.keeps_playing")
    assert len(keeps["examples"]) >= 2 and all(e["good"] for e in keeps["examples"])
    for e in keeps["examples"]:
        assert e["text"].startswith("You were clearly behind here, and you ")


def test_often_needs_several_games():
    _, got, page, _ = thought()
    often = [m for m in got["moves"] if m["kind"] == "recurring"]
    assert often and all(len({r["game_id"] for r, _ in m["at"]}) >= 3 for m in often)
    # While pieces are what they work on, one good one is a good decision and no more.
    assert {s["kind"] for s in page["strengths"] if s["id"] in ("strength.left", "strength.saved")} == {"moment"}
    two, rows = student(2)
    assert all(m["kind"] == "moment" for m in je.good_moves(two, rows))


def test_the_same_strength_is_not_said_twice():
    """progress_student says "when they slip, you make them pay"; that is the same thing."""
    _, _, page, _ = thought()
    assert LEVEL[0]["text"] not in [s["text"] for s in page["strengths"]]
    games, rows = played(game(i, [(False, False, {})] * 10) for i in range(10))
    plan = j.arrange(j.gather_facts(games, rows, games), objective=SAFETY, earlier=LEVEL)
    assert [s["text"] for s in j.draw(plan, games, {})["strengths"]] == [LEVEL[0]["text"]]


# --------------------------------------------------------------------------
# what the old "How you play" card said
# --------------------------------------------------------------------------
LINES = [{"trait": "trade_seeking", "sentence": "When you can swap pieces, you usually do."},
         {"trait": "thinks_long", "sentence": "You take long thinks. When a position gets hard, you stop and work."},
         {"trait": "moves_fast", "sentence": "A lot of your moves go in quickly, without a pause."}]


def test_how_he_plays_still_reaches_him():
    games, rows = student()
    got = j.gather_facts(games, rows, games, objective=SAFETY, style=LINES)
    page = j.draw(j.arrange(got, objective=SAFETY), games, {})
    likes = next(d for d in page["player"]["dimensions"] if d["key"] == "preferences")
    style = next(i for i in likes["insights"] if i["id"] == "preferences.style")
    # His quick moves have a card of their own, with the games to show for it.
    assert style["what_i_see"] == ("When you can swap pieces, you usually do. You take long thinks. When a position gets "
                                   "hard, you stop and work.")
    assert style["sure_text"]
    for i in insights(page):                    # nothing to look at, so no "Let's look together"
        assert not i["ask"] or bool(i["examples"]) == any(a["key"] == "unsure" for a in i["ask"]["answers"])


@pytest.mark.parametrize("trait", ["trade_seeking", "thinks_long", "moves_fast", "clock_front_loaded",
                                   "knowledge_breadth", "throws_away_won_games"])
def test_every_line_the_card_could_say_has_somewhere_to_go(trait):
    from services.behaviour_profile import SENTENCES

    for sentence in SENTENCES[trait].values():
        assert je.style([{"trait": trait, "sentence": sentence}], [])[0]["text"] == sentence


# --------------------------------------------------------------------------
# a share of his mistakes proves nothing without the same share of his moves
# --------------------------------------------------------------------------
CALM = "4k3/8/8/8/8/8/PPPP4/4K3 w - - 0 1"
CROWDED = "4k3/8/2p1p1p1/1p3p1p/P1P1P1P1/8/8/4K3 w - - 0 1"       # five captures


def game(n, moves, **more):
    """moves: (quick?, mistake?, extra) after the opening. Enough of a game to be read."""
    g = {"game_id": f"m{n}", "result": "1/2-1/2", "user_color": "white", "termination": "agreed", **more}
    rows = []
    for i, (quick, bad, extra) in enumerate(moves):
        rows.append({"game_id": g["game_id"], "ply": 21 + 2 * i, "move_number": 11 + i, "color": "white",
                     "fen_before": CALM, "move_san": "Kd1", "move_uci": "e1d1", "cp_loss": 200 if bad else 0,
                     "eval_before": 0, "time_spent_seconds": 2 if quick else 10, "time_left_seconds": 500 - 10 * i,
                     "was_castle": False, **extra})
    return g, rows


def played(made):
    made = list(made)
    return [g for g, _ in made], {g["game_id"]: rows for g, rows in made}


def spread(quick_bad, quick_ok, slow_bad, slow_ok, per=20, quick_extra={}, slow_extra={}):
    moves = ([(True, True, quick_extra)] * quick_bad + [(True, False, quick_extra)] * quick_ok
             + [(False, True, slow_extra)] * slow_bad + [(False, False, slow_extra)] * slow_ok)
    n = len(moves) // per
    return played(game(i, moves[i::n]) for i in range(n))


def ids(games, rows, listed=None):
    got = j.gather_facts(games, rows, listed if listed is not None else games)
    return {f["id"] for f in got["facts"]}, {c["key"]: c for c in got["cards"]}


def test_fifteen_of_forty_mistakes_on_quick_moves_is_nothing_when_four_in_ten_moves_are_quick():
    """The coordinator's own case. The old card printed it with no word about the other moves."""
    assert "thinking.quick" not in ids(*spread(15, 305, 25, 455))[0]


@pytest.mark.parametrize("counts", [(16, 304, 24, 456),            # quick goes wrong exactly as often
                                    (10, 190, 32, 768),            # 5% against 4%: a gap, not a clear one
                                    (8, 392, 32, 368),             # quick is safer, as it is for most players
                                    (4, 16, 10, 370)])             # a wide gap on almost no moves
def test_quick_moves_are_not_blamed_without_a_clear_gap(counts):
    assert "thinking.quick" not in ids(*spread(*counts))[0]


def test_quick_moves_are_named_when_the_gap_is_clear_and_both_rates_are_given():
    games, rows = spread(30, 170, 30, 770)
    quick = next(f for f in j.gather_facts(games, rows, games)["facts"] if f["id"] == "thinking.quick")
    assert quick["text"] == ("When you play much faster than you usually do, about one move in 7 is a big mistake. "
                             "When you take your usual time, it is about one move in 27.")
    assert [(c["part"], c["whole"]) for c in quick["counts"]] == [(30, 200), (30, 800)]


def test_quick_moves_are_not_blamed_for_the_positions_they_were_played_in():
    """He plays fast in crowded positions, and those go wrong at any speed: 20% there, 4% elsewhere."""
    crowded, calm = {"fen_before": CROWDED}, {}
    moves = ([(True, i < 40, crowded) for i in range(200)] + [(False, i < 20, crowded) for i in range(100)]
             + [(False, i < 28, calm) for i in range(700)])
    games, rows = played(game(i, moves[i::50]) for i in range(50))
    assert 40 / 200 > 1.4 * 48 / 800                               # the bare rates would have said so
    assert "thinking.quick" not in ids(games, rows)[0]


@pytest.mark.parametrize("got_away, said", [(10, "strength"), (13, "noticed"), (22, "difficulty")])
def test_letting_them_off_is_a_question_until_it_is_more_than_other_players_do(got_away, said):
    """Players let off about four in ten, so thirteen of 26 is worth asking about and no more."""
    flags = [{"missed_opponent_blunder": i < got_away, "punished_opponent_blunder": i >= got_away} for i in range(26)]
    made = [game(i, [(False, False, flags[i] if k == 0 and i < 13 else flags[13 + i % 13] if k == 1 and i < 13 else {})
                     for k in range(10)]) for i in range(20)]
    games, rows = played(made)
    found = next(f for f in j.gather_facts(games, rows, games)["facts"] if f["id"] in (
        "thinking.lets_off", "thinking.punishes"))
    assert found["kind"] == said and ("most players" in found["text"]) is (said == "difficulty")


def test_the_commonest_thing_in_his_losses_is_not_one_thing_unless_it_is_well_clear(monkeypatch):
    from services import student_evidence as se

    topic = {}
    monkeypatch.setattr(se, "_ran_out_of_time", lambda g, mine: False)
    monkeypatch.setattr(se, "_turning_move", lambda mine, colour: 0)
    monkeypatch.setattr(se, "taken_piece", lambda a, b: None)
    monkeypatch.setattr(se, "_topic_of", lambda r: topic["of"][int(r["game_id"][1:])])
    games, rows = played(game(i, [(False, False, {})] * 10, result="0-1", termination="resign") for i in range(12))
    for named, said in ((["missed_tactic"] * 5 + ["king_safety"] * 4 + [None] * 3, "noticed"),
                        (["missed_tactic"] * 4 + [None] * 8, "noticed"),
                        (["missed_tactic"] * 2 + [None] * 10, None),
                        (["missed_tactic"] * 7 + ["king_safety"] * 2 + [None] * 3, "difficulty")):
        topic["of"] = named
        found = j.losses(games, rows)
        assert (found[0]["kind"] if found else None) == said, named
        assert said != "noticed" or "One thing" not in found[0]["headline"]


# --------------------------------------------------------------------------
# a harder position is not a weaker player
# --------------------------------------------------------------------------
COMPARES = ("than", "rest of the time", "usual", "because", "more often", "rattl", "settle", "careless", "overconfident")


def test_hard_positions_are_told_as_they_happened_and_never_as_a_reason():
    """Behind, short of time, right after a mistake, and in crowded positions: 1 in 4. Otherwise, 1 in 40.
    Everybody goes wrong more there. He is told what happened, shown one, and asked."""
    hard = [{"eval_before": -200}, {"time_left_seconds": 20}, {"fen_before": CROWDED}]
    made = []
    for n in range(50):
        moves, since = [], 9
        for i in range(24):
            extra = hard[(n + i) % 3] if i % 3 == 0 else {}
            bad = (n * 7 + i * 5) % 4 == 0 if extra or since <= 3 else (n * 11 + i * 13) % 40 == 0
            moves.append((False, bad, extra))
            since = 1 if bad else since + 1
        made.append(game(n, moves))
    games, rows = played(made)
    got = j.gather_facts(games, rows, games)
    cards = {c["key"]: c for c in got["cards"]}
    assert {"after_a_mistake", "short_clock", "complicated", "quiet"} <= set(cards)
    assert re.fullmatch(r"After a big mistake, your next move was sound \d+ of \d+ times\.",
                        cards["after_a_mistake"]["what_i_see"])
    for card in cards.values():
        said = f"{card['title']} {card['what_i_see']} {card['what_it_may_mean'] or ''}".lower()
        assert not any(w in said for w in COMPARES), said
        assert card["usual_part"] is None
        insight = j._as_insight(card)
        assert insight["kind"] == "noticed"          # never a difficulty, and never a strength either
        assert card["tone"] == "neutral"             # no share here is good or bad news
        # The coach asks when there is a move of his to look at, not when a share is low.
        asks, bad = card["what_it_may_mean"], [r for r in card["at"] if not r["good"]]
        assert (asks is not None) == bool(bad), card["key"]
        # The offer is now kept for the two cards most worth opening; the rest
        # say what they see and stop. Either way it never trails off.
        assert asks is None or asks.endswith((".", "?"))
    assert not any(f["kind"] == "difficulty" for f in got["facts"])


def test_the_whole_card_list_for_the_made_up_student():
    """Every card he gets, word for word, so a moved threshold cannot pass quietly.

    Every card is neutral, and that is the point of the list: 76 sound moves
    out of 108 after a mistake used to make this student's `after_a_mistake`
    card a "watch" one, 6 saved games out of 32 made `losing` a "good" one,
    and 7 wins out of 20 against lower-rated players made `weaker_opponents`
    a concern -- each off a cut-off nobody chose from anything. The counts are
    unchanged; only the verdict is gone. If a tone ever reappears here, the
    position-difficulty comparison has come back as a colour.
    """
    games, rows = student()
    cards = {c["key"]: c for c in je.situations(je.with_moves(games, rows), rows, games)}
    assert [(k, cards[k]["tone"], cards[k]["part"], cards[k]["whole"]) for k in sorted(cards)] == [
        ("after_a_mistake", "neutral", 76, 108),
        ("complicated", "neutral", 130, 151),
        ("familiar_openings", "neutral", 22, 56),
        ("losing", "neutral", 6, 32),
        ("quiet", "neutral", 329, 364),
        ("stronger_opponents", "neutral", 6, 20),
        ("weaker_opponents", "neutral", 7, 20),
        ("winning", "neutral", 23, 34),
    ]
    assert cards["after_a_mistake"]["what_i_see"] == "After a big mistake, your next move was sound 76 of 108 times."
    assert cards["winning"]["what_i_see"] == ("You were clearly ahead in 34 of your last 60 games and won 23 of "
                                              "the 34.")
    assert cards["losing"]["what_i_see"] == ("You were clearly behind in 32 of your last 60 games, and you still "
                                             "saved 6 of them.")
    assert cards["quiet"]["what_i_see"] == ("In quiet positions, with little to capture, 329 of your 364 moves were "
                                            "sound.")
    # A card carries a reading only where he has a move of his own to look at,
    # and it is a question, never a reason. Every card keeps its boards.
    for key, card in cards.items():
        assert (card["what_it_may_mean"] is not None) == any(not r["good"] for r in card["at"]), key
        assert card["at"], key
    assert cards["winning"]["what_it_may_mean"].startswith("I'm not sure why those got away")
    assert cards["losing"]["what_it_may_mean"] is None      # all six boards are games he saved


def test_every_situation_comes_with_one_of_his_own_games():
    _, got, page, _ = thought()
    assert {"winning", "losing", "after_a_mistake", "complicated", "quiet", "stronger_opponents",
            "weaker_opponents"} <= {c["key"] for c in got["cards"]}
    drawn = {c["key"]: c for c in page["situations"]}
    # Every card stays in its own section: none is lifted into The Player
    # Behind the Moves any more, because the colour that chose one is gone.
    moved = [i for i in insights(page) if i["id"].startswith("situation.")]
    assert not moved and len(drawn) == len(got["cards"])
    assert all(c["example"] for c in drawn.values())
    texts = [c["example"]["text"] for c in drawn.values()]
    assert len(set(texts)) == len(texts)


def test_what_is_said_about_a_situation_board_is_true_of_that_game():
    games, rows = student()
    by_id = {g["game_id"]: g for g in games}
    for card in je.situations(games, rows, games):
        for r in card["at"]:
            g, said = by_id[r["game_id"]], r["said"]
            assert "went on to win" not in said and "won it" not in said and "won this one" not in said or je.user_won(g)
            assert "saved a draw" not in said or je.user_outcome(g) == "draw"
            assert "got away" not in said or not je.user_won(g)
            assert "clearly ahead" not in said or je.standing(r) >= je.AHEAD
            assert "clearly behind" not in said or je.standing(r) <= je.BEHIND
            assert "sound move" not in said or r["cp_loss"] <= 20
            if "rated" in said:
                assert (je._gap(g) < 0) == ("above" in said)


def test_the_coach_asks_where_he_does_not_know():
    """The clock ran out twice in a game he was not losing. That is worth asking about, not a finding."""
    made = [game(i, [(False, False, {})] * 10, result="0-1", termination="timeout" if i < 2 else "checkmate")
            for i in range(12)]
    games, rows = played(made)
    flag = next(f for f in j.gather_facts(games, rows, games)["facts"] if f["id"] == "time.flag")
    assert flag["kind"] == "noticed" and flag["sure"] == "wondering" and flag["ask"]
    assert flag["may_mean"] == je.WONDER


def test_a_gap_that_could_be_luck_is_a_question():
    games, rows = spread(12, 188, 32, 768)                        # 6% against 4%
    quick = next(f for f in j.gather_facts(games, rows, games)["facts"] if f["id"] == "thinking.quick")
    assert quick["kind"] == "noticed" and quick["headline"].endswith("?") and quick["sure"] == "wondering"


def test_the_page_never_says_the_situation_is_why():
    _, got, page, brief = thought(noticed=j.noticed_habit(HABIT, SAFETY))
    for text in [c["what_i_see"] for c in got["cards"]] + jn.plain(brief)["paragraphs"]:
        for s in jn.sentences(text):
            assert jn._said_wrong(s, text, may_change=False, has_told=False) is None, s
    assert "thinking.not_hurry" not in {f["id"] for f in got["facts"]}
    assert not je.style([{"trait": "plays_on_when_lost", "sentence": "You keep playing when it has gone wrong."}], [])


def test_a_line_that_says_we_found_nothing_is_not_a_line():
    """behaviour_profile's answer when every trait is unremarkable. The brief
    (C3) names this sentence: a student must not be given a paragraph whose
    content is that we looked at him and found nothing."""
    from services.behaviour_profile import MIN_MOVES, MIN_TIMED_MOVES, build_profile

    # Every trait at the middle of its range is what makes behaviour_profile
    # emit it, so the sentence comes from there and not from a copy here.
    from services.behaviour_profile import CUTS

    middle = {k: (low + high) / 2 for k, (low, high) in CUTS.items()}
    lines = build_profile(middle, MIN_MOVES, MIN_TIMED_MOVES)["lines"]
    assert [l["trait"] for l in lines] == ["balanced"] and "stands out" in lines[0]["sentence"]
    assert not je.style(lines, [])
    kept = je.style(lines + [{"trait": "thinks_long", "sentence": "You take your time."}], [])
    assert kept and "stands out" not in kept[0]["text"]      # the real line still gets through


def meet(won, lost, gap):
    """Games against players rated `gap` below him."""
    return [{"game_id": f"x{gap}{i}", "result": "1-0" if (i < won) == (i % 2 == 0) else "0-1",
             "user_color": "white" if i % 2 == 0 else "black",
             "white_rating": 1200 if i % 2 == 0 else 1200 - gap, "black_rating": 1200 - gap if i % 2 == 0 else 1200}
            for i in range(won + lost)]


def test_results_against_stronger_and_weaker_players_are_just_results():
    cards = ids([], {}, meet(3, 7, -120) + meet(6, 4, 120))[1]
    assert cards["stronger_opponents"]["what_i_see"] == "You won 3 of the 10 games against players rated above you."
    assert cards["weaker_opponents"]["what_i_see"] == "You won 6 of the 10 games against players rated below you."
    assert all(c["what_it_may_mean"] is None and c["usual_part"] is None for c in cards.values())
    assert all(c["tone"] == "neutral" for c in cards.values())
    # Losing more of them than he wins is still just a result. Winning 4 of 10
    # against lower-rated players used to turn this card amber and ask him
    # about it -- with nothing to look at, because these results carry no
    # moves. A question with no board behind it is not a question.
    low = ids([], {}, meet(4, 6, 120))[1]["weaker_opponents"]
    assert low["tone"] == "neutral" and low["what_it_may_mean"] is None and not low["at"]
    assert "stronger_opponents" not in ids([], {}, meet(2, 2, -120))[1]


def test_a_queen_swap_made_while_winning_says_nothing_about_liking_it():
    """He swaps queens when he is ahead and wins those games. That is the lead, not the queens."""
    queens = "3qk3/8/8/8/8/8/8/3QK3 w - - 0 1"

    def one(n, off, ahead, won):
        extra = {"fen_before": CALM if off else queens, "eval_before": 400 if ahead else 0}
        return game(n, [(False, False, extra)] * 12, result="1-0" if won else "0-1", white_rating=1200, black_rating=1200)

    ahead = [one(i, True, True, i % 10 != 0) for i in range(20)] + [one(20 + i, False, False, i % 2) for i in range(20)]
    assert "preferences.queens" not in ids(*played(ahead))[0]
    level = [one(i, True, False, i % 10 != 0) for i in range(20)] + [one(20 + i, False, False, i % 4 == 0)
                                                                    for i in range(20)]
    assert "preferences.queens" in ids(*played(level))[0]


def test_known_and_new_openings_are_two_plain_facts():
    def one(n, fen, rating, won):
        g, rows = game(n, [(False, False, {"fen_before": fen})] * 12, result="1-0" if won else "0-1", white_rating=1200,
                       black_rating=rating)
        rows[0]["move_number"] = 5
        return g, rows

    def fen(n):
        return f"4k3/8/8/8/8/8/{'P' * (n % 8 + 1)}{7 - n % 8 or ''}/{n // 8 or ''}K{7 - n // 8 or ''} w - - 0 1"

    made = [one(i, CALM, 900, i % 5 != 0) for i in range(20)] + [one(20 + i, fen(i), 1300, i % 5 < 2) for i in range(20)]
    cards = ids(*played(made))[1]
    assert cards["familiar_openings"]["what_i_see"] == "You won 16 of the 20 games that started the way yours often do."
    assert cards["new_openings"]["what_i_see"] == "You won 8 of the 20 games that went somewhere new early on."
    assert cards["familiar_openings"]["tone"] == cards["new_openings"]["tone"] == "neutral"


# --------------------------------------------------------------------------
# every board is right
# --------------------------------------------------------------------------
def examples(page):
    return ([e for i in insights(page) for e in i["examples"]] + [e for s in page["strengths"] for e in s["examples"]]
            + [s["example"] for s in page["situations"] if s["example"]])


def test_every_board_shown_is_the_game_and_legal():
    _, _, page, _ = thought()
    shown = examples(page)
    assert len(shown) >= 5
    for e in shown:
        board = chess.Board(e["fen"])
        assert e["orientation"] == ("white" if board.turn else "black")
        assert e["better"] is None or chess.Move.from_uci(e["better"]["uci"]) in board.legal_moves
        move = chess.Move.from_uci(e["played"]["uci"])
        assert board.san(move) == e["played"]["san"]
        board.push(move)
        assert e["reply"] is None or chess.Move.from_uci(e["reply"]["uci"]) in board.legal_moves
        assert e["replay"][-1]["key"] and e["replay"][-1]["fen"] == board.fen()
        for a, b in zip(e["replay"], e["replay"][1:]):
            step = chess.Board(a["fen"])
            step.push_uci(b["uci"])
            assert step.fen() == b["fen"]


def test_every_loose_piece_in_sixty_games_really_loses_material():
    """Independent of the code: after the capture and the best recapture on that square he is down."""
    _, rows = student()
    claims = 0
    for r in (r for v in rows.values() for r in v):
        loose = je.loose_piece(r)
        if not loose:
            continue
        claims += 1
        board = chess.Board(r["fen_before"])
        mine = board.turn
        had = je._men(board, mine) - je._men(board, not mine)
        board.push_uci(r["move_uci"])
        board.push(loose[0])
        for m in list(board.legal_moves):
            after = board.copy()
            after.push(m)
            assert not after.is_checkmate()
        assert _settles(board, loose[0].to_square, mine) < had, (r["fen_before"], r["move_san"])
    assert claims >= 8


def _settles(board, square, mine):
    """His material once the captures on that square are over, each side free to stop."""
    best = je._men(board, mine) - je._men(board, not mine)
    pick = max if board.turn == mine else min
    for m in list(board.legal_moves):
        if m.to_square == square and board.is_capture(m):
            after = board.copy()
            after.push(m)
            best = pick(best, _settles(after, square, mine))
    return best


def row(fen, san, *, reply=None, loss=300, before=0):
    board = chess.Board(fen)
    move = board.parse_san(san)
    return {"game_id": "g", "move_number": board.fullmove_number, "fen_before": fen, "move_san": san,
            "move_uci": move.uci(), "cp_loss": loss, "eval_before": before, "color": "white" if board.turn else "black",
            "destination_safety_exact": {"eligible": True, "fires": True, "opponent_reply_uci": reply}}


def test_a_loose_piece_is_named():
    assert je.loose_piece(row("4k3/8/2p5/8/8/4N3/8/4K3 w - - 0 1", "Nd5", reply="c6d5"))[1] == (
        "After Nd5, your knight on d5 could be taken by the pawn.")


def test_taking_it_allows_mate_so_it_is_not_loose():
    back_rank = row("3r2k1/5ppp/8/8/8/8/3Q1PPP/4R1K1 w - - 0 1", "Qd5", reply="d8d5")
    assert je.loose_piece(back_rank) is None


def test_a_guarded_piece_is_not_loose_whatever_the_row_says():
    assert je.loose_piece(row("4k3/8/8/8/8/2n1NP2/8/4K3 w - - 0 1", "Ng4")) is None
    rook_for_knight = row("3rk3/8/8/8/8/4N3/4P3/3RK3 w - - 0 1", "Nd5", reply="d8d5")
    assert je.loose_piece(rook_for_knight) is None


def test_a_sacrifice_that_works_is_not_a_loose_piece():
    """Legal's mate: 5.Nxe5 leaves the queen to the bishop, and Bxd1 is mated."""
    from services.destination_safety_detector import derive_destination_safety_exact

    board = chess.Board()
    for san in "e4 e5 Nf3 d6 Bc4 Bg4 Nc3 h6".split():
        board.push_san(san)
    fact = derive_destination_safety_exact({"fen_before": board.fen(), "move_uci": "f3e5", "cp_loss": 0,
                                            "pv_after_played": ["Bxd1", "Bxf7+", "Ke7", "Nd5#"]})
    r = {**row(board.fen(), "Nxe5", loss=0, before=80), "destination_safety_exact": fact}
    assert je.loose_piece(r) is None
    # ... and a stored mark that said otherwise is not believed while he stands better.
    r["destination_safety_exact"] = {"eligible": True, "fires": True, "opponent_reply_uci": "d6e5"}
    assert je.loose_piece({**r, "eval_before": 200}) is None


def test_a_trade_is_never_called_a_piece_left_on_purpose():
    # Knight takes knight, pawn takes back: nobody left anything on purpose.
    swap = row("rnbqk2r/ppp3pp/8/3p4/4n3/2N5/PPP2PPP/R1BQK2R w KQkq - 0 8", "Nxe4", loss=0, before=250)
    assert je.left_on_purpose(swap) is None


def test_a_position_the_game_never_reached_has_no_replay():
    games, rows = student()
    r = dict(next(r for r in rows["g0"] if r["move_number"] == 10))
    assert je.replay_to(games[0]["pgn"], r)
    assert je.replay_to(games[2]["pgn"], r) == []
    assert je.example({**r, "move_uci": "a1h8"}, games[0]) is None


# --------------------------------------------------------------------------
# almost nothing to show
# --------------------------------------------------------------------------
def test_two_games_make_no_claims_about_him():
    _, got, page, brief = thought(2, objective=None, practice=None)
    assert page["player"] is None and page["situations"] == []
    assert [f["kind"] for f in got["facts"] if f["kind"] == "difficulty"] == []
    letter = jn.plain(brief)
    assert letter["paragraphs"][0].startswith("I've read 2 of your games so far, so I'm only just getting to know you.")
    assert len(letter["paragraphs"]) == 1          # the page itself says nothing is chosen yet


def test_the_plain_letter_is_a_letter_and_passes_the_same_checks():
    _, _, _, brief = thought()
    letter = jn.plain(brief)
    assert jn.numbers(" ".join(letter["paragraphs"])) == {60}
    for p in letter["paragraphs"]:
        for s in jn.sentences(p):
            assert jn._said_wrong(s, jn.known(brief) + " 60", may_change=False, has_told=False) is None, s


# --------------------------------------------------------------------------
# what we are working on is only ever the objective
# --------------------------------------------------------------------------
HABIT = {"habit": {"label": "Your king comes under attack and you play on somewhere else", "kind": "king_attack",
                   "quality_id": "gap:king_safety:king_attack", "practice_key": "king_safety",
                   "measured": {"games": 9, "window_games": 20}}}

GOOD = {"title": "You see what they get wrong", "paragraphs": [
    {"text": "What strikes me about you is how quickly you pounce when the other side slips. You look at their move, not "
             "only at your own plan. Plenty of players take years to get there, so hold on to it.",
     "from": ["thinking.punishes"]},
    {"text": "The puzzle for me is your own fast moves. A good many of your big mistakes come on those, and I wonder if "
             "the move simply feels obvious. Maybe the eye you turn on their moves goes to sleep for yours. The one I "
             "keep coming back to is Nxe4 on 8 December.",
     "from": ["thinking.quick", "moment.turning"]},
    {"text": "So here is what we are working on: keeping your pieces safe. In your next game I'd love to see you give "
             "each piece the same look before you let it go.", "from": []}],
    "cards": {"thinking.quick": {"may_mean": "Maybe you trust your first idea because it is so often right.",
                                 "other": "It might be that those games were fast for both of you."}}}


def test_where_the_habit_and_the_objective_differ_only_the_objective_is_worked_on():
    """Mohit's own account, 10 Dec: the coach file says king safety, the objective is missed tactics."""
    noticed = j.noticed_habit(HABIT, TACTICS)
    assert noticed.startswith("Something else you have noticed, and are NOT working on now: Your king comes under")
    _, _, _, brief = thought(objective=TACTICS, noticed=noticed)
    told = jn.told(brief)
    work = told.split("WORKING ON: ")[1]
    assert "king" not in work.lower() and brief["working_on"]["topic"] == "missed_tactic"
    assert "(NOTICED) Something else you have noticed" in told

    letter = copy.deepcopy(GOOD)
    letter["paragraphs"][2]["text"] = ("We are working on finding tactics. Next time, look at every check and every "
                                       "capture before you choose.")
    assert jn.violations(letter, brief) == []
    # Said as something noticed: fine. Said as a second thing to work on: sent back.
    noticing = copy.deepcopy(letter)
    noticing["paragraphs"][1] = {"text": "I have also noticed that your king sometimes comes under attack while you are "
                                         "busy on the other side of the board. The one I keep coming back to is Nxe4 "
                                         "on 8 December.", "from": ["noticed.habit", "moment.turning"]}
    assert jn.violations(noticing, brief) == []
    for second in ("We are working on your king's safety too.", "We'll also practise looking after your king.",
                   "Our focus is the attack on your king."):
        bad = copy.deepcopy(letter)
        bad["paragraphs"][1] = {"text": letter["paragraphs"][1]["text"] + " " + second, "from": ["thinking.quick"]}
        assert any("second thing" in v for v in jn.violations(bad, brief)), second
    # And the letter with no model names the objective alone.
    plain = " ".join(jn.plain(brief)["paragraphs"])
    assert "working on one thing" in plain and "your king" not in plain


def test_a_habit_that_is_the_objective_is_not_called_something_else():
    assert j.noticed_habit(HABIT, {"topic_key": "king_safety"}) is None
    assert j.noticed_habit(HABIT, None) is None
    assert j.noticed_habit(None, TACTICS) is None


def test_with_nothing_settled_the_letter_names_nothing():
    _, _, _, brief = thought(objective=None)
    assert any("nothing is settled" in v for v in jn.violations(GOOD, brief))


# --------------------------------------------------------------------------
# three things a letter owes the student (blind read, 2026-12-10)
# --------------------------------------------------------------------------
def test_the_thing_he_is_working_on_is_never_called_fine():
    """The worst sentence in the blind read.

    One letter told a student that keeping his pieces safe "was safe most of
    the time", resting on a two-game note that says of itself it is too early,
    while a thirty-game note said the same habit turned nine of his seventeen
    losses. The letter was arithmetically true and completely misleading.
    """
    _, _, _, brief = thought()
    for comfort in ("A piece you put where it could be taken was safe most of the time.",
                    "Keeping your pieces safe is mostly fine now.",
                    "Leaving a piece where it can be taken is not really a problem for you.",
                    "Your pieces are usually safe enough."):
        bad = copy.deepcopy(GOOD)
        bad["paragraphs"][1]["text"] = comfort
        assert any("is going well" in v for v in jn.violations(bad, brief)), comfort
    # Saying what happened in those games is still fine.
    fine = copy.deepcopy(GOOD)
    fine["paragraphs"][1]["text"] = ("You put a piece where it could be taken and it worked out, which is worth "
                                     "looking at.")
    assert not any("is going well" in v for v in jn.violations(fine, brief))


def test_a_sentence_that_says_the_focus_is_fine_is_the_only_thing_lost():
    _, _, _, brief = thought()
    bad = copy.deepcopy(GOOD)
    bad["paragraphs"][1]["text"] += " Keeping your pieces safe is mostly fine now."
    saved = jn._salvage(bad, brief)
    assert saved and "mostly fine" not in " ".join(saved["paragraphs"])
    assert "Nxe4 on 8 December" in " ".join(saved["paragraphs"])


def test_a_letter_that_would_fit_any_student_is_sent_back():
    """3 of 6 letters could be matched to their student, and the three that
    shared a focus could not be told apart at all."""
    _, _, _, brief = thought()
    assert any(n["id"].startswith("moment.") for n in brief["notes"])
    anyone = copy.deepcopy(GOOD)
    anyone["paragraphs"][1]["text"] = ("The puzzle for me is your own fast moves, and I wonder if the move simply "
                                       "feels obvious to you.")
    anyone["paragraphs"][1]["from"] = ["thinking.quick"]
    assert any("any student" in v for v in jn.violations(anyone, brief))
    assert jn.violations(GOOD, brief) == []           # GOOD names Nxe4 on 8 December


def test_the_clock_is_said_whenever_a_note_says_it():
    """Four of six students were losing games on time; no letter mentioned it."""
    _, _, _, brief = thought()
    brief = copy.deepcopy(brief)
    brief["notes"].append({"id": "time.flag", "kind": "noticed", "headline": "", "sure": "wondering",
                           "text": "In 2 of the games you lost, your time ran out while you were still all right "
                                   "on the board.",
                           "may_mean": None, "other": None, "card": False, "background": False, "new": False})
    assert any("their time ran out" in v for v in jn.violations(GOOD, brief))
    # A note that says they finish with time to spare is not owed a sentence:
    # requiring that one too crowded the letter out and sent five of six
    # students to the plain letter.
    spare = copy.deepcopy(brief)
    spare["notes"][-1] = {**spare["notes"][-1], "id": "time.unused",
                          "text": "You lost 29 games over the board, and in 28 of them you still had more than "
                                  "half your time left."}
    assert jn.violations(GOOD, spare) == []
    said = copy.deepcopy(GOOD)
    said["paragraphs"][1]["text"] += " Twice your time ran out while the board was still fine."
    said["paragraphs"][1]["from"].append("time.flag")
    assert jn.violations(said, brief) == []
    # And the letter with no model says it too.
    assert "time ran out" in " ".join(jn.plain(brief)["paragraphs"])


def test_only_the_two_cards_most_worth_opening_offer_to_look():
    """Photographed 2026-12-10: nine cards down the page all ended the same way."""
    games, rows = student(60)
    got = j.gather_facts(games, rows, games, objective=SAFETY)
    said = [str(c.get("what_it_may_mean") or "") for c in got["cards"]]
    asks = [c for c in got["cards"] if "look at one together" in str(c.get("what_it_may_mean") or "")]
    # There has to be something to cap, or this test proves nothing: the first
    # version of it read the wrong field and passed on an empty list.
    assert len(got["cards"]) > j.MOST_ASKS and any(said)
    assert 0 < len(asks) <= j.MOST_ASKS and all(c.get("at") for c in asks)
    assert all(len(s) > 20 for s in said if s)       # nothing left as a bare shrug


# --------------------------------------------------------------------------
# reading the letter before it is sent
# --------------------------------------------------------------------------
def test_a_good_letter_is_sent():
    _, _, _, brief = thought()
    assert jn.violations(GOOD, brief) == []
    assert jn.good_cards(GOOD, brief)["thinking.quick"].keys() == {"may_mean", "other"}


@pytest.mark.parametrize("sentence, complaint", [
    ("You did it in 22 of your games.", "22"),
    ("In one game you played Qh7 and it was lovely.", "Qh7"),
    ("Your Sicilian is in good shape.", "Sicilian"),
    ("You never look at their threats.", "always or never"),
    ("You are careless when you are ahead.", "label"),
    ("You are improving every week.", "changed"),
    ("You miss things because you rush.", "as if it were known"),
    ("That habit cost you several games.", "lost them games"),
    ("Your data shows something else.", "data"),
    ("I'm not calling it yet.", "calling it yet"),
    ("You told me you like attacking.", "told you"),
    ("I'll remind you next week.", ""),
    ("After a mistake you often make another.", "harder for everybody"),
    ("After a mistake, I think things may go wrong more often.", "harder for everybody"),
    ("One mistake seems to bring another.", "shaken"),
    ("Maybe you get rattled.", "shaken"),
    ("It goes wrong when you are behind.", "harder for everybody"),
    ("Maybe you struggle under pressure.", "harder for everybody"),
    ("I wonder if busy positions are the trouble.", "harder for everybody"),
    ("Maybe you relax when you are ahead.", "harder for everybody"),
    ("You are overconfident against weaker players.", "label"),
])
def test_what_the_letter_may_not_say(sentence, complaint):
    _, _, _, brief = thought()
    bad = copy.deepcopy(GOOD)
    bad["paragraphs"][1]["text"] += " " + sentence
    wrong = jn.violations(bad, brief)
    assert wrong and any(complaint in v for v in wrong), wrong


def test_who_his_rook_belongs_to_is_the_judges_to_decide():
    """The third-person check is the judge's now, because a pattern cannot tell
    the opponent's rook from the student. "His rook was loose" was being sent
    back as talking about the student."""
    _, _, _, brief = thought()
    for sentence in ("His rook was loose on the open file, and you saw it.",
                     "She had nowhere left to go.", "He plays well when he is calm."):
        bad = copy.deepcopy(GOOD)
        bad["paragraphs"][1]["text"] += " " + sentence
        assert jn.violations(bad, brief) == [], sentence
    assert "third person instead of to them" in jn.JUDGE and "his rook was loose" in jn.JUDGE


@pytest.mark.parametrize("sentence", [
    "After a mistake, your next move is usually a sound one.",
    "Even when you are behind, you keep looking for a chance.",
    "I'm not sure what happens when your time is short. Shall we look at one together?",
    "You have beaten several stronger players, and I like that.",
    "When the board gets busy, you mostly find your way.",
])
def test_what_the_letter_may_say_about_situations(sentence):
    _, _, _, brief = thought()
    fine = copy.deepcopy(GOOD)
    fine["paragraphs"][0]["text"] += " " + sentence
    assert jn.violations(fine, brief) == []


IDEA = {**TACTICS, "title": "Put your rooks on open files", "what_to_do": "Find the file with no pawns on it.",
        "teaching": {"kind": "next_idea", "principle": "Find the file with no pawns on it.", "lesson_status": "open"}}


def test_the_next_idea_is_never_called_a_problem():
    """P3: teaching.kind "next_idea" is the next thing to learn."""
    _, got, _, brief = thought(objective=IDEA)
    assert "WORKING ON (NEXT IDEA): Put your rooks on open files" in jn.told(brief)
    assert not any(f["topic"] == "missed_tactic" and f["kind"] != "strength" for f in got["facts"])
    plain = jn.plain(brief)["paragraphs"][-1]
    assert plain.startswith("The next thing I'd like to show you is: put your rooks on open files.")
    letter = copy.deepcopy(GOOD)
    letter["paragraphs"][2]["text"] = ("Next I'd love to show you what rooks do on open files. It is a lovely idea, and it "
                                       "suits the way you play.")
    assert jn.violations(letter, brief) == []
    for bad in ("Your rooks are a problem on open files.", "You often miss open files for your rooks.",
                "We are working on this because it goes wrong a lot, maybe."):
        spoiled = copy.deepcopy(letter)
        spoiled["paragraphs"][2]["text"] += " " + bad
        assert any("next idea" in v for v in jn.violations(spoiled, brief)), bad
    weakness = thought(objective={**IDEA, "teaching": {**IDEA["teaching"], "kind": "weakness"}})[3]
    assert "NEXT IDEA" not in jn.told(weakness) and j.words_key(weakness) != j.words_key(brief)


def test_a_moment_note_names_one_real_game_of_his():
    """The whole of "make it personal". `make_brief` hands the coach a note's
    words and nothing else, so a note about fast moves can only become a letter
    about fast moves -- true of him and of thousands of others. A note that says
    what happened on a named day in a named opening can only be about him.

    Every part of the sentence comes off the board or the game row: the date,
    the colour, the opening (lichess_openings_local, no network), the
    opponent's last move (from the PGN), the move he played, the result.
    """
    games, rows = student()
    found = {m["id"]: m for m in je.moments(je.with_moves(games, rows), rows, SAFETY)}
    assert set(found) == {"moment.turning", "moment.objective", "moment.good", "moment.comeback"}
    for id, note in found.items():
        said = note["text"]
        assert re.match(r"On \d+ \w+, as (?:White|Black)(?: in the .+?)?, you played \S+ at move \d+\.", said), said
        assert re.search(r"In the end (?:you won it|you lost it|it was drawn)\.$", said), said
        assert note["at"] and note["sure"] == "clear", id
    assert "They had just played" in found["moment.turning"]["text"]
    # One game each, and the one the loss turned on is a loss.
    assert found["moment.turning"]["text"].endswith("you lost it.")
    # One game is not a habit: never a difficulty (which owes another reading
    # and a question) and never a strength (which owes more than one game).
    assert {m["kind"] for m in found.values()} == {"noticed"}
    # "moments" is not one of je.DIMENSIONS, so these stay off the page and
    # exist for the coach's letter.
    assert {m["dimension"] for m in found.values()} == {"moments"}
    assert "moments" not in {k for k, _ in je.DIMENSIONS}
    _, _, page, _ = thought()
    assert not [i for i in insights(page) if i["id"].startswith("moment.")]
    # A new game must not buy a new letter.
    _, _, _, brief = thought()
    assert any(n["id"].startswith("moment.") for n in brief["notes"])
    moved = copy.deepcopy(brief)
    for n in moved["notes"]:
        if n["id"].startswith("moment."):
            n["text"] = "On 1 April, as Black, you played e5 at move 3. In the end you won it."
    assert j.words_key(moved) == j.words_key(brief)


def test_the_letter_is_told_which_notes_are_true_of_everyone():
    """Six of the eight notes in the average letter were the same for every
    student. They stay, they go last, and the coach is told."""
    _, got, _, brief = thought()
    ids = [n["id"] for n in brief["notes"]]
    background = [n["id"] for n in brief["notes"] if n.get("background")]
    assert background and ids[:len(ids) - len(background)] == [i for i in ids if i not in background]
    assert all(i.startswith("situation.") or i in ("preferences.style", "preferences.openings",
                                                   "strength.saved", "strength.took") for i in background)
    assert not brief["notes"][0].get("background")           # never led with
    assert "(BACKGROUND" in jn.told(brief) or ", BACKGROUND" in jn.told(brief)
    assert "never open with one" in jn.SYSTEM
    # `plain` opens on a real moment, not on a line that fits anyone.
    first = jn.plain(brief)["paragraphs"][0]
    assert "I've read 60 of your games" in first and re.search(r"On \d+ \w+, as (?:White|Black)", first)


DIAGNOSTIC = {"topic_key": "missed_tactic", "title": "Pins", "chosen_from": "diagnostic", "since": None,
              "what_to_do": "Look for a piece that cannot move without losing something behind it."}


@pytest.mark.parametrize("n", [0, 2, 9])
def test_a_focus_the_diagnostic_chose_is_the_next_idea_and_not_a_history(n):
    """C13, and smartchesscoach-93's active_objective on home-brain: a student
    with under ten analysed games can be given a focus the diagnostic picked.
    Nothing has gone wrong in his games under it, so the page must not say "we
    are working on this" -- there is no "we" and no history yet."""
    from services.progress_student import is_next_idea

    assert is_next_idea(DIAGNOSTIC)
    assert not is_next_idea({**DIAGNOSTIC, "since": datetime(2026, 12, 1, tzinfo=timezone.utc)})
    assert not is_next_idea(SAFETY)                 # an ordinary focus is untouched
    _, got, page, brief = thought(n=n, objective=DIAGNOSTIC, practice=None)
    assert "WORKING ON (NEXT IDEA): Pins." in jn.told(brief)
    assert jn.plain(brief)["paragraphs"][-1].startswith("The next thing I'd like to show you is: pins.")
    # Nothing counted against it, and no letter may call it a problem.
    assert not any(f["topic"] == "missed_tactic" and f["kind"] != "strength" for f in got["facts"])
    # A next-idea letter is still this student's letter: where there are games
    # behind it, it names one of them.
    mine = next((n for n in brief["notes"] if n["id"].startswith("moment.")), None)
    assert bool(mine) == (n >= j.FEW_GAMES)
    said = {"title": "Something new to look for", "paragraphs": [
        {"text": "I've only just started reading your games, so I won't pretend to know you yet. The next thing I'd "
                 "like to show you is pins, and I think you will enjoy them.", "from": []},
        {"text": "Look for a piece that cannot move without losing something behind it. Bring me a game once you "
                 "have tried it and we will look together.", "from": []}]}
    if mine:
        assert any("any student" in v for v in jn.violations(said, brief))
        said["paragraphs"][0]["text"] += f" I did see {_a_move_of(mine)}."
        said["paragraphs"][0]["from"] = [mine["id"]]
    assert jn.violations(said, brief) == []
    spoiled = copy.deepcopy(said)
    spoiled["paragraphs"][1]["text"] += " You get pins wrong a lot."
    assert any("next idea" in v for v in jn.violations(spoiled, brief))


def test_the_objectives_own_advice_counts_as_speaking_of_it():
    """A paragraph that gives the objective's advice without naming it rests on
    the objective, not on nothing."""
    _, _, _, brief = thought(objective=DIAGNOSTIC, practice=None)
    work = brief["working_on"]
    assert jn._speaks_of(work, "Look for a piece that cannot move without losing something behind it.")
    assert jn._speaks_of(work, "Pins are the idea.")
    assert not jn._speaks_of(work, "You take your time over the first few moves.")


def test_a_true_number_in_the_wrong_place_is_caught():
    _, _, _, brief = thought()
    ok, bad = copy.deepcopy(GOOD), copy.deepcopy(GOOD)
    ok["paragraphs"][1]["text"] += " It was one in 11."
    bad["paragraphs"][0]["text"] += " It was one in 11."          # the note it names says nothing like that
    assert jn.violations(ok, brief) == []
    assert any("11" in v for v in jn.violations(bad, brief))


def test_reading_the_notes_out_is_sent_back():
    _, _, _, brief = thought()
    read_out = {"title": "Where you are", "paragraphs": [
        {"text": n["text"], "from": [n["id"]]} for n in brief["notes"][:3]]}
    assert any("word for word" in v for v in jn.violations(read_out, brief))


def fake(*replies):
    asked = []

    async def llm(system, user, *, model, max_tokens):
        asked.append((system, user))
        reply = replies[min(len(asked), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply)

    llm.asked = asked
    return llm


def test_a_letter_is_written_and_then_judged():
    _, _, _, brief = thought()
    llm = fake(GOOD, {"wrong": []})
    out = asyncio.run(jn.write(brief, llm=llm))
    assert out["title"] == GOOD["title"] and len(out["paragraphs"]) == 3
    assert [s for s, _ in llm.asked] == [jn.SYSTEM, jn.JUDGE]


def test_what_the_judge_finds_is_put_right():
    _, _, _, brief = thought()
    first = GOOD["paragraphs"][0]["text"].split(". ")[1]
    llm = fake(GOOD, {"wrong": [{"sentence": first, "why": "no note says so"}]}, GOOD, {"wrong": []})
    assert asyncio.run(jn.write(brief, llm=llm))
    assert "no note says so" in llm.asked[2][1]


def test_one_bad_sentence_costs_that_sentence_and_not_the_letter():
    """The judge objects to the same sentence every time. The rest is sent."""
    _, _, _, brief = thought()
    spare = "Plenty of players take years to get there, so hold on to it."
    assert spare in GOOD["paragraphs"][0]["text"]
    complaint = {"wrong": [{"sentence": spare, "why": "no note says anything about years"}]}
    out = asyncio.run(jn.write(brief, llm=fake(*([GOOD, complaint] * jn.TRIES))))
    assert out and spare not in " ".join(out["paragraphs"])
    assert out["title"] == GOOD["title"] and len(out["paragraphs"]) == 3
    assert "how quickly you pounce when the other side slips" in out["paragraphs"][0]
    assert out["cards"] == {}                      # checked against a letter that no longer exists
    # What is left is held to the same bar as a first-try letter.
    assert jn.violations({"title": out["title"], "paragraphs": [{"text": t, "from": out["from"]}
                                                                for t in out["paragraphs"]]}, brief) == []


def test_a_sentence_that_points_back_goes_with_the_one_it_points_at():
    _, _, _, brief = thought()
    letter = copy.deepcopy(GOOD)
    letter["paragraphs"][1]["text"] = ("The puzzle for me is your own fast moves. A good many of your big mistakes "
                                       "come on those. That is what costs you most, I'd say.")
    complaint = {"wrong": [{"sentence": "A good many of your big mistakes come on those.", "why": "not in a note"}]}
    out = asyncio.run(jn.write(brief, llm=fake(letter, complaint, letter, complaint)))
    assert out is None or "That is what costs you" not in " ".join(out["paragraphs"])


def test_nothing_is_salvaged_when_no_single_sentence_is_the_problem():
    """Too long is not a sentence's fault, so the letter is not quietly trimmed to fit."""
    _, _, _, brief = thought()
    long = copy.deepcopy(GOOD)
    long["paragraphs"][0]["text"] += " " + ("I like the way you play. " * 40)
    assert any("words" in v for v in jn.violations(long, brief))
    assert asyncio.run(jn.write(brief, llm=fake(long, {"wrong": []}))) is None


def test_a_judge_who_paraphrases_is_still_heard():
    _, _, _, brief = thought()
    complaint = {"wrong": [{"sentence": "the bit about taking years", "why": "invented"}]}
    assert asyncio.run(jn.write(brief, llm=fake(GOOD, complaint, GOOD, complaint))) is None


@pytest.mark.parametrize("replies", [(RuntimeError("down"),), ({"title": "x"},), (GOOD, RuntimeError("down")),
                                     (GOOD, {"nonsense": 1})])
def test_a_letter_that_cannot_be_checked_is_not_sent(replies):
    _, _, _, brief = thought()
    assert asyncio.run(jn.write(brief, llm=fake(*replies))) is None


# --------------------------------------------------------------------------
# a small database
# --------------------------------------------------------------------------
def _get(doc, path):
    for part in path.split("."):
        doc = doc.get(part) if isinstance(doc, dict) else None
    return doc


def _fits(doc, query):
    for key, want in query.items():
        if key == "$or":
            if not any(_fits(doc, q) for q in want):
                return False
            continue
        have = _get(doc, key)
        if not isinstance(want, dict):
            if have != want:
                return False
            continue
        for op, value in want.items():
            ok = {"$ne": lambda: have != value, "$in": lambda: have in value,
                  "$lt": lambda: have is not None and have < value,
                  "$exists": lambda: (have is not None) == value}[op]()
            if not ok:
                return False
    return True


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *_):
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def __aiter__(self):
        for row in copy.deepcopy(self.rows):
            yield row

    async def to_list(self, n):
        return copy.deepcopy(self.rows[:n] if n else self.rows)


class Coll:
    def __init__(self, rows=()):
        self.rows = [copy.deepcopy(dict(r)) for r in rows]

    def find(self, query, _fields=None):
        return Cursor([r for r in self.rows if _fits(r, query)])

    async def find_one(self, query, _fields=None, sort=None):
        return copy.deepcopy(next((r for r in self.rows if _fits(r, query)), None))

    async def count_documents(self, query):
        return sum(_fits(r, query) for r in self.rows)

    def aggregate(self, _):
        return Cursor([])

    async def update_one(self, query, change, upsert=False):
        doc = next((r for r in self.rows if _fits(r, query)), None)
        made = type("R", (), {"modified_count": int(doc is not None)})
        if doc is None:
            if not upsert:
                return made
            doc = {}
            self.rows.append(doc)
            doc.update(change.get("$setOnInsert") or {})
        doc.update(copy.deepcopy(change.get("$set") or {}))
        for key in change.get("$unset") or {}:
            doc.pop(key, None)
        return made


class DB:
    def __init__(self, n=60, queue=()):
        from services import player_coach_file as pcf

        games, rows = student(n)
        self.games = Coll(games)
        self.move_observations = Coll({"user_id": "u1", **r} for v in rows.values() for r in v)
        self.reflection_sessions, self.analysis_queue, self.game_analyses = Coll(), Coll(queue), Coll()
        self.users = Coll([{"user_id": "u1"}])
        self.player_coach_files = Coll([{"user_id": "u1", "schema_version": pcf.SCHEMA_VERSION, **HABIT}])

    def __getitem__(self, name):
        return getattr(self, name)

    @property
    def kept(self):
        return self.player_coach_files.rows[0].get("journey")


def base(read=60, being_read=0, objective=SAFETY, development=None):
    return {"games": {"imported": read + being_read, "read": read, "being_read": being_read}, "objective": objective,
            "practice": PRACTICE if objective else None, "change": None, "strengths": LEVEL if read > 2 else [], "development": development}


@pytest.fixture(autouse=True)
def _fresh():
    j._running.clear()
    j._tried.clear()


# --------------------------------------------------------------------------
# keeping the letter, and knowing when to write another
# --------------------------------------------------------------------------
def test_the_letter_is_written_once_and_a_visit_reads_it():
    async def go():
        db, llm = DB(), fake(GOOD, {"wrong": []})
        await j.refresh(db, "u1", base(), llm=llm)
        first = await j.for_page(db, "u1", base())
        again = await j.for_page(db, "u1", base())
        return db, llm, first, again

    db, llm, first, again = asyncio.run(go())
    assert first["note"]["status"] == "coach" and first["note"]["updating"] is False
    assert first["note"]["id"] == again["note"]["id"] and len(llm.asked) == 2
    assert first["note"]["links"][0]["href"].startswith("/game/")
    assert "brief" not in db.kept and "journey_claim" not in db.player_coach_files.rows[0]
    shown = next(i for i in insights(first) if i["id"] == "thinking.quick")
    assert shown["what_it_may_mean"] == GOOD["cards"]["thinking.quick"]["may_mean"]


def test_a_game_still_being_read_keeps_the_letter():
    async def go():
        db = DB()
        await j.refresh(db, "u1", base(), llm=fake(GOOD, {"wrong": []}))
        return await j.for_page(db, "u1", base(being_read=1))

    out = asyncio.run(go())
    assert out["note"]["status"] == "coach" and out["player"] and out["note"]["updating"] is False


def test_when_the_games_cannot_be_read_the_last_letter_still_shows():
    async def go():
        db = DB()
        await j.refresh(db, "u1", base(), llm=fake(GOOD, {"wrong": []}))
        return await j.for_page(db, "u1", {**base(), "games": None})

    assert asyncio.run(go())["note"]["status"] == "coach"


def test_a_first_visit_shows_a_plain_letter_and_the_cards(monkeypatch):
    # The five-second budget is the product's, not this test's: building these
    # sixty fixture games takes about 4.2s here, so on a loaded machine the
    # test was failing as a stopwatch race and saying nothing about the page.
    monkeypatch.setattr(j, "FIRST_LOOK_S", 120.0)
    monkeypatch.setattr(j, "_start", lambda *a: True)
    out = asyncio.run(j.for_page(DB(), "u1", base()))
    assert out["note"]["status"] == "plain" and out["note"]["updating"] is True and out["player"] and out["charts"]


def test_two_games_never_cost_an_ai_call():
    async def go():
        db, llm = DB(2), fake(RuntimeError("should not be called"))
        await j.refresh(db, "u1", base(2, objective=None), llm=llm)
        return db.kept, llm.asked

    kept, asked = asyncio.run(go())
    assert asked == [] and kept["note"]["status"] == "plain" and kept["player"] is None


def test_no_games_is_an_empty_page():
    assert asyncio.run(j.for_page(DB(0), "u1", base(0))) == j.EMPTY


def test_the_ai_failing_leaves_the_last_good_letter_and_tries_again_later():
    async def go():
        db = DB()
        await j.refresh(db, "u1", base(), llm=fake(GOOD, {"wrong": []}))
        was = db.kept["note"]["id"]
        await j.refresh(db, "u1", base(objective=TACTICS), llm=fake(RuntimeError("down")))
        return was, db.kept

    was, kept = asyncio.run(go())
    assert kept["note"]["id"] == was and kept["retry_note_after"]


def test_the_same_evidence_does_not_cost_another_letter():
    async def go():
        db, llm = DB(), fake(GOOD, {"wrong": []})
        await j.refresh(db, "u1", base(), llm=llm)
        await j.refresh(db, "u1", base(61), llm=llm)         # one more game, and nothing new to say
        return llm.asked

    assert len(asyncio.run(go())) == 2


def test_something_new_to_say_does():
    _, _, _, brief = thought()
    saved = {"note": {"status": "coach", "paragraphs": ["Fine."]}, "words_key": j.words_key(brief), "letter_games": 60}
    assert not j.needs_a_letter(saved, brief, 60) and not j.needs_a_letter(saved, brief, 64)
    assert j.needs_a_letter(saved, brief, 65)
    _, _, _, other = thought(objective=TACTICS)
    assert j.needs_a_letter(saved, other, 60)
    stale = {**saved, "note": {"status": "coach", "paragraphs": ["It was one in 13."]}}
    assert j.needs_a_letter(stale, brief, 60)


def test_what_he_told_us_under_a_game_review_reaches_the_coach():
    """The real stored shape, read off production on 10 Dec 2026: a
    `game_review_event` with no surface, the question in `prompt.question`,
    the labels in `prompt.options`, the answer at
    `response.selected_option_id`. Nobody has ever answered on the Progress
    page itself (0 documents with surface "journey"), so this is the only
    place a student's own words come from."""
    db = DB()
    db.reflection_sessions.rows.extend([
        {"user_id": "u1", "reflection_kind": "game_review_event", "updated_at": "2026-09-01T19:31:56",
         "game_id": "g1", "prompt": {"event_id": "e1", "question": "What were you thinking before this move?",
                                     "options": [{"id": "thought_piece_safe", "label": "I thought my piece was safe"},
                                                 {"id": "not_sure", "label": "Not sure what to do"}]},
         "response": {"selected_option_id": "thought_piece_safe"}},
        {"user_id": "u1", "reflection_kind": "game_review_event", "updated_at": "2026-08-30T10:00:00",
         "game_id": "g2", "prompt": {"event_id": "e2", "question": "What were you thinking before this move?",
                                     "options": [{"id": "not_sure", "label": "Not sure what to do"}]},
         "response": {"selected_option_id": "not_sure"}},
        # No prompt and no response: nothing to quote, so nothing is invented.
        {"user_id": "u1", "reflection_kind": "coaching_conversation", "updated_at": "2026-09-02T10:00:00"},
    ])
    said = asyncio.run(j._told(db, "u1"))
    assert [s["insight"] for s in said] == ["said.e1", "said.e2"]        # newest first
    assert said[0]["said"] == "I thought my piece was safe"
    assert said[1]["said"] == "Not sure what to do (they were not sure)"
    assert all(s["question"] == "What were you thinking before this move?" for s in said)
    assert all("answer" in s for s in said)              # the page's own shape, so draw() can read it
    _, _, _, brief = thought(answers=said)
    told = [n for n in brief["notes"] if n["id"].startswith("told.")]
    assert len(told) == 2 and "I thought my piece was safe" in told[0]["text"]
    assert "told you" in jn._KIND["told"].lower() and "TOLD YOU" in jn.told(brief)


def test_a_reading_goes_when_the_words_it_was_written_for_change():
    """The model's reading of a card is kept across refreshes while the counts
    underneath move. It belongs to the words it was written for."""
    player = {"dimensions": [{"key": "thinking", "insights": [
        {"id": "thinking.quick", "what_i_see": "One move in 6 is a big mistake.",
         "what_it_may_mean": None, "other_reading": None}]}]}
    cards = {"thinking.quick": {"may_mean": "Maybe the move simply feels obvious.", "other": "Or they were quick games."}}
    heard = {"thinking.quick": "One move in 6 is a big mistake."}
    kept = copy.deepcopy(player)
    j._with_readings(kept, cards, heard)
    assert kept["dimensions"][0]["insights"][0]["what_it_may_mean"].startswith("Maybe the move")
    moved = copy.deepcopy(player)
    moved["dimensions"][0]["insights"][0]["what_i_see"] = "One move in 9 is a big mistake."
    j._with_readings(moved, cards, heard)
    assert moved["dimensions"][0]["insights"][0]["what_it_may_mean"] is None
    assert moved["dimensions"][0]["insights"][0]["other_reading"] is None


def test_a_count_moving_by_one_is_nothing_new():
    _, _, _, brief = thought()
    moved = copy.deepcopy(brief)
    counted = next(n for n in moved["notes"] if n["id"] == "thinking.quick")   # the note with the count in it
    counted["text"] = counted["text"].replace("11", "12")
    assert moved != brief
    assert j.words_key(brief) == j.words_key(moved)


# --------------------------------------------------------------------------
# a game has been read (Game Review calls this)
# --------------------------------------------------------------------------
def test_fifteen_games_at_once_cost_one_letter(monkeypatch):
    llm = fake(GOOD, {"wrong": []})
    real = j.refresh

    async def refresh(db, user_id):
        return await real(db, user_id, base(), llm=llm)

    async def go():
        db = DB(queue=[{"user_id": "u1", "status": "processing"}])
        db.player_coach_files.rows[0]["journey"] = {"version": j.VERSION}
        for _ in range(15):
            await j.mark_due(db, "u1")
        later = datetime.now(timezone.utc) + timedelta(minutes=3)
        soon = await j.refresh_due(db)                        # too soon
        busy = await j.refresh_due(db, later)                 # games still waiting
        db.analysis_queue.rows.clear()
        done = await j.refresh_due(db, later)
        again = await j.refresh_due(db, later)
        return soon, busy, done, again

    monkeypatch.setattr(j, "refresh", refresh)
    assert asyncio.run(go()) == (0, 0, 1, 0)
    assert len(llm.asked) == 2                               # one letter: written, then judged


def test_marking_never_raises_and_asks_nothing_of_a_student_who_never_came():
    class Broken:
        def __getitem__(self, _):
            raise RuntimeError("down")

    j.mark_due_sync(Broken(), "u1")
    asyncio.run(j.mark_due(Broken(), "u1"))
    db = DB()
    asyncio.run(j.mark_due(db, "u1"))
    assert "journey_due" not in db.player_coach_files.rows[0]


def test_two_processes_do_not_both_write():
    async def go():
        db, llm = DB(), fake(GOOD, {"wrong": []})
        db.player_coach_files.rows[0]["journey_claim"] = datetime.now(timezone.utc)
        await j.refresh(db, "u1", base(), llm=llm)
        return llm.asked

    assert asyncio.run(go()) == []


# --------------------------------------------------------------------------
# he answers
# --------------------------------------------------------------------------
def test_an_answer_is_kept_where_every_coach_looks_and_comes_back():
    async def go():
        db = DB()
        await j.refresh(db, "u1", base(), llm=fake(GOOD, {"wrong": []}))
        kept = await j.answer(db, "u1", "thinking.quick", "yes")
        again = await j.answer(db, "u1", "thinking.quick", "yes")
        wrong = await j.answer(db, "u1", "thinking.quick", "maybe"), await j.answer(db, "u1", "nothing", "yes")
        return db, kept, again, wrong, await j._answers(db, "u1")

    from services.coaching_conversation_runtime import REFLECTION_KIND

    db, kept, again, wrong, answers = asyncio.run(go())
    assert kept["saved"] and again["saved"] and wrong == (None, None)
    assert len(db.reflection_sessions.rows) == 1
    stored = db.reflection_sessions.rows[0]
    assert stored["reflection_kind"] == REFLECTION_KIND and stored["coaching"]["student_option"] == "I was rushing"
    _, _, _, brief = thought(answers=answers)
    assert "They said: \"I was rushing\"" in jn.told(brief)


def test_what_the_student_types_is_kept_in_their_own_words():
    """The story ends on a question with a box, not a set of buttons."""
    async def go():
        db = DB()
        kept = await j.said_back(db, "u1", "story.moved_it", "What were you thinking?",
                                 "  I just\n moved it somewhere safe.  ")
        again = await j.said_back(db, "u1", "story.moved_it", "What were you thinking?", "Same again.")
        return db, kept, again

    from services.coaching_conversation_runtime import REFLECTION_KIND

    db, kept, again = asyncio.run(go())
    assert kept["saved"] and again["saved"]
    assert len(db.reflection_sessions.rows) == 1          # the same question, answered twice
    stored = db.reflection_sessions.rows[0]
    assert stored["reflection_kind"] == REFLECTION_KIND and stored["surface"] == j.SURFACE
    assert stored["coaching"]["input_mode"] == "typed"
    assert stored["answer"] == "Same again." and stored["coaching"]["student_option"] == "Same again."
    # No option key is needed, and nothing is graded: a typed answer is kept as said.
    assert stored["question"] == "What were you thinking?"


def test_an_empty_answer_is_not_kept():
    async def go():
        return await j.said_back(DB(), "u1", "story.moved_it", "q", "   \n  ")

    with pytest.raises(ValueError):
        asyncio.run(go())


def test_asking_to_look_together_opens_the_game():
    async def go():
        db = DB()
        await j.refresh(db, "u1", base(), llm=fake(GOOD, {"wrong": []}))
        return await j.answer(db, "u1", "thinking.quick", "unsure")

    out = asyncio.run(go())
    assert out["href"].startswith("/game/") and out["thanks"] == "Let's look at one together."


# --------------------------------------------------------------------------
# charts
# --------------------------------------------------------------------------
def test_the_two_bars_never_share_a_game():
    games, got, _, _ = thought()
    assert got["charts"]
    for chart in got["charts"]:
        assert sum(b["games"] for b in chart["bars"]) == len(games)
        assert all(0 <= b["part"] <= b["whole"] for b in chart["bars"])


# --------------------------------------------------------------------------
# following what he is learning (journey_development), and one name per objective
# --------------------------------------------------------------------------
def learning(**kind):
    return {"objectives": [{"state": "earlier"}, {"state": "current", "evidence": [
        {"key": "with_help", "state": "shown", "text": "With a hand from me, you got there twice.", **kind},
        {"key": "alone", "state": "nothing_yet", "text": "We have not set you one of these on your own yet."}]}]}


def test_what_he_has_learned_reaches_the_letter_and_what_he_has_not_does_not():
    _, _, _, brief = thought(development=learning())
    assert [n["text"] for n in brief["notes"] if n["id"].startswith("work.")] == [
        "With a hand from me, you got there twice."]


def test_a_new_kind_of_evidence_is_worth_a_letter_and_one_more_of_the_same_is_not():
    _, _, _, none = thought()
    _, _, _, twice = thought(development=learning())
    _, _, _, thrice = thought(development=learning(text="With a hand from me, you got there 3 times."))
    assert j.words_key(none) != j.words_key(twice) == j.words_key(thrice)


def test_an_objective_has_one_name_on_every_page():
    from services import progress_student as ps
    from services.coaching_objective import OBJECTIVE_TITLES

    for topic, title in OBJECTIVE_TITLES.items():
        assert ps.title_for({"topic_key": topic}) == title
    assert not set(ps._OTHER_TITLES) & set(OBJECTIVE_TITLES)


def test_a_lesson_he_never_saw_is_not_one_he_opened():
    from services import progress_student as ps

    class Db:
        training_solve_attempts, plan_activity = Coll(), Coll()
        learning_sessions = Coll([
            {"user_id": "u1", "skill_id": "piece_safety", "status": "shadow", "rollout_mode": "shadow",
             "events": [{"attempt": {"correct": True}}]},
            {"user_id": "u1", "skill_id": "piece_safety", "status": "completed", "rollout_mode": "visible"}])

    out = asyncio.run(ps._practice(Db(), "u1", "piece_safety"))
    assert out == {"studied": 1, "tried": 0, "found_with_help": 0, "found_alone": 0}


def test_the_day_of_a_game_is_not_a_count_however_it_is_written():
    """Asked to name the day, the model writes "Dec 9" as readily as
    "9 December", and the 9 came back as a count the notes do not say."""
    for said in ("On Dec 9, after they played Ne5, you played Qg3.",
                 "On 9 December you played Qg3.", "On December 9 you played Qg3.",
                 "On Dec. 9 you played Qg3.", "You played Nxe5 at move 13."):
        assert jn.numbers(said) == set(), said
    assert jn.numbers("One move in 13 is a big mistake.") == {13}


def test_naming_the_day_counts_however_the_letter_spells_it():
    _, _, _, brief = thought()
    moment = next(n for n in brief["notes"] if n["id"] == "moment.turning")
    day = jn._DATE_RX.search(moment["text"]).group(0)
    number, month = day.split()
    for spelling in (day, f"{month} {number}", f"{month[:3]} {number}"):
        said = copy.deepcopy(GOOD)
        said["paragraphs"][1]["text"] = f"The one I keep coming back to is the game on {spelling}."
        assert not any("any student" in v for v in jn.violations(said, brief)), spelling
