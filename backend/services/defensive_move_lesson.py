"""The defensive move: a lesson for strong students, from their own games.

Milestone 8B. The idea is the curriculum's own (theme:defensive_move, level
1810, data/daily_themes.json): "Not every position has an attack for you.
Sometimes the best move stops your opponent's threat."

Where the positions come from: the student's own moves that the analysis
pipeline already marked `ignored_opponent_threat` (move_observations, written
by the deriver: the opponent's last move newly attacked one of his pieces and
his move did not answer it). Each one is checked again here with the engine
before it is used (verify):

  - he is not in check, and the side to move is his;
  - the threat is real: if he passed, the opponent's best move is a capture
    that gains at least THREAT_MIN_CP;
  - his game move left that piece where it was, and the engine's best reply
    to his move takes it;
  - his game move is at least MIN_LOSS_CP below the best move;
  - the best move is a defence: it moves the attacked piece, or the engine's
    best reply to it no longer takes that piece; and it does not win
    outright (at most BEST_MAX_CP for him: then it is a tactic, not a
    defence);
  - right = within ACCEPT_CP of the best move (MULTIPV moves are scored; a
    position where all of them are right is too easy to teach and dropped).

Engine settings follow the repeatable lesson-lines setting: one thread, a new
game (cleared hash) per search, fixed depth.

Nothing here writes a store of its own. Items travel to the page sealed
(sign_item / read_item: encrypted, so the answer cannot be read from them),
so the server can grade an answer without keeping the lesson anywhere. Answers go to coach memory through
answer_memory.record_answer on the curriculum idea's own topic
("lesson:theme:defensive_move"), which curriculum_map.build_standings reads.

Every chess fact the student reads is a board fact (python-chess) or an engine
fact from verify(). The fixed sentences hold no chess reason of their own.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import chess
import chess.engine

logger = logging.getLogger(__name__)

IDEA_ID = "theme:defensive_move"
TOPIC_KEY = f"lesson:{IDEA_ID}"
GAME_TOPIC = "opponent_threats"
PREREQ_ID = "theme:hanging_piece"
SURFACE = "defensive_move_lesson"
REF_KIND = "lesson"

THREAT_MIN_CP = 200
MIN_LOSS_CP = 150
BEST_MAX_CP = 600
ACCEPT_CP = 50
MULTIPV = 8
DEPTH = 16
MATE_CP = 10000
CANDIDATES_READ = 200
BUILD_MAX = 12

# Phases of the lesson. Only "practice" and "harder" pages leave the idea
# unnamed; everything else is answered with the idea on the page.
PHASES = ("show", "guided", "practice", "harder", "worked")
NAMED_PHASES = ("show", "guided", "worked")

_NAME = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop",
         chess.ROOK: "rook", chess.QUEEN: "queen", chess.KING: "king"}

# Fixed sentences, for the reviewer. {..} are filled from board or engine
# facts only.
WORDS = {
    "title": "The defensive move",
    "idea": "Not every position has an attack for you. Sometimes the best move stops your opponent's threat.",
    "why_you": "In {n} of your {games} analysed games, your opponent's move attacked one of your pieces and your next move left it there.",
    "routine": [
        "After your opponent moves, ask what that move attacks.",
        "If something of yours can be taken, deal with that first.",
        "Then choose the move that keeps your position.",
    ],
    "show_prompt": "Your opponent just played {last}. What does it attack? Tap the piece.",
    "show_right": "Yes. {last} attacks your {piece} on {square}.",
    "show_wrong": "Look again at {last}. Which of your pieces can it take?",
    "show_game": "In your game you played {played}. Then {reply} took your {piece}.",
    "show_best": "The move that keeps the position is {best}.",
    # When more than one move holds (within ACCEPT_CP of the best, same engine
    # run), never present the best one as the only answer.
    "holds_also_one": "{best} keeps the position. {others} works too.",
    "holds_also_many": "{best} keeps the position. {others} work too.",
    "guided_prompt": "Find the move that deals with the threat.",
    "practice_prompt": "Your move.",
    "hint_1": "Your opponent's last move was {last}.",
    "hint_2": "Your {piece} on {square} can be taken by the {attacker} on {from_square}.",
    "right": "Yes. {move} keeps the position.",
    "right_also": "Yes. {move} keeps the position. {best} does too.",
    "wrong": "Not this one. After {move}, {reply} takes your {piece}. {holds}",
    "wrong_other": "Not this one. {holds}",
    "wrong_holds_one": "The move was {best}.",
    "game_was": "In your game you played {played}.",
}


# --------------------------------------------------------------------------
# Engine facts
# --------------------------------------------------------------------------
def _cp(score: chess.engine.PovScore, pov: chess.Color) -> int:
    return int(score.pov(pov).score(mate_score=MATE_CP))


def _search(engine, board: chess.Board, depth: int, multipv: int = 1,
            root_moves: Optional[Sequence[chess.Move]] = None) -> List[Mapping[str, Any]]:
    """One search with a cleared hash (a new game each time)."""
    out = engine.analyse(board, chess.engine.Limit(depth=depth), multipv=multipv,
                         root_moves=list(root_moves) if root_moves else None, game=object())
    return out if isinstance(out, list) else [out]


def verify(fen: str, game_uci: str, engine, depth: int = DEPTH) -> Dict[str, Any]:
    """Every engine and board fact the lesson needs for one position, or
    {"ok": False, "why": ...}. `game_uci` is the move he played."""
    board = chess.Board(fen)
    me = board.turn
    try:
        game_move = chess.Move.from_uci(game_uci)
    except ValueError:
        return {"ok": False, "why": "bad_game_move"}
    if board.is_check():
        return {"ok": False, "why": "in_check"}
    if game_move not in board.legal_moves:
        return {"ok": False, "why": "game_move_illegal"}

    ranked = _search(engine, board, depth, multipv=MULTIPV)
    lines = [(_cp(i["score"], me), i["pv"][0]) for i in ranked if i.get("pv")]
    if not lines:
        return {"ok": False, "why": "no_search"}
    best_cp, best = lines[0]
    if best_cp > BEST_MAX_CP:
        return {"ok": False, "why": "winning_anyway", "best_cp": best_cp}
    accept = [m for cp, m in lines if cp >= best_cp - ACCEPT_CP]
    if len(lines) >= MULTIPV and len(accept) == len(lines):
        return {"ok": False, "why": "too_many_good_moves"}

    # The threat: what the opponent takes if he passes.
    passed = board.copy()
    passed.push(chess.Move.null())
    threat_info = _search(engine, passed, depth)[0]
    if not threat_info.get("pv"):
        return {"ok": False, "why": "no_threat_line"}
    threat = threat_info["pv"][0]
    pass_cp = _cp(threat_info["score"], me)
    if not passed.is_capture(threat):
        return {"ok": False, "why": "threat_not_a_capture"}
    if best_cp - pass_cp < THREAT_MIN_CP:
        return {"ok": False, "why": "threat_too_small", "size": best_cp - pass_cp}
    target = threat.to_square
    victim = board.piece_at(target)
    if victim is None or victim.color != me:
        return {"ok": False, "why": "threat_not_on_a_piece"}

    # The best move is a defence of that piece.
    if best.from_square != target:
        after_best = board.copy()
        after_best.push(best)
        answer = _search(engine, after_best, depth)[0]
        if answer.get("pv") and answer["pv"][0].to_square == target and after_best.is_capture(answer["pv"][0]):
            return {"ok": False, "why": "best_move_is_not_a_defence"}

    # His game move left the piece there, and the best reply takes it.
    if game_move in accept:
        return {"ok": False, "why": "game_move_was_right"}
    if game_move.from_square == target:
        return {"ok": False, "why": "game_move_moved_the_piece"}
    played = board.copy()
    played.push(game_move)
    reply_info = _search(engine, played, depth)[0]
    if not reply_info.get("pv"):
        return {"ok": False, "why": "no_reply_line"}
    reply = reply_info["pv"][0]
    game_cp = -_cp(reply_info["score"], not me)
    if reply.to_square != target or not played.is_capture(reply):
        return {"ok": False, "why": "reply_does_not_take_it"}
    if best_cp - game_cp < MIN_LOSS_CP:
        return {"ok": False, "why": "game_move_too_close", "loss": best_cp - game_cp}

    attacker_sq = threat.from_square
    attacker = board.piece_at(attacker_sq)
    level = "harder" if len(accept) == 1 else "standard"
    return {
        "ok": True,
        "fen": fen,
        "side": "white" if me == chess.WHITE else "black",
        "best": best.uci(), "best_san": board.san(best), "best_cp": best_cp,
        "accept": [m.uci() for m in accept],
        "accept_san": [board.san(m) for m in accept],
        "game": game_move.uci(), "game_san": board.san(game_move), "game_cp": game_cp,
        "reply": reply.uci(), "reply_san": played.san(reply),
        "threat": threat.uci(), "threat_san": passed.san(threat), "threat_size_cp": best_cp - pass_cp,
        "piece": _NAME[victim.piece_type], "square": chess.square_name(target),
        "attacker": _NAME[attacker.piece_type] if attacker else "piece",
        "attacker_square": chess.square_name(attacker_sq),
        "level": level,
        "depth": depth,
    }


# --------------------------------------------------------------------------
# Sealed items: the lesson lives on the page, never in a store
# --------------------------------------------------------------------------
# Encrypted and authenticated (Fernet), so the page can carry a position and
# its answer without the student being able to read the answer from it.
def _fernet():
    from cryptography.fernet import Fernet

    secret = os.environ.get("JWT_SECRET") or os.environ.get("SECRET_KEY") or ""
    if not secret:
        raise RuntimeError("no sealing secret")
    key = hashlib.sha256(("defensive_move_lesson:" + secret).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def sign_item(item: Mapping[str, Any]) -> str:
    return _fernet().encrypt(json.dumps(item, sort_keys=True, separators=(",", ":")).encode()).decode()


def read_item(token: str) -> Optional[Dict[str, Any]]:
    try:
        return json.loads(_fernet().decrypt(str(token or "").encode()))
    except Exception:                                          # noqa: BLE001
        return None


def item_id(fen: str) -> str:
    """Stable per board, so the same position is a retry, never a fresh proof."""
    return "defensive_move:" + hashlib.sha256(fen.encode()).hexdigest()[:12]


# --------------------------------------------------------------------------
# What the page shows (no answer in it)
# --------------------------------------------------------------------------
def page_item(v: Mapping[str, Any], phase: str, last_san: Optional[str], last_uci: Optional[str]) -> Dict[str, Any]:
    signed = {k: v[k] for k in ("fen", "best", "best_san", "accept", "accept_san", "game", "game_san",
                                "reply", "reply_san", "piece", "square", "attacker", "attacker_square",
                                "level")}
    signed.update({"phase": phase, "last_san": last_san, "id": item_id(v["fen"])})
    return {"token": sign_item(signed), "id": signed["id"], "fen": v["fen"], "side": v["side"],
            "phase": phase, "level": v["level"], "last_san": last_san, "last_uci": last_uci}


def hint(item: Mapping[str, Any], level: int) -> Dict[str, Any]:
    """Level 1 names his opponent's last move; level 2 names the piece that can
    be taken and by what, with an arrow. Board facts only."""
    if level <= 1 and item.get("last_san"):
        return {"level": 1, "text": WORDS["hint_1"].format(last=item["last_san"])}
    return {"level": 2,
            "text": WORDS["hint_2"].format(piece=item["piece"], square=item["square"],
                                            attacker=item["attacker"], from_square=item["attacker_square"]),
            "arrow": [item["attacker_square"], item["square"]]}


def help_state(phase: str, hint_shown: bool) -> str:
    """Honest help (answer_memory.HELP_GIVEN): a hint is help; a page that
    names the idea is help ("idea_named"); only an unnamed page with no hint
    is "none"."""
    if hint_shown:
        return "hint"
    if phase in NAMED_PHASES:
        return "idea_named"
    return "none"


OTHERS_NAMED = 3


def holds_text(item: Mapping[str, Any], single_key: str) -> str:
    """The sentence naming the move that holds. When the engine run found more
    than one move within ACCEPT_CP of the best (the moves grade() accepts),
    name the best one and up to OTHERS_NAMED others, in the engine's order,
    so one engine suggestion is never shown as the only right answer."""
    best = item["best_san"]
    others = [s for s in (item.get("accept_san") or []) if s != best][:OTHERS_NAMED]
    if not others:
        return WORDS[single_key].format(best=best)
    names = others[0] if len(others) == 1 else ", ".join(others[:-1]) + " and " + others[-1]
    key = "holds_also_one" if len(others) == 1 else "holds_also_many"
    return WORDS[key].format(best=best, others=names)


def grade(item: Mapping[str, Any], move_uci: str) -> Dict[str, Any]:
    board = chess.Board(item["fen"])
    try:
        mv = chess.Move.from_uci(str(move_uci or "")[:5])
    except ValueError:
        mv = None
    if mv is None or mv not in board.legal_moves:
        return {"legal": False, "correct": False}
    if mv.promotion is None and chess.square_rank(mv.to_square) in (0, 7) \
            and board.piece_at(mv.from_square) and board.piece_at(mv.from_square).piece_type == chess.PAWN:
        mv = chess.Move(mv.from_square, mv.to_square, promotion=chess.QUEEN)
    san = board.san(mv)
    correct = mv.uci() in item["accept"]
    out = {"legal": True, "correct": correct, "move_san": san, "best_san": item["best_san"]}
    if correct:
        out["text"] = (WORDS["right"].format(move=san) if mv.uci() == item["best"]
                       else WORDS["right_also"].format(move=san, best=item["best_san"]))
    elif mv.uci() == item["game"]:
        out["text"] = WORDS["wrong"].format(move=san, reply=item["reply_san"], piece=item["piece"],
                                            holds=holds_text(item, "wrong_holds_one"))
    else:
        out["text"] = WORDS["wrong_other"].format(holds=holds_text(item, "wrong_holds_one"))
    if mv.uci() != item["game"]:
        out["game_was"] = WORDS["game_was"].format(played=item["game_san"])
    out["answer_uci"] = item["best"]
    return out


def show_step(item: Mapping[str, Any]) -> Dict[str, Any]:
    """The worked step from his own game: what the opponent's move attacked,
    what he played, what happened, and the move that holds."""
    return {
        "prompt": WORDS["show_prompt"].format(last=item.get("last_san") or "its move"),
        "target": item["square"],
        "right": WORDS["show_right"].format(last=item.get("last_san") or "That move", piece=item["piece"],
                                            square=item["square"]),
        "wrong": WORDS["show_wrong"].format(last=item.get("last_san") or "the last move"),
        "game": WORDS["show_game"].format(played=item["game_san"], reply=item["reply_san"], piece=item["piece"]),
        "best": holds_text(item, "show_best"),
        "arrows": [[item["attacker_square"], item["square"]]],
    }


# --------------------------------------------------------------------------
# Building one student's lesson
# --------------------------------------------------------------------------
def could_be_threat(fen: str, game_uci: str, strict: bool = False) -> bool:
    """Board facts only, before any engine time: he is not in check, one of
    his pieces is attacked, and after his game move a piece of his is still
    attacked on a square it stood on before. `strict`: the piece is also
    unguarded or attacked by something worth less (_en_prise), which finds
    most verified positions first. verify() decides in every case."""
    try:
        board = chess.Board(fen)
        mv = chess.Move.from_uci(game_uci)
    except ValueError:
        return False
    if board.is_check() or mv not in board.legal_moves:
        return False
    me = board.turn

    def hit(b: chess.Board, sq: int) -> bool:
        if strict:
            return _en_prise(b, sq, me)
        p = b.piece_at(sq)
        return p is not None and p.color == me and p.piece_type != chess.KING and b.is_attacked_by(not me, sq)

    attacked = {sq for sq in board.piece_map() if hit(board, sq)}
    if not attacked:
        return False
    after = board.copy()
    after.push(mv)
    return any(sq != mv.from_square and hit(after, sq) for sq in attacked)


_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}


def _en_prise(board: chess.Board, sq: int, me: Optional[chess.Color] = None) -> bool:
    """A piece of his (not the king) that the other side attacks and that is
    unguarded or attacked by something worth less (the chance field's rule)."""
    p = board.piece_at(sq)
    me = board.turn if me is None else me
    if p is None or p.color != me or p.piece_type == chess.KING:
        return False
    attackers = board.attackers(not me, sq)
    if not attackers:
        return False
    if not board.attackers(me, sq):
        return True
    return min(_VALUE[board.piece_at(a).piece_type] for a in attackers) < _VALUE[p.piece_type]


async def candidates(db, user_id: str) -> List[Dict[str, Any]]:
    """His own moves that lost at least MIN_LOSS_CP with a piece of his left
    attacked (could_be_threat). The ones the pipeline already marked as an
    ignored threat come first, then the costliest."""
    rows = await db.move_observations.find(
        {"user_id": user_id, "cp_loss": {"$gte": MIN_LOSS_CP}},
        {"_id": 0, "fen_before": 1, "move_uci": 1, "move_san": 1, "cp_loss": 1, "game_id": 1,
         "move_number": 1, "opponent_previous": 1, "ignored_opponent_threat": 1}
    ).sort("cp_loss", -1).limit(CANDIDATES_READ).to_list(None)
    seen, out = set(), []
    for r in rows:
        fen = r.get("fen_before")
        if not fen or not r.get("move_uci") or fen in seen or not could_be_threat(fen, r["move_uci"]):
            continue
        seen.add(fen)
        out.append(r)
    out.sort(key=lambda r: (not r.get("ignored_opponent_threat"),
                            not could_be_threat(r["fen_before"], r["move_uci"], strict=True),
                            -(r.get("cp_loss") or 0)))
    return out


# The day card links to this lesson (daily_plan.lesson_link) only when the
# student's own games hold enough rows to try. A count, no engine at card time.
URL = "/lessons/defensive-move"
CARD_MIN_ROWS = 3


async def card_ready(db, user_id: str) -> bool:
    n = await db.move_observations.count_documents(
        {"user_id": user_id, "ignored_opponent_threat": True, "cp_loss": {"$gte": MIN_LOSS_CP}},
        limit=CARD_MIN_ROWS)
    return n >= CARD_MIN_ROWS


async def threat_counts(db, user_id: str) -> Dict[str, int]:
    """In how many of his analysed games he left an attacked piece where it
    was and it cost at least MIN_LOSS_CP (the pipeline's own field)."""
    games = await db.move_observations.distinct("game_id", {"user_id": user_id})
    hit = await db.move_observations.distinct(
        "game_id", {"user_id": user_id, "ignored_opponent_threat": True, "cp_loss": {"$gte": MIN_LOSS_CP}})
    return {"games": len(games), "n": len(set(hit))}


def open_engine():
    from config import ANALYSIS_STOCKFISH_PATH  # noqa: WPS433

    eng = chess.engine.SimpleEngine.popen_uci(ANALYSIS_STOCKFISH_PATH)
    eng.configure({"Threads": 1, "Hash": 16})
    return eng


def build_verified(rows: Sequence[Mapping[str, Any]], engine, depth: int = DEPTH,
                   want: int = BUILD_MAX) -> List[Dict[str, Any]]:
    out = []
    for r in rows:
        if len(out) >= want:
            break
        try:
            v = verify(r["fen_before"], r["move_uci"], engine, depth)
        except Exception:                                      # noqa: BLE001
            logger.exception("defensive move check failed")
            continue
        if v.get("ok"):
            v["last_san"] = (r.get("opponent_previous") or {}).get("move_san")
            out.append(v)
    return out


# --------------------------------------------------------------------------
# Items for one phase, verified on demand (an in-process cache only)
# --------------------------------------------------------------------------
_VERIFIED: Dict[tuple, Dict[str, Any]] = {}
_CACHE_MAX = 2000


def _verify_cached(row: Mapping[str, Any], engine, depth: int) -> Dict[str, Any]:
    key = (row["fen_before"], row["move_uci"], depth)
    if key not in _VERIFIED:
        if len(_VERIFIED) >= _CACHE_MAX:
            _VERIFIED.clear()
        v = verify(row["fen_before"], row["move_uci"], engine, depth)
        if v.get("ok"):
            v["last_san"] = (row.get("opponent_previous") or {}).get("move_san")
        _VERIFIED[key] = v
    return _VERIFIED[key]


def pick_items(rows: Sequence[Mapping[str, Any]], phase: str, n: int, skip_ids: Iterable[str],
               engine, depth: int = DEPTH) -> List[Dict[str, Any]]:
    """Up to `n` verified positions for `phase`, never one in `skip_ids`.
    "harder" takes only positions with a single right move; the other phases
    take the rest first, so the hard ones are kept for "harder"."""
    skip = set(skip_ids)
    hard, easy = [], []
    for r in rows:
        if item_id(r["fen_before"]) in skip:
            continue
        v = _verify_cached(r, engine, depth)
        if not v.get("ok"):
            continue
        (hard if v["level"] == "harder" else easy).append(v)
        if phase == "harder" and len(hard) >= n:
            break
        if phase != "harder" and len(easy) >= n:
            break
    chosen = hard[:n] if phase == "harder" else (easy + hard)[:n]
    return [page_item(v, phase, v.get("last_san"), None) for v in chosen]


def answered_ids(topic_doc: Optional[Mapping[str, Any]]) -> List[str]:
    """Items this lesson already asked him (his coach memory, this surface)."""
    out = []
    for ev in (topic_doc or {}).get("events") or ():
        if ev.get("surface") == SURFACE:
            rid = str((ev.get("ref") or {}).get("id") or "")
            if rid:
                out.append(rid.split(":threat")[0])
    return out


# --------------------------------------------------------------------------
# What he does next
# --------------------------------------------------------------------------
# answer_memory's decision -> this lesson's next activity. The decision is
# made from his answers (answer_memory.learning_state); this table only says
# which part of the lesson carries it out.
NEXT = {
    "establish_understanding": {"phase": "guided",
                                "title": "A position from your own game, with the idea on the page."},
    "worked_example": {"phase": "worked",
                       "title": "A worked example. The threat is shown before you choose your move."},
    "same_idea_less_help": {"phase": "practice",
                            "title": "Three more positions from your games, on your own."},
    "harder_unseen_position": {"phase": "harder",
                               "title": "Harder positions from your games: only one move holds."},
    "revisit_idea": {"phase": "guided",
                     "title": "Back to the idea, with a position you have not seen."},
    "move_on_check_later": {"phase": None,
                            "title": "You have this. The coach checks it again later."},
}


async def topic_doc(db, user_id: str) -> Optional[Dict[str, Any]]:
    return await db.coaching_topics.find_one({"user_id": user_id, "topic_key": TOPIC_KEY},
                                             {"_id": 0, "topic_key": 1, "events": 1})


async def state_and_next(db, user_id: str, missed_in_games: bool = False) -> Dict[str, Any]:
    """His learning state on this idea (coach memory, answer_memory's rule),
    the lesson activity it decides, and the day card's own pick
    (daily_plan.curriculum, the curriculum_map picker)."""
    from services import answer_memory as am

    doc = await topic_doc(db, user_id)
    games = await db.games.find({"user_id": user_id},
                                {"_id": 0, "game_id": 1, "platform": 1, "rated": 1, "played_at_utc": 1,
                                 "played_at": 1}).sort("played_at_utc", -1).limit(60).to_list(None)
    obs = []
    if doc:
        obs = await db.move_observations.find(
            {"user_id": user_id, "game_id": {"$in": [g["game_id"] for g in games if g.get("game_id")]},
             "$or": [{"ignored_opponent_threat": True}, {"responded_to_threat": True}]},
            {"_id": 0, "game_id": 1, "move_number": 1, "color": 1, "ignored_opponent_threat": 1,
             "responded_to_threat": 1}).to_list(None)
    state = am.topic_learning_state(TOPIC_KEY, [doc] if doc else [], games=games, obs_rows=obs,
                                    game_topic=GAME_TOPIC)
    nxt = dict(NEXT[state["decision"]])
    nxt["decision"] = state["decision"]
    return {"state": state["state"], "evidence": state["evidence"], "next": nxt,
            "picker": await picker(db, user_id, missed_in_games)}


async def picker(db, user_id: str, missed_in_games: bool = False) -> Optional[Dict[str, Any]]:
    """The day card's own NEW pick, made from the inputs Home gives it
    (daily_plan._picks: past days, the idea record, its priority list, the
    prepared game and the player file's rating), so "Your day card" on this
    page names what his day card shows. `missed_in_games` is no longer used:
    feeding the picker a list Home does not feed it made this page name a
    different pick than Home (17 Dec, local proof)."""
    from datetime import date, datetime, timezone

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
                                      now=datetime.now(timezone.utc))
    except Exception:                                          # noqa: BLE001
        logger.exception("picker not read for %s", user_id)
        return None
    pick = (plan or {}).get("tactic")
    if not pick:
        return None
    return {k: pick.get(k) for k in ("id", "title", "state", "reason_code", "reason_text", "after")}
