"""The words of a Watch stop: a model writes them from facts, and checks decide if they are shown.

The model never decides chess. It gets a facts packet built by picker/lines
(which moves, which lines, what each line names and wins, who is better at its
end) and turns it into short sentences. A stop is shown only when every check
passes. A failure goes back to the writer once with the reasons; a second
failure HOLDS the stop, which is then never shown.

Checks, in order (docs/coach_session_engine_scope.md section 3):
  1. every move named is in the facts;                                  (code)
  2. no numbers outside move names;                                     (code)
  3. the first beat is only a question, and it fits whose move it is;   (code)
  4. narrator_claim_verifier.verify_caption(strict_v2=True) per beat
     and on the remember line;                                          (code)
  5. framing: a beat's "you are better" / "they are better" / "level"
     matches that line's facts, and no pattern the facts prove is
     denied ("not really free");                                        (code)
  6. framing, the rest: a second model, not the writer, lists any
     sentence that gets who moves, who wins or loses what, or whether a
     move is good or bad, against the facts.                            (model)
Round 2 (2026-12-03) found the errors 5 and 6 exist for: "it looks like you
win a pawn back" about the opponent's move, and "the knight is not really
free" when the facts said it was.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

import chess

from services.narrator_claim_verifier import verify_caption

WRITER_MODEL = "claude-opus-5-5"
CHECKER_MODEL = "claude-sonnet-5-5"     # a different model from the writer: no shared blind spots
BETTER = 150                            # same bar as the picker's "clearly better"
# Within LEVEL the line is "about level"; between LEVEL and BETTER one side is "a
# little better". 2026-12-08, Mohit on 227b774d move 21: Qf6's line ends about a
# pawn down (-0.93) and was told as "about level" while Nc5's ends near +2. Every
# line within 1.5 pawns was "level": 7 of that game's 12 lines. Half a pawn is the
# usual "equal" band; not yet locked on data.
LEVEL = 50

# (system_prompt, user_text, json_schema, model) -> (answer_dict, cost_usd)
Ask = Callable[[str, str, Dict[str, Any], str], Tuple[Dict[str, Any], Optional[float]]]

SAN_RE = re.compile(r"\b(?:O-O(?:-O)?|[KQRBN][a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?[+#]?"
                    r"|[a-h]x[a-h][1-8](?:=[QRBN])?[+#]?|[a-h][1-8](?:=[QRBN])?[+#]?)")
BOARDS = ["position", "played", "your_level", "your_level_2", "stronger", "trap", "book", "known_trap", "looks_free", "best"]

SYSTEM = """You are a friendly chess coach sitting next to a club player (rated about 600-1500, maybe reading in a second language) while you watch one of their games together, like a streamer. You are given FACTS about one position from the game. Write what you say at this stop.

The point of the stop: either a move cost the viewer, and you show what was played and the stronger move; or a capture looked free but would have lost, and you show why it was not taken. The player should remember the pattern next time.

Hard rules:
- Use ONLY the facts given. Every capture, check, fork, skewer, mate or piece won that you mention must appear in the facts. Never add a threat, plan or reason that is not in the facts.
- Name moves exactly as written in the facts (for example Nc4, Qc2, Na3+). Do not name any other move.
- No numbers except inside move names. Never say how many players play a move. Say "a natural move here is ...", "stronger players look at ..." instead.
- Never mention an engine, a computer, Maia, evaluations or ratings.
- Short sentences. Common words. At most 2 sentences per beat.
- A line that did not happen in the game is told as "if" or "suppose". A line that happened is told as what happened.
- Beat 1 is ONLY a short question to the viewer ("What would you play here?" or, when the opponent is to move, "What would you expect them to play?"). No hint, no description of the position.
- At most 6 beats in total. Do not read lines out move by move: name only the moves that matter (the first move, the key reply, the pattern move) and let the board play the rest.
- The line marked "this is what was played in the game" happened. Every other line did not happen and is told with "if" or "suppose".
- "you" is the viewer (the player whose game this is). Their opponent is "they" / "your opponent". Check who plays each move before you write about it: the side to move plays the first move of every line.
- Say a line is good or bad only as the facts say: "who is better at the end of this line". Use its words: "about level", "a little better" or "better". Never call "a little better" level, and never drop "a little". Never call a move that leaves the other side better a good try.
- Never deny a pattern the facts name. If the facts say a move is a free piece or a fork, never say it is not.
- "remember" is one short rule about the pattern in this position that the viewer can use in other games. In it too, a move that did not happen in the game is told with "would", "if" or "can", never as if it was played. Tie it to what happened here. It may only use the pattern names, pieces, squares and moves in the facts. Never explain why a file, diagonal or square matters unless a fact says so.
- A line that is cut short is only told as far as it goes. Do not guess what happens after it.
- When you say what one side lost in a line, also say what they took back in the same line. Never leave out a recapture.
- Say which move took which piece only as "captures in this line" says. Never give one move a capture another move made.
- Never say "a lot of", "most" or "many" players.
- OPENING stops (the facts have "opening at this position" and a line marked as a main move): name the opening exactly as the facts write it, then show the main move and what was played, and where each line leads, as the facts say. Call it "a main move", never "the usual move" or "the most common move". Never explain an opening's plans, ideas or history: say only what the facts say.
- KNOWN TRAP stops (the facts have "known trap"): name the trap exactly as the facts write it. Say who could set it, which tempting move falls into it, and what the trap line wins, only as the facts say. If it did not happen in the game, tell it with "if" or "suppose".
- Never name an opening or a trap that is not written in the facts.
- MISSED PUNISHMENT (the played line says it did NOT happen and how the other side could have punished it): say the viewer's move was a mistake, show what the opponent could have played, told with "could" or "if", and say they played the move the facts give instead and missed it. Then show the better move. Never tell the punishment as if it happened.
- NO PATTERN NAMED (every line says "none proved"): say only which move was better and who is better at the end of each line, as the facts say. Do not give a reason, a plan or a threat: there is none in the facts.
- MATE wording: about a line where the side that plays its first move is mated later, say that first move "allows mate" (for example "Qxh2 allows mate: Qd8+, Qf6+ and Qf8#"). About a line where the side that plays its first move mates later, say it "forces mate". Use "checkmate" only for a move that is itself mate.
- LOOKS-FREE stops (a line marked "this capture looks free"): beat 1 is ONLY the question why that capture was not played, naming it exactly as written in the facts: "Why didn't you play Qxb2?" or "Why didn't your opponent play Qxb2?". Say it looks free, then play that capture's line and say what goes wrong, only as its facts say (what is taken, check, fork, a trapped piece, a pawn making a queen, mate). Then say what was played in the game instead. When the viewer is the one who did not take it, say it was right not to. Say "mate" only in beats on the capture's board, and in "remember". Never call the capture good or a good try.

For each beat, "board" says which line the board plays while you speak (position = the stop position, no move), and "upto" says how many moves of that line are on the board by the end of the beat (0 = none)."""

SCHEMA = {
    "type": "object",
    "properties": {
        "beats": {"type": "array", "items": {"type": "object", "properties": {
            "say": {"type": "string"},
            "board": {"type": "string", "enum": BOARDS},
            "upto": {"type": "integer"}},
            "required": ["say", "board", "upto"]}},
        "remember": {"type": "string"},
    },
    "required": ["beats", "remember"],
}

CHECKER_SYSTEM = """You check a chess coach's script against the FACTS it was written from. You do not judge style. You list only sentences that are FALSE against the facts in one of these ways:
- WHO: the sentence says the wrong side plays a move, or the wrong side wins or loses a piece. The side to move plays the first move of every line; the sides then alternate. "you" is the viewer, "they" / "your opponent" is the other side.
- VERDICT: the sentence says who is better, or calls a move good, a good try, a mistake or bad, against "who is better at the end of this line" in the facts.
- DENIAL: the sentence denies a pattern the facts name (for example "not really free" when the facts say free piece).
- HAPPENED: the sentence tells a move or line that did not happen in the game as if it did (for example "Rxe7 took the queen" when only the line marked as played in the game happened), or tells the game's own moves as if they had not happened. The "remember" line is checked too.
- NAME: the sentence names an opening or a trap that is not written in the facts, or explains an opening's plans, ideas or history beyond the facts.
- INVENTED: the sentence states a capture, check, fork, skewer, mate, threat or piece won that is not in the facts, or says a move took a piece that "captures in this line" gives to a different move.
If every sentence is consistent with the facts, return an empty list. Do not list a sentence for being vague, incomplete or awkward."""

CHECKER_SCHEMA = {
    "type": "object",
    "properties": {"problems": {"type": "array", "items": {"type": "object", "properties": {
        "where": {"type": "string"}, "sentence": {"type": "string"},
        "kind": {"type": "string", "enum": ["WHO", "VERDICT", "DENIAL", "INVENTED", "HAPPENED", "NAME"]},
        "why": {"type": "string"}}, "required": ["where", "sentence", "kind", "why"]}}},
    "required": ["problems"],
}


def _who(side_is_user: bool) -> str:
    return "you" if side_is_user else "your opponent"


def _verdict(line: Dict[str, Any], mover_is_user: bool) -> str:
    """Who is better at the end of this line, for the viewer: 'level', 'you' or
    'opponent', with '_slight' when the edge is between LEVEL and BETTER."""
    cp = line["cp_at_end_for_mover"]
    if abs(cp) <= LEVEL:
        return "level"
    side = "you" if (cp > 0) == mover_is_user else "opponent"
    return side + "_slight" if abs(cp) <= BETTER else side


VERDICT_WORDS = {"level": "about level", "you": "you are better", "opponent": "your opponent is better",
                 "you_slight": "you are a little better", "opponent_slight": "your opponent is a little better"}


def _describe(line: Dict[str, Any], mover_is_user: bool) -> Dict[str, Any]:
    mover, other = _who(mover_is_user), _who(not mover_is_user)
    named = [f"{e['san']} by {mover if e['by'] == 'mover' else other} is a {' and a '.join(e['motifs'])}"
             for e in line["events"]]
    v = _verdict(line, mover_is_user)
    return {
        "line": " ".join(line["line_san"]),
        "first move played by": mover,
        "named_patterns": named or ["none proved"],
        f"pieces {mover} lose in this line": line["mover_lost"] or ["nothing"],
        f"pieces {other} lose in this line": line["other_lost"] or ["nothing"],
        "captures in this line, in order": [
            f"{c['san']} by {mover if c['by'] == 'mover' else other} takes {'their' if (c['by'] == 'mover') == mover_is_user else 'your'} {c['took']}"
            for c in line.get("captures", [])] or ["none"],
        "ends_in_checkmate": line["ends_in_mate"],
        "who is better at the end of this line": VERDICT_WORDS[v],
    }


def packet(stop: Dict[str, Any]) -> Dict[str, Any]:
    mover_is_user = stop["is_user"]
    p: Dict[str, Any] = {"move_number": stop["move_number"],
                         "side_to_move": f"{_who(mover_is_user)} ({stop['mover']})",
                         "position_fen": stop["fen"]}
    for b in stop["branches"]:
        d = _describe(b, mover_is_user)
        tags = [b["label"]] + b.get("also", [])
        if b.get("takes_back_on"):
            d[f"{b['san']} takes back on {b['takes_back_on']}: {_who(not mover_is_user)} had just taken a piece "
              f"there, so it is a trade, not a piece won. Never call it free or say a piece was won"] = True
        if "played" in tags and b.get("missed"):
            d[f"{b['san']} was played in the game, but the rest of this line did NOT happen: it is how "
              f"{_who(not mover_is_user)} could have punished it. Tell it with 'could' or 'if'"] = True
            if b.get("game_reply_san"):
                d[f"what {_who(not mover_is_user)} really played next in the game"] = (
                    f"{b['game_reply_san']}, which missed this")
        elif "played" in tags:
            d["this is what was played in the game, and the line is the real game"] = True
        if "your_level" in tags or "your_level_2" in tags:
            d["a natural move here for a player at the viewer's level"] = True
        if "stronger" in tags:
            d["the move stronger players usually look at here"] = True
        if "best" in tags:
            d["the best move here (call it the best move or a better move; never say who plays it)"] = True
        if "book" in tags:
            d["a main move here: a move of the named opening lines (call it a main move, never the usual or most common move)"] = True
        if "known_trap" in tags:
            d["this is the known trap's line; it did not happen in the game"] = True
        if "looks_free" in tags:
            d["this capture looks free: it wins material at once, but it was not played in the game. "
              "This line shows why it fails"] = True
            d["named_patterns"] = [n.replace(f"{b['san']} by", f"{b['san']} (looks free) by", 1)
                                   .replace("is a free piece", "wins material at once", 1)
                                   if n.startswith(b["san"] + " by") else n for n in d["named_patterns"]]
        p[f"line starting {b['san']} (board: {b['label']})"] = d
    if (stop.get("opening") or {}).get("name"):
        p["opening at this position"] = stop["opening"]["name"]
    kt = stop.get("known_trap")
    if kt:
        user_side = stop["mover"] if mover_is_user else ("black" if stop["mover"] == "white" else "white")
        setter, victim = _who(kt["setter"] == user_side), _who(kt["victim"] == user_side)
        first = next((b["san"] for b in stop["branches"] if b["label"] == "known_trap"), kt["tempting_san"])
        p["known trap"] = {
            "name": kt["name"], "who sets it": setter, "who can fall into it": victim,
            "the tempting move that falls into it": kt["tempting_san"],
            "what happened in the game": {
                "fell": f"{victim} played {kt['tempting_san']} and fell into it; the game's line is the trap",
                "avoided": f"{victim} did not play {kt['tempting_san']}, so the trap did not happen",
                "not_set": f"{setter} could have set it with {first} but played another move",
            }[kt["kind"]],
        }
    if stop.get("trap"):
        t = stop["trap"]
        d = _describe(t, mover_is_user)
        first = "the move stronger players usually look at" if t.get("after_is_stronger") else "a natural move"
        d["note"] = (f"{t['after_san']} is {first} here. After it, {t['reply_san']} is the natural reply for "
                     f"{_who(not mover_is_user)} at the viewer's level, and it walks into this line. "
                     f"This did not happen in the game.")
        p["trap line (board: trap)"] = d
    return p


def lines_by_board(stop: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out = {b["label"]: b for b in stop["branches"]}
    for b in stop["branches"]:
        for a in b.get("also", []):
            out[a] = b
    if stop.get("trap"):
        out["trap"] = stop["trap"]
    return out


def _moves_in_packet(stop: Dict[str, Any]) -> set:
    ms = set()
    for b in stop["branches"] + ([stop["trap"]] if stop.get("trap") else []):
        ms.update(b["line_san"])
        if b.get("game_reply_san"):
            ms.add(b["game_reply_san"])
    return {m.rstrip("+#") for m in ms}


def _facts_for(stop: Dict[str, Any], board_key: str, user_color: str) -> Dict[str, Any]:
    lines = lines_by_board(stop)
    if board_key == "stronger" and "stronger" not in lines:
        board_key = "best"
    br = lines.get(board_key) or lines.get("played")
    strong = (lines.get("stronger") or lines.get("best") or lines.get("book")
              or (lines.get("played") if br is lines.get("looks_free") else None) or br)
    facts = {"fen_before": stop["fen"], "move_san": br["line_san"][0], "pv_after_played": br["line_san"][1:],
             "best_move_san": strong["line_san"][0], "pv_after_best": strong["line_san"][1:],
             "is_user_move": stop["is_user"], "user_color": user_color}
    t = mate_transition(stop["fen"], br["line_san"], strong["line_san"])
    if t:
        facts["mate_threat_evidence"] = {"transition": t}
    return facts


def _mated(fen: str, sans: List[str]) -> Optional[bool]:
    """Replay a line: True if the side to move at the start ends up mated, False if it mates, None if no mate."""
    b = chess.Board(fen)
    mover = b.turn
    for san in sans:
        try:
            b.push_san(san)
        except ValueError:
            return None
    if not b.is_checkmate():
        return None
    return b.turn == mover


def mate_transition(fen: str, line: List[str], best_line: List[str]) -> Optional[str]:
    """The mate transition of a line's first move, by the rules narrator_claim_verifier re-checks
    (exact checkmates on the board only, no evaluations)."""
    if not line:
        return None
    first = chess.Board(fen)
    try:
        first.push_san(line[0])
    except ValueError:
        return None
    if first.is_checkmate():
        return "delivered"
    played, best_ = _mated(fen, line), _mated(fen, best_line)
    if played is True:
        return "already_lost" if best_ is True else "allowed"
    if played is False:
        return "preserved"
    if best_ is False:
        return "missed"
    if best_ is True:
        return "already_lost"
    return None


_YOU_BETTER = re.compile(r"\byou(?:'re| are| were| come out| came out| end up| ended up| stay| stayed| keep| kept"
                         r"| remain| remained| stand)(?: \w+){0,2} better\b|\b(?:left|leaves|keeps|kept) you better\b"
                         r"|\b(?:they|your opponent)(?: \w+)? (?:end up|ended up|are|were|is|was) worse\b", re.I)
_OPP_BETTER = re.compile(r"\b(?:they|your opponent)(?:'re| are| is| were| was| come out| comes out| came out"
                         r"| end up| ends up| ended up| stay| stays| stayed| remain| remains)(?: \w+){0,2} better\b"
                         r"|\b(?:left|leaves|keeps|kept) (?:them|your opponent) better\b"
                         r"|\byou(?: \w+)? (?:end up|ended up|are|were) worse\b", re.I)
_SLIGHT = re.compile(r"\b(?:a little|slightly|a bit|a small edge)\b", re.I)
_LEVEL = re.compile(r"\babout level\b|\b(?:stays|stayed|is|was|ends|ended|game is|it's) level\b|\bequal\b", re.I)
_DENIAL = re.compile(r"\b(?:not|isn't|wasn't|is not|was not)(?: really| quite| actually)? (?:a )?"
                     r"(free|fork|skewer|mate)\b", re.I)


def framing_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Check 5: verdict words against each beat's own line, and no denied pattern."""
    problems: List[Dict[str, Any]] = []
    lines = lines_by_board(stop)
    for i, beat in enumerate(ans.get("beats", [])):
        line = lines.get(beat["board"])
        text = beat["say"]
        if line is not None:
            truth = _verdict(line, stop["is_user"])
            side, slight = truth.replace("_slight", ""), truth.endswith("_slight")
            said = {k for k, rx in (("you", _YOU_BETTER), ("opponent", _OPP_BETTER), ("level", _LEVEL))
                    if rx.search(text)}
            wrong = sorted(said - {side})
            # The size of the edge too: "a little better" only for a small edge, and a
            # small edge is never told as plain "better".
            if said & {"you", "opponent"} and not wrong and bool(_SLIGHT.search(text)) != slight:
                wrong = ["how much"]
            if wrong:
                problems.append({"beat": i, "check": "verdict_mismatch",
                                 "detail": f"says {', '.join(wrong)} better/level; the facts say {VERDICT_WORDS[truth]}"})
        for m in _DENIAL.finditer(text):
            if "looks_free" in stop.get("kinds", []) and m.group(1).lower() == "free":
                continue          # a looks-free stop exists to say the capture is not free
            problems.append({"beat": i, "check": "denied_pattern", "detail": m.group(0)})
    return problems


_SQUARE_WORD = re.compile(r"\b(?:on|to|at|from|onto)\s+$", re.I)
# "your d5 pawn": a square used to name the piece on it (2026-12-08, 227b774d
# 15...Qxe7 was held for "d5" while Nxd5, in the facts, lands there).
_PIECE_AFTER = re.compile(r"^\s+(?:pawn|knight|bishop|rook|queen|king)s?\b", re.I)


def _names_a_square(text: str, m: "re.Match", landed: set) -> bool:
    """The token is a square a move in the facts lands on, used as a square: "the pawn on h2", "your h2 pawn"."""
    return m.group(0) in landed and bool(_SQUARE_WORD.search(text[:m.start()]) or _PIECE_AFTER.search(text[m.end():]))


_NAME_RE = re.compile(r"\b((?:[A-Z][\w'\-]*\s+){0,4}(?:Defen[cs]e|Opening|Gambit|Game|Attack|Trap|System|Variation"
                      r"|Countergambit|Mate))\b")


def _names_in_facts(stop: Dict[str, Any]) -> List[str]:
    op = stop.get("opening") or {}
    names = [op.get("name"), (stop.get("known_trap") or {}).get("name")]
    return [n.lower().replace("defence", "defense") for n in names if n]


def name_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """An opening or trap name in the words must be (part of) a name in the facts."""
    facts = _names_in_facts(stop)
    texts = [(i, b["say"]) for i, b in enumerate(ans.get("beats", []))] + [("remember", ans.get("remember", ""))]
    out = []
    for where, text in texts:
        for m in _NAME_RE.finditer(text):
            phrase = re.sub(r"^(?:The|This|A|An|In|Your|Their)\s+", "", m.group(1).strip()).lower()
            phrase = phrase.replace("defence", "defense")
            if phrase in ("trap", "mate", "game", "opening", "attack", "system", "variation", "gambit", "defense"):
                continue          # the bare word, no name
            if not any(phrase in f or f in phrase for f in facts):
                out.append({"beat": where, "check": "name_not_in_facts", "detail": m.group(1)})
    return out


def _settle(ans: Dict[str, Any]) -> Dict[str, Any]:
    """A beat on a line with no moves shown is the stop position: name it so.
    (2026-12-04, 211df4c9: the opening question came on board looks_free, upto 0.)"""
    for b in ans.get("beats") or []:
        if b.get("board") != "position" and int(b.get("upto") or 0) == 0:
            b["board"] = "position"
    return ans


def code_checks(ans: Dict[str, Any], stop: Dict[str, Any], user_color: str) -> List[Dict[str, Any]]:
    """Checks 1-5."""
    problems: List[Dict[str, Any]] = []
    allowed = _moves_in_packet(stop)
    landed = {re.findall(r"[a-h][1-8]", m)[-1] for m in allowed if re.findall(r"[a-h][1-8]", m)}
    beats = ans.get("beats", [])
    for i, beat in enumerate(beats):
        for m in SAN_RE.finditer(beat["say"]):
            tok = m.group(0)
            if tok.rstrip("+#") in allowed:
                continue
            if _names_a_square(beat["say"], m, landed):
                continue          # "the pawn on h2" / "your h2 pawn": a square a move in the facts lands on
            problems.append({"beat": i, "check": "move_not_in_facts", "detail": tok})
        if beat["board"] != "position":
            try:
                v = verify_caption(beat["say"], _facts_for(stop, beat["board"], user_color), strict_v2=True)
            except Exception as e:  # noqa: BLE001 - a verifier crash is a failed check, never a pass
                v = [{"check": "verifier_error", "detail": repr(e)[:200]}]
            problems += [{"beat": i, **x} for x in v]
        if re.search(r"\d", SAN_RE.sub("", beat["say"])):
            problems.append({"beat": i, "check": "number", "detail": beat["say"]})
    if not beats:
        problems.append({"beat": 0, "check": "no_beats", "detail": ""})
    else:
        q = beats[0]["say"]
        if beats[0]["board"] != "position":
            problems.append({"beat": 0, "check": "first_beat_not_question", "detail": q})
        if not stop["is_user"] and re.search(r"would you play|what do you play|your move", q, re.I):
            problems.append({"beat": 0, "check": "wrong_side_question",
                             "detail": "It is your opponent's move here: ask what you would expect them to play."})
    rem = ans.get("remember", "")
    for m in SAN_RE.finditer(rem):
        tok = m.group(0)
        if tok.rstrip("+#") not in allowed and not _names_a_square(rem, m, landed):
            problems.append({"beat": "remember", "check": "move_not_in_facts", "detail": tok})
    if re.search(r"\d", SAN_RE.sub("", rem)):
        problems.append({"beat": "remember", "check": "number", "detail": rem})
    try:
        # On a looks-free stop the remember line is about the capture, so it is checked on that line.
        rem_board = "looks_free" if "looks_free" in stop.get("kinds", []) else "stronger"
        v = verify_caption(rem, _facts_for(stop, rem_board, user_color), strict_v2=True)
    except Exception as e:  # noqa: BLE001
        v = [{"check": "verifier_error", "detail": repr(e)[:200]}]
    problems += [{"beat": "remember", **x} for x in v]
    problems += framing_problems(ans, stop)
    problems += name_problems(ans, stop)
    return problems


def model_check(ans: Dict[str, Any], facts: Dict[str, Any], ask: Ask, model: str = CHECKER_MODEL
                ) -> Tuple[List[Dict[str, Any]], Optional[float]]:
    """Check 6: a second model lists sentences that are false against the facts."""
    script = {"beats": [{"where": f"beat {i}", "board": b["board"], "say": b["say"]}
                        for i, b in enumerate(ans.get("beats", []))],
              "remember": ans.get("remember", "")}
    text = "FACTS:\n" + json.dumps(facts, indent=1) + "\n\nSCRIPT:\n" + json.dumps(script, indent=1)
    out, cost = ask(CHECKER_SYSTEM, text, CHECKER_SCHEMA, model)
    return [{"beat": p.get("where"), "check": f"checker_{p.get('kind', '').lower()}",
             "detail": f"{p.get('sentence')} — {p.get('why')}"} for p in out.get("problems") or []], cost


def write_stop(stop: Dict[str, Any], user_color: str, ask: Ask, *, model: str = WRITER_MODEL,
               checker_model: Optional[str] = CHECKER_MODEL) -> Dict[str, Any]:
    """Write one stop's script and check it. Returns the script, its status and what the checks found."""
    facts = packet(stop)
    text = "FACTS:\n" + json.dumps(facts, indent=1)
    cost = 0.0

    def run(prompt: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        nonlocal cost
        ans, c = ask(SYSTEM, prompt, SCHEMA, model)
        ans = _settle(ans)
        cost += c or 0
        probs = code_checks(ans, stop, user_color)
        if not probs and checker_model:
            more, c2 = model_check(ans, facts, ask, checker_model)
            cost += c2 or 0
            probs += more
        return ans, probs

    ans, first = run(text)
    probs = first
    if first:
        ans, probs = run(text + "\n\nYour last answer failed these checks; fix them and keep everything else:\n"
                         + json.dumps(first))
    return {"packet": facts, "script": ans, "first_problems": first, "problems": probs,
            "status": "held" if probs else "passed", "cost_usd": round(cost, 4),
            "writer_model": model, "checker_model": checker_model}
