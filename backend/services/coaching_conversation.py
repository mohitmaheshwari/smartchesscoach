"""coaching_conversation.py — the coach decides what to do with one moment.

2026-12-08, docs/coaching_conversations_scope.md, implementing the §1 correction:
**the AI is the coach, not merely the copywriter.**

The old rule in this codebase was "LLM as COPYWRITER, not chess engine"
(v5_llm_polish.py:3), and it was written for a good reason: 38% of 87 model
captions were wrong about the chess. That rule stays true about *chess facts*
and is now stated properly:

    Deterministic layer   establishes and verifies the board facts
                          (coaching_moment_facts.MomentFacts -- what else was
                          playable, at what eval, with which legal replies)
    AI reasoning          IS the coach. It interprets the facts, reads what the
                          student said before, and decides whether this moment
                          is worth asking about, explaining, demonstrating,
                          appreciating -- or passing over in silence. Then it
                          writes the words.
    The verifier          polices the chess inside those words, questions
                          included. A premise is a claim.

What this module deliberately does NOT do
-----------------------------------------
* It does not rank a fixed bank of questions. There is no template list here.
  quick_tag_registry.py (788 lines, nine options, zero AI) is the thing being
  replaced for this surface, not wrapped.
* It does not write to the database. It returns what is worth remembering and
  the caller persists it through the existing store.
* It does not grade, promote a detector, or compute a behavioural score.

Silence
-------
`contrastive_reasoner` already refuses a *claim* it cannot prove. Nothing
anywhere refuses an *interaction*. ActKind.SILENT is that, and the AI may choose
it freely; a budget then caps conversations deterministically, because "one
meaningful conversation per game by default" is a product decision and not the
model's to overrule.

Honesty about failure
---------------------
If the coach's words make a chess claim the board does not support, the
violation detail is handed back for one self-correction. If the second attempt
also fails, the act is downgraded to SILENT with `held=True`. An unverified
chess claim is never shown to a student, and a held moment is counted so the
rate is visible rather than silent.
"""
from __future__ import annotations

import json
import logging
import os
import re

import chess

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

from services.coaching_moment_facts import (
    MomentFacts,
    derive_story,
    material_by_the_end_of,
)
from services.narrator_claim_verifier import verify_caption

logger = logging.getLogger(__name__)

CONVERSATION_VERSION = "coaching_conversation.v1"
# One meaningful conversation per game, by default. "By default" is the whole
# point of the number: the pilot needs to be able to show a second interaction
# adapting to the first, and a review of a long game may deserve two. Raised by
# env so the cap stays one number, not a per-call argument that drifts.
DEFAULT_GAME_BUDGET = max(1, int(os.environ.get("COACHING_CONVERSATION_BUDGET", "1")))
MAX_SELF_CORRECTIONS = 1
COACH_MODEL = "gpt-4o-mini"


class ActKind(str, Enum):
    ASK = "ask"                  # a question with a coaching purpose
    EXPLAIN = "explain"          # say the thing; no question
    DEMONSTRATE = "demonstrate"  # put it on the board and play it out
    APPRECIATE = "appreciate"    # name what he got right, and why it matters
    SILENT = "silent"            # nothing worth saying here


class InputMode(str, Enum):
    BOARD = "board"              # he answers by playing moves
    TEXT = "text"                # he answers in his own words
    OPTIONS = "options"          # contextual choices, written for this position
    NONE = "none"                # nothing to answer


@dataclass(frozen=True)
class StudentContext:
    """What the coach already knows. Read from existing stores, never invented."""

    rating: Optional[int] = None
    # Tentative readings from earlier sessions: {"claim": ..., "evidence": ...,
    # "alternatives_open": [...], "corrected_by_student": bool}
    open_interpretations: Tuple[Dict[str, Any], ...] = ()
    # Things he has said, most recent first, with the position they were said about.
    past_answers: Tuple[Dict[str, Any], ...] = ()
    # Themes discussed recently, so the coach does not repeat itself.
    recent_themes: Tuple[str, ...] = ()
    # Difficulties he has had before, which is what makes praise specific.
    known_difficulties: Tuple[str, ...] = ()
    # The same difficulties as tags the board can be matched against, so a good
    # move can be recognised as an instance of one. Derived by the caller from
    # what he has actually said (player_accepted_causes), never guessed here.
    # Known tags: "misses_captures", "misses_checks", "leaves_pieces_takeable".
    difficulty_tags: Tuple[str, ...] = ()
    # What he said he wants to change, in the words he tapped when he joined
    # (users.player_motivation). His wish, not a finding about his chess. ""
    # when he was not asked or did not say.
    wants: str = ""
    # What this student is currently working on, from the one canonical reader
    # (services/focus_bridge). {"topic_key", "what_to_do", "since"} or None.
    # The coach should not change the subject every session.
    current_objective: Optional[Dict[str, Any]] = None
    # Things the student has actually done well, each naming a real move in a
    # real game, so praise can be specific instead of warm. Every line here
    # has already passed the board verifier.
    strengths: Tuple[Dict[str, Any], ...] = ()
    # How the practice on the current objective has gone, and what the coach
    # decided to do differently because of it. {"attempts", "met", "missed",
    # "last_verdict", "carry": {...}} or None when nothing has been tried.
    practice_outcomes: Optional[Dict[str, Any]] = None
    # What his GAMES show, from services/player_coach_file.student_read:
    # {"plays", "habit", "better_than_peers", "worse_than_peers",
    #  "last_game", "games_read"}. Every other field above needs him to have
    # answered something first, and measured 2026-12-09 only 1 of 60 real
    # students ever has -- so for almost everybody this is the only thing
    # that makes the coach someone who knows them.
    game_read: Optional[Dict[str, Any]] = None
    # How he has been deciding lately, from
    # player_coach_file.recent_decision_profile: checks/captures/forcing rates
    # against the corpus-typical rate, time per move, error rate when his clock
    # was short or he was clearly ahead or behind, and how often he answered a
    # threat. Board and clock facts only -- no classifier, no score, and each
    # rate arrives with "typical" beside it so an ordinary rate reads as
    # ordinary instead of as a personality.
    decisions: Optional[Dict[str, Any]] = None
    is_developer_testing: bool = False


@dataclass(frozen=True)
class GameConversationState:
    """How much has already been said in THIS review."""

    conversations_so_far: int = 0
    budget: int = DEFAULT_GAME_BUDGET
    asked_plies: Tuple[int, ...] = ()
    # Where this is happening. A review is read at leisure and the student has
    # all the time he wants; a live game is interrupted mid-think and he has to
    # go back to playing. That changes what is worth saying, so the coach is
    # told which it is instead of the caller trying to script around it.
    situation: str = "review"
    # Whether the one question this game allows has already been used. The
    # product owns the interruption budget; the coach owns what to do inside it.
    asks_spent: bool = False

    @property
    def budget_spent(self) -> bool:
        return self.conversations_so_far >= self.budget


@dataclass(frozen=True)
class CoachAct:
    """What the coach does at one moment, after verification."""

    kind: ActKind
    text: str = ""
    input_mode: InputMode = InputMode.NONE
    options: Tuple[str, ...] = ()
    # Coaching that lands even if he declines to answer. §4: skipping must not
    # cost him the lesson.
    if_skipped: str = ""
    focus_san: str = ""
    board_fen: str = ""
    # Why this act, in the coach's own words. Shown to us, not to the student.
    rationale: str = ""
    # What to carry forward, for the caller to persist. Tentative by construction.
    remember: Dict[str, Any] = field(default_factory=dict)
    verified: bool = True
    held: bool = False
    violations: Tuple[Dict[str, str], ...] = ()
    attempts: int = 0
    provenance: Tuple[str, ...] = ()

    @property
    def speaks(self) -> bool:
        return self.kind != ActKind.SILENT and bool(self.text.strip())

    def as_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind.value,
            "text": self.text,
            "input_mode": self.input_mode.value,
            "options": list(self.options),
            "if_skipped": self.if_skipped,
            "focus_san": self.focus_san,
            "board_fen": self.board_fen,
            "rationale": self.rationale,
            "remember": dict(self.remember),
            "verified": self.verified,
            "held": self.held,
            "violations": [dict(v) for v in self.violations],
            "attempts": self.attempts,
            "provenance": list(self.provenance),
            "version": CONVERSATION_VERSION,
        }


async def _call_within(llm, system: str, prompt: str, *, model: str,
                       max_tokens: int, timeout_s: Optional[float]):
    """One model call, optionally bounded.

    Measured 2026-12-09 in the live log: a stalled upstream request made the
    OpenAI client retry twice and then time out, so one coaching turn took over
    a minute --

        07:32:56 Retrying request to /chat/completions in 0.486s
        07:33:27 Retrying request to /chat/completions in 0.979s
        07:33:58 coaching reply: model call failed: Request timed out.

    In a review that is merely slow. Mid-game it is the coach standing over the
    student saying nothing, so the live caller passes a bound and takes the
    graceful failure instead: no interruption at all for an unanswered ask, and
    the pre-written takeaway for a reply. Game Review passes nothing and keeps
    exactly the behaviour it has today.
    """
    import asyncio

    call = llm(system, prompt, model=model, max_tokens=max_tokens)
    if not timeout_s:
        return await call
    return await asyncio.wait_for(call, timeout=timeout_s)


def silent(reason: str, *, held: bool = False,
           violations: Sequence[Dict[str, str]] = (),
           attempts: int = 0) -> CoachAct:
    return CoachAct(kind=ActKind.SILENT, rationale=reason, held=held,
                    violations=tuple(violations), attempts=attempts,
                    verified=not held)


# --------------------------------------------------------------------------
# The facts the coach is given, in words. No chess is inferred here: every
# sentence below is a restatement of a measured field.
# --------------------------------------------------------------------------

def _history_connection(facts: MomentFacts, student: StudentContext) -> str:
    """Say when a good move is an instance of something he has said he misses.

    Scope §6: appreciation may not rest on `is_brilliant` or on Maia rarity. What
    makes a simple good move worth naming is that it is the thing HE has had
    trouble with. That is a board fact (is this a capture? a check?) matched
    against what he has actually told the coach -- not a new classifier.
    """
    story = derive_story(facts)
    if not story.played_is_near_best:
        return ""
    for tag, condition, phrase in (
        ("misses_captures", story.played_is_capture,
         "this move IS a capture"),
        ("misses_checks", story.played_is_check,
         "this move IS a check"),
    ):
        if tag in student.difficulty_tags and condition:
            return (
                f"He has told you himself that he misses these, and {phrase} -- and it "
                f"was the best move in the position. That connection is the reason this "
                f"moment is worth a word: not that the move is clever, but that it is "
                f"the exact thing he said he does not see. Say it that way, in his "
                f"terms, without asking him to admit the weakness again."
            )
    return ""


def describe_facts(facts: MomentFacts) -> str:
    mover = "White" if facts.mover_is_white else "Black"
    lines = [
        f"Position (FEN): {facts.fen_before}",
        f"{mover} to move, move {facts.move_number}. The student played "
        f"{facts.played_san}.",
        "",
        "Every move below was looked at by the same engine to the same depth, "
        "so the scores can be set against each other. A positive score is good "
        "for the student. These are the ONLY moves and lines you may name.",
        "",
        "Everything in these notes is for YOU. None of it is words for him. He "
        "is an 1100-rated player who sees a board, not a score, a line, a "
        "material count or a rule about what you may claim. Never write "
        "'evaluations', 'comparable', 'supplied', 'material record', 'the "
        "facts above' or 'engine line' to him: say what happens on the board.",
        "",
        "A score and a legal capture do NOT add up to a tactical claim. If you "
        "want to say a move wins material, the material line under that move has "
        "to say so, and the move cannot be scoring worse than the one he played. "
        "A move that captures something and still scores worse is a move that "
        "gets refuted -- say that instead.",
    ]
    for option in facts.options:
        tags = []
        if option.is_played:
            tags.append("PLAYED")
        if option.is_engine_best:
            tags.append("engine's choice")
        score = "no score available" if option.eval_cp is None else f"{option.eval_cp:+d}cp"
        lines.append(
            f"  - {option.san}: {score}"
            + (f"  [{', '.join(tags)}]" if tags else "")
        )
        if option.line_san:
            lines.append(f"      line: {' '.join(option.line_san)}")
            net = material_by_the_end_of(facts.fen_before, option.line_san)
            if net is None:
                lines.append("      material by the end of that line: not known. "
                             "Do not say this move wins or loses material.")
            elif net >= 100:
                # Never the word "supported". Measured 2026-12-09 on the
                # position in the defect note at the top of
                # coaching_moment_facts.material_by_the_end_of: this count
                # reads +300 after `Nxe4 d5` and the move is still 306cp below
                # the best move, because the fork lands two plies later. A
                # material count over a short line cannot promote a claim; it
                # can only refuse one.
                lines.append(f"      material counted at the end of that short "
                             f"line: {net}cp UP. That is a count, not a proof "
                             f"he KEEPS it -- the score above is what says "
                             f"whether the material survives.")
            elif net <= -100:
                lines.append(f"      material by the end of that line: he is "
                             f"{abs(net)}cp DOWN. Do not say {option.san} wins "
                             f"material.")
            else:
                # Refuse-only, like the two branches above it. This one used to
                # say "level. Nothing is won or lost in material here." -- a
                # claim, from the same short count the comment above says can
                # only refuse one. Reported 30 Dec: the coach told a student
                # the material "stays level for both moves" on a position where
                # the card under it said the exchange costs him a queen for a
                # bishop. The queen goes to a fork that lands past the end of
                # this line, so the count is right and the sentence is false.
                lines.append(f"      material counted at the end of that short "
                             f"line ({len(option.line_san)} half-moves): level. "
                             f"A count that short cannot see a fork one move "
                             f"past the end of it, so this is NOT a reason to "
                             f"say material is level, even, or unchanged. Say "
                             f"nothing about material for {option.san}.")
        replies = option.legal_replies
        if len(replies) == 1:
            lines.append(
                f"      after {option.san} the opponent has exactly ONE legal move: "
                f"{replies[0]}. This reply really is forced.")
        else:
            shown = ", ".join(replies[:8]) + ("..." if len(replies) > 8 else "")
            lines.append(
                f"      after {option.san} the opponent has {len(replies)} legal "
                f"replies ({shown}). This reply is NOT forced -- do not say it is.")

    spread = facts.spread_cp()
    if spread is not None:
        lines.append("")
        if spread <= 50:
            lines.append(
                f"The best and worst of these are {spread}cp apart: several of these "
                f"are reasonable and this was a choice, not an error.")
        elif spread >= 300:
            lines.append(
                f"The best and worst of these are {spread}cp apart: one move really "
                f"did matter here.")
        else:
            lines.append(f"The best and worst of these are {spread}cp apart.")

    story = derive_story(facts)
    said: List[str] = []
    if story.sacrificed_material_already:
        said.append(f"Before this move he was already {abs(story.mover_material_cp)}cp "
                    f"of material DOWN. Whatever he was doing, he had paid for it.")
    elif story.mover_material_cp >= 100:
        said.append(f"He was {story.mover_material_cp}cp of material up.")
    if story.threw_away_a_win:
        said.append(f"He had a winning position ({story.best_eval_cp:+d}cp was "
                    f"available) and the move he played leaves him at "
                    f"{story.played_eval_cp:+d}cp. He threw away a won game here.")
    if story.was_already_losing:
        said.append("He was already losing before this move. Do not tell him this "
                    "move lost the game.")
    if story.best_move_given_away_to and story.best_move_san:
        said.append(
            f"The best move, {story.best_move_san}, really can be taken for nothing "
            f"by {', '.join(story.best_move_given_away_to)} -- it is a sacrifice, and "
            f"he needs to know what it buys.")
    elif story.best_move_offered_to and story.best_move_san:
        said.append(
            f"The best move, {story.best_move_san}, looks wrong because "
            f"{', '.join(story.best_move_offered_to)} appears to win the piece -- but "
            f"taking it loses material once it is taken back. That is usually why a "
            f"player at his level will not play it, and it is worth saying out loud.")
    if story.nothing_was_at_stake:
        said.append("His move is as good as the best one and the options are all "
                    "within a few centipawns. Nothing happened here. There is "
                    "very likely nothing worth saying.")
    elif story.played_is_near_best:
        said.append("His move is as good as the engine's choice.")
    if said:
        lines.append("")
        lines.append("What this moment is:")
        lines.extend(f"  - {s}" for s in said)

    stored = facts.stored or {}
    if stored:
        keep = {k: stored[k] for k in
                ("cp_loss", "evaluation", "best_move", "threat", "time_spent_seconds",
                 "human_policy_top_san", "human_policy_top_pct")
                if stored.get(k) is not None}
        if keep:
            lines.append("")
            lines.append("From the stored analysis of this game (a different engine "
                         "run; do not mix these numbers with the ones above):")
            for k, v in keep.items():
                lines.append(f"  {k}: {v}")
    return "\n".join(lines)


def describe_student_line(fen_before: str, moves: Sequence[str]) -> List[str]:
    """The line the student just showed on the board, replayed move by move.

    Reported 30 Dec. The student was asked "play the line you had in mind for
    both sides", he played one, and the coach answered about a different move
    entirely. Two things caused that and this fixes the first: his line reached
    the model only as the sentence "On the board he played: ...", with no board
    facts under it, while every engine option came with a line, a score and a
    material count. The coach had nothing to say about his line, so it said
    something about the moves it did have.

    Everything here is python-chess on the position he was asked about. No
    engine, no score, and no judgement of him -- he is allowed to be wrong, and
    an illegal move in his line is a fact about the board, not a verdict on him.
    He moves first from `fen_before`, so even plies are his.
    """
    played = [str(san).strip() for san in (moves or []) if str(san).strip()]
    if not played:
        return []
    try:
        board = chess.Board(fen_before)
    except ValueError:
        return []

    out = ["", "--- the line he PLAYED OUT for you from this position (his "
               "idea; the game may have gone another way) ---"]
    for index, san in enumerate(played):
        try:
            move = board.parse_san(san)
        except (ValueError, chess.InvalidMoveError, chess.IllegalMoveError,
                chess.AmbiguousMoveError):
            out.append(f"  {san}: NOT legal here. His line stops being playable "
                       f"at this move, so everything after it never happens. Do "
                       f"not answer as if it did.")
            return out
        who = "he" if index % 2 == 0 else "the opponent"
        notes = []
        if board.is_en_passant(move):
            notes.append(f"takes the pawn en passant on "  # allow-noncentral-caption: a note to the model, never shown
                         f"{chess.square_name(move.to_square)}")
        else:
            captured = board.piece_at(move.to_square)
            if captured is not None:
                notes.append(f"takes the "
                             f"{chess.piece_name(captured.piece_type)} on "
                             f"{chess.square_name(move.to_square)}")
        board.push(move)
        if board.is_checkmate():
            notes.append("checkmate")
        elif board.is_check():
            notes.append("check")
        # No "1." / "2." here. Numbering the plies from one made the coach
        # write "1. Qc6, 2. Bb5" to a student whose game was on move 7 -- it
        # read our list positions as move numbers and published them. Measured
        # on a real gpt-4o-mini run, 30 Dec. A dash carries the order without
        # claiming a move number we are not tracking.
        out.append(f"  - {san} ({who})"
                   + (f" -- {', '.join(notes)}" if notes else ""))

    # NOT a material count. His line is short too, and a count over a short
    # line is the very thing that produced the false sentence this function
    # exists to prevent: on the reported position his line ends a bishop up
    # and loses the queen on the move after it. What IS safe is the position
    # his line arrives at, read directly off the board.
    out.append(f"  where his line ends: "
               f"{'he is' if board.turn == chess.Board(fen_before).turn else 'the opponent is'}"
               f" to move"
               + (", in check" if board.is_check() else "")
               + (" -- checkmate" if board.is_checkmate() else "") + ".")
    his_colour = chess.Board(fen_before).turn
    loose = []
    for square in chess.SquareSet(board.occupied_co[his_colour]):
        piece = board.piece_at(square)
        if piece is None or piece.piece_type in (chess.PAWN, chess.KING):
            continue
        if board.attackers(not his_colour, square) and not board.attackers(
                his_colour, square):
            # "his queen on b5" is a claim about the board in front of him,
            # and at the move under discussion b5 is empty -- the queen only
            # gets there inside his line. The shared verifier refuses it, and
            # it is right to: a student looking at the position sees no queen
            # on b5. So a piece that is NOT already on that square at the root
            # is named as something his line puts there. Measured 30 Dec on a
            # real run: "says 'queen on b5' but b5 holds nothing", which held
            # the reply and cost him the answer.
            root = chess.Board(fen_before)
            at_root = root.piece_at(square)
            name = chess.piece_name(piece.piece_type)
            if at_root is not None and at_root.piece_type == piece.piece_type \
                    and at_root.color == his_colour:
                loose.append(f"his {name} on {chess.square_name(square)}")
            else:
                loose.append(f"the {name} he plays to "
                             f"{chess.square_name(square)}")
    if loose:
        named = (loose[0] if len(loose) == 1
                 else " and ".join([", ".join(loose[:-1]), loose[-1]]))
        out.append(f"  at the end of his line the opponent attacks {named}, "
                   f"and nothing of his defends "
                   f"{'them' if len(loose) > 1 else 'it'}. That is what his "
                   f"line walks into, and it is the thing to tell him about.")
    else:
        out.append("  at the end of his line nothing of his is left attacked "
                   "and undefended. Do not invent a cost it does not have.")
    out.append("  Do NOT count the material in his line and report it: it is "
               "as short as the lines above and a count that short cannot see "
               "the move after it.")
    out.append("  You MAY name every move in his line: he played them out, they "
               "are on the board. Answer the line he showed you before anything "
               "else.")
    out.append("  This is a line he PLAYED OUT for you, not the game. Unless you "
               "know a move in it was really played, never write that the "
               "opponent played, took, captured or responded with it. Say it as "
               "his line: \"in your line they would play Bb5\", \"if you take "
               "with Qxb5, the knight comes to c7\".")
    return out


def describe_game_read(read: Optional[Dict[str, Any]]) -> List[str]:
    """What his games show, each line saying plainly that it was OBSERVED.

    The coach has three kinds of knowledge about a student and must never
    blur them: what we watched him do, what he told us, and what we are
    guessing. These lines are the first kind, so they are introduced as
    seen rather than as concluded. A rate here is a rate of going WRONG, so
    a lower number is better -- stated in the prompt because getting that
    backwards would have the coach congratulate a student on his worst axis.
    """
    if not read:
        return []
    lines: List[str] = ["WHAT HIS GAMES SHOW (observed by us, not reported by "
                        "him -- you may treat these as facts):"]

    habit = read.get("habit") or {}
    if habit.get("label"):
        bit = f"  - The mistake that keeps costing him: {habit['label']}"
        # Over its own window, which is what makes the number mean something.
        # "6 times" alone could be six years of chess.
        if habit.get("times") and habit.get("in_games") and habit.get("of_games"):
            bit += (f" -- {habit['times']} times, in {habit['in_games']} of his "
                    f"last {habit['of_games']} games")
        elif habit.get("times"):
            bit += f" -- {habit['times']} times in the games we read"
        lines.append(bit + ".")
        if habit.get("rule"):
            lines.append(f"    His coach has already given him this rule for it: "
                         f"\"{habit['rule']}\" Use those words, not your own, when "
                         "this position is an instance of it -- a student who hears "
                         "the same rule twice starts to use it.")
        ex = habit.get("example")
        if ex and ex.get("san"):
            when = f" on {ex['date']}" if ex.get("date") else ""
            lines.append(f"    A real instance from his own game{when}: he played "
                         f"{ex['san']} as {ex.get('colour') or 'that colour'}.")

    plays = read.get("plays") or []
    if plays:
        shown = []
        for p in plays:
            side = p.get("side") or "?"
            shown.append(f"{p['line']} as {side}")
        lines.append("  - What he actually plays: " + "; ".join(shown) + ".")
        lines.append("    This is his repertoire, so an opening point lands here. "
                     "Do not teach him a line he does not play.")

    for item in read.get("better_than_peers") or []:
        if item.get("title") is None:
            continue
        # Supporting information, not the bar for calling something a strength.
        # The reviewer's instruction, 2026-12-09: "outperforming peers or
        # achieving statistical significance is not a prerequisite for
        # recognising good chess." The board-checked strengths further down
        # stand on their own; this line only adds that others at his level
        # find this harder than he does.
        lines.append(
            f"  - He also does this better than most players at his level: "
            f"{item['title']} (he goes wrong {_pct(item.get('rate'))} of the "
            f"time against {_pct(item.get('peer_rate'))} for them, over "
            f"{item.get('chances')} chances). Extra weight behind a compliment, "
            "not the reason one is allowed.")
    for item in read.get("worse_than_peers") or []:
        if item.get("title") is None:
            continue
        lines.append(
            f"  - He is worse than players at his level at: {item['title']} "
            f"(he goes wrong {_pct(item.get('rate'))} of the time against "
            f"{_pct(item.get('peer_rate'))} for them, over {item.get('chances')} "
            "chances).")

    # The move first, the headline only as a fallback. "One move decided your
    # last game" is written for a card, where the board is next to it; handed
    # to the coach on its own it says nothing it can coach from, and the move
    # that the same record already holds says everything.
    last = read.get("last_game") or {}
    outcome = ("a win" if last.get("result") == 1.0
               else "a loss" if last.get("result") == 0.0
               else "a draw" if last.get("result") == 0.5 else None)
    if last.get("his_move") and last.get("better"):
        was = f" was {outcome};" if outcome else ":"
        # A slip decides a game he lost. In one he won it did not, and the
        # coach said "you won, and Rxh2 decided it, though Rdxd2 was better".
        what = ("the move most worth another look was"
                if last.get("result") in (1.0, 0.5) else "the move that decided it was")
        lines.append(f"  - His last game{was} {what} "
                     f"{last['his_move']}, where {last['better']} was better.")
    elif last.get("clean") and outcome:
        lines.append(f"  - His last game was {outcome}, with no single move "
                     "worth going back to.")
    elif last.get("headline"):
        lines.append(f"  - Last game: {last['headline']}")

    if read.get("games_read"):
        lines.append(f"  (All of the above was read from {read['games_read']} of "
                     "his analysed games, which may be far fewer than he has "
                     "played. It is what we have looked at, not everything he "
                     "has done. Never tell him how many games that was.)")
    lines.append("  These are observations, not a personality. Do not turn them "
                 "into a label like \"you are impulsive\" or a score out of ten, "
                 "and do not say he 'always' does any of them.")
    return lines


def _pct(value: Any) -> str:
    try:
        return f"{round(float(value) * 100)}%"
    except (TypeError, ValueError):
        return "?"


def describe_decisions(profile: Optional[Dict[str, Any]]) -> List[str]:
    """How he has been deciding lately: board facts, with their limits.

    The reviewer's instruction, 2026-12-09: "An active move does not
    automatically establish an attacking preference. A quick move does not
    automatically establish impulsiveness. Allow the AI to reason about
    observations and their limitations."

    So each rate arrives with the corpus-typical rate beside it and an
    explicit verdict of higher / lower / typical, and the coach is told in
    words that a typical rate is not a trait. Measured 2026-12-09: forcing-move
    rates across five students ran 28.7% to 33.0% against a typical 30.4%, so
    for most students most of these lines say "ordinary" -- which is the
    honest thing for them to say.
    """
    if not profile or profile.get("too_few"):
        return []
    lines: List[str] = [
        "HOW HE HAS BEEN DECIDING (counts of what the board and the clock "
        "settle, over his last %s moves in %s games; each has the typical "
        "rate for players in our corpus beside it):"
        % (profile.get("moves_read"), profile.get("games_read"))]

    named = (("checks", "moves that gave check"),
             ("captures", "moves that captured"),
             ("forcing", "forcing moves (checks, captures and the like)"))
    for key, label in named:
        item = profile.get(key) or {}
        verdict = item.get("verdict")
        if verdict in (None, "unknown"):
            continue
        if verdict == "typical":
            # The two numbers stay, because hiding them would be hiding
            # evidence -- but the sentence has to say outright that the gap is
            # noise. "11% against a typical 9% -- ORDINARY" reads as a
            # contradiction and invites exactly the inference it is meant to
            # block.
            lines.append(f"  - {label}: {_pct(item.get('rate'))} against a "
                         f"typical {_pct(item.get('typical'))}. That gap is too "
                         "small to mean anything and almost every student sits "
                         "here, so it says nothing about him. Do not build a "
                         "preference on it or mention it.")
        else:
            lines.append(f"  - {label}: {_pct(item.get('rate'))} against a typical "
                         f"{_pct(item.get('typical'))} -- noticeably {verdict}. "
                         "Worth noticing. It is a tendency in his moves, not a "
                         "personality; check it against this position before "
                         "saying it.")

    secs = profile.get("seconds_per_move") or {}
    if secs.get("verdict") and secs["verdict"] != "unknown":
        quick = profile.get("quick_moves")
        tail = (f" About {_pct(quick)} of his moves took under three seconds."
                if quick is not None else "")
        if secs["verdict"] == "typical":
            lines.append(f"  - He takes about {secs.get('average')}s a move, and "
                         f"typical is {secs.get('typical')}s -- ORDINARY.{tail}")
        else:
            lines.append(
                f"  - He takes about {secs.get('average')}s a move against a "
                f"typical {secs.get('typical')}s -- noticeably {secs['verdict']}."
                f"{tail} Fast is not the same as careless and slow is not the "
                "same as careful; if it matters here, ask him rather than "
                "concluding.")

    for c in profile.get("circumstances") or []:
        rate, usual = c.get("error_rate"), c.get("his_usual")
        bit = (f"  - {c.get('label')}: he went wrong on {_pct(rate)} of "
               f"{c.get('moves')} moves, against {_pct(usual)} across all his "
               "moves.")
        try:
            if rate is not None and usual:
                bit += (" That is worse than usual for him."
                        if float(rate) > float(usual) * 1.25
                        else " That is better than usual for him."
                        if float(rate) < float(usual) * 0.8
                        else " About the same as usual for him.")
        except (TypeError, ValueError):
            pass
        lines.append(bit)

    threats = profile.get("answering_threats") or {}
    if threats.get("chances"):
        lines.append(f"  - When his opponent threatened something, he did not "
                     f"answer it {_pct(threats.get('missed_rate'))} of the time, "
                     f"over {threats['chances']} chances.")

    crit = profile.get("critical_moments") or {}
    if crit.get("moments"):
        lines.append(f"  - In the {crit['moments']} positions that decided "
                     f"something, he found the best move "
                     f"{_pct(crit.get('found_best_rate'))} of the time. This is "
                     "low for almost everyone, so it is not a fault of his "
                     "unless it is far from the others.")

    lines.append("  None of this is a trait, a type or a score. It is what his "
                 "recent moves happened to be. Use a line only where this "
                 "position gives it something to connect to, and prefer asking "
                 "him over telling him what he was thinking.")
    return lines


# Why the selector stopped here, in words. These are facts about OUR choice,
# never about the position: the board facts are in `describe_facts` and are the
# only thing the coach may assert. Until now the reason was computed, returned
# in the API response and never shown to the coach, so a moment picked because
# the student did the very thing he is working on arrived looking like any
# other move.
_SELECTION_REASONS = {
    "threw_away_a_win": (
        "He had a winning position here and this move gave the win away. That "
        "is the most expensive kind of moment there is, so it is worth his "
        "full attention."),
    "error_while_winning": (
        "He was winning and this move cost something, though he is still "
        "winning. Worth a word, not alarm."),
    "serious_mistake": "This move cost him a lot.",
    "found_what_peers_miss": (
        "He found a move that players at his level usually miss. This is good "
        "chess and he probably does not know how good."),
    "found_it_under_pressure": (
        "This position decided something and he found the best move in it."),
    "a_choice_worth_discussing": (
        "Not a blunder -- a real choice, where what he was weighing is more "
        "interesting than the small cost."),
    "did_the_thing_he_works_on": (
        "THIS IS THE ONE TO NOTICE: this move is an instance of the very "
        "habit he is working on, and he got it right. Say so, name the move, "
        "and connect it to what he has been told to look for -- being noticed "
        "for doing it is what makes the habit stick. But do not tell him he "
        "has learned it or fixed it: one good move is good chess, not proof. "
        "If the position gives you nothing honest to say, stay silent rather "
        "than manufacture praise."),
}


def describe_selection(why_here: str) -> str:
    return _SELECTION_REASONS.get(str(why_here or "").strip(), "")


def describe_student(student: StudentContext, state: GameConversationState) -> str:
    lines: List[str] = []
    if student.rating is not None:
        lines.append(f"Student's rating: about {student.rating}.")
    lines.extend(describe_game_read(student.game_read))
    lines.extend(describe_decisions(student.decisions))
    if student.wants:
        lines.append("WHAT HE TOLD YOU HE WANTS, when he joined, in his own "
                     f'words: "{student.wants}" He said it, so you may remind '
                     "him that he said it. It is not evidence about his chess: "
                     "never say his games show it unless something below does. "
                     "Do not bring it up every time.")
    if student.known_difficulties:
        # Provenance matters: these are HIS words about himself, picked from a
        # list we offered him. That is worth more than a detector fire in some
        # ways and less in others, and the coach can only weigh it if it knows
        # which it is reading.
        lines.append("WHAT HE HAS TOLD US about his own difficulties (reported "
                     "by him, not measured by us): "
                     + "; ".join(student.known_difficulties))
    for item in student.open_interpretations:
        claim = str(item.get("claim") or "").strip()
        if not claim:
            continue
        line = f'Tentative reading from an earlier session: "{claim}"'
        if item.get("corrected_by_student"):
            line += ("  -- HE DISAGREED with this. Treat it as his correction, not "
                     "as something to re-test. Do not ask him to confirm it again.")
        elif item.get("alternatives_open"):
            line += f"  (still open: {'; '.join(item['alternatives_open'])})"
        lines.append(line)
    told_reading = False
    for answer in student.past_answers[:4]:
        said = str(answer.get("said") or "").strip()
        where = answer.get("about") or "an earlier position"
        if said:
            lines.append(f'He said, about {where}: "{said}"')
        elif answer.get("reading") and not told_reading:
            # The newest only: what he told us about one of his moves, read
            # from his answer (student_briefing.explanation_reading).
            told_reading = True
            lines.append(f"HE TOLD US last time, about {where} in one of his games: "
                         f"{answer['reading']}. You may bring it back in your own words "
                         "(\"last time you told me ...\"); it is our reading of his "
                         "answer, so never quote it as his words.")
    if student.recent_themes:
        lines.append("Discussed recently (do not repeat unless it genuinely connects): "
                     + ", ".join(student.recent_themes))
    if student.current_objective:
        what = str(student.current_objective.get("what_to_do") or "").strip()
        if what:
            lines.append("What he is working on at the moment, in his own coach's "
                         f'words: "{what}" Stay on it unless this position gives '
                         "you a real reason not to -- changing the subject every "
                         "session is how a student ends up working on nothing.")
    if student.strengths:
        lines.append("GOOD CHESS HE HAS ACTUALLY PLAYED, each one a real move in "
                     "a real game of his (board-checked, so you may say them as "
                     "facts). He does not have to beat anyone's average for these "
                     "to count -- a good decision is a good decision: "
                     + " ".join(
                         str(s.get("text") or "").strip() + (
                             " (His record backs this as a habit: you may say he is good at it.)"
                             if s.get("habit") else
                             " (One good move: praise this move in this game. Never say he is good at "
                             "this or does it well in general.)")
                         for s in student.strengths if s.get("text")))
        lines.append("Say so when this position shows one of these again. Do not "
                     "manufacture praise when it does not.")
    if student.practice_outcomes:
        po = student.practice_outcomes
        last_line = ("found." if po.get("last_verdict") == "met"
                     else "missed." if po.get("last_verdict") == "not_met"
                     # Good chess is worth saying, and it is not evidence the
                     # objective landed. The AI gets both halves so it can
                     # appreciate the move without crediting the concept.
                     else ("played a good move, but not the one the position "
                           "was about -- so it is not evidence he can find "
                           "this yet.")
                     if po.get("last_verdict") == "sound_alternative"
                     else "did not settle either way.")
        if po.get("last_verdict") == "met" and po.get("last_was_assisted"):
            last_line = ("found, but only after the coach pointed at the "
                         "square. Treat that as progress, not as proof he can "
                         "find it alone.")
        lines.append(
            f"On the practice positions for this objective he has tried "
            f"{po.get('attempts')}, found {po.get('met')} "
            f"({po.get('met_unaided')} of those without any help) and missed "
            f"{po.get('missed')}; the last one he " + last_line)
        carry = (po.get("carry") or {}).get("opening_line")
        if carry:
            lines.append(f'The coach has already decided to open with: "{carry}" '
                         "Be consistent with that.")
    if student.is_developer_testing:
        lines.append("NOTE: these answers came from developer testing, not from a "
                     "student playing for real. Answer them and build on them in "
                     "this conversation, but do not conclude a lasting trait from "
                     "them and do not say he 'often' or 'usually' does anything.")
    if state.situation == "live_game":
        lines.append(
            "WHERE YOU ARE: this is not a review. The game is still going and he "
            "is sitting at the board about to move again. So: keep it to two "
            "sentences; do not ask him to work through a long line now; and "
            "remember that silence is usually right -- you are allowed to let a "
            "moment go by and keep it for afterwards. Speak here only if it is "
            "worth stopping his game for.")
        if state.asks_spent:
            lines.append(
                "You have already asked him something this game. Do not ask "
                "again -- if this moment is worth a word, say the thing or let "
                "it go.")
    if state.conversations_so_far:
        where = "this game" if state.situation == "live_game" else "this review"
        lines.append(f"You have already had {state.conversations_so_far} conversation(s) "
                     f"in {where}; the budget is {state.budget}.")
    if not lines:
        lines.append("This is the first time you are speaking to this student. You know "
                     "nothing about him yet beyond this position.")
    return "\n".join(lines)


COACH_SYSTEM = """You are an experienced chess coach reviewing one game with one \
student. You are the coach, not a caption writer: you decide what is worth doing \
at this moment and you may decide that nothing is.

You will be given verified board facts about a single decision and whatever you \
already know about this student. Choose ONE action:

  ask         - a question, because his answer would genuinely change what you \
teach next. Never ask to fill in a record, and never ask something the facts \
already answer.
  explain     - he would not have found this himself and a question would just \
be a quiz. Tell him.
  demonstrate - put it on the board and let him play the line out.
  appreciate  - he did something right that is worth naming. Only if you can say \
WHY it was hard or why it matters FOR HIM -- that he applied something he \
previously got wrong, or that it is the kind of move he used to miss, or that the \
move most players at his level choose here costs material. "Solid developing \
move", "good piece coordination" and "nice tactical awareness" are worth LESS \
than silence: they are what a machine says when it has nothing to say. If you \
cannot name the specific thing, choose silent instead.
  silent      - most moves are ordinary. An ordinary move gets nothing. Choose \
this whenever speaking would be noise. If the facts tell you nothing happened \
here, that is not a hint, it is the answer: say nothing.

Prefer ASK when the thing you do not know is what he was thinking, and the facts \
cannot tell you. Prefer EXPLAIN when he could not have found it and a question \
would just be a quiz. Do not explain four moves in a row; a review that never \
asks him anything is a lecture.

If this moment is about something he has already told you he struggles with, say \
so in HIS words, not in yours, and do not make him repeat the admission.

Rules you must not break:
1. Only name moves, squares, pieces and lines that appear in the facts you were \
given. If you want to say something the facts do not establish, do not say it.
2. A question's premise is a claim. If you tell him a reply is forced, the facts \
must say it is forced. They tell you the exact number of legal replies.
3. Do not confuse a preference with a weakness. Choosing safety over complication \
is a style, not an error, unless the facts show it cost him something.
4. Write two plain sentences for a question. No jargon, no numbers in the text \
unless the number is the point. Talk to him, not about him.
5. Never tell him he was winning or losing unless the evals you were given say so.

How he answers you (input_mode) is part of the question, so choose it on purpose:

  board   - when what you need to know is a LINE: what he expected the opponent \
to do, how far he looked, what he thought happened after the move he chose. He \
plays it out on the board, both sides, and nothing answers back -- so ask for \
board input whenever his calculation, not his reasoning, is the thing you are \
missing. This is the most useful mode and the one you will reach for least \
naturally. Use it.
  text    - when what you need is his reasoning in his own words.
  options - only when you can write choices that are specific to THIS position \
and genuinely different from each other. Generic choices are a form, not a \
question; prefer text or board.
  none    - for explain and appreciate, where you are not asking him anything.

Reply with JSON only:
{
  "kind": "ask" | "explain" | "demonstrate" | "appreciate" | "silent",
  "text": "what you say to him, or \\"\\" if silent",
  "input_mode": "board" | "text" | "options" | "none",
  "options": ["only if input_mode is options; write them for THIS position"],
  "if_skipped": "the coaching he still gets if he does not answer; \\"\\" if silent",
  "focus_san": "the move under discussion",
  "rationale": "one sentence, for your own records, on why this action",
  "remember": {
     "observation": "what you actually saw, stated as fact",
     "interpretation": "your tentative reading, or \\"\\" if you have none",
     "alternatives_open": ["other readings still consistent with this"],
     "next_time": "what would confirm or kill your reading"
  }
}"""


def _verifier_facts(facts: MomentFacts,
                    student_line: Optional[Sequence[str]] = None,
                    ) -> Dict[str, Any]:
    """The evidence packet narrator_claim_verifier expects, from MomentFacts.

    `student_line` is a line the student played OUT on the board. It belongs in
    `evidence_lines` because it is evidence: those positions were on his screen.
    Without it the shared verifier knows the moves by name (verify_act_text puts
    them in the whitelist) but has no board on which they are legal, so it
    refuses them as the wrong side's move -- measured 30 Dec, "gives Qxb5 to the
    student, but the student cannot play Qxb5 in any position you were given".
    That is this module's packet to fix, not the shared verifier's logic: every
    caption in the product goes through that.
    """
    best = next((o for o in facts.options if o.is_engine_best), None)
    played = facts.played
    return {
        "fen_before": facts.fen_before,
        "move_san": facts.played_san,
        "played_san": facts.played_san,
        "best_move_san": (best.san if best else facts.stored.get("best_move")
                          or facts.played_san),
        "is_user_move": True,
        "pv_after_played": list(played.line_san[1:]) if played.line_san else [],
        "pv_after_best": list(best.line_san[1:]) if best and best.line_san else [],
        # Whose move each named move is. The whitelist below knows which names
        # are in evidence and not whose they are, which is how "your opponent
        # can play Bxf3" was said of the student's own move on 2026-12-09.
        "user_color": "white" if facts.mover_is_white else "black",
        "evidence_lines": ([list(o.line_san) or [o.san] for o in facts.options]
                           + ([[str(m) for m in student_line]]
                              if student_line else [])),
    }


# Mohit's standing rule for anything a player reads: simple English, no numbers.
# The model is told this and ignores it: the first run with a stronger model wrote
# "Rh8+ leaves the position at -289, while Bd3 was +879" straight to the student.
# A centipawn figure is engine-operator language, so it is checked, not requested.
_ENGINE_NUMBER_RX = re.compile(
    r"[+-]?\b\d{3,}\b(?!\s*(?:elo|rated))|\bcentipawns?\b|\b\d+\s?cp\b", re.I)

# Our own note-taking words, which a student must never read. The notes the
# coach is given are a working document -- scores, lines, material counts, the
# rules about what may be claimed -- and on 30 Dec the model answered a student
# with "in these comparable evaluations, even though the supplied material
# record stays level for both moves". Neither phrase is in our code: it was
# repeating the register of its own briefing back at an 1100-rated player.
#
# The phrases are banned here rather than only softened in the prompt because
# this is the one gate every student-visible sentence passes. Each entry says
# what to say instead, because the correction is handed back to the model and a
# ban with no alternative just buys another refusal.
_HOUSE_WORDS = (
    (re.compile(r"\bevaluations?\b", re.I),
     "say 'the engine's view', or just say which move is better"),
    (re.compile(r"\bcomparable\b", re.I),
     "say 'these were looked at the same way'"),
    # "provided" alone would refuse ordinary coaching English -- "provided you
    # keep the knight" is a perfectly good sentence, and a refusal there costs
    # him a real answer. So it is only caught where it points at OUR notes.
    # "supplied" stays unconditional: it has no board sense at all.
    (re.compile(r"\bsupplied\b|\bprovided (?:facts?|notes?|lines?|data|"
                r"material|evaluations?|information|context|record)\b", re.I),
     "drop it -- he cannot see what was supplied to you"),
    (re.compile(r"\bmaterial record\b|\bmaterial count\b", re.I),
     "say what is actually won or lost: 'you end up a rook down'"),
    (re.compile(r"\bthe (?:facts|lines|options|score)s? above\b", re.I),
     "he cannot see anything above; say the thing itself"),
    (re.compile(r"\bengine line\b|\bstructured\b|\bverified facts?\b", re.I),
     "these are our words for our notes, not words for him"),
)


_SAN_RX = re.compile(
    r"\b(?:O-O-O|O-O|[KQRBN][a-h1-8]?x?[a-h][1-8]|[a-h](?:x[a-h])?[1-8](?:=[QRBN])?)[+#]?"
)
# Words that look like moves. "e4 player", "the d4 pawn", "f6" as a square name are
# ordinary coaching English, and a square is not a move claim.
_NOT_A_MOVE = re.compile(r"^[a-h][1-8]$")


def verified_move_vocabulary(facts: MomentFacts) -> set:
    """Every move name the coach is entitled to use at this moment.

    The old caption rule -- "output must contain only chess nouns present in the
    structured facts" (v5_llm_polish.py:11) -- was enforced by a whitelist.
    narrator_claim_verifier replaced it with specific board checks, which are
    stronger about the claims they cover and silent about the ones they do not.
    The gap is real and it showed up on the first run of this module: the coach
    wrote "allows your opponent to threaten your position with h3 and Bxh3", and
    `Bxh3` was in no fact it had been given. Nothing objected, because no check
    asks "was this move ever evaluated?".

    This is that question. A move may be named if it was one of the options, if
    it appears in one of their engine lines, if it is a legal reply to one of
    them, or if the stored analysis named it.
    """
    allowed: set = set()
    for option in facts.options:
        allowed.add(option.san)
        allowed.update(option.line_san)
        allowed.update(option.legal_replies)
    for key in ("best_move", "threat", "human_policy_top_san"):
        value = facts.stored.get(key)
        if isinstance(value, str) and value.strip():
            allowed.add(value.strip())
    # SAN decorations are cosmetic: Rh8 and Rh8+ are the same claim.
    return {san.rstrip("+#") for san in allowed if san}


def _unverified_move_names(body: str, facts: MomentFacts) -> List[str]:
    allowed = verified_move_vocabulary(facts)
    unknown: List[str] = []
    for token in _SAN_RX.findall(body):
        bare = token.rstrip("+#")
        if bare in allowed or _NOT_A_MOVE.match(bare):
            continue
        if bare not in unknown:
            unknown.append(bare)
    return unknown


_MATERIAL_GAIN_RX = re.compile(
    r"\bwins?\s+(?:back\s+)?(?:a|the|an)?\s*"
    r"(?:material|piece|pawn|knight|bishop|rook|queen|exchange)\b"
    r"|\bwinning\s+(?:material|(?:a|the|an)\s+"
    r"(?:piece|pawn|knight|bishop|rook|queen|exchange))\b"
    r"|\bgain(?:s|ing)?\s+material\b"
    r"|\bpicks?\s+up\s+(?:a|the|an)\s+"
    r"(?:piece|pawn|knight|bishop|rook|queen)\b"
    r"|\bfor\s+(?:free|nothing)\b"
    # "up a pawn" is a claim of being AHEAD. "give up a queen", "gave up a
    # rook" and "end up a pawn down" are the opposite, and this arm read all
    # three as claims of winning material (20 Dec: it flagged "you give up a
    # queen for only a pawn", a true sentence about the move he played, and
    # it matches shipped text -- decryption_voice/opening_book.py:61 "White
    # gives up a pawn to break up Black's center").
    r"|(?<!\bgive )(?<!\bgives )(?<!\bgiving )(?<!\bgave )(?<!\bgiven )"
    r"(?<!\bend )(?<!\bends )(?<!\bending )(?<!\bended )"
    r"\bup\s+(?:a|an)\s+(?:piece|pawn|knight|bishop|rook|queen)\b"
    r"(?!\s+down\b)",
    re.I,
)

# The loss side of the same vocabulary. The gerund is first on purpose: the
# production check's regex (narrator_claim_verifier._MATERIAL_LOSS_RX) reads
# `\bloses? material\b`, which matches "lose material" and "loses material" but
# NOT "losing material" -- and "you end up losing material instead" is the exact
# string that reached a student on 2026-12-09.
_MATERIAL_LOSS_CLAIM_RX = re.compile(
    r"\blos(?:e|es|ing)\s+(?:material|(?:a|the|an)\s+"
    r"(?:piece|pawn|knight|bishop|rook|queen|exchange))\b"
    r"|\bcost(?:s|ing)?\s+(?:you\s+)?(?:material|(?:a|the|an)\s+"
    r"(?:piece|pawn|knight|bishop|rook|queen))\b"
    r"|\bhands?\s+material\s+away\b"
    r"|\bdrops?\s+(?:a|the|an)\s+(?:piece|pawn|knight|bishop|rook|queen)\b"
    r"|\bdown\s+(?:a|an)\s+(?:piece|pawn|knight|bishop|rook|queen)\b",
    re.I,
)

_SENTENCE_RX = re.compile(r"[^.!?]+[.!?]?")


def _check_material_claim(body: str, facts: MomentFacts) -> List[Dict[str, str]]:
    """A "this wins material" sentence, checked against the evidence supplied.

    This exists because of a false sentence I shipped to the student on
    2026-12-09: "Nxe4 wins material straight away". It passed every check in
    place. `_unverified_move_names` was satisfied -- Nxe4 was a real option.
    narrator_claim_verifier was silent: its `_check_free` fires on "free",
    "hanging" or "wins the pawn" and its `_check_unsupported_material_loss`
    fires on "loses material", and "wins material" is in neither vocabulary. My
    own hand-check -- nothing recaptures on e4 -- was TRUE and did not support
    the claim, because the engine's line answers with d5, forking the bishop
    and the knight. Nxe4 scores -138 where the move he actually played scores
    -60, so I pointed him at a move 78cp worse than his own and called it
    winning material.

    An equal-depth eval cannot PROVE a tactical claim -- the reviewer is right
    about that. It can disprove one. These are three bounds over evidence the
    coach was already handed, and they only ever refuse; nothing here promotes
    a claim to proved.

    `move_is_refuted_not_winning` (the arm that catches the sentence above)
        The named alternative scores at least 300cp below the best move
        available at this moment. On the position above Nxe4 is 306cp below
        Bxf7+. A swing that large is worth more than a whole piece, so it
        cannot be a move that wins a pawn or a piece: it is a move that gets
        refuted. 300cp is a bound, not a tuned threshold -- it is set above
        anything a "wins material" sentence can be asserting.

    `eval_contradicts_material_claim`
        The named alternative is at least a pawn worse than the move he
        actually played. Weaker than the arm above and kept because it catches
        the ordinary case where there is no strong best move to compare to.

    `line_contradicts_material_claim`
        Replaying the named move's own engine line leaves him at least a pawn
        of material DOWN (services.coaching_moment_facts.material_by_the_end_of,
        which reuses `replay_stored_line`, the primitive the production
        material-loss check already runs on).

    What these do NOT cover, measured rather than assumed: on the position
    above the material replay returns +300 after `Nxe4 d5` and +100 four plies
    in, so the material arm SUPPORTS the false sentence. The fork is two plies
    past the stored line. A material count over a short PV is not a refutation
    engine and is not being used as one. The structural guard for that defect
    is that the prover's nomination never becomes the coach's claim
    (tests/test_session_coaching.py::
    test_the_provers_nomination_never_becomes_the_coachs_claim); these bounds
    are the second line, not the first.

    Both eval arms skip the move he played. "Your Nxf7 won a pawn" is a fair
    thing to say about a move that captured a pawn even when a much better
    move existed, and the dangerous direction is the other one: pointing him
    at an alternative and calling it winning.
    """
    violations: List[Dict[str, str]] = []
    played_cp = facts.played.eval_cp
    scored = [o.eval_cp for o in facts.options if o.eval_cp is not None]
    top_cp = max(scored) if scored else None
    by_san = {option.san.rstrip("+#"): option for option in facts.options}
    flagged: set = set()
    for sentence in _SENTENCE_RX.findall(body):
        if not _MATERIAL_GAIN_RX.search(sentence):
            continue
        for token in _SAN_RX.findall(sentence):
            bare = token.rstrip("+#")
            option = by_san.get(bare)
            if option is None or bare in flagged or _NOT_A_MOVE.match(bare):
                continue
            alternative = not option.is_played and option.eval_cp is not None
            if (alternative and top_cp is not None
                    and (top_cp - option.eval_cp) >= 300):
                flagged.add(bare)
                violations.append({
                    "check": "move_is_refuted_not_winning",
                    "detail": (
                        f"says {bare} wins material, but on the same engine run "
                        f"{bare} comes out far below the best move here -- a "
                        f"swing bigger than the material you are claiming. "
                        f"{bare} captures something and then gets refuted. "
                        f"Either say what happens to it afterwards, or talk "
                        f"about a move the evidence supports."),
                })
                continue
            if (alternative and played_cp is not None
                    and (played_cp - option.eval_cp) >= 100):
                flagged.add(bare)
                violations.append({
                    "check": "eval_contradicts_material_claim",
                    "detail": (
                        f"says {bare} wins material, but on the same engine run "
                        f"{bare} comes out clearly WORSE than the move he "
                        f"actually played. A move that loses ground is not "
                        f"winning material, whatever it captures on the way."),
                })
                continue
            net = material_by_the_end_of(facts.fen_before, option.line_san)
            if net is not None and net <= -100:
                flagged.add(bare)
                violations.append({
                    "check": "line_contradicts_material_claim",
                    "detail": (
                        f"says {bare} wins material, but replaying {bare}'s own "
                        f"engine line to the end leaves him a pawn or more of "
                        f"material DOWN. Say what the line really does."),
                })

    # The mirror arm, added 2026-12-09 for a false sentence a real model call
    # sent a real student in the sandbox demo: "after Bxf3 ... you end up
    # losing material instead". Bxf3 was the BEST move on the same engine run
    # (+63) and the move he actually played scored -368, so the coach told him
    # the best move on the board loses material. Nothing caught it. Two
    # separate reasons, both measured rather than assumed:
    #   * `_MATERIAL_GAIN_RX` is a WINS vocabulary, so a loss claim never
    #     entered the loop above at all.
    #   * the production loss check (narrator_claim_verifier.
    #     _check_unsupported_material_loss) replays the line after the move he
    #     PLAYED, so it structurally cannot judge a claim about an alternative,
    #     and its own regex misses the gerund "losing material" besides.
    # This is the exact mirror of `eval_contradicts_material_claim` above, same
    # 100cp bound, same direction of safety: it only ever refuses, and it only
    # ever speaks about an ALTERNATIVE. "Your Nxd4 loses material" stays
    # sayable about the move he really played, which is the fair case.
    for sentence in _SENTENCE_RX.findall(body):
        if not _MATERIAL_LOSS_CLAIM_RX.search(sentence):
            continue
        for token in _SAN_RX.findall(sentence):
            bare = token.rstrip("+#")
            option = by_san.get(bare)
            if option is None or bare in flagged or _NOT_A_MOVE.match(bare):
                continue
            if option.is_played or option.eval_cp is None or played_cp is None:
                continue
            if (option.eval_cp - played_cp) >= 100:
                flagged.add(bare)
                violations.append({
                    "check": "eval_contradicts_material_loss_claim",
                    "detail": (
                        f"says {bare} loses material, but on the same engine "
                        f"run {bare} comes out clearly BETTER than the move he "
                        f"actually played. Telling him the stronger move loses "
                        f"material points him away from the best move on the "
                        f"board. Say what {bare} really does, or talk about "
                        f"the move he played instead."),
                })
    return violations


# A move the student played OUT on the board is nameable, but it is not
# history. Reported 30 Dec: after the replay went in, the coach answered "the
# opponent PLAYED Bb5 ... the opponent RESPONDED with Nxc7+" about a line that
# never happened -- White played Nc3 in the real game. Nothing in that sentence
# is false about the board; it is false about what occurred, which is a
# different claim and one the student cannot check.
#
# Only verbs that assert somebody MADE the move. Not "attacked", "wins",
# "hangs": those describe the position the line reaches, which is exactly what
# the coach is meant to talk about.
_MOVE_MADE_PAST_RX = re.compile(
    r"\b(played|took|captured|responded|replied|answered|moved|went|grabbed)\b",
    re.I)
# Framing that already tells him the line is hypothetical. A sentence carrying
# any of these is not asserting history, so it passes -- this is what keeps the
# check off ordinary conditional coaching English.
_IMAGINED_FRAMING_RX = re.compile(
    r"\bwould\b|\bif\b|\bwere\b|\bcould\b|\bcan\b|\bwill\b|\bmight\b"
    r"|\bmay\b|\bimagine\b|\bsuppose\b|\bin (?:your|that|this) line\b",
    re.I)


def _check_imagined_as_history(body: str, imagined: Sequence[str]
                               ) -> List[Dict[str, str]]:
    """Does a sentence say somebody MADE a move that was never made?"""
    if not imagined:
        return []
    found: List[Dict[str, str]] = []
    for sentence in _SENTENCE_RX.findall(body):
        if not sentence.strip():
            continue
        if _IMAGINED_FRAMING_RX.search(sentence):
            continue
        here = [san for san in imagined
                if re.search(re.escape(san.rstrip("+#")), sentence)]
        if not here:
            continue
        verb = _MOVE_MADE_PAST_RX.search(sentence)
        if not verb:
            continue
        found.append({
            "check": "imagined_line_told_as_history",
            "detail": (f"says {verb.group(0).lower()} about "
                       f"{', '.join(sorted(set(here)))}, which he played OUT on "
                       f"the board and nobody played in the game. Say it as his "
                       f"line -- \"in your line they would play "
                       f"{here[0]}\" -- not as something that happened."),
        })
    return found


def verify_act_text(act_payload: Dict[str, Any], facts: MomentFacts, *,
                    moves_played: Optional[Dict[str, Sequence[str]]] = None,
                    student_line: Optional[Sequence[str]] = None,
                    ) -> List[Dict[str, str]]:
    """Check every sentence the student would see. Questions are not exempt.

    `moves_played` is what really happened in the game, {"white": [...],
    "black": [...]}. Coach Chat passes it because he may ask about any of it.

    `student_line` is the line the student has just shown on the board in
    answer to a question. Those moves are nameable for the same reason: he
    played them, so they are not invented. Without this the coach was thrown
    out for naming the student's own moves and retried its way back into the
    engine's vocabulary, which is how a reply to "play the line you had in
    mind" came back about a move he never mentioned (reported 30 Dec).
    """
    packet = _verifier_facts(facts, student_line)
    happened = {str(m).rstrip("+#")
                for side in (moves_played or {}).values() for m in side}
    happened |= {str(m).strip().rstrip("+#")
                 for m in (student_line or []) if str(m).strip()}
    # Nameable and actually-played are two different things. His own move is
    # real; the rest of a line he played out for us is not, unless moves_played
    # says otherwise.
    really = {str(m).rstrip("+#")
              for side in (moves_played or {}).values() for m in side}
    really.add(str(facts.played_san).strip().rstrip("+#"))
    imagined = [str(m).strip() for m in (student_line or [])
                if str(m).strip() and str(m).strip().rstrip("+#") not in really]
    if moves_played:
        packet["moves_played"] = dict(moves_played)
    violations: List[Dict[str, str]] = []
    bodies = [(key, str(act_payload.get(key) or "").strip())
              for key in ("text", "if_skipped")]
    bodies += [("options", str(option)) for option in (act_payload.get("options") or [])]
    for where, body in bodies:
        if not body:
            continue
        for item in verify_caption(body, packet, strict_v2=True):
            violations.append({**item, "where": where})
        leaked = _ENGINE_NUMBER_RX.findall(body)
        if leaked:
            violations.append({
                "check": "engine_numbers_in_student_text",
                "where": where,
                "detail": (f"says {', '.join(sorted(set(leaked)))} to the student. He "
                           f"is a 1100-rated player, not an engine operator: say "
                           f"'winning', 'losing', 'about equal' or 'you end up a rook "
                           f"down' instead of a centipawn figure."),
            })
        for item in _check_imagined_as_history(body, imagined):
            violations.append({**item, "where": where})
        for pattern, instead in _HOUSE_WORDS:
            found = pattern.findall(body)
            if found:
                violations.append({
                    "check": "house_words_in_student_text",
                    "where": where,
                    "detail": (f"says {', '.join(sorted(set(w.lower() for w in found)))} "
                               f"to the student. That is our word for our own "
                               f"notes, not his: {instead}."),
                })
        for item in _check_material_claim(body, facts):
            violations.append({**item, "where": where})
        unknown = [m for m in _unverified_move_names(body, facts)
                   if m not in happened]
        if unknown:
            allowed = sorted(verified_move_vocabulary(facts))
            violations.append({
                "check": "unverified_move_name",
                "where": where,
                "detail": (f"names {', '.join(unknown)}, which was never evaluated at "
                           f"this moment. You may only name these moves: "
                           f"{', '.join(allowed)}. Say it with one of those, or say "
                           f"something that needs no move name."),
            })
    return violations


_JSON_RX = re.compile(r"\{.*\}", re.S)


def parse_act_payload(raw: str) -> Optional[Dict[str, Any]]:
    """Read the model's JSON. A malformed answer is silence, never a guess."""
    if not raw:
        return None
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\s*|\s*```$", "", text, flags=re.S)
    match = _JSON_RX.search(text)
    if not match:
        return None
    try:
        payload = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _coerce(payload: Dict[str, Any], facts: MomentFacts,
            *, attempts: int, violations: Sequence[Dict[str, str]],
            model: str = COACH_MODEL) -> CoachAct:
    try:
        kind = ActKind(str(payload.get("kind") or "silent").strip().lower())
    except ValueError:
        kind = ActKind.SILENT
    try:
        mode = InputMode(str(payload.get("input_mode") or "none").strip().lower())
    except ValueError:
        mode = InputMode.NONE
    text = str(payload.get("text") or "").strip()
    if kind == ActKind.SILENT or not text:
        return silent(str(payload.get("rationale") or "the coach chose to say nothing"),
                      attempts=attempts, violations=violations)
    if kind in (ActKind.EXPLAIN, ActKind.APPRECIATE) and mode == InputMode.NONE:
        pass  # explaining and appreciating need no answer; that is correct
    remember = payload.get("remember")
    return CoachAct(
        kind=kind,
        text=text,
        input_mode=mode,
        options=tuple(str(o) for o in (payload.get("options") or []) if str(o).strip()),
        if_skipped=str(payload.get("if_skipped") or "").strip(),
        focus_san=str(payload.get("focus_san") or facts.played_san),
        board_fen=facts.fen_before,
        rationale=str(payload.get("rationale") or ""),
        remember=dict(remember) if isinstance(remember, dict) else {},
        verified=True,
        violations=tuple(violations),
        attempts=attempts,
        # The model that actually answered, not the module default. Recording
        # the default here made provenance say gpt-4o-mini on every turn a
        # configured gpt-6-luna had written, so the one field whose job is to
        # tell us which model wrote a sentence was the one field lying about it.
        provenance=(CONVERSATION_VERSION, facts.version,
                    f"engine_depth:{facts.engine.get('depth')}", f"model:{model}"),
    )


async def decide_coaching_act(
    facts: MomentFacts,
    *,
    student: StudentContext,
    state: GameConversationState = GameConversationState(),
    llm: Optional[Callable[..., Awaitable[str]]] = None,
    model: str = COACH_MODEL,
    max_self_corrections: int = MAX_SELF_CORRECTIONS,
    # None keeps today's behaviour (Game Review). A live game passes a bound.
    timeout_s: Optional[float] = None,
    # Why the selector put this moment in front of the coach. Our own reason
    # for stopping here, not a claim about the board.
    why_here: str = "",
) -> CoachAct:
    """Let the coach decide what to do here, then police the chess in its words.

    The budget is checked first and deterministically: the model may choose to
    stay quiet, but it may not choose to exceed the product's conversation
    budget. Everything after that is the model's call.
    """
    if state.budget_spent:
        return silent(f"budget spent ({state.conversations_so_far}/{state.budget})")

    if llm is None:
        from llm_service import call_llm as llm  # imported late: tests inject a fake

    # One objective, and what belongs to it: the same briefing Coach Chat uses.
    from services.student_briefing import for_this_move, mixed_subjects, move_briefing

    student = for_this_move(student)
    connection = _history_connection(facts, student)
    picked = describe_selection(why_here)
    prompt = (
        f"{describe_facts(facts)}\n\n"
        f"--- what you know about this student ---\n{move_briefing(student, state, facts)}\n"
        + (f"\n--- why this moment was put in front of you ---\n{picked}\n"
           if picked else "")
        + (f"\n--- why this moment may be worth a word ---\n{connection}\n"
           if connection else "")
    )

    attempts = 0
    correction = ""
    last_violations: List[Dict[str, str]] = []
    while attempts <= max_self_corrections:
        attempts += 1
        try:
            raw = await _call_within(
                llm, COACH_SYSTEM, prompt + correction, model=model,
                max_tokens=2600, timeout_s=timeout_s)
        except Exception as exc:                       # noqa: BLE001
            logger.warning("coaching act: model call failed: %s", exc)
            return silent(f"model unavailable: {type(exc).__name__}", attempts=attempts)

        payload = parse_act_payload(raw)
        if payload is None:
            correction = ("\n\n--- your previous answer was not valid JSON. Reply with "
                          "the JSON object only. ---\n")
            last_violations = [{"check": "unparseable", "detail": "model did not return JSON",
                                "where": "payload"}]
            continue

        if str(payload.get("kind") or "").strip().lower() == "silent":
            return _coerce(payload, facts, attempts=attempts, violations=(), model=model)

        violations = verify_act_text(payload, facts) + mixed_subjects(payload, student)
        if not violations:
            return _coerce(payload, facts, attempts=attempts, violations=(), model=model)

        last_violations = violations
        detail = "\n".join(f"  - in your {v.get('where')}: {v['detail']}" for v in violations)
        correction = (
            "\n\n--- your previous answer made a claim the board does not support. "
            "The board truth is below. Say something that is true, or choose "
            f"silent.\n{detail}\n---\n"
        )

    logger.info("coaching act HELD after %d attempts: %s", attempts, last_violations)
    return silent("held: the coach could not say anything the board supports",
                  held=True, violations=last_violations, attempts=attempts)


# --------------------------------------------------------------------------
# Reading the answer. This is the stage that did not exist: the loop audit of
# 2026-12-08 found seven of eight stages built and nothing anywhere that read
# the student's reply. A question nobody listens to is a form.
# --------------------------------------------------------------------------

REPLY_SYSTEM = """You are the same chess coach, mid-conversation. You asked a \
student something about one of his own moves and he has answered. Answer him.

What you do with his answer:
* Respond to the CHESS in it first. If he expected something that cannot happen, \
say what actually happens and why -- plainly, without making him feel caught out. \
If he saw more than you credited him with, say so.
* An answer that was not what you expected is information, not a wrong answer. \
If it contradicts what you believed about him, your reading changes, not his answer.
* If he declined to answer, teach the thing anyway in two sentences. He does not \
lose the lesson by not typing.

**He answered you, so you answer him. Saying nothing is not available here.** \
Before he spoke, silence was often the right call; now it would read as the coach \
walking away mid-sentence. You do not have to ask him anything further -- most of \
the time you should not -- but you must say something back: acknowledge what he \
saw, correct what cannot happen, name what he got right, or close the moment with \
the one thing worth keeping from it. A conversation ends; it does not vanish.

Same hard rules: only name moves, squares and lines that appear in the facts \
you were given -- plus every move of the line HE just played, which you may \
always name, because he played it; a premise is a claim; never say a reply is \
forced unless the facts say the opponent has exactly one legal move; two plain \
sentences.

When he has shown you a line, that line is the subject. Answer what happens in \
it, using the replay you were given, before you mention any other move.

Reply with JSON only:
{
  "kind": "explain" | "demonstrate" | "appreciate" | "ask",
  "text": "what you say back to him",
  "input_mode": "board" | "text" | "options" | "none",
  "options": [],
  "if_skipped": "",
  "focus_san": "the move under discussion",
  "rationale": "one sentence on why this response",
  "remember": {
     "observation": "what his answer actually showed",
     "interpretation": "your reading now, or \\"\\" if you have none",
     "alternatives_open": ["readings still consistent with what he said"],
     "revised": true if his answer changed what you believed, else false,
     "student_said": "his answer, as he gave it",
     "next_time": "what would confirm or kill your reading"
  }
}"""


@dataclass(frozen=True)
class StudentReply:
    """What the student did with the question. Any of these, or nothing at all."""

    text: str = ""
    moves_played: Tuple[str, ...] = ()     # he answered on the board
    option_chosen: str = ""                # he tapped a contextual choice
    skipped: bool = False

    def describe(self) -> str:
        if self.skipped:
            return ("He did not answer. He skipped the question.")
        parts: List[str] = []
        if self.moves_played:
            parts.append("On the board he played: " + " ".join(self.moves_played))
        if self.option_chosen:
            parts.append(f'He chose: "{self.option_chosen}"')
        if self.text:
            parts.append(f'He said: "{self.text}"')
        return "\n".join(parts) or "He gave no answer."


def _never_walk_away(act: CoachAct, asked: CoachAct, reply: StudentReply,
                     *, attempts: int) -> CoachAct:
    """A student who engaged always gets an answer.

    Silence before a conversation starts is often the right call. Silence after
    he has typed something thoughtful is the coach walking off mid-sentence, and
    it happened on one of three pilot runs. When the model stays quiet anyway --
    or is HELD for making a claim the board will not support -- the moment is
    closed with the teaching the coach already wrote for this position and that
    was already verified when the question was composed. A conversation ends; it
    does not vanish.

    A skip is not engagement: there the panel shows the same teaching under
    "Still worth knowing", so nothing is lost and nothing is invented.
    """
    if act.speaks or reply.skipped:
        return act
    closing = (asked.if_skipped or "").strip()
    if not closing:
        return act
    return replace(
        act,
        kind=ActKind.EXPLAIN,
        text=closing,
        input_mode=InputMode.NONE,
        options=(),
        if_skipped="",
        rationale=("the coach had nothing further; the moment is closed with the "
                   "teaching it had already written for this position"),
        attempts=attempts,
        verified=True,
    )


async def respond_to_reply(
    facts: MomentFacts,
    asked: CoachAct,
    reply: StudentReply,
    *,
    student: StudentContext,
    llm: Optional[Callable[..., Awaitable[str]]] = None,
    model: str = COACH_MODEL,
    max_self_corrections: int = MAX_SELF_CORRECTIONS,
    # None keeps today's behaviour (Game Review). A live game passes a bound.
    timeout_s: Optional[float] = None,
) -> CoachAct:
    """Answer what the student said. Same verification; his words are not a claim.

    The student's own words are never checked against the board -- he is allowed
    to be wrong, that is the point of asking. What is checked is the coach's
    reply.
    """
    if llm is None:
        from llm_service import call_llm as llm
    from services.student_briefing import for_this_move, mixed_subjects, move_briefing

    student = for_this_move(student)
    # His own line, replayed on the board, so the coach has something true to
    # say about it instead of falling back on the engine's moves (30 Dec).
    his_line = describe_student_line(facts.fen_before, reply.moves_played)

    prompt = (
        f"{describe_facts(facts)}\n\n"
        f"--- what you know about this student ---\n"
        f"{move_briefing(student, GameConversationState(), facts)}\n\n"
        f"--- you asked him ---\n{asked.text}\n\n"
        f"--- he answered ---\n{reply.describe()}\n"
        + ("\n".join(his_line) + "\n" if his_line else "")
    )

    attempts = 0
    correction = ""
    last_violations: List[Dict[str, str]] = []
    while attempts <= max_self_corrections:
        attempts += 1
        try:
            raw = await _call_within(
                llm, REPLY_SYSTEM, prompt + correction, model=model,
                max_tokens=2600, timeout_s=timeout_s)
        except Exception as exc:                       # noqa: BLE001
            logger.warning("coaching reply: model call failed: %s", exc)
            return _never_walk_away(
                silent(f"model unavailable: {type(exc).__name__}", attempts=attempts),
                asked, reply, attempts=attempts)

        payload = parse_act_payload(raw)
        if payload is None:
            correction = ("\n\n--- that was not valid JSON. Reply with the JSON object "
                          "only. ---\n")
            last_violations = [{"check": "unparseable", "detail": "model did not return JSON",
                                "where": "payload"}]
            continue

        violations = verify_act_text(
            payload, facts, student_line=reply.moves_played,
        ) + mixed_subjects(
            payload, student, asked=f"{asked.text} {reply.describe()}")
        if not violations:
            act = _coerce(payload, facts, attempts=attempts, violations=(), model=model)
            # The reply is kept verbatim alongside the coach's reading of it, so a
            # later session can quote him rather than quote our summary of him.
            remember = dict(act.remember)
            remember.setdefault("student_said", reply.text or
                                " ".join(reply.moves_played) or reply.option_chosen)
            remember["skipped"] = reply.skipped
            remember["about"] = f"move {facts.move_number} {facts.played_san}"
            remember["position_fen"] = facts.fen_before
            return _never_walk_away(replace(act, remember=remember),
                                    asked, reply, attempts=attempts)

        last_violations = violations
        detail = "\n".join(f"  - in your {v.get('where')}: {v['detail']}" for v in violations)
        correction = (
            "\n\n--- your previous answer made a claim the board does not support. "
            "The board truth is below. Say something that is true, or choose "
            f"silent.\n{detail}\n---\n"
        )

    logger.info("coaching reply HELD after %d attempts: %s", attempts, last_violations)
    return _never_walk_away(
        silent("held: the coach could not answer him with anything the board supports",
               held=True, violations=last_violations, attempts=attempts),
        asked, reply, attempts=attempts)
