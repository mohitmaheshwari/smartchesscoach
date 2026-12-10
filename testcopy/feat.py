"""Adds the Home, Progress and Play with Coach sections; gives Asha the paid plan. Safe to run twice."""
import os
from pathlib import Path
from pymongo import MongoClient
assert os.environ["MONGO_URL"] == "mongodb://127.0.0.1:27117"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
db.users.update_one({"user_id": "test_asha"}, {"$set": {"plan": "pro"}})   # else: one coach game a day
p = Path(__file__).with_name("start.html"); s = p.read_text(encoding="utf-8")
new = '''<section><h2>The new Home</h2>
<p>The coach greets Asha and picks one thing to do next.</p>
<ol class="m"><li>Press Look at it with me. It opens her last game, at the moment the coach means.</li><li>Below that: what she is working on, and one good move the coach noticed.</li></ol>
<a class="b" href="/test/as/test_asha?to=/home">Open Home</a></section>
<section><h2>The new Progress page</h2>
<p>A letter from the coach, then what it has seen in Asha's games.</p>
<ol class="m"><li>Open a heading or press Show me to see the real positions.</li><li>The letter is in plain standard words here, because the AI writer is switched off on this copy.</li></ol>
<a class="b" href="/test/as/test_asha?to=/progress">Open Progress</a></section>
<section><h2>The new Play with Coach screen</h2>
<p>A first look at the screen during a game. Light mode is the finished one; the dark version, the start screen and the end of the game are still the old design.</p>
<ol class="m"><li>Press Start with Coach and make a move. The coach answers in a few seconds.</li><li>For light mode, press Light at the bottom left. On a phone it is in the menu.</li></ol>
<a class="b" href="/test/as/test_asha?to=/play-with-coach">Open Play with Coach</a></section>
<!--FEATURES-->'''
if "The new Home" not in s:
    s = s.replace("<!--FEATURES-->", new); p.write_text(s, encoding="utf-8", newline="\n")
