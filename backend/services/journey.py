"""Your Chess Journey: what the coach has come to understand about one student.

chessguru_tasks/P2_contract.md is the shape of everything this returns.

  services.journey_evidence   what his games show, as true sentences
  services.journey_note       the coach's letter about them, written and checked
  this module                 puts the two together, keeps the result, and
                              decides when there is something new to say

Nothing here is a new store: the finished page is kept in the student's coach
file (`player_coach_files.journey`), and what he answers goes to
`reflection_sessions`, where every coach already looks for what he has said.

A page load never waits for the AI. It shows what is kept, and when that is out
of date one refresh runs behind it. "What we are working on" is only ever
services.coaching_objective.active_objective, the answer Home and Learn give.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from services import journey_evidence as je
from services import journey_note as jn

logger = logging.getLogger(__name__)

VERSION = "journey.v1"
SURFACE = "journey"                 # reflection_sessions.surface
FEW_GAMES = 5                       # below this the coach does not hold forth
FIRST_LOOK_S = 5.0                  # a first visit waits this long for the cards
TRY_AGAIN_S = 600                   # the same evidence is not read twice in this time
RETRY_NOTE_AFTER = timedelta(hours=1)
SETTLE = timedelta(minutes=2)       # quiet time before a batch of new games is read
CLAIM_FOR = timedelta(minutes=5)
NEW_GAMES_FOR_A_LETTER = 5
MOST_NOTES = 14

_running: Dict[str, asyncio.Task] = {}
_tried: Dict[str, Tuple[str, float]] = {}


def _coll(db: Any) -> Any:
    from services.player_coach_file import COLLECTION

    return db[COLLECTION]


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------
# what his lost games turned on (services.student_evidence, with the moves)
# --------------------------------------------------------------------------
_TURNED_ON = {
    "piece_safety": "a piece of yours could be taken",
    "king_safety": "your king was under attack and you did not deal with it",
    "missed_tactic": "there was something to win and you did not see it",
    "time_management": "your time ran out in a game you were not losing",
}


def losses(games: Sequence[je.Row], rows: je.Moves) -> List[Dict[str, Any]]:
    """Whether one thing turns his losses is services.student_evidence's answer,
    not a second opinion: Coach Chat asks the same function about the same 30
    games, so a student cannot be told two different things. Only how strongly
    to say it, and which boards to show, are decided here."""
    from services.player_coach_habit import HABIT_GAMES
    from services.student_evidence import one_cause, turning_points

    window = games[:HABIT_GAMES]
    lost, found = turning_points(window, rows)
    got = one_cause(lost, found)
    if not got:
        return []
    topic, items = got
    at = [r for r, _ in items if r]
    others = sorted((len(v) for key, v in found.items() if key != topic), reverse=True)
    # Something always comes first. It is the one thing only if it is most of
    # them and well clear of the next; until then it is something he noticed.
    main = len(items) * 5 >= len(lost) * 2 and not (others and len(items) < 2 * others[0])
    return [je.fact(
        "thinking.losses", "thinking", "difficulty" if main else "noticed",
        "One thing keeps turning your games" if main else "Something I noticed in the games you lost",
        f"You lost {len(lost)} of your last {len(window)} games. In {len(items)} of those {len(lost)}, the game turned "
        f"when {_TURNED_ON[topic]}.",
        sure="likely" if main else "wondering",
        other="I haven't found one thing that links the others.", at=at, topic=topic,
        counts=[je.count("Lost games that turned on it", len(items), len(lost), False)],
        how="For each game you lost, I look at the last moment you were still about level, and at the move you played "
            "there.",
        ask=je.ask("Does that match how those games felt?", "Yes, I know that feeling", "No, it surprises me"),
        next={"text": "It is worth a look at one of them together.", "label": "Look at one", "href": None},
        weight=3.5 if main else 2.4)]


# --------------------------------------------------------------------------
# practice, and what has changed since
# --------------------------------------------------------------------------
def learning(objective: Optional[Mapping[str, Any]], practice: Optional[Mapping[str, int]],
             change: Optional[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    from services.progress_student import is_next_idea, title_for

    out: List[Dict[str, Any]] = []
    if objective and practice and practice.get("tried", 0) >= 3:
        tried, alone = practice["tried"], practice["found_alone"]
        able = alone * 2 >= tried
        if not able and is_next_idea(objective):     # a new idea is allowed to be new
            return out
        title = title_for(objective)
        out.append(je.fact(
            "learning.practice", "learning", "learning",
            "You can find it when you are looking for it" if able else "This one still needs some help",
            f"You have tried {tried} practice positions on {title[:1].lower()}{title[1:]}, and found {alone} of them "
            "with no hint.",
            may_mean=("You seem to know the idea. Noticing it in a game, when nobody tells you to look, is a different "
                      "skill, and that is what we are after next." if able else
                      "You may know the idea but not yet what it looks like on the board."),
            other=None if able else "Or the positions were simply hard ones.",
            counts=[je.count("Found with no hint", alone, tried, True)],
            next={"text": "A few more positions will help it stick.", "label": "Practise", "href": "/learn"}, weight=2))
    if change and change.get("fact"):
        really = change.get("status") in ("steadier", "slipping")
        out.append(je.fact(
            "lately.objective", "learning", "change" if really else "lately", change.get("headline") or "",
            f"{change['fact']} {change.get('headline') if really else 'It is too early to say if that is a change.'}",
            sure="likely" if really else "wondering", weight=2.5 if really else 1.5))
    return out


def lately(charts: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Only where lately really looks different from before."""
    out = []
    for chart in charts:
        if chart["too_few"]:
            continue
        was, now = chart["bars"]
        p = was["part"] / was["whole"]
        if min(je.odds(now["part"], now["whole"], p), je.odds(now["part"], now["whole"], p, at_least=False)) < 0.05:
            out.append(je.fact(
                f"lately.{chart['key']}", "learning", "lately", chart["title"],
                f"{chart['what_it_says']} In the {was['games']} games before that it was {was['part']} of "
                f"{was['whole']}. It is early, so that could still be luck.", sure="wondering", weight=2))
    return out


# --------------------------------------------------------------------------
# putting it together
# --------------------------------------------------------------------------
_USE = {
    "thinking.punishes": "So I can ask more of you: not only taking what they give, but making them give it.",
    "judgment.keeps_playing": "That fight is worth keeping. We'll use it earlier in the game too.",
    "preferences.castles": "With your king already safe, we can talk about what to do next.",
}


def _topic(value: Any) -> str:
    from services.student_briefing import _SAME_TOPIC

    return _SAME_TOPIC.get(str(value or ""), str(value or ""))


# Each card offering to look at one is right on its own. Nine of them down a
# page is a tic, not an invitation: photographed 2026-12-10, five to nine
# cards in a row all ended the same way. Only the one or two most worth
# opening keep the offer; the rest say what they see and stop.
MOST_ASKS = 2
_ASK_RX = re.compile(r"\s*(?:Shall we look at one together\?|Let's look at one together\.)\s*$", re.I)


def ask_at_most_twice(cards: Sequence[Dict[str, Any]]) -> None:
    """Leave the offer on the two heaviest cards that have a board to open.

    The field is `what_it_may_mean`: a card is not shaped like a fact note
    (journey_evidence._card). Reading `may_mean` here did nothing at all and
    the test that was meant to catch it passed on an empty list.
    """
    able = [c for c in cards if _ASK_RX.search(str(c.get("what_it_may_mean") or "")) and c.get("at")]
    keep = {id(c) for c in sorted(able, key=lambda c: -c["weight"])[:MOST_ASKS]}
    for card in cards:
        said = str(card.get("what_it_may_mean") or "")
        if not _ASK_RX.search(said) or id(card) in keep:
            continue
        left = _ASK_RX.sub("", said).strip()
        # "I'm not sure why." on its own is a shrug. Either it says something
        # without the offer, or it says nothing and goes.
        card["what_it_may_mean"] = left if len(left) > 20 else None


def gather_facts(games: Sequence[je.Row], rows: je.Moves, listed: Sequence[je.Row], *,
                 objective: Optional[Mapping[str, Any]] = None, practice: Optional[Mapping[str, int]] = None,
                 change: Optional[Mapping[str, Any]] = None,
                 style: Sequence[Mapping[str, str]] = ()) -> Dict[str, Any]:
    """Every fact, and every situation card, for one student. Pure."""
    charts = je.charts(games, rows)
    facts = learning(objective, practice, change) + lately(charts)
    if len(games) >= FEW_GAMES:
        facts += (losses(games, rows) + je.thinking(games, rows) + je.time_use(games, rows)
                  + je.judgment(games, rows) + je.preferences(games, rows)
                  + je.moments(games, rows, objective))
    cards = sorted(je.situations(games, rows, listed), key=lambda c: -c["weight"])
    ask_at_most_twice(cards)
    facts += je.style(style, facts)
    if objective:
        from services.progress_student import is_next_idea

        if is_next_idea(objective):       # the next thing to learn is not something he gets wrong
            own = _topic(objective.get("topic_key"))
            facts = [f for f in facts if not (f["kind"] in ("difficulty", "noticed", "lately")
                                              and own in (_topic(f["topic"]), _topic(f["id"].split(".")[-1])))]
    return {"facts": sorted(facts, key=lambda f: -f["weight"]), "charts": charts,
            "cards": cards,
            "moves": je.good_moves(games, rows)}


# Notes that say something true of almost any student. Measured across 25
# students: six of the eight notes in the average letter were word for word
# the same for everyone, which is how six letters came out interchangeable.
# They are not wrong and they stay on the page -- they are just not news about
# THIS student, so they go last and the letter may not be built on one.
_BACKGROUND = {"preferences.style", "preferences.openings", "strength.saved", "strength.took"}


def is_background(fact: Mapping[str, Any]) -> bool:
    """Is this note true of almost anyone? Every situation card is: with the
    cards neutral, each one is a plainly-said count of a kind of position that
    every student has, and the page prints all of them anyway."""
    return (fact["id"] in _BACKGROUND or fact["dimension"] == "situations"
            or fact["id"].startswith("work.in_games"))


def _as_insight(card: Mapping[str, Any]) -> Dict[str, Any]:
    """What happened, and never a difficulty: nothing here says why.

    Every card is "noticed", never a strength, and its own title is the
    headline. The old headline table said the verdict out loud -- "When you
    get ahead, you usually win" against "Some winning games get away" for the
    same card, picked by whether 62% or 71% of them were won -- so when the
    cards went neutral (`je.situations`) it went with them. This is the only
    way a card reaches the coach's note, so the note cannot call a count good
    or bad either.

    No `counts` either, and that is not the count being dropped: the card keeps
    its own part and whole, `card["what_i_see"]` says them in words, and that
    sentence is what the note is written from. `je.count` carries a `good` flag
    that paints the fraction green or amber (PlayerBehind.jsx), and there is no
    third value for "neither" -- so a card has no business filling one in.
    """
    return je.fact(
        f"situation.{card['key']}", "situations", "noticed", card["title"], card["what_i_see"],
        sure="likely", may_mean=card["what_it_may_mean"], at=card["at"], weight=card["weight"])


# One good one is praised. "You know when a piece can stay" is not, while pieces are the work.
_KEEPS_SAFE = ("strength.left", "strength.saved")


def arrange(got: Mapping[str, Any], *, objective: Optional[Mapping[str, Any]],
            earlier: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """Which fact goes where, so that nothing is said twice on one page.

    Difficulties, likings and open questions go to The Player Behind the Moves;
    what he does well goes to strengths, unless its dimension would be empty.
    `earlier` is the v1 strengths list.

    No situation card is promoted here any more. The card that used to lead
    this section was chosen by colour -- the first "watch" card, else the first
    "good" one -- and `je.situations` no longer paints any, because the shares
    behind the colours were arbitrary. Promoting one by weight instead would
    put it back on the strength of the same numbers, so none is promoted: the
    cards all stay in their own section, and this section carries no
    "situations" dimension. (Its fifth entry in `je.DIMENSIONS` is now only
    reached by the brief, through `_as_insight`.)
    """
    from services.progress_student import is_next_idea

    own = _topic((objective or {}).get("topic_key"))
    ids = {f["id"] for f in got["facts"]}
    facts = list(got["facts"])
    chosen, strengths = [], []
    for key, _ in je.DIMENSIONS:
        mine = [f for f in facts if f["dimension"] == key and not f["id"].startswith("lately.")]
        show = [f for f in mine if f["kind"] != "strength"][:3 if key == "preferences" else 2] or [f for f in mine if f["kind"] == "strength"][:1]
        chosen += show
        strengths += [f for f in mine if f["kind"] == "strength" and f not in show]
    # Never praise the very thing the page says to work on.
    strengths = [f for f in strengths if not own or _topic(f["topic"]) != own]
    moves = [{**m, **m["once"]} if m["id"] in _KEEPS_SAFE and own == "piece_safety" and not is_next_idea(objective)
             else m for m in got["moves"]]
    level = [e for e in earlier if e["kind"] == "level"
             and not (e["text"].startswith("When they slip") and "thinking.punishes" in ids)]
    return {"insights": chosen, "situation_cards": list(got["cards"]),
            "strong_facts": strengths, "good_moves": moves, "level": level,
            "moments": [e for e in earlier if e["kind"] == "moment"] if not moves else []}


def _examples_for(rows: Sequence[je.Row], most: int = 2) -> List[je.Row]:
    """The moves worth showing: one a game, those the board can explain first."""
    out, games = [], set()
    for row in sorted(rows, key=lambda r: je.loose_piece(r) is None):
        if row.get("game_id") not in games:
            games.add(row.get("game_id"))
            out.append(row)
        if len(out) >= most:
            break
    return out


def _key(row: je.Row) -> Tuple[Any, Any]:
    return row.get("game_id"), row.get("move_number")


async def _better_moves(db: Any, wanted: Sequence[je.Row]) -> Dict[Tuple[Any, Any], str]:
    """The engine's move for a few positions: a handful of games, by id."""
    ids = list({r["game_id"] for r in wanted})[:20]
    if not ids:
        return {}
    numbers = list({r["move_number"] for r in wanted})
    found = await db.game_analyses.aggregate([
        {"$match": {"game_id": {"$in": ids}}},
        {"$project": {"_id": 0, "game_id": 1, "rows": {"$map": {
            "input": {"$filter": {"input": {"$ifNull": ["$stockfish_analysis.move_evaluations", []]}, "as": "m",
                                  "cond": {"$and": [{"$in": ["$$m.move_number", numbers]},
                                                    {"$ne": ["$$m.is_opponent_move", True]}]}}},
            "as": "m", "in": {"n": "$$m.move_number", "fen": "$$m.fen_before", "best": "$$m.best_move"}}}}},
    ]).to_list(None)
    at = {(d["game_id"], m.get("n")): m for d in found for m in d.get("rows") or []}
    # The stored position has to be the one we are about to draw.
    return {_key(r): str(at[_key(r)]["best"]) for r in wanted if _key(r) in at and at[_key(r)].get("best")
            and str(at[_key(r)].get("fen")).split()[:2] == str(r.get("fen_before")).split()[:2]}


def rows_to_show(plan: Mapping[str, Any]) -> List[je.Row]:
    return ([r for f in plan["insights"] for r in _examples_for(f["at"])]
            + [r for c in plan["situation_cards"] for r in _examples_for(c["at"], 1)])


def draw(plan: Mapping[str, Any], games: Sequence[je.Row], better: Mapping[Tuple[Any, Any], str],
         answers: Mapping[str, str] = {}) -> Dict[str, Any]:
    """The contract's `player`, `situations` and `strengths`."""
    by_id = {g["game_id"]: g for g in games}

    def show(rows: Sequence[je.Row], most: int = 2) -> List[Dict[str, Any]]:
        return [e for e in (je.example(r, by_id.get(r["game_id"]), text=r.get("said"), good=bool(r.get("good")),
                                       better_san=better.get(_key(r)))
                            for r in _examples_for(rows, most)) if e]

    dimensions = []
    for key, title in je.DIMENSIONS:
        insights = []
        for f in plan["insights"]:
            if f["dimension"] != key:
                continue
            boards = show(f["at"])
            step = dict(f["next"]) if f["next"] else None
            if step and not step.get("href"):
                step["href"] = boards[0]["href"] if boards else None
            said, sure = answers.get(f["id"]), f["sure"]
            asked = None
            if f["ask"]:
                # "Let's look together" needs something to look at.
                choices = [a for a in f["ask"]["answers"] if boards or a["key"] != "unsure"]
                asked = {**f["ask"], "answers": choices, "answered": said, "thanks": _thanks(f["ask"], said) if said else None}
            insights.append({
                "id": f["id"], "headline": f["headline"], "what_i_see": f["text"], "what_it_may_mean": f["may_mean"],
                "other_reading": f["other"], "sure": sure, "sure_text": je.SURE[sure], "counts": f["counts"],
                "how_counted": f["how"], "examples": boards, "next": step, "ask": asked})
        if insights:
            dimensions.append({"key": key, "title": title, "insights": insights})

    strengths = []
    for s in plan["good_moves"]:
        boards = [e for e in (je.example(r, by_id.get(r["game_id"]), text=t, good=True) for r, t in s["at"]) if e]
        strengths.append({**{k: s[k] for k in ("id", "kind", "headline", "why_it_was_good", "how_we_use_it", "text")},
                          "examples": boards, "href": boards[0]["href"] if boards else None})
    for f in plan["strong_facts"]:
        boards = show(f["at"], 3)
        strengths.append({"id": f["id"], "kind": "recurring", "headline": f["headline"], "text": f["text"],
                          "why_it_was_good": f["may_mean"], "how_we_use_it": _USE.get(f["id"]), "examples": boards,
                          "href": boards[0]["href"] if boards else None})
    for i, old in enumerate(plan["level"]):
        strengths.append({"id": f"strength.level.{i}", "kind": "recurring", "headline": None, "text": old["text"],
                          "why_it_was_good": None, "how_we_use_it": None, "examples": [], "href": None})
    for i, old in enumerate(plan["moments"]):
        strengths.append({"id": f"strength.moment.{i}", "kind": "moment", "headline": None, "text": old["text"],
                          "why_it_was_good": None, "how_we_use_it": None, "examples": [], "href": old["href"]})
    for s in strengths:
        s["kind_text"] = "Something you do well" if s["kind"] == "recurring" else "A good decision"
    strengths.sort(key=lambda s: s["kind"] != "recurring")

    situations = []
    for c in plan["situation_cards"]:
        boards = show(c["at"], 1)
        situations.append({**{k: v for k, v in c.items() if k not in ("at", "weight")},
                           "example": boards[0] if boards else None})
    return {"player": {"title": "The player behind the moves", "dimensions": dimensions} if dimensions else None,
            "situations": situations, "strengths": strengths}


# --------------------------------------------------------------------------
# what the coach is told
# --------------------------------------------------------------------------
def make_brief(plan: Mapping[str, Any], got: Mapping[str, Any], *, objective: Optional[Mapping[str, Any]],
               development: Optional[Mapping[str, Any]], noticed: Optional[str], games_read: int,
               answers: Sequence[Mapping[str, Any]] = (), before: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    from services.progress_student import is_next_idea, title_for

    on_card = {f["id"] for f in plan["insights"]}
    rest = [f for f in got["facts"] if f["id"] not in on_card]
    cards = [_as_insight(c) for c in got["cards"]]
    seen = {f["id"] for f in got["facts"]}
    facts = [f for f in plan["insights"] + rest if f["id"] in seen] + [c for c in cards if c["id"] not in seen]
    facts += [je.fact(m["id"], "judgment", "strength", m["headline"],
                      f"{m['headline']}. " + (m["text"] if m["kind"] == "recurring" else
                                              "I saw it in one of your games."),
                      weight=2.2 if m["kind"] == "recurring" else 1) for m in plan["good_moves"]]
    facts += [je.fact(f"strength.level.{i}", "judgment", "strength", "", s["text"], weight=2)
              for i, s in enumerate(plan["level"])]
    facts.sort(key=lambda f: (is_background(f), -f["weight"]))
    old = (before or {}).get("heard") or {}
    notes = [{"id": f["id"], "kind": f["kind"], "headline": f["headline"], "text": f["text"], "sure": f["sure"],
              "may_mean": f["may_mean"], "other": f["other"], "card": f["id"] in on_card,
              "background": is_background(f),
              "new": bool(old) and f["id"] not in old} for f in facts[:MOST_NOTES]]
    if noticed:
        notes.append({"id": "noticed.habit", "kind": "noticed", "sure": "likely", "text": noticed})
    current = next((o for o in (development or {}).get("objectives") or [] if isinstance(o, Mapping)
                    and o.get("state") == "current"), None)
    for part in ("understood", "with_help", "alone", "in_games"):
        for i, step in enumerate((current or {}).get(part) or []):
            if isinstance(step, Mapping) and step.get("text") and i < 2:
                notes.append({"id": f"work.{part}.{i}", "kind": "learning", "sure": "likely", "text": step["text"]})
    # Lane DEVELOPMENT's own shape: one entry per kind of evidence.
    for kind in (current or {}).get("evidence") or []:
        if (isinstance(kind, Mapping) and kind.get("text") and kind.get("state") not in ("nothing_yet", "unknown")
                and kind.get("key") in ("understood", "with_help", "alone", "in_games")):
            notes.append({"id": f"work.{kind['key']}", "kind": "learning", "sure": "likely", "text": kind["text"]})
    for a in answers:
        notes.append({"id": f"told.{a['insight']}", "kind": "told", "sure": "likely",
                      "text": f"You asked: \"{a['question']}\" They said: \"{a['said']}\""})
    work = None
    if objective:
        work = {"topic": objective.get("topic_key"), "title": title_for(objective),
                "what": objective.get("what_to_do") or "", "next_idea": is_next_idea(objective)}
    letter = (before or {}).get("note") or {}
    return {"notes": notes, "working_on": work, "games_read": games_read,
            "previous": letter.get("paragraphs") if letter.get("status") == "coach" else None}


def noticed_habit(doc: Optional[Mapping[str, Any]], objective: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The coach file's habit, when it is NOT what they are working on.

    On some accounts the two differ (Mohit's, 10 Dec: king safety against
    missed tactics). The objective wins everywhere; the habit is something
    the coach has noticed, and is said in those words.
    """
    from services.coaching_objective import habit_is_about

    habit = (doc or {}).get("habit") or {}
    label = str(habit.get("label") or "").strip().rstrip(".")
    if not label or not objective or habit_is_about(habit, objective.get("topic_key")):
        return None
    if _topic(habit.get("practice_key") or habit.get("kind")) == _topic(objective.get("topic_key")):
        return None
    got = habit.get("measured") or {}
    n, of = got.get("games"), got.get("window_games")
    often = f", in {n} of your last {of} games" if isinstance(n, int) and isinstance(of, int) and n else ""
    return f"Something else you have noticed, and are NOT working on now: {label}{often}."


# --------------------------------------------------------------------------
# is there something new to say?
# --------------------------------------------------------------------------
_COUNTS_RX = re.compile(r"\b(?:\d+(?: times?)?|once|twice)\b")


def words_key(brief: Mapping[str, Any]) -> str:
    """Changes when what the coach would SAY changes, not when a count moves by one.

    A moment note is left out altogether. It names one dated game, so it changes
    every time he plays, and keying on it would buy a new letter every evening --
    a bill, and a letter that says the same thing about a different Tuesday.
    What the coach would say changes when the counts and habits change; which
    game he reaches for to show it does not.
    """
    said = [[n["id"], n["kind"], n.get("headline"), n.get("sure")] for n in brief["notes"]
            if not n["id"].startswith(("told.", "work.", "moment."))]
    heard = [_COUNTS_RX.sub("#", n["text"]) for n in brief["notes"] if n["id"].startswith(("told.", "work."))]
    work = brief["working_on"] or {}
    return hashlib.sha256(json.dumps([sorted(said, key=str), heard, work.get("topic"), work.get("what"), *(["next"] if work.get("next_idea") else [])],
                                     default=str).encode()).hexdigest()[:16]


def needs_a_letter(saved: Optional[Mapping[str, Any]], brief: Mapping[str, Any], games_read: int) -> bool:
    note = (saved or {}).get("note")
    if not note or note.get("status") != "coach":
        return True
    if saved.get("words_key") != words_key(brief):
        return True
    if games_read - (saved.get("letter_games") or 0) >= NEW_GAMES_FOR_A_LETTER:
        return True
    # A count in the letter must still be the count on the card below it.
    # `jn.numbers` counts neither a move number nor a date, so a moment note
    # cannot make a stale count look fresh, and a letter that names the day of
    # a game does not look stale for saying so.
    return bool(jn.numbers(" ".join(note["paragraphs"])) - jn.numbers(jn.known(brief)))


def _why_now(saved: Optional[Mapping[str, Any]], brief: Mapping[str, Any], games_read: int) -> Optional[str]:
    if not (saved or {}).get("note"):
        return None
    new = games_read - (saved.get("letter_games") or 0)
    if new > 0:
        return "your last game" if new == 1 else f"your last {new} games"
    heard = set(saved.get("heard") or {})
    fresh = [n["id"] for n in brief["notes"] if n["id"] not in heard]
    if any(i.startswith("told.") for i in fresh):
        return "what you told me"
    return "the work you've done" if any(i.startswith("work.") for i in fresh) else None


# --------------------------------------------------------------------------
# reading and keeping
# --------------------------------------------------------------------------
async def _answers(db: Any, user_id: str) -> List[Dict[str, Any]]:
    """What he has answered on this page, newest first, one per question."""
    found = await db.reflection_sessions.find(
        {"user_id": user_id, "surface": SURFACE},
        {"_id": 0, "insight": 1, "answer": 1, "question": 1, "coaching": 1, "updated_at": 1}).to_list(100)
    found.sort(key=lambda a: str(a.get("updated_at") or ""), reverse=True)
    out, seen = [], set()
    for a in found:
        if a.get("insight") and a["insight"] not in seen:
            seen.add(a["insight"])
            out.append({"insight": a["insight"], "answer": a.get("answer"), "question": a.get("question"),
                        "said": (a.get("coaching") or {}).get("student_option") or ""})
    return out


# Being unsure is an answer. It is not the same answer as naming a cause, and
# the coach is told which it was.
_UNSURE = {"not_sure", "none_of_these"}


async def _told(db: Any, user_id: str) -> List[Dict[str, Any]]:
    """What he has said anywhere, newest first: the question, and his own words.

    Not only on this page. `_answers` above reads `reflection_sessions` with
    surface "journey", and production holds 0 such documents (checked 10 Dec
    2026): nobody has ever answered a question here, so the `told.` notes and
    the "what you told me" reason have never once fired for anybody.

    What students HAVE answered is the question under a game review, stored
    with no surface at all, as `reflection_kind: "game_review_event"`:
    `prompt.question`, `prompt.options` for the labels, and the answer at
    `response.selected_option_id`. Measured the same day: 14 of those
    documents and 2 `player_accepted_causes`, every one of them from a single
    account. So for almost every student this adds nothing -- which is a fact
    about how little we have asked them, not a reason to leave the one
    student's answers out of his own letter.

    `coaching_conversation` documents are left alone: they carry neither a
    prompt nor a response, so there is nothing in them to quote.
    """
    found = await db.reflection_sessions.find(
        {"user_id": user_id, "reflection_kind": "game_review_event"},
        {"_id": 0, "prompt": 1, "response": 1, "game_id": 1, "updated_at": 1}).to_list(40)
    found.sort(key=lambda a: str(a.get("updated_at") or ""), reverse=True)
    out, seen = [], set()
    for a in found:
        prompt, said = a.get("prompt") or {}, (a.get("response") or {}).get("selected_option_id")
        question = str(prompt.get("question") or "").strip()
        label = next((str(o.get("label") or "") for o in prompt.get("options") or []
                      if isinstance(o, Mapping) and o.get("id") == said), "")
        key = str(prompt.get("event_id") or prompt.get("prompt_id") or a.get("game_id") or "")
        if not question or not said or not label or key in seen:
            continue
        seen.add(key)
        out.append({"insight": f"said.{key}", "answer": None, "question": question,
                    "said": label if said not in _UNSURE else f"{label} (they were not sure)"})
    return out


async def evidence_key(db: Any, user_id: str, base: Mapping[str, Any], answers: Sequence[Mapping[str, Any]]) -> str:
    """Changes when there is something to read again. Two small reads."""
    newest = await db.games.find_one({"user_id": user_id, "is_analyzed": True}, {"_id": 0, "game_id": 1},
                                     sort=[("played_at_utc", -1)])
    objective = base.get("objective") or {}
    return hashlib.sha256(json.dumps([
        VERSION, (newest or {}).get("game_id"), (base.get("games") or {}).get("read"), objective.get("topic_key"),
        objective.get("what_to_do"), (base.get("development") or {}).get("evidence_key"),
        [(a["insight"], a["answer"]) for a in answers], base.get("practice")], default=str).encode()).hexdigest()[:16]


async def _sections(db: Any, user_id: str, base: Mapping[str, Any], answers: Sequence[Mapping[str, Any]],
                    saved: Optional[Mapping[str, Any]], *, visit: bool = False) -> Dict[str, Any]:
    """Everything but the AI's words. `visit`: somebody is waiting, so no game_analyses."""
    listed, rows = await je.read_games(db, user_id)
    games = je.with_moves(listed, rows)
    objective = base.get("objective")
    style: Sequence[Mapping[str, str]] = ()
    try:
        from services.behaviour_profile import build_profile, compute_traits

        seen = await compute_traits(db, user_id, moves=[r for rs in rows.values() for r in rs],
                                    trades_in=[] if visit else list(rows))
        style = build_profile(**seen)["lines"]
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("journey: how he plays is unavailable (%s)", type(exc).__name__)

    def think() -> Tuple[Dict[str, Any], Dict[str, Any]]:
        got = gather_facts(games, rows, listed, objective=objective, practice=base.get("practice"),
                           change=base.get("change"), style=style)
        return got, arrange(got, objective=objective, earlier=base.get("strengths") or [])

    got, plan = await asyncio.to_thread(think)            # boards: off the event loop
    try:
        better = {} if visit else await _better_moves(db, rows_to_show(plan))
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("journey: better moves unavailable (%s)", type(exc).__name__)
        better = {}
    page = await asyncio.to_thread(draw, plan, games, better, {a["insight"]: a["answer"] for a in answers})
    doc = await _coll(db).find_one({"user_id": user_id}, {"_id": 0, "habit": 1})
    brief = make_brief(plan, got, objective=objective, development=base.get("development"),
                       # The number the letter may claim is the number of games
                       # whose moves were actually read (je.GAMES_READ caps it at
                       # 60), not every game on the account. A student with 890
                       # imported games was being told "I've read 890 of your
                       # games" by a coach who had looked at 60. The letter-due
                       # logic below keeps using the total, or it would freeze.
                       noticed=noticed_habit(doc, objective), games_read=len(games),
                       answers=[a for a in answers if a.get("answer") != "unsure"], before=saved)
    return {**page, "charts": got["charts"], "brief": brief}


def _as_note(words: Mapping[str, Any], status: str, page: Mapping[str, Any], because: Optional[str],
             when: datetime) -> Dict[str, Any]:
    links = []
    for d in (page.get("player") or {}).get("dimensions") or []:
        for i in d["insights"]:
            if i["id"] in (words.get("from") or []) and i["examples"] and not links:
                links.append({"label": "See a game I mean", "href": i["examples"][0]["href"]})
    note = {"status": status, "title": words.get("title"), "paragraphs": words["paragraphs"],
            "written_at": when, "because_of": because, "links": links}
    return {"id": jn.note_id(note), **note}


def _with_readings(player: Optional[Dict[str, Any]], cards: Mapping[str, Mapping[str, str]],
                   heard: Mapping[str, str] = {}) -> None:
    """The model's own reading of a card, kept from the letter that was written.

    Only where the card still says what it said then. `heard` holds each note's
    words at the time (`refresh`), and the readings are kept across refreshes
    while the counts underneath move -- so "one move in 6 is a big mistake, and
    I wonder if the move simply feels obvious" went on sitting under a card
    that had come to say one move in 9. A reading is about the words it was
    written for, and when they change it is simply gone until the next letter.
    """
    for d in (player or {}).get("dimensions") or []:
        for i in d["insights"]:
            mine = cards.get(i["id"]) or {}
            if heard and heard.get(i["id"]) != i["what_i_see"]:
                continue
            i["what_it_may_mean"] = mine.get("may_mean") or i["what_it_may_mean"]
            i["other_reading"] = mine.get("other") or i["other_reading"]


async def refresh(db: Any, user_id: str, base: Optional[Mapping[str, Any]] = None, *,
                  llm: Optional[jn.LLM] = None) -> Optional[Dict[str, Any]]:
    """Read the evidence again, write the letter if it would say something new, and keep both."""
    from services import player_coach_file as pcf

    if base is None:
        from services.progress_student import read_base

        base = await read_base(db, user_id)
    games_read = (base.get("games") or {}).get("read") or 0
    if not games_read:
        return None
    doc = await _coll(db).find_one({"user_id": user_id}, {"_id": 0, "schema_version": 1, "journey": 1})
    if not doc or doc.get("schema_version") != pcf.SCHEMA_VERSION:
        # The page is kept in the coach file, so there has to be one.
        await pcf.build_and_store(db, user_id)
        doc = await _coll(db).find_one({"user_id": user_id}, {"_id": 0, "journey": 1})
    now = _now()
    claim = await _coll(db).update_one(
        {"user_id": user_id, "$or": [{"journey_claim": {"$exists": False}},
                                     {"journey_claim": {"$lt": now - CLAIM_FOR}}]},
        {"$set": {"journey_claim": now}})
    if not getattr(claim, "modified_count", 1):
        return None                                    # another process is already on it
    try:
        saved = (doc or {}).get("journey") or None
        if saved and saved.get("version") != VERSION:
            saved = None
        # Both: what he answered here, and what he has told us anywhere else.
        answers = await _answers(db, user_id) + await _told(db, user_id)
        key = await evidence_key(db, user_id, base, answers)
        page = await _sections(db, user_id, base, answers, saved)
        brief = page.pop("brief")
        out = {"version": VERSION, "key": key, "built_at": now, **page}
        kept = ("note", "words_key", "letter_games", "heard", "cards")
        out.update({k: saved[k] for k in kept if saved and k in saved})
        if needs_a_letter(saved, brief, games_read):
            enough = games_read >= FEW_GAMES and len(brief["notes"]) >= 3
            words = await jn.write(brief, user_id=user_id, llm=llm) if enough else None
            good = (saved or {}).get("note")
            if words:
                out["note"] = _as_note(words, "coach", page, _why_now(saved, brief, games_read), now)
                out.update(words_key=words_key(brief), letter_games=games_read, cards=words["cards"],
                           heard={n["id"]: n["text"] for n in brief["notes"]})
            elif not good or good.get("status") != "coach":
                easy = jn.plain(brief)
                out["note"] = _as_note(easy, "plain", page, None, now) if easy else None
            # else: the last good letter stays.
            out["retry_note_after"] = now + RETRY_NOTE_AFTER if enough and not words else None
        _with_readings(out.get("player"), out.get("cards") or {}, out.get("heard") or {})
        await _coll(db).update_one({"user_id": user_id}, {"$set": {"journey": out}})
        return out
    finally:
        await _coll(db).update_one({"user_id": user_id}, {"$unset": {"journey_claim": ""}})


def _start(db: Any, user_id: str, key: str) -> bool:
    """One refresh behind the page. True while one is running."""
    task = _running.get(user_id)
    if task and not task.done():
        return True
    tried = _tried.get(user_id)
    if tried and tried[0] == key and time.monotonic() - tried[1] < TRY_AGAIN_S:
        return False
    if len(_tried) > 5000:
        _tried.clear()
    _tried[user_id] = (key, time.monotonic())

    async def run() -> None:
        try:
            await refresh(db, user_id)
        except Exception:                                      # noqa: BLE001
            logger.exception("journey: refresh failed for %s", user_id)
        finally:
            _running.pop(user_id, None)

    _running[user_id] = asyncio.create_task(run())
    return True


EMPTY = {"note": None, "player": None, "situations": [], "charts": [], "strengths": []}


def _public_note(note: Optional[Mapping[str, Any]], updating: bool) -> Optional[Dict[str, Any]]:
    from services.progress_student import _day, _when

    if not note:
        return None
    return {**{k: v for k, v in note.items() if k != "written_at"}, "updating": updating,
            "written_on": _day(_when(note.get("written_at")))}


async def for_page(db: Any, user_id: str, base: Mapping[str, Any]) -> Dict[str, Any]:
    """The contract's note, player, situations, strengths and charts. Never waits for the AI."""
    games = base.get("games")
    if games and not games.get("read"):
        return dict(EMPTY)
    doc = await _coll(db).find_one({"user_id": user_id}, {"_id": 0, "journey": 1})
    saved = (doc or {}).get("journey")
    if saved and saved.get("version") != VERSION:
        saved = None
    if not games and not saved:
        return dict(EMPTY)
    answers = await _answers(db, user_id) + await _told(db, user_id)
    if not games:                                      # they could not be read just now: what is kept still holds
        page, updating = saved, False
    elif saved:
        key = await evidence_key(db, user_id, base, answers)
        from services.progress_student import _when

        again = saved.get("retry_note_after")
        stale = saved.get("key") != key or bool(again and _when(again) < _now())
        page, updating = saved, _start(db, user_id, key) if stale else False
    else:
        key = await evidence_key(db, user_id, base, answers)
        try:
            page = await asyncio.wait_for(_sections(db, user_id, base, answers, None, visit=True), FIRST_LOOK_S)
            easy = jn.plain(page["brief"])
            page["note"] = _as_note(easy, "plain", page, None, _now()) if easy else None
        except asyncio.TimeoutError:
            page = dict(EMPTY)
        updating = _start(db, user_id, key)
    out = {k: page.get(k) if page.get(k) is not None else EMPTY[k] for k in EMPTY}
    said = {a["insight"]: a["answer"] for a in answers}
    for d in (out["player"] or {}).get("dimensions") or []:
        for i in d["insights"]:
            if i.get("ask"):
                i["ask"].update(answered=said.get(i["id"]),
                                thanks=_thanks(i["ask"], said[i["id"]]) if i["id"] in said else None)
    out["note"] = _public_note(out["note"], updating)
    return out


# --------------------------------------------------------------------------
# he answers
# --------------------------------------------------------------------------
def _thanks(asked: Mapping[str, Any], answer: Optional[str]) -> str:
    return {"yes": "Thanks, that helps me understand.", "no": "Good to know. I'll keep that in mind.",
            "unsure": "Let's look at one together."}.get(str(answer), "Thanks.")


async def answer(db: Any, user_id: str, insight_id: str, said: str) -> Optional[Dict[str, Any]]:
    """Keep what he said where every coach looks for it. None if there is no such question.

    Same store and same kind as services.first_discovery.remember, so Game
    Review, Play With Coach and Coach Chat read it too.
    """
    from services.coaching_conversation_runtime import REFLECTION_KIND, _evidence_class

    doc = await _coll(db).find_one({"user_id": user_id}, {"_id": 0, "journey.player": 1})
    insight = next((i for d in (((doc or {}).get("journey") or {}).get("player") or {}).get("dimensions") or []
                    for i in d["insights"] if i["id"] == insight_id and i.get("ask")), None)
    label = next((a["label"] for a in (insight or {}).get("ask", {}).get("answers") or [] if a["key"] == said), None)
    if label is None:
        return None
    example = (insight["examples"] or [{}])[0]
    now = _now()
    rid = f"{SURFACE}_{insight_id}_{user_id}"
    question = insight["ask"]["question"]
    await db.reflection_sessions.update_one(
        {"reflection_id": rid},
        {"$set": {"reflection_id": rid, "schema_version": VERSION, "reflection_kind": REFLECTION_KIND,
                  "surface": SURFACE, "user_id": user_id, "updated_at": now, "insight": insight_id, "answer": said,
                  "question": question, "evidence_class": await _evidence_class(db, user_id),
                  "coaching": {"about": f"how they play ({question})", "position_fen": example.get("fen") or "",
                               "input_mode": "options",
                               # "Let's look together" is a wish, not an answer about himself.
                               "student_option": "" if said == "unsure" else label}},
         "$setOnInsert": {"created_at": now}}, upsert=True)
    return {"saved": True, "thanks": _thanks(insight["ask"], said),
            "href": example.get("href") if said == "unsure" else None}


TYPED_MOST = 2000


async def said_back(db: Any, user_id: str, question_id: str, question: str, said: str) -> Dict[str, Any]:
    """The student typed an answer in their own words, at the end of their story.

    `answer` above takes one of the question's own option keys and refuses
    anything else: it is a form. This is the other kind -- the coach asked
    and the student wrote. It lands in the same store, the same kind and the
    same surface, so Game Review, Play With Coach and Coach Chat read it
    exactly as they read a picked option; `input_mode` is what tells them
    apart. Nothing here grades, scores or parses the words.
    """
    from services.coaching_conversation_runtime import REFLECTION_KIND, _evidence_class

    words = " ".join(str(said).split())[:TYPED_MOST]
    if not words:
        raise ValueError("nothing was said")
    now = _now()
    rid = f"{SURFACE}_typed_{question_id}_{user_id}"
    await db.reflection_sessions.update_one(
        {"reflection_id": rid},
        {"$set": {"reflection_id": rid, "schema_version": VERSION, "reflection_kind": REFLECTION_KIND,
                  "surface": SURFACE, "user_id": user_id, "updated_at": now, "insight": question_id,
                  "answer": words, "question": question,
                  "evidence_class": await _evidence_class(db, user_id),
                  "coaching": {"about": f"how they play ({question})", "position_fen": "",
                               "input_mode": "typed", "student_option": words}},
         "$setOnInsert": {"created_at": now}}, upsert=True)
    # No promise about what happens next: whether a later surface actually
    # reads this is not something this function can know.
    return {"saved": True, "thanks": "Thank you — that is good to know."}


# --------------------------------------------------------------------------
# a game has been read (called by the analysis, see P2_contract.md section 12)
# --------------------------------------------------------------------------
def _due(user_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    return {"user_id": user_id, "journey": {"$exists": True}}, {"$set": {"journey_due": _now()}}


def mark_due_sync(db: Any, user_id: str) -> None:
    """From the analysis worker (pymongo). One small write; never raises."""
    try:
        from services.player_coach_file import COLLECTION

        db[COLLECTION].update_one(*_due(user_id))
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("journey: could not mark %s (%s)", user_id, type(exc).__name__)


async def mark_due(db: Any, user_id: str) -> None:
    """The same from the API process (motor)."""
    try:
        await _coll(db).update_one(*_due(user_id))
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("journey: could not mark %s (%s)", user_id, type(exc).__name__)


async def refresh_due(db: Any, now: Optional[datetime] = None) -> int:
    """Refresh the students whose games have all been read. Returns how many."""
    now = now or _now()
    waiting = await _coll(db).find({"journey_due": {"$lt": now - SETTLE}},
                                   {"_id": 0, "user_id": 1, "journey_due": 1}).to_list(20)
    done = 0
    for row in waiting:
        user_id = row["user_id"]
        if await db.analysis_queue.count_documents(
                {"user_id": user_id, "status": {"$in": ["pending", "processing"]}}):
            continue
        # Whoever takes the mark off does the work; a mark made since stays on.
        taken = await _coll(db).update_one({"user_id": user_id, "journey_due": row["journey_due"]},
                                           {"$unset": {"journey_due": ""}})
        if not getattr(taken, "modified_count", 1):
            continue
        try:
            await refresh(db, user_id)
            done += 1
        except Exception:                                      # noqa: BLE001
            logger.exception("journey: refresh failed for %s", user_id)
    return done


async def due_loop(db: Any, every_s: float = 60.0) -> None:
    try:
        await _coll(db).create_index("journey_due", sparse=True, name="pcf_journey_due")
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("journey: no index on journey_due (%s)", type(exc).__name__)
    while True:
        await asyncio.sleep(every_s)
        try:
            await refresh_due(db)
        except Exception:                                      # noqa: BLE001
            logger.exception("journey: due loop")
