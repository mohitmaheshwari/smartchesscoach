"""One real moment from a student's own games, for a student with no habit.

Measured 2026-12-09 on 70 students with games: 17 had an early choice that
keeps costing them, and the other 53 were all told the same thing ("what to
aim for in ..."). They have games too. This reads a few of the newest ones and
finds the single opening moment that teaches most:

  one_game         a move in one game that cost something, said as one game
  handled_well     a moment the student got right
  common_position  the spot they reach most often, and what opponents do there

None of these is called a habit. Every sentence is the engine's stored word
for which move was better, or a fact read off the board; when neither gives a
reason worth saying, the moment is dropped, not padded out.
"""
from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Tuple

import chess

MOMENT_KINDS = ("one_game", "handled_well", "common_position")

GAMES_LOOKED_AT = 12        # newest analysed games whose stored lines are read
COMMON_GAMES_READ = 24      # games of one opening walked for a shared spot
OPENING_MOVES = 12          # full moves that count as the opening
FIRST_PLY = 3               # nothing to teach before this
STILL_A_GAME = 300          # engine eval inside which the opening is undecided
BEST_CP = 5                 # as good as the engine's own move
COMMON_MIN_GAMES = 4
COMMON_SHARE = 0.4          # of that opening's games
COMMON_PLIES = (4, 14)

# What teaches most, before recency. A reason the board proves beats a reason
# about the better move alone; a newer game beats an older one.
WORTH = {"mate": 36, "takes": 30, "fork": 30, "free": 29, "hits": 26, "castle": 26,
         "develop": 23, "saved": 24, "centre": 21, "attack": 19, "take_back": 19, "win_back": 19}
# A pawn is a small thing beside getting the pieces out or the king safe.
A_PAWN = 9
WORTH_HANDLED = {"mate": 30, "free": 28, "left_book": 21, "attack": 17}
WORTH_COMMON = 26
COMMON_ANSWERS = ("castle", "develop", "centre", "attack", "free", "mate")
PER_GAME_BACK = 1.5
PER_CP = 1 / 100            # a dearer mistake first, up to a point
CP_COUNTED = 400


def said_date(when: Optional[datetime], now: Optional[datetime] = None) -> str:
    if not when:
        return "In one of your games"
    now = now or datetime.now(timezone.utc)
    year = f" {when.year}" if (now - when).days > 300 else ""
    return f"In your game on {when.day} {when.strftime('%b')}{year}"


def put(fen: str, san: str) -> Optional[str]:
    """"put your bishop on f5" / "castled" / "took a pawn with your queen"."""
    from services.opening_coach import what_you_did
    text = what_you_did(fen, san)
    if not text:
        return None
    return text[len("You "):].replace(" here.", "").rstrip(".")


def _theirs(fen: str, san: str) -> Optional[str]:
    text = put(fen, san)
    return text.replace("your ", "a ") if text else None


# ── words ───────────────────────────────────────────────────────────────────

_TITLE = {
    "mate": "See the checkmate coming",
    "fork": "Watch for one piece hitting two",
    "free": "Look for what is free",
    "take_back": "Take back first",
    "win_back": "Win it back first",
    "saved": "Look at what is under attack",
    "castle": "Get your king safe first",
    "attack": "Make your move ask a question",
    "develop": "Bring out a new piece",
    "centre": "Fight for the centre",
}
_HEAD = {
    "mate": "One move let checkmate in.",
    "takes": "One move left your {p} loose.",
    "takes pawn": "One move gave a pawn away.",
    "free pawn": "A free pawn went by.",
    "win_back": "You could have won your {p} back.",
    "fork": "One move let them hit two pieces at once.",
    "hits": "One move left your {p} open to attack.",
    "free": "There was a free {p} and you passed it.",
    "take_back": "You could have taken back.",
    "saved": "Your {p} was under attack and you moved on.",
    "castle": "Your king could have been safe.",
    "attack": "There was a chance to attack their {p}.",
    "develop": "Your {p} was still waiting to come out.",
    "centre": "The centre was there for you.",
}


def words(obj: Mapping[str, Any], reveal: bool = True) -> Dict[str, str]:
    """Title and why for one moment. `reveal=False` stops before the answer."""
    from services.opening_coach import better_words, what_better_does
    m, kind = obj["moment"], obj["kind"]
    if kind == "handled_well":
        return _handled_words(obj)
    if kind == "common_position":
        often = "usually" if m["share"] >= 0.6 else "often"
        parts = ["You reach this spot again and again.",
                 f"Your opponents {often} {_present(m['theirs'])}.",
                 ("Now find your best answer." if not reveal else
                  what_better_does(obj["fen"], None, obj["better_san"], obj.get("line_san"))
                  .replace("The better move", "The best answer"))]
        return {"title": f"When your opponent {_present_s(m['theirs'])}",
                "why": " ".join(parts)}
    did = put(obj["fen"], obj["played_san"])
    parts = [_opener(obj, did)]
    if m.get("allows"):
        parts.append(_allowed(m))
    elif m["type"] not in ("free", "take_back", "win_back", "saved"):
        parts.append("It cost you.")
    if not reveal:
        parts.append("Now find a better one.")
    elif m["type"] == "mate" and m.get("allows"):
        parts.append("The better move stops that.")  # allow-noncentral-caption: board fact
    else:
        parts.append(better_words(obj["fen"], obj["played_san"], obj["better_san"],
                                  obj.get("line_san"), {"keeps": m.get("keeps")}))
    title = _TITLE.get(m["type"])
    if m["type"] == "takes":
        title = f"Keep your {m['piece']} safe"
    elif m["type"] == "hits":
        title = f"Is your {m['piece']} safe there?"
    # A lesson that asks for the move must not name it in its title.
    if not reveal and m["type"] in ("castle", "develop", "centre", "free", "take_back", "attack"):
        title = "One move worth a second try"
    return {"title": title, "why": " ".join(p for p in parts if p)}


def _opener(obj: Mapping[str, Any], did: Optional[str]) -> str:
    """The same fact, not always in the same words. Which words is fixed by
    the moment itself, so a student reading it twice sees one sentence."""
    import zlib
    date = said_date(obj["moment"].get("when"))
    choice = zlib.crc32(str(obj["key"]).encode()) % 3 if " on " in date else 0
    if choice == 1:
        return f"Remember your game{date[len('In your game'):]}? You {did}."
    if choice == 2:
        return f"This is from your game{date[len('In your game'):]}. You {did}."
    return f"{date}, you {did}."


def _allowed(m: Mapping[str, Any]) -> str:
    """What the move let in, and whether the real opponent did it. That part
    is in the game, and it is what the student remembers."""
    text, hit = m["allows"], m.get("answered")
    if hit is None:
        return text
    if m["type"] == "mate":
        return "Your opponent gave checkmate next." if hit else "Your opponent had checkmate and missed it."
    if m["type"] == "takes":
        rest = text[len("Then your opponent takes "):].rstrip(".")
        return (f"Your opponent took {rest}." if hit
                else f"Your opponent could take {rest}. They missed it.")
    return f"{text} Your opponent {'found' if hit else 'missed'} it."


def _present(theirs: str) -> str:
    verb, _, rest = theirs.partition(" ")
    return {"castled": "castle", "took": "take"}.get(verb, verb) + (f" {rest}" if rest else "")


def _present_s(theirs: str) -> str:
    verb, _, rest = theirs.partition(" ")
    return {"castled": "castles", "took": "takes", "put": "puts"}.get(verb, verb) + (f" {rest}" if rest else "")


def _handled_words(obj: Mapping[str, Any]) -> Dict[str, str]:
    m = obj["moment"]
    parts = [f"{said_date(m.get('when'))}, you {put(obj['fen'], obj['better_san'])}."]
    if m["type"] == "left_book":
        parts.insert(0, "Your opponent left the usual moves.")
    parts.append("That was the best move.")
    fact = m.get("fact")
    if fact:
        parts.append(fact)
    parts.append("Next, see what to aim for from there.")
    title = {"mate": "You found the checkmate", "free": f"You saw the free {m.get('piece')}",
             "attack": f"You went for their {m.get('piece')}",
             }.get(m["type"], "You were ready for it")
    return {"title": title, "why": " ".join(parts)}


def headline(obj: Mapping[str, Any]) -> str:
    m = obj["moment"]
    if obj["kind"] == "handled_well":
        return {"free": "You do not let free things go by.", "mate": "You see the checkmate when it is there.",
                }.get(m["type"], "You had a good answer ready.")
    if obj["kind"] == "common_position":
        return "Your games keep reaching the same spot."
    if m["type"] in ("mate", "takes") and m.get("answered") is False:
        return "You got away with one."
    return _HEAD.get(f"{m['type']} {m.get('piece')}", _HEAD.get(m["type"], "One move is worth a second look.")).format(p=m.get("piece") or "piece")


# ── finding them ────────────────────────────────────────────────────────────

def _number(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _undecided(row: Mapping[str, Any]) -> bool:
    ev = _number(row.get("eval_before"))
    mate = row.get("mate_info") or {}
    return ev is not None and abs(ev) <= STILL_A_GAME and not mate.get("before")


def _slip(row, fen, cut, line) -> Optional[Dict[str, Any]]:
    """The moment a costly move makes, or None when no reason can be proved."""
    from services.opening_coach import _legal_san, _reply_in, allowed_fact, better_fact
    played, best = str(row.get("move") or ""), str(row.get("best_move") or "")
    cp = _number(row.get("cp_loss"))
    if cp is None or cp < cut or not best:
        return None
    a, b = _legal_san(fen, played), _legal_san(fen, best)
    if a is None or b is None or a == b:
        return None
    reply = _reply_in(row)
    allows = allowed_fact(fen, played, best, reply)
    better = better_fact(fen, played, best, line)
    out = {"reply": reply, "allows": None, "cp": cp}
    # A pawn that gets attacked is not worth a lesson on its own.
    if allows and not (allows["type"] == "hits" and allows["piece"] == "pawn"):
        return {**out, "type": allows["type"], "piece": allows["piece"], "allows": allows["text"],
                "keeps": allows.get("keeps")}
    board = chess.Board(fen)
    if better and better["type"] == "saved" and board.is_capture(a):
        return None  # they took something instead; that may be a fair choice
    if better and better["type"] == "develop" and _comes_out(board, a):
        return None  # both bring a piece out; that is not the difference
    if better and better["type"] in WORTH:
        return {**out, "type": better["type"], "piece": better["piece"]}
    return None


def _comes_out(board: chess.Board, move: chess.Move) -> bool:
    from services.opening_coach import _MINOR_HOME
    piece = board.piece_type_at(move.from_square)
    return move.from_square in _MINOR_HOME[board.turn].get(piece, ())


def _handled(row, fen, line, left_book: bool) -> Optional[Dict[str, Any]]:
    """Something the student got right that was worth getting right."""
    from services.opening_coach import _legal_san, better_fact
    played, best = str(row.get("move") or ""), str(row.get("best_move") or "")
    cp = _number(row.get("cp_loss"))
    if cp is None or cp > BEST_CP:
        return None
    a, b = _legal_san(fen, played), _legal_san(fen, best)
    if a is None or a != b:
        return None
    fact = better_fact(fen, None, played, line)
    kind = (fact or {}).get("type")
    # Taking a free pawn in passing is not a moment; a piece is.
    if kind == "free" and fact["piece"] == "pawn":
        kind = None
    if kind not in WORTH_HANDLED:
        # Taking a pawn back is nobody's hard moment.
        kind = "left_book" if left_book and not chess.Board(fen).is_capture(a) else None
    if kind is None:
        return None
    text = None
    if kind == "free":
        text = "It was free."
    elif kind == "attack":
        text = f"It hit their {fact['piece']}."
    return {"type": kind, "piece": (fact or {}).get("piece"), "fact": text}


def _base(kind, colour, fam, fen, played, better, gid, line, moment) -> Dict[str, Any]:
    from services.opening_coach import _move_squares, _pos, _slug
    number = int(fen.split()[5])
    return {
        "key": f"opening:{colour}:{fam['family_key']}:{kind}:{_slug(_pos(fen))}:{_slug(played or better)}",
        "kind": kind, "player_color": colour, "fen": fen, "move_number": number,
        "played_san": played, "better_san": better,
        "played": _move_squares(fen, played) if played else None,
        "better": _move_squares(fen, better),
        "games": 1, "game_ids": [gid], "same_position": True,
        "instances": [{"game_id": gid, "move_number": number, "fen": fen}],
        "example_game_id": gid, "review_url": f"/game/{gid}?move={number}",
        "family": fam, "line_san": line, "reply_san": moment.get("reply"), "moment": moment,
    }


async def opening_moments(db, user_id: str, games, families, game_family, game_date,
                          rating: Optional[int], taken=()) -> List[Dict[str, Any]]:
    """Every moment worth a session, the one that teaches most first."""
    from services.opening_coach import _cut_for, _engine_rows, _pos, lesson_index
    from services.opening_library_service import OPENING_DATABASE

    newest = [g for g in games if g.get("is_analyzed") and game_family.get(g.get("game_id")) in families]
    newest = newest[:GAMES_LOOKED_AT]
    crowd = max((f for f in families.values() if len(f["game_ids"]) >= COMMON_MIN_GAMES),
                key=lambda f: (bool(f.get("lesson_key")), len(f["game_ids"])), default=None)
    crowd_ids = crowd["game_ids"][:COMMON_GAMES_READ] if crowd else []
    wanted = list({g["game_id"] for g in newest} | set(crowd_ids))
    if not wanted:
        return []
    pgns: Dict[str, str] = {}
    async for g in db.games.find({"user_id": user_id, "game_id": {"$in": wanted}},
                                 {"_id": 0, "game_id": 1, "pgn": 1}):
        pgns[g["game_id"]] = g.get("pgn")
    lines = await asyncio.to_thread(lambda: {gid: _opening_line(pgn) for gid, pgn in pgns.items()})
    engine = await _engine_rows(db, [g["game_id"] for g in newest], plies=2 * OPENING_MOVES)
    cut, taken = _cut_for(rating), set(taken)

    found: List[Tuple[float, Dict[str, Any]]] = []
    for back, g in enumerate(newest):
        gid = g["game_id"]
        fam, line = families[game_family[gid]], lines.get(gid) or []
        rows = engine.get(gid) or {}
        colour = fam["player_color"]
        key = (OPENING_DATABASE.get(fam.get("lesson_key") or "") or {}).get("canonical_key")
        index = lesson_index(key) if key else {}
        best: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        for i, (fen, san, _uci) in enumerate(line):
            here = _pos(fen)
            row = rows.get(here)
            if (i < FIRST_PLY or row is None or row.get("is_opponent_move")
                    or fen.split()[1] != colour[0] or int(fen.split()[5]) > OPENING_MOVES
                    or str(row.get("move") or "") != san
                    or here in taken or not _undecided(row)):
                continue
            path = [s for _, s, _ in line[:i]]
            slip = _slip(row, fen, cut, path)
            moment, kind = slip, "one_game"
            if slip:
                follow = line[i + 1][1] if i + 1 < len(line) else None
                slip["answered"] = follow == slip["reply"] if follow and slip["reply"] else None
                worth = (WORTH[slip["type"]] + min(slip["cp"], CP_COUNTED) * PER_CP
                         - (A_PAWN if slip["piece"] == "pawn"
                            and slip["type"] in ("takes", "free", "saved") else 0))
            else:
                prev = line[i - 1]
                known = index.get(_pos(prev[0]))
                left = bool(known) and prev[2] not in known
                moment, kind = _handled(row, fen, path, left), "handled_well"
                if moment is None:
                    continue
                worth = WORTH_HANDLED[moment["type"]]
            moment["when"] = game_date.get(gid)
            score = worth - PER_GAME_BACK * back + (3 if fam.get("lesson_key") else 0)
            if kind not in best or score > best[kind][0]:
                obj = _base(kind, colour, fam, fen, san if kind == "one_game" else None,
                            str(row.get("best_move")) if kind == "one_game" else san,
                            gid, path, moment)
                best[kind] = (score, obj)
        found += best.values()

    shared = _common(crowd, lines, engine, crowd_ids) if crowd else None
    if shared and _pos(shared["fen"]) not in taken:
        found.append((WORTH_COMMON + (3 if crowd.get("lesson_key") else 0), shared))

    found.sort(key=lambda f: -f[0])
    out, seen = [], set()
    for _, obj in found:
        if obj["key"] not in seen:
            seen.add(obj["key"])
            out.append(obj)
    return out


# Enough of a PGN for the opening, clock notes and all; parsing whole games to
# read twelve moves of each would be most of the request.
PGN_CHARS = 3000


def _first_part(pgn: str) -> str:
    head, gap, moves = pgn.replace("\r\n", "\n").partition("\n\n")
    if not gap or len(moves) <= PGN_CHARS:
        return pgn
    return head + gap + moves[:PGN_CHARS].rsplit(" ", 1)[0] + " *"


def _opening_line(pgn: Optional[str]) -> List[Tuple[str, str, str]]:
    """[(fen before, san, uci)] for the opening, from the standard start only."""
    import io
    import chess.pgn
    if not pgn:
        return []
    try:
        game = chess.pgn.read_game(io.StringIO(_first_part(pgn)))
    except Exception:
        return []
    if game is None or game.headers.get("FEN") or str(
            game.headers.get("Variant", "Standard")).lower() not in ("standard", "chess"):
        return []
    board, out = game.board(), []
    for move in game.mainline_moves():
        if board.fullmove_number > OPENING_MOVES + 1:
            break
        out.append((board.fen(), board.san(move), move.uci()))
        board.push(move)
    return out


def _common(fam, lines, engine, game_ids) -> Optional[Dict[str, Any]]:
    """The deepest spot most games of this opening reach, what the opponents
    play there, and the engine's answer to it in the student's own game."""
    from services.opening_coach import _pos, better_fact
    colour = fam["player_color"]
    arrive: Dict[str, List[Tuple[str, int]]] = defaultdict(list)
    for gid in game_ids:
        for i, (fen, _san, _uci) in enumerate(lines.get(gid) or []):
            if COMMON_PLIES[0] <= i <= COMMON_PLIES[1] and fen.split()[1] != colour[0]:
                arrive[_pos(fen)].append((gid, i))
    need = max(COMMON_MIN_GAMES, len(game_ids) * COMMON_SHARE)
    spots = sorted((v for v in arrive.values() if len(v) >= need), key=lambda v: -v[0][1])
    for hits in spots:
        replies = Counter(lines[gid][i][1] for gid, i in hits)
        reply, n = replies.most_common(1)[0]
        if n < 2 or n * 5 < len(hits) * 2:
            continue
        answers: Counter = Counter()
        example = None
        for gid, i in hits:
            line = lines[gid]
            if line[i][1] != reply or i + 1 >= len(line):
                continue
            row = (engine.get(gid) or {}).get(_pos(line[i + 1][0]))
            if (row and row.get("best_move") and not row.get("is_opponent_move")
                    and str(row.get("move") or "") == line[i + 1][1] and _undecided(row)):
                answers[str(row["best_move"])] += 1
                example = example or (gid, i)
        if not example or len(answers) != 1:
            continue  # nothing measured, or the engine was not of one mind
        answer = next(iter(answers))
        gid, i = example
        fen = lines[gid][i + 1][0]
        path = [s for _, s, _ in lines[gid][:i + 1]]
        fact = better_fact(fen, None, answer, path)
        if not fact or fact["type"] not in COMMON_ANSWERS:
            continue
        moment = {"type": "common", "theirs": _theirs(lines[gid][i][0], reply), "share": n / len(hits),
                  "reply": None}
        obj = _base("common_position", colour, fam, fen, None, answer, gid, path, moment)
        obj["games"] = len(hits)
        return obj
    return None
