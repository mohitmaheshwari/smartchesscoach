"""What the diagnostic has seen this student do, idea by idea.

The one reader of the saved diagnostic answers. Home, Progress and the coach
all ask here; nobody else reads `diagnostic_sessions` or
`diagnostic_probe_attempts` to decide what a student knows.

    reading = await load_diagnostic_reading(db, user_id)

It reads and never writes. Everything is worked out from the saved answers each
time, so runs taken months ago, unfinished runs and the first lesson all count.

The rules, in one place:
  * One miss is a question. A weakness needs two, at the student's own level.
  * Skipped, unfinished and ungraded answers are never a weakness.
  * A miss on a position above the student's level is not a weakness.
  * A position he has already met does not prove he can do it alone.
  * All right means "something harder". There is no "worst" idea.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

# With this many of his own games read, the games lead and this is background.
GAMES_LEAD_AT = 10

# An idea is settled by two answers. A yes/no answer is half luck, so it
# counts for half and one pair of taps settles nothing.
SURE_AT = 2.0
YES_NO_WEIGHT = 0.5

SHOWED = ("alone", "with_help", "missed", "nearly", "skipped", "not_asked")

# key -> (name, what the student does, practice pattern or None).
# Order = teaching order, fundamentals first. Student-facing words: no digits.
IDEAS: Dict[str, tuple] = {
    "threat_response": ("Answering threats", "answer a threat", "ignore_threat"),
    "piece_safety": ("Keeping pieces safe", "keep your pieces safe", "piece_safety"),
    "mate_patterns": ("Checkmates", "find a checkmate", "forced_mate"),
    "fork": ("Forks", "find a fork", "fork"),
    "pin": ("Pins", "find a pin", "pin"),
    "skewer": ("Skewers", "find a skewer", "skewer"),
    "discovered_attack": ("Discovered attacks", "find a discovered attack", "missed_discovery"),
    "tactics": ("Spotting tactics", "spot a tactic", "missed_tactic"),
    "opponent_reply": ("Their best reply", "see their best reply", None),
    "calculation": ("Thinking ahead", "think a few moves ahead", "calculation_depth"),
    "king_safety": ("King safety", "keep your king safe", "king_safety"),
    "piece_activity": ("Active pieces", "make a piece more active", None),
    "opening": ("Opening play", "find a good opening move", "opening_knowledge"),
    "endgame": ("Endgames", "find a good endgame move", "endgame_technique"),
    "winning_technique": ("Winning when ahead", "finish a winning game", "failed_conversion"),
}

# Only listed when the student was actually asked: the older question set files
# every fork, pin and skewer under one name, and these have no "not asked" of
# their own.
_ONLY_IF_ASKED = {"tactics", "king_safety", "piece_activity"}

# The older question set's label -> idea. Two of its labels are the same thing.
_OLD_LABEL = {
    "piece_safety": "piece_safety",
    "tactical_oversight": "tactics",
    "missed_tactic": "tactics",
    "calculation_depth": "calculation",
    "king_safety": "king_safety",
    "piece_activity": "piece_activity",
    "opening_knowledge": "opening",
}
_OLD_LEVEL = {"beginner": "low", "intermediate": "mid", "advanced": "high"}
_V2_OUTCOME = {"UNDERSTOOD": "alone", "PARTIAL": "nearly", "MISSING": "missed"}
_RANK = {"low": 0, "mid": 1, "high": 2}


# ── saved answers -> one plain list of {idea, outcome, level, weight, at} ──

def _fact(idea, outcome, level=None, start="mid", weight=1.0, at=None, position=None):
    return {"idea": idea, "outcome": outcome, "level": level, "weight": weight,
            "fair": level is None or _RANK[level] <= _RANK.get(start, 1),
            "at": str(at or ""), "position": position}


def _session_facts(session: Mapping[str, Any]) -> List[Dict[str, Any]]:
    new_style = session.get("version") == 2
    start = session.get("opening_tier") if session.get("opening_tier") in _RANK else "mid"
    out = []
    for a in session.get("attempts") or []:
        if new_style:
            idea, level = a.get("concept"), a.get("tier")
            outcome = _V2_OUTCOME.get(a.get("verdict"), "ungraded")
        else:
            idea = _OLD_LABEL.get(a.get("issue_type"))
            level = _OLD_LEVEL.get(a.get("difficulty"))
            right = a.get("is_correct")
            outcome = "ungraded" if right is None else "alone" if right else "missed"
        if idea in IDEAS:
            out.append(_fact(idea, outcome, level if level in _RANK else None, start,
                             at=a.get("attempted_at"), position=a.get("puzzle_id")))
    return out


# A Yes/No question is about the idea its catalogue row names.
_NOTICE_IDEA = {"CG-08-01": "fork", "CG-09-01": "mate_patterns", "CG-08-25": "piece_safety"}


def _probe_idea(item) -> Optional[str]:
    task = getattr(item, "task", None)
    if task == "concept_discrimination":
        for row in getattr(item, "row_ids", ()) or ():
            if row in _NOTICE_IDEA:
                return _NOTICE_IDEA[row]
        return None
    return {"opponent_reply": "opponent_reply",
            "board_move": "threat_response"}.get(task)


def _level_of(rating: Any) -> Optional[str]:
    if not isinstance(rating, (int, float)):
        return None
    return "low" if rating < 1000 else "mid" if rating < 1400 else "high"


def _probe_facts(docs: Iterable[Mapping[str, Any]], bank: Mapping[str, Any],
                 ratings: Mapping[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for d in docs:
        item = bank.get(d.get("item_id"))
        idea = _probe_idea(item)
        if idea is None:
            continue
        helped = bool(d.get("hint_shown")) or int(d.get("retry_index") or 0) > 0
        outcome = {"correct": "with_help" if helped else "alone", "incorrect": "missed",
                   "skipped": "skipped"}.get(d.get("verdict"), "ungraded")
        if outcome == "missed" and int(d.get("retry_index") or 0) > 0:
            continue  # the first answer already said he missed it
        yes_no = item.task == "concept_discrimination"
        out.append(_fact(idea, outcome, _level_of(ratings.get(d.get("item_id"))),
                         weight=YES_NO_WEIGHT if yes_no else 1.0,
                         at=d.get("created_at"), position="probe:%s" % d.get("item_id")))
    return out


def _first_meetings(facts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """A position met before shows what he remembers, not what he can do alone."""
    met: Dict[Any, str] = {}
    out = []
    for f in sorted(facts, key=lambda f: f["at"]):
        pos = f["position"]
        before = met.get(pos) if pos else None
        if before in ("alone", "missed", "nearly", "with_help"):
            if f["outcome"] == "alone" and before != "alone":
                f = {**f, "outcome": "with_help"}
            elif f["outcome"] != "with_help":
                continue
        if pos:
            met[pos] = f["outcome"] if f["outcome"] not in ("skipped", "ungraded") else before
        out.append(f)
    return out


# ── the list -> what he showed, per idea ──────────────────────────────────

def _read_idea(key: str, facts: List[Dict[str, Any]]) -> Dict[str, Any]:
    name, do, practice = IDEAS[key]

    def of(outcome):
        return [f for f in facts if f["outcome"] == outcome]

    def weight(rows):
        return sum(f["weight"] for f in rows)

    alone, missed = of("alone"), of("missed")
    fair = [f for f in missed if f["fair"]]
    # A level he found easy says nothing against him at a level he missed.
    floor = min((_RANK[f["level"]] if f["level"] else 0 for f in fair), default=0)
    answers_it = [f for f in alone if not f["level"] or _RANK[f["level"]] >= floor]
    weak = weight(fair) >= SURE_AT and weight(fair) > weight(answers_it)

    sure = ask_again = False
    if weak:
        showed, sure = "missed", True
    elif alone:
        showed = "alone"
        sure = weight(alone) >= SURE_AT and weight(answers_it) > weight(fair)
        ask_again = bool(fair) and not sure
    elif of("with_help"):
        showed, ask_again = "with_help", True
    elif missed:
        showed, ask_again = "missed", bool(fair)
    elif of("nearly"):
        showed, ask_again = "nearly", True
    elif of("skipped"):
        showed = "skipped"
    else:
        showed = "not_asked"

    levels = [f["level"] for f in alone if f["level"]]
    return {
        "key": key,
        "name": name,
        "showed": showed,
        "sure": sure,
        "ask_again": ask_again,
        "weakness": weak,
        "level": max(levels, key=_RANK.get) if levels else None,
        "counts": {o: len(of(o)) for o in
                   ("alone", "with_help", "nearly", "missed", "skipped", "ungraded")},
        "say": _say(showed, sure, do),
        "practice_href": "/training/pattern/%s" % practice if practice else None,
        "last_at": max((f["at"] for f in facts), default="") or None,
        "_missed_at": min((_RANK[f["level"]] if f["level"] else 1 for f in fair), default=9),
    }


def _say(showed: str, sure: bool, do: str) -> Optional[str]:
    if showed == "alone":
        return "You can %s on your own." % do if sure else "You managed to %s. Let's check it again." % do
    if showed == "with_help":
        return "With a little help, you can %s." % do
    if showed == "missed":
        return "Let's learn how to %s." % do if sure else "You missed one. Let's try another before we decide."
    if showed == "nearly":
        return "You were close. Let's try another."
    if showed == "skipped":
        return "You skipped this. We can try it later."
    return None


def _next(ideas: List[Dict[str, Any]], answered: int) -> Optional[Dict[str, Any]]:
    """The one thing the diagnostic would do next, or None."""
    def pick(kind, row, say):
        return {"kind": kind, "idea": row["key"], "name": row["name"], "say": say,
                "practice_href": row["practice_href"]}

    if not answered:
        return None
    weak = sorted((i for i in ideas if i["weakness"]), key=lambda i: i["_missed_at"])
    if weak:
        return pick("lesson", weak[0], weak[0]["say"])
    for i in ideas:
        if i["ask_again"]:
            return pick("ask_again", i, i["say"])
    for i in ideas:
        if i["showed"] == "alone" and i["level"] != "high":
            return pick("harder", i, "You know this one. Let's try a harder one.")
    return None


def read_diagnostic(sessions: Iterable[Mapping[str, Any]],
                    probe_docs: Iterable[Mapping[str, Any]] = (),
                    bank: Optional[Mapping[str, Any]] = None,
                    ratings: Optional[Mapping[str, Any]] = None,
                    analyzed_games: int = 0) -> Dict[str, Any]:
    """Pure: saved answers in, what the student showed out."""
    sessions = sorted(sessions, key=lambda s: str(s.get("started_at") or ""))
    facts = _first_meetings(
        [f for s in sessions for f in _session_facts(s)] + _probe_facts(probe_docs, bank or {}, ratings or {}))

    ideas = []
    for key in IDEAS:
        mine = [f for f in facts if f["idea"] == key]
        if mine or key not in _ONLY_IF_ASKED:
            ideas.append(_read_idea(key, mine))
    answered = sum(1 for f in facts if f["outcome"] not in ("skipped", "ungraded"))
    result = {
        "answered": answered,
        "run": _run(sessions),
        "leads": answered > 0 and analyzed_games < GAMES_LEAD_AT,
        "next": _next(ideas, answered),
        "ideas": ideas,
    }
    for i in ideas:
        i.pop("_missed_at")
    return result


def _run(sessions: List[Mapping[str, Any]]) -> str:
    """none | in_progress | finished | stopped | skipped."""
    if not sessions:
        return "none"
    last = sessions[-1]
    status = last.get("status")
    if status == "complete":
        return "stopped" if last.get("exited_early") else "finished"
    return {"skipped": "skipped", "abandoned": "stopped"}.get(status, "in_progress")


async def ensure_probe_indexes(db) -> None:
    """The probe answers are read by student on every Home load (here and in daily_plan) and
    on every probe question (routes/diagnostic), and the collection had no index on it."""
    await db.diagnostic_probe_attempts.create_index("user_id")


async def load_diagnostic_reading(db, user_id: str,
                                  analyzed_games: Optional[int] = None) -> Dict[str, Any]:
    """Read one student. Two small reads and, unless the caller
    already knows it, one capped count of his analysed games."""
    sessions = await db.diagnostic_sessions.find(
        {"user_id": user_id},
        {"_id": 0, "status": 1, "version": 1, "opening_tier": 1, "started_at": 1,
         "exited_early": 1, "attempts": 1},
    ).to_list(length=50)
    probes = await db.diagnostic_probe_attempts.find(
        {"user_id": user_id},
        {"_id": 0, "item_id": 1, "verdict": 1, "hint_shown": 1, "retry_index": 1, "created_at": 1},
    ).to_list(length=2000)
    if analyzed_games is None:
        analyzed_games = await db.game_analyses.count_documents(
            {"user_id": user_id}, limit=GAMES_LEAD_AT)
    bank: Mapping[str, Any] = {}
    ratings: Dict[str, Any] = {}
    if probes:
        from services.detector_probe import load_item_bank
        from services.onboarding_moments import load_moments
        bank = load_item_bank()
        ratings = {k: m.get("rating") for k, m in load_moments().items()}
    return read_diagnostic(sessions, probes, bank, ratings, analyzed_games)
