import os
from pymongo import MongoClient
db=MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
for g in db.games.find({"is_analyzed":True},{"_id":0,"url":1,"game_id":1}):
    a=db.game_analyses.find_one({"game_id":g["game_id"]},{"_id":0,"decryption_v5_version":1}) or {}
    print(g["url"],g["game_id"],a.get("decryption_v5_version"),db.move_observations.count_documents({"game_id":g["game_id"]}))
print(db.games.count_documents({"is_analyzed":True}),"done;",[ (q["status"],q.get("last_error")) for q in db.analysis_queue.find({"status":{"$nin":["pending","completed"]}})])
