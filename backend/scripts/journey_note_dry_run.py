"""Read one student's evidence and write his Your Chess Journey letter, saving nothing.

    python scripts/journey_note_dry_run.py <user_id>

Prints what the coach is told, the letter (or why each try was sent back) and
what the calls cost. Reads are by user_id or game_id; there are no writes.
Runs where the model's key is, so inside the backend container.
"""
import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main(user_id: str) -> None:
    from motor.motor_asyncio import AsyncIOMotorClient

    import llm_service
    from services import journey, journey_note
    from services.llm_usage import cost_usd
    from services.progress_student import read_base

    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("services.journey_note").setLevel(logging.INFO)
    calls = []
    llm_service._record_usage = lambda model, usage: calls.append((
        model, getattr(usage, "prompt_tokens", 0), getattr(usage, "completion_tokens", 0)))

    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    base = await read_base(db, user_id)
    if not (base.get("games") or {}).get("read"):
        print("No games read for", user_id)
        return
    page = await journey._sections(db, user_id, base, await journey._answers(db, user_id), None)
    print(journey_note.told(page["brief"]), "\n")
    letter = await journey_note.write(page["brief"], user_id=user_id)
    print("LETTER" if letter else "NO LETTER PASSED. The plain one:")
    letter = letter or journey_note.plain(page["brief"])
    print("\n\n".join([str(letter["title"]), *letter["paragraphs"]]), "\n")
    for key, card in letter["cards"].items():
        print(f"card {key}: {card}")
    for d in (page["player"] or {}).get("dimensions") or []:
        for i in d["insights"]:
            print(f"\n{d['title']} / {i['headline']}\n  {i['what_i_see']}\n  {i['what_it_may_mean'] or ''}")
    print("\nCALLS", calls, "USD", round(sum(cost_usd(*c) or 0 for c in calls), 5))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
