"""The one idea a finished coach game teaches (chessguru_tasks/CURRICULUM/
coach_game_ending_scope.md, approved 14 Dec).

Mohit: "I should feel like I learnt something new when I finished my game."
The end screen used to name one move ("The move to look at again is Nf3").
Now every finished game ends with one curriculum idea, said as its principle,
and nothing is made up. The first of these that exists:

  1. "new"  - a move of his this game proved on the board, on an idea he has
              not yet done alone and is ready for: teach that idea;
  2. "good" - a good move of his the board proves (a free piece taken; no
              piece left loose all game), said as the habit it shows;
  3. "next" - the curriculum's next NEW idea, said as that.

A proven mistake on an idea he already does alone is a slip, not a weakness:
it is named as a slip and never taught as new.

Pure functions over the finished coach_sessions document and his curriculum
standings: no engine, no model, no store of its own. The words are the
curriculum's own (a First Steps class's rule, a theme's idea line) and the
coach's proven words from the game.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional

import chess

# A proven kind (unified_pwc_coaching_2.real_reason_words / plain_words, kept
# on the decision as proof.rule_name "reason_<kind>") -> the idea it teaches.
# Checked position by position (tests/test_coach_game_idea.py). A kind not
# here teaches nothing. "can_take" / "left_hanging" and a guardian stop on a
# piece are decided on the board: see _taken_piece_idea.
KIND_IDEA = {
    "better_takes": "steps:captures",          # he could take a piece for free
    "reply_wins": "steps:before_you_move",     # their reply took something for nothing
    "lets_mate": "steps:before_you_move",      # his move let them force mate
    "loses_castling": "steps:opening_basics",  # a check made his king move before castling
    "keeps_pin": "theme:pin",                  # he let a pinned piece go
    "trapped": "theme:trapped_piece",          # a piece of his had no safe square
}
TAKEN = {"can_take", "left_hanging", "guard_take"}

_A_REAL_MISTAKE = {"mistake", "blunder"}
_YOUR_PIECE = re.compile(r"your (pawn|knight|bishop|rook|queen) on ([a-h][1-8])")
NAMED = (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
# "No piece left loose all game" means something only over a real game.
KEPT_SAFE_MIN_MOVES = 12


# --------------------------------------------------------------------------
# Words, from the curriculum's own data
# --------------------------------------------------------------------------
def idea_words(idea_id: str) -> Optional[Dict[str, str]]:
    """{title, principle} for a First Steps habit or a ladder theme."""
    family, _, key = idea_id.partition(":")
    if family == "steps":
        from services import first_steps as fs

        cls = fs.class_by_id(key)
        if not cls or not cls.get("rule"):
            return None
        return {"title": str(cls.get("what") or cls["title"]), "principle": str(cls["rule"])}
    if family == "theme":
        from services.topic_practice_themes import daily_themes

        row = daily_themes().get(key)
        if not row or not row.get("idea"):
            return None
        return {"title": str(row["title"]), "principle": str(row["idea"])}
    return None


def practice_link(idea_id: str, passed: bool) -> Dict[str, str]:
    """Where the idea is practised now: a habit's class until it is passed,
    then its positions from real games; a theme's puzzles at his level."""
    family, _, key = idea_id.partition(":")
    if family == "theme":
        return {"label": "Try it now: three puzzles", "href": f"/training/theme/theme-{key}?count=3"}
    from services import habit_positions as hp

    if passed and hp.has_positions(key):
        return {"label": "Try it now: three positions", "href": f"/learn-the-moves?class={key}&practice=1"}
    return {"label": "Learn it now", "href": f"/learn-the-moves?class={key}"}


# --------------------------------------------------------------------------
# What this game proved
# --------------------------------------------------------------------------
def _move_number(entry: Mapping[str, Any], index: int) -> int:
    fen = entry.get("fen_before")
    return chess.Board(fen).fullmove_number if fen else index // 2 + 1


def _taken_piece_idea(entry: Mapping[str, Any], words: str) -> Optional[str]:
    """A piece of his could be taken after his move. With no protector it was
    loose (the loose-pieces habit); protected and still lost, the check before
    every move is what was missing."""
    found = _YOUR_PIECE.search(words or "")
    fen = entry.get("fen_after")
    if not found or not fen:
        return None
    board = chess.Board(fen)
    square = chess.parse_square(found.group(2))
    piece = board.piece_at(square)
    if piece is None or piece.piece_type == chess.KING:
        return None
    return "steps:loose_pieces" if not board.attackers(piece.color, square) else "steps:before_you_move"


def _kind_of(decision: Mapping[str, Any]) -> Optional[str]:
    """The proven kind of a stored decision, or None when its words were not
    proven on the board."""
    rule = str(decision.get("rule_name") or "")
    if decision.get("layer") == "critical_interrupt" and decision.get("outcome") == "overridden":
        text = str(decision.get("text") or "")
        return "guard_take" if "can be taken" in text else "lets_mate" if "checkmate" in text else None
    if decision.get("layer") == "advisory" and decision.get("caption_verified") and rule.startswith("reason_"):
        return rule[len("reason_"):]
    return None


def _rederived(index: int, entry: Mapping[str, Any], color: str, rating: int) -> Optional[Dict[str, str]]:
    """For a game played before decisions kept their rule_name: what the board
    alone proves about one of his moves (plain_words, the same words the coach
    uses in the game; services/after_game_words reads them the same way)."""
    from services.coach_game_scores import white_scores
    from services.realtime_coaching_feedback import _classify_move_quality
    from services.unified_pwc_coaching_2 import plain_words

    scores = white_scores(entry, color)
    fen, uci = entry.get("fen_before"), str(entry.get("uci") or "")
    if scores is None or not fen or not uci:
        return None
    board = chess.Board(fen)
    move = chess.Move.from_uci(uci)
    if move not in board.legal_moves:
        return None
    best = str(entry.get("best_move") or "")
    if best == board.san(move):
        return None
    if _classify_move_quality(scores[0], scores[1], color, rating) not in _A_REAL_MISTAKE:
        return None
    said = plain_words(fen, uci, {"eval_before": scores[0], "eval_after": scores[1], "best_move": best})
    return {"kind": said["kind"], "words": said["words"]} if said else None


def proven_moments(session_doc: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """His moves this game proved wrong on the board, each with the idea it
    teaches, the costliest first."""
    moves = session_doc.get("move_history") or []
    color = str(session_doc.get("user_color") or "white").lower()
    rating = int(session_doc.get("user_rating") or 1200)
    by_index: Dict[int, Dict[str, Any]] = {}
    for d in session_doc.get("coaching_decisions") or []:
        kind = _kind_of(d)
        index_s, _, uci = str(d.get("move_key") or "").partition(":")
        if not kind or not index_s.isdigit() or int(index_s) >= len(moves):
            continue
        index = int(index_s)
        if moves[index].get("uci") != uci or moves[index].get("by") != "player":
            continue
        by_index[index] = {"kind": kind, "words": str(d.get("text") or ""), "cp_loss": d.get("cp_loss") or 0,
                           "said": True}
    for index, entry in enumerate(moves):
        if entry.get("by") != "player" or index in by_index:
            continue
        try:
            found = _rederived(index, entry, color, rating)
        except Exception:                                    # noqa: BLE001 - one move, never the ending
            found = None
        if found:
            by_index[index] = {**found, "cp_loss": entry.get("cp_loss") or 0}
    out = []
    for index, m in by_index.items():
        entry = moves[index]
        kind = m["kind"]
        if kind in TAKEN:
            idea = _taken_piece_idea(entry, m["words"])
        elif kind == "missed_mate":
            # Only a mate in one he could have played names that idea.
            idea = "theme:mate_in_one" if str(entry.get("best_move") or "").endswith("#") else None
        else:
            idea = KIND_IDEA.get(kind)
        if not idea:
            continue
        out.append({"idea": idea, "kind": kind, "move_index": index, "san": entry.get("move"),
                    "move_number": _move_number(entry, index), "words": m["words"],
                    "said": bool(m.get("said")), "cp_loss": int(m["cp_loss"] or 0)})
    out.sort(key=lambda m: (-m["cp_loss"], m["move_index"]))
    return out


def good_move(session_doc: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """A good move of his the board proves: the last free piece he took (it had
    no protector, and was not a take-back), else no piece of his left loose all
    game. Board only."""
    moves = session_doc.get("move_history") or []
    mine = [(i, e) for i, e in enumerate(moves) if e.get("by") == "player" and e.get("fen_before") and e.get("uci")]
    for index, entry in reversed(mine):
        board = chess.Board(entry["fen_before"])
        move = chess.Move.from_uci(entry["uci"])
        target = board.piece_at(move.to_square)
        if move not in board.legal_moves or target is None or target.piece_type not in NAMED:
            continue
        if board.attackers(target.color, move.to_square):
            continue
        before = moves[index - 1] if index else {}
        if (before.get("uci") and before.get("fen_before")
                and chess.Move.from_uci(before["uci"]).to_square == move.to_square
                and chess.Board(before["fen_before"]).piece_at(move.to_square) is not None):
            continue                                         # it had just taken there: a trade, not a free piece
        piece = chess.piece_name(target.piece_type)
        square = chess.square_name(move.to_square)
        return {"idea": "steps:captures", "kind": "took_free", "move_index": index, "san": entry.get("move"),
                "move_number": _move_number(entry, index),
                "words": (f"On move {_move_number(entry, index)}, {entry.get('move')} took my {piece} "  # allow-noncentral-caption: board fact
                          f"on {square}. It had no protector.")}
    if len(mine) < KEPT_SAFE_MIN_MOVES:
        return None
    for _, entry in mine:
        if not entry.get("fen_after"):
            return None
        board = chess.Board(entry["fen_after"])
        me = not board.turn
        for square in chess.SquareSet(board.occupied_co[me]):
            if (board.piece_type_at(square) in NAMED and board.attackers(board.turn, square)
                    and not board.attackers(me, square)):
                return None
    return {"idea": "steps:loose_pieces", "kind": "kept_safe", "move_index": None, "san": None,
            "move_number": None,
            "words": "All game, you never left a knight, bishop, rook or queen under attack with no protector."}


# --------------------------------------------------------------------------
# The choice
# --------------------------------------------------------------------------
def step_toward(idea_id: str, ideas: Mapping[str, Any], standings: Mapping[str, Any],
                ready: Iterable[str]) -> Optional[str]:
    """The idea itself when he is ready for it; else the first step on the way
    to it that he is ready for (its prerequisites, in order, not yet
    established). A loose bishop in a brand-new student's game is taught as
    "spot every capture" first, because that is where the road to "pieces
    with no protector" starts (curriculum_map: captures -> threats ->
    loose_pieces)."""
    ready, seen, todo = set(ready), set(), [idea_id]
    while todo:
        iid = todo.pop(0)
        if iid in seen:
            continue
        seen.add(iid)
        if iid in ready:
            return iid
        st = standings.get(iid)
        if st is not None and st.moved_on:
            continue
        idea = ideas.get(iid)
        todo.extend(getattr(idea, "after", ()) or ())
    return None


def choose(session_doc: Mapping[str, Any], standings: Mapping[str, Any], ready: Iterable[str],
           ideas: Optional[Mapping[str, Any]] = None, level: Optional[int] = None,
           first_steps: bool = False, needs: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """{"case": "new" | "good" | "next", ...}. `standings`: curriculum_map
    standings; `ready`: idea ids he is ready for (curriculum_map.ready_ideas,
    with the game's habits in focus). "new" teaches the proven idea, or the
    first step toward it he is ready for ("toward" names the proven one).
    "next" carries no idea: the caller supplies the curriculum's next NEW;
    "seen" says the game did prove something, so the ending must not say
    nothing came up. `level`, `first_steps`: a good move is praised as a
    First Steps idea, with a link to its class, only while that class is
    offered to him (curriculum_map.offered; `needs`: the habits his evidence
    says he needs, None for the ceiling rule)."""
    from services import curriculum_map as cm

    if ideas is None:
        ideas = cm.curriculum_map()
    ready = set(ready)
    slip = None
    moments = proven_moments(session_doc)
    for m in moments:
        st = standings.get(m["idea"])
        if st is not None and st.established:
            slip = slip or m
            continue
        step = step_toward(m["idea"], ideas, standings, ready)
        if step and idea_words(step) and proof_line(m):
            toward = m["idea"] if step != m["idea"] else None
            return {"case": "new", **m, "idea": step, "toward": toward, "slip": None}
    good = good_move(session_doc)
    if good and idea_words(good["idea"]) and good["idea"] in ideas \
            and cm.offered(ideas[good["idea"]], level, first_steps, needs):
        return {"case": "good", **good, "slip": slip}
    return {"case": "next", "slip": slip, "seen": bool(moments)}


_MY_PIECE = re.compile(r"take my (pawn|knight|bishop|rook|queen) on ([a-h][1-8]) (for free|and come out ahead)")


def proof_line(m: Mapping[str, Any]) -> Optional[str]:
    """What this game showed, said after the game: from the board facts in the
    proven words, or the coach's own words quoted when they were said."""
    n, san, kind, words = m.get("move_number"), m.get("san"), m["kind"], str(m.get("words") or "")
    if kind in ("took_free", "kept_safe"):
        return f"{words} That is the habit."
    if kind in TAKEN:
        found = _YOUR_PIECE.search(words)
        if not found:
            return None
        warned = " I had asked you to look again." if kind == "guard_take" else ""
        return (f"On move {n} you played {san}. After it, I could take your "  # allow-noncentral-caption: board fact
                f"{found.group(1)} on {found.group(2)}.{warned}")
    if kind == "lets_mate":
        return f"On move {n} you played {san}. After it, I could force checkmate."  # allow-noncentral-caption: board fact
    if kind == "missed_mate":
        best = re.search(r"checkmate here: (\S+?)\.?$", words)
        return f"On move {n}, {best.group(1)} was checkmate." if best else None
    if kind == "better_takes":
        found = _MY_PIECE.search(words)
        if not found:
            return None
        return (f"On move {n}, instead of {san}, you could take my {found.group(1)} "  # allow-noncentral-caption: board fact
                f"on {found.group(2)} {found.group(3)}.")
    if m.get("said") and words:
        return f"On move {n} you played {san}, and I said: “{words}”"  # allow-noncentral-caption: quotes the game
    return None


def ending(choice: Mapping[str, Any], standings: Mapping[str, Any],
           next_task: Optional[Mapping[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The end screen's idea, in the student's words, or None.
    {case, idea, lead, headline, principle, proof, action}."""
    slip = choice.get("slip")
    slip_line = None
    if slip and idea_words(slip["idea"]):
        slip_line = (f"{slip['san']} on move {slip['move_number']} was a slip. "  # allow-noncentral-caption: names his move
                     f"You already know this one: {idea_words(slip['idea'])['title'].lower()}.")
    if choice["case"] in ("new", "good"):
        words = idea_words(choice["idea"])
        proof = proof_line(choice)
        if not words or not proof:
            return None
        st = standings.get(choice["idea"])
        passed = bool(st is not None and st.moved_on)
        return {"case": choice["case"], "idea": choice["idea"], "lead": slip_line,
                "headline": f"Today's idea: {words['title']}.", "principle": words["principle"],
                "proof": proof, "action": practice_link(choice["idea"], passed)}
    if not next_task or not next_task.get("url"):
        return None
    return {"case": "next", "idea": next_task.get("id"),
            "lead": slip_line or (None if choice.get("seen") else "Nothing new came up in this game."),
            "headline": f"Your next new idea: {next_task['title'].rstrip('.')}.",
            "principle": str(next_task.get("text") or ""), "proof": None,
            "action": {"label": "Start it", "href": next_task["url"]}}


# --------------------------------------------------------------------------
# For the routes
# --------------------------------------------------------------------------
async def for_session(db, user_id: str, session_doc: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The end screen's idea for a finished /play-with-coach-2 game. Reads his
    standings and level (indexed reads by user_id); never raises."""
    import logging

    try:
        from services import curriculum_map as cm
        from services import daily_plan as dp

        ideas = cm.curriculum_map()
        standings = await cm.load_standings(db, user_id, {})
        level = await dp.student_level(db, user_id)
        first_steps = cm.first_steps_student(await cm.said_at_welcome(db, user_id))
        moments = proven_moments(session_doc)
        habits = {m["idea"] for m in moments if m["idea"].startswith("steps:")}
        needs = None
        if not first_steps:
            # Off the beginner path a habit is his only on his own evidence;
            # a habit this game proved he missed is evidence too.
            # `level` too, or the end of a coach game would keep the old rule
            # and promise a 1400 a beginner class that Home will not show him
            # tomorrow (found in review, 20 Dec).
            needs, _ = await dp.habit_needs(db, user_id, standings, (), level)
            needs = needs | cm.proved_in_one_game(habits, ideas, level)
        ready = {i.id for i in cm.ready_ideas(ideas, standings, level, focus=habits, first_steps=first_steps,
                                              needs=needs)}
        choice = choose(session_doc, standings, ready, ideas, level, first_steps, needs)
        next_task = await dp.next_new_task(db, user_id) if choice["case"] == "next" else None
        return ending(choice, standings, next_task)
    except Exception:                                        # noqa: BLE001 - the ending must still show
        logging.getLogger(__name__).exception("coach game idea failed for %s", user_id)
        return None


def game_idea_for_tomorrow(session_doc: Mapping[str, Any], standings: Mapping[str, Any],
                           ready: Iterable[str]) -> Optional[str]:
    """The idea the game's ending taught as new, for the next day's NEW
    (daily_plan.curriculum). Good moves and slips are not carried."""
    choice = choose(session_doc, standings, ready)
    return choice.get("idea") if choice["case"] == "new" else None
