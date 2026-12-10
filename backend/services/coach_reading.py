"""The coach reads a student's games and writes to them.

The pack (`coach_game_pack.gather_for_reading`) goes in, 93's instructions go
with it, our own model answers, and what comes back is checked against the
pack by code before anyone is allowed to read it.

What is checked, and what is not. Opinions are the coach's and nothing here
grades them. FACTS are not: every entry on the model's own fact list is
matched against the exact move rows the pack was rendered from -- the game
must exist, the move number must exist, any move named in notation must be the
move played there, and whoever the claim says moved must be the side that did.
A fact that fails means one more attempt with the failures named, and if the
second attempt fails too the student keeps the reading they already had. A
wrong letter is worse than a stale one.

WHERE IT IS STORED, and why no new store. `player_coach_files`, the document
the coach pages already read, as a `coach_reading` field on it. That file is
written with `update_one({...}, {"$set": _store_fields(doc)})`
(`player_coach_file.py:1277` and `:1340`) and `_store_fields` returns only the
keys the builder produced (`:1200`), so a field this module adds survives
every rebuild. Checked before writing a line of this: the alternative was a
ninth understanding store, which Mohit has ruled out.

WHEN IT RUNS. Once, and then only when the student has new analysed games:
the reading records the games it was built from, and `needs_reading` compares
that with what is there now. A page opening never pays for a model call.
"""
from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence

from services import coach_game_pack as pack
from services.player_coach_file import COLLECTION as COACH_FILE

logger = logging.getLogger(__name__)

#: The field on the coach file. Not a collection: see the module docstring.
FIELD = "coach_reading"

#: The same model the coaching conversation already uses, named the same way.
DEFAULT_MODEL = os.environ.get("COACHING_CONVERSATION_MODEL", "gpt-6-luna")

#: The letter is 120-180 words and the notes are short. 2,000 is generous.
MAX_TOKENS = 2000

#: One retry after a failed fact check, then the old reading stands.
MAX_ATTEMPTS = 2

READING_VERSION = 1

# 93's instructions, `C:\\Users\\MIISCO\\chessguru_tasks\\COACH_READING_instructions.md`
# draft 3, below-the-line text. Kept in the repo rather than read from a path
# outside it: the prompt is part of the product and has to be reviewable in a
# diff. Update it here when 93 revises the file, and say so in the commit.
SYSTEM = """You are an experienced chess coach. A student has handed you about ten of their games. Read them the way you would before a first lesson: to find out who this player is and what you would teach them first. Then write to them.

HOW TO READ
Play through every game from the first move to the last before you decide anything. For each move you have the clock before it, how long it took, and the score after it from the student's side (plus is good for the student, minus is bad).

As you go, ask what a coach asks:
- What do they look at first? What do they stop looking at once they have found their move?
- When are they at their best: attacking, defending, ahead, behind, quiet, wild?
- What is different between their White and Black games? Between good positions and bad ones?
- What happens right after something goes wrong, in the same game and in the next one? Did one game change how they played another?
- Where does their time go? Fast is not careless and slow is not careful. Look at what the time bought them.
- When a move was bad, what was the piece doing where it stood before? What did the other player get to do?
- Did they not know something, not see it, see it and judge it wrong, or not stop to look?
- Which game goes against what you are starting to think?

Our software's own findings come last. They are one more clue and are sometimes wrong. If the games say something else, believe the games.

WRITE YOUR NOTES FIRST
Do not go straight to the letter. Fill in the notes, in this order:
1. One line per game: how the opening went, what decided the game, and one thing in it you did not expect. Wins get as much attention as losses.
2. White against Black. Were they better or worse off by move ten? Do they play the same sort of chess with both?
3. Good times against bad. How do they play when ahead, when behind, and just after a mistake?
4. Game to game. Read the games in order. Did something in one game change what they did in the next? A lesson learned, a fear picked up, an opening dropped, an odd move that turns up again?
5. Three different opinions of this player. For each, which games fit it and which do not.

Then choose. Take the opinion that explains the most games, the wins as well as the losses, and that would be wrong about most other players.

Be suspicious of one answer above all: "they move fast and miss what the other player can do". It is true of nearly every club player, so it says nothing about this one. If that is all you have, you have not found the player yet. Ask when they DO see it, and what is different then. Do not pick the most dramatic blunder and build the letter around it.

HOW TO FORM AN OPINION
Find what connects. Finish this sentence privately: "They ___, and that is also why they ___." A good one explains both what the student does well and what costs them games. If nothing honestly connects, do not force it: pick the one thing you would teach first and say why.

You do not need many games, statistics or proof. One revealing position is enough to have an opinion. It may turn out wrong, and then you will change it.

It is not always about how they think. If they simply do not know something, teach that. A beginner mostly needs the basics.

Keep what makes them good. Never ask a quick player to become slow, or an attacker to become careful. Ask for one change, in the one place it matters.

HOW TO WRITE IT
A letter of 120 to 180 words, to the student, in plain English a twelve-year-old could follow.
- Say something true and good about how they play that they would recognise. "You play fast" and "you play to win" fit anyone.
- Say what you think holds them back, and how it connects to what they are good at.
- Show it in one moment, described so they remember the game: what they were trying to do, what it let the other player do.
- Say what you will work on first, and start it: name the position you want to look at together.

Give your opinion as an opinion, once: "I think", "you seem to". Do not hedge every sentence. Do not ask the student whether you are right before teaching. Talk about the chess, never about the person's character.

Leave out: engine scores, game and move numbers, percentages, comparison with other players, advice you could give to anyone, and more than one lesson. Never write "I cannot call it yet", "nothing stands out", "I am not sure why", "you played this and then you won".

Last test: put another player's name at the top. If the letter still fits, throw it away and read the games again.

WHAT MUST BE TRUE
Opinions are yours. Facts are not. Before you write any move, clock or score, go back to the line it came from and check whose move it was, whose piece it was, and which side the score favours. Never describe a threat or a line that is not in the game or in the better move you were given. If you cannot check it, leave it out.

Every fact in the letter also goes on the fact list with its game and move number. A program checks the list. The student never sees it.

WHAT TO RETURN
JSON only:
{
  "notes": {"games": ["..."], "white_and_black": "...", "good_and_bad": "...",
            "game_to_game": "...", "opinions": [{"opinion": "...", "fits": "...", "does_not_fit": "..."}]},
  "letter": "...",
  "connection": "They ___, and that is also why they ___.",
  "teach_first": {"idea": "...", "game": 0, "move": 0, "side": "white or black"},
  "would_change_my_mind": "what the student could say or do that would change this",
  "facts": [{"claim": "...", "game": 0, "move": 0}]
}"""

REQUIRED = ("letter", "connection", "teach_first", "facts")


# ------------------------------------------------------------- checking the facts

#: A move in notation: Nf3, exd5, O-O, Qxh7+, e8=Q#, Rad1.
# A `\b` cannot follow a "+", so the tail is a lookahead instead: without it
# "Qxh7+" was recognised as "Qxh7" and a correct fact would have been called
# wrong.
_SAN = re.compile(r"\b(?:O-O(?:-O)?|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|"
                  r"[a-h]x[a-h][1-8](?:=[QRBN])?|[a-h][1-8](?:=[QRBN])?)"
                  r"[+#]?(?![\w=])")

#: Words that say whose move a claim is about.
_THEIRS = ("opponent", "their opponent", "the other player", "white's", "black's")


def san_in(claim: str) -> List[str]:
    """Every move written in notation in this claim.

    Deliberately conservative. A word like "Be" or "e4" is matched, "fast" is
    not, and anything we cannot recognise as a move simply is not checked --
    an over-eager pattern would reject true facts, which is worse than
    letting an unverifiable sentence through to a human reader.
    """
    out: List[str] = []
    for found in _SAN.findall(str(claim or "")):
        if found not in out:
            out.append(found)
    return out


def check_fact(fact: Mapping[str, Any],
               games: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """One fact against the pack. "wrong" is the only verdict that blocks.

    Verdicts:
      wrong      -- the game or move does not exist, or a move named in
                    notation is not the move played there.
      unverified -- nothing in it a program can check (an opinion, or prose
                    with no move in it). Reported, never blocking.
      right      -- every move named in it is a move played at that number.
    """
    claim = str(fact.get("claim") or "")
    try:
        number = int(fact.get("game"))
        move_number = int(fact.get("move"))
    except (TypeError, ValueError):
        return {"claim": claim, "verdict": "wrong",
                "why": "the fact does not say which game and move it came from"}
    if not 1 <= number <= len(games):
        return {"claim": claim, "verdict": "wrong",
                "why": f"there is no game {number} in what you were given"}
    game = games[number - 1]
    rows = [r for r in (game.get("moves") or [])
            if int(r.get("move_number") or 0) == move_number]
    if not rows:
        return {"claim": claim, "verdict": "wrong",
                "why": f"game {number} has no move {move_number}"}

    named = san_in(claim)
    if not named:
        return {"claim": claim, "verdict": "unverified",
                "why": "no move written in notation to check"}
    played = {str(r.get("san")) for r in rows}
    for move in named:
        if move not in played:
            return {"claim": claim, "verdict": "wrong",
                    "why": (f"move {move_number} of game {number} was "
                            f"{' and '.join(sorted(played))}, not {move}")}

    # Whose move it was. The claim says "the opponent" or names a side; when it
    # does, the move it names must belong to that side.
    student_white = game.get("student_is_white")
    if student_white is not None:
        for row in rows:
            if str(row.get("san")) not in named:
                continue
            by_student = bool(row.get("white")) == bool(student_white)
            about_them = any(word in claim.lower() for word in _THEIRS)
            if by_student and about_them:
                return {"claim": claim, "verdict": "wrong",
                        "why": (f"{row.get('san')} was the student's own move, "
                                f"not the opponent's")}
    return {"claim": claim, "verdict": "right"}


def check_facts(facts: Any, games: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Every fact, and whether the reading may be shown at all."""
    checked = [check_fact(f, games) for f in (facts or []) if isinstance(f, Mapping)]
    wrong = [c for c in checked if c["verdict"] == "wrong"]
    return {
        "checked": checked,
        "wrong": wrong,
        "right": sum(1 for c in checked if c["verdict"] == "right"),
        "unverified": sum(1 for c in checked if c["verdict"] == "unverified"),
        "ok": not wrong,
    }


# ------------------------------------------------------------------ the model call

def _parse(answer: Any) -> Optional[Dict[str, Any]]:
    """The model's JSON, or None. A malformed answer is never half-used."""
    text = str(answer or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text)
    try:
        out = json.loads(text)
    except Exception:                                      # noqa: BLE001
        return None
    if not isinstance(out, dict):
        return None
    if any(key not in out for key in REQUIRED):
        return None
    return out


def _again(wrong: Sequence[Mapping[str, Any]]) -> str:
    """What the second attempt is told. The failures, named, and nothing else."""
    lines = ["Your fact list did not check out against the games. These are "
             "wrong -- not matters of opinion, but moves that are not in the "
             "games you were given:"]
    for item in wrong:
        lines.append(f"- \"{item.get('claim')}\": {item.get('why')}")
    lines.append("Read those moves again in the games above. Write the whole "
                 "answer again, in the same JSON. Keep any opinion you still "
                 "hold; drop or correct anything you cannot point to.")
    return "\n".join(lines)


async def write_reading(
    db,
    user_id: str,
    llm: Optional[Callable[..., Awaitable[str]]] = None,
    model: str = DEFAULT_MODEL,
    limit: int = pack.GAMES_FOR_A_READING,
    store: bool = True,
) -> Dict[str, Any]:
    """Read this student's games and write to them. Never raises.

    Returns `{"ok": bool, "reason": str, "reading": dict|None, "attempts": int,
    "facts": dict, "pack_chars": int}`. `ok` false with a reason is a normal
    outcome: no games, a model that would not answer, or a fact list that did
    not check out twice. In every one of those the student keeps whatever
    reading they already had, which `write_reading` never deletes.
    """
    bundle = await pack.gather_for_reading(db, user_id, limit=limit)
    if not bundle.get("text"):
        return {"ok": False, "reason": "no analysed games to read",
                "reading": None, "attempts": 0, "facts": {}, "pack_chars": 0}

    if llm is None:
        from llm_service import call_llm as llm   # late: tests inject a fake

    prompt = bundle["text"]
    facts: Dict[str, Any] = {}
    attempts = 0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        attempts = attempt
        try:
            answer = await llm(SYSTEM, prompt, model=model, max_tokens=MAX_TOKENS)
        except Exception as exc:                           # noqa: BLE001
            logger.warning("coach reading: model call failed: %s", exc)
            return {"ok": False, "reason": "the model did not answer",
                    "reading": None, "attempts": attempt, "facts": {},
                    "pack_chars": bundle["chars"]}
        out = _parse(answer)
        if out is None:
            logger.warning("coach reading: unreadable answer on attempt %s", attempt)
            if attempt >= MAX_ATTEMPTS:
                return {"ok": False, "reason": "the model's answer could not be read",
                        "reading": None, "attempts": attempt, "facts": {},
                        "pack_chars": bundle["chars"]}
            prompt = bundle["text"] + "\n\nYour last answer was not valid JSON. " \
                                      "Answer again with JSON only."
            continue
        facts = check_facts(out.get("facts"), bundle.get("games") or [])
        if facts["ok"]:
            reading = {
                "letter": out.get("letter"),
                "connection": out.get("connection"),
                "teach_first": out.get("teach_first"),
                "would_change_my_mind": out.get("would_change_my_mind"),
                "notes": out.get("notes"),
                "facts": facts["checked"],
                "facts_right": facts["right"],
                "facts_unverified": facts["unverified"],
                "game_ids": bundle.get("game_ids") or [],
                "games_read": len(bundle.get("games") or []),
                "attempts": attempt,
                "model": model,
                "pack_chars": bundle["chars"],
                "version": READING_VERSION,
                "built_at": datetime.now(timezone.utc),
            }
            if store:
                await save_reading(db, user_id, reading)
            return {"ok": True, "reason": "", "reading": reading,
                    "attempts": attempt, "facts": facts,
                    "pack_chars": bundle["chars"]}
        logger.info("coach reading: %s facts wrong on attempt %s",
                    len(facts["wrong"]), attempt)
        prompt = bundle["text"] + "\n\n" + _again(facts["wrong"])

    # Twice wrong. The student keeps the reading they already had.
    return {"ok": False, "reason": "the facts did not check out",
            "reading": None, "attempts": attempts, "facts": facts,
            "pack_chars": bundle["chars"]}


# ----------------------------------------------------------- storing and reusing

async def save_reading(db, user_id: str, reading: Mapping[str, Any]) -> None:
    """On the coach file, as one field. See the module docstring for why."""
    await db[COACH_FILE].update_one(
        {"user_id": user_id},
        {"$set": {FIELD: dict(reading), "user_id": user_id}},
        upsert=True)


async def read_reading(db, user_id: str) -> Optional[Dict[str, Any]]:
    doc = await db[COACH_FILE].find_one({"user_id": user_id},
                                        {"_id": 0, FIELD: 1}) or {}
    got = doc.get(FIELD)
    return dict(got) if isinstance(got, Mapping) else None


async def needs_reading(db, user_id: str) -> bool:
    """True when this student has no reading, or has played since the last one.

    This is what keeps a page from paying for a model call. The comparison is
    on the games themselves, not on a timestamp: a student who has not played
    gets the reading they already have, however old it is.
    """
    existing = await read_reading(db, user_id)
    if not existing or existing.get("version") != READING_VERSION:
        return True
    known = set(existing.get("game_ids") or [])
    if not known:
        return True
    try:
        newest = await db.games.find(
            {"user_id": user_id, "is_analyzed": True},
            {"_id": 0, "game_id": 1},
        ).sort("played_at_utc", -1).limit(1).to_list(length=1)
    except Exception as exc:                               # noqa: BLE001
        logger.debug("newest game unavailable: %s", exc)
        return False      # cannot tell: keep what we have rather than pay again
    if not newest:
        return False
    return str(newest[0].get("game_id")) not in known
