"""Which proved stops this student sees, and what each stop asks (docs/intelligent_watch_scope.md,
phase 1).

Mohit, 2026-12-21: "AI may rank, select and drop verified stops, but cannot directly add an
unverified stop." and "AI should have freedom to decide what is worth teaching, but never
authority to decide what is true on the chessboard."

So the split is hard, and it is enforced here, not asked of the model:

  code   proves every stop (picker._judge at line depth), works out which questions each
         stop can honestly ask (QUESTION_KINDS, each one a board fact), and keeps the rails:
         at most MAX_PER_TOPIC stops of one topic, at least one stop when any was proved.
  model  gets the proved stops by id, with what coach memory says about their ideas and
         what the student is working on, and answers which ids to show, in what order of
         importance, and which of each stop's allowed questions to ask.
  apply  keeps only ids that were offered, only questions that were allowed, and falls back
         to the code's own choice (picker.teach_once) when the answer is missing or unusable.
         Nothing the model writes can become a stop.

Off unless WATCH_AI_SELECTION=1: with the switch off, build_session is unchanged.
"""
from __future__ import annotations

import json
import os
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import chess

from services.watch_session.picker import MAX_PER_TOPIC, TOPIC_WORDS, teach_once

SELECTION_ENV = "WATCH_AI_SELECTION"

# The questions a stop may open with. "play" is today's question and is always allowed; the
# others are allowed only where the board backs them (allowed_questions).
QUESTION_KINDS = ("play", "their_last_move")
QUESTION_WORDS = {
    "play": "what would you play here",
    "their_last_move": "what did their last move change",
}

# Words for the size of what a move cost, so the model weighs it without reading numbers.
def _cost_words(weight: Any) -> str:
    try:
        w = int(weight)
    except (TypeError, ValueError):
        return "unknown"
    return "large" if w >= 500 else "medium" if w >= 250 else "small"


def selection_on() -> bool:
    return os.environ.get(SELECTION_ENV, "").strip() == "1"


def _phase(fen: str) -> str:
    b = chess.Board(fen)
    pieces = sum(1 for p in b.piece_map().values() if p.piece_type not in (chess.PAWN, chess.KING))
    queens = any(p.piece_type == chess.QUEEN for p in b.piece_map().values())
    if b.fullmove_number <= 12 and pieces >= 12:
        return "opening"
    if pieces <= 6 or (not queens and pieces <= 8):
        return "endgame"
    return "middlegame"


def allowed_questions(stop: Dict[str, Any]) -> List[str]:
    """The questions this stop can honestly ask. Board facts only.

    their_last_move  "Your opponent just moved their knight to e5. What is it aiming at?"
                     Allowed only where the board ties the question to the lesson: the stop is
                     the student's costly move (a safety or mate topic), and in the line of the
                     move played, the opponent's reply is made by the very piece they had just
                     moved. So the piece the question points at is the one that punishes.
    """
    out = ["play"]
    tm = stop.get("_their_last")
    if not (tm and stop.get("is_user") and stop["kinds"][0] == "played_vs_stronger"
            and stop.get("topic") in ("safety", "mate")):
        return out
    played = (stop.get("branches") or [{}])[0]
    line = played.get("line_san") or []
    if len(line) < 2:
        return out
    try:
        b = chess.Board(stop["fen"])
        b.push_san(line[0])
        reply = b.parse_san(line[1])
    except ValueError:
        return out
    if chess.square_name(reply.from_square) == tm["to"]:
        out.append("their_last_move")
    return out


def code_rank(stops: Sequence[Dict[str, Any]], memory: Dict[str, str],
              limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """The code-only ranking (coordinator, 2026-12-22: the AI must beat this to earn its place).

    Order: stops proving an idea the student is still working on; then good finds and missed
    chances; then the rest; last, stops whose only ideas the student already does alone. Inside a
    tier: the student's own move first, then the bigger cost. Today's rails hold: at most
    MAX_PER_TOPIC per topic (opening and known traps excepted), an idea done alone shown once.
    `limit` keeps only the first that many. Stops must already carry topic and ideas (teach_once)."""
    from services.watch_session.picker import DOES_ALONE, NEEDS_WORK

    def tier(s: Dict[str, Any]) -> int:
        states = [memory.get(i) for i in s.get("ideas") or ()]
        if any(st in NEEDS_WORK for st in states):
            return 0
        if s["kinds"][0] in PRAISE_KINDS:
            return 1
        if states and all(st in DOES_ALONE for st in states):
            return 3
        return 2

    order = sorted(stops, key=lambda s: (tier(s), not s.get("is_user"), -(s.get("weight") or 0)))
    used: Dict[str, int] = {}
    alone_shown: set = set()
    kept: List[Dict[str, Any]] = []
    for s in order:
        if limit is not None and len(kept) >= limit:
            break
        t = s.get("topic") or s["kinds"][0]
        if tier(s) == 3 and alone_shown & set(s.get("ideas") or ()):
            continue
        if t not in ("opening", "known_trap") and used.get(t, 0) >= MAX_PER_TOPIC:
            continue
        used[t] = used.get(t, 0) + 1
        if tier(s) == 3:
            alone_shown.update(s.get("ideas") or ())
        kept.append({**s, "question": "play", "importance": len(kept) + 1})
    return sorted(kept, key=lambda s: s["ply"])


def candidate_id(stop: Dict[str, Any]) -> str:
    return f"s{int(stop['ply'])}"


def describe_candidates(stops: Sequence[Dict[str, Any]], memory: Dict[str, str]) -> List[Dict[str, Any]]:
    """What the model is told about each proved stop. No moves, no lines: the model chooses
    what is worth teaching, it is never asked what is true."""
    rows = []
    for s in stops:
        rows.append({
            "id": candidate_id(s),
            "move_number": s.get("move_number"),
            "whose_move": "student" if s.get("is_user") else "opponent",
            "kind": s["kinds"][0],
            "topic": TOPIC_WORDS.get(s.get("topic") or "", s.get("topic") or s["kinds"][0]),
            "ideas": [{"idea": i, "memory": memory.get(i) or "no evidence"} for i in (s.get("ideas") or [])],
            "cost": _cost_words(s.get("weight")),
            "phase": _phase(s["fen"]),
            "questions_allowed": allowed_questions(s),
        })
    return rows


SYSTEM = """You are a chess coach planning one game review with one student. A chess \
engine and board checks have already found every moment below and proved what happened in \
each; you are not asked whether any of it is true, and you must not add moments.

Your job is teaching judgment: which of these moments are worth this student's time, in what \
order of importance, and which question to open each one with. Prefer moments whose ideas \
the student is still working on (memory: open, with_help, struggling, slipped). A moment \
whose ideas the student already handles alone (solid_alone, used_in_games) is worth showing \
at most once. Do not stop on every small cost: letting several moves pass is good coaching. \
Use the student's own moves more than the opponent's. Pick from questions_allowed only.

Good decisions are teaching too. A good find (the student found a move most players at their \
level miss) and a missed chance (their opponent's mistake gave them something) show the student \
what to keep doing and what to look for; a review that only shows mistakes teaches them that \
attention means they did something wrong. When such moments are offered, keep at least one.

Reply with JSON only:
{"chosen": [{"id": "...", "question": "..."}], "why": "one sentence for our records"}
List chosen ids most important first."""

SCHEMA = {
    "type": "object",
    "properties": {
        "chosen": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "question": {"type": "string"}},
            "required": ["id", "question"]}},
        "why": {"type": "string"},
    },
    "required": ["chosen", "why"],
}


# Kinds that show the student something done right or a chance they had (measure 2 of the
# 2026-12-21 capped test: without a rail the model cut these from 21 to 6).
PRAISE_KINDS = ("good_find", "their_gift")


def memory_summary(memory: Dict[str, str]) -> Dict[str, List[str]]:
    """What coach memory says, said once for the whole game (the first test sent it per stop only
    and the model concluded the student had "no memory record")."""
    from services.watch_session.picker import DOES_ALONE, NEEDS_WORK
    return {"still working on": sorted(i for i, st in memory.items() if st in NEEDS_WORK),
            "does alone": sorted(i for i, st in memory.items() if st in DOES_ALONE)}


def selection_prompt(cands: List[Dict[str, Any]], student: Optional[Dict[str, Any]],
                     memory: Optional[Dict[str, str]] = None) -> str:
    about: Dict[str, Any] = {"coach memory": memory_summary(memory or {}) if memory else "none yet"}
    if student:
        for k in ("rating", "objective", "habit", "working_on", "strengths"):
            if student.get(k):
                about[k] = student[k]
    return ("STUDENT:\n" + json.dumps(about, indent=1, default=str)
            + "\n\nPROVED MOMENTS:\n" + json.dumps(cands, indent=1))


def apply_selection(stops: Sequence[Dict[str, Any]], answer: Any,
                    fallback: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """The model's answer, kept only where it is allowed. Returns (stops, record).

    Only offered ids survive; a repeated id counts once; a question not allowed for that stop
    becomes "play"; no topic shows more than MAX_PER_TOPIC times (opening and known traps
    excepted, as in teach_once); an empty or unusable answer gives the fallback (the code's own
    choice). Every stop returned is an object from `stops` itself."""
    by_id = {candidate_id(s): s for s in stops}
    record: Dict[str, Any] = {"source": "model", "ignored_ids": [], "questions_reset": [], "over_topic": []}
    chosen = answer.get("chosen") if isinstance(answer, dict) else None
    if not isinstance(chosen, list):
        chosen = []
    picked: List[Dict[str, Any]] = []
    seen, per_topic = set(), {}
    for row in chosen:
        if not isinstance(row, dict):
            continue
        cid = str(row.get("id") or "")
        stop = by_id.get(cid)
        if stop is None:
            record["ignored_ids"].append(cid[:40])
            continue
        if cid in seen:
            continue
        topic = stop.get("topic") or stop["kinds"][0]
        if topic not in ("opening", "known_trap") and per_topic.get(topic, 0) >= MAX_PER_TOPIC:
            record["over_topic"].append(cid)
            continue
        q = str(row.get("question") or "play")
        if q not in allowed_questions(stop):
            record["questions_reset"].append(cid)
            q = "play"
        seen.add(cid)
        per_topic[topic] = per_topic.get(topic, 0) + 1
        picked.append({**stop, "question": q, "importance": len(picked) + 1})
    if not picked:
        record["source"] = "fallback"
        picked = [{**s, "question": "play", "importance": i + 1} for i, s in enumerate(fallback)]
    elif not any(s["kinds"][0] in PRAISE_KINDS for s in picked):
        # The rail: a good find or a missed chance was offered and none was kept. The strongest
        # one goes back in (a teaching choice among proved stops, made by code).
        offered_praise = [s for s in stops if s["kinds"][0] in PRAISE_KINDS]
        if offered_praise:
            back = max(offered_praise, key=lambda s: s.get("weight") or 0)
            picked.append({**back, "question": "play", "importance": len(picked) + 1})
            record["praise_restored"] = candidate_id(back)
    if isinstance(answer, dict) and isinstance(answer.get("why"), str):
        record["why"] = answer["why"][:300]
    return sorted(picked, key=lambda s: s["ply"]), record


Ask = Callable[[str, str, Dict[str, Any], str], Tuple[Dict[str, Any], Optional[float]]]


def select_stops(stops: List[Dict[str, Any]], ask: Optional[Ask], *, game: Sequence[chess.Move] = (),
                 memory: Optional[Dict[str, str]] = None,
                 student: Optional[Dict[str, Any]] = None, model: Optional[str] = None
                 ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """All proved stops in, the shown stops out: (shown, not shown, record).

    `stops` are every stop that survived picker._judge, before teach_once. The fallback is
    teach_once's own choice, so with no model, or a failed one, the session is today's."""
    from services.watch_session.picker import their_move

    memory = memory or {}
    kept, over = teach_once([dict(s) for s in stops], memory)
    # A stop teach_once holds back for a teaching-truth reason (a quiet move only the engine
    # plays) is not offered: it was never the student's next step. Held back for the topic
    # limit or as an idea already done alone, it is offered: that is a teaching choice.
    offer_over = [s for s in over if not str(s.get("over_why", "")).startswith("a quiet move only the engine")]
    tagged = {s["ply"]: s for s in kept + offer_over}
    proved = [tagged[s["ply"]] for s in stops if s["ply"] in tagged]
    for s in proved:
        if s.get("is_user") and game:
            s["_their_last"] = their_move(game, s["ply"])
    record: Dict[str, Any] = {"offered": [candidate_id(s) for s in proved], "cost_usd": 0.0}
    if not proved:
        return [], [], {**record, "source": "none"}
    answer: Any = None
    if ask is not None:
        from services.watch_session.writer import WRITER_MODEL

        try:
            answer, cost = ask(SYSTEM, selection_prompt(describe_candidates(proved, memory), student, memory),
                               SCHEMA, model or WRITER_MODEL)
            record["cost_usd"] = round(cost or 0.0, 4)
        except Exception as e:                              # noqa: BLE001
            record["error"] = repr(e)[:200]
            answer = None
    shown, rec = apply_selection(proved, answer, kept)
    record.update(rec)
    for s in shown:
        if s["question"] == "their_last_move":
            s["asked_their_move"] = s["_their_last"]
    for s in shown + proved:
        s.pop("_their_last", None)
    shown_plies = {s["ply"] for s in shown}
    not_shown = [s for s in proved if s["ply"] not in shown_plies]
    return shown, not_shown, record
