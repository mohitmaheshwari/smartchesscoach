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
     denied ("not really free"); a move is called a mistake only with a
     reason the board proves, and a beat says that reason;              (code)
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
from services.watch_session.lines import cost_reasons
from services.watch_session.purpose import line_purposes_san

# 2026-12-09 Mohit chose gpt-6-luna after a five-round trial on 22 stops (8 games): with STYLE below
# it passed 22/22 on the same code checks and checker, at about a twentieth of Opus's cost. Opus
# stays usable by passing model= (it gets SYSTEM alone, as before).
WRITER_MODEL = "gpt-6-luna"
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

The point of the stop: either a move cost the side that played it (the viewer or their opponent), and you show what was played and the stronger move; or a capture looked free but would have lost, and you show why it was not taken. The player should remember the pattern next time.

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
- MISTAKE: call a move a mistake, a blunder, an error or a bad move only when the fact "why ... cost something" gives a reason, and say that reason in the same beat or the next one. When that fact says no reason is proved, say only which move was stronger. Who is better at the end is never the reason.
- MISSED PUNISHMENT (the played line says the rest of it did NOT happen and how the other side could have punished it): show what the other side could have played, told with "could" or "if". Say that side missed it only when the facts say the move they really played missed it; otherwise never say anybody missed anything. Then show the better move. Never tell the punishment as if it happened.
- OPPONENT'S COSTLY MOVE (the side to move is your opponent): the stop is about their move, and the lesson is still for the viewer. Say what your opponent played and the stronger move they had. If the played line happened in the game, say how you took the chance, as the facts say. If it is a missed punishment, say how you could have punished it, and the move the facts say you really played. The "remember" line uses the "When they ..." shape.
- WHY A MOVE IS PLAYED: "why moves in this line are played" gives the reason for some moves, proved on the board. Every move you name that has a reason there gets its reason in the same sentence, in simple words and only as written (for example "Your opponent answers a6, getting ready to push the pawn to b5, where it would attack your bishop on c4." / "Then you play Be2, moving your bishop away before the pawn comes to b5 and hits it."). Say a next move a reason looks ahead to only as it is written there: a piece going to a square, never as a move name. A move with no reason there gets none: never invent a plan, threat or reason for it. These reasons are for the beats: "remember" never repeats a reason of a move by the other side.
- NO PATTERN NAMED (every line says "none proved" for named patterns): say which move was better and who is better at the end of each line, and the reasons from "why moves in this line are played", as the facts say. Give no other reason, plan or threat.
- MATE wording: about a line where the side that plays its first move is mated later, say that first move "allows mate" (for example "Qxh2 allows mate: Qd8+, Qf6+ and Qf8#"). About a line where the side that plays its first move mates later, say it "forces mate". Use "checkmate" only for a move that is itself mate.
- LOOKS-FREE stops (a line marked "this capture looks free" or "this capture looks like a fair trade"): beat 1 is ONLY the question why that capture was not played, naming it exactly as written in the facts: "Why didn't you play Qxb2?" or "Why didn't your opponent play Qxb2?". Say it looks free, or that it looks like a fair trade, exactly as its facts say, then play that capture's line and say what goes wrong, only as its facts say (what is taken, check, fork, a trapped piece, a pawn making a queen, mate). When the facts say a move traps a piece, say which piece is trapped and that it has no safe square. Then say what was played in the game instead. When the viewer is the one who did not take it, say it was right not to. Say "mate" only in beats on the capture's board, and in "remember". Never call the capture good or a good try.
- THEIR MISTAKE stops (the facts have "your opponent's last move"): their last move gave the viewer a chance, and the viewer did not take it. The lesson is to look at what their last move allows. Beat 1 is ONLY "What would you play here?" (it is replaced by a fixed question). In the next beat say their last move gave you a chance, naming it only as the facts word it (their piece and the square, never as a move name), and show the best move and what it does. Then say what you played instead. The "remember" line uses the "When they ..." shape about their kind of move.
- GOOD MOVE stops (the facts say "this was a good move"): the viewer played well here, and the lesson is what they got right. Beat 1 is ONLY "What would you play here?". Then say what you played and that it was a good move. Then show the natural move at your level with "suppose" or "if", and what goes wrong after it, only as the fact "why ... would cost something" says. Never call the move played a mistake, and never say a stronger move was missed. If the facts have "your opponent's last move", say their last move gave you a chance and you took it, naming it only as the facts word it. The "remember" line praises the habit: "Before you <kind of move>, <check this>: here you <what you did right, in a few words>."
- WHAT THIS STUDENT IS WORKING ON (the facts have a "student" section): it names the one difficulty this student is already working on, and the rule they are practising. It tells you which idea to put first; it is never a chess claim about this position. If a line in these facts shows that same difficulty, say in one short sentence that this is the thing they are working on, and let their rule guide what the "remember" line asks them to check. If these facts do not show it, ignore the whole section and say nothing about it: never force the link. Never say how often they do it or in how many games, never say "you always" or "you often", and never say the difficulty happened in this game unless a line in these facts shows it. Never put it in beat 1.

For each beat, "board" says which line the board plays while you speak (position = the stop position, no move), and "upto" says how many moves of that line are on the board by the end of the beat (0 = none)."""

# Added to SYSTEM for a non-Claude writer. Built over five rounds on gpt-6-luna (2026-12-08/09).
# Every rule is tied to what the facts say: rules that were not ("say what a fork attacks", "call
# a mistake plainly") made it invent a queen and call a level line a mistake.
STYLE = """

STYLE RULES. These are as strict as the hard rules above. Read every beat against them before you answer.

1. You are teaching one idea, not reporting a game. Each stop has ONE lesson: the thing the viewer should look for next time. Decide that lesson first, from the facts, before you write anything. Every beat must lead to it.

2. Full, natural sentences, the way a coach talks. Every sentence has a person doing something.
   Write: "You played Qf6." "Your opponent answered Ng3." "Your knight takes their pawn."
   Never: "Qf6 was played." "If Nc5, then..." "bxc3 by you." "Then X." (no subject)
   Never start a sentence with a move name followed by a colon.

3. At most TWO moves named in one sentence. Never chain captures like "X takes, Y takes, Z takes". When a line has more moves, name the first move and the one that matters, then sum up the rest in plain words: "the knights come off", "after the trades", "a little later Nxe4 takes your pawn".

4. When you name a pattern, show it, but ONLY with pieces the facts name. If the facts say which pieces a fork attacks, say them: "Nd6+ is check, and it is a fork: your knight attacks their king and their rook at the same time." If the facts only say "fork" without the pieces, write "it is a fork" and say nothing more about what it hits. Never guess the pieces. If the facts say a piece is free, say which piece is free, as the facts name it.

5. Only when ONE line both shows a side losing more material AND ends with that same side better, add "Even so, at the end of this line ..." to that line's beat. Never use "even so" to join two different lines. Never say one side is better and then, in the same beat, that the other side is better.

6. "remember" is a HABIT for the VIEWER, not a summary. It must have this shape:
   "Before you <kind of move>, <check this>: here <what happened, in a few words>."
   or, when the move in question was the OPPONENT'S:
   "When they <kind of move>, look for <what you can do>: here <what happened, in a few words>."
   Example shapes: "Before you put a piece in front of their pawns, check if a pawn can just take it: here exd5 could have taken your bishop." / "When their rook leaves the back row, look for your checks: here Rd8+ would have won."
   <check this> must name ONE concrete thing the viewer can look at on the board, and it must come from the facts: a piece that can take (as in "if a pawn can just take it"), a piece left without a guard, a check, or the pieces each side gives up. Never write a check that points at nothing, such as "check who is better after the reply", "think about the position", "be careful", "look at the whole board" or "calculate first". If the lesson is about trades, the check is counting them: "Before you start a trade, count the pieces each side gives up: here you gave a rook for a bishop and a pawn."
   Never write "Before you ..." about a move the opponent would play. It must NOT replay the line move by move. It must not start with "Remember". It names at most two moves.
   When the facts give "the habit to teach here", the remember line teaches exactly that habit with the move it names, in simple words; never a different habit. When they say no habit is proved, follow what that fact says.

7. Call a move a mistake ONLY when the fact "why ... cost something" gives a reason, and give that reason in the same beat or the next one: "That was a mistake, because their bishop takes your rook." When that fact says no reason is proved, never call it a mistake or bad: say only that the other move was stronger, using the facts' words for who is better at the end.

8. The stronger move gets its own beat that says what it DOES (takes a piece, gives check, forks, keeps a piece safe), as the facts say, and then who is better at the end.

9. Simple words only. No semicolons. No "this punishment", "the listed moves", "the facts", "the line shows". Never mention the facts, the lines or the board data. Talk about the game.

10. Before you answer, read each sentence aloud in your head as if to a ten-year-old. If it sounds like a list of moves or like a report, rewrite it.

11. A line that did NOT happen in the game ALWAYS opens with "Suppose" or "If", and every later sentence about that line keeps "would" or "then": "Suppose you play Rxb7. Then Qe8# would be checkmate." This rule beats rule 2. Never tell a line that did not happen in the plain past or present as if it was played. Only the line marked as played in the game is told as what happened.

12. Every line that has captures gets one sentence that says what each side gives up, taken ONLY from that line's lists of pieces each side loses. Write it as a trade: "You give a rook, and you get a bishop and a pawn back." When both lists hold the same pieces, say "the trades come out even". When one list is empty, say only what the other side loses: "Your opponent loses a rook and gets nothing back.", or, when it is the player who loses it, "You lose a rook and get nothing back." Only the side that gives a piece can get nothing back: never say it of the side that took it. Never count pieces that are not in those lists, and never add up pawn values or points. A line with no captures gets no such sentence. A line that ends in checkmate gets no such sentence: the mate is the story. When a line gives up more pieces than it gets back and still ends better for that side, the trade sentence is followed by rule 5's "Even so, at the end of this line ...". This sentence is the summing-up rule 3 asks for, so the captures themselves need not be named one by one.

13. Mate that is ALLOWED. When the facts say a move allows mate, every beat that names the mating move, and the remember line if it names it, must say in that SAME beat that the first move allows mate: "Suppose you play Kh1. Then Rf1# would be checkmate, so Kh1 allows mate." Never put the checkmate move in a beat of its own without the words "allows mate". Keep a mate line to at most two beats.
"""


def writer_system(model: str) -> str:
    """The writer's system prompt: Claude writers keep SYSTEM alone; others get STYLE on top."""
    return SYSTEM if model.startswith("claude") else SYSTEM + STYLE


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
- VERDICT: the sentence says who is better, or calls a move good, a good try, a mistake or bad, against "who is better at the end of this line" in the facts. A move may be called a mistake when the fact "why ... cost something" gives a reason, however its line ends; never when that fact says no reason is proved.
- DENIAL: the sentence denies a pattern the facts name (for example "not really free" when the facts say free piece).
- HAPPENED: the sentence tells a move or line that did not happen in the game as if it did (for example "Rxe7 took the queen" when only the line marked as played in the game happened), or tells the game's own moves as if they had not happened. The "remember" line is checked too.
- NAME: the sentence names an opening or a trap that is not written in the facts, or explains an opening's plans, ideas or history beyond the facts.
- INVENTED: the sentence states a capture, check, fork, skewer, mate, threat, plan, reason or piece won that is not in the facts, or says a move took a piece that "captures in this line" gives to a different move. A reason written in "why moves in this line are played" for that move is in the facts.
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


def _why_rows(fen: Optional[str], line: Dict[str, Any], mover_is_user: bool) -> List[str]:
    """Why each move of the line is played, proved on the board (scope section 15)."""
    if not fen:
        return []
    start = chess.Board(fen)
    side = start.turn
    user = side if mover_is_user else not side
    out = []
    for i, (san, p) in enumerate(zip(line["line_san"], line_purposes_san(fen, line["line_san"], user))):
        # A mate threat is not handed to the writer: the mate check (narrator_claim_verifier)
        # holds any mate word a line's own mate does not back. The move card says it.
        # An outpost only on the line's first move: the claim verifier backs "no pawn can
        # chase" only for the first moves it is given (narrator_claim_verifier._check_outpost).
        if p and p["kind"] == "outpost" and i > 0:
            continue
        if p and p["kind"] != "threatens_mate":
            text = _PIECE_ON.sub(lambda m: _keep_square(m, start, user), p["text"])
            out.append(f"{san} by {_who((i % 2 == 0) == mover_is_user)}: {text}")
    return out


_PIECE_ON = re.compile(r"(your|their) (pawn|knight|bishop|rook|queen|king) on ([a-h][1-8])")
_TYPE = {"pawn": chess.PAWN, "knight": chess.KNIGHT, "bishop": chess.BISHOP, "rook": chess.ROOK,
         "queen": chess.QUEEN, "king": chess.KING}


def _keep_square(m: "re.Match", start: chess.Board, user: chess.Color) -> str:
    """"their bishop on b2" keeps its square only when that piece stands there at the stop:
    the square checks read the stop position, and the piece may get there only in the line."""
    color = user if m.group(1) == "your" else not user
    if start.piece_at(chess.parse_square(m.group(3))) == chess.Piece(_TYPE[m.group(2)], color):
        return m.group(0)
    return f"{m.group(1)} {m.group(2)}"


_SQ = re.compile(r"\b[a-h][1-8]\b")


def _why_squares(stop: Dict[str, Any]) -> set:
    """Squares the reasons name ("your bishop on c4", "to b5"): words may name them as squares."""
    out = set()
    for b in stop.get("branches") or []:
        for row in _why_rows(stop.get("fen"), b, stop["is_user"]):
            out.update(_SQ.findall(row.split(": ", 1)[1]))
    return out


def _follow_ups(fen: Optional[str], line: Dict[str, Any], mover_is_user: bool) -> List[str]:
    """Next moves a reason looks ahead to (said as a piece going to a square)."""
    if not fen:
        return []
    side = chess.Board(fen).turn
    user = side if mover_is_user else not side
    return [p["follow_up"] for p in line_purposes_san(fen, line["line_san"], user) if p and p.get("follow_up")]


def material_is_not_the_result(line: Dict[str, Any], mover_is_user: bool) -> Optional[str]:
    """A fact for a line whose material count points the other way from the engine.

    S01 move 11 (Mohit, 18 Dec): the line Nxe5 Nh5 g3 Re8 Nc4 Nxf4 gxf4 stops with White
    a pawn up on the count, and the writer said White came out ahead -- while the engine
    scores the end -1.25 for White (in the full line Black takes the pawn back, Qh4 and
    Qxf4). The lists of pieces lost are true, but they are not the result, and nothing
    in the facts said so. Returns None when count and engine agree."""
    mat, cp = line.get("material_for_mover"), line.get("cp_at_end_for_mover")
    if not isinstance(mat, (int, float)) or not isinstance(cp, (int, float)) or mat == 0 or abs(cp) <= LEVEL:
        return None
    if (mat > 0) == (cp > 0):
        return None
    ahead_is_user = (mat > 0) == mover_is_user
    ahead, better = _who(ahead_is_user), _who(not ahead_is_user)
    has, is_ = ("have", "are") if ahead_is_user else ("has", "is")
    better_is = "is" if ahead_is_user else "are"
    return (f"the pieces lost in this line are not the result: {ahead} {has} more material when the line "
            f"stops, but {better} {better_is} the one who is better. Never say {ahead} {is_} ahead or "
            f"{'win' if ahead_is_user else 'wins'} material here, and give no reason why {better} "
            f"{better_is} better unless another fact proves it")


def _describe(line: Dict[str, Any], mover_is_user: bool, fen: Optional[str] = None) -> Dict[str, Any]:
    mover, other = _who(mover_is_user), _who(not mover_is_user)
    named = []
    for e in line["events"]:
        by = mover if e["by"] == "mover" else other
        rest = [m for m in e["motifs"] if m != "trapped piece"]
        if rest:
            named.append(f"{e['san']} by {by} is a {' and a '.join(rest)}")
        # The trapped piece belongs to the side that did NOT play the move.
        owner = "their" if (e["by"] == "mover") == mover_is_user else "your"
        for t in e.get("trapped") or []:
            named.append(f"{e['san']} by {by} traps {owner} {t['piece']} on {t['square']}: "
                         f"it is attacked and has no safe square")
    v = _verdict(line, mover_is_user)
    why = _why_rows(fen, line, mover_is_user)
    return {
        "line": " ".join(line["line_san"]),
        "first move played by": mover,
        "named_patterns": named or ["none proved"],
        "why moves in this line are played": why or ["none proved"],
        f"pieces {mover} lose in this line": line["mover_lost"] or ["nothing"],
        f"pieces {other} lose in this line": line["other_lost"] or ["nothing"],
        "captures in this line, in order": [
            f"{c['san']} by {mover if c['by'] == 'mover' else other} takes {'their' if (c['by'] == 'mover') == mover_is_user else 'your'} {c['took']}"
            for c in line.get("captures", [])] or ["none"],
        "ends_in_checkmate": line["ends_in_mate"],
        "who is better at the end of this line": VERDICT_WORDS[v],
        **({"material is not the result": gap} if (gap := material_is_not_the_result(line, mover_is_user)) else {}),
    }


# The student section of the facts (2026-12-09). Watch is meant to be the same coach
# as the rest of the product, so the writer is told which difficulty this student is
# already working on and may put that idea first when a line in the facts shows it.
# Two strings only, both already written FOR the student elsewhere (the habit's label
# and its rule, services/coach_plan_service.RULES). Deliberately NOT the counts the
# file also holds ("times", "in_games", "of_games"): a number in a beat fails the
# "no numbers" code check, and published text here carries no numbers anyway.
# The section goes into the same packet the checker is given (write_stop passes
# `facts` to model_check), so a sentence that repeats it is checkable, not invented.
STUDENT_MAX = 200


def _plain_line(text: Any) -> Optional[str]:
    """One short line of ordinary English, or None.

    Text that could trip a code check is dropped whole rather than cleaned: a digit
    fails the "number" check and a move-shaped token fails "move_not_in_facts", so a
    label or rule carrying either would hold the stop for a reason that has nothing
    to do with the chess on the board.
    """
    t = " ".join(str(text or "").split())
    if not t or len(t) > STUDENT_MAX or re.search(r"\d", t) or SAN_RE.search(t):
        return None
    return t


def student_facts(student: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The student slice of the facts, from player_coach_file.student_read, or None.

    None whenever there is nothing safe to say, so a stop for a student with no
    habit on file is written exactly as it was before this section existed.
    """
    habit = (student or {}).get("habit") or {}
    label = _plain_line(habit.get("label"))
    if not label:
        return None
    out = {"the difficulty this student is working on": label}
    rule = _plain_line(habit.get("rule"))
    if rule:
        out["the rule they are practising"] = rule
    return out


def _shared(a: List[str], b: List[str]) -> int:
    """How many moves two lines share from the start."""
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x.rstrip("+#") != y.rstrip("+#")), min(len(a), len(b)))


def _punishment_facts(b: Dict[str, Any], mover_is_user: bool) -> Dict[str, Any]:
    """A played line that did not happen, beside what the game really did (scope section 19).
    Rows saved before section 19 hold only game_reply_san, the game's next move."""
    mover, other, line = _who(mover_is_user), _who(not mover_is_user), b["line_san"]
    reply = b.get("game_reply_san")
    game = b.get("game_line_san") or ([b["san"], reply] if reply else [b["san"]])
    n = _shared(game, line)                           # the game and the line part at move n
    out: Dict[str, Any] = {}
    if n <= 1:
        out[f"{b['san']} was played in the game, but the rest of this line did NOT happen: it is how "
            f"{other} could have punished it. Tell it with 'could' or 'if'"] = True
    else:
        out[f"the game followed this line as far as {' '.join(line[:n])}. The rest of this line did NOT happen: "
            f"tell it with 'could' or 'if'"] = True
    if not reply:
        return out
    if n == len(game) or n % 2 == 0:                  # the other side never left the line first
        out[f"what {other} really played next in the game"] = (
            f"{game[1]}, which is the move of this line, so {other} did start to punish {b['san']}: "
            f"never say anything was missed")
        if n < len(game):
            out[f"what {mover} then played in the game instead of {line[n]}"] = game[n]
        return out
    where = "next" if n <= 1 else f"after {line[n - 1]}"
    from services.watch_session.false_claims import chance_not_proved
    out[f"what {other} really played {where} in the game"] = reply + (
        f". {line[n]} was stronger: say only that, never that a chance was missed, because this line "
        f"wins nothing that can be shown"
        if b.get("game_reply_missed", True) and n < len(line) and chance_not_proved(b) else
        ", which missed this" if b.get("game_reply_missed", True) else
        ". It is not proved that it missed anything: never say it did")
    return out


def _bad_and_better(stop: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """The line of the move this stop says costs something, and the line of the better move."""
    lines = lines_by_board(stop)
    played = lines.get("played")
    if "looks_free" in lines:
        return lines["looks_free"], played
    if "good_find" in (stop.get("kinds") or []) and "your_level" in lines:
        return lines["your_level"], played            # the natural move costs; the move played is the good one
    if "known_trap" in lines:                         # the trap's line: the victim's move, or not a better one
        return (lines["known_trap"], played) if stop["known_trap"]["kind"] == "avoided" else (played, None)
    return played, lines.get("stronger") or lines.get("best") or lines.get("book")


def _reasons(stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    bad, better = _bad_and_better(stop)
    return cost_reasons(bad, better, _who(stop["is_user"]), _who(not stop["is_user"])) if bad else []


_MISTAKE = re.compile(r"\b(?:mistake\w*|blunder\w*|errors?|(?:bad|wrong) moves?)\b", re.I)
_NOT_ONE = re.compile(r"(?:\bno|(?:\bnot|n['\u2019]t|\bnever)(?: really| quite| actually)?(?: an?)?)\s+$", re.I)


def mistake_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A move is called a mistake only with a proved reason, and a beat gives that reason."""
    beats = ans.get("beats", [])
    texts = [(i, b["say"]) for i, b in enumerate(beats)] + [("remember", ans.get("remember", ""))]
    called = [(where, m.group(0)) for where, text in texts for m in _MISTAKE.finditer(text)
              if not _NOT_ONE.search(text[:m.start()])]
    if not called:
        return []
    reasons = _reasons(stop)
    if not reasons:
        return [{"beat": where, "check": "mistake_without_reason",
                 "detail": f"says {word!r}; no reason is proved, so say only which move was stronger"}
                for where, word in called]
    moves = {m for r in reasons for m in r["moves"]}
    words = re.compile(r"\b(?:" + "|".join(w for r in reasons for w in r["words"]) + r")s?\b", re.I)
    for b in beats:
        if moves & {m.group(0).rstrip("+#") for m in SAN_RE.finditer(b["say"])} or words.search(b["say"]):
            return []
    return [{"beat": called[0][0], "check": "mistake_reason_not_said",
             "detail": "say why: " + "; or ".join(r["why"] for r in reasons)}]


def packet(stop: Dict[str, Any], *, student: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    mover_is_user = stop["is_user"]
    p: Dict[str, Any] = {"move_number": stop["move_number"],
                         "side_to_move": f"{_who(mover_is_user)} ({stop['mover']})",
                         "position_fen": stop["fen"]}
    for b in stop["branches"]:
        d = _describe(b, mover_is_user, stop["fen"])
        tags = [b["label"]] + b.get("also", [])
        if b.get("takes_back_on"):
            d[f"{b['san']} takes back on {b['takes_back_on']}: {_who(not mover_is_user)} had just taken a piece "
              f"there, so it is a trade, not a piece won. Never call it free or say a piece was won"] = True
        if "played" in tags and b.get("missed"):
            d.update(_punishment_facts(b, mover_is_user))
        elif "played" in tags:
            d["this is what was played in the game, and the line is the real game"] = True
            if "good_find" in (stop.get("kinds") or []):
                d["this was a good move: the viewer found it, and the natural move at their level fails here"] = True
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
            # 9.10 (2026-12-09): any capture that loses nothing on the exchange, so an even
            # trade is told as a trade, never as free (capture_gain is in centipawns;
            # stops made before 9.10 have none and all won material at once).
            gain = stop.get("capture_gain")
            if gain is None or gain >= 100:
                d["this capture looks free: it wins material at once, but it was not played in the game. "
                  "This line shows why it fails"] = True
                d["named_patterns"] = [n.replace(f"{b['san']} by", f"{b['san']} (looks free) by", 1)
                                       .replace("is a free piece", "wins material at once", 1)
                                       if n.startswith(b["san"] + " by") else n for n in d["named_patterns"]]
            else:
                d["this capture looks like a fair trade: on the board it loses nothing at once, but it was "
                  "not played in the game. This line shows why it fails. Never call it free"] = True
        p[f"line starting {b['san']} (board: {b['label']})"] = d
    tm = stop.get("their_move")
    if tm and stop.get("took_chance"):
        took = f", taking your {tm['took']}" if tm.get("took") else ""
        p["your opponent's last move"] = (
            f"your opponent moved their {tm['piece']} to {tm['to']}{took}. That move cost them: it gave you a "
            f"chance, and you took it. Name it only as their {tm['piece']} and the square {tm['to']}")
    elif stop.get("asked_their_move") and stop.get("question") == "their_last_move":
        at = stop["asked_their_move"]
        p["the opening question is about your opponent's last move"] = (
            f"your opponent had just moved their {at['piece']} to {at['to']}, and the stop opens by asking what "
            f"that piece is aiming at (a fixed question). In the line of the move played, that same piece is the "
            f"one that answers it. In the next beat, show that line and what that piece does in it, only as the "
            f"facts say. Name it only as their {at['piece']} and the square {at['to']}")
    elif tm and "their_gift" in (stop.get("kinds") or []):
        took = f", taking your {tm['took']}" if tm.get("took") else ""
        p["your opponent's last move"] = (
            f"your opponent moved their {tm['piece']} to {tm['to']}{took}. That move cost them: it gave you a "
            f"chance, and the best move here takes it. Name it only as their {tm['piece']} and the square {tm['to']}")
    bad, _ = _bad_and_better(stop)
    if bad:
        p[f"why {bad['san']} {'cost' if 'played' == bad['label'] else 'would cost'} something"] = (
            [r["why"] for r in _reasons(stop)]
            or "no reason is proved: never call it a mistake, say only which move was stronger")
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
        d = _describe(t, mover_is_user, stop["fen"])
        first = "the move stronger players usually look at" if t.get("after_is_stronger") else "a natural move"
        d["note"] = (f"{t['after_san']} is {first} here. After it, {t['reply_san']} is the natural reply for "
                     f"{_who(not mover_is_user)} at the viewer's level, and it walks into this line. "
                     f"This did not happen in the game.")
        p["trap line (board: trap)"] = d
    # The habit the Remember line teaches, from the proved reason (habit.py, 18 Dec): the model
    # writes English around it and never picks a habit of its own.
    from services.watch_session.habit import habit_to_teach
    h = habit_to_teach(stop)
    p["the habit to teach here"] = (h["habit"] if h else
                                    "no habit is proved here: the remember line names only the stronger move "
                                    "and what its line shows, as the facts word it")
    sf = student_facts(student)
    if sf:
        p["student"] = sf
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
        ms.update(b.get("game_line_san") or [])
        if b.get("game_reply_san"):
            ms.add(b["game_reply_san"])
        ms.update(_follow_ups(stop.get("fen"), b, stop["is_user"]))
    return {m.rstrip("+#") for m in ms}


def _facts_for(stop: Dict[str, Any], board_key: str, user_color: str) -> Dict[str, Any]:
    lines = lines_by_board(stop)
    if board_key == "stronger" and "stronger" not in lines:
        board_key = "best"
    br = lines.get(board_key) or lines.get("played")
    strong = (lines.get("stronger") or lines.get("best") or lines.get("book")
              or (lines.get("played") if br is lines.get("looks_free")
                  or "good_find" in (stop.get("kinds") or []) else None) or br)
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
    # The board's own rule for a square word (board_steps._PLACE_BEFORE: "reaches g2", "ready for c2",
    # "on g5 and e5"), so the words check and the board never disagree (re-rate 18 Dec: 6 true lessons
    # held for a square the board read as a square).
    from services.watch_session.board_steps import _PLACE_BEFORE
    before = text[:m.start()]
    return m.group(0) in landed and bool(_SQUARE_WORD.search(before) or _PLACE_BEFORE.search(before)
                                         or _PIECE_AFTER.search(text[m.end():]))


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


def board_problem(stop: Dict[str, Any], beats: List[Dict[str, Any]]) -> Optional[str]:
    """Why the board cannot play the moves these beats name, or None (section 18). The same
    check hides the stop when the lesson is opened, so it is better rewritten now."""
    from services.watch_session.view import public_stop
    return public_stop({**stop, "script": {"beats": beats}}).get("unplayable")


def code_checks(ans: Dict[str, Any], stop: Dict[str, Any], user_color: str) -> List[Dict[str, Any]]:
    """Checks 1-5."""
    problems: List[Dict[str, Any]] = []
    allowed = _moves_in_packet(stop)
    landed = {re.findall(r"[a-h][1-8]", m)[-1] for m in allowed if re.findall(r"[a-h][1-8]", m)}
    landed |= _why_squares(stop)
    if stop.get("their_move"):
        landed.add(stop["their_move"]["to"])
    if stop.get("asked_their_move"):
        landed.add(stop["asked_their_move"]["to"])
    beats = ans.get("beats", [])
    unplayable = board_problem(stop, beats)
    if unplayable:
        problems.append({"beat": "all", "check": "board_cannot_play", "detail": unplayable})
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
        # "check whether it allows mate: here Nc4 allowed mate" is about the line that ends in that
        # mate, not the stronger line (held-out 18 Dec: two true mates held as "no evidence").
        from services.watch_session.habit import habit_to_teach as _h
        mate_habit = _h(stop)
        if stop.get("is_user") and mate_habit and mate_habit.get("board") \
                and mate_habit["reason"].startswith("it allows mate"):
            rem_board = mate_habit["board"]
        v = verify_caption(rem, _facts_for(stop, rem_board, user_color), strict_v2=True)
    except Exception as e:  # noqa: BLE001
        v = [{"check": "verifier_error", "detail": repr(e)[:200]}]
    problems += [{"beat": "remember", **x} for x in v]
    problems += framing_problems(ans, stop)
    problems += name_problems(ans, stop)
    problems += mistake_problems(ans, stop)
    problems += claim_problems(ans, stop)
    problems += who_problems(ans, stop)
    problems += board_word_problems(ans, stop)
    problems += tense_problems(ans, stop)
    problems += reason_problems(ans, stop)
    problems += when_problems(ans, stop)
    # Chess claims the stop's own lines prove false (false_claims.py; rated 18 Dec, 9 of 120 shown
    # stops). The same check runs again when a saved lesson is served (view.playable_stops).
    from services.watch_session.false_claims import false_claims
    problems += false_claims(ans, stop)
    # A Remember line its own lines do not back (lesson_checks.py; the commonest fault, 18 Dec).
    from services.watch_session.lesson_checks import remember_problems
    from services.watch_session.habit import habit_to_teach
    h = habit_to_teach(stop)
    problems += remember_problems({**ans, "_habit_move": (h or {}).get("move")}, stop)
    problems += habit_claim_problems(ans, h)
    return problems


# "This is the piece-safety check you are working on": a claim that this move shows his habit.
_HABIT_CLAIM = re.compile(r"\b(?:you are|you're|we are|we're)\s+(?:working on|practi[sc]ing)\b", re.I)


def habit_claim_problems(ans: Dict[str, Any], habit: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Any beat that ties this move to what the student is working on needs a proved habit, as the
    Remember line does (finish_script drops it when none is proved). Held-out 18 Dec, h28: with no
    habit proved, the habit claim moved from the Remember line into a played beat and was shown."""
    if habit is not None:
        return []
    return [{"beat": where, "check": "habit_claim_not_proved",
             "detail": "no habit is proved at this stop: do not say this move is what the student is working on"}
            for where, text in _texts(ans) if _HABIT_CLAIM.search(text or "")]


# --- Checks built from what the Sonnet checker caught (WATCH\\sonnet_catches.md, 16 Dec) ------------
# Mohit, 2026-12-16: "please track all these checks that sonnet is grabbing, we would have to
# fix them, sonnet would not stay for long". Each check reads only the stop's own lines.

_SENT = re.compile(r"[^.!?]+[.!?]?")
# A move whose line ends level or better for its side may still be called a mistake when it threw
# away this much against the better line: the picker's "winning big" bar (picker._candidates, 500).
# Measured on the 10 verdict catches: the moves Sonnet rejected lost 190-456; the one it let pass
# (a win thrown away to a level line) lost 651.
WON_AWAY = 500
_PUNISH = re.compile(r"\bpunish\w*\b", re.I)
# "When they make a mistake, look for Bc4": a rule for later games, not a word about this move.
_GENERAL_RULE = re.compile(r"^\s*(?:when|whenever|if)\b|\bmakes? (?:a )?(?:mistake|blunder)", re.I)
_STRONGER = re.compile(r"\bstronger\b|\b(?:better|best) (?:move|choice)\b", re.I)
_NOT_STRONGEST = re.compile(r"\bnot (?:the )?(?:strongest|stronger|best)\b", re.I)
_SUBJECT_MOVE = re.compile(
    r"\b(you|they|your opponent)\b(?:\s+(?:would|could|can|will|then|also|might|had|have|later|just|really|"
    r"instead|now))*\s+(?:play|plays|played|answer|answers|answered|reply|replies|replied|take|takes|took|"
    r"push|pushes|pushed|move|moves|moved|give|gives|gave|respond|responds|responded)"
    r"(?:\s+(?:back|it|check|up|that|this))*(?:\s+with)?\s+(" + SAN_RE.pattern + r")", re.I)
_WITH_MOVE = re.compile(r"^\s+with\s+(" + SAN_RE.pattern + r")")
_OWNED = re.compile(r"\b(your|their)\s+(pawn|knight|bishop|rook|queen|king)\s+on\s+([a-h][1-8])\b", re.I)
_TAKES_ON = re.compile(r"(" + SAN_RE.pattern + r")(?:,)?(?:\s+(?:would|could|will|then))*(?:\s+have)?\s+"
                       r"(?:take|takes|took|taken|taking|capture|captures|captured|capturing)\s+"
                       r"(?:your|their)\s+(?:pawn|knight|bishop|rook|queen|king)\s+on\s+([a-h][1-8])\b", re.I)
_WOULD_AFTER = re.compile(r"^\s+(?:would|could)(?:\s+have)?\s+(?:take|taken|took|capture|captured|attack|"
                          r"attacked|win|won|fork|forked|trap|trapped|check|checked)\b", re.I)
_PIECE = {"pawn": chess.PAWN, "knight": chess.KNIGHT, "bishop": chess.BISHOP, "rook": chess.ROOK,
          "queen": chess.QUEEN, "king": chess.KING}


def _bare(san: str) -> str:
    return san.rstrip("+#")


def _texts(ans: Dict[str, Any]) -> List[Tuple[Any, str]]:
    return [(i, b.get("say", "")) for i, b in enumerate(ans.get("beats", []))] + [("remember", ans.get("remember", ""))]


def _all_lines(stop: Dict[str, Any]) -> List[Tuple[List[str], bool]]:
    """Every line from the stop position, with whether it really happened in the game."""
    out = []
    for b in stop.get("branches") or []:
        out.append((list(b.get("line_san") or []), bool(b.get("happened")) and not b.get("missed")))
        if b.get("game_line_san"):
            out.append((list(b["game_line_san"]), True))
        elif b.get("missed") and b.get("game_reply_san"):
            out.append(([b["san"], b["game_reply_san"]], True))      # the move, then the game's real reply
    if stop.get("trap"):
        out.append((list(stop["trap"].get("line_san") or []), False))
    return out


def _viewer_moves_first(stop: Dict[str, Any]) -> bool:
    return bool(stop["is_user"])


def claim_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A move called a mistake (or "punished") whose own line does not end worse for the side
    that played it; a move called stronger or best whose line ends worse than the game's.
    Caught by Sonnet 10 times in 240 stops (checker_verdict)."""
    out: List[Dict[str, Any]] = []
    first = {_bare(b["san"]): b for b in stop.get("branches") or []}
    played = next((b for b in stop.get("branches") or [] if b["label"] == "played"), None)
    bad, _ = _bad_and_better(stop)
    mover = "you" if stop["is_user"] else "opponent"
    for where, text in _texts(ans):
        for sent in _SENT.findall(text):
            named = [_bare(m.group(0)) for m in SAN_RE.finditer(sent)]
            targets = [first[n] for n in named if n in first]
            called = [m for m in _MISTAKE.finditer(sent) if not _NOT_ONE.search(sent[:m.start()])]
            if (called or _PUNISH.search(sent)) and not _GENERAL_RULE.search(sent):
                line = targets[0] if targets else bad
                other = next((b for b in stop.get("branches") or [] if b is not line), None)
                gave_away = (other is not None and line is not None
                             and other["cp_at_end_for_mover"] - line["cp_at_end_for_mover"] >= WON_AWAY)
                if line is not None and line.get("label") not in ("your_level", "looks_free") and not gave_away:
                    truth = _verdict(line, stop["is_user"])
                    if not truth.startswith("opponent" if mover == "you" else "you"):
                        out.append({"beat": where, "check": "mistake_but_line_not_worse",
                                    "detail": f"{line['san']} is called a mistake, but its line ends "
                                              f"{VERDICT_WORDS[truth]}: say only that another move was stronger"})
            if _STRONGER.search(sent) and not _NOT_STRONGEST.search(sent) and played is not None:
                t = _stronger_target(sent, first)
                if t is not None and t is not played:
                    if t["cp_at_end_for_mover"] < played["cp_at_end_for_mover"] - LEVEL:
                        out.append({"beat": where, "check": "stronger_but_line_worse",
                                    "detail": f"{t['san']} is called stronger, but its line ends "
                                              f"{VERDICT_WORDS[_verdict(t, stop['is_user'])]}, worse than the game's"})
    return out


_IS_STRONGER = re.compile(r"^\s*(?:was|is|would be|would have been|will be)(?:\s+(?:much|a little|even))?\s+$", re.I)


def _stronger_target(sent: str, first: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The line a "stronger" word is about: "X was stronger" -> X; "the stronger move was X",
    "the stronger X" -> the first line move after the word."""
    w = _STRONGER.search(sent)
    before = [m for m in SAN_RE.finditer(sent[:w.start()]) if _bare(m.group(0)) in first]
    if before and _IS_STRONGER.match(sent[before[-1].end():w.start()]):
        return first[_bare(before[-1].group(0))]
    after = [m for m in SAN_RE.finditer(sent[w.end():]) if _bare(m.group(0)) in first]
    return first[_bare(after[0].group(0))] if after else None


def who_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """"You played X" / "they answer X": X is that side's move in the lines (the side to move
    plays every line's first move). Caught by Sonnet 5 times (checker_who)."""
    out: List[Dict[str, Any]] = []
    lines = _all_lines(stop)

    def sides_of(san: str) -> set:
        sides = set()
        for line, _ in lines:
            for i, mv in enumerate(line):
                if _bare(mv) == san:
                    mover_side = (i % 2 == 0) == _viewer_moves_first(stop)
                    sides.add("you" if mover_side else "opponent")
        return sides

    for where, text in _texts(ans):
        for m in _SUBJECT_MOVE.finditer(text):
            subject = "you" if m.group(1).lower() == "you" else "opponent"
            san = _bare(m.group(2))
            end = m.end()
            reply = _WITH_MOVE.match(text[end:])
            if reply:                       # "you answer h5 with gxh5": the subject plays gxh5
                san = _bare(reply.group(1))
                end += reply.end()
            said = [(m.group(0), m.group(2), san)]
            # "You would answer with Be4+, giving check, and then play Kg3": the same subject plays Kg3
            # (re-rate 18 Dec, S02 move 53: Kg3 was the opponent's move, and the stop was shown).
            for _ in range(3):
                more = _CARRIED.match(text[end:])
                if not more:
                    break
                said.append((more.group(0).strip(), more.group(1), _bare(more.group(1))))
                end += more.end()
            for phrase, token, key in said:
                sides = sides_of(key)
                if sides and subject not in sides:
                    out.append({"beat": where, "check": "wrong_side_for_move",
                                "detail": f"{phrase!r}: {token} is played by "
                                          f"{'you' if 'you' in sides else 'your opponent'} in these lines"})
    return out


# The same subject carried on: "..., and then play Kg3" / "and play Kg3" / "then answer with Kg3", with no
# new subject between (", and they play Kg3" is not carried).
_CARRIED = re.compile(
    r"^(?:(?!\b(?:you|they|your opponent|he|she)\b)[^.!?;])*?(?:,\s*|\s+)(?:and\s+(?:then\s+)?|then\s+)(?:would\s+|could\s+|will\s+)?"
    r"(?:play|plays|played|answer|answers|answered|reply|replies|replied|take|takes|took|push|pushes|pushed|"
    r"move|moves|moved|give|gives|gave)(?:\s+(?:back|it|check|up))*(?:\s+with)?\s+(" + SAN_RE.pattern + r")",
    re.I)


def _positions(stop: Dict[str, Any], named: Optional[set] = None) -> List[chess.Board]:
    """The stop position and every position along every line (only the lines that hold a move
    in `named`, when it names any line move)."""
    out = [chess.Board(stop["fen"])]
    lines = _all_lines(stop)
    if named:
        some = [(line, h) for line, h in lines if named & {_bare(x) for x in line}]
        lines = some or lines
    for line, _ in lines:
        b = chess.Board(stop["fen"])
        for san in line:
            try:
                b.push_san(san)
            except ValueError:
                break
            out.append(b.copy(stack=False))
    return out


def board_word_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """"your/their <piece> on <square>" is a piece of that side there at some point of the lines the
    sentence names; "X takes your <piece> on <square>" lands on that square. Sonnet caught 3 of these."""
    out: List[Dict[str, Any]] = []
    if not stop.get("fen"):
        return out
    start = chess.Board(stop["fen"])
    viewer = start.turn if stop["is_user"] else not start.turn
    for where, text in _texts(ans):
        for sent in _SENT.findall(text):
            boards = _positions(stop, {_bare(m.group(0)) for m in SAN_RE.finditer(sent)})
            for m in _OWNED.finditer(sent):
                color = viewer if m.group(1).lower() == "your" else (not viewer)
                sq, kind = chess.parse_square(m.group(3).lower()), _PIECE[m.group(2).lower()]
                if not any((p := bd.piece_at(sq)) and p.piece_type == kind and p.color == color for bd in boards):
                    out.append({"beat": where, "check": "piece_not_theirs",
                                "detail": f"{m.group(0)!r}: no {m.group(1).lower()} {m.group(2).lower()} "
                                          f"is ever on {m.group(3)} in that line"})
            for m in _TAKES_ON.finditer(sent):
                lands = re.search(r"([a-h][1-8])(?:=[QRBN])?[+#]?$", m.group(1))
                if lands and lands.group(1) != m.group(2).lower():
                    out.append({"beat": where, "check": "takes_on_wrong_square",
                                "detail": f"{m.group(0)!r}: {m.group(1)} lands on {lands.group(1)}, not {m.group(2)}"})
    return out


def tense_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The move really played at the stop, told with "would" or "could (have)", as if it did not
    happen. A move name that also starts a line that did not happen is left alone (the words may
    mean that line). Sonnet caught 1 of these (checker_happened)."""
    out: List[Dict[str, Any]] = []
    played = next((b for b in stop.get("branches") or [] if b["label"] == "played"), None)
    if played is None:
        return out
    real = _bare(played["san"])
    # A move name a line that did not happen also holds may mean that line ("Then exd4 would
    # attack your rook" inside the better line): left alone.
    others = [b.get("line_san") or [] for b in stop["branches"] if b is not played]
    if played.get("missed"):
        others.append(played.get("line_san") or [])       # the punishment that did not happen
    if any(real in {_bare(x) for x in line} for line in others):
        return out
    for where, text in _texts(ans):
        for m in SAN_RE.finditer(text):
            if _bare(m.group(0)) == real and _WOULD_AFTER.search(text[m.end():]):
                out.append({"beat": where, "check": "game_move_told_as_if",
                            "detail": f"{m.group(0)} was played in the game: tell it as what happened"})
    return out


# --- Whose move, and when (the rest of checker_who and checker_happened) ---------------------------
# "here Nxc5 would have taken ..." (an action that did not happen); "could have let you ..." is fine.
_HERE_WOULD_HAVE = re.compile(r"\bhere\s+(" + SAN_RE.pattern + r")\s+(?:would|could)\s+have\s+(taken|attacked|won|"
                              r"forked|trapped|checked|captured|pinned|given check|kept)\b", re.I)
# "look for a king move that keeps it level: here Ke3": that piece's move, played by the student.
_LOOK_FOR_MOVE = re.compile(r"\blook for an? (pawn|knight|bishop|rook|queen|king) move\b([^.:;]*?)[:;,]?\s*here\s+("
                            + SAN_RE.pattern + r")", re.I)
# "When they leave a free piece": the side the facts show leaving it.
_LEAVES_FREE = re.compile(r"\b(they|your opponent|you)\s+(?:leave|leaves|left)\s+(?:a|an)?\s*(?:free|loose|hanging|"
                          r"unprotected)\s+piece", re.I)
_AFTER_MOVES = re.compile(r"\bafter (your|their) (pawn|knight|bishop|rook|queen|king) moves?\b[^.]*?("
                          + SAN_RE.pattern + r")", re.I)
_NEXT_WORDS = re.compile(r"\b(?:answers?|repl(?:y|ies)|would play|then|you would|they would|your opponent would)\b",
                         re.I)
_GAP_WORDS = re.compile(r"\b(?:later|after|eventually|soon|few|couple|next moves|in the end|finally)\b", re.I)
_INSTEAD_OF = re.compile(r"\b(?:instead of|rather than)\s+$", re.I)


def _side_at(stop: Dict[str, Any], i: int) -> str:
    """Who plays move i of a line from the stop position: the side to move plays move 0."""
    return "you" if (i % 2 == 0) == bool(stop["is_user"]) else "opponent"


def _sides_of(stop: Dict[str, Any], san: str) -> set:
    return {_side_at(stop, i) for line, _ in _all_lines(stop) for i, mv in enumerate(line) if _bare(mv) == san}


def when_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The four cases code had missed (WATCH\\sonnet_catches.md): a move the game really played
    told with "here X would have"; advice to look for a move that is the opponent's; "after your
    king moves" before a move the other side's king made way for; two moves told as back to back
    with moves between them left out."""
    out: List[Dict[str, Any]] = []
    branches = stop.get("branches") or []
    played = next((b for b in branches if b["label"] == "played"), None)
    real, choices = set(), {_bare(b["san"]) for b in branches if b is not played}
    if played is not None:
        real.add(_bare(played["san"]))
        if played.get("game_reply_san"):
            real.add(_bare(played["game_reply_san"]))
        if played.get("missed") and len(played.get("line_san") or []) > 1:
            choices.add(_bare(played["line_san"][1]))       # the punishment the viewer could have played
    by_board = lines_by_board(stop)
    beats = ans.get("beats", [])
    for where, text in _texts(ans):
        # 1. "here Nxc5 would have taken their bishop", when Nxc5 is what was really played.
        for m in _HERE_WOULD_HAVE.finditer(text):
            san = _bare(m.group(1))
            if san in real and san not in choices:
                out.append({"beat": where, "check": "game_move_told_as_if",
                            "detail": f"{m.group(1)} was really played in the game: 'here {m.group(1)} would have' "
                                      f"tells it as if it did not happen"})
        # 2. "look for a king move ...: here Ke3": a king move the student plays. Words like "your rook"
        #    in between mean the opponent's move is meant ("a knight move that attacks your rook").
        for m in _LOOK_FOR_MOVE.finditer(text):
            letter = _LETTER.get(m.group(1).lower())
            san = _bare(m.group(3))
            is_kind = san[0].islower() if letter is None else san.startswith(letter)
            if is_kind and not re.search(r"\b(?:your|their|they)\b", m.group(2), re.I) \
                    and _sides_of(stop, san) == {"opponent"}:
                out.append({"beat": where, "check": "advice_names_their_move",
                            "detail": f"the advice tells the student to look for a {m.group(1)} move, but "
                                      f"{m.group(3)} is your opponent's move"})
        # "When they leave a free piece": in the lines, the free piece is taken by the other side.
        for m in _LEAVES_FREE.finditer(text):
            leaver = "you" if m.group(1).lower() == "you" else "opponent"
            takers = {("you" if (e["by"] == "mover") == bool(stop["is_user"]) else "opponent")
                      for b in branches for e in b.get("events") or [] if "free piece" in e["motifs"]}
            if takers and leaver in takers and len(takers) == 1:
                out.append({"beat": where, "check": "wrong_side_for_move",
                            "detail": f"in the lines the free piece is left by "
                                      f"{'your opponent' if leaver == 'you' else 'you'}, not {m.group(1).lower()}"})
        # 3. "After your king moves, you would give check with Rc4+": the move before is that king's.
        for m in _AFTER_MOVES.finditer(text):
            owner = "you" if m.group(1).lower() == "your" else "opponent"
            piece, san = m.group(2).lower(), _bare(m.group(3))
            spots = [(line, i) for line, _ in _all_lines(stop) for i, mv in enumerate(line) if _bare(mv) == san and i]
            ok = any((line[i - 1][0].islower() if piece == "pawn" else line[i - 1].startswith(_LETTER.get(piece, "?")))
                     and _side_at(stop, i - 1) == owner for line, i in spots)
            if spots and not ok:
                out.append({"beat": where, "check": "wrong_side_for_move",
                            "detail": f"the move before {m.group(3)} is not a move of {m.group(1).lower()} {piece}"})
        # 4. "Suppose they play Ke4. You would play Rc6": back to back in the line, or say moves come between.
        beat = beats[where] if isinstance(where, int) else None
        line = by_board.get((beat or {}).get("board"))
        if line is None or (beat or {}).get("board") == "position":
            continue
        # Leaving out the other side's quiet reply is how a coach talks ("Suppose you play Nb3.
        # Then Rd1 ..."); leaving out a move of the same side makes "you would play Rc6" false.
        moves = [_bare(x) for x in line.get("line_san") or []]
        said = [m for m in SAN_RE.finditer(text) if not _INSTEAD_OF.search(text[:m.start()])]
        for a, b in zip(said, said[1:]):
            between = text[a.end():b.start()]
            if not _NEXT_WORDS.search(between) or _GAP_WORDS.search(between) or len(re.findall(r"[.!?]", between)) > 1:
                continue                          # not told as next, or a sentence of other talk between
            pairs = [(ia, ib) for ia, x in enumerate(moves) if x == _bare(a.group(0))
                     for ib, y in enumerate(moves) if y == _bare(b.group(0)) and ib > ia]
            if pairs and not any(all(_side_at(stop, k) != _side_at(stop, ib) for k in range(ia + 1, ib))
                                 for ia, ib in pairs):
                ia, ib = pairs[0]
                out.append({"beat": where, "check": "skips_moves",
                            "detail": f"{a.group(0)} and {b.group(0)} are told as back to back, but "
                                      f"{' '.join(line['line_san'][ia + 1:ib])} come between"})
    return out


# --- A reason must be one the facts prove (Step 3b: "the AI never invents why a move works") ------
# Sonnet caught 8 made-up reasons in 240 stops (checker_invented). The facts already hold the closed
# list: cost_reasons (why one move costs more than another), each move's proved purpose (_why_rows,
# from purpose.line_purposes_san), the named patterns (lines.named) and each line's lost pieces.
# A sentence that gives a reason outside that list fails here.
_BECAUSE = re.compile(r"\b(?:because|since)\b(.*)", re.I)
_COMPARES = re.compile(r"\b(?:stronger|better|best|worse)\b", re.I)
# What a because-clause says a move does -> the purpose words that prove it (purpose.py texts).
_CLAUSE_KIND = [(r"\bcheck\b", ("giving check",)), (r"out of attack|\baway\b", ("out of attack", "away")),
                (r"\bblock", ("blocking",)), (r"protect|defend|guard|\bsafe\b", ("protecting", "safe again", "blocking")),
                (r"attack|\bhit", ("attacking",)), (r"\bpin", ("pinning",)),
                (r"into the game|develop", ("into the game",)), (r"king safe|castl", ("king safe",)),
                (r"open file|-file", ("open",))]
_NOT_ACTION = re.compile(r"(?:out of|from|under)\s+$", re.I)
# An action word, and what the facts must say about that move for it to be true.
_ACTION = {
    "block": ("blocking",), "protect": ("protecting", "safe again", "blocking"),
    "defend": ("protecting", "safe again", "blocking"), "guard": ("protecting", "safe again", "blocking"),
    "attack": ("attacking",), "hit": ("attacking",), "pin": ("pinning",), "escape": ("out of attack",),
    "fork": ("fork",), "skewer": ("skewer",), "trap": ("trapped piece", "traps"),
}
_ACT = r"(block|protect|defend|guard|attack|hit|pin|escape|fork|skewer|trap)(?:s|es|ed|d|ing|ping|ting|ning|ped|ted|ned)?"
_MOVE_ACTS = re.compile(r"(" + SAN_RE.pattern + r")(?:,|(?:\s+(?:would|will|could|can|then|also|have|now|just))+)\s+"
                        + _ACT + r"\b", re.I)
_ACTS_WITH = re.compile(r"\b" + _ACT + r"\b([^,.;]*?)\bwith\s+(" + SAN_RE.pattern + r")", re.I)
_COUNT = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "both": 2}
_ITEM = r"(?:(?:a|an|one|two|three|both|your|their)\s+)?(?:pawn|knight|bishop|rook|queen)s?"
_LIST = r"(nothing|" + _ITEM + r"(?:(?:,\s*(?:and\s+)?|\s+and\s+)" + _ITEM + r")*)"
_SIDE = r"\b(you|they|your opponent)\b"
_NOT_SIDE = r"(?:(?!\b(?:you|they|your opponent)\b)[^.])*?"
_BALANCE = re.compile(_SIDE + _NOT_SIDE + r"\b(?:give|gives|gave|lose|loses|lost)(?:\s+up)?\s+" + _LIST
                      + r"[^.]*?\b(?:get|gets|got)\s+(?:back\s+)?" + _LIST, re.I)
_NOTHING_BACK = re.compile(_SIDE + _NOT_SIDE + r"\b(?:get|gets|got)\s+nothing"
                           r"\s+(?:back|in return)\b", re.I)
_THAT_PIECE = re.compile(r"\b(?:take|takes|took|taking|capture|captures|captured)\s+that\s+"
                         r"(pawn|knight|bishop|rook|queen)\s+with\s+(" + SAN_RE.pattern + r")", re.I)
_PIECE_AT = re.compile(r"\b(pawn|knight|bishop|rook|queen|king)\s+on\s+([a-h][1-8])\b", re.I)
_MOVE_THEN_TAKE = re.compile(r"\bmoves?\s+the\s+(knight|bishop|rook|queen|king)\b[^.]*?\btakes?\s+it\b", re.I)
_LETTER = {"knight": "N", "bishop": "B", "rook": "R", "queen": "Q", "king": "K"}


def _pieces(text: str) -> Dict[str, int]:
    """"a queen and two knights" -> {"queen": 1, "knight": 2}; "nothing" -> {}."""
    out: Dict[str, int] = {}
    for m in re.finditer(r"(?:\b(a|an|one|two|three|both)\s+)?(?:(?:your|their)\s+)?(pawn|knight|bishop|rook|queen)(s?)\b",
                         text, re.I):
        n = _COUNT[m.group(1).lower()] if m.group(1) else (2 if m.group(3) else 1)
        out[m.group(2).lower()] = out.get(m.group(2).lower(), 0) + n
    return out


def _lost(line: Dict[str, Any], viewer: bool, is_user: bool) -> Dict[str, int]:
    """What the viewer (viewer=True) or the opponent loses in a line, counted by piece."""
    names = line["mover_lost"] if viewer == is_user else line["other_lost"]
    out: Dict[str, int] = {}
    for n in names:
        out[n] = out.get(n, 0) + 1
    return out


def _line_for(stop: Dict[str, Any], beat: Optional[Dict[str, Any]], sent: str) -> List[Dict[str, Any]]:
    """The lines a sentence can be about: the ones holding a move it names, else its beat's board,
    else every line."""
    lines = list(stop.get("branches") or []) + ([stop["trap"]] if stop.get("trap") else [])
    named = {_bare(m.group(0)) for m in SAN_RE.finditer(sent)}
    some = [b for b in lines if named & {_bare(x) for x in b.get("line_san") or []}]
    if some:
        return some
    board = (beat or {}).get("board")
    if board and board != "position" and board in lines_by_board(stop):
        return [lines_by_board(stop)[board]]
    return lines


def _does(stop: Dict[str, Any]) -> Dict[str, List[str]]:
    """Every move in the lines -> what the facts say it does (its purpose rows, its patterns)."""
    out: Dict[str, List[str]] = {}
    for b in list(stop.get("branches") or []) + ([stop["trap"]] if stop.get("trap") else []):
        if not b.get("line_san"):
            continue
        for row in _why_rows(stop.get("fen"), b, stop["is_user"]):
            san, _, text = row.partition(" by ")
            out.setdefault(_bare(san), []).append(text)
        for e in b.get("events") or []:
            out.setdefault(_bare(e["san"]), []).extend(e["motifs"])
    return out


def _purpose_differs(stop: Dict[str, Any], does: Dict[str, List[str]], sent: str, clause: str) -> bool:
    """"Qg3+ is stronger because it gives check" is proved only when the facts give Qg3+ that purpose
    and the move played does not have it too (Qxe5+ also gave check: then it is no reason)."""
    firsts = {_bare(b["san"]) for b in stop.get("branches") or []}
    played = next((_bare(b["san"]) for b in stop.get("branches") or [] if b["label"] == "played"), None)
    movers = [_bare(m.group(0)) for m in SAN_RE.finditer(sent) if _bare(m.group(0)) in firsts and _bare(m.group(0)) != played]
    if not movers:
        return False
    # "because it attacks their queen on f5": the piece named must be the one the purpose names, for
    # both moves. Re-rate 18 Dec: Qe2 attacked a rook, Nd6 the queen, and the true reason was held.
    tm = _TARGET.search(clause)
    target = tm.group(0).lower() if tm else None
    for rx, need in _CLAUSE_KIND:
        if re.search(rx, clause, re.I):
            def has(san: str) -> bool:
                return any(n in t and (target is None or target in t.lower())
                           for t in does.get(san, []) for n in need)
            return has(movers[0]) and not (played and has(played))
    return False


_TARGET = re.compile(r"\b(?:your|their)\s+(?:pawn|knight|bishop|rook|queen|king)(?:\s+on\s+[a-h][1-8])?\b", re.I)


def _says_the_proved_reason(reasons: List[Dict[str, Any]], clause: str) -> bool:
    """The clause words a proved reason's own headline: "because you lose more than you get"
    (re-rate 18 Dec: the proved reason itself was held for naming no piece)."""
    c = re.sub(r"\s+", " ", clause.lower())
    for r in reasons:
        head = r["why"].split(":", 1)[0].lower()
        head = re.sub(r"^in its line\s+", "", head)
        head = re.sub(r"^\S+ instead\s+", "", head)
        if len(head.split()) >= 3 and head in c:
            return True
        # "because e6 would have left you with more" for the proved "e6 instead leaves you with more"
        # (held-out 20 Dec, k33).
        more = re.fullmatch(r"leaves (you|your opponent) with more", head)
        if more and re.search(r"\b(?:leav\w+|left) " + ("you" if more.group(1) == "you" else r"(?:your opponent|them)")
                              + r" with more\b", c):
            return True
        if _rewords_the_count(r["why"], c):
            return True
    return False


_COUNT_REASON = re.compile(r"\b(you|your opponent) lose (.+?)(?: to [^,]+(?:, [^,]+)*?)?, and get (.+)$", re.I)
_CLAUSE_GOT = re.compile(r"\b(you|they|your opponent)\b" + r"(?:(?!\b(?:you|they|your opponent)\b)[^.])*?"
                         r"\b(?:lose|loses|lost|give|gives|gave)\b[^.]*?\b(?:get|gets|got)\s+(?:back\s+)?"
                         + _LIST, re.I)


def _rewords_the_count(why: str, clause: str) -> bool:
    """"because you lost both pieces and got nothing back" for the proved "you lose more than you
    get: you lose knight, bishop ..., and get nothing": the same side, a loss, and the same pieces
    got back. Held-out 18 Dec, h23: the true reason in other words was held. Whether the pieces
    named are the line's is check 3's job (pieces_not_the_lines)."""
    if " lose more than " not in why:
        return False
    m = _COUNT_REASON.search(why.split(":", 1)[-1].strip())
    if not m or m.group(2).strip().lower() == "nothing":
        return False
    side_you = m.group(1).lower() == "you"
    got = _pieces(m.group(3))
    for c in _CLAUSE_GOT.finditer(clause):
        if (c.group(1).lower() == "you") == side_you and _pieces(c.group(2)) == got:
            return True
    return False


def reason_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """A reason the facts do not prove: a "because" with no proved reason in it, an action a move
    does not do, a count of pieces that is not the line's, and "that piece" taken on another square."""
    out: List[Dict[str, Any]] = []
    if not stop.get("fen"):
        return out
    reasons = _reasons(stop)
    r_moves = {m for r in reasons for m in r["moves"]}
    r_words = re.compile(r"\b(?:" + "|".join(re.escape(w) for r in reasons for w in r["words"]) + r")s?\b", re.I
                         ) if any(r["words"] for r in reasons) else None
    does = _does(stop)
    lines_san = [[_bare(x) for x in line] for line, _ in _all_lines(stop)]
    beats = ans.get("beats", [])
    for where, text in _texts(ans):
        beat = beats[where] if isinstance(where, int) else None
        for sent in _SENT.findall(text):
            # 1. "X is stronger because ...": the reason must be one cost_reasons proves.
            why = _BECAUSE.search(sent)
            if why and (_COMPARES.search(sent) or _MISTAKE.search(sent)):
                clause = why.group(1)
                said = {_bare(m.group(0)) for m in SAN_RE.finditer(clause)} & r_moves
                if not said and not (r_words and r_words.search(clause)) and not _purpose_differs(stop, does, sent, clause) \
                        and not _says_the_proved_reason(reasons, clause):
                    out.append({"beat": where, "check": "reason_not_proved",
                                "detail": f"'because{clause}' is not a proved reason: "
                                          + ("; ".join(r["why"] for r in reasons) or "no reason is proved here, "
                                             "so say only which move was stronger")})
            # 2. "f3 would block the attack" / "attack their queen with Qd3": that move does it.
            acts = [(m.group(1), m.group(2)) for m in _MOVE_ACTS.finditer(sent)]
            acts += [(m.group(3), m.group(1)) for m in _ACTS_WITH.finditer(sent)
                     if not SAN_RE.search(m.group(2)) and not _NOT_ACTION.search(sent[:m.start()])]
            for san, verb in acts:
                key = _bare(san)
                if key not in does and not any(key in line for line in lines_san):
                    continue                      # not a move of the lines: move_not_in_facts says so
                need = _ACTION[verb.lower()]
                if not any(n in t for t in does.get(key, []) for n in need):
                    out.append({"beat": where, "check": "action_not_this_move",
                                "detail": f"the facts do not say {san} does '{verb}': "
                                          + ("; ".join(does.get(key, [])) or f"nothing is proved for {san}")})
            # 3. "You give a queen and two knights, and get a pawn and a bishop back": the line's count.
            for m in _BALANCE.finditer(sent):
                viewer = m.group(1).lower() == "you"
                gave, got = _pieces(m.group(2)), _pieces(m.group(3))
                if not any(_lost(b, viewer, stop["is_user"]) == gave and _lost(b, not viewer, stop["is_user"]) == got
                           for b in _line_for(stop, beat, sent) if "mover_lost" in b):
                    out.append({"beat": where, "check": "pieces_not_the_lines",
                                "detail": f"'{m.group(0)}' does not match the pieces lost in the line"})
            # 4. "They get nothing back": they lost something, got nothing, and are not better at the end.
            for m in _NOTHING_BACK.finditer(sent):
                viewer = m.group(1).lower() == "you"
                cands = [b for b in _line_for(stop, beat, sent) if "mover_lost" in b and "cp_at_end_for_mover" in b]
                # "They lose a pawn and get nothing back": true in material.
                true = [b for b in cands if _lost(b, viewer, stop["is_user"]) and not _lost(b, not viewer, stop["is_user"])]
                # "You lose a pawn, and your opponent gets nothing back" is false: they took it. It is put
                # right before the checks (same_piece.say_who_gets_nothing) and held by false_claims when
                # it cannot be; it was let through about the student's own move until 20 Dec.
                took = [b for b in cands if _lost(b, not viewer, stop["is_user"]) and not _lost(b, viewer, stop["is_user"])]
                if not true and not took:
                    out.append({"beat": where, "check": "nothing_back_not_proved",
                                "detail": f"'{m.group(0)}' does not match the pieces lost in the line"})
                elif not took and not re.search(r"\bbetter\b", text, re.I) and all(
                        _verdict(b, stop["is_user"]).startswith("you" if viewer else "opponent") for b in true):
                    out.append({"beat": where, "check": "nothing_back_but_better",
                                "detail": f"'{m.group(0)}', but that side is better at the end of the line: say so, "
                                          f"or do not say they got nothing"})
        # 5. "... your knight on e4 ... took that knight with Qxd4": the move lands where that piece stands.
        for m in _THAT_PIECE.finditer(text):
            before = [p for p in _PIECE_AT.finditer(text[:m.start()]) if p.group(1).lower() == m.group(1).lower()]
            dest = re.findall(r"[a-h][1-8]", m.group(2))
            if before and dest and dest[-1] != before[-1].group(2).lower():
                out.append({"beat": where, "check": "that_piece_elsewhere",
                            "detail": f"'that {m.group(1)}' is the {m.group(1)} on {before[-1].group(2)}, "
                                      f"but {m.group(2)} takes on {dest[-1]}"})
        # 6. "they move the bishop, you take it": the next capture lands where that piece went.
        for m in _MOVE_THEN_TAKE.finditer(text):
            letter, pairs = _LETTER[m.group(1).lower()], []
            for line in lines_san:
                for a, b in zip(line, line[1:]):
                    if a.startswith(letter) and "x" in b:
                        pairs.append(re.findall(r"[a-h][1-8]", a)[-1] == re.findall(r"[a-h][1-8]", b)[-1])
            if pairs and not any(pairs):
                out.append({"beat": where, "check": "took_another_piece",
                            "detail": f"the {m.group(1)} that moves is not the piece taken next"})
    return out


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


def gift_question(stop: Dict[str, Any]) -> Optional[str]:
    """The fixed first question of a their-mistake stop, from the board: the move is named by its
    piece and square, so the student looks at what it allows (Step 7, Mohit 2026-12-16)."""
    tm = stop.get("their_move")
    if not tm or not ("their_gift" in (stop.get("kinds") or []) or stop.get("took_chance")):
        return None
    if tm.get("took"):
        did = f"just took your {tm['took']} on {tm['to']} with their {tm['piece']}"
    else:
        did = f"just moved their {tm['piece']} to {tm['to']}"
    return f"Your opponent {did}. Is there something here for you?"


def chosen_question(stop: Dict[str, Any]) -> Optional[str]:
    """The fixed first question chosen for this stop by selection.py (intelligent_watch_scope.md,
    phase 1), from the board: only "their_last_move" today, allowed only where the piece the
    opponent just moved is the one that answers the move played (selection.allowed_questions)."""
    tm = stop.get("asked_their_move")
    if stop.get("question") != "their_last_move" or not tm:
        return None
    if tm.get("took"):
        return f"Your opponent just took your {tm['took']} on {tm['to']} with their {tm['piece']}. What is it aiming at now?"
    return f"Your opponent just moved their {tm['piece']} to {tm['to']}. What is it aiming at?"


def finish_script(ans: Dict[str, Any], stop: Dict[str, Any]) -> Dict[str, Any]:
    """No Remember line when no habit is proved here (habit.habit_to_teach is None). Re-rate 18 Dec:
    the commonest fault left was a Remember line that only said which move was stronger. The same
    rule hides it on saved stops (view.public_stop). And "your opponent gets nothing back" is said
    of the side that really gets nothing (20 Dec, k31 and k36)."""
    from services.watch_session.habit import habit_to_teach
    from services.watch_session.same_piece import say_who_gets_nothing
    ans = say_who_gets_nothing(ans, stop)
    if ans.get("remember") and habit_to_teach(stop) is None:
        return {**ans, "remember": ""}
    return ans


def write_stop(stop: Dict[str, Any], user_color: str, ask: Ask, *, model: str = WRITER_MODEL,
               checker_model: Optional[str] = CHECKER_MODEL,
               student: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Write one stop's script and check it. Returns the script, its status and what the checks found.

    `student` is player_coach_file.student_read()'s dict; with None the facts and the
    prompts are exactly what they were before the student section existed."""
    facts = packet(stop, student=student)
    text = "FACTS:\n" + json.dumps(facts, indent=1)
    cost = 0.0

    def run(prompt: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        nonlocal cost
        ans, c = ask(writer_system(model), prompt, SCHEMA, model)
        ans = _settle(ans)
        q = gift_question(stop) or chosen_question(stop)
        if q and ans.get("beats"):
            ans["beats"][0] = {**ans["beats"][0], "say": q, "board": "position", "upto": 0}
        ans = finish_script(ans, stop)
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
