"""student_briefing.py -- what every coach conversation is told about a student.

2026-12-09. Coach Chat, Game Review and the live-game coach all speak from one
StudentContext. Handed the whole of it, a coach pairs the thing the student is
working on with whichever other true thing comes to hand, and the student hears
two subjects in one breath. So all three get this instead: one objective, the
evidence that belongs to it, and the rest only when he asks.

Coach Chat had this first; Game Review still got everything. One copy, here.
"""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Any, Dict, List, Mapping, Optional

from services.coaching_conversation import (
    GameConversationState,
    StudentContext,
    describe_student,
)
from services.coaching_moment_facts import MomentFacts

# Two moves this close are the same move to a club player.
CLOSE_CP = 40
CLEARLY_WORSE_CP = 120


_SENTENCE_RX = re.compile(r"[^.!?]+[.!?]*")


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in _SENTENCE_RX.findall(text) if s.strip()]


def _violation(check: str, detail: str, where: str = "answer") -> Dict[str, str]:
    return {"check": check, "detail": detail, "where": where}


def move_verdict(facts: MomentFacts) -> str:
    """How the move he asked about did: near_best | a_bit_worse | much_worse."""
    best = max((o.eval_cp for o in facts.options if o.eval_cp is not None), default=None)
    mine = facts.played.eval_cp
    if best is None or mine is None:
        return "unknown"
    gap = best - mine
    # Winning both ways, or lost both ways: the gap is an engine convention.
    if gap <= CLOSE_CP or (mine >= 600 and best >= 600) or (mine <= -600 and best <= -600):
        return "near_best"
    return "much_worse" if gap >= CLEARLY_WORSE_CP else "a_bit_worse"


# "Can you show me one game where that happened?"
SHOW_A_GAME_RX = re.compile(
    r"\b(?:show|give|find|which|what)\b[^.?!]*\bgames?\b|\bone of my games\b", re.I)
# "What are we working on?", "What should I work on?" -- a question about his
# training. `work\w*` was the pattern until 21 Dec, and it also matched the
# commonest question on a review card: "Why does this move WORK?" That one
# word turned a question about the move in front of him into a question about
# his plan, at all seven places this gate is read -- which is how an example
# from another game ended up bolted onto 9 of the 110 answers in that run, and
# how the objective sentence arrived on move questions. The verb needs its
# preposition; "does this move work" has none.
HIS_WORK_RX = re.compile(
    r"\b(?:work(?:ing)? on|focus|rule|improve|practi[cs]e|goal|weakness\w*)\b", re.I)
# What he is working on, as something a board can show. The same join the
# review's moment selector uses (coaching_conversation_runtime).
_OBJECTIVE_KIND = {"piece_safety": "safety", "missed_tactic": "shot"}


def touches_objective(facts: MomentFacts, student: StudentContext) -> Optional[str]:
    """Did this move keep or break what he is working on? "kept" | "broke" | None.

    Tying every question back to his rule is a tic, and a rule tied to a move
    it has nothing to do with teaches him it means nothing. So the board
    decides, with the two readers the product already has.
    """
    from services.player_coach_file import did_well_on, instance_kind

    want = _OBJECTIVE_KIND.get((student.current_objective or {}).get("topic_key") or "")
    if not want:
        return None
    san, verdict = facts.played.san, move_verdict(facts)
    if verdict == "near_best":
        return "kept" if did_well_on(facts.fen_before, san, want) else None
    if verdict == "unknown":
        return None
    best = next((o.san for o in facts.options if o.is_engine_best), "")
    kind = instance_kind(facts.fen_before, san, best if want == "shot" else "")
    return "broke" if kind == want else None


TOUCH_WORDS = {
    "kept": "This move is him DOING what he is working on. Tell him so.",
    "broke": "This move is the very thing he is working on, gone wrong. Make that "
             "connection for him.",
    None: "",
}


_HABIT_RX = re.compile(
    r"\byou (?:don't|do not|rarely|hardly(?: ever)?)\s+(?:really\s+)?(?:look|check|see|"
    r"notice|calculate|think|ask|castle|develop|spot)\b|"
    r"\byou (?:miss|rush|forget|hang|overlook|ignore)\b|"
    r"\byou(?:'ve| have)? (?:often|usually|keep|kept|tend|sometimes|frequently|"
    r"repeatedly|regularly|struggle|like to|prefer|love|been)\b|"
    r"\byour (?:habit|pattern|games|recent games|record|main|biggest|usual|"
    r"strengths?|weakness\w*|openings?|repertoire|style|tendency|mistakes?)\b|"
    r"\byou(?:'re| are) (?:good|strong|weak|great|bad) (?:at|in|with)\b|"
    r"\b(?:lately|recently|again and again|players (?:at|of) your level|costing you)\b|"
    r"\b(?:times|of your games)\b|\bworking on\b", re.I)


# The coach's own "I don't know", never the student's "you don't look".
_NOT_KNOWN_RX = re.compile(
    r"\b(?:I|we)\s+(?:really\s+|honestly\s+)?(?:don't|do not|haven't|have not|"
    r"can't|cannot|won't|couldn't|"
    r"(?:didn't|did not|shouldn't have|should not have) sa(?:y|id))\b|"
    r"\bnot (?:yet|enough)\b", re.I)


# One objective, said like a person. The stored words are an instruction to us
# ("Today, before you get on with your own plan, check whether..."), and read
# out they sound like a recipe. The coach is given them as a note; these are
# what is said when there is no coach to put it into words.
_SPOKEN = {
    "piece_safety": ("keeping your pieces safe",
                     "Before you let go of one, see what could take it there."),
    "king_safety": ("threats to your king",
                    "When your opponent moves, see if a check or a capture is "
                    "coming at it before you get on with your own idea."),
    "missed_tactic": ("spotting what you can win",
                      "Before you settle on a quiet move, see if there's "
                      "something to win."),
    "time_management": ("giving the hard moves more time",
                        "When a move feels hard, stay with it a little longer."),
}
# What the model is given instead: the idea, not the instruction. Whatever
# sentence it is handed comes back, so it is handed none that is an answer -- and
# none that describes him, which comes back as something seen in his games.
_IDEA = {
    "piece_safety": "one look at the square a piece is going to, to see if it can "
                    "simply be taken there",
    "king_safety": "seeing what the other side is aiming at the king, a check or a "
                   "capture, before getting busy with a plan",
    "missed_tactic": "looking for something to win before an ordinary move",
    "time_management": "staying longer with a move that is hard",
}
_SAME_TOPIC = {"opponent_threats": "king_safety", "fork": "missed_tactic",
               "skewer": "missed_tactic", "pin": "missed_tactic",
               "mate": "missed_tactic", "landing": "piece_safety",
               "king_attack": "king_safety"}
# How each one sounds when somebody is talking about it.
_TOPIC_WORDS = {
    "piece_safety": re.compile(
        r"\b(?:hang(?:s|ing)?|piece safety|pieces? safe|unprotected|undefended|"
        r"(?:can|could|might) (?:simply |just |easily )?(?:be taken|take (?:it|them|"
        r"(?:a|the|your) piece))|let(?:ting)? go of|"
        r"leav\w+ (?:a |your |the )?pieces?|three looks|safe squares?)\b", re.I),
    "king_safety": re.compile(
        r"\b(?:your king|king safety|(?:attack|threat|danger)\w* (?:on|to|against) "
        r"(?:your|the) king)\b", re.I),
    "missed_tactic": re.compile(
        r"\b(?:tactic\w*|forks?|skewers?|checkmates?|(?:what|something) (?:you can|to) "
        r"win|check that (?:gains|wins))\b", re.I),
    "time_management": re.compile(
        r"\b(?:clock|time trouble|rush\w*|too fast|slow(?:ing)? down)\b", re.I),
}
# How a student ASKS about one, where that is not how a coach talks about it.
# "Why did I lose on time?" has none of the time topic's words above, so an
# answer that said "clock" was refused as a second subject (R148 gate run 4).
# A bare "time" is left out: "last time", "next time" are not about the clock.
_ASKED_WORDS = {
    "time_management": re.compile(
        r"\b(?:clock|time (?:trouble|pressure|control)|on time|out of time|"
        r"tim(?:e|ed|ing) ?out|flag(?:s|ged|ging)?|rush\w*|too (?:fast|slow|quick\w*|long)|"
        r"slow(?:ly|er)?|(?:play|move)\w* (?:so |too )?(?:fast|quick\w*)|(?:so|how|too) long|"
        r"my time|use (?:of )?(?:my |the )?time|minutes?|seconds?)\b", re.I),
}


def asked_about(topic: str, question: str) -> bool:
    """Did the student's question raise this topic himself?"""
    rx = _TOPIC_WORDS.get(topic)
    asked = _ASKED_WORDS.get(topic)
    return bool(question) and bool((rx and rx.search(question))
                                   or (asked and asked.search(question)))


_MOST_OFTEN_RX = re.compile(
    r"\b(?:most (?:often|common)|commonest|common mistakes?|mistakes? (?:do|am) i|"
    r"keep (?:making|doing)|get wrong)\b", re.I)
_DECIDING_RX = re.compile(
    r"\b(?:fast|quick\w*|slow\w*|time|clock|rush\w*|ahead|behind|threat\w*|"
    r"checks?|captures?|aggressive|style)\b", re.I)
_LAST_GAME_ASKED_RX = re.compile(
    r"\b(?:last|latest|recent|previous|that|this) games?\b|\bgame go wrong\b", re.I)
_OPENING_ASKED_RX = re.compile(
    r"\b(?:openings?|repertoire|play|start(?:ing)?|white|black|first move|lines?)\b", re.I)
# He does it: said of him, as against told what to do.
_HE_DOES_RX = re.compile(
    r"\bin (?:your|those|these|some|several|the) (?:\w+ ){0,2}games\b|\bin those\b|"
    r"\b(?:sometimes|often|usually|several times|repeatedly)\b|\bcost(?:ing)? you\b|"
    r"\byou(?:'ve| have) (?:missed|left|lost|been)\b|"
    r"\b(?:I|we)(?:'ve| have) (?:seen|noticed|found)\b", re.I)
_RATING_ASKED_RX = re.compile(r"\b(?:rating|rated|elo|level|how good)\b", re.I)
_PRAISE_RX = re.compile(r"\b(?:good|well|best|strengths?|strong|right|better)\b", re.I)


# "Why do I keep losing?" -- about his games, not the one on the board.
_WHY_LOSE_RX = re.compile(
    r"\b(?:keep(?:s)?|always|often|usually|so (?:much|many|often)) (?:on )?los(?:e|ing)\b|"
    r"\blos(?:e|ing) (?:so )?(?:many|most|all|often|much|(?:all )?my|a lot)\b|"
    r"\bwhy (?:do|am|have) i\b[^.?!]*\b(?:los(?:e|ing|t)|not win\w*)\b|"
    r"\b(?:can't|cannot|never|don't|not) (?:i )?(?:ever )?(?:seem to )?win(?:ning)?\b|\bstop losing\b|"
    r"\b(?:reason|why)\b[^.?!]*\bmy loss(?:es)?\b", re.I)


def asks_why_he_loses(question: str, in_a_game: bool = False) -> bool:
    question = question.replace("\u2019", "'")
    if not _WHY_LOSE_RX.search(question) or re.search(
            r"\b(?:this|that|last|the) game\b", question, re.I):
        return False
    # "Why am I losing?" with a game on the board is about that game.
    return not in_a_game or bool(re.search(
        r"\b(?:keep|always|often|games|so (?:much|many))\b", question, re.I))


def _topic(key: Any) -> str:
    key = str(key or "")
    return _SAME_TOPIC.get(key, key)


def for_this_question(student: StudentContext, question: str = "",
                      about_his_work: bool = True,
                      in_a_game: bool = False) -> StudentContext:
    """The same StudentContext, down to one objective and what belongs to it.

    The file holds a dozen true things. Given all of them, the coach pairs the
    objective with whichever mistake comes to hand: a king-safety objective
    "connects to" pieces left hanging. So he is given one thing to work on,
    evidence only from that topic, and the rest only when he asks about it.

    `about_his_work` is False for a move that has nothing to do with it.
    """
    from services.coaching_objective import habit_is_about

    read = dict(student.game_read or {})
    habit = dict(read.pop("habit", None) or {})
    objective = student.current_objective if about_his_work else None
    if objective and not habit_is_about(habit, objective.get("topic_key")):
        if habit and _MOST_OFTEN_RX.search(question):
            objective = None            # he asked about exactly this; it is the answer
        else:
            habit = {}
    if not about_his_work:
        habit = {}
    losses = read.pop("losses", None)
    own_games = read.pop("own_games", None) or {}
    asked_why = asks_why_he_loses(question, in_a_game)
    if not losses or not asked_why:
        losses = None
    elif losses.get("cause"):
        # What lost him games IS the answer. His objective joins it only when it
        # is the same thing.
        if _topic((objective or {}).get("topic_key")) != losses["cause"]["topic"]:
            objective = None
    elif objective:
        # No one cause counted across his losses is not "no answer" (Mohit,
        # 12-10: no minimum games, no statistics before the coach has a view).
        # What the coach chose for him from his games is that view, and the
        # other pages already say it. The chat said "I can't tell you one
        # thing that explains those losses" (report_2026-12-14, item 10).
        losses = None
        read["why_from_his_objective"] = True
    if losses:                         # "keeps costing him" is not an answer to this
        habit = {}
    if habit:
        read["habit"] = {k: v for k, v in habit.items() if k != "rule"}
    if losses:
        read["losses"] = losses
    mine = own_games.get(_topic((objective or {}).get("topic_key")))
    # A move from ANOTHER game comes in when he asks for it, and that is the
    # same question in a game and in a review. `not in_a_game` used to let it
    # through unasked on a review card, so "Why does this move work?" came back
    # with "in one of your games, your rook on b3 could be taken" bolted on --
    # 9 answers of the 110 in the 21 Dec run. The topic already matches his
    # objective here; matching the topic is not the same as being asked.
    if mine and not losses and (
            HIS_WORK_RX.search(question) or asked_why
            or SHOW_A_GAME_RX.search(question)):
        read["own_game"] = mine
        if read.get("habit"):              # the same thing, counted once
            read["habit"] = {"label": read["habit"].get("label"),
                             "pattern": read["habit"].get("pattern")}
    if not about_his_work and student.current_objective:
        read["objective_held_back"] = True
    read.pop("worse_than_peers", None)                     # every one another topic
    if not _PRAISE_RX.search(question):
        read.pop("better_than_peers", None)
    if not _OPENING_ASKED_RX.search(question):
        read.pop("plays", None)
    # One game decided by one move is not evidence for the objective, and put
    # side by side the two get joined up. Asked about the game, it is the answer.
    if _LAST_GAME_ASKED_RX.search(question) and read.get("last_game"):
        objective = None
        read.pop("habit", None)
        read.pop("own_game", None)
    else:
        read.pop("last_game", None)
    return replace(
        student, rating=student.rating if _RATING_ASKED_RX.search(question) else None,
        game_read=read or None, current_objective=objective,
        decisions=student.decisions if _DECIDING_RX.search(question) else None,
        strengths=student.strengths if _PRAISE_RX.search(question) else (),
        practice_outcomes=student.practice_outcomes if objective else None)


# What he told us about one of his moves, as the coach may bring it back
# ("last time you told me ..."). From the stored code and the clock's check,
# never his own sentence (ASK_YOUR_COACH_HOME1_scope.md, point 4: keep only
# the reading). No piece or square: the chat may have no board to check one.
_ANSWER_READINGS = {
    "intention": "he was busy with a plan of his own and did not stop to ask what "
                 "their move was for",
    "not_seen": "he did not see it at the time",
    "seen_and_weighed": "he saw it and weighed it, and still chose his move",
}
_CLOCK_READINGS = {
    "backs": "he said the clock rushed him, and his clock agrees: he had little time left",
    "disagrees": "he said the clock rushed him, but his clock still had time left on "
                 "that move",
    "none": "he said the clock rushed him (his clock time for that move was not recorded)",
}


def explanation_reading(answer: Any, explanation: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    """One plain reading of his answer about a move, or None when there is
    nothing to say ("unread", a code we do not know)."""
    from services.coaching_relationship import answer_kind

    expl = explanation or {}
    if expl.get("code") == "clock":
        return _CLOCK_READINGS.get(str(expl.get("clock_record") or "none"), _CLOCK_READINGS["none"])
    if expl.get("code") == "did_not_see" and str(answer or "") != "missed_threat":
        return _ANSWER_READINGS["not_seen"]
    code = str(answer or "")
    if code == "missed_threat":
        return "he did not see what their move threatened"
    if code == "unsure":
        return "he was not sure what he had been looking at"
    return _ANSWER_READINGS.get(answer_kind(code) or "")


# How often, in words. The count picks the step and stays out of the sentence
# (Mohit, 25 Sep: "no percentages, no numbers, ever"). The 10 Dec check that
# he is never told more than was counted is kept: no step says more than its
# count, and saying a higher step is refused (coach_chat.loss_violations).
HOW_OFTEN_STEPS = ("one", "some", "most", "every")


def how_often(n: int, lost: int) -> str:
    """The step for `n` of the `lost` games he lost.

    every: all of them (and more than one). one: a single game. most: more
    than half. some: the rest, so two or more and at most half."""
    if lost > 1 and n >= lost:
        return "every"
    if n <= 1:
        return "one"
    return "most" if 2 * n > lost else "some"


def how_often_words(n: int, lost: int) -> str:
    step = how_often(n, lost)
    if step == "one":
        return "in the one game you lost" if lost == 1 else "in one of the games you lost"
    return {"every": "in every game you lost",
            "most": "in most of the games you lost",
            "some": "in some of the games you lost"}[step]


def _losses_note(losses: Dict[str, Any]) -> str:
    n, lost, window = (losses.get("cause") or {}).get("in_games"), losses["lost"], losses["window"]
    if not n:
        return (f"WHY HE LOSES: he lost {lost} of the last {window} games of his that you "
                "read. You looked at where each one turned, and no one thing keeps "
                "deciding them. Tell him that plainly, first, and give no reason in its "
                "place: you do not know that each was different either. Say no numbers.")
    cause = losses["cause"]
    return (f"WHY HE LOSES, counted game by game: of the last {window} games of his that "
            f"you read, he lost {lost}. In {n} of those {lost} the game turned on the "
            f"same thing: {cause['what']} {cause['detail']}\n"
            "  That is the answer to his question. Say it first and in plain words. Say "
            f"how often in these words, and never the numbers: \"{how_often_words(n, lost)}\". "
            "You have not worked out the rest, so do not say what they were about or "
            "were not, do not make it sound more often than that, and do not call it "
            "the reason he loses or the main reason. Then one thing to look for next time.")


def _objective_note(student: StudentContext) -> str:
    objective = student.current_objective or {}
    what = str(objective.get("what_to_do") or "").strip()
    read = student.game_read or {}
    if not what:
        if read.get("losses"):
            return _losses_note(read["losses"])
        if not student.game_read or read.get("objective_held_back") or student.game_read.get("habit") or \
                student.game_read.get("last_game"):
            return ""
        # How many games were read is a number: it stays out of his answer
        # (coordinator, 17 Dec: "I've read one of your games" counts games).
        return ("YOU HAVE NOT SETTLED ON ONE THING FOR HIM TO WORK ON. If he asks, tell "
                "him so: say you have only seen a little of his chess so far. Never say "
                "how many of his games you have read. Do not pick one, and do not say "
                "when or how there will be one. Do not mention a page, a button or a next "
                "step: those are not yours to say.")
    from services.coaching_objective import objective_title

    key = objective.get("topic_key")
    about = objective_title(key) or _SPOKEN.get(_topic(key), ("",))[0]
    habit = (student.game_read or {}).get("habit") or {}
    # A sentence written for this student, or a mistake more particular than
    # its topic, says more than the topic's idea does.
    own_words = (objective.get("chosen_from") == "focus_instruction"
                 or (objective.get("from_game_read") and habit.get("pattern")))
    idea = what if own_words else _IDEA.get(_topic(key), what)
    note = ("THE ONE THING HE IS WORKING ON" + (f": {about}." if about else ".")
            + f"\n  A note to you, not words to say: {idea}.")
    if read.get("losses"):
        return note + "\n" + _losses_note(read["losses"])
    if read.get("own_game"):
        mine = read["own_game"]
        note += ("\n  FROM HIS OWN GAMES, so that he knows you mean him and not "
                 f"anybody: {mine['detail']}"
                 + (f" It came up in {mine['in_games']} of the last "
                    f"{mine['of_games']} games of his that you read."
                    if mine["in_games"] > 1 else "")
                 + " Bring that in, saying it was in one of his games. It is one thing "
                   "he did in one game: do not say it lost him the game, or that it was "
                   "his last one.")
    elif habit.get("label"):
        note += "\n  The only evidence for it is the mistake listed above."
    if read.get("why_from_his_objective"):
        note += ("\n  HE ASKED WHY HE KEEPS LOSING. Nobody has counted one thing across "
                 "all his losses, so give no count and do not call it the reason for all "
                 "of them. What you chose for him from his games is your honest view of "
                 "what to fix first: say that plainly, as your view"
                 + (", and bring in his own game." if read.get("own_game") else "."))
    else:
        note += ("\n  Say what to do, not what he does. You have not seen it in his "
                 "games, so do not say you have, and do not give it as a reason he "
                 "loses.")
    return note


def student_briefing(student: StudentContext) -> str:
    """What the coach is told about him; "" when that is nothing but a rating."""
    if not any((student.game_read, student.current_objective, student.strengths,
                student.past_answers, student.known_difficulties,
                student.practice_outcomes, student.wants)):
        return ""
    note = _objective_note(student)
    told = describe_student(replace(student, current_objective=None),
                            GameConversationState())
    return "\n".join(part for part in (told, note) if part)

# -------------------------------------------------- one subject, in what is said

def topic_of(student: StudentContext) -> str:
    """The one thing this answer may be about."""
    cause = ((student.game_read or {}).get("losses") or {}).get("cause") or {}
    return cause.get("topic") or _topic((student.current_objective or {}).get("topic_key"))


def second_objective(text: str, *, student: StudentContext, question: str = "",
                     in_a_game: bool = False, where: str = "answer") -> List[Dict[str, str]]:
    """Does it bring up another thing for him to work on?"""
    own = topic_of(student)
    if own not in _TOPIC_WORDS:
        return []
    for sentence in _sentences(text.replace("\u2019", "'")):
        # On a board, the board decides what comes up; only what is said about
        # HIM has to stay with his objective.
        if in_a_game and not _HABIT_RX.search(sentence):
            continue
        other = next((t for t, rx in _TOPIC_WORDS.items()
                      if t != own and rx.search(sentence) and not asked_about(t, question)), None)
        if other:
            return [_violation(
                "second_objective",
                f"brings up {_SPOKEN[other][0]}, which is not what he is "
                f"working on. Stay with {_SPOKEN[own][0]} and nothing else.", where)]
    return []


# ------------------------------------------------------- the one move, in a review

_TAG_TOPIC = {"misses_captures": "missed_tactic", "misses_checks": "missed_tactic",
              "leaves_pieces_takeable": "piece_safety"}
_SAID_TOPIC = {"missing a capture that was available": "missed_tactic",
               "stopping a capture sequence too early": "missed_tactic",
               "missing a check that was available": "missed_tactic",
               "not noticing one of his pieces was attacked": "piece_safety",
               "thinking a piece could not be taken when it could": "piece_safety",
               "attacking instead of dealing with a threat": "king_safety",
               "choosing a move before checking it": "time_management"}


def for_this_move(student: StudentContext) -> StudentContext:
    """The same, for a coach looking at one move of his (Game Review, a live game).

    He keeps his objective whatever the move is, so that two reviews in a row do
    not give him two, and is told whether the board shows this move to be about it
    (`move_briefing`).
    """
    topic = _topic((student.current_objective or {}).get("topic_key"))
    out = replace(for_this_question(student), rating=student.rating)
    if topic in _TOPIC_WORDS:
        out = replace(
            out, difficulty_tags=tuple(t for t in student.difficulty_tags
                                       if _TAG_TOPIC.get(t, topic) == topic),
            known_difficulties=tuple(d for d in student.known_difficulties
                                     if _SAID_TOPIC.get(d, topic) == topic))
    return out


def move_briefing(student: StudentContext, state: GameConversationState,
                  facts: MomentFacts) -> str:
    """What Game Review and the live-game coach are told. `student` is already
    for_this_move."""
    note = _objective_note(student)
    told = describe_student(replace(student, current_objective=None), state)
    if (student.current_objective or {}).get("what_to_do"):
        touches = touches_objective(facts, student)
        note += "\n  " + (TOUCH_WORDS[touches] if touches else
                         "If this move is plainly about it, make that connection. If it "
                         "is not, talk about the move and leave this out: it is not "
                         "something to add on at the end.")
        note += " Give him nothing else to work on."
    return "\n".join(part for part in (told, note) if part)


def mixed_subjects(act_payload: Dict[str, Any], student: StudentContext, *,
                   asked: str = "") -> List[Dict[str, str]]:
    """The same check, on everything a review would show him."""
    bodies = [(key, str(act_payload.get(key) or "")) for key in ("text", "if_skipped")]
    bodies += [("options", str(o)) for o in (act_payload.get("options") or [])]
    return [v for where, body in bodies if body
            for v in second_objective(body, student=student, question=asked,
                                      in_a_game=True, where=where)]
