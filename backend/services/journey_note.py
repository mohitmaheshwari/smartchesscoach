"""The coach's letter at the top of "Your Chess Journey".

services/journey_evidence.py says what is true, one sentence at a time. Read
out in a row those sentences are a report. The coach's job is the part a list
cannot do: see which two or three belong together and say what kind of player
this is. So the model is free to connect, weigh and leave out, and is not free
to add.

Three things stand between it and the student:

  1. it must say which notes each paragraph rests on
  2. `violations` reads the letter: every number, move, opening and tactic in
     it has to be in those notes, a cause must be said as a guess, only the
     objective may be called what we are working on, and a letter that reads
     the notes out is sent back
  3. a second call reads it against the notes, for what no pattern can see

A letter that fails twice is not sent. `plain` is, which is built from the
notes alone and needs no model.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence

from services.coach_chat import (
    _ABSOLUTE_RX,
    _GROWTH_RX,
    _INVENTED_RX,
    _MEMORY_RX,
    _OPENING_NAME_RX,
    _TOPICS,
)
from services.coaching_conversation import _SAN_RX, parse_act_payload
from services.student_briefing import _SAME_TOPIC, _TOPIC_WORDS

logger = logging.getLogger(__name__)

MODEL = os.environ.get("JOURNEY_NOTE_MODEL") or os.environ.get("COACHING_CONVERSATION_MODEL", "gpt-6-luna")
EFFORT = os.environ.get("JOURNEY_NOTE_EFFORT", "medium")
MAX_TOKENS = 6000           # a reasoning model bills its thinking here too
# Four, not two. The letter now owes the student more than it used to -- their
# own move, the clock where it ran out, no comfort the notes do not support --
# and on six real students two tries landed one letter in six. The standard is
# right; two samples of it was the wrong budget. This runs behind the page, so
# the student waits for none of it.
TRIES = 4
LONGEST_LETTER, SHORTEST_LETTER = 190, 45      # words
COPIED_RUN = 9              # words in a row taken from a note
RECITED_MOMENT = 24         # ...except a moment note, which the letter must name

LLM = Callable[..., Awaitable[str]]


SYSTEM = """You are a chess coach. You have one student, and you have read their games. \
Write the short letter that opens their page, "Your Chess Journey".

Your notes on this student are below. They are everything you know. Your job is the part a list of \
notes cannot do: see the player in them. Which of these belong together? Is the trouble the other side \
of something they are good at? What surprised you? Find ONE idea about this player that is worth a \
letter, and let everything else serve it. Most good letters use four or five notes and leave the rest out.

How it reads
- Two to four short paragraphs, 80 to 150 words in all. Start with the player and what they do well. Then \
what is holding them back, and how the two connect. End with what you are working on together and what you \
would like to see next.
- Talk the way you would across a board: "you", "I", "we". Short, plain words that a twelve-year-old knows. \
Warm, honest, and never gushing.
- Never read a note out. The same facts are printed as cards right below your letter, so say what they add up to.
- At most two counts in the whole letter, written as "8 of 11". None is often better.
- What a note says happened, happened. WHY it happened is always a guess, so say it as one: "maybe", "I \
wonder if", "it looks like". Notes that say "not sure" are things you are still wondering about.
- If a note is marked NEW, that is what you have just learned. If you wrote a letter before, carry on from it \
and do not say the same thing again in the same way.
- A note marked BACKGROUND is true of nearly every student. It is not wrong and you may use it to fill in a \
picture, but it is not news about THIS student: never open with one, and never make one the idea of the letter. \
If the only notes you have are BACKGROUND ones, say plainly that you are still getting to know them.
- Somewhere in the letter, name ONE thing only this student did: the move and the day from a note marked \
NOTICED that gives you one. A letter that would fit any student is the wrong letter, even when every word in \
it is true. If the notes give you nothing of the kind, write a shorter letter and say you are still looking.
- If a note says their time ran out, or how much time they had left, say so as a plain fact. It is not what \
they are working on and you are not asking them to speed up; they just need to know you saw it.

What you may not do
- Say any chess that is not in a note: no move, square, piece, opening, tactic or game.
- Say they are improving, getting worse, or have mastered something, unless a note marked CHANGE says so.
- Say the thing under WORKING ON is fine, mostly fine, or no longer a problem. A note marked NOT SURE covers \
a handful of games and says of itself that it is too early; it is something to wonder about aloud, never a \
verdict that the thing is sorted. Say what you saw in those games and leave it there.
- Say they play worse BECAUSE they are losing, short of time, just after a mistake, or in a messy position, or that \
they go wrong more there. Those positions are harder for everybody. You may say what happened there as a plain \
fact ("after a mistake you nearly always find a sound move"), and where you don't know why, say so and offer to look \
at one together.
- Put a label on them as a person: careless, impulsive, nervous, rattled, lazy, overconfident, not confident, afraid.
- Call anything "what we are working on" except the one thing named under WORKING ON. Anything else is only \
something you have noticed. If it is marked NEXT IDEA, it is simply the next thing to learn. Be glad to show it to \
them. Never call it a problem, or say how often it goes wrong, or that it is getting better or worse.
- Promise what you will do, or say that a mistake lost them games, or that it always or never happens.
- Use these words: data, counted, measured, sample, rate, percent, statistics, engine, rating, analysis, pattern.

Then, for each note marked CARD, you may write one sentence on what it may mean, said as a guess, and one on \
what else it could be. Only where you see something better than what the note already offers.

Answer with JSON only:
{"title": "the one idea, under 70 characters, no full stop",
 "paragraphs": [{"text": "...", "from": ["note id", "note id"]}],
 "cards": {"note id": {"may_mean": "...", "other": "..."}}}"""


JUDGE = """A chess coach wrote to a student. You are given the coach's notes, which are all that is known, and \
what was written. Find the sentences that say something the notes do not support.

A sentence is WRONG if it
- states as a fact something about the student's play that is in no note
- joins a count to a different thing from the one it counts, or changes what was counted
- says WHY something happens as if it were known, when it is a guess
- says the student does worse in one kind of position than another, or plays worse because of it (saying what \
happened there, as a note says it, is fine)
- calls the thing under WORKING ON a problem, or says it goes wrong, when it is marked NEXT IDEA
- says the student is improving or getting worse, when no note marked CHANGE says so
- says the thing under WORKING ON is fine, mostly fine or no longer a problem, resting on a note marked NOT \
SURE while a bigger note says it still costs them
- names something as what they are working on that is not the thing under WORKING ON
- contradicts a note
- talks about the student in the third person instead of to them ("he keeps", "the player does"). Writing \
about the OPPONENT that way is fine: "his rook was loose" is the coach talking to the student.

A sentence is FINE if it is encouragement, an opinion about chess in general, something the coach would like \
to see, or a guess said as a guess ("maybe", "it looks like", "I wonder") that fits the notes. Putting two \
notes side by side is fine.

Do not be fussy about wording. A sentence that says what a note says in the coach's own words is FINE, and \
that is what the coach was asked to do: different words, a shorter way of putting it, two notes joined into \
one sentence, a count given as "most of them" instead of the figure. Only call a sentence wrong when it says \
something DIFFERENT from the notes, not when it says the same thing differently.

Answer with JSON only: {"wrong": [{"sentence": "copied exactly", "why": "short"}]}. If all is well: {"wrong": []}"""


# --------------------------------------------------------------------------
# what the coach is told
# --------------------------------------------------------------------------
_KIND = {"difficulty": "GETS IN THEIR WAY", "strength": "DOES WELL", "preference": "LIKES",
         "noticed": "NOTICED", "lately": "LATELY", "change": "CHANGE", "learning": "PRACTICE", "told": "TOLD YOU"}


def told(brief: Mapping[str, Any]) -> str:
    lines: List[str] = []
    for note in brief.get("notes") or []:
        tags = [_KIND.get(note["kind"], "NOTICED")]
        if note.get("sure") == "wondering":
            tags.append("NOT SURE")
        if note.get("background"):
            tags.append("BACKGROUND")
        if note.get("card"):
            tags.append("CARD")
        if note.get("new"):
            tags.append("NEW")
        line = f"[{note['id']}] ({', '.join(tags)}) {note['text']}"
        if note.get("may_mean"):
            line += f" It may mean: {note['may_mean']}"
        if note.get("other"):
            line += f" Or: {note['other']}"
        lines.append(line)
    work = brief.get("working_on")
    out = ["YOUR NOTES", *lines, "",
           "WORKING ON" + (" (NEXT IDEA)" if (work or {}).get("next_idea") else "") + ": "
           + (f"{work['title']}. {work.get('what') or ''}".strip() if work else
                             "nothing is settled yet. Do not name anything.")]
    if brief.get("previous"):
        out += ["", "YOUR LAST LETTER", *brief["previous"]]
    return "\n".join(out)


def known(brief: Mapping[str, Any]) -> str:
    """Everything in the notes, as one text to check a letter against."""
    work = brief.get("working_on") or {}
    parts = [f"{n['text']} {n.get('may_mean') or ''} {n.get('other') or ''}" for n in brief.get("notes") or []]
    text = " ".join(parts + [str(work.get("title") or ""), str(work.get("what") or "")])
    # A note on moves "played much faster" is a note on playing quickly.
    return text + (" quickly rush too fast hurry" if re.search(r"\b(?:quick|fast|faster|hurry\w*)\b", text, re.I) else "")


# --------------------------------------------------------------------------
# reading the letter
# --------------------------------------------------------------------------
_NUMBERS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
_NUMBER_RX = re.compile(r"(?<![\w.-])(\d+|" + "|".join(_NUMBERS) + r")(?![\w-])", re.I)
_BANNED_RX = re.compile(
    r"\b(?:call(?:ing)? it yet|data|counted|measur\w+|samples?|rates?|per ?cent|percentage\w*|statistic\w*|engine|rating|elo|"
    # "opportunity" is not jargon. It sat in this list beside "percentage" and
    # "detector", and it is the plainest word there is for a chance that came up.
    r"centipawns?|analys\w+|detector\w*|patterns?|metrics?|evaluat\w+|eligible)\b|%", re.I)
_LABEL_RX = re.compile(
    r"\byou(?:'re| are| can be| tend to be| seem| might be| may be)? (?:a |an |too |so |very |often |a bit |a little )*"
    r"(?:impulsive|careless|lazy|impatient|nervous|anxious|afraid|scared|timid|cowardly|arrogant|reckless|stubborn|"
    r"over-?confident|under-?confident|insecure|emotional|undisciplined|sloppy)\b|"
    r"\b(?:lack|low|no|don't have|not enough) (?:of )?(?:self-)?confidence\b|\byour (?:fear|anxiety|ego|temper)\b", re.I)
_CAUSE_RX = re.compile(
    r"\bbecause\b|\bthat(?:'s| is) why\b|\bwhich is why\b|\bthe reason\b|\bdue to\b|\bcomes? from\b|\bcaused? by\b|"
    r"\bthat is what (?:costs|loses)\b", re.I)
_GUESS_RX = re.compile(
    r"\b(?:may|might|maybe|perhaps|could|seems?|looks? like|I think|I wonder|I suspect|probably|possibly|my guess|"
    r"I'm not sure|I don't know|can't tell|feels like|if)\b", re.I)
# Going wrong more in a harder position is not news about him (journey_evidence).
# What happened there may be said; that it is worse there, or why, may not.
_RATTLED_RX = re.compile(
    r"\brattl\w*|\btilt\w*|\bshak(?:en|es you)\b|\blos(?:e|es|ing) your (?:nerve|cool|head)\b|"
    r"\bone mistake (?:\w+ ){1,3}(?:another|next|more)\b", re.I)
_HARDER_RX = re.compile(
    r"\b(?:after|following) (?:a|an|one|any|your|the|that|each|every) (?:\w+ )?(?:mistake|slip|blunder|error)s?\b|"
    r"\b(?:when|once|if|while) (?:you(?:'re| are| get) (?:ahead|winning|behind|losing|worse|short of time|low on time)|"
    r"your (?:clock|time) (?:is|gets|runs)|"
    r"(?:the (?:position|game|board)|it|things) (?:gets?|is|are|turns?|becomes?) (?:\w+ )?"
    r"(?:busy|crowded|messy|sharp|complicated|tense|quiet))\b|"
    r"\bunder pressure\b|\btime trouble\b|\b(?:busy|messy|sharp|complicated|crowded|quiet) positions?\b|"
    r"\b(?:stronger|weaker|lower-rated|higher-rated) (?:players?|opponents?)\b", re.I)
_WORSE_RX = re.compile(
    r"\bbecause\b|\bworse\b|\bharder\b|\bmore (?:mistakes|slips|often|likely)\b|\bless (?:sound|often|sure|well)\b|"
    r"\bstruggl\w*|\bfall(?:s|ing)? apart\b|\b(?:go|goes|going|went) wrong\b|(?<!time )\btrouble\b|\bweak(?:er|ness)\b(?! p| o)|"
    r"\banother\b(?! look)|\brelax\w*|\brush\w*|\bstop (?:looking|thinking)\b|\bgive up\b|\blose (?:focus|your way)\b|"
    r"\bnot as (?:good|sharp|careful)\b|\bsettle\b", re.I)
_A_PROBLEM_RX = re.compile(
    r"\b(?:problem|trouble|weak\w*|struggl\w*|mistakes?|slips?|miss(?:es|ed|ing)?|goes wrong|going wrong|holding you back|"
    r"gets? in your way|let(?:s|ting)? you down|cost\w*|better at|worse|less often|more often|fix\w*)\b|"
    # "You get pins wrong a lot" is how anyone would actually say it, and it was
    # the one way of saying it this list did not have. Only the next-idea check
    # reads this, so it cannot make an ordinary difficulty harder to talk about.
    r"\b(?:gets?|got|getting|keeps? getting) (?:\w+ ){0,3}wrong\b", re.I)
_LOST_RX = re.compile(r"\b(?:lost|loses|losing|costs?|costing) you (?:the |some |a |several |many )?games?\b", re.I)
_BETTER_RX = re.compile(
    r"\b(?:less often than|more often than) (?:before|you used to)\b|\bused to\b|\byou(?:'ve| have) (?:become|grown|"
    r"learned|stopped)\b|\bno longer\b|\b(?:much|far|clearly) better (?:now|than)\b|\b(?:progress|progressing)\b|"
    r"\bimprov\w+|\bmaster\w*|\bgetting (?:better|worse)\b", re.I)
_WORKING_RX = re.compile(
    r"\bwork(?:ing)? on\b|\bour (?:focus|main thing|next step|job|goal)\b|\bwe(?:'re| are|'ll| will)? (?:going to )?"
    r"(?:now |still |also |both )?(?:work\w*|train\w*|practi\w+|focus\w*|stay\w*|keep\w*|build\w*)\b", re.I)
_PROMISE_RX = re.compile(
    r"\b(?:I'll|I will|I'm going to) (?:remind|send|check|watch|tell|let you know|prepare|keep (?:an eye|track))\b", re.I)
# Telling a student the thing they are working on is mostly fine. Read blind on
# 2026-12-10, one letter did exactly that off a two-game note that says of
# itself that it is too early, while a thirty-game note said the same habit
# turned nine of seventeen losses. The small, unsure note is not wrong; it is
# not a verdict. A letter may say the focus is fine only where a note marked
# CHANGE says so.
_ALL_FINE_RX = re.compile(
    r"\b(?:fine|safe|all right|alright|okay|ok)\b,? (?:most of the time|nearly always|almost always|"
    r"more often than not|most times)\b"
    r"|\b(?:most of the time|mostly|usually|generally|nearly always|almost always|more often than not)\b,? "
    r"(?:\w+ ){0,3}\b(?:fine|safe|all right|alright|okay|ok)\b"
    r"|\b(?:is|was|isn't|is not|wasn't|was not) (?:really )?(?:a|an) (?:real |big |serious )?"
    r"(?:problem|issue|worry)\b"
    r"|\bnothing to worry about\b|\bunder control\b|\bno (?:real )?(?:problem|trouble)\b"
    r"|\b(?:going|doing) (?:well|fine|okay|ok)\b", re.I)
# The clock is the one fact a letter kept leaving out while four of six
# students were losing games on time. If a note says it, the letter says it.
_CLOCK_RX = re.compile(
    r"\bclock\b|\b(?:ran|run|running|runs) out of time\b|\btime (?:ran|runs|running) out\b|\bout of time\b|"
    r"\btime (?:left|trouble)\b|\bon time\b|\b(?:short|low) on time\b|\byour time\b|\btimed out\b|\bflagg?ed\b", re.I)
_RAN_OUT_RX = re.compile(r"\btime (?:ran|runs) out\b|\bran out of time\b|\bout of time\b|\bflagg?ed\b", re.I)
_DATE_RX = re.compile(
    r"\b\d{1,2} (?:January|February|March|April|May|June|July|August|September|October|November|December)\b", re.I)
# No _HE_RX. "his rook was loose on that file, and you saw it" is the coach
# talking TO the student ABOUT THE OPPONENT, and a pattern cannot tell that
# apart from talking about the student in the third person. The judge can, and
# it is asked to (JUDGE, last rule). The chess in such a sentence is still
# checked: naming a piece that is in no note fails on _TOPICS, as it should.
_STOP = {"your", "what", "when", "with", "that", "this", "the", "more", "they", "them", "from", "into"}


def _words(text: str) -> List[str]:
    return re.findall(r"[a-z0-9']+", text.replace("’", "'").lower())


def sentences(text: str) -> List[str]:
    return [s.strip() for s in re.findall(r"[^.!?]+(?:[.!?](?!\s|$)[^.!?]*)*[.!?]*", text or "") if s.strip()]


# Short forms too: told to name the day of a game, the model writes "Dec 9" as
# readily as "9 December", and the 9 was coming back as a count from nowhere.
_MONTHS = ("Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|"
           "Sep(?:t)?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?")
# A move number and a calendar date are not counts of anything. Moment notes
# say both ("you played Nxe5 at move 13", "On 8 December"), and once those
# numerals counted, a letter still quoting last week's "one move in 13" looked
# fresh because some unrelated game was played on the 13th -- while a letter
# that named the day of a game looked stale for saying so. Neither side counts
# them now, so both agree.
_NOT_A_COUNT_RX = re.compile(
    r"\bmove \d+|\b\d{1,2}(?:st|nd|rd|th)? (?:of )?(?:" + _MONTHS + r")\b|"
    r"\b(?:" + _MONTHS + r")\.? \d{1,2}(?:st|nd|rd|th)?\b", re.I)


def numbers(text: str) -> set:
    """Every count in a sentence. "One" and "two" are ordinary words."""
    out = set()
    text = _NOT_A_COUNT_RX.sub(" ", text or "")
    for m in _NUMBER_RX.finditer(re.sub(r"\b\d+\.+(?=[A-Za-z])", "", text)):      # "1.e4" is a move
        n = int(m.group(1)) if m.group(1).isdigit() else _NUMBERS[m.group(1).lower()]
        if n > 2 or m.group(1).isdigit():
            out.add(n)
    return out


def _speaks_of(work: Mapping[str, Any], sentence: str) -> bool:
    """Is this sentence about the objective?

    Its own advice counts, not only its name. "Pins" told in words is "look for
    a piece that cannot move without losing something behind it", and a letter
    whose second paragraph said exactly that was being sent back for resting on
    no note -- the one thing it rested on was the objective.
    """
    topic = _SAME_TOPIC.get(str(work.get("topic")), str(work.get("topic")))
    if topic in _TOPIC_WORDS and _TOPIC_WORDS[topic].search(sentence):
        return True
    said = {w[:5] for w in _words(sentence)}
    mine = _words(str(work.get("title") or "")) + _words(str(work.get("what") or ""))
    return any(w[:5] in said for w in mine if len(w) > 3 and w not in _STOP)


def _of_another_topic(work: Optional[Mapping[str, Any]], sentence: str) -> bool:
    own = _SAME_TOPIC.get(str((work or {}).get("topic")), str((work or {}).get("topic")))
    return any(rx.search(sentence) for topic, rx in _TOPIC_WORDS.items() if topic != own)


def _said_wrong(sentence: str, ground: str, *, may_change: bool, has_told: bool) -> Optional[str]:
    """What is wrong with one sentence, whoever wrote it. None is the good answer."""
    plain = sentence.replace("’", "'")
    if _BANNED_RX.search(plain):
        return f"uses the word \"{_BANNED_RX.search(plain).group(0)}\""
    strange = {m.group(0).rstrip("+#") for m in _SAN_RX.finditer(plain)} - {
        m.group(0).rstrip("+#") for m in _SAN_RX.finditer(ground)}
    if strange:
        return f"names {', '.join(sorted(strange))}, which is in no note"
    for m in _OPENING_NAME_RX.finditer(plain):
        if m.group(0).lower() not in ground.lower():
            return f"names the {m.group(0)}, which is in no note"
    if _ABSOLUTE_RX.search(plain):
        return "says they always or never do something"
    if _INVENTED_RX.search(plain):
        return "mentions a day or a person that is in no note"
    if _LABEL_RX.search(plain):
        return "puts a label on them as a person. Say what they do"
    if not may_change and (_GROWTH_RX.search(plain) or _BETTER_RX.search(plain)):
        return "says they have changed, and no note marked CHANGE says so"
    if _RATTLED_RX.search(plain):
        return "says they get shaken. Nobody can see that on a board"
    harder = _HARDER_RX.search(plain)
    if harder and _WORSE_RX.search(plain):
        return (f"says it goes worse \"{harder.group(0)}\", or why. Those positions are harder for everybody. Say only "
                "what happened there")
    if _LOST_RX.search(plain):
        return "says a mistake lost them games. Nobody has worked that out"
    if _CAUSE_RX.search(plain) and not _GUESS_RX.search(plain) and not re.search(r"\bwe(?:'re| are)\b", plain, re.I):
        return "says why something happens as if it were known. Say it as a guess"
    if _MEMORY_RX.search(plain) and not has_told:
        return "says they told you something. They have not"
    if _PROMISE_RX.search(plain):
        return "promises something you may not do"
    bad = [m.group(0) for a, b in _TOPICS for m in [a.search(plain)] if m and not b.search(ground) and not a.search(ground)]
    if bad:
        return f"brings up {', '.join(bad)}, which is in no note"
    return None


def _unsupported_comfort(texts: Sequence[str], notes: Mapping[str, Mapping[str, Any]],
                         work: Optional[Mapping[str, Any]]) -> List[str]:
    """A letter may not tell a student their focus is fine unless a CHANGE note says so."""
    if not work:
        return []
    settled = any(n["kind"] == "change" for n in notes.values())
    out = []
    for sentence in [s for t in texts for s in sentences(t)]:
        if settled or not _ALL_FINE_RX.search(sentence.replace("’", "'")):
            continue
        if _speaks_of(work, sentence):
            out.append(f"\"{sentence}\" says {work['title'].lower()} is going well. The notes that say so are "
                       "small and marked NOT SURE, and a bigger note says it still costs them. Say what you saw, "
                       "not that it is fine.")
    return out


def _left_out(texts: Sequence[str], notes: Mapping[str, Mapping[str, Any]]) -> List[str]:
    """Two things a letter owes the student whenever the notes hold them."""
    whole = " ".join(texts).replace("’", "'")
    out = []
    # Only a note that says the time actually RAN OUT is owed a sentence. A
    # note that they finish with time to spare is worth having, but making the
    # letter carry it too crowded out everything else and sent five of six
    # students to `plain`.
    clock = [n for id, n in notes.items() if id.startswith("time.") and _RAN_OUT_RX.search(n["text"])]
    if clock and not _CLOCK_RX.search(whole):
        out.append(f"It does not say that their time ran out, and a note says it: \"{clock[0]['text']}\" "
                   "Say it as a plain fact. It is not what they are working on.")
    moments = [n for id, n in notes.items() if id.startswith("moment.")]
    if moments:
        theirs = {m.group(0).rstrip("+#") for n in moments for m in _SAN_RX.finditer(n["text"])}
        for note in moments:                      # "8 December", "December 8", "Dec 8" all name the day
            for m in _DATE_RX.finditer(note["text"]):
                day, month = m.group(0).split()
                theirs |= {m.group(0), f"{month} {day}", f"{month[:3]} {day}", f"{month[:3]}. {day}"}
        if theirs and not any(one in whole for one in theirs):
            out.append("It could have been written about any student. Name one thing only this one did: the move "
                       f"or the day from a note marked NOTICED, such as \"{moments[0]['text'][:120]}\"")
    return out


def violations(payload: Mapping[str, Any], brief: Mapping[str, Any]) -> List[str]:
    """Everything wrong with a letter, in words the model can act on."""
    notes = {n["id"]: n for n in brief.get("notes") or []}
    paragraphs = payload.get("paragraphs")
    if not isinstance(paragraphs, list) or not all(isinstance(p, Mapping) and p.get("text") for p in paragraphs):
        return ["It is not in the form that was asked for."]
    out: List[str] = []
    work, everything = brief.get("working_on"), known(brief)
    may_change = any(n["kind"] == "change" for n in notes.values())
    has_told = any(n["kind"] == "told" for n in notes.values())
    title = str(payload.get("title") or "").strip()
    texts = [str(p["text"]).strip() for p in paragraphs]
    length = sum(len(_words(t)) for t in texts)
    if not 2 <= len(texts) <= 4:
        out.append("It must have two to four paragraphs.")
    if not SHORTEST_LETTER <= length <= LONGEST_LETTER:
        out.append(f"It is {length} words. Aim for 80 to 150.")
    if not title or len(title) > 70:
        out.append("The title must be one idea in under 70 characters.")

    counts = 0
    for p, text in zip(paragraphs, texts):
        cited = [str(i).strip("[]") for i in p.get("from") or []]
        unknown = [i for i in cited if i not in notes]
        if unknown:
            out.append(f"There is no note called {', '.join(unknown)}.")
        # WORKING ON is not a note and cannot be cited, but every letter has to
        # name it, so its own numbers were coming back as numbers from nowhere.
        own = " ".join([f"{notes[i]['text']} {notes[i].get('may_mean') or ''}" for i in cited if i in notes]
                       + [str((work or {}).get("title") or ""), str((work or {}).get("what") or "")])
        loose = numbers(text) - numbers(own)
        if loose:
            out.append(f"\"{text[:60]}...\" gives {', '.join(map(str, sorted(loose)))}, which the notes it names do "
                       "not say.")
        counts += len(re.findall(r"\b\w+ (?:out )?of (?:your |the )?(?:last )?\d+\b", text))
        if not cited and not (work and any(_speaks_of(work, s) for s in sentences(text))):
            out.append(f"\"{text[:60]}...\" does not say which notes it rests on.")
    if counts > 2:
        out.append("It has more than two counts in it.")
    if title and numbers(title):
        out.append("The title has a number in it.")

    for sentence in [title] + [s for t in texts for s in sentences(t)]:
        wrong = _said_wrong(sentence, everything, may_change=may_change, has_told=has_told)
        if wrong:
            out.append(f"\"{sentence}\" {wrong}.")
        elif (work and work.get("next_idea") and _A_PROBLEM_RX.search(sentence)
              and (_WORKING_RX.search(sentence) or _speaks_of(work, sentence))):
            out.append(f"\"{sentence}\" calls the next idea a problem. It is only the next thing to learn.")
        elif _WORKING_RX.search(sentence):
            if not work:
                out.append(f"\"{sentence}\" says what you are working on, and nothing is settled yet.")
            elif _of_another_topic(work, sentence) and not _speaks_of(work, sentence):
                out.append(f"\"{sentence}\" names a second thing to work on. The only one is: {work['title']}.")
    if work and not any(_speaks_of(work, s) for t in texts for s in sentences(t)):
        out.append(f"It does not say what you are working on: {work['title']}.")

    out += _unsupported_comfort(texts, notes, work)
    out += _left_out(texts, notes)

    # A moment note is mostly the name of a thing that happened -- the day, the
    # colour, the opening, the move. The letter is now REQUIRED to say one of
    # those, so holding it to the ordinary nine-word run turned every letter
    # into "it reads a note out" and dropped all six students to `plain`. A
    # moment may be named; it still may not be recited.
    def runs(text: str, length: int) -> set:
        w = _words(text)
        return {" ".join(w[i:i + length]) for i in range(max(0, len(w) - length + 1))}

    grounds = [(runs(source, length), length)
               for note in notes.values()
               for length in [RECITED_MOMENT if note["id"].startswith("moment.") else COPIED_RUN]
               for source in (note["text"], note.get("may_mean") or "")]
    if any(runs(text, length) & ground for text in texts for ground, length in grounds):
        out.append("It reads a note out word for word. Those words are printed below it already: say what they add "
                   "up to.")
    return out


def good_cards(payload: Mapping[str, Any], brief: Mapping[str, Any]) -> Dict[str, Dict[str, str]]:
    """The model's own readings of a card, keeping only what may be said."""
    notes = {n["id"]: n for n in brief.get("notes") or [] if n.get("card")}
    everything, out = known(brief), {}
    cards = payload.get("cards")
    for id, card in (cards.items() if isinstance(cards, Mapping) else ()):
        id = str(id).strip("[]")
        if id not in notes or not isinstance(card, Mapping):
            continue
        kept = {}
        for field in ("may_mean", "other"):
            text = " ".join(str(card.get(field) or "").split())
            if (text and len(text) <= 220 and _GUESS_RX.search(text.replace("’", "'"))
                    and not numbers(text) - numbers(notes[id]["text"])
                    and not _WORKING_RX.search(text)
                    and not any(_said_wrong(s, everything, may_change=False, has_told=False) for s in sentences(text))):
                kept[field] = text
        if kept:
            out[id] = kept
    return out


# --------------------------------------------------------------------------
# writing it
# --------------------------------------------------------------------------
# A sentence that opens by pointing back cannot be kept once the one before it goes.
_LEANS_BACK_RX = re.compile(r"^(?:that|this|those|these|it|so|and|but|which|then|there|either way|even so)\b", re.I)


def _same(one: str, other: str) -> bool:
    a, b = (" ".join(s.replace("’", "'").split()).strip().rstrip(".").lower() for s in (one, other))
    return bool(a) and bool(b) and (a in b or b in a)


def _salvage(payload: Mapping[str, Any], brief: Mapping[str, Any],
             judged: Sequence[str] = ()) -> Optional[Dict[str, Any]]:
    """The letter with the sentences we cannot send taken out, if what is left stands.

    One bad sentence used to cost the whole letter. Two tries, one objection
    each, and the student got `plain` -- which says less, in nobody's voice,
    about notes that fire for everyone. A letter is mostly sentences nothing is
    wrong with, so the ones that are wrong come out and the rest is read again
    from the top: `violations` has to pass on what is left, so the result is
    held to exactly the standard a first-try letter is, including naming the
    objective, its two-to-four paragraphs and its 45 words. Nothing is
    rewritten here and nothing is softened -- sentences are only removed.

    A sentence that opens by pointing back ("That is why...", "It shows...")
    goes with the one it points at, or what is left would refer to something
    the student cannot see. The title cannot be dropped, so a letter whose
    title is the problem is not salvaged at all. The model's card readings go
    too: they were checked against a letter that no longer exists.
    """
    notes = {n["id"]: n for n in brief.get("notes") or []}
    everything = known(brief)
    may_change = any(n["kind"] == "change" for n in notes.values())
    has_told = any(n["kind"] == "told" for n in notes.values())

    work = brief.get("working_on")

    def send(s: str) -> bool:
        return (_said_wrong(s, everything, may_change=may_change, has_told=has_told) is None
                and not _unsupported_comfort([s], notes, work)
                and not any(_same(s, j) for j in judged))

    title = str(payload.get("title") or "")
    if not send(title):
        return None
    kept = []
    for p in payload.get("paragraphs") or []:
        out, cut = [], False
        for s in sentences(str(p.get("text") or "")):
            if not send(s) or (cut and _LEANS_BACK_RX.match(s)):
                cut = True
                continue
            cut = False
            out.append(s)
        if out:
            kept.append({"text": " ".join(out), "from": list(p.get("from") or [])})
    had = sum(len(sentences(str(p.get("text") or ""))) for p in payload.get("paragraphs") or [])
    left = sum(len(sentences(k["text"])) for k in kept)
    if not kept or left == had:
        # Nothing was cut, so the letter failed on something no cut can fix:
        # too long, or it never named the objective. `plain` is the answer.
        return None
    trimmed = {"title": title, "paragraphs": kept}
    if violations(trimmed, brief):
        return None
    logger.info("journey note: sent a letter with %d of %d sentences taken out", had - left, had)
    return {"title": title.strip().rstrip("."), "paragraphs": [" ".join(k["text"].split()) for k in kept],
            "from": sorted({str(i).strip("[]") for k in kept for i in k["from"]}), "cards": {}}


async def _ask(llm: LLM, system: str, user: str) -> Optional[Dict[str, Any]]:
    try:
        return parse_act_payload(await llm(system, user, model=MODEL, max_tokens=MAX_TOKENS))
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("journey note: %s failed: %s", MODEL, type(exc).__name__)
        return None


async def _call(system: str, user: str, *, model: str, max_tokens: int) -> str:
    from llm_service import call_llm

    return await call_llm(system, user, model=model, max_tokens=max_tokens, reasoning_effort=EFFORT)


def _letter(payload: Mapping[str, Any], cards: Mapping[str, Any]) -> str:
    return "\n\n".join([str(payload.get("title") or ""), *(str(p["text"]) for p in payload["paragraphs"]),
                        *(f"(on the card {id}) {' '.join(c.values())}" for id, c in cards.items())])


async def write(brief: Mapping[str, Any], *, user_id: Optional[str] = None,
                llm: Optional[LLM] = None) -> Optional[Dict[str, Any]]:
    """{"title", "paragraphs", "cards", "from"} once it is checked, or None."""
    from llm_service import usage_context

    llm = llm or _call
    notes = told(brief)
    correction = ""
    last: Optional[Dict[str, Any]] = None       # the newest letter, and the judge's objections to it
    judged: List[str] = []
    with usage_context(surface="journey_note", user_id=user_id):
        for attempt in range(TRIES):
            payload = await _ask(llm, SYSTEM, notes + correction)
            if payload is None:
                continue
            last, judged = dict(payload), []
            wrong = violations(payload, brief)
            if not wrong:
                cards = good_cards(payload, brief)
                said = _letter(payload, cards)
                verdict = await _ask(llm, JUDGE, f"{notes}\n\nWHAT WAS WRITTEN\n{said}")
                if verdict is None or not isinstance(verdict.get("wrong"), list):
                    wrong = ["It could not be checked."]
                else:
                    found = [w for w in verdict["wrong"] if isinstance(w, Mapping) and w.get("sentence")]
                    # A judge that cannot copy a sentence is still objecting to something.
                    spoiled = {id for id, c in cards.items() for w in found
                               if str(w["sentence"]).strip().rstrip(".") in " ".join(c.values())}
                    cards = {id: c for id, c in cards.items() if id not in spoiled}
                    letter = _letter(payload, {})
                    against = [w for w in found
                               if str(w["sentence"]).strip().rstrip(".") in letter
                               or not any(str(w["sentence"]).strip().rstrip(".") in " ".join(c.values())
                                          for c in good_cards(payload, brief).values())]
                    judged = [str(w["sentence"]) for w in against]
                    wrong = [f"\"{w['sentence']}\" {w.get('why') or 'is in no note'}" for w in against]
                    if not wrong:
                        return {"title": str(payload["title"]).strip().rstrip("."),
                                "paragraphs": [" ".join(str(p["text"]).split()) for p in payload["paragraphs"]],
                                "from": sorted({str(i).strip("[]") for p in payload["paragraphs"]
                                                for i in p.get("from") or []}),
                                "cards": cards}
            logger.info("journey note: try %d sent back: %s", attempt + 1, wrong)
            correction = ("\n\nYOU WROTE\n" + json.dumps(payload, ensure_ascii=False)
                          + "\n\nThat cannot be sent:\n" + "\n".join(f"- {w}" for w in wrong[:6])
                          + "\nWrite it again.")
    # Out of tries: keep the sentences nothing is wrong with, if they stand alone.
    return _salvage(last, brief, judged) if last else None


def _lead(how: str, note: Mapping[str, Any]) -> str:
    """One note as a coach would open with it. The counts are on the card below."""
    if not note.get("may_mean") or not note.get("headline"):
        return note["text"]
    head = str(note["headline"]).rstrip(".")
    return f"{how}: {head[:1].lower()}{head[1:]}. {note['may_mean']}"


def plain(brief: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The same letter with no model: short, true, and only from the notes."""
    notes = brief.get("notes") or []
    work, paragraphs = brief.get("working_on"), []

    def first(*kinds: str) -> Optional[Mapping[str, Any]]:
        """The first note of these kinds that is about THIS student.

        A background note is not opened with, and not fallen back to either: an
        opening line that is true of everyone is worse than no opening line,
        and the paragraph about the objective still follows.
        """
        return next((n for n in notes if n["kind"] in kinds and n.get("text") and not n.get("background")), None)

    def moment(*which: str) -> Optional[Mapping[str, Any]]:
        """One real game of his. This is what keeps `plain` from being a form
        letter: it is sent exactly when the model could not be trusted, so it
        has to stand on its own, and a dated game in a named opening does that
        where "you take what they leave" does not."""
        for id in which:
            got = next((n for n in notes if n["id"] == id and n.get("text")), None)
            if got:
                return got
        return None

    good, trouble = first("strength", "preference"), first("difficulty")
    well, went = moment("moment.good", "moment.comeback"), moment("moment.turning", "moment.objective")
    # The clock is said whenever a note says it, here as well as in the written
    # letter: four of six students were losing games on time and no letter
    # mentioned it once.
    clock = next((n for n in notes if n["id"].startswith("time.") and n.get("text")), None)
    games = brief.get("games_read") or 0
    opener = (f"I've read {games} of your games, so I'm starting to know how you play." if games >= 10 else
              f"I've read {games} of your games so far, so I'm only just getting to know you." if games > 1 else
              "I've read one of your games so far, so I'm only just getting to know you." if games else "")
    if well:                             # a game of his, not a line that fits anyone
        opener = f"{opener} Something I liked: {well['text']}".strip()
    elif good:
        opener = f"{opener} {_lead('What I like most so far', good)}".strip()
    if opener:
        paragraphs.append(opener)
    if trouble:
        paragraphs.append(_lead("What I keep coming back to", trouble)
                          + (f" {went['text']}" if went else ""))
    elif went:
        paragraphs.append(f"One I keep thinking about: {went['text']}")
    if clock:
        paragraphs.append(f"One more thing I saw: {clock['text']}")
    if work:
        title = str(work["title"])
        start = "The next thing I'd like to show you is:" if work.get("next_idea") else "Right now we're working on one thing:"
        paragraphs.append(f"{start} {title[:1].lower()}{title[1:]}. {work.get('what') or ''}".strip())
    if not paragraphs:
        return None
    # The difficulty first, because it is the one headline that differs between
    # students: photographed 2026-12-10, five of six plain letters were titled
    # "You keep playing when the game has gone against you", which is the
    # generic strength note nearly everyone has.
    return {"title": next((n["headline"] for n in (trouble, good, well, went) if n and n.get("headline")), None),
            "paragraphs": [" ".join(p.split()) for p in paragraphs],
            "from": [n["id"] for n in (good, trouble, well, went, clock) if n], "cards": {}}


def note_id(note: Mapping[str, Any]) -> str:
    return "n_" + hashlib.sha256(json.dumps([note.get("title"), note.get("paragraphs")]).encode()).hexdigest()[:8]
