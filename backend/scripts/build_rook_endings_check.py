"""Build data/investigations/rook_endings.json: the two theory positions of the
rook-endings investigation (9D), with every move that keeps the result.

    python scripts/build_rook_endings_check.py --syzygy <dir with KRPvKR.rtbw>

Both positions have five men, so the Syzygy tablebase decides each move
exactly (win / draw / loss): no engine, no threshold. The positions:
  - philidor_defence: data/coaching/endgame_theory_tree.json
    rook_endgames/philidor positions[1], as written there.
  - lucena_moment: the tree's lucena positions[0] after three moves each of
    tablebase best play (the shortest win for White, the longest defence for
    Black). Not itself a written position; every verdict is exact.
The student's own-game position is not stored here: it is found from his
games when he opens the page (services/rook_ending_check.py).
"""
import argparse
import json
from pathlib import Path

import chess
import chess.syzygy

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT / "data" / "coaching" / "endgame_theory_tree.json"
OUT = ROOT / "data" / "investigations" / "rook_endings.json"
WDL_WORD = {2: "win", 1: "win", 0: "draw", -1: "loss", -2: "loss"}


def scored(tb, board):
    out = {}
    for m in board.legal_moves:
        board.push(m)
        out[m] = (-tb.probe_wdl(board), tb.probe_dtz(board))
        board.pop()
    return out


def best_play(tb, board, plies):
    for _ in range(plies):
        s = scored(tb, board)
        best = max(v[0] for v in s.values())
        keep = [m for m, v in s.items() if v[0] == best]
        mv = (min(keep, key=lambda m: abs(s[m][1])) if best > 0 else
              max(keep, key=lambda m: abs(s[m][1])) if best < 0 else sorted(keep, key=lambda m: m.uci())[0])
        board.push(mv)
    return board


def item(tb, key, board, source):
    s = scored(tb, board)
    best = max(v[0] for v in s.values())
    keep = sorted((m for m, v in s.items() if v[0] == best), key=lambda m: m.uci())
    return {"id": key, "fen": board.fen(), "source": source, "result": WDL_WORD[best],
            "keeps_uci": [m.uci() for m in keep], "keeps_san": [board.san(m) for m in keep],
            "legal_moves": len(s), "graded_by": "syzygy_wdl"}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--syzygy", required=True)
    a = p.parse_args()
    tree = json.loads(TREE.read_text(encoding="utf-8"))
    lessons = tree["rook_endgames"]["lessons"]
    with chess.syzygy.open_tablebase(a.syzygy) as tb:
        philidor = chess.Board(lessons["philidor"]["positions"][1]["fen"])
        lucena = best_play(tb, chess.Board(lessons["lucena"]["positions"][0]["fen"]), 6)
        items = [item(tb, "philidor_defence", philidor, "endgame_theory_tree philidor[1]"),
                 item(tb, "lucena_moment", lucena, "endgame_theory_tree lucena[0], 3 moves each of tablebase best play")]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"investigation": "rook_endings", "items": items}, indent=1) + "\n", encoding="utf-8")
    for i in items:
        print(i["id"], i["fen"], i["result"], f'{len(i["keeps_uci"])}/{i["legal_moves"]}', i["keeps_san"])


if __name__ == "__main__":
    main()
