"""Made-up games for the test copy. Maia-2 plays both sides, so no real person's game is used.

Run from backend/ with the test copy's env (scc-test-tools/env.sh). Writes testcopy/games.json.
"""
import json, os, random, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.getcwd())
import chess, chess.engine, chess.pgn
from services.human_behavior_engine import Maia2Provider, MoveContext

HERE = Path(__file__).resolve().parent
rng = random.Random(20261210)
maia = Maia2Provider(model_type="rapid", device="cpu", model_path=os.environ["MAIA2_MODEL_PATH"])
eng = chess.engine.SimpleEngine.popen_uci(os.environ["STOCKFISH_PATH"])

NAMES = ["PaperKnight", "QuietRook7", "slowandsteady_64", "MangoGambit", "TeaAndTactics", "bishop_bob",
         "Castle_Early", "NightPawn", "OpenFileOma", "redsquare12", "LittleFianchetto", "endgame_eddie",
         "KingWalk", "pawnstormer", "SundayBlitzer", "zwischen_zoe"]
STARTS = ["e4 e5 Nf3 Nc6 Bc4", "e4 e5 Nf3 Nc6 Bb5", "e4 c5 Nf3 d6", "d4 d5 c4 e6 Nc3 Nf6", "e4 e6 d4 d5",
          "e4 c6 d4 d5", "d4 Nf6 c4 g6", "e4 e5 Nf3 Nf6", "d4 d5 Bf4 Nf6", "e4 d5 exd5 Qxd5",
          "c4 e5", "e4 e5 Nc3 Nf6", "Nf3 d5 g3", "e4 c5 Nc3"]
PLAYERS = {"asha": ("AshaPlays", 1010), "ravi": ("RaviPlays", 1890)}


def play(start, white_elo, black_elo):
    b = chess.Board()
    for san in start.split():
        b.push_san(san)
    while not b.is_game_over(claim_draw=True) and b.ply() < 130:
        me, other = (white_elo, black_elo) if b.turn else (black_elo, white_elo)
        dist = maia.predict(MoveContext(fen=b.fen(), player_elo=me, opponent_elo=other))
        pairs = sorted(dist.probabilities.items(), key=lambda kv: -kv[1])
        keep, total = [], 0.0
        for uci, p in pairs:                  # what people play, without the one-in-a-hundred oddities
            keep.append((uci, p)); total += p
            if total > 0.93:
                break
        uci = rng.choices([u for u, _ in keep], [p for _, p in keep])[0]
        mv = chess.Move.from_uci(uci)
        if mv not in b.legal_moves:
            mv = next(m for m in b.legal_moves if m.uci()[:4] == uci[:4])
        b.push(mv)
        if b.ply() > 44 and b.ply() % 2 == 0:
            s = eng.analyse(b, chess.engine.Limit(depth=8))["score"].pov(b.turn).score(mate_score=3000)
            if abs(s) > 900 and rng.random() < 0.22:
                loser = b.turn if s < 0 else not b.turn
                return b, ("0-1" if loser else "1-0"), "resignation"
    if b.is_game_over(claim_draw=True):
        o = b.outcome(claim_draw=True)
        return b, o.result(), o.termination.name.lower()
    return b, "1/2-1/2", "agreed"


def make(key, n, days_back0):
    name, elo = PLAYERS[key]
    out = []
    for i in range(n):
        color = "white" if i % 2 == 0 else "black"
        opp, opp_elo = rng.choice(NAMES), elo + rng.randint(-60, 70)
        w, bl = (name, opp) if color == "white" else (opp, name)
        we, be = (elo, opp_elo) if color == "white" else (opp_elo, elo)
        # the rating the model plays at is a little above/below, so games differ
        board, result, how = play(STARTS[(i * 5 + len(key)) % len(STARTS)], we, be)
        when = datetime.now(timezone.utc) - timedelta(days=days_back0 + (n - 1 - i), hours=rng.randint(1, 6),
                                                      minutes=rng.randint(0, 59))
        g = chess.pgn.Game.from_board(board)
        g.headers.clear()
        for k, v in (("Event", "Made-up game"), ("Site", "Test copy"), ("Date", when.strftime("%Y.%m.%d")),
                     ("Round", "-"), ("White", w), ("Black", bl), ("Result", result),
                     ("UTCDate", when.strftime("%Y.%m.%d")), ("UTCTime", when.strftime("%H:%M:%S")),
                     ("WhiteElo", str(we)), ("BlackElo", str(be)), ("TimeControl", "900+10")):
            g.headers[k] = v
        out.append({"student": key, "color": color, "opponent": opp, "opponent_rating": opp_elo, "rating": elo,
                    "white_elo": we, "black_elo": be, "result": result, "how": how, "plies": board.ply(),
                    "played_at": when.isoformat(), "pgn": str(g)})
        print(key, i + 1, color, result, how, board.ply(), flush=True)
    return out


rows = make("asha", 15, 1) + make("ravi", 11, 1)
(HERE / "games.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
eng.quit()
