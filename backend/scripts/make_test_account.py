"""Make a throwaway test account, marked so its games never reach other students.

    python3 backend/scripts/make_test_account.py speed-test-1216a

Registers through the ordinary API, then sets `analytics_excluded` on the
account. That flag is what keeps the account's analysed games out of
`community_puzzles` and `community_training_positions`
(services/real_student.py). Without it, analysis publishes the positions
automatically: fifteen earlier speed-test accounts put at least 501 positions
into the shared pool that way before anybody noticed.

The password is printed once and written to a file. It is never logged.

Needs MONGO_URL to reach the same database the API wrote to, because there is
no endpoint that sets the flag -- deliberately, since an account must not be
able to exclude itself. When the database is out of reach the account is still
made, and the script prints the one command that finishes the job, so the
account is never left looking real.
"""
from __future__ import annotations

import asyncio
import os
import secrets
import sys

import requests
from motor.motor_asyncio import AsyncIOMotorClient

API = os.environ.get("TEST_ACCOUNT_API", "https://chessguru.ai/api")
DOMAIN = "chessguru.ai"


def _register(tag: str):
    email = f"{tag}@{DOMAIN}"
    password = "Sp" + secrets.token_urlsafe(12)
    r = requests.post(f"{API}/auth/register",
                      json={"email": email, "password": password, "name": "Test Account"},
                      timeout=60)
    if r.status_code != 200:
        sys.exit(f"register failed: HTTP {r.status_code} {r.text[:200]}")
    user_id = ((r.json() or {}).get("user") or {}).get("user_id")
    if not user_id:
        sys.exit(f"register gave no user_id: {r.text[:200]}")
    return email, password, user_id


async def _mark(user_id: str) -> bool:
    mongo_url = os.environ.get("MONGO_URL")
    if not mongo_url:
        return False
    client = AsyncIOMotorClient(mongo_url, serverSelectionTimeoutMS=5000)
    try:
        db = client[os.environ.get("DB_NAME", "chess_coach")]
        res = await db.users.update_one({"user_id": user_id},
                                        {"$set": {"analytics_excluded": True}})
        return res.matched_count == 1
    finally:
        client.close()


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    tag = sys.argv[1].strip().lower()
    if not tag.startswith("speed-test") and not tag.startswith("test-"):
        sys.exit("name a test account 'speed-test-...' or 'test-...', so it is "
                 "obvious in the users collection what it is")

    email, password, user_id = _register(tag)
    print(f"made {email}  {user_id}")

    try:
        marked = asyncio.run(_mark(user_id))
    except Exception as exc:                               # noqa: BLE001
        print(f"could not reach the database: {str(exc)[:160]}")
        marked = False

    path = f"login_{tag}.txt"
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(email + "\n" + password + "\n")
    print(f"password written to {path} (and nowhere else)")

    if marked:
        print("analytics_excluded is set: this account's games stay out of the "
              "shared pools.")
    else:
        print("\n*** NOT MARKED. Until this runs, every game this account has "
              "analysed\n*** will publish positions to real students:\n")
        print(f'    db.users.updateOne({{user_id: "{user_id}"}}, '
              f'{{$set: {{analytics_excluded: true}}}})\n')
        sys.exit(2)


if __name__ == "__main__":
    main()
