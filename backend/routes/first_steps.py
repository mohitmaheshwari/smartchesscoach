"""First Steps for a signed-in student: learn how the pieces move.

A new student who told /welcome "I'm new and want to learn" gets the same
classes an academy child gets from a class link (docs/first_steps_scope.md):
the same content, the same grading in services/first_steps.py, and the same
session rows in `academy_class_sessions`, keyed by the student's own user_id
instead of an academy student_id. No new store: the account sweep
(services/account_deletion.py) removes them with everything else.

Every answer is judged by the rules of chess on the server, never by an LLM
and never in the browser.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException

from routes import academy as ac
from routes.auth import User, get_current_user
from services import academy_service as svc
from services import first_steps as fs

router = APIRouter(prefix="/first-steps", tags=["First Steps"])

# Where a student who is new to chess starts: the first class in the order.
FIRST_LEVEL = 0


async def _sessions(user_id: str) -> List[Dict[str, Any]]:
    return await ac.db[fs.SESSIONS].find(
        {"user_id": user_id, "self_serve": True}, {"_id": 0}).sort("started_at", 1).to_list(500)


def _open(sessions: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return next((s for s in reversed(sessions) if not s.get("finished_at")), None)


def _overview(sessions: List[Dict[str, Any]]) -> Dict[str, Any]:
    passed = ac._passed(sessions)
    nxt = fs.next_class(FIRST_LEVEL, passed)
    return {
        "classes": [{"id": c["id"], "title": c["title"], "passed": c["id"] in passed,
                     "what": c.get("what") or ""} for c in fs.classes()],
        "next": {"id": nxt["id"], "title": nxt["title"], "what": nxt.get("what") or ""} if nxt else None,
        "all_done": nxt is None,
    }


async def _session_for(user: User, session_id: Any) -> Dict[str, Any]:
    session = await ac.db[fs.SESSIONS].find_one(
        {"session_id": session_id, "user_id": user.user_id, "self_serve": True}, {"_id": 0})
    if not session or session.get("finished_at"):
        raise HTTPException(409, "This lesson has ended. Start the next one.")
    return session


@router.get("")
async def first_steps_home(user: User = Depends(get_current_user)):
    sessions = await _sessions(user.user_id)
    open_ = _open(sessions)
    return {**_overview(sessions), "open": ac._session_view(open_) if open_ else None}


@router.post("/start")
async def first_steps_start(payload: Dict[str, Any] = Body(default={}),
                            user: User = Depends(get_current_user)):
    """The open lesson if there is one, else the next class not yet passed.

    `class_id`: open that class instead (the day card's curriculum pick: a
    rated student starts at the thinking habits, not at the rook). With
    `recall`, only the class's recall item: the day card's look back. With
    `practice`, a habit's practice on real games: the positions in `items`
    (the day card's pick), filled up to PRACTICE_COUNT with others he has
    not seen."""
    from services import habit_positions as hp

    sessions = await _sessions(user.user_id)
    open_ = _open(sessions)
    wanted = payload.get("class_id")
    recall = bool(payload.get("recall"))
    practice = bool(payload.get("practice")) and not recall
    if wanted is not None:
        cls = fs.class_by_id(str(wanted))
        if cls is None:
            raise HTTPException(404, "There is no such lesson.")
        kind = "recall" if recall else ("practice" if practice else "class")
        if open_ and open_.get("class_id") == cls["id"] and open_.get("kind") == kind:
            return ac._session_view(open_)
        if recall and not cls.get("recall"):
            raise HTTPException(409, "This lesson has nothing to look back at.")
        if practice and not hp.has_positions(cls["id"]):
            raise HTTPException(409, "This lesson has nothing to practise on real games.")
    else:
        if open_:
            return ac._session_view(open_)
        cls = fs.next_class(FIRST_LEVEL, ac._passed(sessions))
        if cls is None:
            raise HTTPException(409, "You have done every lesson. Time for real games!")
        recall = practice = False
    if practice:
        refs = [{"owner": cls["id"], "item_id": i, "part": "Practice"}
                for i in _practice_items(cls, payload.get("items"), sessions)]
        if not refs:
            raise HTTPException(409, "You have seen every position for this one. Well done.")
    elif recall:
        refs = [{"owner": cls["id"], "item_id": _look_back_item(cls, payload.get("item"), sessions),
                 "part": "Look back"}]
    else:
        refs = [{"owner": cls["id"], "item_id": i["id"], "part": i["part"]}
                for i in cls["items"] if not i.get("recall_only")]
    session = {"session_id": svc.new_id("cls"), "student_id": None, "user_id": user.user_id,
               "self_serve": True, "kind": "recall" if recall else ("practice" if practice else "class"),
               "class_id": cls["id"],
               "title": cls["title"], "items": refs, "index": 0, "item_state": {}, "mistakes": {}, "stars": 0,
               "started_at": ac._now(), "content_version": fs.load_content().get("schema_version")}
    await ac.db[fs.SESSIONS].insert_one(dict(session))
    return ac._session_view(session)


def _look_back_item(cls: Dict[str, Any], wanted: Any, sessions: List[Dict[str, Any]]) -> str:
    """A thinking habit looks back with a position from a real game he has
    not seen (the day card names one; a bare link gets one picked here), so
    a second look back tests the habit, not a remembered answer. Other
    classes, or a habit whose positions have all been seen, use the class's
    own recall item."""
    from services import habit_positions as hp

    if wanted and hp.belongs(cls["id"], wanted):
        return str(wanted)
    picked = hp.pick(cls["id"], None, seen_items(sessions))
    return picked["id"] if picked else cls["recall"]


def _practice_items(cls: Dict[str, Any], wanted: Any, sessions: List[Dict[str, Any]]) -> List[str]:
    """The day card's positions that belong to this habit and he has not
    seen, then others, up to PRACTICE_COUNT."""
    from services import habit_positions as hp

    if isinstance(wanted, str):
        wanted = wanted.split(",")
    seen = set(seen_items(sessions))
    out: List[str] = []
    for iid in wanted or []:
        if (len(out) < hp.PRACTICE_COUNT and isinstance(iid, str) and iid not in seen and iid not in out
                and hp.belongs(cls["id"], iid)):
            out.append(iid)
    more = hp.pick_many(cls["id"], None, seen | set(out), hp.PRACTICE_COUNT - len(out))
    return out + [m["id"] for m in more]


def seen_items(sessions: List[Dict[str, Any]]) -> List[str]:
    """Real-game positions he has had in a look back or a practice."""
    return [r.get("item_id") for s in sessions if s.get("kind") in ("recall", "practice")
            for r in s.get("items") or []]


@router.post("/answer")
async def first_steps_answer(payload: Dict[str, Any] = Body(...),
                             user: User = Depends(get_current_user)):
    session = await _session_for(user, payload.get("session_id"))
    return await ac.answer_on_session(session, payload)


@router.post("/retry")
async def first_steps_retry(payload: Dict[str, Any] = Body(...),
                            user: User = Depends(get_current_user)):
    session = await _session_for(user, payload.get("session_id"))
    return await ac.retry_on_session(session)


@router.post("/next")
async def first_steps_next(payload: Dict[str, Any] = Body(...),
                           user: User = Depends(get_current_user)):
    session = await _session_for(user, payload.get("session_id"))
    moved = await ac.next_on_session(session)
    if moved is not None:
        return moved
    return await _finish(session)


async def _finish(session: Dict[str, Any]) -> Dict[str, Any]:
    """Close the class and say, to the student, what it showed."""
    from services import curriculum_map as cm

    if session.get("kind") == "recall":
        return await _finish_recall(session)
    if session.get("kind") == "practice":
        return await _finish_practice(session)
    states = session["item_state"]
    cls = fs.class_by_id(session["class_id"])
    passed = ac.class_passed(session)
    later = [c for c in fs.classes() if c["order"] > cls["order"]]
    nxt = (later[0] if later else None) if passed else cls
    if passed and not later:
        say = f"You now know {cls['learnt']}. That was the last lesson. Real games come next."
    elif passed:
        say = f"You now know {cls['learnt']}. The next lesson starts by checking it has stuck."
    else:
        say = f"The check at the end did not go through yet. Let's do {cls['title'].lower()} once more."
    played = [r for r in session["items"] if r["item_id"] in states]
    summary = {"say": say, "passed": passed, "steps": len(played),
               "first_try": sum(1 for r in played if (states.get(r["item_id"]) or {}).get("clean")),
               "next": nxt["title"] if nxt else None,
               # So "Next" and "Do it again" open THIS order's next class, not
               # the first unpassed one from the rook.
               "next_id": nxt["id"] if nxt else None,
               "all_done": passed and not later,
               "rule": cls.get("rule")}
    update = {"finished_at": ac._now(), "index": len(session["items"]), "passed": passed,
              "summary": summary}
    await ac.db[fs.SESSIONS].update_one({"session_id": session["session_id"]}, {"$set": update})
    session.update(update)
    await cm.record_class_step(ac.db, session["user_id"], session)
    return ac._session_view(session)


async def _finish_recall(session: Dict[str, Any]) -> Dict[str, Any]:
    """Close a look back: one position from a class learned before."""
    from services import curriculum_map as cm

    cls = fs.class_by_id(session["class_id"])
    right = cm.recall_right(session)
    # Only what this one answer showed: a look back can be opened by link
    # without the class ever having been passed.
    say = ("Right first time." if right
           else "Not this time. Here is the rule to keep in mind.")
    summary = {"say": say, "passed": right, "steps": 1, "first_try": 1 if right else 0,
               "next": None, "next_id": None, "all_done": False, "rule": cls.get("rule")}
    update = {"finished_at": ac._now(), "index": len(session["items"]), "passed": right, "summary": summary}
    await ac.db[fs.SESSIONS].update_one({"session_id": session["session_id"]}, {"$set": update})
    session.update(update)
    await cm.record_class_step(ac.db, session["user_id"], session)
    return ac._session_view(session)


async def _finish_practice(session: Dict[str, Any]) -> Dict[str, Any]:
    """Close a practice on real games: how many he found first time, in
    words, and the rule. It is practice, never a pass (curriculum_map)."""
    from services import curriculum_map as cm
    from services import habit_positions as hp

    cls = fs.class_by_id(session["class_id"])
    states = session.get("item_state") or {}
    n = len(session["items"])
    first = sum(1 for r in session["items"]
                if (states.get(r["item_id"]) or {}).get("clean") and not (states.get(r["item_id"]) or {}).get("revealed"))
    slipped = cm.practice_slipped(session)
    words = hp.NUMBER_WORDS
    if first == n:
        say = f"All {words.get(n, n)} first time."
    else:
        say = f"{str(words.get(first, first)).capitalize()} of {words.get(n, n)} first time."
    if slipped:
        say += " We will come back to this one soon."
    summary = {"say": say, "passed": not slipped, "steps": n, "first_try": first,
               "next": None, "next_id": None, "all_done": False, "rule": cls.get("rule")}
    update = {"finished_at": ac._now(), "index": n, "passed": not slipped, "summary": summary}
    await ac.db[fs.SESSIONS].update_one({"session_id": session["session_id"]}, {"$set": update})
    session.update(update)
    await cm.record_class_step(ac.db, session["user_id"], session)
    return ac._session_view(session)
