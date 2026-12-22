"""One reading, for one person, printed and thrown away.

READY TO RUN, NOT RUN. Nothing here has been run against a real account.
It is for Mohit's own account first, and only after Mohit himself says yes.

What it does: builds the pack for one user id, makes the model calls, prints
the letter, anything the fact check rejected, and the REAL token counts from
the API's own usage numbers. It writes nothing anywhere.

How to run it, and not otherwise:

  * In a THROWAWAY container, never the live backend. A reading is a big
    model call and a 60-game scan; the website runs on the same box.

        docker run --rm --cpus=1 --network host \\
          -e MONGO_URL="$MONGO_URL" -e DB_NAME=chess_coach \\
          -e OPENAI_API_KEY="$OPENAI_API_KEY" \\
          -v "$PWD:/app" -w /app python:3.11 \\
          sh -c "pip install -q -r requirements.txt && \\
                 python scripts/try_one_reading.py --user <id>"

  * Read-only. It opens Mongo, reads `games`, `game_analyses`,
    `move_observations` and `player_coach_files`, and never writes: the one
    call that could write is given store=False, and `--i-will-not-save` is
    required to make that explicit at the command line.

What it cannot tell you: whether the letter is any good. 4f reads it.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def rule(title: str) -> None:
    print("\n" + "=" * 72)
    print(title)
    print("=" * 72)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", required=True, help="the user id to read")
    parser.add_argument("--games", type=int, default=10)
    parser.add_argument("--model", default=None,
                        help="defaults to the one the product already uses")
    parser.add_argument("--pack-only", action="store_true",
                        help="build the pack and stop: no model call, no cost")
    parser.add_argument("--i-will-not-save", action="store_true", required=True,
                        help="required, and true: this script never writes")
    args = parser.parse_args()

    from motor.motor_asyncio import AsyncIOMotorClient

    from services import coach_game_pack as pack
    from services import coach_reading as reading

    mongo_url = os.environ.get("MONGO_URL")
    if not mongo_url:
        print("MONGO_URL is not set. Stopping.")
        return 2
    db = AsyncIOMotorClient(mongo_url)[os.environ.get("DB_NAME", "chess_coach")]

    model = args.model or reading.DEFAULT_MODEL
    key = os.environ.get("OPENAI_API_KEY", "")
    if not args.pack_only and (len(key) < 20 or not key.startswith("sk-")):
        print("OPENAI_API_KEY is missing or is a placeholder "
              f"(length {len(key)}). Stopping rather than pretending.")
        return 2

    rule(f"THE PACK for {args.user}")
    bundle = await pack.gather_for_reading(db, args.user, limit=args.games)
    if not bundle.get("text"):
        print("No analysed games for this account, so there is nothing to read.")
        return 1
    print(f"games        : {len(bundle['games'])}")
    for i, game in enumerate(bundle["games"], start=1):
        print(f"  {i:2}. {game['why']}  ({len(game.get('moves') or [])} moves)")
    print(f"characters   : {bundle['chars']:,}")
    told = reading.instructions()
    print(f"instructions : {len(told):,} characters")

    if args.pack_only:
        rule("THE PACK ITSELF")
        print(bundle["text"])
        return 0

    # The model's own usage numbers, which is the only honest token count.
    # llm_service hands back a string and drops them, so this asks the client
    # directly and keeps the counts beside each call.
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=key, timeout=180.0)
    spent = []

    async def ask(system: str, prompt: str, model: str = model,
                  max_tokens: int = reading.MAX_TOKENS) -> str:
        kwargs = {"model": model,
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": prompt}]}
        # gpt-6-luna and the other reasoning models reject `max_tokens` and
        # bill their thinking as output: measured 2026-10-21, 2,262 of 2,413
        # completion tokens went on reasoning for a 151-token answer
        # (llm_service.py:193-199). A budget set for the answer alone comes
        # back EMPTY, so the budget here is for thinking AND answer.
        if any(model.startswith(p) for p in ("gpt-6-", "gpt-5.6-", "o1", "o3", "o4")):
            kwargs["max_completion_tokens"] = max_tokens
        else:
            kwargs["max_tokens"] = max_tokens
        answer = await client.chat.completions.create(**kwargs)
        usage = getattr(answer, "usage", None)
        details = getattr(usage, "completion_tokens_details", None)
        spent.append({
            "prompt": getattr(usage, "prompt_tokens", None),
            "completion": getattr(usage, "completion_tokens", None),
            "reasoning": getattr(details, "reasoning_tokens", None),
            "total": getattr(usage, "total_tokens", None),
            "cached": getattr(getattr(usage, "prompt_tokens_details", None),
                              "cached_tokens", None),
        })
        return answer.choices[0].message.content or ""

    rule("THE READING")
    out = await reading.write_reading(db, args.user, llm=ask, model=model,
                                      limit=args.games, store=False)  # never saves

    if out["ok"]:
        got = out["reading"]
        print(got.get("letter") or "(no letter)")
        rule("WHAT IT SAYS CONNECTS")
        print(got.get("connection") or "(none)")
        rule("WHAT IT WOULD TEACH FIRST")
        print(json.dumps(got.get("moment") or got.get("teach_first"),
                         indent=2, default=str))
        rule("WHAT IT WOULD SAY AT THE BOARD")
        print(json.dumps(got.get("talk"), indent=2, ensure_ascii=False))
        rule("THE CRITIC")
        critic = got.get("critic") or {}
        print(f"asked: {critic.get('asked')}  verdict: {critic.get('verdict')!r}  "
              f"games against: {len(critic.get('against') or [])}")
        for item in (critic.get("against") or []):
            print(f"  game {item.get('game')}: {item.get('what')}")
        print(f"rewritten after the critic: {got.get('rewritten_after_critic')}")
        rule("THE FACTS")
        print(f"checked right: {got.get('facts_right')}   "
              f"unverifiable: {got.get('facts_unverified')}")
        for fact in (got.get("facts") or []):
            if fact.get("verdict") != "right":
                print(f"  [{fact['verdict']}] {fact.get('claim')}"
                      f"  -- {fact.get('why', '')}")
        # Draft 6 says leave ratings out of what the student reads. This did
        # not block the reading and is not meant to: it is here so the run
        # says whether the instruction is obeyed at all.
        shown = got.get("ratings_printed") or []
        if shown:
            print(f"  NOT BLOCKING -- the letter or talk prints a rating "
                  f"({', '.join(str(r) for r in shown)}), which draft 6 says "
                  f"to leave out")
    else:
        print(f"NO READING: {out['reason']}")
        for fact in (out.get("facts") or {}).get("wrong") or []:
            print(f"  [wrong] {fact.get('claim')}  -- {fact.get('why')}")

    rule("WHAT IT COST, from the API's own numbers")
    print(f"attempts: {out['attempts']}   model: {model}")
    for i, one in enumerate(spent, start=1):
        print(f"  call {i}: prompt {one['prompt']}, completion {one['completion']}"
              + (f" (thinking {one['reasoning']})" if one.get("reasoning") else "")
              + (f", cached {one['cached']}" if one.get("cached") else "")
              + f", total {one['total']}")
    totals = {k: sum(o[k] or 0 for o in spent)
              for k in ("prompt", "completion", "total")}
    print(f"  ALL CALLS: prompt {totals['prompt']:,}, "
          f"completion {totals['completion']:,}, total {totals['total']:,}")
    print("\nNothing was saved. No price is printed here on purpose: this "
          "machine has no rate card for the model, and a made-up number is "
          "worse than none. Multiply the totals above by the real rate.")
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
