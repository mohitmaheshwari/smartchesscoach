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
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from services import coach_game_pack as pack
from services.player_coach_file import COLLECTION as COACH_FILE

logger = logging.getLogger(__name__)

#: The field on the coach file. Not a collection: see the module docstring.
FIELD = "coach_reading"

#: The same model the coaching conversation already uses, named the same way.
DEFAULT_MODEL = os.environ.get("COACHING_CONVERSATION_MODEL", "gpt-6-luna")

#: ad, 2026-12-10: 2,000 was too small. The answer carries a line per game,
#: three opinions with what fits and what does not, the letter, the fact list
#: AND whatever thinking the model charges for, and a cut-off answer reads as
#: a failed reading rather than as a budget we set too low. 8,000, and a
#: truncated answer is reported as truncated, never as a refusal.
#: 22 Dec, first real run (Mohit's account, gpt-6-luna): 8,000 was spent
#: entirely on thinking on a retry, and a first answer used 7,776 of it.
#: The second run, at 16,000, used up to 14,011. Hence 16,000.
#: 31 Dec, SCOPE_1_4_2's paid retest: one call in five used all 16,000 and
#: gave no answer. Raised to 32,000 (coordinator; performance is not a
#: constraint).
MAX_TOKENS = 32000

#: The critic's budget. 22 Dec, fourth real run: at 1,500 gpt-6-luna spent
#: all of it thinking and wrote nothing, so the critic never ran. Thinking is
#: billed as output on these models, so the budget is for both.
CRITIC_MAX_TOKENS = 8000

#: One retry after a failed fact check, then the old reading stands.
MAX_ATTEMPTS = 2

READING_VERSION = 1

#: 93's instructions, and the ONE place they live. They are being revised
#: today, so nothing here holds a copy of the words: the file is read, and a
#: commit that changes the prompt is a commit that changes this file.
#: `COACH_READING_INSTRUCTIONS` may point somewhere else for a local run.
INSTRUCTIONS_FILE = Path(
    os.environ.get("COACH_READING_INSTRUCTIONS")
    or Path(__file__).resolve().parents[1] / "data" / "coach_reading_instructions.md")


def instructions() -> str:
    """What the coach is told, read from the file each time it is asked for.

    Not cached: the cost of one small file read is nothing beside a model
    call, and a cached prompt means a revision does not take effect until the
    process restarts -- which is exactly the kind of thing nobody notices.
    Raises if it is missing, because a reading written without the
    instructions would look like a reading and not be one.
    """
    return INSTRUCTIONS_FILE.read_text(encoding="utf-8").strip()


#: Asked of a second model call, with the same games and the letter. It gets
#: one question only, so it cannot be talked into agreeing.
CRITIC = """You are a chess coach reading a colleague's letter about a student, with the student's own games in front of you.

Your only job is to find the games that ARGUE AGAINST what the letter says. Not to improve the letter, not to agree with it, not to praise it. If the letter says the student does something, look for the games where they did the opposite, and for anything the letter's picture cannot explain.

One warning from a real case today: a letter said a student's eyes were fine when that same student had missed a free rook three turns running. A letter can be well written and still be contradicted by the games.

Answer with JSON only:
{
  "against": [{"game": 1, "what": "what happens in this game that the letter cannot explain"}],
  "verdict": "fits" or "contradicted"
}
Games are numbered from 1, as in their GAME headings: the first game is game 1, never game 0.
Put a game on the list only if you can say what in it contradicts the letter. An empty list is a real answer."""

REQUIRED = ("letter", "connection", "teach_first", "facts")

#: Draft 4 added these. Wanted, but a reading is not thrown away for missing
#: one: the letter and its facts are what the student and the checker need.
EXPECTED = ("notes", "argues_against", "would_change_my_mind", "talk")


# ------------------------------------------------------------- checking the facts

#: A move in notation: Nf3, exd5, O-O, Qxh7+, e8=Q#, Rad1.
# A `\b` cannot follow a "+", so the tail is a lookahead instead: without it
# "Qxh7+" was recognised as "Qxh7" and a correct fact would have been called
# wrong.
_SAN = re.compile(r"\b(?:O-O(?:-O)?|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|"
                  r"[a-h]x[a-h][1-8](?:=[QRBN])?|[a-h][1-8](?:=[QRBN])?)"
                  r"[+#]?(?![\w=])")

#: Words that say whose move a claim is about.
#: "white's" and "black's" were here and are not any more (SCOPE_1_4_2, 30 Dec):
#: they name a COLOUR, not the opponent, so "Black's knight on d5 was still
#: loose after 10...Rxe4" -- a true fact about a Black student's own move, in
#: the very words the pack now prints -- was refused. A colour is checked
#: against the mover instead, in `_colour_says_wrong`.
_THEIRS = ("opponent", "their opponent", "the other player")

#: Words that make a number in a claim a rating rather than anything else.
_RATING_WORDS = ("rated", "rating", "elo")

#: The range a number has to be in before we will treat it as a rating at all.
#: "200 points higher" and "move 12" fall outside it and are left alone.
_RATING_RANGE = (400, 3500)

#: How far a named rating may be from the one we hold. 93's call, 2026-12-10:
#: "about 1700" is how a coach talks, so a rounded number must not bin a
#: reading. Be clear about the price, because it is the case that prompted
#: this check: their Sonnet run said "1693 or lower" in a 1704 game, 11 out,
#: and at 25 that now PASSES. What survives is the rating that is wrong by
#: more than rounding -- the opponent's quoted as the student's, or a band
#: invented whole. 93's reason for accepting that: the letter should not be
#: printing ratings at all.
_RATING_SLACK = 25


def ratings_in(claim: str) -> List[int]:
    """Every number in this claim that is being used as a rating.

    Only when the claim says so in words. A bare number is left alone --
    there are game numbers, move numbers and piece counts in this prose, and
    treating one of those as a rating would reject a true fact.
    """
    text = str(claim or "")
    if not any(word in text.lower() for word in _RATING_WORDS):
        return []
    low, high = _RATING_RANGE
    out: List[int] = []
    for found in re.findall(r"\b(\d{3,4})\b", text):
        value = int(found)
        if low <= value <= high and value not in out:
            out.append(value)
    return out


def ratings_printed(letter: Any, talk: Any,
                    games: Sequence[Mapping[str, Any]] = ()) -> List[int]:
    """Ratings printed in what the student actually reads. REPORTED, NEVER BLOCKING.

    Draft 6 now says to leave ratings out of the letter (93, 2026-12-10). This
    is mine, and deliberately toothless: a rating the student does not need is
    a number too many, not a false claim, and binning a whole reading over it
    would show them nothing at all instead. It exists so the trial run can say
    whether the instruction is obeyed -- an instruction nobody can see the
    effect of is a line in a file, not a rule.

    Matched against the ratings we HOLD, not against the word "rated". A
    letter prints "at 1704", not "rated 1704", so the word gate that
    `ratings_in` needs for a fact list would have missed the ordinary case and
    left this reporting nothing. Holding the numbers down to the ones in these
    games keeps it quiet: a year or a move count has to coincide with the
    student's own rating to be named, and this blocks nothing when it does.
    """
    said = [str(letter or "")]
    if isinstance(talk, Mapping):
        for value in talk.values():
            if isinstance(value, str):
                said.append(value)
            elif isinstance(value, (list, tuple)):
                said.extend(str(v) for v in value if isinstance(v, str))
    held = [r for game in (games or [])
            for r in (game.get("student_rating"), game.get("opponent_rating"))
            if isinstance(r, int)]
    low, high = _RATING_RANGE
    out: List[int] = []
    for text in said:
        says_so = any(word in text.lower() for word in _RATING_WORDS)
        for found in re.findall(r"\b(\d{3,4})\b", text):
            value = int(found)
            if not low <= value <= high or value in out:
                continue
            near = any(abs(value - r) <= _RATING_SLACK for r in held)
            if near or says_so:
                out.append(value)
    return out


#: A bare square after one of these words names where a piece STANDS, not a
#: pawn move: "the knight on f3", "the queen went to h4". 22 Dec, first real
#: run: "Bxf3+ captured White's knight on f3" and "Black's queen was on h4"
#: were refused as the pawn moves f3 and h4, so true facts sank the reading.
#: Trial 5 (22 Dec): "Black's queen took h3 with check" was refused as the pawn
#: move h3, so a capture verb names a square too. A pawn capture is written
#: with an x (gxh3), which is still checked.
#: 31 Dec (paid call 2 of SCOPE_1_4_2): "White's king reaching d4 and d5" read
#: d4 as a pawn move, so a false claim was refused for the wrong reason; a
#: verb of arriving names a square too.
_SQUARE_WORDS = frozenset(("on", "to", "from", "at", "onto", "toward", "towards",
                           "square", "squares", "via", "into", "through",
                           "reach", "reaches", "reached", "reaching",
                           "took", "takes", "take", "taking",
                           "captured", "captures", "capture", "capturing"))
_BARE_SQUARE = re.compile(r"^[a-h][1-8][+#]?$")


def bare(move: Any) -> str:
    """A move without its check or mate mark: "Qg4#" and "Qg4" are one move.
    22 Dec, first real run: "White mated with Qg4" was refused because the
    row says Qg4#, while the row itself proved the claim."""
    return str(move or "").rstrip("+#")


def san_in(claim: str) -> List[str]:
    """Every move written in notation in this claim, without + or #.

    Deliberately conservative. A word like "Be" or "e4" is matched, "fast" is
    not, and anything we cannot recognise as a move simply is not checked --
    an over-eager pattern would reject true facts, which is worse than
    letting an unverifiable sentence through to a human reader. So a bare
    square after "on", "to", "from", "at" (_SQUARE_WORDS) is a square, not a
    pawn move, and is not checked.
    """
    text = str(claim or "")
    out: List[str] = []
    for found in _SAN.finditer(text):
        token = found.group(0)
        if _BARE_SQUARE.match(token):
            # A list of squares after a square word stays squares: "pawns on
            # c4, a2 and h4" (the first paid run of SCOPE_1_4_2, 30 Dec, had a
            # true fact refused because "a2" was read as a pawn move). Step
            # back over squares, commas and "and"/"or" to the word before.
            before = re.findall(r"[A-Za-z]+[1-8]?", text[:found.start()])
            while before and (re.fullmatch(r"[a-h][1-8]", before[-1])
                              or before[-1].lower() in ("and", "or")):
                before.pop()
            if before and before[-1].lower() in _SQUARE_WORDS:
                continue
        move = bare(token)
        if move not in out:
            out.append(move)
    return out


def check_fact(fact: Mapping[str, Any],
               games: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """One fact against the pack: the move check below, then -- when the pack
    printed evidence ids -- the evidence check (SCOPE_1_4_2 change 4)."""
    verdict = _check_fact_moves(fact, games)
    if verdict["verdict"] == "wrong":
        return verdict
    try:
        game = games[int(fact.get("game")) - 1]
    except (TypeError, ValueError, IndexError):
        return verdict
    if not game.get("evidence"):
        return verdict                       # a pack from before the ids
    return check_evidence(fact, game, int(fact.get("game")), verdict)


def _check_fact_moves(fact: Mapping[str, Any],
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

    # A rating, when the claim names one. 93's second Sonnet run called the
    # student "1693 or lower" in a game whose header says 1704. A rating is
    # the one number in this prose a program can settle outright, and it has
    # to be settled: a student who is told their own rating wrongly stops
    # believing the rest of the letter.
    held = [r for r in (game.get("student_rating"), game.get("opponent_rating"))
            if isinstance(r, int)]
    checked_a_rating = False
    for value in ratings_in(claim):
        if not held:
            continue                     # We hold no rating for this game.
        if any(abs(value - r) <= _RATING_SLACK for r in held):
            checked_a_rating = True
            continue
        return {"claim": claim, "verdict": "wrong",
                "why": (f"game {number} was played at "
                        f"{' and '.join(str(r) for r in held)}, not {value}")}

    named = san_in(claim)
    if not named:
        if checked_a_rating:
            return {"claim": claim, "verdict": "right"}
        return {"claim": claim, "verdict": "unverified",
                "why": "no move written in notation to check"}
    played = {bare(r.get("san")) for r in rows}
    # A fact that cites ids may name any move at a cited ply, and the better
    # move and engine line the text printed there. 31 Dec retest: "13.Bxf6
    # Bxf6 14.Qxd5 Qxd5" cited plies 25-29 under move 14, and "the engine
    # preferred c6" cited the move it was printed on; both true, both were
    # refused because only the one cited move number was read.
    played |= _cited_moves(fact, game)
    # "After ...Bxf3+, Black had almost no clock left" is about the move AFTER
    # Bxf3+, and trial 5 cited it there (move 30), so a true fact was refused.
    # A move written straight after "after" may be one move earlier than the
    # cited one -- one move, and only that move, still checked against the row.
    before = {bare(r.get("san")) for r in (game.get("moves") or [])
              if int(r.get("move_number") or 0) == move_number - 1}
    # ...or the move just before the first ply the fact cites (31 Dec retest:
    # "After h6, White exchanged bishops..." cited the plies after 12...h6).
    before |= _move_before_cited(fact, game)
    for move in named:
        if move not in played and move in before and re.search(
                r"\bafter\s+(?:\d+\.+\s*|\.\.\.\s*)?" + re.escape(move),
                claim, re.I):
            continue
        if move not in played:
            return {"claim": claim, "verdict": "wrong",
                    "why": (f"move {move_number} of game {number} was "
                            f"{' and '.join(sorted(played))}, not {move}")}

    # Whose move it was, and so whose piece it was. 93 made this slip by hand
    # today, which is the best evidence there is that a model will. The claim
    # says "the opponent" or "their"; when it does, the move it names must
    # belong to that side, and the piece that moved is that side's piece.
    student_white = game.get("student_is_white")
    if student_white is not None:
        for row in rows:
            if bare(row.get("san")) not in named:
                continue
            by_student = bool(row.get("white")) == bool(student_white)
            about_them = any(word in claim.lower() for word in _THEIRS)
            if by_student and about_them:
                return {"claim": claim, "verdict": "wrong",
                        "why": (f"{row.get('san')} was the student's own move, "
                                f"not the opponent's")}
    wrong_colour = _colour_says_wrong(claim, rows, named)
    if wrong_colour:
        return {"claim": claim, "verdict": "wrong", "why": wrong_colour}
    return {"claim": claim, "verdict": "right"}


def _cited_moves(fact: Mapping[str, Any], game: Mapping[str, Any]) -> set:
    """Moves played at the plies this fact cites, and the better move and
    engine line printed at them. Empty when the pack has no ids."""
    evidence = game.get("evidence") or {}
    by_ply = {int(r["ply"]): r for r in (game.get("moves") or []) if r.get("ply")}
    out: set = set()
    for x in (fact.get("evidence") or []):
        item = evidence.get(str(x).strip())
        if not item:
            continue
        row = by_ply.get(int(item["ply"])) or {}
        out.add(bare(row.get("san")))
        if row.get("better"):
            out.add(bare(row["better"]))
        out.update(bare(m) for m in (row.get("line") or []))
    out.discard("")
    return out


def _move_before_cited(fact: Mapping[str, Any], game: Mapping[str, Any]) -> set:
    """The move played just before the first ply this fact cites, or empty."""
    evidence = game.get("evidence") or {}
    plies = [int(evidence[str(x).strip()]["ply"]) for x in (fact.get("evidence") or [])
             if str(x).strip() in evidence]
    if not plies:
        return set()
    row = next((r for r in (game.get("moves") or [])
                if r.get("ply") and int(r["ply"]) == min(plies) - 1), None)
    return {bare(row.get("san"))} if row else set()


def _colour_says_wrong(claim: str, rows: Sequence[Mapping[str, Any]],
                       named: Sequence[str]) -> Optional[str]:
    """"White played Rxe4" when Rxe4 was Black's move. Only a colour that is
    the SUBJECT of a playing verb right before the move is read; "Black's
    knight" is a piece, not a mover, and says nothing about who moved."""
    for row in rows:
        san = bare(row.get("san"))
        if san not in named:
            continue
        for found in re.finditer(
                r"\b(white|black)\s+(?:then\s+|also\s+|later\s+)?"
                r"(?:played|plays|moved|took|takes|captured|captures|answered|"
                r"replied|responded)\s+(?:with\s+)?(?:\d+\.+\s*)?"
                + re.escape(san) + r"(?![\w=])", claim, re.I):
            said_white = found.group(1).lower() == "white"
            if said_white != bool(row.get("white")):
                mover = "White" if row.get("white") else "Black"
                if not any(bare(r.get("san")) == san and bool(r.get("white")) == said_white
                           for r in rows):
                    return f"{row.get('san')} was played by {mover}, not {found.group(1)}"
    return None


# ---------------------------------------------------- the evidence check (change 4)
#
# SCOPE_1_4_2 (HUMAN_COACHING_INTELLIGENCE, signed 30 Dec). The pack prints an
# id on every move and every board fact (coach_game_pack.board_facts), and each
# fact the AI states must cite the ids it rests on. Then, by code:
#   1. every cited id exists in this game;
#   2. every square the claim names is in the cited facts or in a cited move;
#   3. "the knight on d5 attacks the pawn on e4" holds on a board of a cited
#      move (before it or after it);
#   4. a line of two or more moves written in a row can be played from a
#      cited position;
#   5. a claim about what the student thought is never "right";
#   6. NET MATERIAL: a claim that something was lost, dropped or won is read
#      over the whole exchange, not one capture. The 30 Dec test let "11...Re6
#      let White take the rook" through on true tokens; 12.Rxe6 Bxe6 was a
#      trade and the material came back level. That claim is now wrong.
# These were built and measured as a local checker first
# (chessguru_tasks/HUMAN_COACHING_INTELLIGENCE/tools/hci_check_answer.py).

_ID = re.compile(r"^G(\d+):P(\d+)(?:\.(?:\d+|opp))?$")
_SQUARE = re.compile(r"\b([a-h][1-8])\b")
_MIND = re.compile(
    r"\b(thought|thinks|think|believed|believes|wanted|wants|intended|intends|"
    r"felt|feels|forgot|forgets|realis\w*|realiz\w*|noticed|didn't see|did not see|"
    r"overlooked|panick\w*|careless|greedy|lazy|impatient|nervous|afraid|"
    r"confident|overconfident|hoped|expected)\b", re.I)
_RELATION = re.compile(
    r"(?:knight|bishop|rook|queen|pawn|king) on ([a-h][1-8])\s+"
    r"(?:now\s+|still\s+|also\s+)?"
    r"(attacks|attacking|attacked|defends|defending|defended|protects|protecting|"
    r"guards|guarding|hits|is attacked by|was attacked by)\b[^.;]*?\bon ([a-h][1-8])",
    re.I)
_PIECE_VALUES = {chess_piece: v for chess_piece, v in
                 (("p", 1), ("n", 3), ("b", 3), ("r", 5), ("q", 9))}
_LOSS = re.compile(
    r"\b(lost|loses|lose|losing|dropped|drops|drop|hung|hangs|gave up|gives up|"
    r"gave away|gives away|for free|was taken|got taken|"
    r"let (?:white|black|them|the opponent|him|her|(?:the|their|white's|black's|"
    r"his|her) \w+) (?:take|win|capture|grab)|"
    r"allowed (?:white|black|them|the opponent|(?:the|their|white's|black's) \w+) "
    r"to (?:take|win|capture|grab))\b", re.I)
_WIN = re.compile(
    r"\b(won|wins|win|winning|picked up|picks up|grabbed|grabs)\s+"
    r"(?:a|an|the|back|some|his|her|their|white's|black's|your|its)?\s*"
    r"(pawn|knight|bishop|rook|queen|piece|material|exchange)", re.I)
_MATERIAL_WORD = re.compile(r"\b(pawn|knight|bishop|rook|queen|piece|material|exchange)s?\b", re.I)
_HYPOTHETICAL = re.compile(r"\b(could|would|might|can|may|should|threat\w*|if)\b", re.I)
#: "The game went on without White winning the knight" says NO material
#: changed hands; read as a win claim it was refused (31 Dec retest).
_NEGATED = re.compile(r"\b(without|not|never|no|didn't|did not|failed to|"
                      r"couldn't|could not|wasn't|was not)\b", re.I)


def _material(fen: str) -> Dict[bool, int]:
    """{True: White's material, False: Black's}, pawns 1, minors 3, rook 5, queen 9."""
    out = {True: 0, False: 0}
    for ch in str(fen).split()[0]:
        value = _PIECE_VALUES.get(ch.lower())
        if value:
            out[ch.isupper()] += value
    return out


def _by_ply(game: Mapping[str, Any]) -> Dict[int, Mapping[str, Any]]:
    return {int(r["ply"]): r for r in (game.get("moves") or []) if r.get("ply")}


def exchange_net(game: Mapping[str, Any], ply: int, white: bool,
                 longest: int = 8) -> Optional[Tuple[int, int]]:
    """(net material change for one side, last ply of the exchange).

    The exchange starts with the move at `ply` and runs while the NEXT move
    is a capture, at most `longest` moves. Net = that side's material lead
    after it, minus the lead before `ply`."""
    import chess
    rows = _by_ply(game)
    start = rows.get(ply)
    if not start or not start.get("fen_before"):
        return None
    end = ply
    while end - ply < longest:
        nxt = rows.get(end + 1)
        if not nxt or not nxt.get("fen_before") or not nxt.get("uci"):
            break
        try:
            board = chess.Board(nxt["fen_before"])
            if not board.is_capture(chess.Move.from_uci(nxt["uci"])):
                break
        except Exception:                                      # noqa: BLE001
            break
        end += 1
    last = rows.get(end) or {}
    after_fen = last.get("fen_after")
    if not after_fen:
        return None
    before, after = _material(start["fen_before"]), _material(after_fen)
    lead_before = before[white] - before[not white]
    lead_after = after[white] - after[not white]
    return lead_after - lead_before, end


def _side_named(text: str, upto: int, mover_white: bool,
                student_white: Optional[bool]) -> bool:
    """Which side a loss or win in `text` is about: the side word nearest
    before position `upto`, else the side that played the cited move."""
    words = re.findall(r"\b(white|black|you|your|student|opponent|their|them)\b",
                       text[:upto], re.I)
    if words:
        last = words[-1].lower()
        if last == "white":
            return True
        if last == "black":
            return False
        if student_white is not None:
            if last in ("you", "your", "student"):
                return bool(student_white)
            return not student_white
    return mover_white


def material_claim_wrong(text: str, game: Mapping[str, Any], ply: int) -> Optional[str]:
    """Why a loss or win claim about the move at `ply` is false over the
    whole exchange, or None when it holds or is not such a claim."""
    if _HYPOTHETICAL.search(text):
        return None                          # "could lose", "threatened": not an event
    rows = _by_ply(game)
    row = rows.get(ply)
    if row is None:
        return None
    mover_white = bool(row.get("white"))
    student_white = game.get("student_is_white")
    loss = _LOSS.search(text)
    win = _WIN.search(text)
    for found in (loss, win):
        if found and _NEGATED.search(text[max(0, text.rfind(",", 0, found.start()) + 1):found.start()]):
            return None                      # "without winning", "did not lose"
    if loss and _MATERIAL_WORD.search(text):
        verb = loss.group(1).lower()
        if verb.startswith("let ") or verb.startswith("allowed "):
            taker = re.search(r"\b(white|black|them|opponent|their)\b", verb, re.I)
            taker = taker.group(1).lower() if taker else ""
            if taker == "white":
                loser = False
            elif taker == "black":
                loser = True
            elif taker and student_white is not None:
                loser = bool(student_white)      # "let them / the opponent take"
            else:
                loser = mover_white              # "let the knight take": the mover lost
        else:
            loser = _side_named(text, loss.start(), mover_white, student_white)
        got = exchange_net(game, ply, loser)
        if got and got[0] >= 0:
            side = "White" if loser else "Black"
            return (f"over the whole exchange (to move {ply}..{got[1]}) {side} did "
                    f"not lose material: it came out {got[0]:+d}")
    elif win:
        winner = _side_named(text, win.start(), mover_white, student_white)
        got = exchange_net(game, ply, winner)
        if got and got[0] <= 0:
            side = "White" if winner else "Black"
            return (f"over the whole exchange (to move {ply}..{got[1]}) {side} did "
                    f"not win material: it came out {got[0]:+d}")
    return None


# --------------------------------------------- who takes what, and real threats
#
# Two more rules from the review of SCOPE_1_4_2's paid run (31 Dec).
#   7. WHO TAKES WHAT. "White's king ... takes the f-pawn" must be a capture by
#      that side's piece of that target, in the cited moves or the engine line
#      printed with them. Paid call 2 said White's king took the f-pawn; in
#      the line it was Black's king (Kxf4).
#   8. A THREAT IS REAL. "safe from the mate threat", "threatens the rook":
#      with the threatened side passing, the other side really can mate (in
#      one or two) or win that piece. Paid call 4 praised a move for meeting a
#      mate threat after 25...Nb4; there was none -- the mate came from 26.Rd2.

_PIECE_NAMES = {"king": 6, "queen": 5, "rook": 4, "bishop": 3, "knight": 2, "pawn": 1}
_SUBJECT = re.compile(
    r"\b(white|black|your|their|you|they|he|she|the opponent|the student)"
    r"(?:['’]s)?(?:\s+(king|queen|rook|bishop|knight|pawn)\b)?", re.I)
_CAPTURE_VERB = re.compile(
    r"\b(takes?|taking|took|captures?|capturing|captured|grabs?|grabbing|grabbed|"
    r"wins?|winning|won|picks? up|picking up|picked up)\b", re.I)
_CAPTURE_TARGET = re.compile(
    r"\s+(?:the|a|an|your|their|white['’]s|black['’]s|its|his|her)?\s*"
    r"(?:([a-h])-pawn\b|(?:pawns?|knight|bishop|rook|queen)\s+on\s+([a-h][1-8])\b|"
    r"(?:on\s+)?([a-h][1-8])\b)", re.I)
_MAYBE = re.compile(r"\b(could|would|might|can|may|should|if|try|tries|tried|"
                    r"wants?|wanted|threat\w*|not|never|no longer)\b", re.I)


def _colour_of(word: str, student_white: Optional[bool]) -> Optional[bool]:
    word = word.lower()
    if word == "white":
        return True
    if word == "black":
        return False
    if student_white is None:
        return None
    if word in ("you", "your", "the student"):
        return bool(student_white)
    if word in ("their", "they", "he", "she", "the opponent"):
        return not student_white
    return None


def _captures(game: Mapping[str, Any], plies: Optional[Sequence[int]],
              reach: int = 12) -> List[Tuple[bool, int, int, Optional[int]]]:
    """(colour, piece type, to-square, captured piece type) for every capture
    in the window: the played moves from each ply `reach` on, and the engine
    line printed after it. `plies` None means the whole game, lines included."""
    import chess
    rows = _by_ply(game)
    starts = sorted(rows) if plies is None else sorted(set(plies))
    seen: set = set()
    out: List[Tuple[bool, int, int, Optional[int]]] = []

    def add(board, move):
        if not board.is_capture(move):
            return
        piece = board.piece_at(move.from_square)
        victim = board.piece_at(move.to_square)
        victim_type = victim.piece_type if victim else chess.PAWN   # en passant
        if piece:
            out.append((piece.color, piece.piece_type, move.to_square, victim_type))

    for start in starts:
        span = [start] if plies is None else range(start, start + reach + 1)
        for ply in span:
            row = rows.get(ply)
            if not row or ply in seen or not row.get("fen_before") or not row.get("uci"):
                continue
            seen.add(ply)
            try:
                add(chess.Board(row["fen_before"]), chess.Move.from_uci(row["uci"]))
            except Exception:                                  # noqa: BLE001
                continue
        row = rows.get(start) or {}
        if row.get("line") and row.get("fen_after"):
            board = chess.Board(row["fen_after"])
            for san in row["line"]:
                try:
                    move = board.parse_san(san)
                except Exception:                              # noqa: BLE001
                    break
                add(board, move)
                board.push(move)
    return out


def capture_claim_wrong(text: str, game: Mapping[str, Any],
                        plies: Optional[Sequence[int]]) -> Optional[str]:
    """Rule 7. Why "<side>'s <piece> takes <target>" is false, or None.

    Read only when the clause names the side AND the piece right before the
    verb, and the target is a square or a file's pawn; anything looser is
    left alone. `plies` None checks the whole game (the letter and the talk,
    which cite nothing)."""
    import chess
    student_white = game.get("student_is_white")
    text = str(text or "")
    found_any = None
    for verb in _CAPTURE_VERB.finditer(text):
        target = _CAPTURE_TARGET.match(text, verb.end())
        if not target:
            continue
        clause_start = max(text.rfind(c, 0, verb.start()) for c in ".;:!?") + 1
        clause = text[clause_start:verb.start()]
        subjects = list(_SUBJECT.finditer(clause))
        if not subjects or not subjects[-1].group(2):
            continue
        if _MAYBE.search(clause[subjects[-1].end():]):
            continue
        colour = _colour_of(subjects[-1].group(1), student_white)
        if colour is None:
            continue
        piece = _PIECE_NAMES[subjects[-1].group(2).lower()]
        file_letter, on_square, bare_square = target.groups()
        if found_any is None:
            found_any = _captures(game, plies)
        if file_letter:
            hits = [c for c in found_any if c[3] == chess.PAWN
                    and chess.square_file(c[2]) == "abcdefgh".index(file_letter.lower())]
            what = f"the {file_letter.lower()}-pawn"
        else:
            sq = chess.parse_square((on_square or bare_square).lower())
            hits = [c for c in found_any if c[2] == sq]
            what = f"on {(on_square or bare_square).lower()}"
        if any(c[0] == colour and c[1] == piece for c in hits):
            continue
        side = "White" if colour else "Black"
        where = "in the cited moves or the engine line printed with them" \
            if plies is not None else "anywhere in this game"
        other = next((c for c in hits), None)
        tail = ""
        if other:
            tail = (f"; it was {'White' if other[0] else 'Black'}'s "
                    f"{chess.piece_name(other[1])} that took {what}")
        return (f"{side}'s {subjects[-1].group(2).lower()} never takes {what} "
                f"{where}{tail}")
    return None


_THREAT = re.compile(r"\bthreat\w*", re.I)
_NO_THREAT = re.compile(r"\b(no|not a|not any|without|never a)\s+(?:\w+\s+){0,2}threat",
                        re.I)
_THREATENER = re.compile(
    r"\b(white|black|you|they)(?:['’]s\s+(?:king|queen|rook|bishop|knight|pawn))?"
    r"\s+(?:now\s+|also\s+|then\s+|still\s+)?(?:threaten\w*|(?:is|was|are|were)\s+threatening)",
    re.I)
#: A MATE threat names mate as the threat itself: "mate threat", "threat of
#: mate", "threatens checkmate", "mating threat". "you answered the pawn
#: threat ... their queen delivered checkmate" is a threat to a pawn and a
#: mate that happened; read as a mate threat it was refused (31 Dec retest).
_MATE_WORD = re.compile(
    r"\b(?:mat(?:e|ing)|checkmate)\s+threat|\bthreat\w*\s+(?:of\s+|to\s+)?(?:a\s+)?"
    r"(?:mate|checkmate|mating)\b|\bthreaten\w*\s+(?:to\s+)?(?:check)?mate", re.I)


_PIECES_GROUP = (r"((?:[a-h]-)?(?:queen|rook|bishop|knight|pawn)s?"
                 r"(?:\s*(?:,|and)\s*(?:the\s+|your\s+|their\s+)?(?:[a-h]-)?"
                 r"(?:queen|rook|bishop|knight|pawn)s?)*)")
_OWNER = r"(your|their|white['’]s|black['’]s)"
#: The pieces a threat is ABOUT, said only these ways: "threatens your rook",
#: "a threat to their queen", "your rook and knight are under threat",
#: "putting your rook and knight under threat". 31 Dec retest: "you answered
#: the pawn threat with your rook" names a rook that is not threatened.
_THREAT_TARGETS = (
    re.compile(r"\bthreaten\w*\s+(?:both\s+)?" + _OWNER + r"\s+" + _PIECES_GROUP, re.I),
    re.compile(r"\bthreat\w*\s+(?:to|against|on)\s+" + _OWNER + r"\s+" + _PIECES_GROUP, re.I),
    re.compile(r"\b" + _OWNER + r"\s+" + _PIECES_GROUP
               + r"\s+(?:(?:is|are|was|were|now|still|both)\s+){0,2}"
               r"(?:under\s+(?:a\s+)?threat|threatened)\b", re.I),
)


def _mates_within(board: Any, moves: int) -> bool:
    """The side to move can force mate in at most `moves` (1 or 2)."""
    for move in list(board.legal_moves):
        if moves < 2 and not board.gives_check(move):
            continue
        board.push(move)
        try:
            if board.is_checkmate():
                return True
            if moves >= 2 and not board.is_game_over():
                if all(_after_reply_mates(board, reply)
                       for reply in list(board.legal_moves)):
                    return True
        finally:
            board.pop()
    return False


def _after_reply_mates(board: Any, reply: Any) -> bool:
    board.push(reply)
    try:
        return _mates_within(board, 1)
    finally:
        board.pop()


def threat_claim_wrong(text: str, board: Any, default_threatener: bool,
                       student_white: Optional[bool]) -> Optional[str]:
    """Rule 8. Why a threat claim about `board` is false, or None.

    The threatener is the side named as threatening ("White threatens"),
    else `default_threatener`. If it is not to move, the other side passes
    (a null move) first. A mate threat holds when it then mates in one or
    two; a threat to a piece holds when that piece can then be won (the same
    legal-capture count as the board facts). Questions, "if" lines and "no
    threat" are left alone; so is a board in check, where passing is illegal."""
    import chess
    from services.position_change import winnable
    text = str(text or "")
    if not _THREAT.search(text) or text.rstrip().endswith("?"):
        return None
    if re.search(r"\bif\b", text, re.I) or _NO_THREAT.search(text):
        return None
    named = _THREATENER.search(text)
    threatener = default_threatener
    if named:
        got = _colour_of(named.group(1), student_white)
        if got is not None:
            threatener = got
    if board.is_check():
        return None
    b = board.copy(stack=False)
    if b.turn != threatener:
        b.push(chess.Move.null())
    side = "White" if threatener else "Black"
    if _MATE_WORD.search(text):
        if not _mates_within(b, 2):
            return (f"there is no mate threat: even if the other side passed, "
                    f"{side} could not mate")
        return None
    loose = winnable(b, not threatener) or {}
    squares = [chess.parse_square(s) for s in _SQUARE.findall(text)]
    victims = [sq for sq in squares
               if b.piece_at(sq) is not None and b.piece_at(sq).color != threatener
               and b.piece_at(sq).piece_type != chess.KING]
    if victims:
        for sq in victims:
            if sq not in loose:
                return (f"{side} does not threaten the {chess.piece_name(b.piece_at(sq).piece_type)} "
                        f"on {chess.square_name(sq)}: it could not be won even if the "
                        f"other side passed")
        return None
    # No square: the pieces a threat phrase names as threatened ("threatens
    # your rook", "your rook and knight under threat"). Others are left alone.
    kinds = set()
    for pattern in _THREAT_TARGETS:
        for group in pattern.finditer(text):
            if _colour_of(group.group(1).replace("’", "'").split("'")[0],
                          student_white) == (not threatener):
                kinds.update(_PIECE_NAMES[w.lower()] for w in
                             re.findall(r"(queen|rook|bishop|knight|pawn)", group.group(2), re.I))
    for kind in kinds:
        if not any(b.piece_at(sq).piece_type == kind for sq in loose):
            return (f"{side} does not threaten any {chess.piece_name(kind)}: none "
                    f"could be won even if the other side passed")
    return None


_MISTAKE = re.compile(r"\b(mistakes?|blunders?|errors?|inaccurac(?:y|ies)|bad moves?)\b", re.I)
_NOT_A_MISTAKE = re.compile(r"\b(?:not|no|never)\s+(?:a\s+|an\s+)?(?:real\s+|big\s+)?"
                            r"(?:mistake|blunder|error|inaccuracy|bad move)", re.I)
_BAD_VERDICTS = ("inaccuracy", "mistake", "blunder", "miss", "missed win")


def verdict_claim_wrong(claim: str, game: Mapping[str, Any],
                        plies: Sequence[int]) -> Optional[str]:
    """Rule 9. A move this claim calls a mistake must be one the engine
    marked as an inaccuracy, mistake or blunder where the text printed it.

    31 Dec retest: "long thinks did not prevent mistakes, including the
    think before Qxf8" -- the text called 22.Qxf8 good. Only moves at cited
    plies that carry an engine note are read; the opponent's moves carry no
    verdict and are left alone."""
    if not _MISTAKE.search(claim) or _NOT_A_MISTAKE.search(claim):
        return None
    named = set(san_in(claim))
    rows = _by_ply(game)
    for ply in plies:
        row = rows.get(ply) or {}
        san = bare(row.get("san"))
        if san not in named or not row.get("noted"):
            continue
        verdict = str(row.get("verdict") or "").lower()
        if row["noted"] == "no":
            return (f"{row.get('san')} was not a mistake: it was within a fifth of "
                    f"a pawn of the engine's own choice")
        if verdict and verdict not in _BAD_VERDICTS:
            return f"{row.get('san')} was not a mistake: the engine called it {verdict}"
    return None


# --------------------------------------------- a defence, and a cost (rules 10, 11)
#
# Coordinator, 31 Dec, from the paid retest:
#  10. A move said to cover, guard, defend or protect a piece, or to answer or
#      meet a threat, must do it on the board after that move, with the line
#      open. The retest said "you covered the pawn" of 26.Rd2; White's own pawn
#      on c2 stood between the rook and a2.
#  11. A "cost you a pawn" claim, hedged or not, is read over the whole exchange
#      (the same window as rule 6). If material comes back level it is wrong,
#      unless the same sentence says it comes back. The retest said chasing the
#      bishop "can cost you the pawn"; 15...Bxb2 took one straight back.

_DEFEND_VERB = re.compile(
    r"\b(cover(?:s|ed|ing)?|defend(?:s|ed|ing)?|guard(?:s|ed|ing)?|protect(?:s|ed|ing)?)\b"
    r"|\b(answer(?:s|ed|ing)?|met|meets?|meeting|dealt\s+with|deals?\s+with|"
    r"stopped|stops?|parried|parr(?:y|ies))\s+(?:the|that|this|their|his|her|a)\s+"
    r"(?:(pawn|knight|bishop|rook|queen)\s+|\w+\s+)?threat", re.I)
_DEFEND_PAST = re.compile(r"\b(covered|defended|guarded|protected|answered|met|dealt|"
                          r"stopped|parried)\b", re.I)
_DEFEND_SKIP = re.compile(r"\b(if|could|would|should|can|might|may|will|try|tries|"
                          r"find|instead|without|not|never|didn't|failed|need|needs|"
                          r"must|want|wants)\b|\?\s*$", re.I)
_DEFEND_TARGET = re.compile(
    r"\s+(?:the|your|their|that|this|a|its|his|her|white['’]s|black['’]s)?\s*"
    r"(?:([a-h])-pawn\b|(pawn|knight|bishop|rook|queen)\s+on\s+([a-h][1-8])\b|"
    r"(pawn|knight|bishop|rook|queen)s?\b|([a-h][1-8])\b)", re.I)
_WITH_PIECE = re.compile(r"\bwith\s+(?:your|their|the|his|her|its|white['’]s|black['’]s)\s+"
                         r"(king|queen|rook|bishop|knight|pawn)\b", re.I)


def defence_claim_wrong(text: str, game: Mapping[str, Any], plies: Sequence[int],
                        past_only: bool = False) -> Optional[str]:
    """Rule 10. Why "<move> covered / answered the threat" is false, or None.

    Judged on the moves at `plies` (a fact's cited plies, or the one move a
    sentence is anchored to). When the sentence names the piece that moved
    ("with your rook"), only moves of that piece count. True when, after one
    of those moves, the moved piece guards the named piece with the line open
    (python-chess attackers: a blocked line is no guard); a threat is also
    answered when the threatened piece moved away or can no longer be won,
    or a mate threat is gone. Questions, "if" and "instead of" lines, and
    (past_only) present-tense lines about a move not yet played, are left
    alone. A position in check is left alone."""
    import chess
    from services.position_change import winnable
    text = str(text or "")
    verb = _DEFEND_VERB.search(text)
    if not verb or _DEFEND_SKIP.search(text):
        return None
    if past_only and not _DEFEND_PAST.search(text):
        return None
    covering = verb.group(1) is not None
    kind = file_letter = None
    square = None
    if covering:
        target = _DEFEND_TARGET.match(text, verb.end())
        if target:
            file_letter = target.group(1)
            kind = target.group(2) or target.group(4)
            square = target.group(3) or target.group(5)
    else:
        kind = verb.group(3)
    named_piece = _WITH_PIECE.search(text)
    rows = _by_ply(game)
    judged = False
    for ply in plies:
        row = rows.get(ply) or {}
        if not row.get("fen_before") or not row.get("uci"):
            continue
        before = chess.Board(row["fen_before"])
        move = chess.Move.from_uci(row["uci"])
        moved = before.piece_at(move.from_square)
        if moved is None or before.is_check():
            continue
        if named_piece and moved.piece_type != _PIECE_NAMES[named_piece.group(1).lower()]:
            continue
        mover = before.turn
        after = before.copy(stack=False)
        after.push(move)
        threatened = winnable(before, mover) or {}
        if square:
            targets = [chess.parse_square(square.lower())]
        else:
            pool = [sq for sq, pc in before.piece_map().items()
                    if pc.color == mover and pc.piece_type != chess.KING
                    and (kind is None or pc.piece_type == _PIECE_NAMES[kind.lower()])
                    and (file_letter is None or chess.square_file(sq) == "abcdefgh".index(file_letter.lower()))]
            targets = [sq for sq in pool if sq in threatened] or (pool if (kind or file_letter) else [])
        judged = True
        if covering:
            if any(sq != move.from_square and move.to_square in after.attackers(mover, sq)
                   for sq in targets):
                return None
            continue
        # Answering a threat.
        if not targets and not threatened:
            b = before.copy(stack=False)
            b.push(chess.Move.null())
            if _mates_within(b, 2):
                a = after.copy(stack=False)
                if a.is_check() or not _mates_within(a, 2):
                    return None
            continue
        still = winnable(after, mover) or {}
        for sq in (targets or list(threatened)):
            if move.from_square == sq and move.to_square not in still:
                return None                      # the piece itself stepped away
            if sq not in still or move.to_square in after.attackers(mover, sq):
                return None
    if not judged:
        return None
    what = (f"the {kind.lower()}" if kind else f"the {file_letter}-pawn" if file_letter
            else square or "what was under threat")
    side_move = ", ".join(f"{rows[p]['move_number']}{'.' if rows[p]['white'] else '...'}"
                          f"{rows[p]['san']}" for p in plies if p in rows)
    if covering:
        return (f"after {side_move} nothing guards {what}: the moved piece does not "
                f"reach it (a blocked line is no guard)")
    return f"{side_move} did not answer the threat: {what} could still be won"


_COST = re.compile(
    r"\bcost(?:s|ing)?\s+(?:you|him|her|them|white|black|the\s+student|the\s+opponent)?\s*"
    r"(?:the|a|an|your|their|his|her|its|one|some)?\s*(?:\w+\s+)?"
    r"(pawn|knight|bishop|rook|queen|piece|material|exchange)s?\b", re.I)
_COMES_BACK = re.compile(r"\b(back|regain\w*|recaptur\w*|level|even|equal|evened)\b", re.I)


def cost_claim_wrong(text: str, game: Mapping[str, Any], ply: int) -> Optional[str]:
    """Rule 11. Why "<it> cost you the pawn" is false over the whole exchange
    that starts at `ply`, or None. Hedges ("can cost") are read too; a
    sentence that says the material comes back is left alone."""
    text = str(text or "")
    found = _COST.search(text)
    if not found or _COMES_BACK.search(text):
        return None
    row = _by_ply(game).get(ply)
    if row is None:
        return None
    student_white = game.get("student_is_white")
    who = re.match(r"\bcost(?:s|ing)?\s+(you|him|her|them|white|black|the student|the opponent)?",
                   text[found.start():], re.I)
    word = (who.group(1) or "").lower() if who else ""
    payer = _colour_of(word, student_white) if word else None
    if payer is None:
        payer = bool(row.get("white"))
    got = exchange_net(game, ply, payer)
    if got and got[0] >= 0:
        rows = _by_ply(game)
        first, last = rows[ply], rows.get(got[1]) or rows[ply]
        return (f"over the whole exchange ({first['move_number']}"
                f"{'.' if first['white'] else '...'}{first['san']} to {last['move_number']}"
                f"{'.' if last['white'] else '...'}{last['san']}) "
                f"{'White' if payer else 'Black'} lost no material: it came out {got[0]:+d}")
    return None


def check_evidence(fact: Mapping[str, Any], game: Mapping[str, Any], number: int,
                   verdict: Dict[str, Any]) -> Dict[str, Any]:
    """Rules 1-6 above, for one fact whose move check already passed."""
    import chess
    claim = str(fact.get("claim") or "")
    cited = [str(x).strip() for x in (fact.get("evidence") or []) if str(x).strip()]
    evidence = game.get("evidence") or {}
    if not cited:
        return {"claim": claim, "verdict": "wrong",
                "why": "the fact cites no evidence id; cite the ids of the moves "
                       "and board facts it rests on, such as G1:P19 or G1:P19.2"}
    unknown = [x for x in cited if x not in evidence]
    if unknown:
        return {"claim": claim, "verdict": "wrong",
                "why": f"no such id in game {number}: {', '.join(unknown[:4])}"}
    for x in cited:
        found = _ID.match(x)
        if not found or int(found.group(1)) != number:
            return {"claim": claim, "verdict": "wrong",
                    "why": f"{x} belongs to another game, not game {number}"}
    rows = _by_ply(game)
    plies = sorted({int(evidence[x]["ply"]) for x in cited})
    said = " ".join(str(evidence[x].get("text") or "") for x in cited)
    allowed = set(_SQUARE.findall(said))
    for ply in plies:
        uci = str((rows.get(ply) or {}).get("uci") or "")
        allowed.update({uci[0:2], uci[2:4]})
    for move in san_in(claim):
        # Inside a move there is no word edge before the square ("Bxc4").
        allowed.update(re.findall(r"[a-h][1-8]", move))
    for ply in plies:
        # The engine line printed after a cited move was shown with its id,
        # so its squares may be named ("the line has White's king reach d4").
        for san in (rows.get(ply) or {}).get("line") or []:
            allowed.update(re.findall(r"[a-h][1-8]", san))
    missing = sorted(set(_SQUARE.findall(claim)) - allowed)
    if missing:
        return {"claim": claim, "verdict": "wrong",
                "why": (f"{', '.join(missing)} is in none of the cited facts or "
                        f"moves ({', '.join(cited[:4])})")}
    boards = []
    for ply in plies:
        row = rows.get(ply) or {}
        for fen in (row.get("fen_before"), row.get("fen_after")):
            if fen:
                boards.append(chess.Board(fen))
    for found in _RELATION.finditer(claim):
        a, verb, t = (chess.parse_square(found.group(1)), found.group(2).lower(),
                      chess.parse_square(found.group(3)))
        if verb in ("is attacked by", "was attacked by"):
            a, t = t, a
        if not any(b.piece_at(a) is not None
                   and a in b.attackers(b.piece_at(a).color, t) for b in boards):
            return {"claim": claim, "verdict": "wrong",
                    "why": (f"\"{found.group(0)[:70]}\" is true on no board of the "
                            f"cited moves")}
    bad_line = _unplayable_line(claim, boards)
    if bad_line:
        return {"claim": claim, "verdict": "wrong",
                "why": f"the line {bad_line} cannot be played from a cited position"}
    for ply in plies[:1]:
        why = material_claim_wrong(claim, game, ply)
        if why:
            return {"claim": claim, "verdict": "wrong", "why": why}
    why = (capture_claim_wrong(claim, game, plies) or verdict_claim_wrong(claim, game, plies)
           or defence_claim_wrong(claim, game, plies)
           or cost_claim_wrong(claim, game, plies[0]))
    if why:
        return {"claim": claim, "verdict": "wrong", "why": why}
    first = rows.get(plies[0]) or {}
    if first.get("fen_after"):
        why = threat_claim_wrong(claim, chess.Board(first["fen_after"]),
                                 bool(first.get("white")), game.get("student_is_white"))
        if why:
            return {"claim": claim, "verdict": "wrong", "why": why}
    if _MIND.search(claim):
        return {"claim": claim, "verdict": "unverified",
                "why": "it says what the student thought, which no board can show"}
    return verdict


def _unplayable_line(claim: str, boards: Sequence[Any]) -> Optional[str]:
    """Two or more moves written in a row ("Qxd5 Re8 Qd1") must be playable,
    in order, from at least one cited position. Returns the first that is not."""
    tokens = list(_SAN.finditer(str(claim or "")))
    runs: List[List[str]] = []
    run: List[str] = []
    last_end = None
    for tok in tokens:
        gap = claim[last_end:tok.start()] if last_end is not None else None
        if gap is not None and re.fullmatch(r"\s*(?:\d+\.+\s*)?", gap):
            run.append(tok.group(0))
        else:
            if len(run) >= 2:
                runs.append(run)
            run = [tok.group(0)]
        last_end = tok.end()
    if len(run) >= 2:
        runs.append(run)
    for moves in runs:
        playable = False
        for board in boards:
            b = board.copy(stack=False)
            try:
                for m in moves:
                    b.push_san(m)
                playable = True
                break
            except ValueError:
                continue
        if boards and not playable:
            return " ".join(moves)
    return None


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


def the_moment(teach_first: Any,
               games: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The position `teach_first` points at, resolved to something a board can show.

    Resolved at SAVE time and stored, never left as "game 3, move 14": those
    numbers index the pack that was read, and the next reading is built from a
    different ten games. A page holding the numbers would quietly start
    pointing at the wrong game the first time the student plays.
    """
    if not isinstance(teach_first, Mapping):
        return None
    try:
        number = int(teach_first.get("game"))
        move_number = int(teach_first.get("move"))
    except (TypeError, ValueError):
        return None
    if not 1 <= number <= len(games):
        return None
    game = games[number - 1]
    side = str(teach_first.get("side") or "").strip().lower()
    want_white = game.get("student_is_white")
    if side in ("white", "black"):
        want_white = side == "white"
    for row in (game.get("moves") or []):
        if int(row.get("move_number") or 0) != move_number:
            continue
        if want_white is not None and bool(row.get("white")) != bool(want_white):
            continue
        return {
            "game_id": game.get("game_id"),
            "fen_before": row.get("fen_before"),
            "side": "white" if row.get("white") else "black",
            "played_san": row.get("san"),
            "played_uci": row.get("uci"),
            "move_number": move_number,
            "idea": teach_first.get("idea"),
            # "move" or "habit" (instructions, 22 Dec); anything else is read
            # as a habit by the page, which then claims only what it checked.
            "lesson": str(teach_first.get("lesson") or "").strip().lower() or None,
        }
    return None


#: The two lines the student hears AFTER they have moved, so written before
#: we know what they played.
_AFTER_THEY_MOVE = ("if_good", "if_not")


def check_the_answer_lines(talk: Any,
                           games: Sequence[Mapping[str, Any]],
                           teach_first: Any) -> List[Dict[str, Any]]:
    """`if_good` and `if_not` may name only the move the student really played.

    These two are written before the student moves. 93's two Sonnet runs on
    draft 6 both praised one particular move in `if_good`, and the student may
    well find a different good one -- then the coach is congratulating them on
    a move they did not make. Their correction, after the first note: do not
    refuse every move here, because `if_good` is meant to say what they played
    in the game. So the move played at the teaching position is allowed, and
    the moves that followed it in that same game, which is what "what it led
    to" means.

    What this proves, exactly: these two lines name no move from outside this
    game's own continuation. It does NOT prove they name no good move -- a
    good move that happens to be played later in the same game passes, and
    only a reader or an engine would catch that. Named for what it checks.
    """
    if not isinstance(talk, Mapping):
        return []
    moment = the_moment(teach_first, games)
    if moment is None:
        return []                 # Nothing resolved; the reader bins it anyway.
    game = next((g for g in games
                 if str(g.get("game_id")) == str(moment.get("game_id"))), None)
    if game is None:
        return []
    allowed = {bare(moment.get("played_san"))}
    after = False
    for row in (game.get("moves") or []):
        if after:
            allowed.add(bare(row.get("san")))
        if (int(row.get("move_number") or 0) == moment["move_number"]
                and str(row.get("san")) == moment.get("played_san")):
            after = True
    wrong: List[Dict[str, Any]] = []
    for key in _AFTER_THEY_MOVE:
        for move in san_in(talk.get(key)):
            if move in allowed:
                continue
            wrong.append({
                "claim": f"{key} says {move}",
                "verdict": "wrong",
                "why": (f"{key} is written before the student moves, so it "
                        f"may name only {moment.get('played_san')}, the move "
                        f"they played, or what followed it -- not {move}"),
            })
    return wrong


def check_talk(talk: Any, games: Sequence[Mapping[str, Any]],
               facts: Any = (), teach_first: Any = None) -> List[Dict[str, Any]]:
    """The same check over everything in `talk` the student will hear.

    93 asked for this, and it is the right ask: `talk` is spoken to the
    student move by move, so an invented move there is worse than one in the
    letter, not better. Every string in it is checked, lists included, and
    `if_good`/`if_not` get the tighter rule on top.
    """
    if not isinstance(talk, Mapping):
        return []
    said: List[str] = []
    for value in talk.values():
        if isinstance(value, str):
            said.append(value)
        elif isinstance(value, (list, tuple)):
            said.extend(str(v) for v in value if isinstance(v, str))
    wrong: List[Dict[str, Any]] = []
    for text in said:
        for item in check_letter(text, games, facts, teach_first):
            item["claim"] = item["claim"].replace("the letter says",
                                                  "the talk says")
            wrong.append(item)
    wrong.extend(check_the_answer_lines(talk, games, teach_first))
    wrong.extend(talk_threats_wrong(said, games, teach_first))
    return wrong


def moment_wrong(teach_first: Any, games: Sequence[Mapping[str, Any]]
                 ) -> List[Dict[str, Any]]:
    """teach_first must point at a real move, or the card has no position.

    31 Dec, paid call 4 of SCOPE_1_4_2: teach_first said move 51 in a game of
    26 moves -- the P number of the id [G1:P51], not the move number. The
    reading passed every check and would have been stored with no teaching
    position. Blocking, so the model is told and writes it again."""
    if the_moment(teach_first, games) is not None:
        return []
    tf = teach_first if isinstance(teach_first, Mapping) else {}
    return [{"claim": (f"teach_first says game {tf.get('game')}, move {tf.get('move')}, "
                       f"{tf.get('side')}"),
             "verdict": "wrong",
             "why": ("there is no such move. \"move\" is the move number printed "
                     "before the dot, such as 26 in \"26. Rd2\", not the P number "
                     "of an id")}]


def talk_threats_wrong(said: Sequence[str], games: Sequence[Mapping[str, Any]],
                       teach_first: Any) -> List[Dict[str, Any]]:
    """Rule 8 on the talk. The talk is spoken at the teaching position, with
    the student to move, so a threat is the opponent's unless a side is named."""
    import chess
    moment = the_moment(teach_first, games)
    if not moment or not moment.get("fen_before"):
        return []
    try:
        board = chess.Board(moment["fen_before"])
    except Exception:                                      # noqa: BLE001
        return []
    game = next((g for g in games
                 if str(g.get("game_id")) == str(moment.get("game_id"))), {})
    out: List[Dict[str, Any]] = []
    for text in said:
        for sentence in sentences(text):
            why = threat_claim_wrong(sentence, board, not board.turn,
                                     game.get("student_is_white"))
            if why:
                out.append({"claim": f"the talk says \"{sentence.strip()[:120]}\"",
                            "verdict": "wrong", "why": why})
    return out


def sentences(text: Any) -> List[str]:
    """The sentences of a piece of student text, as written."""
    return [x for x in re.split(r"(?<=[.!?])\s+", str(text or "").strip()) if x.strip()]


# ------------------------------------------------------------------ the model call

def looks_cut_off(answer: Any) -> bool:
    """True when the answer stops mid-JSON, so it was the budget, not a refusal.

    Worth telling apart: a cut-off answer and a refusal both fail to parse,
    but one means "ask again with more room" and the other means the model
    would not do it. Reporting the first as the second hid a budget we set too
    low (ad, 2026-12-10).
    """
    text = str(answer or "").strip()
    if not text.startswith(("{", "```")):
        return False
    body = re.sub(r"^```[a-z]*\s*|\s*```$", "", text).strip()
    if not body.startswith("{"):
        return False
    try:
        json.loads(body)
    except Exception:                                      # noqa: BLE001
        # Unbalanced braces, or a string left open: the shape of a cut-off.
        return body.count("{") > body.count("}") or body.count('"') % 2 == 1
    return False


def check_letter(letter: Any, games: Sequence[Mapping[str, Any]],
                 facts: Any = (), teach_first: Any = None) -> List[Dict[str, Any]]:
    """Moves and squares named in the LETTER but not on the fact list.

    ad, 2026-12-10: the fact list is the model's own homework, so checking
    only that leaves the one thing the student actually reads unchecked. A
    move named in the letter must be a move played somewhere in the games the
    coach was given; if it appears in none of them, we invented it.

    Weaker than the fact-list check on purpose -- the letter does not say
    which game it means, so this can only ask "was this ever played at all".
    It still catches the move that exists in no game, which is the invention
    that would embarrass us.
    """
    on_the_list = set()
    for fact in (facts or []):
        if isinstance(fact, Mapping):
            on_the_list.update(san_in(fact.get("claim")))
    played = set()
    for game in games or []:
        for row in (game.get("moves") or []):
            played.add(bare(row.get("san")))
        # The engine's own suggestions count as real moves to mention: a
        # letter saying "Nxe5 would have won it back" is quoting the better
        # move we gave the coach, not inventing one (ad, 2026-12-10).
        played.update(bare(m) for m in (game.get("engine_moves") or []))
    out: List[Dict[str, Any]] = []
    for move in san_in(letter):
        if move in on_the_list or move in played:
            continue
        out.append({"claim": f"the letter says {move}", "verdict": "wrong",
                    "why": f"{move} is not a move played in any of these games"})
    out.extend(letter_material_wrong(letter, games))
    out.extend(letter_board_claims_wrong(letter, games, teach_first))
    return out


def _numbered_move(sentence: str, games: Sequence[Mapping[str, Any]]
                   ) -> Optional[Tuple[Mapping[str, Any], int]]:
    """(game, ply) of the one numbered move ("26.Rd2") this sentence names,
    when it is found exactly once in the games; else None."""
    for found in _NUMBERED_MOVE.finditer(sentence):
        if not _SAN.fullmatch(found.group(3)):
            continue
        number, white, san = int(found.group(1)), found.group(2) == ".", bare(found.group(3))
        hits = [(g, int(r["ply"])) for g in games or []
                for r in (g.get("moves") or [])
                if r.get("ply") and int(r.get("move_number") or 0) == number
                and bool(r.get("white")) == white and bare(r.get("san")) == san]
        return hits[0] if len(hits) == 1 else None
    return None


def _anchor(sentence: str, games: Sequence[Mapping[str, Any]],
            teach_first: Any) -> Optional[Tuple[Mapping[str, Any], int]]:
    """(game, ply) a sentence with no ids is about: the numbered move it
    names, else the move played at the teaching position, else None."""
    hit = _numbered_move(sentence, games)
    if hit is not None:
        return hit
    moment = the_moment(teach_first, games) if teach_first else None
    if not moment:
        return None
    game = next((g for g in games
                 if str(g.get("game_id")) == str(moment.get("game_id"))), None)
    if game is None:
        return None
    for row in (game.get("moves") or []):
        if (row.get("ply") and int(row.get("move_number") or 0) == moment["move_number"]
                and ("white" if row.get("white") else "black") == moment["side"]):
            return game, int(row["ply"])
    return None


def letter_board_claims_wrong(letter: Any, games: Sequence[Mapping[str, Any]],
                              teach_first: Any = None) -> List[Dict[str, Any]]:
    """Rules 7, 8, 10 and 11 on text that cites no ids (the letter, the talk).

    Who takes what: wrong only when that capture happens in NONE of the games,
    their engine lines included -- the letter does not say which game it means.
    A threat: checked only on a sentence that names its move with a number.
    A defence (10) and a cost (11): checked on the numbered move the sentence
    names, else on the move played at the teaching position."""
    import chess
    out: List[Dict[str, Any]] = []
    for sentence in sentences(letter):
        anchor = _anchor(sentence, games, teach_first) \
            if (_DEFEND_VERB.search(sentence) or _COST.search(sentence)) else None
        if anchor is not None:
            game, ply = anchor
            why = (defence_claim_wrong(sentence, game, [ply], past_only=True)
                   or cost_claim_wrong(sentence, game, ply))
            if why:
                out.append({"claim": f"the letter says \"{sentence.strip()[:120]}\"",
                            "verdict": "wrong", "why": why})
                continue
        reasons = [capture_claim_wrong(sentence, g, None) for g in games or []]
        if reasons and all(reasons):
            out.append({"claim": f"the letter says \"{sentence.strip()[:120]}\"",
                        "verdict": "wrong", "why": reasons[0]})
            continue
        if not _THREAT.search(sentence):
            continue
        hit = _numbered_move(sentence, games)
        if hit is None:
            continue
        row = _by_ply(hit[0]).get(hit[1]) or {}
        if not row.get("fen_after"):
            continue
        why = threat_claim_wrong(sentence, chess.Board(row["fen_after"]),
                                 bool(row.get("white")), hit[0].get("student_is_white"))
        if why:
            out.append({"claim": f"the letter says \"{sentence.strip()[:120]}\"",
                        "verdict": "wrong", "why": why})
    return out


_NUMBERED_MOVE = re.compile(r"\b(\d{1,3})\s*(\.\.\.|\.)\s*([A-Za-z][\w=+#-]*)")


def letter_material_wrong(letter: Any, games: Sequence[Mapping[str, Any]]
                          ) -> List[Dict[str, Any]]:
    """The net-material rule (SCOPE_1_4_2) on what the student READS.

    The letter cites no ids, so a sentence is checked only when it names a
    move with its number ("11...Re6") and that move is found exactly once in
    the games; anything less certain is left alone rather than guessed."""
    out: List[Dict[str, Any]] = []
    for sentence in re.split(r"(?<=[.!?;])\s+", str(letter or "")):
        if not (_LOSS.search(sentence) or _WIN.search(sentence)):
            continue
        for found in _NUMBERED_MOVE.finditer(sentence):
            number, dots, san = int(found.group(1)), found.group(2), bare(found.group(3))
            if not _SAN.fullmatch(found.group(3)):
                continue
            white = dots == "."
            hits = [(g, int(r["ply"])) for g in games or []
                    for r in (g.get("moves") or [])
                    if r.get("ply") and int(r.get("move_number") or 0) == number
                    and bool(r.get("white")) == white and bare(r.get("san")) == san]
            if len(hits) != 1:
                continue
            why = material_claim_wrong(sentence, hits[0][0], hits[0][1])
            if why:
                out.append({"claim": f"the letter says \"{sentence.strip()[:120]}\"",
                            "verdict": "wrong", "why": why})
            break
    return out


#: A time said as a number is refused in what the student reads (coordinator,
#: 22 Dec, from run 4: "114 seconds", "eleven seconds", "four and a half
#: minutes"). Player text carries no numbers; a time is said in words a player
#: feels: "a very long think", "almost nothing left on your clock".
_TIME_UNIT = re.compile(r"\b(?:seconds?|secs?|minutes?|mins?|hours?|hrs?)\b", re.I)
_TIME_GLUED = re.compile(r"\b\d+(?:[.,]\d+)?(?:s|m|min|sec)\b|\b\d{1,2}:\d{2}\b", re.I)
_NUMBER_WORDS = frozenset((
    "zero one two three four five six seven eight nine ten eleven twelve "
    "thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty "
    "thirty forty fifty sixty seventy eighty ninety hundred half quarter "
    "dozen").split())
#: How many words before the unit may carry its number: "four and a half
#: minutes" puts "four" four words back. Kept short, and cut at the end of a
#: clause, so a number earlier in the sentence is not blamed on the time.
_TIME_REACH = 4


def _is_number(token: str) -> bool:
    word = token.strip("\"'“”‘’()…").lower()
    if not word:
        return False
    if re.fullmatch(r"\d+(?:[.,]\d+)?", word):
        return True
    return all(part in _NUMBER_WORDS for part in word.split("-"))


def _student_text(letter: Any, talk: Any, teach_first: Any) -> List[Tuple[str, str]]:
    """(where, text) for everything the student reads from a reading."""
    out: List[Tuple[str, str]] = []
    if isinstance(letter, str):
        out.append(("the letter", letter))
    for where, part in (("the talk", talk), ("teach_first", teach_first)):
        if not isinstance(part, Mapping):
            continue
        for key, value in part.items():
            values = value if isinstance(value, (list, tuple)) else [value]
            out.extend((f"{where} {key}", v) for v in values if isinstance(v, str))
    return out


def times_said(letter: Any, talk: Any = None,
               teach_first: Any = None) -> List[Dict[str, Any]]:
    """Every time written as a number in what the student reads. BLOCKING.

    Refused the same way an invented move is, so the model is told and writes
    the answer again, and a reading that still says "114 seconds" is never
    stored. A digit and a number word count alike: "eleven seconds" is the
    same number as "11 seconds". A move such as Bxf3+ is not a number."""
    out: List[Dict[str, Any]] = []
    for where, text in _student_text(letter, talk, teach_first):
        found: List[str] = []
        for glued in _TIME_GLUED.finditer(text):
            found.append(glued.group(0))
        for unit in _TIME_UNIT.finditer(text):
            clause = re.split(r"[.;!?,()\n]", text[:unit.start()])[-1]
            words = clause.split()[-_TIME_REACH:]
            hit = next((i for i, w in enumerate(words) if _is_number(w)), None)
            if hit is not None:
                found.append(" ".join(words[hit:] + [unit.group(0)]))
        for said in found:
            out.append({"claim": f"{where} says \"{said}\"", "verdict": "wrong",
                        "why": ("a time is never a number for the student; say "
                                "it in words, such as \"a very long think\" or "
                                "\"almost nothing left on your clock\"")})
    return out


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
    lines = ["Your answer did not check out. These are wrong -- not matters "
             "of opinion, but things the games and the board you were given "
             "show to be false, or times written as numbers:"]
    for item in wrong:
        lines.append(f"- \"{item.get('claim')}\": {item.get('why')}")
    lines.append("Read those moves again in the games above. Write the whole "
                 "answer again, in the same JSON. Keep any opinion you still "
                 "hold; drop or correct anything you cannot point to.")
    return "\n".join(lines)


async def ask_the_critic(llm, games_text: str, letter: str, *,
                         model: str) -> Dict[str, Any]:
    """A second model call that is only allowed to disagree.

    It gets the same games and the letter, and one question: which games
    argue against this? Separate from the writer on purpose -- a model asked
    to check its own letter defends it. 4f found the case this exists for by
    hand today: a letter telling a student their eyes were fine, about a
    student who had missed a free rook three turns running.

    Games first, so the long part of the prompt is the same text the writer
    was sent and the cache can carry it.
    """
    prompt = f"{games_text}\n\nTHE LETTER A COLLEAGUE WROTE:\n{letter}"
    try:
        answer = await llm(CRITIC, prompt, model=model, max_tokens=CRITIC_MAX_TOKENS)
    except Exception as exc:                               # noqa: BLE001
        logger.warning("coach reading: the critic did not answer: %s", exc)
        return {"asked": False, "against": [], "verdict": ""}
    try:
        out = json.loads(re.sub(r"^```[a-z]*\s*|\s*```$", "",
                                str(answer or "").strip()))
    except Exception:                                      # noqa: BLE001
        logger.warning("coach reading: the critic's answer could not be read")
        return {"asked": False, "against": [], "verdict": ""}
    against = [a for a in (out.get("against") or []) if isinstance(a, Mapping)]
    return {"asked": True, "against": against,
            "verdict": str(out.get("verdict") or "")}


def _rewrite(against: Sequence[Mapping[str, Any]]) -> str:
    lines = ["A second coach read the same games and your letter, and found "
             "games it cannot explain:"]
    for item in against:
        lines.append(f"- game {item.get('game')}: {item.get('what') or item.get('why')}")
    lines.append("They may be right or wrong. Read those games again. If they "
                 "are right, your picture of this student is too narrow -- "
                 "write the whole answer again, in the same JSON, with an "
                 "opinion that explains them too. If you still think you are "
                 "right, say why in \"argues_against\" and keep your letter.")
    return "\n".join(lines)


# ------------------------------------------------------- drop what fails, keep the rest
#
# SCOPE_1_4_2, signed 30 Dec: "A failed claim is dropped and logged. The rest
# is kept." Until 31 Dec one failed claim refused the whole reading (after one
# retry), which the coordinator's review called a deviation from the signed
# scope. Now, on the last attempt, each failed claim is taken out on its own:
#   - a wrong fact leaves the fact list;
#   - a sentence of the letter, the talk or the idea that fails a check is
#     taken out of it, and so is a sentence that repeats a dropped fact (two of
#     its squares or moves, or one of its piece moves);
#   - a sentence that names a move or a square no kept fact names is taken
#     out too (coordinator, 31 Dec): the letter and talk cite no ids, so they
#     must stand on the facts that did check out. This runs on every reading;
#   - every drop is logged on the reading as `dropped`, with its reason.
# The reading is still refused when what is left cannot teach: no letter left,
# or a teaching position that no longer resolves. What is kept is checked
# again in full; if anything there still fails, the reading is refused.

_ECHO_SAN = re.compile(r"^[KQRBN]|x")


def _echo_tokens(claim: str) -> Tuple[set, set]:
    """(squares, piece moves) a dropped fact named, to find where it is repeated."""
    moves = {m for m in san_in(claim) if _ECHO_SAN.search(m)}
    return set(_SQUARE.findall(claim)), moves


def _echoes(sentence: str, dropped_tokens: Sequence[Tuple[set, set]]) -> bool:
    squares = set(_SQUARE.findall(sentence))
    moves = set(san_in(sentence))
    for fact_squares, fact_moves in dropped_tokens:
        if moves & fact_moves:
            return True
        if len((squares | moves) & (fact_squares | fact_moves)) >= 2:
            return True
    return False


def _fact_tokens(facts: Sequence[Mapping[str, Any]]) -> Tuple[set, set]:
    """(squares, moves) the kept facts name. A square inside a move counts
    (Kd4 names d4), so "the king reached d4" can lean on a fact saying Kd4."""
    squares: set = set()
    moves: set = set()
    for fact in facts:
        claim = str(fact.get("claim") or "")
        squares.update(_SQUARE.findall(claim))
        for move in san_in(claim):
            moves.add(move)
            squares.update(re.findall(r"[a-h][1-8]", move))
    return squares, moves


def unmatched(sentence: str, tokens: Tuple[set, set]) -> List[str]:
    """Moves and squares this sentence names that no kept fact names.

    Coordinator, 31 Dec: the letter and the talk cite no ids, so their checks
    were weaker than the fact checks. Now a sentence that names a move or a
    square must stand on the kept facts, by the same rule as a cited fact:
    every move and square it names appears in them. A sentence that names
    none (an opinion, a habit, a question) is left to the other checks."""
    squares, moves = tokens
    named_moves = san_in(sentence)
    # A bare square read as a pawn move ("keeping d5 safe") also matches a
    # fact naming that square: the two cannot be told apart in prose.
    missing = [m for m in named_moves if m not in moves
               and not (_BARE_SQUARE.match(m) and m in squares)]
    inside = {sq for m in named_moves for sq in re.findall(r"[a-h][1-8]", m)}
    missing += [sq for sq in _SQUARE.findall(sentence)
                if sq not in squares and sq not in inside and sq not in missing]
    return missing


def keep_what_checks(out: Mapping[str, Any], games: Sequence[Mapping[str, Any]]
                     ) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], str]:
    """(the answer with every failed claim taken out, what was dropped and why,
    "" or the reason the whole reading is refused)."""
    kept = dict(out)
    dropped: List[Dict[str, Any]] = []
    facts = [f for f in (out.get("facts") or []) if isinstance(f, Mapping)]
    kept_facts, echo = [], []
    for fact, verdict in zip(facts, [check_fact(f, games) for f in facts]):
        if verdict["verdict"] == "wrong":
            dropped.append({"where": "facts", "claim": verdict["claim"],
                            "why": verdict.get("why")})
            echo.append(_echo_tokens(str(fact.get("claim") or "")))
        else:
            kept_facts.append(fact)
    kept["facts"] = kept_facts
    tokens = _fact_tokens(kept_facts)
    teach_first = out.get("teach_first")

    def keep_sentences(where: str, text: Any, check) -> Optional[str]:
        if not isinstance(text, str):
            return text
        left = []
        for sentence in sentences(text):
            wrong = check(sentence) + times_said(sentence)
            missing = unmatched(sentence, tokens)
            why = (wrong[0].get("why") if wrong else
                   "it repeats a fact that was dropped" if _echoes(sentence, echo) else
                   f"it names {', '.join(missing)}, which no kept fact names"
                   if missing else None)
            if why:
                dropped.append({"where": where, "claim": sentence, "why": why})
            else:
                left.append(sentence)
        return " ".join(left) or None

    kept["letter"] = keep_sentences(
        "letter", out.get("letter"),
        lambda x: check_letter(x, games, kept_facts, teach_first))
    talk = out.get("talk")
    if isinstance(talk, Mapping):
        new_talk: Dict[str, Any] = {}
        for key, value in talk.items():
            def check(x, key=key):
                return check_talk({key: x}, games, kept_facts, teach_first)
            if isinstance(value, (list, tuple)):
                items = [keep_sentences(f"talk {key}", v, check) for v in value]
                new_talk[key] = [v for v in items if v]
            else:
                new_talk[key] = keep_sentences(f"talk {key}", value, check)
        kept["talk"] = new_talk
    if isinstance(teach_first, Mapping) and isinstance(teach_first.get("idea"), str):
        kept["teach_first"] = dict(teach_first, idea=keep_sentences(
            "teach_first idea", teach_first["idea"],
            lambda x: check_letter(x, games, kept_facts, teach_first)))
    if not kept.get("letter"):
        return None, dropped, "nothing of the letter checked out"
    if the_moment(kept.get("teach_first"), games) is None:
        return None, dropped, "the teaching position does not resolve"
    again = (check_letter(kept.get("letter"), games, kept_facts, kept.get("teach_first"))
             + check_talk(kept.get("talk"), games, kept_facts, kept.get("teach_first"))
             + times_said(kept.get("letter"), kept.get("talk"), kept.get("teach_first")))
    if not check_facts(kept_facts, games)["ok"] or again:
        return None, dropped, "what was kept still did not check out"
    return kept, dropped, ""


async def write_reading(
    db,
    user_id: str,
    llm: Optional[Callable[..., Awaitable[str]]] = None,
    model: str = DEFAULT_MODEL,
    limit: int = pack.GAMES_FOR_A_READING,
    store: bool = True,
    count_safe: Optional[Callable[[str], Optional[int]]] = None,
) -> Dict[str, Any]:
    """Read this student's games and write to them. Never raises.

    `count_safe(fen)`: how many moves are safe at the teaching position
    (home_dashboard.safe_move_counter). Stored on the moment; without it, or
    when it fails, the card runs the lesson as a move lesson.

    Returns `{"ok": bool, "reason": str, "reading": dict|None, "attempts": int,
    "facts": dict, "pack_chars": int}`. `ok` false with a reason is a normal
    outcome: no games, a model that would not answer, or a second answer
    whose failed claims, once dropped, left nothing that can teach
    (keep_what_checks). In every one of those the student keeps whatever
    reading they already had, which `write_reading` never deletes. A first
    answer with a failed claim is sent back once; on the second, each failed
    claim is dropped on its own and the rest is kept (SCOPE_1_4_2).
    """
    bundle = await pack.gather_for_reading(db, user_id, limit=limit)
    if not bundle.get("text"):
        return {"ok": False, "reason": "no analysed games to read",
                "reading": None, "attempts": 0, "facts": {}, "pack_chars": 0}

    if llm is None:
        from llm_service import call_llm as llm   # late: tests inject a fake

    told = instructions()
    prompt = bundle["text"]
    facts: Dict[str, Any] = {}
    attempts = 0
    critic: Dict[str, Any] = {"asked": False, "against": [], "verdict": ""}
    rewritten = False
    dropped: List[Dict[str, Any]] = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        attempts = attempt
        try:
            answer = await llm(told, prompt, model=model, max_tokens=MAX_TOKENS)
        except Exception as exc:                           # noqa: BLE001
            logger.warning("coach reading: model call failed: %s", exc)
            return {"ok": False, "reason": "the model did not answer",
                    "reading": None, "attempts": attempt, "facts": {},
                    "pack_chars": bundle["chars"]}
        out = _parse(answer)
        if out is None and not str(answer or "").strip():
            # An EMPTY answer from a reasoning model is the budget, not a
            # refusal: the thinking is billed as output and can consume the
            # whole allowance. Measured 2026-10-21, gpt-6-luna spent 2,262 of
            # 2,413 completion tokens thinking before a 151-token answer
            # (llm_service.py:193-199), and that first looked like a JSON
            # parse error to whoever hit it. Named, so it does not again.
            logger.warning("coach reading: empty answer on attempt %s, "
                           "probably the whole budget went on thinking", attempt)
            if attempt >= MAX_ATTEMPTS:
                return {"ok": False,
                        "reason": ("the model answered with nothing, most "
                                   "likely its whole budget went on thinking"),
                        "reading": None, "attempts": attempt, "facts": {},
                        "pack_chars": bundle["chars"]}
            prompt = bundle["text"] + (
                "\n\nYour last answer was empty. Write the JSON first and "
                "keep the notes short.")
            continue
        if out is None:
            cut = looks_cut_off(answer)
            logger.warning("coach reading: %s answer on attempt %s",
                           "cut-off" if cut else "unreadable", attempt)
            if attempt >= MAX_ATTEMPTS:
                return {"ok": False,
                        "reason": ("the answer was cut off before it finished"
                                   if cut else
                                   "the model's answer could not be read"),
                        "reading": None, "attempts": attempt, "facts": {},
                        "pack_chars": bundle["chars"]}
            prompt = bundle["text"] + (
                "\n\nYour last answer stopped in the middle. Answer again, "
                "shorter, with complete JSON." if cut else
                "\n\nYour last answer was not valid JSON. Answer again with "
                "JSON only.")
            continue
        facts = check_facts(out.get("facts"), bundle.get("games") or [])
        # The letter is the only part the student reads, so it is checked too
        # (ad, 2026-12-10): a move named there that was never played in any of
        # these games is an invention, whether or not it reached the list.
        in_letter = check_letter(out.get("letter"), bundle.get("games") or [],
                                 out.get("facts"), out.get("teach_first"))
        in_letter += check_talk(out.get("talk"), bundle.get("games") or [],
                                out.get("facts"), out.get("teach_first"))
        in_letter += times_said(out.get("letter"), out.get("talk"),
                                out.get("teach_first"))
        in_letter += moment_wrong(out.get("teach_first"), bundle.get("games") or [])
        if in_letter:
            facts["checked"] = list(facts["checked"]) + in_letter
            facts["wrong"] = list(facts["wrong"]) + in_letter
            facts["ok"] = False
        if not facts["ok"] and attempt >= MAX_ATTEMPTS:
            # The last attempt: drop each failed claim, keep the rest (scope).
            trimmed, dropped, refused = keep_what_checks(out, bundle.get("games") or [])
            if trimmed is None:
                logger.info("coach reading: refused after dropping %s claims: %s",
                            len(dropped), refused)
                return {"ok": False, "reason": refused, "reading": None,
                        "attempts": attempt, "facts": facts, "dropped": dropped,
                        "pack_chars": bundle["chars"]}
            logger.info("coach reading: %s claims dropped, the rest kept", len(dropped))
            out = trimmed
            facts = check_facts(out.get("facts"), bundle.get("games") or [])
        if facts["ok"]:
            # One critic pass, and at most one rewrite from it. If the
            # rewrite fails its own fact check the student gets the letter
            # that passed, not the one that argued better.
            if not rewritten:
                critic = await ask_the_critic(
                    llm, bundle["text"], str(out.get("letter") or ""),
                    model=model)
                if len(critic["against"]) >= 2 and attempt < MAX_ATTEMPTS:
                    rewritten = True
                    kept = out
                    prompt = bundle["text"] + "\n\n" + _rewrite(critic["against"])
                    out_again = None
                    try:
                        out_again = _parse(await llm(told, prompt, model=model,
                                                     max_tokens=MAX_TOKENS))
                    except Exception as exc:               # noqa: BLE001
                        logger.warning("coach reading: rewrite failed: %s", exc)
                    if out_again is not None:
                        again = check_facts(out_again.get("facts"),
                                            bundle.get("games") or [])
                        again_letter = check_letter(out_again.get("letter"),
                                                    bundle.get("games") or [],
                                                    out_again.get("facts"),
                                                    out_again.get("teach_first"))
                        # The rewrite has to pass the SAME gate, talk
                        # included. It did not before, which left the one
                        # path that can reach the student with an unchecked
                        # talk -- a hole around the whole check.
                        again_letter += check_talk(out_again.get("talk"),
                                                   bundle.get("games") or [],
                                                   out_again.get("facts"),
                                                   out_again.get("teach_first"))
                        again_letter += times_said(out_again.get("letter"),
                                                   out_again.get("talk"),
                                                   out_again.get("teach_first"))
                        again_letter += moment_wrong(out_again.get("teach_first"),
                                                     bundle.get("games") or [])
                        if again["ok"] and not again_letter:
                            out, facts = out_again, again
                        else:
                            logger.info("coach reading: the rewrite did not "
                                        "check out; keeping the first letter")
                            out = kept
            # Every reading, passed or trimmed, goes through the drop before
            # it is kept: a sentence naming a move or square no kept fact
            # names is dropped even when nothing failed (coordinator, 31 Dec).
            trimmed, dropped_now, refused = keep_what_checks(
                out, bundle.get("games") or [])
            dropped = dropped + [d for d in dropped_now if d not in dropped]
            if trimmed is None:
                logger.info("coach reading: refused after the drop: %s", refused)
                return {"ok": False, "reason": refused, "reading": None,
                        "attempts": attempt, "facts": facts, "dropped": dropped,
                        "pack_chars": bundle["chars"]}
            out = trimmed
            reading = {
                "letter": out.get("letter"),
                "connection": out.get("connection"),
                "teach_first": out.get("teach_first"),
                "would_change_my_mind": out.get("would_change_my_mind"),
                "notes": out.get("notes"),
                "argues_against": out.get("argues_against"),
                "talk": out.get("talk"),
                "moment": the_moment(out.get("teach_first"),
                                     bundle.get("games") or []),
                "critic": critic,
                "rewritten_after_critic": rewritten,
                "facts": facts["checked"],
                # Every claim taken out before this reading was kept, and why.
                "dropped": dropped,
                "facts_right": facts["right"],
                "facts_unverified": facts["unverified"],
                # Draft 6 says leave ratings out of what the student reads.
                # Reported, never blocking: see ratings_printed.
                "ratings_printed": ratings_printed(out.get("letter"),
                                                   out.get("talk"),
                                                   bundle.get("games") or []),
                "game_ids": bundle.get("game_ids") or [],
                "games_read": len(bundle.get("games") or []),
                "attempts": attempt,
                "model": model,
                "pack_chars": bundle["chars"],
                "version": READING_VERSION,
                "built_at": datetime.now(timezone.utc),
            }
            await add_safe_moves(reading.get("moment"), count_safe)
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

async def add_safe_moves(moment: Any,
                         count_safe: Optional[Callable[[str], Optional[int]]]) -> None:
    """Put the safe-move count on the moment, in place. Never raises: no
    counter, or a failed count, leaves it out (a move lesson on the card)."""
    if count_safe is None or not isinstance(moment, dict) or not moment.get("fen_before"):
        return
    import asyncio

    try:
        got = await asyncio.to_thread(count_safe, moment["fen_before"])
        if got is not None:
            moment["safe_moves"] = int(got)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coach reading: safe moves not counted (%s)", str(exc)[:160])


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


async def coach_reading_for(db, user_id: str) -> Optional[Dict[str, Any]]:
    """What Home and Progress render, or None when there is nothing to say.

    One function and not an endpoint, agreed with 93 on 2026-12-10: Home's
    own endpoint is built (`conversation` on GET /api/home/coach) and Progress
    calls the same function, so a second endpoint would only be a second
    place to keep in step.

    None means NOTHING: no reading yet, or one whose teaching moment could not
    be resolved to a real position. A page given a half-filled shape renders a
    placeholder, and a placeholder in the coach's voice is worse than silence.
    """
    reading = await read_reading(db, user_id)
    if not reading:
        return None
    moment = reading.get("moment")
    if not isinstance(moment, Mapping) or not moment.get("fen_before"):
        logger.info("coach reading: no resolved moment for %s, so no turns", user_id)
        return None
    talk = reading.get("talk")
    if not isinstance(talk, Mapping) or not talk:
        return None
    return {
        # What the coach thinks, in its own words.
        "connection": reading.get("connection"),
        "letter": reading.get("letter"),
        # What to say at the board, straight from the reading.
        "talk": dict(talk),
        # Where to put the board. Resolved when the reading was saved, so it
        # cannot drift as later readings renumber the games.
        "game_id": moment.get("game_id"),
        "fen_before": moment.get("fen_before"),
        "side": moment.get("side"),
        "played_san": moment.get("played_san"),
        "played_uci": moment.get("played_uci"),
        "idea": moment.get("idea"),
        "move_number": moment.get("move_number"),
        "lesson": moment.get("lesson"),
        # Counted at save time; a habit lesson needs it (home_dashboard.lesson_of).
        "safe_moves": moment.get("safe_moves"),
        "item_id": move_item_id(moment),
        "built_at": reading.get("built_at"),
    }



# ------------------------------------------------------ the reading sets the lead
# The coordinator, 22 Dec: the letter's teach_first goes through
# write_objective, the one writer and its board checks, so the letter sets the
# lead. How, within the rules the writer already has (9C, signed 17 Dec):
#
#   - an AI reading only ever proposes a SUSPECTED objective (proposed_by
#     "ai_reading"), marked as the proposer's lead (lead=True);
#   - its topic is "need:<the idea>": the reading's idea is the coach's own
#     words, which no catalogue topic or detector names;
#   - its one checking item is the reading's teaching moment, served on the
#     Home dashboard (READING_ITEM_URL). A suspected objective with a ready
#     checking item has a built activity, so choose_lead can make it the lead
#     (unless another lead was named less than a week ago: LEAD_HOLD);
#   - his first answer there decides it (decide 1 and 1): a wrong move
#     confirms the suspicion, a good one drops it. Answers vote only on a
#     does_not_know objective (answer_voted), so that is its kind.
#
# Limits, stated rather than hidden: once he has answered, the item is no
# longer ready, so the reading stops leading and the lead goes back to
# today's answer. A confirmed ("seen") objective keeps the lead only with a
# teach pointer (a lesson idea or a Develop kind), and the reading does not
# name one yet.
READING_ITEM_URL = "/home-dashboard?reading=1"
READING_TITLE_MAX = 160


def move_item_id(moment: Any) -> Optional[str]:
    """The teaching moment as a game_move id in the one form ("G:m32w")."""
    if not isinstance(moment, Mapping):
        return None
    gid, number = moment.get("game_id"), moment.get("move_number")
    side = moment.get("side")
    if not gid or not isinstance(number, int) or side not in ("white", "black"):
        return None
    return f"{gid}:m{number}{'w' if side == 'white' else 'b'}"


def need_topic(idea: Any) -> Optional[str]:
    """"need:<slug>" from the reading's idea, or None without words."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(idea or "").lower()).strip("_")[:60].strip("_")
    return f"need:{slug}" if slug else None


def objective_words(reading: Mapping[str, Any]) -> List[Dict[str, str]]:
    """The words to try, best first: the idea as the title and the talk's
    takeaway as what to do, then the title alone (the writer refuses words
    that name a move no checked claim plays, or carry a score)."""
    from services.coaching_objective import away_from_board

    idea = " ".join(str((reading.get("teach_first") or {}).get("idea") or "").split())
    if not idea:
        return []
    takeaway = " ".join(str((reading.get("talk") or {}).get("takeaway") or "").split())
    # The title is read where no board is: the idea's first whole sentence
    # that does not need the board; its other such sentences go before the
    # takeaway (R170 live check: "...In this position, the king is
    # vulnerable and a clear defensive move is…" on Home, three times).
    title, what_to_do = away_from_board(idea[:1].upper() + idea[1:], takeaway)
    title = (title or "").rstrip(".")
    if len(title) > READING_TITLE_MAX:
        # One sentence that is still too long: cut on a word and say so; a
        # title cut silently reads as a broken sentence (22 Dec fixture).
        title = title[:READING_TITLE_MAX].rsplit(" ", 1)[0].rstrip(",;:") + "\u2026"
    tries = [{"title": title, "what_to_do": what_to_do}] if what_to_do else []
    return tries + [{"title": title, "what_to_do": ""}]


async def lead_from_reading(db, user_id: str, reading: Mapping[str, Any],
                            now: Optional[datetime] = None) -> Optional[str]:
    """Propose the reading's teach_first as the lead objective. Returns the
    topic written, or None (nothing to propose, or the writer refused every
    wording: logged, never shown). Never raises."""
    from services import coaching_objective as co

    try:
        item = move_item_id(reading.get("moment"))
        topic = need_topic((reading.get("teach_first") or {}).get("idea"))
        if not item or not topic:
            return None
        # One lesson at a time (docs/coach_keeps_its_lesson_scope.md): a new
        # letter does not replace the lesson the coach is teaching. Ending
        # or changing it is for the lesson's own rules, not a new letter.
        from services import coaching_relationship as cr_mem

        docs = await db[cr_mem.COLLECTION].find(
            {"user_id": user_id, "objective_plan": {"$exists": True}},
            {"_id": 0, "topic_key": 1, "events": 1, "objective_plan": 1, "objective_words": 1}
        ).to_list(length=None)
        lesson = co.held_by_lesson(docs, topic, "repair")
        if lesson:
            logger.info("coach reading: lesson %s kept for %s, the letter's %s not proposed",
                        lesson.get("topic_key"), user_id, topic)
            return None
        ref = {"kind": "game_move", "id": item}
        for words in objective_words(reading):
            try:
                await co.write_objective(
                    db, user_id, topic, strand="repair", status="suspected",
                    kind="does_not_know", words=words, proposed_by="ai_reading",
                    evidence=[ref],
                    investigate=[{"ref": ref, "if_right": "drop", "if_wrong": "confirm",
                                  "url": READING_ITEM_URL}],
                    decide={"confirm_at": 1, "drop_at": 1}, lead=True, now=now)
                return topic
            except co.ObjectiveRefused as exc:
                logger.info("coach reading: lead refused for %s (%s)", user_id, exc)
        return None
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coach reading: lead not proposed for %s (%s)", user_id, str(exc)[:160])
        return None


async def reading_topic(db, user_id: str, item_id: Optional[str]) -> Optional[str]:
    """The objective whose checking item is this moment: one indexed match on
    objective_plan.investigate_ids. None when the reading proposed none."""
    if not item_id:
        return None
    from services.coaching_relationship import COLLECTION

    doc = await db[COLLECTION].find_one(
        {"user_id": user_id, "objective_plan.investigate_ids": item_id}, {"_id": 0, "topic_key": 1})
    return (doc or {}).get("topic_key")
