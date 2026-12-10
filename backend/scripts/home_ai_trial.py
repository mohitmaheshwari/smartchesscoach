"""What the AI would really say on Home, for made-up students. Prints every answer,
including the ones the checks throw away, with the reason.

    python scripts/home_ai_trial.py            needs a working OPENAI_API_KEY

No database, no student, nothing saved. Eleven small AI calls (NEW marks the four
students the prompt was not written around). The model is the one Home uses.
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from services import home_activity as ha                        # noqa: E402
from services import home_coach as hc                           # noqa: E402
from services import home_options as hop                        # noqa: E402

NOW = datetime.now(timezone.utc)


def did(kind, minutes, outcome, text, **kw):
    return {"kind": kind, "key": kw.pop("key", kind), "at": NOW - timedelta(minutes=minutes), "outcome": outcome,
            "text": text, "href": None, "topic": kw.pop("topic", None), **kw}


def position(topic="piece_safety"):
    return hop.position_option({"situation": {"topic_key": topic, "position_id": "game_made_up_m4"}})


OWN = "You worked on a position from your own game about keeping your pieces safe."
GAME = did("game", 60 * 24 * 6, ha.DONE, "You lost a game, with White.", key="g1", read=True)
GAME["href"] = "/game/g1"
STUDENTS = {
    "just opened the app": ("piece_safety", [GAME]),
    "didn't see the threat": ("piece_safety", [did("position", 2, ha.TRIED, OWN, topic="piece_safety", cause="not_seen"), GAME]),
    "saw it, counted wrong": ("piece_safety", [did("position", 2, ha.TRIED, OWN, topic="piece_safety", cause="miscounted"), GAME]),
    "saw it, thought it was worth it": ("piece_safety", [did("position", 2, ha.TRIED, OWN, topic="piece_safety", cause="misjudged"), GAME]),
    "found it with a hint": ("piece_safety", [did("position", 2, ha.HELP, "You solved a position from your own game, with my help.", topic="piece_safety"), GAME]),
    "found it alone": ("piece_safety", [did("position", 2, ha.ALONE, "You solved a position from your own game, on your own.", topic="piece_safety"), GAME]),
    "misses chances, just won a game": ("missed_tactic", [did("game", 90, ha.DONE, "You won a game, with Black.", key="g2", read=True)]),
    "NEW lost a game an hour ago": ("missed_tactic", [did("game", 70, ha.DONE, "You lost a game, with White.", key="g3", read=True)]),
    "NEW solved puzzles after seeing the answers": ("piece_safety", [
        did("puzzles", 15, ha.HELP, "You did some puzzles on keeping your pieces safe.", topic="piece_safety"), GAME]),
    "NEW opened practice, left, back two days later": ("king_safety", [
        did("opening", 60 * 47, ha.OPENED, "You looked at an opening."), GAME]),
    "NEW practised an opening alone, then won with it": ("piece_safety", [
        did("game", 20, ha.DONE, "You won a game, with White.", key="g4", read=True),
        did("opening", 200, ha.ALONE, "You practised an opening on your own."), GAME]),
}


async def main():
    tally = {"shown": 0, "same as the rules": 0}
    print(f"model {hc.MODEL}, effort {hc.EFFORT}")
    for who, (topic, events) in STUDENTS.items():
        for e in events:
            if e["kind"] == "game":
                e["href"] = "/game/" + e["key"]
        options = hop.rank([o for o in (
            position(topic), hop.game_option(events), hop.practice_option(topic, {"href": "/training/pattern/x", "label": "Practise"}),
            dict(hop.COUNT), hop.play_option("ready"), dict(hop.WATCH)) if o], events, now=NOW)
        opened = {"id": f"practice:{topic}"} if "left" in who else None
        brief = hc._brief(options, events, {"title": ha.NAMES[topic]}, opened, opened, NOW)
        try:
            got = await hc._ask(brief, "home_trial")
            kept, wrong = hc.check(got, brief)
        except Exception as exc:                               # noqa: BLE001
            got, kept, wrong = f"{type(exc).__name__}: {str(exc)[:120]}", None, "no answer"
        same = bool(kept and kept["id"] == options[0]["id"])
        tally["shown"] += bool(kept)
        tally["same as the rules"] += same
        print(f"\n=== {who}")
        print(f"rules  : {options[0]['id']} | {options[0]['why']}")
        print(f"others : {', '.join(o['id'] for o in brief['other choices']) or 'none'}")
        print(f"AI     : {json.dumps(got, ensure_ascii=False)}")
        print(f"result : {'SHOWN' if kept else 'REJECTED: ' + wrong}"
              + (", same choice" if same else ", its own choice" if kept else "")
              + (", greeting dropped" if kept and not kept["greeting"] else ""))
    print(f"\n{len(STUDENTS)} students: {tally}")


if __name__ == "__main__":
    asyncio.run(main())
