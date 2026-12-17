"""Teaching that investigates (Step 9D): is it the clock, or the rook ending?

The coach suspects a student's rook endings are weak, but his losses there
came on a short clock, so the games cannot tell technique from time. Three
positions with no clock settle it (agreed with 9B for S11, 17 Dec):
  - philidor_defence and lucena_moment: data/investigations/rook_endings.json,
    graded exactly by the Syzygy tablebase at build time (keeps the result);
  - own_game: one rook ending from his own games, found here, graded by
    Stockfish (Threads=1, fresh hash, depth 18): right = within 100 cp of the
    best move, and the page says "keeps the game close", not "draws".
2 of 3 right drops the suspicion; 2 of 3 missed confirms it. A confirmed
verdict passes the curriculum ideas of the missed theory positions to the
picker as `missed` (curriculum_map, branch picker-missed-knowledge), which
then offers them in its own order. Nothing else decides what comes next.

Every answer goes to coach memory through answer_memory.record_answer with
help "none": the page names no idea and gives no hint. No new store: the
verdict is read back from those answers. Every chess fact the student reads
is a move list from the tablebase or the engine; no sentence explains why.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

import chess
import chess.engine

logger = logging.getLogger(__name__)

DATA = Path(__file__).resolve().parent.parent / "data" / "investigations" / "rook_endings.json"
TOPIC_KEY = "lesson:investigate:rook_endings"
SURFACE = "rook_ending_check"
REF_KIND = "lesson"
URL = "/lessons/rook-endings-check"
ORDER = ("own_game", "philidor_defence", "lucena_moment")
# The curriculum idea each theory position is an example of. The own-game
# position is evidence for the verdict only: it names no idea.
IDEA_FOR = {"philidor_defence": "skill:endgame_philidor", "lucena_moment": "skill:endgame_lucena"}
CONFIRM_AT = 2          # wrong first answers that confirm the suspicion
DROP_AT = 2             # right first answers that drop it

# The own-game position (engine).
DEPTH = 18
CLOSE_CP = 100          # right = within this of the best move
GAP_CP = 150            # the first move outside must be this much worse than the last inside
MIN_LOSS_CP = 150       # his move there cost at least this
MAX_KEEPS = 3
CANDIDATES_READ = 40

WORDS = {
    "title": "Three endgame positions",
    "suspect": "{n} of your games reached a rook ending, and {lost} of them were lost. "
               "Your coach wants to know whether that was the clock or the ending itself. "
               "There is no clock here.",
    "suspect_none": "Your coach wants to see how you play rook endings when there is no clock.",
    "prompt_theory": "{side} to move. Find a move that keeps the {result}.",
    "prompt_own": "{side} to move. This position is from one of your games. Find a move that keeps the game close.",
    "right": "Yes. {move} keeps the {result}.",
    "right_own": "Yes. {move} keeps the game close.",
    "wrong_one": "Not this one. {keepers} keeps the {result}.",
    "wrong_many": "Not this one. {keepers} keep the {result}.",
    "wrong_own_one": "Not this one. {keepers} keeps the game close.",
    "wrong_own_many": "Not this one. {keepers} keep the game close.",
    "your_game": "In your game you played {played}.",
    "dropped": "You found {right} of {asked} with no clock. So the endings you lost were most likely the clock, "
               "not the ending itself. Your coach drops this.",
    "confirmed": "You missed {wrong} of {asked}, with no clock. So the rook ending itself needs work.",
    "open": "Answer the next position.",
    "short": "Those are all the positions your coach has for this now, so there is no answer yet.",
    "keep_lead": "Your coach keeps working on: {objective}.",
    "keep_plan": "Your coach keeps your plan as it is.",
    # The picker's own reason text ("come up in your games") is not why here:
    # this page says what the check found and names the pick's title only.
    "next_confirmed": "Your next lesson: {title}.",
    "next_same": "Your next lesson stays the same: {title}.",
}
OTHERS_NAMED = 3


@lru_cache(maxsize=1)
def theory_items() -> Dict[str, Dict[str, Any]]:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    return {i["id"]: i for i in data["items"]}


def item_id(key: str) -> str:
    return f"rook_endings:{key}"


def _side(fen: str) -> str:
    return "White" if chess.Board(fen).turn else "Black"


def _names(sans: Sequence[str]) -> str:
    sans = list(sans)[:1 + OTHERS_NAMED]
    return sans[0] if len(sans) == 1 else ", ".join(sans[:-1]) + " and " + sans[-1]


# --------------------------------------------------------------------------
# The own-game position
# --------------------------------------------------------------------------
def rook_ending(board: chess.Board) -> bool:
    kinds = {p.piece_type for p in board.piece_map().values()}
    return chess.ROOK in kinds and kinds <= {chess.KING, chess.ROOK, chess.PAWN}


def judge_own(fen: str, played_uci: str, engine, depth: int = DEPTH) -> Optional[Dict[str, Any]]:
    """The position as a test, or None. Every legal move is scored in one
    search (multipv = all), so the list of right moves is complete."""
    board = chess.Board(fen)
    if board.is_check() or not rook_ending(board):
        return None
    played = chess.Move.from_uci(played_uci)
    if played not in board.legal_moves:
        return None
    n = board.legal_moves.count()
    info = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=n, game=object())
    scored = [(i["pv"][0], i["score"].pov(board.turn).score(mate_score=100000)) for i in info if i.get("pv")]
    if len(scored) < n:
        return None
    best = scored[0][1]
    keep = [(m, cp) for m, cp in scored if cp >= best - CLOSE_CP]
    rest = [(m, cp) for m, cp in scored if cp < best - CLOSE_CP]
    if not rest or len(keep) > MAX_KEEPS or keep[-1][1] - rest[0][1] < GAP_CP:
        return None
    if played in {m for m, _ in keep}:
        return None
    # Right moves that are all checks test seeing checks, not the ending
    # (9B, 17 Dec: that position belongs to another strand).
    if all(board.gives_check(m) for m, _ in keep):
        return None
    return {"id": "own_game", "fen": fen, "result": "game close", "graded_by": "stockfish_close",
            "keeps_uci": [m.uci() for m, _ in keep], "keeps_san": [board.san(m) for m, _ in keep],
            "legal_moves": n, "played_san": board.san(played), "best_cp": best}


_OWN: Dict[str, Optional[Dict[str, Any]]] = {}


async def own_game_item(db, user_id: str) -> Optional[Dict[str, Any]]:
    """The first of his costly rook-ending moves that makes a fair test.
    Engine work runs off the event loop; the answer is kept in process."""
    if user_id in _OWN:
        return _OWN[user_id]
    rows = await db.move_observations.find(
        {"user_id": user_id, "cp_loss": {"$gte": MIN_LOSS_CP}},
        {"_id": 0, "fen_before": 1, "move_uci": 1, "cp_loss": 1, "game_id": 1, "ply": 1}
    ).sort("cp_loss", -1).limit(400).to_list(None)
    rows = [r for r in rows if r.get("fen_before") and r.get("move_uci")
            and rook_ending(chess.Board(r["fen_before"]))][:CANDIDATES_READ]

    def work():
        from config import ANALYSIS_STOCKFISH_PATH

        eng = chess.engine.SimpleEngine.popen_uci(ANALYSIS_STOCKFISH_PATH)
        try:
            eng.configure({"Threads": 1, "Hash": 64})
            for r in rows:
                try:
                    got = judge_own(r["fen_before"], r["move_uci"], eng)
                except Exception:                              # noqa: BLE001
                    logger.exception("own rook ending not judged")
                    got = None
                if got:
                    return got
            return None
        finally:
            eng.quit()

    import asyncio

    found = await asyncio.to_thread(work) if rows else None
    _OWN[user_id] = found
    return found


# --------------------------------------------------------------------------
# The page
# --------------------------------------------------------------------------
def page_item(item: Mapping[str, Any]) -> Dict[str, Any]:
    """What the page may see: no right moves."""
    from services import defensive_move_lesson as dm

    own = item["id"] == "own_game"
    words = WORDS["prompt_own"] if own else WORDS["prompt_theory"]
    signed = {k: item[k] for k in ("id", "fen", "result", "keeps_uci", "keeps_san") if k in item}
    if own:
        signed["played_san"] = item.get("played_san")
    return {"token": dm.sign_item(signed), "id": item["id"], "fen": item["fen"],
            "side": "white" if chess.Board(item["fen"]).turn else "black",
            "prompt": words.format(side=_side(item["fen"]), result=item["result"])}


def read_item(token: str) -> Optional[Dict[str, Any]]:
    from services import defensive_move_lesson as dm

    item = dm.read_item(token)
    if not item or item.get("id") not in ORDER:
        return None
    return item


def grade(item: Mapping[str, Any], move_uci: str) -> Dict[str, Any]:
    board = chess.Board(item["fen"])
    try:
        mv = chess.Move.from_uci(str(move_uci or "")[:5])
    except ValueError:
        mv = None
    if mv is not None and mv.promotion is None and board.piece_at(mv.from_square) \
            and board.piece_at(mv.from_square).piece_type == chess.PAWN and chess.square_rank(mv.to_square) in (0, 7):
        mv = chess.Move(mv.from_square, mv.to_square, promotion=chess.QUEEN)
    if mv is None or mv not in board.legal_moves:
        return {"legal": False, "correct": False}
    san = board.san(mv)
    own = item["id"] == "own_game"
    correct = mv.uci() in item["keeps_uci"]
    keepers = item["keeps_san"]
    if correct:
        text = (WORDS["right_own"] if own else WORDS["right"]).format(move=san, result=item["result"])
    else:
        key = ("wrong_own_" if own else "wrong_") + ("one" if len(keepers) == 1 else "many")
        text = WORDS[key].format(keepers=_names(keepers), result=item["result"])
    out = {"legal": True, "correct": correct, "move_san": san, "text": text,
           "keeps_uci": item["keeps_uci"]}
    if own and item.get("played_san"):
        out["your_game"] = WORDS["your_game"].format(played=item["played_san"])
    return out


async def record(db, user_id: str, item: Mapping[str, Any], correct: bool, now=None) -> Dict[str, Any]:
    from services import answer_memory as am

    return await am.record_answer(db, user_id, TOPIC_KEY, item_id=item_id(item["id"]), correct=correct,
                                  help_state=am.HELP_NONE, surface=SURFACE, ref_kind=REF_KIND, now=now)


# --------------------------------------------------------------------------
# The verdict, read back from coach memory, and what comes next
# --------------------------------------------------------------------------
async def first_answers(db, user_id: str) -> Dict[str, bool]:
    """item key -> right on his first answer (later answers do not count)."""
    doc = await db.coaching_topics.find_one({"user_id": user_id, "topic_key": TOPIC_KEY},
                                            {"_id": 0, "events": 1}) or {}
    out: Dict[str, bool] = {}
    for e in doc.get("events") or ():
        rid = str((e.get("ref") or {}).get("id") or "")
        key = rid.split(":", 1)[-1]
        if e.get("surface") != SURFACE or key not in ORDER or key in out or not e.get("answer"):
            continue
        out[key] = str(e["answer"]).startswith("right")
    return out


def verdict_of(firsts: Mapping[str, bool]) -> Dict[str, Any]:
    right = [k for k in ORDER if firsts.get(k) is True]
    wrong = [k for k in ORDER if firsts.get(k) is False]
    status = "confirmed" if len(wrong) >= CONFIRM_AT else "dropped" if len(right) >= DROP_AT else "open"
    return {"status": status, "right": right, "wrong": wrong, "asked": len(right) + len(wrong),
            "missed_ideas": [IDEA_FOR[k] for k in wrong if k in IDEA_FOR] if status == "confirmed" else []}


async def next_pick(db, user_id: str, missed: Sequence[str], now: Optional[datetime] = None
                    ) -> Optional[Dict[str, Any]]:
    """The day card's knowledge pick for him, made from the inputs Home gives
    it (as defensive_move_lesson.picker), with `missed` as this check found
    it. With `missed` empty it is exactly the pick his day card shows."""
    from datetime import date

    from services import daily_plan as dp
    from services import player_coach_file as pcf

    try:
        day = date.today()
        history = await db[dp.COLLECTION].find(
            {"user_id": user_id, "day": {"$lt": day.isoformat()}},
            {"_id": 0, "day": 1, "size": 1, "tasks": 1}).sort("day", -1).limit(60).to_list(None)
        file = await db[pcf.COLLECTION].find_one({"user_id": user_id}, {"_id": 0, "rating": 1}) or {}
        priority, game, rec = await dp._knowledge_and_game(db, user_id, file, history)
        plan, _ = await dp.curriculum(db, user_id, file.get("rating"), history, day, rec, priority, game,
                                      now=now or datetime.now(timezone.utc), knowledge_missed=list(missed))
    except Exception:                                          # noqa: BLE001
        logger.exception("knowledge pick not read for %s", user_id)
        return None
    pick = (plan or {}).get("knowledge")
    if not pick:
        return None
    # Not the picker's reason_text: "come up in your games" is not why here.
    return {**{k: pick.get(k) for k in ("id", "title", "reason_code")}, "url": lesson_url(pick.get("id"))}


def lesson_url(idea_id) -> Optional[str]:
    """The lesson page of a skill-tree idea, built as the day card builds it
    (daily_plan.lesson_candidates) but without its rating window: a missed
    endgame idea below his level has no day-card lesson otherwise."""
    from services.curriculum_map import _skill_tree
    from services.today_composer import _action_for_band

    sid = str(idea_id or "").split(":", 1)[-1]
    node = _skill_tree().get(sid)
    if not node:
        return None
    try:
        return _action_for_band("intermediate", {"kind": node.get("kind"), "content_ref": node.get("content_ref") or "",
                                                 "skill_id": sid}).get("href")
    except Exception:                                          # noqa: BLE001
        logger.exception("no lesson link for %s", sid)
        return None


async def suspicion(db, user_id: str) -> str:
    """What made the coach suspect it: his own games, counted (a fact)."""
    gids = set()
    async for r in db.move_observations.find({"user_id": user_id}, {"_id": 0, "fen_before": 1, "game_id": 1}):
        if r.get("fen_before") and r.get("game_id") not in gids and rook_ending(chess.Board(r["fen_before"])):
            gids.add(r["game_id"])
    if not gids:
        return WORDS["suspect_none"]
    lost = 0
    async for g in db.games.find({"user_id": user_id, "game_id": {"$in": list(gids)}},
                                 {"_id": 0, "result": 1, "user_color": 1}):
        res, col = g.get("result"), g.get("user_color")
        if (res == "1-0" and col == "black") or (res == "0-1" and col == "white"):
            lost += 1
    return WORDS["suspect"].format(n=len(gids), lost=lost)


async def state(db, user_id: str) -> Dict[str, Any]:
    """The verdict so far and, once there is one, what the coach teaches next.
    `verdict_text`, not `text`: the answer route adds this to the grade, whose
    own `text` (right or wrong) must not be overwritten."""
    from services.coaching_objective import active_objective, objective_title

    v = verdict_of(await first_answers(db, user_id))
    if v["status"] == "open" and not await items_for(db, user_id):
        # Nothing left to ask (his own position could not be found) and no
        # 2 of 3: no verdict, and nothing in his plan changes.
        v = {**v, "status": "short"}
    out: Dict[str, Any] = {"verdict": v}
    if v["status"] == "open":
        out["verdict_text"] = WORDS["open"]
        return out
    if v["status"] == "confirmed":
        out["verdict_text"] = WORDS["confirmed"].format(wrong=len(v["wrong"]), asked=v["asked"])
        out["next"] = await next_pick(db, user_id, v["missed_ideas"])
        if out["next"] and out["next"].get("title"):
            out["next_text"] = WORDS["next_confirmed"].format(title=out["next"]["title"])
        return out
    out["verdict_text"] = (WORDS["short"] if v["status"] == "short" else
                   WORDS["dropped"].format(right=len(v["right"]), asked=v["asked"]))
    obj = None
    try:
        obj = await active_objective(db, user_id)
    except Exception:                                          # noqa: BLE001
        logger.exception("active objective not read for %s", user_id)
    title = (obj or {}).get("title") or objective_title((obj or {}).get("topic_key"))
    out["lead"] = WORDS["keep_lead"].format(objective=title) if title else WORDS["keep_plan"]
    out["next"] = await next_pick(db, user_id, [])
    if out["next"] and out["next"].get("title"):
        out["next_text"] = WORDS["next_same"].format(title=out["next"]["title"])
    return out


async def items_for(db, user_id: str) -> List[Dict[str, Any]]:
    """The positions, in order, that he has not answered yet."""
    done = await first_answers(db, user_id)
    theory = theory_items()
    out = []
    for key in ORDER:
        if key in done:
            continue
        item = await own_game_item(db, user_id) if key == "own_game" else theory.get(key)
        if item:
            out.append(page_item(item))
    return out
