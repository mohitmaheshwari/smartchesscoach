"""The Home dashboard (chessguru_tasks/HOME_AND_MY_COACH/scope.md, piece 5).

Home 1 as a dashboard: the greeting, rating and goal, today's coaching, and
the way into My Coach, where the talk lives. It reads Home 3's answer
(home_three.page) under its own surface name and does not show the talk, so
coach memory does not record the talk as presented here. Two folded extras
are added, both read-only:

  clock_advice  Home 1's signed "what to play" line, word for word
                (docs/home_behaviour_and_clock_scope.md), only for a clock
                the student still plays: one of their newest 10 games.
                Home 1's behaviour line stays off (3f309e9fa).
  watchlist     the game topics coach memory is watching (its WEEK
                contract), each with what this week's games showed. The
                same rules as Home 3's week line, so the two never disagree.

  reading       the coach's reading of his whole games (coach_reading.py),
                behind COACH_READING_CARD: when a checked reading is stored,
                the coach card speaks its words, and its teaching moment is
                a position he answers on the board (POST /reading/answer).

No new store. A new route beside /home; /home is not touched.
"""
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from services import home_three

logger = logging.getLogger(__name__)

SURFACE = "home_dashboard"


async def page(db, user: Mapping[str, Any], tz: Optional[str], store: bool = True) -> Dict[str, Any]:
    user_id = str(user.get("user_id"))
    out = await home_three.page(db, user, tz, store=store, surface=SURFACE, present_talk=False)
    # The talk lives on My Coach. Not sent, so nothing here can show it
    # without it being recorded as presented.
    out.pop("conversation", None)
    out["clock_advice"] = await clock_line(db, user_id)
    out["watchlist"] = await watchlist(db, user_id)
    out["coach"] = coach_reading(await _lead(db, user_id), out["watchlist"])
    read = await whole_game_reading(db, user_id)
    if read:
        out["coach"] = coach_from_reading(read, out["coach"])
        out["reading"] = reading_view(read)
    return out


# --------------------------------------------------------------------------
# The coach's reading: the top of the page (Mohit's mockup, 22 Dec)
# --------------------------------------------------------------------------
# One answer for "what are we working on": the week's lead objective, the same
# one the day card's steps come from (daily_plan.objective_task). The strip's
# "working on" is the coach file's plan step, a second source that can name
# something else, so this page does not show it.
FOCUS_STATUS = {"seen": "Working on it", "suspected": "Checking"}


async def _lead(db, user_id: str) -> Optional[Dict[str, Any]]:
    """The week's lead, read only (write=False: a page that shows the lead
    does not move it). None when unread."""
    try:
        from services.coaching_objective import lead_objective

        return await lead_objective(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_dashboard: lead unread (%s)", str(exc)[:160])
        return None


def _sentence(text: Any) -> str:
    words = " ".join(str(text or "").split())
    if words and words[-1] not in ".!?":
        words += "."
    return words


def headline_of(title: str) -> str:
    """"Let's work on keeping your pieces safe." for a title that reads as an
    activity ("Keeping ..."); any other title is said as it is."""
    first = title.split(" ", 1)[0]
    if first.lower().endswith("ing"):
        return f"Let{chr(8217)}s work on {title[:1].lower()}{title[1:]}."
    return _sentence(title)


def coach_reading(lead: Optional[Mapping[str, Any]],
                  watched: Sequence[Mapping[str, Any]] = ()) -> Optional[Dict[str, Any]]:
    """The coach's message and the focus card, from the lead objective only.

    headline  the lead, said as what we work on
    body      why the practice is what it is: what he told the coach about
              how it goes wrong (METHOD_REASONS), else the coach's own why,
              else what to do. Words the objective already carries; nothing
              new is claimed here.
    focus     title, status words, and the watchlist's evidence line for the
              same topic (what this week's games showed), else what to do.
    None without a lead with a title."""
    from services import coaching_relationship as cr
    from services.coaching_objective import METHOD_REASONS, METHOD_REASONS_READY

    title = " ".join(str((lead or {}).get("title") or "").split())
    if not title:
        return None
    act = lead.get("activity") or {}
    method = act.get("method")
    reasons = METHOD_REASONS_READY if act.get("kind") == "clock_practice" else METHOD_REASONS
    what_to_do = _sentence(lead.get("what_to_do"))
    body = _sentence(reasons.get(method) or lead.get("why")) or what_to_do
    seen = next((w for w in watched or ()
                 if cr.same_topic(w.get("key"), lead.get("topic_key"))), None)
    line = (seen or {}).get("line") or (what_to_do if what_to_do != body else "")
    return {
        "headline": headline_of(title),
        "body": body or None,
        "focus": {"title": title, "status": FOCUS_STATUS.get(lead.get("status") or "seen"),
                  "line": line or None},
    }


# --------------------------------------------------------------------------
# Before your next game: which clock to play
# --------------------------------------------------------------------------
RECENT_CLOCK_GAMES = 10   # "a time control he really plays now" (coordinator, 14 Dec)


def recent_clocks(rows: Sequence[Mapping[str, Any]], most: int = RECENT_CLOCK_GAMES) -> set:
    """The clocks of the newest `most` games, as play_advice names them.
    `rows` are play_advice.clock_rows: analysed, unanalysed and skipped games."""
    from services.coaching_relationship import _when
    from services.play_advice import clock_name

    dated = [(r, _when(r.get("at"))) for r in rows]
    dated = sorted((x for x in dated if x[1]), key=lambda x: x[1], reverse=True)[:most]
    return {clock_name(*r["clock"]) for r, _ in dated}


def clock_for_now(advice: Optional[Mapping[str, Any]], recent: set) -> Optional[Dict[str, Any]]:
    """The advice as Home 1 says it, only when a clock it names is one of
    the newest games' clocks: advice about a clock they left is not advice."""
    if not advice or not advice.get("headline"):
        return None
    if not any(c in recent for c in advice.get("clocks") or []):
        return None
    return {"headline": advice["headline"], "detail": advice.get("detail")}


async def clock_line(db, user_id: str) -> Optional[Dict[str, Any]]:
    from services import play_advice as pa
    from services import player_coach_file as pcf

    try:
        advice = (await pcf.home_lines(db, user_id)).get("clock_advice")
        if not advice:
            return None
        games = await db.games.find({"user_id": user_id}, {"_id": 0, **{k: 1 for k in (
            "game_id", "pgn", "result", "user_color", "game_outcome", "termination",
            "played_at_utc", "is_analyzed")}}).sort("played_at_utc", -1) \
            .limit(RECENT_CLOCK_GAMES).to_list(None)
        skipped = await db.skipped_game_records.find({"user_id": user_id}, pcf._SKIPPED_FIELDS) \
            .sort("played_at_utc", -1).limit(RECENT_CLOCK_GAMES).to_list(None)
        return clock_for_now(advice, recent_clocks(pa.clock_rows(games, skipped)))
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_dashboard: clock line unread (%s)", str(exc)[:160])
        return None


# --------------------------------------------------------------------------
# The watchlist: what the coach is watching, and what the games showed
# --------------------------------------------------------------------------
# What this week's own games showed, in words (brief section 33: connect the
# watchlist to new evidence, never only "the coach is watching"). No numbers.
WATCH_WORDS = {
    "applied": "Going better in your games this week.",
    "repeated": "It came back in your games this week.",
    "mixed": "Kept in some of this week's games, missed in others.",
    "no_chance": "It did not come up in this week's games.",
    "too_early": "It came up in this week's games. Too early to tell.",
    None: "No new games of yours read for it this week.",
}


def watch_words(item: Mapping[str, Any], verdict: Optional[str]) -> str:
    """The evidence line for one watched topic. "Going better" and "came
    back" only when carry_verdict says so; below its rules, "too early"."""
    if verdict in ("applied", "repeated"):
        return WATCH_WORDS[verdict]
    shown = item.get("games_showed") if item.get("this_week") else None
    if shown in ("applied", "repeated"):
        return WATCH_WORDS["too_early"]
    return WATCH_WORDS.get(shown, WATCH_WORDS[None])


async def watchlist(db, user_id: str, now: Optional[datetime] = None) -> List[Dict[str, str]]:
    """The game topics on coach memory's watchlist (not postponed, not
    lessons), in its own order, each with its evidence line. [] when
    nothing is watched or memory is unread."""
    from services import coaching_relationship as cr

    now = now or datetime.now(timezone.utc)
    try:
        topics = await cr.read_topics(db, user_id)
        out = []
        for item in cr.week_carry(topics, now).get("carry") or []:
            if item.get("part") != "fix" or item.get("postponed"):
                continue
            title = home_three.carry_title(item.get("key"))
            if not title:
                continue
            verdict = await home_three.carry_verdict(db, user_id, item, topics, now)
            # `shows`: carry_verdict's own word, only when it passed its rules
            # ("applied" / "repeated"), so "Since we last met" can say "going
            # better" only where the week line would.
            out.append({"key": str(item["key"]), "title": title, "line": watch_words(item, verdict),
                        "shows": verdict if verdict in ("applied", "repeated") else None})
        return out
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_dashboard: watchlist unread (%s)", str(exc)[:160])
        return []


# --------------------------------------------------------------------------
# The coach's reading of his whole games (coach_reading.py), behind a switch
# --------------------------------------------------------------------------
# The vision brief (COACH_KNOWS_THE_PERSON.md): "Home as the conversation, led
# by the reading." The reading is written once per new batch of games by a
# model that read about ten whole games, and every fact in it was checked
# against the move rows before it was stored. This page only READS it: a page
# load never calls a model.
#
# COACH_READING_CARD: "" or "0" off (the default), "1" or "*" every student,
# else a comma list of user ids.
READING_ENV = "COACH_READING_CARD"


def reading_card_on(user_id: str) -> bool:
    raw = os.environ.get(READING_ENV, "").strip()
    if raw in ("", "0"):
        return False
    if raw in ("1", "*"):
        return True
    return str(user_id) in {x.strip() for x in raw.split(",") if x.strip()}


async def whole_game_reading(db, user_id: str) -> Optional[Dict[str, Any]]:
    """coach_reading_for, when the switch is on for him. None otherwise, and
    None when there is no stored reading with a resolved moment and a talk."""
    if not reading_card_on(user_id):
        return None
    try:
        from services.coach_reading import coach_reading_for

        return await coach_reading_for(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("home_dashboard: reading unread (%s)", str(exc)[:160])
        return None


def _lines(value: Any) -> List[str]:
    if isinstance(value, str):
        value = [value]
    return [" ".join(str(x).split()) for x in (value or []) if str(x or "").strip()]


def coach_from_reading(read: Mapping[str, Any],
                       coach: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The coach card in the reading's own words: the talk's first sentence
    as the headline, the rest as the body. The focus card stays the lead's,
    which the reading proposed through write_objective (coach_reading.
    lead_from_reading). Without a sentence to say, the card is unchanged."""
    said = _lines((read.get("talk") or {}).get("say"))
    if not said:
        return dict(coach) if coach else None
    return {"headline": said[0], "body": " ".join(said[1:]) or None,
            "focus": (coach or {}).get("focus"), "source": "reading"}


def reading_view(read: Mapping[str, Any]) -> Dict[str, Any]:
    """What the page shows before he moves: the board, the line under it, the
    question, and the letter (folded). What the coach says AFTER he moves
    comes from POST /reading/answer, so the answer is never in the page."""
    talk = read.get("talk") or {}
    lesson = lesson_of(read)
    return {
        "lesson": lesson,
        # A habit lesson asks for his question before his move.
        "ask": HABIT_ASK if lesson == "habit" else None,
        "fen": read.get("fen_before"),
        "orientation": "black" if read.get("side") == "black" else "white",
        "note": " ".join(_lines(talk.get("note"))) or None,
        # One question on the card (coordinator, 22 Dec): a habit lesson asks
        # ours, so the model's own question is not sent; a move lesson asks
        # the model's.
        "question": (None if lesson == "habit"
                     else " ".join(_lines(talk.get("question"))) or None),
        "letter": str(read.get("letter") or "").strip() or None,
    }


# A lesson is a MOVE to find, or a HABIT of thinking (or of the clock). The
# engine can judge a move; it cannot judge a reason. So for a habit he names
# the one question his thinking must answer, and the engine checks only that
# his move is safe: the coach never praises a reason nobody checked
# (coordinator, 22 Dec). A reading that does not say is a habit, the kind
# that claims less.
HABIT_ASK = "Before you move: what is the one question your thinking here must answer?"
HABIT_SAFE = "That move is safe here."
QUESTION_MAX = 200


#: A habit lesson judges only that his move is safe, so it needs a position
#: with real choice: at least this many legal moves the card's own judge
#: (judge_try, TRY_DEPTH) calls safe. Fewer, and "that move is safe" would be
#: said of almost nothing but the one move to find, so the card runs it as a
#: move lesson instead (coordinator, 23 Dec; trial 6, game 8 move 22: only
#: Bxg5 and Rh1 come close).
HABIT_MIN_SAFE = 3


def lesson_of(read: Mapping[str, Any]) -> str:
    """"habit" only when the reading says habit AND the save counted at least
    HABIT_MIN_SAFE safe moves. A reading saved without a count is a move
    lesson: its count was never proven."""
    if read.get("lesson") == "move":
        return "move"
    try:
        safe = int(read.get("safe_moves"))
    except (TypeError, ValueError):
        return "move"
    return "habit" if safe >= HABIT_MIN_SAFE else "move"


def count_safe_moves(eng, fen: str, stop_at: int = HABIT_MIN_SAFE,
                     depth: Optional[int] = None) -> int:
    """How many legal moves the card's judge would call safe (tiers best /
    good / playable), counted the way judge_try counts: a loss under FAIL
    against the best move, or still clearly better. Stops at `stop_at`, so
    the answer is "at least stop_at" when it gets there."""
    import chess

    from services.watch_session.lines import best, clip, score_move
    from services.watch_session.try_move import CLEARLY_BETTER, FAIL, TRY_DEPTH

    depth = depth or TRY_DEPTH
    board = chess.Board(fen)
    top, best_cp, _ = best(eng, board, depth)
    count = 0
    for mv in board.legal_moves:
        cp = best_cp if mv == top else score_move(eng, board, mv, depth)[0]
        if max(0, clip(best_cp) - clip(cp)) < FAIL or clip(cp) > CLEARLY_BETTER:
            count += 1
            if count >= stop_at:
                break
    return count


def safe_move_counter(path: Optional[str] = None):
    """A counter for write_reading(count_safe=...): opens the engine once per
    call. Used at save time only, never on a page load."""
    def count(fen: str) -> int:
        import chess.engine

        from config import STOCKFISH_PATH

        with chess.engine.SimpleEngine.popen_uci(path or STOCKFISH_PATH) as eng:
            eng.configure({"Threads": 1, "Hash": 64})
            return count_safe_moves(eng, fen)
    return count


# His move at the reading's position: judged by the engine with Watch's own
# judge (watch_session/try_move.judge_try, no model), then the coach's two
# lines written with the reading. A good move is the best one or within the
# judge's "good" (tiers best / good).
GOOD_TIERS = ("best", "good")
ANSWER_TIMEOUT_S = 25


def _judge_sync(fen: str, san: str) -> Dict[str, Any]:
    import chess.engine

    from config import STOCKFISH_PATH
    from services.watch_session.try_move import judge_try

    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as eng:
        eng.configure({"Threads": 1, "Hash": 64})
        return judge_try(eng, fen, san, True)


SAFE_TIERS = ("best", "good", "playable")


def answer_words(read: Mapping[str, Any], judged: Mapping[str, Any], attempt: int,
                 question: Optional[str] = None) -> Dict[str, Any]:
    """The coach's reply to his move. First try wrong: the reading's hint
    (if_not) and one more try. Right, or a second try: the engine's own
    sentence, the takeaway, and the better move only after a second wrong
    try. A MOVE lesson also gets the reading's if_good / if_not. A HABIT
    lesson gets no if_good (it praises a reason): only "safe" when the
    engine's judge does not call the move a mistake, and his own question
    said back to him."""
    talk = read.get("talk") or {}
    if lesson_of(read) == "habit":
        safe = judged.get("tier") in SAFE_TIERS
        done = safe or attempt >= 2
        out = {"good": safe, "done": done, "lesson": "habit",
               "say": HABIT_SAFE if safe else (" ".join(_lines(talk.get("if_not"))) or None),
               "check": judged.get("say") or None}
        asked = " ".join(str(question or "").split())[:QUESTION_MAX]
        if asked:
            out["your_question"] = asked
        if done:
            out["takeaway"] = " ".join(_lines(talk.get("takeaway"))) or None
        if done and not safe:
            out["best_san"] = judged.get("best_san")
        return out
    good = judged.get("tier") in GOOD_TIERS
    done = good or attempt >= 2
    out = {"good": good, "done": done,
           "say": " ".join(_lines(talk.get("if_good" if good else "if_not"))) or None,
           "check": judged.get("say") or None}
    if done:
        out["takeaway"] = " ".join(_lines(talk.get("takeaway"))) or None
    if done and not good:
        out["best_san"] = judged.get("best_san")
    return out


async def answer_reading(db, user_id: str, san: str, attempt: int,
                         store: bool = True, question: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """None when there is no reading to answer (the route says 404). Raises
    ValueError for an illegal move, asyncio.TimeoutError for a slow engine.
    His answer is kept in coach memory as an answer to the reading's checking
    item, so it reaches the objective the reading proposed (answer_voted)."""
    import asyncio

    read = await whole_game_reading(db, user_id)
    if not read or not read.get("fen_before"):
        return None
    judged = await asyncio.wait_for(asyncio.to_thread(_judge_sync, read["fen_before"], san[:12]),
                                    timeout=ANSWER_TIMEOUT_S)
    out = answer_words(read, judged, attempt, question)
    if store and attempt == 1:
        try:
            from services import coach_reading as cr_read
            from services.answer_memory import record_answer

            item = read.get("item_id")
            topic = await cr_read.reading_topic(db, user_id, item)
            if item and topic:
                # A habit counts as right only with his question AND a safe move.
                right = out["good"] and (lesson_of(read) == "move" or bool(out.get("your_question")))
                await record_answer(db, user_id, topic, item_id=item, correct=right,
                                    help_state="none", surface=SURFACE, ref_kind="game_move")
        except Exception as exc:                               # noqa: BLE001
            logger.warning("home_dashboard: reading answer not kept (%s)", str(exc)[:160])
    return out
