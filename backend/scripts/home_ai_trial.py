"""What the AI would really say on Home, for made-up students. Prints every answer,
including the ones the checks throw away.

    python scripts/home_ai_trial.py            needs a working OPENAI_API_KEY

No database, no student, nothing saved. Seven small AI calls. The seven have the
same list to choose from and different histories, so what differs between the
answers is what the coach made of the student.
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
}


async def main():
    for who, (topic, events) in STUDENTS.items():
        for e in events:
            if e["kind"] == "game":
                e["href"] = "/game/" + e["key"]
        options = hop.rank([o for o in (
            position(topic), hop.game_option(events), hop.practice_option(topic, {"href": "/training/pattern/x", "label": "Practise"}),
            dict(hop.COUNT), hop.play_option("ready"), dict(hop.WATCH)) if o], events, now=NOW)
        brief = hc._brief(options, events, {"title": ha.NAMES[topic]}, None, None, NOW)
        try:
            got = await hc._ask(brief, "home_trial")
        except Exception as exc:                               # noqa: BLE001
            got = f"{type(exc).__name__}: {str(exc)[:120]}"
        kept = hc.check(got, options)
        print(f"\n=== {who}")
        print(f"rules : {options[0]['id']} | {options[0]['why']}")
        print(f"AI    : {json.dumps(got, ensure_ascii=False)}")
        print(f"result: {'SHOWN' if kept else 'REJECTED, the rules stand'}"
              + (" (greeting dropped)" if kept and not kept["greeting"] else ""))


if __name__ == "__main__":
    asyncio.run(main())
