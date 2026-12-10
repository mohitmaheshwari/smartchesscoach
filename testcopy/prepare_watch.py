"""The engine half of Watch for some of Asha's games: python prepare_watch.py 5 6 15"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from pymongo import MongoClient
import chess.engine
from services.human_behavior_engine import Maia2Provider
from services.watch_session import prepare_session
from services.watch_session.picker import maia_natural_moves
from services.watch_session.pool import EnginePool
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
natural = maia_natural_moves(Maia2Provider(model_type="rapid", device="cpu", model_path=os.environ["MAIA2_MODEL_PATH"]))
for n in sys.argv[1:]:
    g = db.games.find_one({"url": "made-up-game-asha-%s" % n}, {"_id": 0})
    es = []
    for _ in range(4):
        e = chess.engine.SimpleEngine.popen_uci(os.environ["STOCKFISH_PATH"], timeout=90); e.configure({"Threads": 1, "Hash": 64}); es.append(e)
    pool = EnginePool(es)
    p = prepare_session(g, 1010, natural, None, pool=pool)
    pool.close()
    p["opponent"] = g["opponent_name"]
    (Path(__file__).resolve().parent / "watch" / ("prep_%s.txt" % n)).write_text(json.dumps(p, indent=1, default=str), encoding="utf-8")
    print(n, g["game_id"], g["user_color"], g["result"], p["opening"], [(s["move_number"], s["mover"], s["kinds"], s.get("played")) for s in p["stops"]], p["seconds"], flush=True)
