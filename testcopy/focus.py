"""Let the app choose each made-up student's focus: python focus.py test_asha"""
import asyncio, json, os, sys
sys.path.insert(0, os.getcwd())
from motor.motor_asyncio import AsyncIOMotorClient
from services.primary_weakness_picker import assign_focus, pick_next_focus
from services import focus_lesson
async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    for uid in sys.argv[1:]:
        await db.user_active_focus.delete_many({"user_id": uid})
        p = await pick_next_focus(db, uid)
        print(uid, json.dumps({k: (p or {}).get(k) for k in ("topic", "evidence_count", "slip_check", "slips", "teaching", "rating_used")}, default=str))
        if p and await assign_focus(db, uid):
            print(await focus_lesson.status(db, uid)); print(json.dumps(await focus_lesson.build(db, uid), default=str, indent=1))
asyncio.run(main())
