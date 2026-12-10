"""The words of the test copy's Watch lessons. Written by hand (no AI is called), then put
through the product's own code checks. python words.py -> watch/<game>.json"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
from services.watch_session.writer import code_checks, packet, _settle
HERE = Path(__file__).resolve().parent / "watch"
B = lambda board, upto, say: {"board": board, "upto": upto, "say": say}
WORDS = json.loads((HERE.parent / "words.json").read_text(encoding="utf-8"))
for n, by_ply in WORDS.items():
    f = HERE / f"prep_{n}.txt"
    if not f.exists():
        print("no engine half yet for", n); continue
    p = json.loads(f.read_text(encoding="utf-8")); p.pop("opponent", None)
    out, ok = [], True
    for s in p["stops"]:
        w = by_ply.get(str(s["ply"]))
        if not w:
            print(n, "no words for ply", s["ply"]); ok = False; continue
        script = _settle({"beats": [B(*b) for b in w["beats"]], "remember": w["remember"]})
        probs = code_checks(script, s, p["user_color"])
        for x in probs: print(n, s["ply"], x); ok = False
        out.append({**s, "script": script, "packet": packet(s), "status": "passed", "cost_usd": 0, "problems": []})
    if ok:
        row = {**{k: v for k, v in p.items() if k != "prepared_at"}, "status": "ready", "stops": out, "cost_usd": 0,
               "counts": {**p["counts"], "stops": len(out), "shown": len(out), "held": 0},
               "seconds": {"engine": 60, "writer": 20}, "created_at": p["prepared_at"]}
        (HERE / f"game_{n}.json").write_text(json.dumps(row, indent=1), encoding="utf-8"); print(n, "ok", len(out), "stops")
