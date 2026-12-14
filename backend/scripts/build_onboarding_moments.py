"""Choose the first-lesson positions, and prove the sentence said about each.

docs/meet_your_coach_scope.md, Scene 3. The probe bank (data/probe_items.json)
knows the right answer to each position but not WHY, and a student who answers
needs a reason. This script keeps only the items whose reason can be proved on
the board, and writes that reason down.

Two independent checks stand behind every sentence:
  1. the answer itself is Lichess's verified puzzle move (the bank's truth);
  2. the reason is proved against EVERY legal reply by
     services.position_reasons.

An item that passes neither template is dropped, never served with a vaguer
sentence. Nothing here uses an engine or a language model.

    python scripts/build_onboarding_moments.py
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, Optional

import chess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from services.position_reasons import (  # noqa: E402
    explain_best_move,
    explain_reply,
    fork_sentence,
    fork_targets,
    free_piece_captures,
    free_piece_sentence,
    is_proved_fork,
    mate_sentence,
    mating_moves,
    nothing_to_take,
)

# What each kind of "notice" question is about, said once above the Yes/No.
NOTICE_NOTE = {
    "fork": "A fork is one piece attacking two things at once. You win material when you come out ahead in pieces.",
    "mate": "Checkmate means the king is attacked and has no way out.",
    "free": "Free means they can't win it back. A knight, bishop, rook or queen counts; a pawn doesn't.",
}

BANK = os.path.join(HERE, "data", "probe_items.json")
OUT = os.path.join(HERE, "data", "onboarding_moments.json")


def explain_item(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    board = chess.Board(row["fen"])
    task, control = row["task"], row["control_kind"]
    if task == "concept_discrimination" and "CG-09-01" in row["row_ids"]:
        # Proved again here, from the board alone: the bank's claim is not
        # taken on trust. Any mate answers "yes"; the arrow is Lichess's.
        mates = mating_moves(board)
        if control == "real":
            sol = chess.Move.from_uci(row.get("solution_uci") or "0000")
            if sol not in mates:
                return None
            return {"moment": "notice", "kind": "mate", "note": NOTICE_NOTE["mate"],
                    "why": mate_sentence(board, sol), "move": sol.uci()}
        if mates:
            return None
        return {"moment": "notice", "kind": "mate", "note": NOTICE_NOTE["mate"], "move": "",
                "why": "None of your moves here is checkmate. Every check leaves the king a way out."
                if any(board.gives_check(m) for m in board.legal_moves)
                else "None of your moves here is checkmate."}
    if task == "concept_discrimination" and "CG-08-25" in row["row_ids"]:
        if control == "real":
            sol = chess.Move.from_uci(row.get("solution_uci") or "0000")
            if sol not in free_piece_captures(board):
                return None
            return {"moment": "notice", "kind": "free", "note": NOTICE_NOTE["free"],
                    "why": free_piece_sentence(board, sol), "move": sol.uci()}
        if not nothing_to_take(board):
            return None
        return {"moment": "notice", "kind": "free", "note": NOTICE_NOTE["free"], "move": "",
                "why": "Everything you could take here, they win back."}
    if task == "concept_discrimination":
        knight_moves = [m for m in board.legal_moves
                        if board.piece_type_at(m.from_square) == chess.KNIGHT]
        forks = [m for m in knight_moves if is_proved_fork(board, m)]
        if control == "real":
            if len(forks) != 1:
                return None
            return {"moment": "notice", "kind": "fork", "note": NOTICE_NOTE["fork"],
                    "why": fork_sentence(board, forks[0]), "move": forks[0].uci()}
        loose = [m for m in knight_moves if len(fork_targets(board, m)) >= 2]
        if not knight_moves or loose:
            return None
        return {"moment": "notice", "kind": "fork", "note": NOTICE_NOTE["fork"], "move": "",
                "why": "None of your knight moves here attacks two pieces worth winning at once."}
    if task == "board_move":
        move = chess.Move.from_uci(row["accept"][0])
        why = explain_best_move(board, move)
        return {"moment": "move", "why": why, "move": move.uci()} if why else None
    if task == "opponent_reply" and control == "real":
        reply = chess.Move.from_uci(row["accept"][0])
        why = explain_reply(board, reply, chess.Move.from_uci(row["context_move"]))
        return {"moment": "reply", "why": why, "move": reply.uci()} if why else None
    return None


def build() -> Dict[str, Any]:
    with open(BANK, encoding="utf-8") as fh:
        rows = json.load(fh)["items"]
    items = {}
    for row in rows:
        found = explain_item(row)
        if found:
            items[row["item_id"]] = {**found, "rating": int(row["rating"])}
    return {"generated_by": "backend/scripts/build_onboarding_moments.py",
            "note": "every 'why' is checked against all legal replies; see the script",
            "items": dict(sorted(items.items()))}


if __name__ == "__main__":
    data = build()
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    from collections import defaultdict
    by = defaultdict(list)
    for it in data["items"].values():
        by[it["moment"]].append(it["rating"])
    for k, v in sorted(by.items()):
        print(k, len(v), "ratings", sorted(v))
