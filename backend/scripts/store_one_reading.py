"""Write ONE student's reading to production, and propose its lead.

This WRITES: player_coach_files.coach_reading (coach_reading.save_reading)
and one coaching_topics objective through write_objective (coach_reading.
lead_from_reading). Run it only with Mohit's own yes for that account.
`--write` is required; without it nothing runs.

Run it like try_one_reading.py: a throwaway container, never the live
backend, with the live backend's env passed in (not copied to a file):

    docker run --rm --cpus=1 --network chess-coach-network --entrypoint "" \\
      --env-file <(docker inspect chess-coach-backend --format \\
          '{{range .Config.Env}}{{println .}}{{end}}' | \\
          grep -E '^(MONGO_URL|DB_NAME|OPENAI_API_KEY|COACHING_CONVERSATION_MODEL)=') \\
      -w /app/backend <image with this branch> \\
      nice -n 19 python scripts/store_one_reading.py --user <id> --write

Prints the model's own token counts per call, what was stored and which
objective was proposed. The student keeps any reading they already had when
this one does not check out.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", required=True)
    parser.add_argument("--write", action="store_true", required=True,
                        help="required: this script writes to the database")
    args = parser.parse_args()

    from motor.motor_asyncio import AsyncIOMotorClient
    from openai import AsyncOpenAI

    from services import coach_reading as reading

    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ.get("DB_NAME", "chess_coach")]
    model = reading.DEFAULT_MODEL
    client = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"], timeout=180.0)
    spent = []

    async def ask(system: str, prompt: str, model: str = model,
                  max_tokens: int = reading.MAX_TOKENS) -> str:
        kwargs = {"model": model, "messages": [{"role": "system", "content": system},
                                               {"role": "user", "content": prompt}]}
        # Reasoning models bill thinking as output and take max_completion_tokens.
        if any(model.startswith(p) for p in ("gpt-6-", "gpt-5.6-", "o1", "o3", "o4")):
            kwargs["max_completion_tokens"] = max_tokens
        else:
            kwargs["max_tokens"] = max_tokens
        answer = await client.chat.completions.create(**kwargs)
        usage = getattr(answer, "usage", None)
        spent.append((getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0))
        return answer.choices[0].message.content or ""

    from services.home_dashboard import safe_move_counter

    out = await reading.write_reading(db, args.user, llm=ask, model=model, store=True,
                                      count_safe=safe_move_counter())
    for i, (p, c) in enumerate(spent, start=1):
        print(f"call {i}: prompt {p}, completion {c}")
    print(f"model {model}, calls {len(spent)}, prompt {sum(p for p, _ in spent)}, "
          f"completion {sum(c for _, c in spent)}")
    if not out["ok"]:
        print(f"NOT STORED: {out['reason']}")
        return 1
    print(f"stored: facts right {out['reading'].get('facts_right')}, "
          f"moment resolved {bool(out['reading'].get('moment'))}")
    topic = await reading.lead_from_reading(db, args.user, out["reading"])
    print(f"lead proposed: {topic or 'none (see the log for why)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
