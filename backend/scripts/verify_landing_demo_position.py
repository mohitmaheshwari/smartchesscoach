"""Prove the landing page's demo position with python-chess and Stockfish.

The page asks: White to move. What is Black threatening? The queen and the
bishop both attack one square -- which? Options h2, f2, e5.

Nothing here is taken on trust: every claim the page makes about this board is
checked on the board, and the threat is checked by the engine as well.
"""
import os, sys
import chess, chess.engine

FEN = "r4rk1/pp3ppp/2pb1n2/8/7q/2N5/PPP1BPPP/R2Q1RK1 w - - 0 1"
ANSWER = "h2"
OPTIONS = ["h2", "f2", "e5"]
SF = os.environ.get("ANALYSIS_STOCKFISH_PATH",
                    r"C:/Users/MIISCO/tools/stockfish_dl/stockfish/stockfish-windows-x86-64-avx2.exe")

fails = []
def check(name, got, want):
    ok = got == want
    print(f"{'ok  ' if ok else 'FAIL'}  {name:<52} got {got!r}, want {want!r}")
    if not ok:
        fails.append(name)

board = chess.Board(FEN)
print(board, "\n")
check("the position is legal", board.is_valid(), True)
check("it is White to move", board.turn == chess.WHITE, True)
check("nobody is in check yet", board.is_check(), False)
check("material is even",
      sorted(p.piece_type for p in board.piece_map().values() if p.color == chess.WHITE)
      == sorted(p.piece_type for p in board.piece_map().values() if p.color == chess.BLACK), True)

q = board.king(chess.WHITE)  # placeholder to keep names honest below
queen = [s for s, p in board.piece_map().items()
         if p.color == chess.BLACK and p.piece_type == chess.QUEEN]
bishop = [s for s, p in board.piece_map().items()
          if p.color == chess.BLACK and p.piece_type == chess.BISHOP]
check("Black has exactly one queen", len(queen), 1)
check("Black has exactly one bishop", len(bishop), 1)
qs, bs = queen[0], bishop[0]
print(f"      black queen on {chess.square_name(qs)}, bishop on {chess.square_name(bs)}\n")

# The whole question: which option do BOTH attack?
for sq_name in OPTIONS:
    sq = chess.parse_square(sq_name)
    by_q = board.is_attacked_by(chess.BLACK, sq) and sq in board.attacks(qs)
    by_b = sq in board.attacks(bs)
    both = by_q and by_b
    check(f"{sq_name}: attacked by BOTH queen and bishop", both, sq_name == ANSWER)
    if sq_name != ANSWER:
        check(f"{sq_name}: attacked by exactly one of them", by_q != by_b, True)

# The threat itself, on the board. White passes first: it is White to move in
# the position, so Black's move only exists after White has had a turn.
# (Pushing h4h2 straight on to a White-to-move board makes WHITE the mover and
# tests the wrong king. That slip is why this comment is here.)
threat = board.copy()
threat.push(chess.Move.null())
check("Qxh2 is legal for Black", chess.Move.from_uci("h4h2") in threat.legal_moves, True)
threat.push(chess.Move.from_uci("h4h2"))
check("...and it is mate", threat.is_checkmate(), True)

# And the engine's own word, so the page is not resting on my reading.
with chess.engine.SimpleEngine.popen_uci(SF) as eng:
    info = eng.analyse(board, chess.engine.Limit(depth=20))
    best = board.san(info["pv"][0])
    print(f"\n      engine best for White at depth 20: {best}  score {info['score'].white()}")
    null = board.copy()
    null.push(chess.Move.null())
    after = eng.analyse(null, chess.engine.Limit(depth=20))
    mate_in = after["score"].black().mate()
    check("if White does nothing, Black mates", mate_in is not None and mate_in > 0, True)
    print(f"      (mate in {mate_in} for Black after a null move)")

# The journey card shows a second, decorative board. It is not a question and
# nothing is claimed about it, but a public page must not show an illegal
# position, so it is checked here too.
PANEL_FEN = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 1"
panel = chess.Board(PANEL_FEN)
check("the journey card's board is legal", panel.is_valid(), True)
check("...and nobody is in check on it", panel.is_check(), False)
# Reachable, proved by playing the moves -- not asserted by looking at it.
opening = chess.Board()
for san in ["e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6"]:
    opening.push_san(san)
check("...and it is the Italian Game, replayed from the first move",
      opening.board_fen(), panel.board_fen())

print()
print("FEN:", FEN)
print("ANSWER:", ANSWER)
print(("FAILED: " + ", ".join(fails)) if fails else "ALL CHECKS PASSED")
sys.exit(1 if fails else 0)
