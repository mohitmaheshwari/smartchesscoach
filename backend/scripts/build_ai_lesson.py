"""Build one AI lesson for one student from a Mongo copy (read-only).

  python scripts/build_ai_lesson.py --mongo mongodb://127.0.0.1:27027 --db cohort \
      --user S04 --dump-candidates out.json
  python scripts/build_ai_lesson.py ... --user S04 --draft draft.json --out lesson.json
  python scripts/build_ai_lesson.py ... --user S04 --llm --out lesson.json

--draft uses a writer reply saved as JSON (same shape the LLM returns);
--llm calls the backend's llm_service. Nothing is written to Mongo.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pymongo import MongoClient  # noqa: E402

from services import ai_lesson_builder as alb  # noqa: E402


def load(mongo: str, db: str, user: str):
    d = MongoClient(mongo, serverSelectionTimeoutMS=5000)[db]
    games = list(d.games.find({"user_id": user, "is_analyzed": True}, {"_id": 0}))
    ids = [g["game_id"] for g in games]
    analyses = {
        a["game_id"]: a
        for a in d.game_analyses.find({"game_id": {"$in": ids}},
                                      {"_id": 0, "game_id": 1, "stockfish_analysis.move_evaluations": 1})
    }
    return games, analyses


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mongo", default="mongodb://127.0.0.1:27027")
    ap.add_argument("--db", default="cohort")
    ap.add_argument("--user", required=True)
    ap.add_argument("--profile", help="text file of profile lines for the writer")
    ap.add_argument("--dump-candidates")
    ap.add_argument("--draft")
    ap.add_argument("--needs-draft", help="JSON list of {need_id, evidence:[candidate ids], profile_refs} to check")
    ap.add_argument("--profile-md", help="the student's Step 1 profile (.md), to check profile_refs anchors")
    ap.add_argument("--llm", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--save-db", help="also keep the shown lesson on its coach-memory topic in this db "
                    "(local Mongo only: refuses any host but 127.0.0.1/localhost)")
    a = ap.parse_args()
    if a.save_db:
        host = a.mongo.split("://", 1)[-1].split("/", 1)[0].split("@")[-1].split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            ap.error("--save-db is for a local proof stack only")

    games, analyses = load(a.mongo, a.db, a.user)
    profile = Path(a.profile).read_text(encoding="utf-8").splitlines() if a.profile else []
    if a.dump_candidates:
        cands = alb.candidates_from_games(games, analyses) + alb.endgame_lesson_candidates()
        Path(a.dump_candidates).write_text(json.dumps({
            "summary": alb.evidence_summary(games, cands), "candidates": cands}, indent=1), encoding="utf-8")
        print(json.dumps(alb.evidence_summary(games, cands)["by_tag"]))
        return 0
    if a.needs_draft:
        cands = alb.candidates_from_games(games, analyses)
        out = alb.validate_needs(json.loads(Path(a.needs_draft).read_text(encoding="utf-8")), cands, a.user,
                                 [g["game_id"] for g in games],
                                 Path(a.profile_md).read_text(encoding="utf-8") if a.profile_md else "")
        text = json.dumps(out, indent=1, default=str)
        if a.out:
            Path(a.out).write_text(text, encoding="utf-8")
        print(a.user, [(n["need_id"], n["confidence"], len(n["evidence"])) for n in out["needs"]],
              "dropped", [(d["need_id"], d["reasons"]) for d in out["dropped"]])
        return 0
    if a.draft:
        draft_text = Path(a.draft).read_text(encoding="utf-8")

        async def writer(_s, _u):
            return draft_text
    elif a.llm:
        writer = alb.llm_writer
    else:
        ap.error("give --draft, --llm or --dump-candidates")
    lesson = asyncio.run(alb.build_lesson(a.user, games, analyses, profile, writer=writer))
    lesson["writer"] = "draft file" if a.draft else "llm_service.call_llm"
    if a.save_db:
        from motor.motor_asyncio import AsyncIOMotorClient
        from services import ai_lessons
        sdb = AsyncIOMotorClient(a.mongo)[a.save_db]
        saved = asyncio.run(ai_lessons.save_lesson(sdb, a.user, lesson))
        print("saved:", saved["lesson_id"] if saved else "not saved (lesson not shown)")
    text = json.dumps(lesson, indent=1, default=str)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(f"{a.user}: shown={lesson['shown']} steps={len(lesson['steps'])} dropped={len(lesson['dropped'])} "
          f"reasons={lesson['not_shown_reasons']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
